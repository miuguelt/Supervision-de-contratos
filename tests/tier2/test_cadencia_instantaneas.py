"""La instantánea comprimida se toma con cadencia, no una por cada análisis.

Recomprimir el árbol completo cuesta tanto como pese el proyecto. Cuando cada análisis
pedía su propio paquete, el disco quedaba ocupado de forma permanente en un expediente
grande y la ventana de recuperación seguía siendo de minutos, porque solo se conservan las
últimas instantáneas. Estas pruebas fijan la regla nueva: la copia caliente se sincroniza
siempre, el paquete se espacia, y la que el supervisor pide a mano se toma de inmediato.
"""

from __future__ import annotations

import os
import time
import zipfile

import pytest

from app.servicios.ingesta import Expedientes
from app.servicios.respaldos import ServicioRespaldos
from tests.tier2.test_ingesta_y_repositorio import analisis_de_prueba

pytestmark = pytest.mark.tier2


@pytest.fixture
def escenario(tmp_path, expediente_minimo):
    from app.adaptadores.repositorio_sqlite import RepositorioSqlite

    expedientes = Expedientes(raiz=str(tmp_path / "almacen"))
    identificador = expedientes.crear()
    expedientes.guardar_carga(identificador, "estudio.pdf", b"%PDF-1.4 contenido")
    carpeta = expedientes.organizar_carpeta(identificador, "MC-RS-CGAO-099/2026")

    repositorio = RepositorioSqlite(str(tmp_path / "datos" / "supervision.db"))
    repositorio.preparar()
    analisis = analisis_de_prueba(expediente_minimo)
    analisis.metadatos["carpeta"] = carpeta
    repositorio.guardar(analisis)

    respaldos = ServicioRespaldos(raiz=str(tmp_path / "respaldos"), max_instantaneas=5)
    return respaldos, repositorio, expedientes


def _instantaneas(respaldos: ServicioRespaldos) -> list[str]:
    carpeta = respaldos.carpeta_instantaneas
    if not os.path.isdir(carpeta):
        return []
    return sorted(n for n in os.listdir(carpeta) if n.endswith(".zip"))


def test_sin_instantaneas_previas_la_primera_toca(escenario) -> None:
    respaldos, _, _ = escenario

    assert respaldos.instantanea_vencida(900) is True


def test_la_segunda_no_toca_antes_de_cumplirse_el_intervalo(escenario) -> None:
    respaldos, _, _ = escenario

    assert respaldos.instantanea_vencida(900) is True
    assert respaldos.instantanea_vencida(900) is False
    assert respaldos.instantanea_vencida(900) is False


def test_con_intervalo_vencido_vuelve_a_tocar(escenario) -> None:
    respaldos, _, _ = escenario

    assert respaldos.instantanea_vencida(0.05) is True
    time.sleep(0.1)
    assert respaldos.instantanea_vencida(0.05) is True


def test_con_intervalo_en_cero_toca_siempre(escenario) -> None:
    """Con ``SUPERVISION_INTERVALO_INSTANTANEAS=0`` se conserva el comportamiento anterior."""
    respaldos, _, _ = escenario

    assert respaldos.instantanea_vencida(0) is True
    assert respaldos.instantanea_vencida(0) is True


def test_la_instantanea_en_disco_fija_la_cadencia_tras_reiniciar(escenario) -> None:
    """Un servidor que acaba de arrancar no toma otra copia si ya hay una reciente."""
    respaldos, repositorio, expedientes = escenario
    respaldos.sincronizar(repositorio, expedientes, crear_instantanea_zip=True)
    assert len(_instantaneas(respaldos)) == 1

    recien_arrancado = ServicioRespaldos(raiz=respaldos.raiz, max_instantaneas=5)
    assert recien_arrancado.instantanea_vencida(900) is False

    # El paquete se envejece en disco en lugar de comparar contra un intervalo de un
    # milisegundo. En Windows «time.time()» avanza a saltos de unos quince milisegundos, así
    # que una instantánea recién escrita puede medir cero segundos de antigüedad y parecer más
    # nueva que cualquier intervalo diminuto. Con la fecha corrida, la rama del vencimiento se
    # comprueba sin depender de la granularidad del reloj.
    paquete = os.path.join(recien_arrancado.carpeta_instantaneas, _instantaneas(respaldos)[0])
    envejecido = time.time() - 5.0
    os.utime(paquete, (envejecido, envejecido))

    assert recien_arrancado.instantanea_vencida(1) is True


