"""El arnés avisa cuando el entorno está incompleto.

Seis pruebas de extracción de pólizas y de reconocimiento óptico fallan si el intérprete no
tiene los motores que `requirements.txt` declara, y sus mensajes parecen defectos del código:
un número de póliza mal leído, una fecha sin valor. El aviso de la primera línea de la corrida
existe para que nadie vuelva a perder el rato buscando el defecto donde no está, así que la
lista de dependencias que vigila también se verifica.
"""

from __future__ import annotations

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
