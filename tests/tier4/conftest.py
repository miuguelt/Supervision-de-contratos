"""Arnés de las pruebas de interfaz.

Levanta el servidor real en un puerto libre, con las fuentes externas deshabilitadas y el
almacén en una carpeta temporal, y lo deja listo para que Playwright lo recorra. Si falta el
navegador, las pruebas se omiten con la instrucción para instalarlo.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx
import pytest

PUERTO_PREDETERMINADO = 8173


def _puerto_libre() -> int:
    with socket.socket() as conexion:
        conexion.bind(("127.0.0.1", 0))
        return int(conexion.getsockname()[1])


ESPERA_PRECALENTAMIENTO_SEG = float(
    os.environ.get("SUPERVISION_ESPERA_PRECALENTAMIENTO", "600")
)
PLAZO_INTERFAZ_MS = int(os.environ.get("SUPERVISION_PLAZO_INTERFAZ_MS", "45000"))
ESPERA_SERVIDOR_LIBRE_SEG = float(
    os.environ.get("SUPERVISION_ESPERA_SERVIDOR_LIBRE", "180")
)
LATENCIA_SERVIDOR_LIBRE_SEG = 2.0


def _latencia_salud(base: str) -> float:
    """Dice cuánto tarda el servidor en contestar su estado, o infinito si no contesta."""
    inicio = time.monotonic()
    try:
        httpx.get(f"{base}/salud", timeout=60)
    except httpx.HTTPError:  # pragma: no cover - servidor saturado
        return float("inf")
    return time.monotonic() - inicio


def _esperar_servidor_disponible(base: str) -> float:
    """Espera a que el servidor vuelva a contestar rápido antes de abrir la página.

    Una prueba puede dejar al servidor leyendo archivos después de terminar, porque ese
    trabajo se dispara desde la página y no se cancela al cerrarla. La prueba siguiente abre
    la página y la consulta de estado, que inicializa el lector de pólizas y revisa el disco,
    llega tarde: el estado del sistema no se pinta y la espera se agota en la preparación, lo
    que parece un defecto de la interfaz. Esperar aquí a que el servidor esté desocupado hace
    que el plazo de cada prueba se gaste midiendo la interfaz y no haciendo cola.

    Devuelve la última latencia medida, para poder informarla si algo falla después.
    """
    limite = time.monotonic() + ESPERA_SERVIDOR_LIBRE_SEG
    latencia = _latencia_salud(base)
    while latencia > LATENCIA_SERVIDOR_LIBRE_SEG and time.monotonic() < limite:
        time.sleep(1.0)
        latencia = _latencia_salud(base)
    return latencia


def _esperar_precalentamiento(base: str) -> None:
    """Espera a que el servidor termine el trabajo pesado de arranque.

    No falla si se agota el plazo ni si la respuesta no trae el dato: las pruebas siguen y, si
    el precalentamiento no alcanzó, se verá en la espera de la prueba y no aquí. Lo que se
    quiere evitar es empezar a medir la interfaz mientras el servidor todavía lee PDF.
    """
    limite = time.time() + ESPERA_PRECALENTAMIENTO_SEG
    while time.time() < limite:
        try:
            datos = httpx.get(f"{base}/salud", timeout=30).json()
        except (httpx.HTTPError, ValueError):  # pragma: no cover - servidor ocupado
            time.sleep(1.0)
            continue
        estado = datos.get("precalentamiento") or {}
        if all(estado.get(clave, True) for clave in ("ejemplo", "inventarios")):
            return
        time.sleep(1.0)


@pytest.fixture(scope="session")
def servidor(tmp_path_factory) -> Iterator[str]:
    """Servidor de la aplicación en un proceso aparte, con su propio almacén.

    Se usa un proceso y no un hilo porque la interfaz debe probarse contra el mismo servidor
    que usa el supervisor, con su propio ciclo de vida y sus propios archivos.
    """
    pytest.importorskip("playwright", reason="Instale pytest-playwright y el navegador.")

    raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    almacen = tmp_path_factory.mktemp("almacen-interfaz")
    datos = tmp_path_factory.mktemp("datos-interfaz")
    respaldos = tmp_path_factory.mktemp("respaldos-interfaz")
    entorno = dict(os.environ)
    entorno.update(
        {
            "SUPERVISION_ALMACEN": str(almacen),
            "SUPERVISION_SQLITE_RUTA": str(datos / "supervision.db"),
            "SUPERVISION_RESPALDOS": str(respaldos),
            "SUPERVISION_MOTOR_BD": "sqlite",
            "SUPERVISION_FUENTES_HABILITADAS": "",
            "SUPERVISION_IA_PROVEEDOR": "ninguno",
            "SUPERVISION_PG_PUERTO": "1",
            "PYTHONPATH": raiz,
            "PYTHONIOENCODING": "utf-8",
        }
    )

    puerto = _puerto_libre()
    # La salida del servidor va a un archivo y no a una tubería: nadie la lee mientras la
    # suite corre, y una tubería llena deja al proceso bloqueado escribiendo, sin atender.
    registro = os.environ.get(
        "SUPERVISION_REGISTRO_INTERFAZ",
        str(tmp_path_factory.mktemp("registro-interfaz") / "servidor.log"),
    )
    nivel = os.environ.get("SUPERVISION_NIVEL_REGISTRO_INTERFAZ", "warning")
    bitacora = open(registro, "w", encoding="utf-8")
    proceso = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:aplicacion",
            "--host",
            "127.0.0.1",
            "--port",
            str(puerto),
            "--log-level",
            nivel,
        ],
        cwd=raiz,
        env=entorno,
        stdout=bitacora,
        stderr=subprocess.STDOUT,
        text=True,
    )

    base = f"http://127.0.0.1:{puerto}"
    limite = time.time() + 60
    listo = False
    while time.time() < limite and proceso.poll() is None:
        try:
            if httpx.get(f"{base}/salud", timeout=15).status_code == 200:
                listo = True
                break
        except httpx.HTTPError:
            time.sleep(0.3)
    if not listo:  # pragma: no cover - solo si el servidor no arranca
        proceso.terminate()
        try:
            proceso.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proceso.kill()
        bitacora.close()
        with open(registro, encoding="utf-8") as archivo:
            salida = archivo.read()
        pytest.fail(f"El servidor de pruebas no respondió:\n{salida}")

    # El hilo de precalentamiento del servidor lee la carpeta ``doc`` completa al arrancar, y
    # la primera lectura de ese expediente cuesta minutos cuando tiene decenas de archivos. Si
    # las pruebas empiezan antes de que termine, el clic en «Analizar este ejemplo» repite esa
    # lectura compitiendo con el hilo y agota su propia espera: el fallo aparece como «la tabla
    # de documentos nunca se hizo visible», que parece un defecto de la interfaz y no lo es.
    # Por eso aquí se espera a que el servidor diga que ya no tiene trabajo pesado pendiente.
    _esperar_precalentamiento(base)

    yield base

    proceso.terminate()
    try:
        proceso.wait(timeout=10)
    except subprocess.TimeoutExpired:  # pragma: no cover
        proceso.kill()
    bitacora.close()


@pytest.fixture
def pagina(servidor, page):
    """Página abierta en la aplicación, con los errores de consola vigilados."""
    from playwright.sync_api import TimeoutError as TiempoAgotadoPlaywright

    latencia = _esperar_servidor_disponible(servidor)
    errores: list[str] = []
    page.on("pageerror", lambda error: errores.append(str(error)))
    # El plazo rige toda la prueba y no solo estas dos esperas: así una máquina cargada se
    # atiende subiendo una variable de entorno, sin editar prueba por prueba.
    page.set_default_timeout(PLAZO_INTERFAZ_MS)
    page.goto(servidor, wait_until="domcontentloaded")
    try:
        page.wait_for_selector("#estado-reglas:not(:text('—'))", state="attached")
        # El histórico se pide aparte y llega después del estado: sin esta espera, una prueba
        # que lo lea de inmediato encuentra la tabla todavía vacía.
        page.wait_for_selector("#historico tr", state="attached")
    except TiempoAgotadoPlaywright as error:  # pragma: no cover - servidor saturado
        pytest.fail(
            "La aplicación no terminó de pintar su estado inicial dentro de "
            f"{PLAZO_INTERFAZ_MS} ms. La consulta de estado tardó {latencia:.1f} s antes de "
            f"abrir la página; el estado de reglas dice "
            f"{page.inner_text('#estado-reglas')!r} y el histórico tiene "
            f"{page.locator('#historico tr').count()} filas. Detalle: {error}"
        )
    yield page
    assert not errores, f"La página lanzó errores de JavaScript: {errores}"
