"""El arnés avisa cuando el entorno está incompleto.

Seis pruebas de extracción de pólizas y de reconocimiento óptico fallan si el intérprete no
tiene los motores que `requirements.txt` declara, y sus mensajes parecen defectos del código:
un número de póliza mal leído, una fecha sin valor. El aviso de la primera línea de la corrida
existe para que nadie vuelva a perder el rato buscando el defecto donde no está, así que la
lista de dependencias que vigila también se verifica.
"""

from __future__ import annotations

import sys

import pytest

from tests import conftest


def test_vigila_las_dependencias_opticas_que_el_codigo_importa() -> None:
    paquetes = {paquete for _, paquete in conftest.DEPENDENCIAS_DECLARADAS}

    assert paquetes == {"rapidocr-onnxruntime", "opencv-python", "zxing-cpp"}


def test_cada_dependencia_vigilada_esta_declarada_en_requirements() -> None:
    import os

    ruta = os.path.join(conftest.RAIZ, "requirements.txt")
    with open(ruta, encoding="utf-8") as archivo:
        declarado = archivo.read().lower()

    for _, paquete in conftest.DEPENDENCIAS_DECLARADAS:
        assert f"\n{paquete}==" in f"\n{declarado}", paquete


def test_el_modulo_que_se_busca_corresponde_al_paquete() -> None:
    """Un nombre de módulo mal escrito haría creer que falta algo instalado."""
    import importlib.util

    for modulo, paquete in conftest.DEPENDENCIAS_DECLARADAS:
        if importlib.util.find_spec(modulo) is None:
            pytest.skip(f"{paquete} no está instalado en este intérprete")

    assert conftest._dependencias_ausentes() == ()


def test_un_modulo_inexistente_se_reporta_como_ausente(monkeypatch) -> None:
    monkeypatch.setattr(
        conftest,
        "DEPENDENCIAS_DECLARADAS",
        (("modulo_que_no_existe_en_ninguna_parte", "paquete-inventado"),),
    )

    assert conftest._dependencias_ausentes() == ("paquete-inventado",)


def test_la_base_el_almacen_y_los_respaldos_apuntan_fuera_del_proyecto() -> None:
    """Ninguna prueba debe poder escribir en los datos reales del supervisor.

    Antes bastaba con que un módulo restaurara las variables de entorno y recargara
    ``app.main`` para que el módulo quedara apuntando a la base del equipo. Ahora las
    variables se apartan antes de recoger las pruebas, así que «lo que había» también es
    temporal.
    """
    import os

    raiz = os.path.abspath(conftest.RAIZ)
    for variable in (
        "SUPERVISION_SQLITE_RUTA",
        "SUPERVISION_ALMACEN",
        "SUPERVISION_RESPALDOS",
    ):
        valor = os.environ.get(variable, "")
        assert valor, f"{variable} debería estar apartada durante las pruebas"
        assert not os.path.abspath(valor).startswith(raiz), f"{variable} apunta a {valor}"


def test_la_carpeta_apartada_queda_registrada_para_borrarse() -> None:
    import os

    base = os.environ.get("SUPERVISION_PRUEBAS_BASE", "")

    assert base, "la carpeta de la sesión debería estar registrada"
    assert os.path.isdir(base)


def test_con_xdist_cada_trabajador_usa_un_hilo_y_respeta_lo_ya_fijado() -> None:
    entorno = {"PYTEST_XDIST_WORKER": "gw0", "OMP_NUM_THREADS": "3"}

    conftest._moderar_la_carga(entorno, "linux")

    assert entorno["OMP_NUM_THREADS"] == "3"
    assert entorno["OPENBLAS_NUM_THREADS"] == "1"
    assert entorno["OPENCV_FOR_THREADS_NUM"] == "1"


def test_sin_xdist_no_se_limitan_los_hilos() -> None:
    entorno: dict[str, str] = {}

    conftest._moderar_la_carga(entorno, "linux")

    assert entorno == {}


@pytest.mark.skipif(sys.platform != "win32", reason="El ahorro de energía es de Windows.")
def test_la_prioridad_reducida_no_activa_el_ahorro_de_energia() -> None:
    """Con el ahorro activo, las mismas pruebas tardaban el triple y el push se vencía."""
    import ctypes

    nucleo = ctypes.WinDLL("kernel32")
    nucleo.GetCurrentProcess.restype = ctypes.c_void_p
    nucleo.GetPriorityClass.argtypes = (ctypes.c_void_p,)
    nucleo.GetProcessInformation.argtypes = (
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_ulong,
    )
    proceso = nucleo.GetCurrentProcess()
    estado = (ctypes.c_ulong * 3)(1, 0, 0)

    assert nucleo.GetPriorityClass(proceso) == 0x00004000
    if not nucleo.GetProcessInformation(proceso, 4, estado, ctypes.sizeof(estado)):
        pytest.skip("Esta versión de Windows no informa el ahorro de energía.")
    assert (estado[1], estado[2]) == (1, 0)


def test_sin_expediente_de_muestra_la_prueba_se_omite(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(conftest, "CARPETA_MUESTRA", str(tmp_path / "doc"))
    with pytest.raises(pytest.skip.Exception):
        conftest.exigir_expediente_de_muestra()

    (tmp_path / "doc").mkdir()
    conftest.exigir_expediente_de_muestra()
