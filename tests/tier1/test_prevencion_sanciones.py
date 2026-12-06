"""Tier 1 — evaluación preventiva de riesgos sancionatorios en dominio puro."""

from __future__ import annotations

import pytest

from app.dominio.fuentes_documentales import CATALOGO_FUENTES, cobertura
from app.dominio.modelos import (
    Certeza,
    DocumentoExpediente,
    EstadoResaltado,
    Evidencia,
    Expediente,
    Hallazgo,
    InformeSupervision,
    Obligacion,
    Origen,
    Perspectiva,
    Severidad,
    TipoDocumento,
)
from app.dominio.plan_accion import plan_de_accion
from app.dominio.prevencion_sanciones import (
    RiesgoSancion,
    evaluar_riesgos_sancion,
)

pytestmark = pytest.mark.tier1


def _hallazgo(
    regla: str,
    severidad: Severidad,
    recomendacion: str = "Corregir soporte antes de firmar.",
    certeza: Certeza = Certeza.VERIFICADO,
    documento: str = "",
) -> Hallazgo:
    evidencias = (
        (Evidencia(origen=Origen(documento=documento, pagina=2), texto="Cita de prueba"),)
        if documento
        else ()
    )
    return Hallazgo(
        regla=regla,
        perspectiva=Perspectiva.LEGAL,
        severidad=severidad,
        titulo=f"Regla {regla}",
        descripcion=f"Detalle {regla}.",
        recomendacion=recomendacion,
        certeza=certeza,
        evidencias=evidencias,
    )


def test_riesgo_critico_por_hallazgo_alto_prioriza_al_inicio_y_cita_documento() -> None:
    expediente = Expediente(
        numero_contrato="CO1.PCCNTR.10147763",
        documentos=(
            DocumentoExpediente("contrato.pdf", TipoDocumento.CONTRATO),
            DocumentoExpediente("factura_1.xml", TipoDocumento.FACTURA),
        ),
    )
    estados = cobertura(expediente, InformeSupervision())
    hallazgos = (
        _hallazgo(
            "LG-07",
            Severidad.ALTA,
            "No autorizar el pago sin planilla PILA vigente.",
            documento="factura_1.xml",
        ),
    )

    riesgos = evaluar_riesgos_sancion(hallazgos, estados, expediente, InformeSupervision())
    assert len(riesgos) == 6
    assert isinstance(riesgos[0], RiesgoSancion)
    assert riesgos[0].identificador == "SAN-01"
    assert riesgos[0].nivel == "critico"
    assert "factura_1.xml" in riesgos[0].documentos_relacionados
    assert "No autorizar el pago" in riesgos[0].recomendacion_preventiva
    assert "Ley 828 de 2003" in riesgos[0].norma


def test_riesgo_alto_por_hallazgo_medio_y_por_faltante_en_ejecucion() -> None:
    expediente = Expediente(
        numero_contrato="CO1.PCCNTR.999",
        documentos=(DocumentoExpediente("contrato.pdf", TipoDocumento.CONTRATO),),
    )
    informe = InformeSupervision(
        obligaciones=(
            Obligacion(
                numero=1,
                texto="Entregar bienes",
                actividad="Entregado",
                resaltado=EstadoResaltado.NINGUNO,
            ),
        )
    )
    estados = cobertura(expediente, informe)
    hallazgos = (
        _hallazgo("LG-17", Severidad.MEDIA, "Iniciar trámite de liquidación bilateral."),
    )

    riesgos = {
        r.identificador: r
        for r in evaluar_riesgos_sancion(hallazgos, estados, expediente, informe)
    }
    assert riesgos["SAN-06"].nivel == "alto"
    assert "Iniciar trámite de liquidación" in riesgos["SAN-06"].recomendacion_preventiva
    # En ejecución sin póliza cargada ni diligenciada, SAN-03 queda alto por faltante obligatorio.
    assert riesgos["SAN-03"].nivel == "alto"
    assert "Pólizas de garantía" in riesgos["SAN-03"].diagnostico


def test_expediente_precontractual_marca_preventivo_y_no_alarma_como_critico() -> None:
    expediente = Expediente(
        documentos=(DocumentoExpediente("estudios_previos.pdf", TipoDocumento.ESTUDIOS_PREVIOS),)
    )
    estados = cobertura(expediente, InformeSupervision())
    hallazgos = (
        _hallazgo(
            "LG-08",
            Severidad.INFORMATIVA,
            "Verificar antecedentes en portales oficiales.",
            certeza=Certeza.SIN_VERIFICAR,
        ),
        _hallazgo("LG-13", Severidad.INFORMATIVA, "Diligenciar el informe cuando inicie ejecución."),
    )

    riesgos = {
        r.identificador: r
        for r in evaluar_riesgos_sancion(hallazgos, estados, expediente, InformeSupervision())
    }
    assert riesgos["SAN-01"].nivel == "preventivo"
    assert riesgos["SAN-01"].requiere_verificacion_manual is True
    assert riesgos["SAN-05"].nivel == "preventivo"
    assert riesgos["SAN-03"].nivel == "preventivo"


def test_expediente_completo_y_sin_hallazgos_marca_frentes_controlados() -> None:
    expediente = Expediente(
        numero_contrato="CO1.PCCNTR.7891056",
        documentos=tuple(DocumentoExpediente(f.nombre, f.tipo) for f in CATALOGO_FUENTES),
    )
    informe = InformeSupervision()
    estados = cobertura(expediente, informe)

    plan = plan_de_accion((), estados, expediente, informe)
    assert len(plan.riesgos_sancion) == 6
    assert all(r.nivel == "controlado" for r in plan.riesgos_sancion)
    assert all(not r.requiere_verificacion_manual for r in plan.riesgos_sancion)
