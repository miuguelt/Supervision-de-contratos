"""A qué contrato van los documentos recibidos."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.dominio.destino_carga import ContratoCandidato, elegir_destino, proceso_comparable

pytestmark = pytest.mark.tier1

PROCESO = "MC-RS-CGAO-032-2026"


def _contrato(clave: str, proceso: str = "", coincidencias: int = 0, dia: int = 1):
    fecha = datetime(2026, 12, dia, tzinfo=timezone.utc)
    return ContratoCandidato(clave, proceso, coincidencias, fecha)


def test_el_proceso_se_compara_sin_espacios_ni_mayusculas() -> None:
    assert proceso_comparable(" mc-rs-cgao -032- 2026 ") == PROCESO
    assert proceso_comparable("") == ""


def test_sin_contratos_guardados_es_uno_nuevo() -> None:
    assert elegir_destino([], PROCESO, 3) == ""


def test_el_mismo_proceso_continua_aunque_no_comparta_archivos() -> None:
    candidatos = [_contrato("otro", "MC-1", 2), _contrato("mismo", PROCESO.lower())]
    assert elegir_destino(candidatos, PROCESO, 3) == "mismo"


@pytest.mark.parametrize(
    ("coincidencias", "total", "esperado"), [(0, 1, ""), (1, 3, ""), (1, 2, "a"), (3, 3, "a")]
)
def test_sin_numero_decide_la_mitad_de_los_archivos(coincidencias, total, esperado) -> None:
    assert elegir_destino([_contrato("a", PROCESO, coincidencias)], "", total) == esperado


def test_un_contrato_de_otro_proceso_debe_tener_todos_los_archivos() -> None:
    assert elegir_destino([_contrato("a", "MC-1", 2)], PROCESO, 3) == ""
    assert elegir_destino([_contrato("a", "MC-1", 3)], PROCESO, 3) == "a"


def test_un_borrador_sin_numero_se_reconoce_por_su_contenido() -> None:
    assert elegir_destino([_contrato("borrador", "", 2)], PROCESO, 3) == "borrador"


def test_en_empate_gana_el_de_mas_coincidencias_y_luego_el_mas_reciente() -> None:
    candidatos = [
        _contrato("viejo", PROCESO, 2, dia=1),
        _contrato("reciente", PROCESO, 2, dia=5),
        _contrato("vacio", PROCESO, 0, dia=9),
    ]
    assert elegir_destino(candidatos, PROCESO, 3) == "reciente"