def test_la_copia_caliente_se_sincroniza_aunque_no_toque_el_paquete(escenario) -> None:
    """Lo que se espacia es el .zip; el respaldo vivo sigue reflejando cada mutación."""
    respaldos, repositorio, expedientes = escenario

    estado = respaldos.sincronizar(repositorio, expedientes, crear_instantanea_zip=False)

    assert estado["disponible"] is True
    assert os.path.isfile(os.path.join(respaldos.carpeta_actual, "supervision.db"))
    assert os.path.isfile(os.path.join(respaldos.carpeta_actual, "manifiesto.json"))
    assert _instantaneas(respaldos) == []


def test_la_que_pide_el_supervisor_se_toma_y_reinicia_la_cadencia(escenario) -> None:
    respaldos, repositorio, expedientes = escenario
    assert respaldos.instantanea_vencida(900) is True

    respaldos.sincronizar(repositorio, expedientes, crear_instantanea_zip=True)

    assert len(_instantaneas(respaldos)) == 1
    assert respaldos.instantanea_vencida(900) is False


def test_el_paquete_escrito_al_disco_es_un_zip_valido_y_completo(escenario) -> None:
    """La instantánea ya no se arma en memoria: hay que verificar que el archivo sirva."""
    respaldos, repositorio, expedientes = escenario

    respaldos.sincronizar(repositorio, expedientes, crear_instantanea_zip=True)

    nombres = _instantaneas(respaldos)
    assert len(nombres) == 1
    ruta = os.path.join(respaldos.carpeta_instantaneas, nombres[0])
    with zipfile.ZipFile(ruta) as paquete:
        assert paquete.testzip() is None
        contenido = set(paquete.namelist())
    assert "supervision.db" in contenido
    assert "manifiesto.json" in contenido
    assert any(nombre.startswith("expedientes/") for nombre in contenido)


def test_no_queda_ningun_archivo_provisional(escenario) -> None:
    respaldos, repositorio, expedientes = escenario

    respaldos.sincronizar(repositorio, expedientes, crear_instantanea_zip=True)

    quedaron = os.listdir(respaldos.carpeta_instantaneas)
    assert all(not nombre.endswith(".tmp") for nombre in quedaron), quedaron


def test_la_carpeta_vacia_cuenta_como_sin_instantaneas(escenario) -> None:
    """La carpeta puede existir sin paquetes: tras una restauración o una limpieza a mano."""
    respaldos, _, _ = escenario
    os.makedirs(respaldos.carpeta_instantaneas, exist_ok=True)

    assert respaldos.instantanea_vencida(900) is True


def test_una_instantanea_con_fecha_futura_no_bloquea_la_siguiente(escenario) -> None:
    """Si el reloj del equipo se corrió hacia atrás, la cadencia no debe quedar atascada."""
    respaldos, repositorio, expedientes = escenario
    respaldos.sincronizar(repositorio, expedientes, crear_instantanea_zip=True)
    nombre = _instantaneas(respaldos)[0]
    ruta = os.path.join(respaldos.carpeta_instantaneas, nombre)
    futuro = time.time() + 3600
    os.utime(ruta, (futuro, futuro))

    recien_arrancado = ServicioRespaldos(raiz=respaldos.raiz, max_instantaneas=5)

    assert recien_arrancado.instantanea_vencida(900) is True


