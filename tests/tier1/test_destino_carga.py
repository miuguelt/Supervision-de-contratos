"""A qué contrato van los documentos recibidos."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.dominio.destino_carga import (
    CandidatoCompartido,
    CandidatoFusion,
    ContratoCandidato,
    NivelCoincidencia,
    elegir_destino,
    elegir_principal_fusion,
    evaluar_acceso_compartido,
    proceso_comparable,
)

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


def _compartido(
    clave: str,
    proceso: str = "",
    coincidencias: int = 0,
    total_contrato: int = 0,
    dia: int = 1,
) -> CandidatoCompartido:
    return CandidatoCompartido(
        identificador=clave,
        numero_proceso=proceso,
        coincidencias=coincidencias,
        total_documentos_contrato=total_contrato,
        actualizado=datetime(2026, 12, dia, tzinfo=timezone.utc),
    )


def test_evaluar_acceso_compartido_sin_coincidencias() -> None:
    res = evaluar_acceso_compartido([], PROCESO)
    assert res.nivel is NivelCoincidencia.NINGUNA
    assert res.analisis_id == ""

    res_sin_relacion = evaluar_acceso_compartido(
        [_compartido("otro", "MC-999", 0, 4)], PROCESO
    )
    assert res_sin_relacion.nivel is NivelCoincidencia.NINGUNA


def test_evaluar_acceso_compartido_mismo_proceso_fuerte_y_debil() -> None:
    # Mismo proceso + 2 documentos => FUERTE
    fuerte = evaluar_acceso_compartido(
        [_compartido("a", PROCESO, 2, 10)], PROCESO.lower()
    )
    assert fuerte.nivel is NivelCoincidencia.FUERTE
    assert fuerte.analisis_id == "a"
    assert fuerte.coincidencias == 2

    # Mismo proceso + 1 documento en contrato de 1 documento => FUERTE
    unico = evaluar_acceso_compartido(
        [_compartido("b", PROCESO, 1, 1)], PROCESO
    )
    assert unico.nivel is NivelCoincidencia.FUERTE
    assert unico.analisis_id == "b"

    # Mismo proceso + 0 documentos o 1 en contrato múltiple => DEBIL
    solo_num = evaluar_acceso_compartido(
        [_compartido("c", PROCESO, 0, 5)], PROCESO
    )
    assert solo_num.nivel is NivelCoincidencia.DEBIL
    assert solo_num.analisis_id == "c"

    uno_de_varios = evaluar_acceso_compartido(
        [_compartido("d", PROCESO, 1, 5)], PROCESO
    )
    assert uno_de_varios.nivel is NivelCoincidencia.DEBIL
    assert uno_de_varios.analisis_id == "d"


def test_evaluar_acceso_compartido_sin_numero_usa_cincuenta_por_ciento() -> None:
    fuerte = evaluar_acceso_compartido(
        [_compartido("a", PROCESO, 2, 4)], ""
    )
    assert fuerte.nivel is NivelCoincidencia.FUERTE
    assert fuerte.analisis_id == "a"

    fuerte_unico = evaluar_acceso_compartido(
        [_compartido("u", PROCESO, 1, 1)], ""
    )
    assert fuerte_unico.nivel is NivelCoincidencia.FUERTE

    debil_pocos = evaluar_acceso_compartido(
        [_compartido("b", PROCESO, 1, 4)], ""
    )
    assert debil_pocos.nivel is NivelCoincidencia.DEBIL
    assert debil_pocos.analisis_id == "b"

    debil_uno_de_dos = evaluar_acceso_compartido(
        [_compartido("c", PROCESO, 1, 2)], ""
    )
    assert debil_uno_de_dos.nivel is NivelCoincidencia.DEBIL


def test_evaluar_acceso_compartido_no_vincula_procesos_distintos_ni_vacio() -> None:
    # Dos procesos distintos conocidos no se vinculan automáticamente ni con coincidencias
    distintos = evaluar_acceso_compartido(
        [_compartido("a", "MC-1", 3, 3)], PROCESO
    )
    assert distintos.nivel is NivelCoincidencia.NINGUNA

    # Contrato sin documentos registrados no alcanza 50 %
    sin_docs = evaluar_acceso_compartido(
        [_compartido("vacio", PROCESO, 0, 0)], ""
    )
    assert sin_docs.nivel is NivelCoincidencia.NINGUNA


def test_evaluar_acceso_compartido_prioriza_fuerte_sobre_debil() -> None:
    res = evaluar_acceso_compartido(
        [
            _compartido("fuerte_nuevo", PROCESO, 2, 5, dia=5),
            _compartido("debil", PROCESO, 1, 5, dia=10),
            _compartido("fuerte_viejo", PROCESO, 2, 5, dia=1),
        ],
        PROCESO,
    )
    assert res.nivel is NivelCoincidencia.FUERTE
    assert res.analisis_id == "fuerte_nuevo"


def test_elegir_principal_fusion_prioriza_trabajo_completitud_y_recencia() -> None:
    assert elegir_principal_fusion([]) == ""
    c1 = CandidatoFusion("uno", 5, 2, False, datetime(2026, 12, 1, tzinfo=timezone.utc))
    c2 = CandidatoFusion("dos", 3, 1, True, datetime(2026, 11, 1, tzinfo=timezone.utc))
    c3 = CandidatoFusion("tres", 3, 1, True, datetime(2026, 12, 5, tzinfo=timezone.utc))
    c4 = CandidatoFusion(
        "cuatro",
        1,
        1,
        True,
        datetime(2026, 10, 1, tzinfo=timezone.utc),
        tiene_edicion_guardada=True,
    )
    assert elegir_principal_fusion([c1, c2]) == "dos"
    assert elegir_principal_fusion([c1, c2, c3]) == "tres"
    assert elegir_principal_fusion([c1, c2, c3, c4]) == "cuatro"
