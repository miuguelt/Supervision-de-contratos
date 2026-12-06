"""Caché en disco de la vista previa: cuándo sirve lo guardado y cuándo no.

La caché es la razón por la que abrir un documento ya visto pasa de segundos a milisegundos,
incluso después de reiniciar el servidor. Lo que se prueba aquí es cuándo se niega a servir,
porque una caché que entrega un resultado viejo es peor que no tener caché.
"""

from __future__ import annotations

import json
import os

import pytest

from app.servicios import cache_vista_previa as cache
from app.servicios.vista_previa import generar_vista_previa

FACTURA = (
    b"<?xml version='1.0' encoding='UTF-8'?>"
    b"<Invoice><ID>FE-900</ID><IssueDate>2026-03-01</IssueDate>"
    b"<LegalMonetaryTotal><PayableAmount>1500000.00</PayableAmount></LegalMonetaryTotal>"
    b"</Invoice>"
)


@pytest.fixture
def carpeta_cache(tmp_path, monkeypatch):
    """Apunta la caché a una carpeta temporal: nunca se escribe en la del equipo."""
    destino = tmp_path / "cache-vistas"
    monkeypatch.setenv("SUPERVISION_CACHE_VISTAS", str(destino))
    return destino


@pytest.fixture
def archivo(tmp_path):
    ruta = tmp_path / "factura.xml"
    ruta.write_bytes(FACTURA)
    return str(ruta)


def test_lo_guardado_se_vuelve_a_servir_tal_cual(carpeta_cache, archivo) -> None:
    primera = generar_vista_previa(archivo, "factura")

    assert cache.leer_vista(archivo) is not None
    assert generar_vista_previa(archivo, "factura") == primera


def test_la_entrada_se_nombra_por_el_contenido_y_no_por_la_ruta(
    carpeta_cache, archivo, tmp_path
) -> None:
    """El mismo documento cargado en otra carpeta del almacén reutiliza la vista."""
    generar_vista_previa(archivo, "factura")
    copia = tmp_path / "otra-carpeta" / "factura-renombrada.xml"
    copia.parent.mkdir()
    copia.write_bytes(FACTURA)

    guardada = cache.leer_vista(str(copia))

    assert guardada is not None
    assert "paginas" in guardada


def test_un_archivo_cambiado_no_reutiliza_la_vista_anterior(carpeta_cache, archivo) -> None:
    generar_vista_previa(archivo, "factura")
    with open(archivo, "wb") as destino:
        destino.write(FACTURA.replace(b"FE-900", b"FE-901"))

    assert cache.leer_vista(archivo) is None


def test_otra_version_de_la_cache_se_descarta(carpeta_cache, archivo, monkeypatch) -> None:
    """Al cambiar los extractores se sube la versión y lo viejo deja de servirse."""
    generar_vista_previa(archivo, "factura")
    monkeypatch.setattr(cache, "VERSION_CACHE_VISTA", cache.VERSION_CACHE_VISTA + 1)

    assert cache.leer_vista(archivo) is None


def test_el_tipo_que_eligio_el_supervisor_manda_sobre_lo_guardado(
    carpeta_cache, archivo
) -> None:
    """El tipo y su procedencia los fija quien pide la vista, no la caché."""
    generar_vista_previa(archivo, "factura")

    como_contrato = generar_vista_previa(archivo, "contrato")

    assert como_contrato["tipo"] == "contrato"
    assert (como_contrato["fuente"] or {}).get("tipo") == "contrato"
    with open(_entradas(carpeta_cache)[0], encoding="utf-8") as entrada:
        guardado = json.load(entrada)
    assert "tipo" not in guardado["vista"], "el tipo no se guarda: depende de quién pregunta"


def test_con_la_cache_apagada_no_se_escribe_nada(archivo, monkeypatch, tmp_path) -> None:
    destino = tmp_path / "no-deberia-existir"
    monkeypatch.setenv("SUPERVISION_CACHE_VISTAS", "")

    generar_vista_previa(archivo, "factura")

    assert cache.leer_vista(archivo) is None
    assert not destino.exists()


def test_una_vista_demasiado_grande_no_se_guarda(carpeta_cache, archivo, monkeypatch) -> None:
    monkeypatch.setattr(cache, "MAX_BYTES_ENTRADA", 10)

    assert cache.escribir_vista(archivo, {"paginas": [{"texto": "x" * 1000}]}) is False
    assert cache.leer_vista(archivo) is None


def test_un_archivo_que_no_existe_no_rompe_nada(carpeta_cache, tmp_path) -> None:
    fantasma = str(tmp_path / "no-esta.xml")

    assert cache.leer_vista(fantasma) is None
    assert cache.escribir_vista(fantasma, {"paginas": []}) is False


def test_una_entrada_ilegible_se_trata_como_ausente(carpeta_cache, archivo) -> None:
    generar_vista_previa(archivo, "factura")
    with open(_entradas(carpeta_cache)[0], "w", encoding="utf-8") as entrada:
        entrada.write("{esto no es json")

    assert cache.leer_vista(archivo) is None


def _entradas(carpeta) -> list[str]:
    """Rutas de las entradas escritas bajo la carpeta de caché."""
    encontradas: list[str] = []
    for raiz, _, nombres in os.walk(carpeta):
        encontradas.extend(
            os.path.join(raiz, nombre) for nombre in nombres if nombre.endswith(".json")
        )
    return encontradas
