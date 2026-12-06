"""Tier 1 — plan de acción que se muestra al terminar el análisis."""

from __future__ import annotations

import pytest

from app.dominio.fuentes_documentales import CATALOGO_FUENTES, cobertura
from app.dominio.modelos import (
    Certeza,
    DetalleJustificacionModificacion,
    DocumentoExpediente,
    EstadoTramiteModificacion,
    Expediente,
    Hallazgo,
    InformeSupervision,
    Perspectiva,
    Severidad,
    TipoModificacion,
)
from app.dominio.plan_accion import (
    evaluar_semaforo_juridico,
    plan_de_accion,
    recomendaciones,
)

pytestmark = pytest.mark.tier1


def hallazgo(regla: str, severidad: Severidad, recomendacion: str = "Corregir.", certeza=Certeza.VERIFICADO):
    return Hallazgo(
        regla=regla,
        perspectiva=Perspectiva.PRECIOS,
        severidad=severidad,
        titulo=f"Título {regla}",
        descripcion="Descripción.",
        recomendacion=recomendacion,
        certeza=certeza,
    )


def test_agrupa_los_casos_de_una_misma_regla() -> None:
    resultado = recomendaciones(
        tuple(hallazgo("IN-01", Severidad.MEDIA) for _ in range(8))
    )
    assert len(resultado) == 1
    assert resultado[0].casos == 8


def test_ordena_de_lo_urgente_a_lo_informativo() -> None:
    resultado = recomendaciones(
        (
            hallazgo("LG-08", Severidad.INFORMATIVA),
            hallazgo("IN-01", Severidad.MEDIA),
            hallazgo("PR-04", Severidad.ALTA),
            hallazgo("IN-02", Severidad.MEDIA),
            hallazgo("IN-02", Severidad.MEDIA),
        )
    )
    assert [r.regla for r in resultado] == ["PR-04", "IN-02", "IN-01", "LG-08"]


def test_la_severidad_mas_alta_de_la_regla_manda() -> None:
    """Caso real: LG-03 sale alta por las ofertas sin evaluar y media por el único oferente."""
    resultado = recomendaciones(
        (hallazgo("LG-03", Severidad.MEDIA, "Documentar."), hallazgo("LG-03", Severidad.ALTA, "Verificar."))
    )
    assert resultado[0].severidad is Severidad.ALTA
    assert resultado[0].accion == "Verificar."


def test_marca_lo_que_requiere_comprobacion_manual() -> None:
    resultado = recomendaciones(
        (
            hallazgo("LG-08", Severidad.INFORMATIVA, certeza=Certeza.SIN_VERIFICAR),
            hallazgo("PR-04", Severidad.ALTA),
        )
    )
    por_regla = {r.regla: r for r in resultado}
    assert por_regla["LG-08"].por_verificar is True
    assert por_regla["PR-04"].por_verificar is False


def test_un_hallazgo_sin_recomendacion_no_genera_accion() -> None:
    assert recomendaciones((hallazgo("PR-06", Severidad.INFORMATIVA, "  "),)) == ()


def test_el_plan_del_expediente_precontractual_no_esta_listo() -> None:
    plan = plan_de_accion(
        (hallazgo("PR-04", Severidad.ALTA),), cobertura(Expediente(), InformeSupervision())
    )
    nombres = [e.fuente.nombre for e in plan.documentos_faltantes]
    assert "Contrato firmado" in nombres
    assert plan.listo_para_firmar is False


def test_sin_faltantes_ni_urgencias_el_informe_esta_listo() -> None:
    expediente = Expediente(
        documentos=tuple(DocumentoExpediente(f.nombre, f.tipo) for f in CATALOGO_FUENTES)
    )
    plan = plan_de_accion(
        (hallazgo("IN-03", Severidad.INFORMATIVA),), cobertura(expediente, InformeSupervision())
    )
    assert plan.documentos_faltantes == ()
    assert plan.listo_para_firmar is True


def test_un_hallazgo_urgente_impide_firmar_aunque_esten_los_documentos() -> None:
    expediente = Expediente(
        documentos=tuple(DocumentoExpediente(f.nombre, f.tipo) for f in CATALOGO_FUENTES)
    )
    plan = plan_de_accion((hallazgo("PR-04", Severidad.ALTA),), cobertura(expediente))
    assert plan.listo_para_firmar is False


def test_conserva_acciones_adicionales_distintas_dentro_de_la_misma_regla() -> None:
    resultado = recomendaciones(
        (
            hallazgo("LG-07", Severidad.ALTA, "Consultar los cuatro antecedentes."),
            hallazgo("LG-07", Severidad.ALTA, "Adjuntar la planilla PILA vigente."),
            hallazgo("LG-07", Severidad.MEDIA, "Renovar certificados."),
        )
    )
    assert len(resultado) == 1
    assert resultado[0].accion == "Consultar los cuatro antecedentes."
    assert resultado[0].acciones_adicionales == (
        "Adjuntar la planilla PILA vigente.",
        "Renovar certificados.",
    )


def test_semaforo_juridico_refleja_estados_bloqueado_precaucion_pendiente_y_viable() -> None:
    exp_pre = Expediente(
        documentos=tuple(DocumentoExpediente(f.nombre, f.tipo) for f in CATALOGO_FUENTES[:2])
    )
    inf_previo = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            estado_tramite=EstadoTramiteModificacion.SOLICITUD_PREVIA,
        )
    )
    hallazgos_mix = (
        hallazgo("LG-16", Severidad.ALTA, "Falta RP."),
        hallazgo("FI-07", Severidad.MEDIA, "Excede tope.", certeza=Certeza.SIN_VERIFICAR),
        hallazgo("LG-17", Severidad.MEDIA, "Vence pronto."),
    )
    criterios = {
        c.identificador: c
        for c in evaluar_semaforo_juridico(hallazgos_mix, exp_pre, inf_previo)
    }
    assert criterios["ejecucion"].estado == "bloqueado"
    assert criterios["pago"].estado == "pendiente"
    assert criterios["modificacion"].estado == "precaucion"
    assert criterios["sancionatorio"].estado == "viable"
    assert criterios["liquidacion"].estado == "precaucion"

    criterios_viables = {
        c.identificador: c
        for c in evaluar_semaforo_juridico((), Expediente(numero_contrato="CO1.PCCNTR.1"), InformeSupervision())
    }
    assert criterios_viables["ejecucion"].estado == "viable"
    assert criterios_viables["pago"].estado == "viable"
    assert criterios_viables["modificacion"].estado == "pendiente"
