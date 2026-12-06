"""Tier 1 — reglas legales.

Los casos de referencia salen del expediente real: cuatro ofertas recibidas y una sola
evaluada, el acta del comité estructurador que cita el proceso 027 dentro del expediente del
032, y la cita de la «Ley 2022 del 2026» en la exportación del SECOP II.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    Amparo,
    AporteSeguridadSocial,
    Campo,
    CertificadoAntecedente,
    CertificadoDisponibilidad,
    Certeza,
    DatosPublicosSecop,
    DocumentoExpediente,
    FacturaExpediente,
    Garantia,
    GarantiaExigida,
    InformeSupervision,
    ModalidadSeleccion,
    Origen,
    Proponente,
    ProveedorSecop,
    RegistroFinanciero,
    Severidad,
    TipoDocumento,
)
from app.dominio.reglas.base import ContextoAnalisis, Umbrales, informe_sin_diligenciar
from app.dominio.reglas.legal import (
    lg_01_modalidad_contra_cuantia,
    lg_02_documentos_del_expediente,
    lg_03_pluralidad_de_oferentes,
    lg_04_cronograma,
    lg_05_disponibilidad_presupuestal,
    lg_06_garantias,
    lg_07_requisitos_de_pago,
    lg_08_inhabilidades,
    lg_09_facturacion_electronica,
    lg_10_publicidad,
    lg_11_coherencia_documental,
    lg_12_fechas_del_contrato,
    lg_13_informe_por_diligenciar,
)
from app.dominio.modelos import HitoCronograma

pytestmark = pytest.mark.tier1


def contexto(expediente, informe=None, **extra) -> ContextoAnalisis:
    return ContextoAnalisis(expediente=expediente, informe=informe, **extra)


# --------------------------------------------------------------------------------------
# LG-01
# --------------------------------------------------------------------------------------


def test_lg01_sin_menor_cuantia_configurada_no_afirma_nada(expediente_minimo) -> None:
    hallazgos = list(lg_01_modalidad_contra_cuantia(contexto(expediente_minimo)))
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert hallazgos[0].severidad is Severidad.INFORMATIVA


def test_lg01_detecta_la_modalidad_improcedente(expediente_minimo) -> None:
    umbrales = Umbrales(menor_cuantia_entidad=Decimal("100000000"))
    hallazgos = list(
        lg_01_modalidad_contra_cuantia(contexto(expediente_minimo, umbrales=umbrales))
    )
    assert hallazgos[0].severidad is Severidad.ALTA


def test_lg01_acepta_la_minima_cuantia_dentro_del_tope(expediente_minimo) -> None:
    umbrales = Umbrales(menor_cuantia_entidad=Decimal("200000000"))
    assert list(lg_01_modalidad_contra_cuantia(contexto(expediente_minimo, umbrales=umbrales))) == []


def test_lg01_solo_aplica_a_minima_cuantia(expediente_minimo) -> None:
    expediente_minimo.modalidad = ModalidadSeleccion.LICITACION_PUBLICA
    assert list(lg_01_modalidad_contra_cuantia(contexto(expediente_minimo))) == []


def test_lg01_sin_presupuesto_no_compara(expediente_minimo) -> None:
    expediente_minimo.presupuesto_oficial = None
    assert list(lg_01_modalidad_contra_cuantia(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# LG-02
# --------------------------------------------------------------------------------------


def test_lg02_lista_los_documentos_que_faltan(expediente_minimo) -> None:
    hallazgos = list(lg_02_documentos_del_expediente(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.ALTA
    assert "invitación pública" in hallazgos[0].descripcion
    assert "certificado de disponibilidad presupuestal" in hallazgos[0].descripcion


def test_lg02_reporta_los_documentos_sin_clasificar(expediente_minimo) -> None:
    expediente_minimo.documentos = expediente_minimo.documentos + tuple(
        DocumentoExpediente(f"raro{indice}.pdf", TipoDocumento.DESCONOCIDO, 1)
        for indice in range(6)
    )
    hallazgos = list(lg_02_documentos_del_expediente(contexto(expediente_minimo)))
    sin_clasificar = [h for h in hallazgos if h.certeza is Certeza.SIN_VERIFICAR]
    assert sin_clasificar
    assert "y otros." in sin_clasificar[0].descripcion


def test_lg02_usa_la_lista_general_para_otras_modalidades(expediente_minimo) -> None:
    expediente_minimo.modalidad = ModalidadSeleccion.CONTRATACION_DIRECTA
    hallazgos = list(lg_02_documentos_del_expediente(contexto(expediente_minimo)))
    assert "análisis del sector" in hallazgos[0].descripcion


def test_lg02_sin_documentos_calla(expediente_minimo) -> None:
    expediente_minimo.documentos = ()
    assert list(lg_02_documentos_del_expediente(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# LG-03
# --------------------------------------------------------------------------------------


def test_lg03_detecta_ofertas_sin_evaluar(expediente_minimo) -> None:
    """Caso real: el SECOP II registra cuatro ofertas y el consolidado evalúa una."""
    hallazgos = list(lg_03_pluralidad_de_oferentes(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.ALTA
    assert "4 ofertas recibidas" in hallazgos[0].descripcion
    assert any("único proponente" in h.descripcion for h in hallazgos)


def test_lg03_reporta_proceso_sin_oferta_habilitada(expediente_minimo) -> None:
    expediente_minimo.ofertas_recibidas = 2
    expediente_minimo.proponentes = (
        Proponente(nombre="A", resultado="RECHAZADO"),
        Proponente(nombre="B", resultado="RECHAZADO"),
    )
    hallazgos = list(lg_03_pluralidad_de_oferentes(contexto(expediente_minimo)))
    assert any("no tiene oferta habilitada" in h.descripcion for h in hallazgos)


def test_lg03_sin_proponentes_calla(expediente_minimo) -> None:
    expediente_minimo.proponentes = ()
    assert list(lg_03_pluralidad_de_oferentes(contexto(expediente_minimo))) == []


def test_lg03_con_varios_proponentes_evaluados_no_alerta(expediente_minimo) -> None:
    expediente_minimo.ofertas_recibidas = 2
    expediente_minimo.proponentes = (
        Proponente(nombre="A", resultado="CUMPLE"),
        Proponente(nombre="B", resultado="CUMPLE"),
    )
    assert list(lg_03_pluralidad_de_oferentes(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# LG-04
# --------------------------------------------------------------------------------------


def test_lg04_detecta_el_cronograma_desordenado(expediente_minimo) -> None:
    expediente_minimo.cronograma = (
        HitoCronograma("Publicación de la invitación", date(2026, 9, 24)),
        HitoCronograma("Presentación de Ofertas", date(2026, 9, 20)),
    )
    hallazgos = list(lg_04_cronograma(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "fuera de orden" in hallazgos[0].descripcion


def test_lg04_acepta_el_cronograma_en_orden(expediente_minimo) -> None:
    expediente_minimo.cronograma = (
        HitoCronograma("Publicación de la invitación", date(2026, 9, 24)),
        HitoCronograma("Presentación de Ofertas", date(2026, 9, 29)),
    )
    assert list(lg_04_cronograma(contexto(expediente_minimo))) == []


def test_lg04_necesita_al_menos_dos_hitos(expediente_minimo) -> None:
    expediente_minimo.cronograma = (HitoCronograma("Único", date(2026, 9, 24)),)
    assert list(lg_04_cronograma(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# LG-05
# --------------------------------------------------------------------------------------


def test_lg05_acepta_el_cdp_del_expediente_real(expediente_minimo) -> None:
    assert list(lg_05_disponibilidad_presupuestal(contexto(expediente_minimo))) == []


def test_lg05_reporta_el_cdp_insuficiente(expediente_minimo) -> None:
    expediente_minimo.cdp = CertificadoDisponibilidad(
        numero="8526", valor_total=Decimal("1000000"), saldo=Decimal("1000000"), rubro="36-02"
    )
    hallazgos = list(lg_05_disponibilidad_presupuestal(contexto(expediente_minimo)))
    assert len(hallazgos) == 2
    assert all(h.severidad is Severidad.ALTA for h in hallazgos)


def test_lg05_reporta_la_ausencia_del_cdp(expediente_minimo) -> None:
    expediente_minimo.cdp = None
    hallazgos = list(lg_05_disponibilidad_presupuestal(contexto(expediente_minimo)))
    assert "No se identificó certificado" in hallazgos[0].descripcion


def test_lg05_sin_documentos_ni_cdp_calla(expediente_minimo) -> None:
    expediente_minimo.cdp = None
    expediente_minimo.documentos = ()
    assert list(lg_05_disponibilidad_presupuestal(contexto(expediente_minimo))) == []


def test_lg05_reporta_el_cdp_sin_valor_legible(expediente_minimo) -> None:
    expediente_minimo.cdp = CertificadoDisponibilidad(numero="8526")
    hallazgos = list(lg_05_disponibilidad_presupuestal(contexto(expediente_minimo)))
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR


def test_lg05_reporta_el_cdp_sin_rubro(expediente_minimo) -> None:
    expediente_minimo.cdp = CertificadoDisponibilidad(
        numero="8526", valor_total=Decimal("17000000"), saldo=Decimal("17000000")
    )
    hallazgos = list(lg_05_disponibilidad_presupuestal(contexto(expediente_minimo)))
    assert any("no trae rubro" in h.descripcion for h in hallazgos)


# --------------------------------------------------------------------------------------
# LG-06 y LG-07
# --------------------------------------------------------------------------------------


def test_lg06_detecta_el_amparo_exigido_que_falta(expediente_minimo, informe_diligenciado) -> None:
    expediente_minimo.garantias_exigidas = (
        GarantiaExigida("Calidad y correcto funcionamiento de los bienes", Decimal("20")),
    )
    hallazgos = list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA
    assert "no reporta una póliza" in hallazgos[0].descripcion


def test_lg06_detecta_la_poliza_aprobada_despues_del_inicio(
    expediente_minimo, informe_diligenciado
) -> None:
    informe_diligenciado.garantias = (
        replace(informe_diligenciado.garantias[0], fecha_aprobacion=date(2026, 7, 1)),
    )
    hallazgos = list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado)))
    assert any("después del inicio del contrato" in h.descripcion for h in hallazgos)


def test_lg06_detecta_el_amparo_que_vence_antes(expediente_minimo, informe_diligenciado) -> None:
    garantia = informe_diligenciado.garantias[0]
    informe_diligenciado.garantias = (
        replace(
            garantia,
            amparos=(Amparo("Cumplimiento del contrato", date(2026, 6, 19), date(2026, 8, 1)),),
        ),
    )
    hallazgos = list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado)))
    assert any("antes de la terminación del contrato" in h.descripcion for h in hallazgos)


def test_lg06_no_juzga_un_informe_en_blanco(expediente_minimo) -> None:
    assert list(lg_06_garantias(contexto(expediente_minimo, InformeSupervision()))) == []
    assert list(lg_06_garantias(contexto(expediente_minimo, None))) == []


def test_lg06_ignora_amparos_sin_vigencia(expediente_minimo, informe_diligenciado) -> None:
    garantia = informe_diligenciado.garantias[0]
    informe_diligenciado.garantias = (
        replace(garantia, amparos=(Amparo("Cumplimiento del contrato"),)),
    )
    assert list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado))) == []


def test_lg06_detecta_valor_asegurado_insuficiente(expediente_minimo, informe_diligenciado) -> None:
    garantia = informe_diligenciado.garantias[0]
    informe_diligenciado.garantias = (
        replace(
            garantia,
            amparos=(
                Amparo(
                    "Cumplimiento del contrato",
                    date(2026, 6, 19),
                    date(2027, 6, 18),
                    Decimal("1000000"),
                ),
            ),
        ),
    )
    hallazgos = list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado)))
    assert len(hallazgos) == 1
    assert hallazgos[0].severidad is Severidad.ALTA
    assert "inferior al mínimo exigido" in hallazgos[0].descripcion


def test_lg06_acepta_tolerancia_de_un_peso(expediente_minimo, informe_diligenciado) -> None:
    garantia = informe_diligenciado.garantias[0]
    # 10 % de $112.090.000 = $11.209.000; $11.208.999 entra en la tolerancia de $1.
    informe_diligenciado.garantias = (
        replace(
            garantia,
            amparos=(
                Amparo(
                    "Cumplimiento del contrato",
                    date(2026, 6, 19),
                    date(2027, 6, 18),
                    Decimal("11208999"),
                ),
            ),
        ),
    )
    assert list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado))) == []


def test_lg07_exige_antecedentes_y_seguridad_social(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.antecedentes_verificados = ()
    informe_diligenciado.seguridad_social = ()
    hallazgos = list(lg_07_requisitos_de_pago(contexto(expediente_minimo, informe_diligenciado)))
    assert len(hallazgos) == 2
    assert all(h.severidad is Severidad.ALTA for h in hallazgos)


def test_lg07_exige_el_numero_de_planilla(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.seguridad_social = (AporteSeguridadSocial(periodo="Junio", planilla="  "),)
    hallazgos = list(lg_07_requisitos_de_pago(contexto(expediente_minimo, informe_diligenciado)))
    assert any("número de planilla" in h.descripcion for h in hallazgos)


def test_lg07_acepta_el_informe_completo(expediente_minimo, informe_diligenciado) -> None:
    assert list(lg_07_requisitos_de_pago(contexto(expediente_minimo, informe_diligenciado))) == []


def test_lg07_no_juzga_un_informe_en_blanco(expediente_minimo) -> None:
    assert list(lg_07_requisitos_de_pago(contexto(expediente_minimo, None))) == []
    assert list(lg_07_requisitos_de_pago(contexto(expediente_minimo, InformeSupervision()))) == []


def test_lg07_advierte_antecedentes_predeterminados_sin_fecha(
    expediente_minimo, informe_diligenciado
) -> None:
    informe_diligenciado.antecedentes_verificados = (
        "Certificación de antecedentes fiscales",
        "Certificación de antecedentes penales",
    )
    hallazgos = list(lg_07_requisitos_de_pago(contexto(expediente_minimo, informe_diligenciado)))
    assert len(hallazgos) == 1
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR


def test_lg03_no_advierte_unico_proponente_en_contratacion_directa(expediente_minimo) -> None:
    expediente_minimo.modalidad = ModalidadSeleccion.CONTRATACION_DIRECTA
    expediente_minimo.ofertas_recibidas = 1
    assert list(lg_03_pluralidad_de_oferentes(contexto(expediente_minimo))) == []


def test_lg06_empareja_amparos_equivalentes_y_advierte_falta_de_aprobacion(
    expediente_minimo, informe_diligenciado
) -> None:
    expediente_minimo.garantias_exigidas = (
        GarantiaExigida("Cumplimiento del contrato", Decimal("10")),
        GarantiaExigida("Calidad y correcto funcionamiento de los bienes", Decimal("20")),
    )
    informe_diligenciado.garantias = (
        Garantia(
            titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
            aseguradora="SEGUROS DEL ESTADO",
            numero_poliza="18-44-101114888",
            fecha_expedicion=date(2026, 6, 19),
            fecha_aprobacion=None,
            amparos=(
                Amparo("Cumplimiento", date(2026, 6, 19), date(2027, 6, 18), Decimal("11209000")),
                Amparo("Calidad de los bienes", date(2026, 6, 19), date(2027, 6, 18), Decimal("22418000")),
            ),
        ),
    )
    hallazgos = list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado)))
    assert len(hallazgos) == 1
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "no registra fecha de aprobación" in hallazgos[0].descripcion


# --------------------------------------------------------------------------------------
# LG-08 a LG-10
# --------------------------------------------------------------------------------------


def test_lg08_entrega_la_lista_sin_afirmar_resultado(expediente_minimo) -> None:
    hallazgos = list(lg_08_inhabilidades(contexto(expediente_minimo)))
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "no se consulta de forma automática" in hallazgos[0].descripcion


def test_lg08_sin_adjudicatario_calla(expediente_minimo) -> None:
    expediente_minimo.adjudicatario = ""
    assert list(lg_08_inhabilidades(contexto(expediente_minimo))) == []


def test_lg08_reporta_acreditados_con_fecha_y_pide_solo_faltantes(expediente_minimo) -> None:
    expediente_minimo.antecedentes = (
        CertificadoAntecedente("fiscal", "Contraloría", fecha=date(2026, 7, 29)),
        CertificadoAntecedente("disciplinario", "Procuraduría", fecha=date(2026, 7, 29)),
    )
    hallazgos = list(lg_08_inhabilidades(contexto(expediente_minimo)))
    assert len(hallazgos) == 1
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "están acreditados:" in hallazgos[0].descripcion
    assert "29/07/2026" in hallazgos[0].descripcion
    assert "boletín de responsables fiscales" in hallazgos[0].descripcion.split("Quedan por acreditar:")[0]
    assert "antecedentes judiciales" in hallazgos[0].descripcion.split("Quedan por acreditar:")[1]


def test_lg08_con_cuatro_antecedentes_sin_novedad_calla(expediente_minimo) -> None:
    expediente_minimo.antecedentes = (
        CertificadoAntecedente("fiscal", fecha=date(2026, 7, 29)),
        CertificadoAntecedente("disciplinario", fecha=date(2026, 7, 29)),
        CertificadoAntecedente("judicial", fecha=date(2026, 7, 29)),
        CertificadoAntecedente("medidas_correctivas", fecha=date(2026, 7, 29)),
    )
    assert list(lg_08_inhabilidades(contexto(expediente_minimo))) == []


def test_lg08_alerta_si_certificado_registra_novedad(expediente_minimo) -> None:
    expediente_minimo.antecedentes = (
        CertificadoAntecedente(
            "fiscal",
            fecha=date(2026, 7, 29),
            sin_novedad=False,
            origen=Origen("fiscal.pdf", 1),
        ),
    )
    hallazgos = list(lg_08_inhabilidades(contexto(expediente_minimo)))
    assert any(h.severidad is Severidad.ALTA and h.certeza is Certeza.VERIFICADO for h in hallazgos)


def test_lg09_exige_el_numero_de_factura(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.avance_financiero = (RegistroFinanciero(numero_factura=" "),)
    hallazgos = list(lg_09_facturacion_electronica(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA


def test_lg09_detecta_nit_emisor_y_adquirente_distintos(expediente_minimo) -> None:
    expediente_minimo.facturas = (
        FacturaExpediente(
            numero="FE-99",
            nit_emisor="800123456-7",
            nit_adquirente="900999999",
            origen=Origen("fe99.xml"),
        ),
        FacturaExpediente(
            numero="FE-100",
            nit_emisor="901498034-1",
            nit_adquirente="899999034-1",
        ),
    )
    hallazgos = list(lg_09_facturacion_electronica(contexto(expediente_minimo, None)))
    assert len(hallazgos) == 3
    assert all(h.severidad is Severidad.ALTA for h in hallazgos)
    assert "NIT emisor" in hallazgos[0].descripcion
    assert "NIT adquirente" in hallazgos[1].descripcion
    assert "901498034-1" in hallazgos[2].descripcion


def test_lg09_acepta_facturas_con_nit_del_contratista_y_sena(expediente_minimo) -> None:
    expediente_minimo.facturas = (
        FacturaExpediente(
            numero="FE-101",
            nit_emisor="901498034",
            nit_adquirente="899.999.034-1",
        ),
        FacturaExpediente(
            numero="FE-102",
            nit_emisor="901498034-6",
            nit_adquirente="899999034",
        ),
    )
    assert list(lg_09_facturacion_electronica(contexto(expediente_minimo, None))) == []


def test_lg09_acepta_el_pago_con_factura(expediente_minimo, informe_diligenciado) -> None:
    assert (
        list(lg_09_facturacion_electronica(contexto(expediente_minimo, informe_diligenciado))) == []
    )


def test_lg09_sin_informe_o_sin_pagos_calla(expediente_minimo) -> None:
    assert list(lg_09_facturacion_electronica(contexto(expediente_minimo, None))) == []
    assert (
        list(lg_09_facturacion_electronica(contexto(expediente_minimo, InformeSupervision()))) == []
    )


def test_lg10_exige_la_constancia_de_publicacion(expediente_minimo) -> None:
    expediente_minimo.documentos = (
        DocumentoExpediente("estudios.pdf", TipoDocumento.ESTUDIOS_PREVIOS, 42),
    )
    hallazgos = list(lg_10_publicidad(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.MEDIA


def test_lg10_acepta_el_expediente_con_constancia(expediente_minimo) -> None:
    assert list(lg_10_publicidad(contexto(expediente_minimo))) == []


def test_lg10_sin_documentos_calla(expediente_minimo) -> None:
    expediente_minimo.documentos = ()
    assert list(lg_10_publicidad(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# LG-11
# --------------------------------------------------------------------------------------


def test_lg11_detecta_el_documento_de_otro_proceso(expediente_minimo) -> None:
    """Caso real: el acta del comité estructurador cita el proceso 027."""
    textos = {
        "comite.pdf": (
            "DESIGNACIÓN DEL COMITÉ ESTRUCTURADOR MC RS CGAO 027 2026",
            "MC RSCGAO 027 2026 segunda mención del mismo número",
        )
    }
    hallazgos = list(lg_11_coherencia_documental(contexto(expediente_minimo, textos=textos)))
    assert len(hallazgos) == 1
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert hallazgos[0].evidencias


def test_lg11_detecta_la_cita_normativa_errada(expediente_minimo) -> None:
    """Caso real: la exportación del SECOP II cita la «Ley 2022 del 2026»."""
    textos = {"secop.pdf": ("Documentos tipo adoptados en virtud de la Ley 2022 del 2026",)}
    hallazgos = list(lg_11_coherencia_documental(contexto(expediente_minimo, textos=textos)))
    assert "esa ley es de 2020" in hallazgos[0].descripcion


def test_lg11_acepta_la_cita_correcta(expediente_minimo) -> None:
    textos = {"estudios.pdf": ("de acuerdo con la Ley 1150 de 2007 y la Ley 80 de 1993",)}
    assert list(lg_11_coherencia_documental(contexto(expediente_minimo, textos=textos))) == []


def test_lg11_detecta_el_nit_con_digito_errado(expediente_minimo) -> None:
    expediente_minimo.nit_adjudicatario = "901498034-1"
    hallazgos = list(lg_11_coherencia_documental(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.ALTA


def test_lg11_acepta_el_nit_correcto(expediente_minimo) -> None:
    assert list(lg_11_coherencia_documental(contexto(expediente_minimo))) == []


def test_lg11_sin_numero_de_proceso_no_compara(expediente_minimo) -> None:
    expediente_minimo.numero_proceso = ""
    expediente_minimo.nit_adjudicatario = ""
    textos = {"otro.pdf": ("MC-RS-CGAO-027-2026",)}
    assert list(lg_11_coherencia_documental(contexto(expediente_minimo, textos=textos))) == []


# --------------------------------------------------------------------------------------
# LG-12 y LG-13
# --------------------------------------------------------------------------------------


def test_lg12_detecta_la_terminacion_anterior_al_inicio(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.fecha_terminacion = Campo("01/06/2026")
    hallazgos = list(lg_12_fechas_del_contrato(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA


def test_lg12_detecta_el_inicio_anterior_a_la_firma(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.fecha_suscripcion = Campo("01/07/2026")
    hallazgos = list(lg_12_fechas_del_contrato(contexto(expediente_minimo, informe_diligenciado)))
    assert any("antes de su suscripción" in h.descripcion for h in hallazgos)


def test_lg12_detecta_la_fecha_fuera_de_rango(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.fecha_inicio = Campo("19/06/1990")
    informe_diligenciado.fecha_suscripcion = Campo("19/06/1990")
    hallazgos = list(
        lg_12_fechas_del_contrato(
            contexto(expediente_minimo, informe_diligenciado, fecha_analisis=date(2026, 11, 25))
        )
    )
    assert any("fuera de un rango razonable" in h.descripcion for h in hallazgos)


def test_lg12_acepta_las_fechas_del_informe_real(expediente_minimo, informe_diligenciado) -> None:
    assert list(lg_12_fechas_del_contrato(contexto(expediente_minimo, informe_diligenciado))) == []


def test_lg12_sin_informe_calla(expediente_minimo) -> None:
    assert list(lg_12_fechas_del_contrato(contexto(expediente_minimo, None))) == []


def test_lg13_avisa_que_el_informe_esta_por_diligenciar(expediente_minimo) -> None:
    hallazgos = list(lg_13_informe_por_diligenciar(contexto(expediente_minimo, InformeSupervision())))
    assert hallazgos[0].severidad is Severidad.INFORMATIVA
    assert "Faltan" in hallazgos[0].descripcion


def test_lg13_calla_con_el_informe_diligenciado(expediente_minimo, informe_diligenciado) -> None:
    assert list(lg_13_informe_por_diligenciar(contexto(expediente_minimo, informe_diligenciado))) == []
    assert list(lg_13_informe_por_diligenciar(contexto(expediente_minimo, None))) == []


def test_lg13_sin_campos_pendientes_no_detalla(expediente_minimo) -> None:
    informe = InformeSupervision()
    for campo in informe.campos_generales().values():
        campo.valor = "dato"
    hallazgos = list(lg_13_informe_por_diligenciar(contexto(expediente_minimo, informe)))
    assert "Faltan" not in hallazgos[0].descripcion


def test_informe_sin_diligenciar_reconoce_los_tres_estados(informe_diligenciado) -> None:
    assert informe_sin_diligenciar(None) is True
    assert informe_sin_diligenciar(InformeSupervision()) is True
    assert informe_sin_diligenciar(informe_diligenciado) is False


def test_lg02_con_expediente_completo_solo_reporta_lo_sin_clasificar(expediente_minimo) -> None:
    expediente_minimo.documentos = tuple(
        DocumentoExpediente(f"{tipo.value}.pdf", tipo, 1)
        for tipo in (
            TipoDocumento.SOLICITUD_CONTRATACION,
            TipoDocumento.ESTUDIOS_PREVIOS,
            TipoDocumento.ESTUDIO_MERCADO,
            TipoDocumento.ANALISIS_SECTOR,
            TipoDocumento.MATRIZ_RIESGOS,
            TipoDocumento.INVITACION_PUBLICA,
            TipoDocumento.CERTIFICADO_PAA,
            TipoDocumento.CDP,
            TipoDocumento.INFORME_EVALUACION,
            TipoDocumento.COMITE_ESTRUCTURADOR,
            TipoDocumento.DESCONOCIDO,
        )
    )
    hallazgos = list(lg_02_documentos_del_expediente(contexto(expediente_minimo)))
    assert len(hallazgos) == 1
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "y otros." not in hallazgos[0].descripcion


def test_lg11_no_repite_el_mismo_numero_en_el_mismo_documento(expediente_minimo) -> None:
    textos = {
        "comite.pdf": (
            "COMITÉ ESTRUCTURADOR MC RS CGAO 027 2026",
            "de nuevo MC RS CGAO 027 2026 en otra página",
        )
    }
    hallazgos = list(lg_11_coherencia_documental(contexto(expediente_minimo, textos=textos)))
    assert len(hallazgos) == 1


def test_lg11_con_nit_sin_digito_de_verificacion_no_juzga(expediente_minimo) -> None:
    expediente_minimo.nit_adjudicatario = "901498034"
    assert list(lg_11_coherencia_documental(contexto(expediente_minimo))) == []


def test_lg12_sin_fecha_de_terminacion_no_revisa_el_rango(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.fecha_terminacion = Campo("")
    assert list(lg_12_fechas_del_contrato(contexto(expediente_minimo, informe_diligenciado))) == []


def test_lg06_reporta_garantia_rechazada_en_secop_abierto(expediente_minimo, informe_diligenciado) -> None:
    expediente_minimo.datos_secop_abierto = DatosPublicosSecop(
        consultado=True,
        garantias_rechazadas=(Garantia("Cumplimiento", numero_poliza="2146101137659"),),
    )
    hallazgos = list(lg_06_garantias(contexto(expediente_minimo, informe_diligenciado)))
    assert any("rechazada(s)" in h.descripcion and "2146101137659" in h.descripcion for h in hallazgos)


def test_lg11_contrasta_proveedor_secop_y_reporta_discrepancias(expediente_minimo) -> None:
    expediente_minimo.datos_secop_abierto = DatosPublicosSecop(
        consultado=True,
        proveedor_publico=ProveedorSecop(
            nit="901498034",
            nombre="GRAN COMERCIALIZADORA DE SANTANDER SAS",
            activo=True,
        ),
    )
    assert list(lg_11_coherencia_documental(contexto(expediente_minimo))) == []

    expediente_minimo.datos_secop_abierto = DatosPublicosSecop(
        consultado=True,
        proveedor_publico=ProveedorSecop(
            nit="800111222",
            nombre="OTRA EMPRESA DIFERENTE SAS",
            activo=False,
        ),
    )
    hallazgos = list(lg_11_coherencia_documental(contexto(expediente_minimo)))
    descripciones = " ".join(h.descripcion for h in hallazgos)
    assert "figura inactivo" in descripciones
    assert "no coincide" in descripciones
    assert "difiere" in descripciones
