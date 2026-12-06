"""Tier 1 — catálogo de fuentes documentales.

Verifica que cada dato del informe tenga un documento de origen identificado, y que la
cobertura de un expediente diga con exactitud qué falta y para qué.
"""

from __future__ import annotations

import pytest

from app.dominio.fuentes_documentales import (
    CAMPOS_DEL_SUPERVISOR,
    CATALOGO_FUENTES,
    SECCION_ANTECEDENTES,
    SECCION_AVANCE,
    SECCION_GARANTIAS,
    SECCION_OBLIGACIONES,
    SECCION_SEGURIDAD_SOCIAL,
    SECCION_SIGA,
    Etapa,
    cobertura,
    faltantes,
    fuente_de_campo,
)
from datetime import date

from app.dominio.modelos import (
    AporteSeguridadSocial,
    Campo,
    CertificadoAntecedente,
    DocumentoExpediente,
    Expediente,
    Garantia,
    InformeSupervision,
    Obligacion,
    RegistroFinanciero,
    SoporteEjecucion,
    TipoDocumento,
)

pytestmark = pytest.mark.tier1

SECCIONES = (
    SECCION_GARANTIAS,
    SECCION_OBLIGACIONES,
    SECCION_SIGA,
    SECCION_AVANCE,
    SECCION_SEGURIDAD_SOCIAL,
    SECCION_ANTECEDENTES,
)


def expediente_con(*tipos: TipoDocumento) -> Expediente:
    return Expediente(documentos=tuple(DocumentoExpediente(f"{t.value}.pdf", t) for t in tipos))


def test_cada_campo_del_formato_tiene_origen_o_es_del_supervisor() -> None:
    for rotulo in InformeSupervision().campos_generales():
        if rotulo in CAMPOS_DEL_SUPERVISOR:
            continue
        assert fuente_de_campo(rotulo) is not None, f"Sin fuente para {rotulo}"


def test_cada_seccion_del_formato_tiene_origen() -> None:
    for seccion in SECCIONES:
        assert fuente_de_campo(seccion) is not None, f"Sin fuente para {seccion}"


def test_cada_fuente_dice_quien_la_expide_y_donde_conseguirla() -> None:
    tipos = [fuente.tipo for fuente in CATALOGO_FUENTES]
    assert len(tipos) == len(set(tipos))
    for fuente in CATALOGO_FUENTES:
        assert len(fuente.expide) > 10, fuente.nombre
        assert len(fuente.donde) > 30, fuente.nombre
        assert fuente.donde.rstrip().endswith("."), fuente.nombre
        if fuente.obligatorio_para_informe:
            assert fuente.campos, fuente.nombre


def test_un_campo_desconocido_no_tiene_fuente() -> None:
    assert fuente_de_campo("CAMPO INVENTADO") is None


def test_el_documento_de_la_etapa_mas_avanzada_manda() -> None:
    assert fuente_de_campo("PLAZO INICIAL DEL CONTRATO").tipo is TipoDocumento.CONTRATO
    assert fuente_de_campo("FECHA DE INICIO").etapa is Etapa.CONTRACTUAL
    assert fuente_de_campo(SECCION_AVANCE).tipo is TipoDocumento.FACTURA


def test_sin_informe_toda_fuente_ausente_deja_todos_sus_campos() -> None:
    estados = cobertura(Expediente())
    contrato = next(e for e in estados if e.fuente.tipo is TipoDocumento.CONTRATO)
    assert contrato.presente is False
    assert contrato.campos_pendientes == contrato.fuente.campos


def test_el_expediente_precontractual_pide_los_documentos_de_ejecucion() -> None:
    """Caso del expediente real MC-RS-CGAO-032-2026: tiene el proceso, no el contrato."""
    expediente = expediente_con(
        TipoDocumento.EXPORTACION_SECOP,
        TipoDocumento.ESTUDIOS_PREVIOS,
        TipoDocumento.CDP,
        TipoDocumento.INFORME_EVALUACION,
    )
    informe = InformeSupervision(
        objeto=Campo("Compra de materiales"),
        contratista=Campo("GRAN COMERCIALIZADORA DE SANTANDER SAS"),
        documento_contratista=Campo("901498034-6"),
    )

    faltan = {e.fuente.tipo: e.campos_pendientes for e in faltantes(cobertura(expediente, informe))}

    assert TipoDocumento.CONTRATO in faltan
    assert "CONTRATISTA" not in faltan[TipoDocumento.CONTRATO]  # ya está diligenciado
    assert "FECHA DE SUSCRIPCIÓN" in faltan[TipoDocumento.CONTRATO]
    assert faltan[TipoDocumento.POLIZA] == (SECCION_GARANTIAS,)
    assert TipoDocumento.EXPORTACION_SECOP not in faltan or SECCION_GARANTIAS not in faltan[TipoDocumento.EXPORTACION_SECOP]
    assert faltan[TipoDocumento.FACTURA] == (SECCION_AVANCE,)
    assert faltan[TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL] == (SECCION_SEGURIDAD_SOCIAL,)
    assert faltan[TipoDocumento.ANTECEDENTES] == (SECCION_ANTECEDENTES,)
    assert TipoDocumento.ESTUDIOS_PREVIOS not in faltan
    assert TipoDocumento.CDP not in faltan  # no es obligatorio para el formato