def test_una_instantanea_que_falla_no_deja_basura(escenario, monkeypatch) -> None:
    """Si el disco se llena a mitad del paquete, no queda un archivo provisional huérfano."""
    respaldos, repositorio, expedientes = escenario

    def fallar(_carpeta, destino):
        with open(destino, "wb") as archivo:
            archivo.write(b"paquete a medias")
        raise OSError("no queda espacio en el disco")

    monkeypatch.setattr(ServicioRespaldos, "_escribir_zip_carpeta", staticmethod(fallar))

    with pytest.raises(OSError):
        respaldos.sincronizar(repositorio, expedientes, crear_instantanea_zip=True)

    assert os.listdir(respaldos.carpeta_instantaneas) == []


@pytest.fixture
def cliente_con_cadencia(tmp_path, monkeypatch):
    """La aplicación entera, con su propio almacén y la cadencia en 15 minutos.

    El expediente de ejemplo es sintético: aquí se mide cada cuánto se comprime el respaldo,
    no la lectura de los PDF reales, que además no existen en integración continua.
    """
    import importlib

    import docx

    from fastapi.testclient import TestClient

    claves = (
        "SUPERVISION_ALMACEN",
        "SUPERVISION_SQLITE_RUTA",
        "SUPERVISION_RESPALDOS",
        "SUPERVISION_MOTOR_BD",
        "SUPERVISION_FUENTES_HABILITADAS",
        "SUPERVISION_IA_PROVEEDOR",
        "SUPERVISION_PG_PUERTO",
        "SUPERVISION_INTERVALO_INSTANTANEAS",
    )
    anteriores = {clave: os.environ.get(clave) for clave in claves}
    os.environ.update(
        {
            "SUPERVISION_ALMACEN": str(tmp_path / "almacen"),
            "SUPERVISION_SQLITE_RUTA": str(tmp_path / "datos" / "supervision.db"),
            "SUPERVISION_RESPALDOS": str(tmp_path / "respaldos"),
            "SUPERVISION_MOTOR_BD": "sqlite",
            "SUPERVISION_FUENTES_HABILITADAS": "",
            "SUPERVISION_IA_PROVEEDOR": "ninguno",
            "SUPERVISION_PG_PUERTO": "1",
            "SUPERVISION_INTERVALO_INSTANTANEAS": "900",
        }
    )
    from app import config, main

    importlib.reload(config)
    importlib.reload(main)
    (tmp_path / "doc").mkdir()
    documento = docx.Document()
    documento.add_paragraph("Acta de inicio del contrato de prueba")
    documento.save(str(tmp_path / "doc" / "acta de inicio.docx"))
    monkeypatch.chdir(tmp_path)
    try:
        with TestClient(main.aplicacion) as cliente:
            yield cliente, main
    finally:
        for clave, valor in anteriores.items():
            if valor is None:
                os.environ.pop(clave, None)
            else:
                os.environ[clave] = valor
        importlib.reload(config)
        importlib.reload(main)


def test_varios_analisis_seguidos_dejan_una_sola_instantanea(cliente_con_cadencia) -> None:
    """Antes cada análisis recomprimía el proyecto entero; ahora el paquete se espacia."""
    cliente, main = cliente_con_cadencia

    for _ in range(3):
        ejemplo = cliente.post("/api/expedientes/ejemplo")
        assert ejemplo.status_code == 200
        analisis = cliente.post(f"/api/expedientes/{ejemplo.json()['expediente']}/analizar")
        assert analisis.status_code == 200
    assert main._respaldo_en_segundo_plano.esperar(120) is True

    assert len(_instantaneas(main.respaldos)) == 1


def test_el_supervisor_siempre_obtiene_la_instantanea_que_pide(cliente_con_cadencia) -> None:
    """La cadencia no alcanza al botón «Crear instantánea»."""
    cliente, main = cliente_con_cadencia
    ejemplo = cliente.post("/api/expedientes/ejemplo")
    cliente.post(f"/api/expedientes/{ejemplo.json()['expediente']}/analizar")
    assert main._respaldo_en_segundo_plano.esperar(120) is True
    assert len(_instantaneas(main.respaldos)) == 1

    for _ in range(2):
        respuesta = cliente.post("/api/respaldos/crear")
        assert respuesta.status_code == 200
        assert respuesta.json()["disponible"] is True

    assert len(_instantaneas(main.respaldos)) == 3
