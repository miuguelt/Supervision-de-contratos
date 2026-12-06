"""Tier 1 — catálogo de reglas.

El catálogo es el contrato entre el dominio y el resto del sistema: la interfaz lo recorre
para mostrar la leyenda y el servicio lo ejecuta completo. Estas pruebas vigilan tres cosas:
que toda regla esté bien declarada, que el orden de los hallazgos sea estable y que un
expediente vacío no produzca ninguna alarma.
"""

from __future__ import annotations

import pytest

from app.dominio.modelos import Expediente, InformeSupervision, Perspectiva, Severidad
from app.dominio.reglas.base import ContextoAnalisis
from app.dominio.reglas.catalogo import (
    CATALOGO,
    evaluar,
    regla,
    reglas_por_perspectiva,
    resumen,
    resumen_por_perspectiva,
)

pytestmark = pytest.mark.tier1

PREFIJOS = {
    Perspectiva.LEGAL: "LG-",
    Perspectiva.INGENIERIA: "IN-",
    Perspectiva.PRECIOS: "PR-",
    Perspectiva.FINANCIERA: "FI-",
}


def test_todas_las_reglas_estan_bien_declaradas() -> None:
    for definicion in CATALOGO:
        assert definicion.identificador.startswith(PREFIJOS[definicion.perspectiva])
        assert definicion.titulo.strip()
        assert definicion.fundamento.strip(), f"{definicion.identificador} sin fundamento"
        assert callable(definicion.evaluador)


def test_los_identificadores_no_se_repiten() -> None:
    identificadores = [definicion.identificador for definicion in CATALOGO]
    assert len(identificadores) == len(set(identificadores))


def test_hay_reglas_en_las_cuatro_perspectivas() -> None:
    for perspectiva in Perspectiva:
        assert reglas_por_perspectiva(perspectiva), f"sin reglas para {perspectiva.value}"


def test_buscar_una_regla_por_identificador() -> None:
    assert regla("PR-04").perspectiva is Perspectiva.PRECIOS
    with pytest.raises(KeyError):
        regla("XX-99")


def test_un_expediente_vacio_no_produce_alarmas() -> None:
    hallazgos = evaluar(ContextoAnalisis(expediente=Expediente()))
    assert hallazgos == ()
    assert resumen(hallazgos) == {"alta": 0, "media": 0, "informativa": 0}


def test_el_orden_de_los_hallazgos_es_estable(expediente_minimo, informe_diligenciado) -> None:
    contexto = ContextoAnalisis(expediente=expediente_minimo, informe=informe_diligenciado)
    primera = evaluar(contexto)
    segunda = evaluar(contexto)

    assert [h.regla for h in primera] == [h.regla for h in segunda]
    severidades = [h.severidad for h in primera]
    orden = {Severidad.ALTA: 0, Severidad.MEDIA: 1, Severidad.INFORMATIVA: 2}
    assert severidades == sorted(severidades, key=lambda s: orden[s])


def test_los_resumenes_cuentan_todo_lo_hallado(expediente_minimo) -> None:
    hallazgos = evaluar(
        ContextoAnalisis(expediente=expediente_minimo, informe=InformeSupervision())
    )
    assert sum(resumen(hallazgos).values()) == len(hallazgos)
    assert sum(resumen_por_perspectiva(hallazgos).values()) == len(hallazgos)


def test_cada_modalidad_tiene_un_nombre_legible() -> None:
    from app.dominio.modelos import ModalidadSeleccion, nombre_modalidad

    for modalidad in ModalidadSeleccion:
        legible = nombre_modalidad(modalidad)
        assert legible
        assert "_" not in legible
    assert nombre_modalidad(ModalidadSeleccion.MINIMA_CUANTIA) == "mínima cuantía"