def test_un_informe_diligenciado_a_mano_deja_de_pedir_las_secciones() -> None:
    informe = InformeSupervision(
        garantias=(Garantia("GARANTÍA ÚNICA", numero_poliza="18-44-101114888"),),
        obligaciones=(Obligacion(1, "Entregar", actividad="Entregado"),),
        avance_financiero=(RegistroFinanciero(numero_factura="2210"),),
        seguridad_social=(AporteSeguridadSocial(planilla="123"),),
    )
    for campo in informe.campos_generales().values():
        campo.valor = "dato"

    faltan = {e.fuente.tipo: e.campos_pendientes for e in faltantes(cobertura(Expediente(), informe))}

    assert TipoDocumento.POLIZA not in faltan
    assert TipoDocumento.FACTURA not in faltan
    assert TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL not in faltan
    assert TipoDocumento.CONTRATO not in faltan
    # Los antecedentes y el sistema de gestión traen texto predeterminado: se siguen pidiendo.
    assert faltan[TipoDocumento.ANTECEDENTES] == (SECCION_ANTECEDENTES,)
    assert SECCION_SIGA in faltan[TipoDocumento.ACTA_RECIBO]


def test_una_garantia_sin_numero_de_poliza_sigue_pidiendo_el_documento() -> None:
    """Lo que el SECOP II publica del contrato no reemplaza a la póliza.

    La exportación del contrato trae la aseguradora y los amparos con su vigencia, pero el
    número de la póliza, el certificado y las fechas de expedición y aprobación solo están
    en el documento que expide la aseguradora. Mientras falte ese número, la sección de
    garantías sigue incompleta y el plan de acción tiene que decirlo.
    """
    informe = InformeSupervision(
        garantias=(Garantia("GARANTÍA ÚNICA DE CUMPLIMIENTO", aseguradora="Seguros mundial"),)
    )

    faltan = {e.fuente.tipo: e.campos_pendientes for e in faltantes(cobertura(Expediente(), informe))}

    assert faltan[TipoDocumento.POLIZA] == (SECCION_GARANTIAS,)
    assert TipoDocumento.EXPORTACION_SECOP not in faltan or SECCION_GARANTIAS not in faltan[TipoDocumento.EXPORTACION_SECOP]


def test_con_todos_los_documentos_no_falta_nada() -> None:
    expediente = expediente_con(*(fuente.tipo for fuente in CATALOGO_FUENTES))
    estados = cobertura(expediente, InformeSupervision())
    assert all(estado.presente for estado in estados)
    assert faltantes(estados) == ()


def test_antecedentes_y_siga_se_cubren_con_soportes_o_fechas() -> None:
    expediente = Expediente(
        antecedentes=(
            CertificadoAntecedente("fiscal", fecha=date(2026, 7, 29)),
            CertificadoAntecedente("disciplinario", fecha=date(2026, 7, 29)),
            CertificadoAntecedente("judicial", fecha=date(2026, 7, 29)),
            CertificadoAntecedente("medidas_correctivas", fecha=date(2026, 7, 29)),
        ),
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.INFORME_CONTRATISTA,
                items_siga=("1. Reporte fotográfico",),
            ),
        ),
    )
    faltan = {e.fuente.tipo: e.campos_pendientes for e in faltantes(cobertura(expediente, InformeSupervision()))}
    assert TipoDocumento.ANTECEDENTES not in faltan
    assert SECCION_SIGA not in faltan.get(TipoDocumento.ACTA_RECIBO, ())


def test_antecedentes_en_informe_con_cuatro_fechas_cubren_seccion() -> None:
    informe = InformeSupervision(
        antecedentes_verificados=(
            "Certificación de antecedentes fiscales - 29/07/2026",
            "Certificación de antecedentes penales - 29/07/2026",
            "Certificación de antecedentes disciplinarios - 29/07/2026",
            "Certificación de registro nacional de medidas correctivas - 29/07/2026",
        )
    )
    faltan = {e.fuente.tipo: e.campos_pendientes for e in faltantes(cobertura(Expediente(), informe))}
    assert TipoDocumento.ANTECEDENTES not in faltan


def test_catalogo_cita_los_items_numerados_de_secop_ii() -> None:
    textos_donde = " ".join(f.donde for f in CATALOGO_FUENTES)
    for marcador in (
        "Ítem 2. Conditions › Garantías del proveedor › Detalle",
        "Ítem 4. Attestation Documents",
        "Ítem 5. Contract Document",
        "Ítem 6. Budget Information",
        "Ítem 7. Contract Execution",
        "Ítem 8. Contract Versions",
        "Ítem 9. Non-Compliances",
    ):
        assert marcador in textos_donde
