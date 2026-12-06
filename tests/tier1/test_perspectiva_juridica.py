"""Tier 1 — cobertura integral de la perspectiva jurídica (LG-01 a LG-22)."""

from __future__ import annotations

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
    Clasificacion,
    DetalleJustificacionModificacion,
    DocumentoExpediente,
    EstadoTramiteModificacion,
    Expediente,
    FacturaExpediente,
    Garantia,
    GarantiaExigida,
    GrupoObligacion,
    InformeSupervision,
    ModalidadSeleccion,
    Obligacion,
    Origen,
    RegistroFinanciero,
    RegistroPresupuestal,
    Severidad,
    TipoDocumento,
    TipoModificacion,
)
from app.dominio.reglas.base import ContextoAnalisis
from app.dominio.reglas.legal import (
    lg_02_documentos_del_expediente,
    lg_06_garantias,
    lg_07_requisitos_de_pago,
    lg_08_inhabilidades,
    lg_10_publicidad,
    lg_12_fechas_del_contrato,
    lg_16_perfeccionamiento_y_rp,
    lg_17_vencimiento_y_liquidacion,
    lg_18_incumplimiento_y_sancionatorio,
    lg_19_anualidad_presupuestal,
    lg_20_riesgos_clasificacion_y_vigilancia,
    lg_21_reglas_especiales_modalidad,
    lg_22_proteccion_datos_y_cierre,
)

pytestmark = pytest.mark.tier1


def _ctx(expediente: Expediente, informe: InformeSupervision | None = None, **extra) -> ContextoAnalisis:
    return ContextoAnalisis(expediente=expediente, informe=informe, **extra)


# --------------------------------------------------------------------------------------
# Ampliaciones de LG-02, LG-06, LG-07, LG-08, LG-10, LG-12
# --------------------------------------------------------------------------------------


def test_lg02_pide_designacion_supervisor_y_cubre_concurso_y_regimen_especial() -> None:
    exp = Expediente(
        numero_contrato="CO1.PCCNTR.999",
        modalidad=ModalidadSeleccion.CONCURSO_MERITOS,
        documentos=(DocumentoExpediente("contrato.pdf", TipoDocumento.CONTRATO, 5),),
    )
    hallazgos = list(lg_02_documentos_del_expediente(_ctx(exp)))
    assert any("GCCON-F-032" in h.descripcion for h in hallazgos)

    exp_reg = Expediente(
        modalidad=ModalidadSeleccion.REGIMEN_ESPECIAL,
        documentos=(DocumentoExpediente("ep.pdf", TipoDocumento.ESTUDIOS_PREVIOS, 2),),
    )
    h_reg = list(lg_02_documentos_del_expediente(_ctx(exp_reg)))
    assert any("matriz de riesgos" in h.descripcion for h in h_reg)


def test_lg06_verifica_vigencia_postcontractual_y_poliza_por_confirmar() -> None:
    exp = Expediente(
        garantias_exigidas=(
            GarantiaExigida("Calidad de los bienes", Decimal("20"), meses_adicionales=6),
        )
    )
    inf = InformeSupervision(
        fecha_inicio=Campo("01/06/2026"),
        fecha_terminacion=Campo("30/11/2026"),
        valor_actual=Campo("$10.000.000"),
        garantias=(
            Garantia(
                titulo="GARANTÍA",
                aseguradora="Seguros Mundial",
                numero_poliza="Confirmar en carátula",
                certificado="0",
                fecha_aprobacion=date(2026, 6, 1),
                amparos=(
                    Amparo(
                        "Calidad de los bienes",
                        date(2026, 6, 1),
                        date(2027, 2, 1),
                        Decimal("2000000"),
                    ),
                ),
            ),
        ),
    )
    hallazgos = list(lg_06_garantias(_ctx(exp, inf)))
    assert any("postcontractual" in h.descripcion and h.severidad is Severidad.ALTA for h in hallazgos)
    assert any("por confirmar en carátula" in h.descripcion for h in hallazgos)

    inf_ok = InformeSupervision(
        fecha_inicio=Campo("01/06/2026"),
        fecha_terminacion=Campo("30/11/2026"),
        valor_actual=Campo("$10.000.000"),
        garantias=(
            Garantia(
                titulo="GARANTÍA",
                aseguradora="Seguros Mundial",
                numero_poliza="1001",
                certificado="0",
                fecha_aprobacion=date(2026, 6, 1),
                amparos=(
                    Amparo(
                        "Calidad de los bienes",
                        date(2026, 6, 1),
                        date(2027, 6, 30),
                        Decimal("2000000"),
                    ),
                ),
            ),
        ),
    )
    assert list(lg_06_garantias(_ctx(exp, inf_ok))) == []


def test_lg07_detecta_antecedentes_vencidos_y_respeta_solicitud_previa_sin_pago(
    expediente_minimo: Expediente, informe_diligenciado: InformeSupervision
) -> None:
    expediente_minimo.antecedentes = (
        CertificadoAntecedente("fiscal", "Contraloría", fecha=date(2026, 5, 1)),
    )
    hallazgos = list(
        lg_07_requisitos_de_pago(
            _ctx(expediente_minimo, informe_diligenciado, fecha_analisis=date(2026, 7, 15))
        )
    )
    assert any("superan 30 días" in h.descripcion for h in hallazgos)

    inf_previo = InformeSupervision(
        garantias=informe_diligenciado.garantias,
        antecedentes_verificados=(
            "Certificación de antecedentes fiscales — verificado el 28/11/2026 (sin novedad)",
        ),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            estado_tramite=EstadoTramiteModificacion.SOLICITUD_PREVIA,
        ),
    )
    h_previo = list(lg_07_requisitos_de_pago(_ctx(expediente_minimo, inf_previo)))
    assert not any("Autorizar" in h.recomendacion for h in h_previo)


def test_lg08_detecta_documento_discrepante_e_inhabilidad_sobreviniente(
    expediente_minimo: Expediente,
) -> None:
    expediente_minimo.fecha_inicio = date(2026, 6, 1)
    expediente_minimo.antecedentes = (
        CertificadoAntecedente(
            "fiscal",
            "Contraloría",
            documento_consultado="79123456",
            fecha=date(2026, 7, 1),
            sin_novedad=False,
            origen=Origen("contraloria.pdf", 1),
        ),
        CertificadoAntecedente("disciplinario", "Procuraduría", fecha=date(2026, 7, 1)),
        CertificadoAntecedente("judicial", "Policía", fecha=date(2026, 7, 1)),
        CertificadoAntecedente("medidas_correctivas", "RNMC", fecha=date(2026, 7, 1)),
    )
    hallazgos = list(lg_08_inhabilidades(_ctx(expediente_minimo)))
    assert any("no coincide con el NIT o cédula" in h.descripcion for h in hallazgos)
    assert any("inhabilidad sobreviniente" in h.descripcion for h in hallazgos)


def test_lg10_y_lg12_ejecucion_y_desfase_de_plazo(expediente_minimo: Expediente) -> None:
    expediente_minimo.documentos = (
        DocumentoExpediente("fac.pdf", TipoDocumento.FACTURA, 1),
    )
    h10 = list(lg_10_publicidad(_ctx(expediente_minimo)))
    assert any("ítems 7, 8 y 9" in h.recomendacion for h in h10)

    exp = Expediente(numero_contrato="CO1.PCCNTR.100", plazo_dias=30)
    inf = InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.100"),
        fecha_suscripcion=Campo("01/06/2026"),
        fecha_inicio=Campo("01/06/2026"),
        fecha_terminacion=Campo("30/07/2026"),
    )
    h12 = list(lg_12_fechas_del_contrato(_ctx(exp, inf)))
    assert any("transcurren 59 días" in h.descripcion for h in h12)


# --------------------------------------------------------------------------------------
# LG-16: Perfeccionamiento y Registro Presupuestal (RP)
# --------------------------------------------------------------------------------------


def test_lg16_exige_rp_y_valida_coherencia_y_precedencia() -> None:
    exp_pre = Expediente(numero_proceso="MC-1")
    assert list(lg_16_perfeccionamiento_y_rp(_ctx(exp_pre))) == []

    exp_sin_rp = Expediente(numero_contrato="CO1.PCCNTR.2026")
    h_sin = list(lg_16_perfeccionamiento_y_rp(_ctx(exp_sin_rp)))
    assert len(h_sin) == 1 and h_sin[0].severidad is Severidad.ALTA

    exp_mal = Expediente(
        numero_contrato="CO1.PCCNTR.2026",
        nit_adjudicatario="901498034-6",
        valor_adjudicado=Decimal("10000000"),
        fecha_inicio=date(2026, 6, 1),
        cdp=CertificadoDisponibilidad(numero="8526"),
        registro_presupuestal=RegistroPresupuestal(
            numero="3890",
            estado="Anulado",
            nit_tercero="800111222",
            cdp_numero="9999",
            fecha=date(2026, 6, 5),
            valor_actual=Decimal("8000000"),
        ),
    )
    h_mal = list(lg_16_perfeccionamiento_y_rp(_ctx(exp_mal)))
    assert any("Anulado" in h.descripcion for h in h_mal)
    assert any("tercero NIT" in h.descripcion for h in h_mal)
    assert any("distinto del CDP" in h.descripcion for h in h_mal)
    assert any("después del inicio" in h.descripcion for h in h_mal)
    assert any("inferior al valor vigente" in h.descripcion for h in h_mal)

    exp_ok = Expediente(
        numero_contrato="CO1.PCCNTR.2026",
        nit_adjudicatario="901498034-6",
        valor_adjudicado=Decimal("10000000"),
        fecha_inicio=date(2026, 6, 5),
        cdp=CertificadoDisponibilidad(numero="8526"),
        registros_presupuestales=(
            RegistroPresupuestal(
                numero="3890",
                estado="Comprometido",
                nit_tercero="901498034",
                cdp_numero="8526",
                fecha=date(2026, 6, 1),
                valor_inicial=Decimal("10000000"),
            ),
        ),
    )
    assert list(lg_16_perfeccionamiento_y_rp(_ctx(exp_ok))) == []

    exp_rp_sin_valor = Expediente(
        numero_contrato="CO1.PCCNTR.2026",
        registros_presupuestales=(RegistroPresupuestal(numero="1"),),
    )
    assert list(lg_16_perfeccionamiento_y_rp(_ctx(exp_rp_sin_valor))) == []

    rp_copia = RegistroPresupuestal(
        numero="3891",
        valor_actual=Decimal("6000000"),
        valor_inicial=Decimal("6000000"),
    )
    expediente_rp_duplicado = Expediente(
        numero_contrato="CO1.PCCNTR.2026",
        valor_adjudicado=Decimal("10000000"),
        registros_presupuestales=(rp_copia, rp_copia),
    )
    hallazgos_rp_duplicado = list(lg_16_perfeccionamiento_y_rp(_ctx(expediente_rp_duplicado)))
    assert any("valor comprometido en RP ($6.000.000)" in h.descripcion for h in hallazgos_rp_duplicado)


# --------------------------------------------------------------------------------------
# LG-17: Vencimiento, liquidación y liberación de saldos
# --------------------------------------------------------------------------------------


def test_lg17_cubre_sin_fecha_proximo_y_todas_etapas_de_liquidacion() -> None:
    assert list(lg_17_vencimiento_y_liquidacion(_ctx(Expediente()))) == []

    exp_liq = Expediente(
        fecha_terminacion=date(2026, 6, 30),
        fecha_liquidacion=date(2026, 7, 15),
    )
    assert list(lg_17_vencimiento_y_liquidacion(_ctx(exp_liq))) == []

    exp_vigente = Expediente(fecha_terminacion=date(2026, 12, 30))
    assert list(
        lg_17_vencimiento_y_liquidacion(_ctx(exp_vigente, fecha_analisis=date(2026, 11, 1)))
    ) == []

    h_prox = list(
        lg_17_vencimiento_y_liquidacion(
            _ctx(Expediente(fecha_terminacion=date(2026, 11, 25)), fecha_analisis=date(2026, 11, 15))
        )
    )
    assert len(h_prox) == 1 and h_prox[0].severidad is Severidad.MEDIA

    h_prox_recibo = list(
        lg_17_vencimiento_y_liquidacion(
            _ctx(
                Expediente(
                    fecha_terminacion=date(2026, 11, 25),
                    documentos=(DocumentoExpediente("recibo.pdf", TipoDocumento.ACTA_RECIBO, 1),),
                ),
                fecha_analisis=date(2026, 11, 15),
            )
        )
    )
    assert h_prox_recibo == []

    exp_saldo = Expediente(
        fecha_terminacion=date(2026, 6, 30),
        registros_presupuestales=(RegistroPresupuestal(numero="1", saldo_por_obligar=Decimal("500000")),),
    )
    h_bil = list(lg_17_vencimiento_y_liquidacion(_ctx(exp_saldo, fecha_analisis=date(2026, 8, 1))))
    assert "bilateral" in h_bil[0].descripcion and "Saldo por obligar" in h_bil[0].descripcion

    h_uni = list(lg_17_vencimiento_y_liquidacion(_ctx(exp_saldo, fecha_analisis=date(2026, 11, 15))))
    assert "unilateral" in h_uni[0].descripcion and h_uni[0].severidad is Severidad.ALTA

    h_cad = list(lg_17_vencimiento_y_liquidacion(_ctx(exp_saldo, fecha_analisis=date(2027, 2, 1))))
    assert "caducidad" in h_cad[0].descripcion


# --------------------------------------------------------------------------------------
# LG-18: Incumplimientos y Art. 86 Ley 1474 de 2011
# --------------------------------------------------------------------------------------


def test_lg18_detecta_contradiccion_y_orienta_procedimiento_art86() -> None:
    assert list(lg_18_incumplimiento_y_sancionatorio(_ctx(Expediente(), None))) == []
    assert list(lg_18_incumplimiento_y_sancionatorio(_ctx(Expediente(), InformeSupervision()))) == []

    inf_contrad = InformeSupervision(
        fecha_terminacion=Campo("30/10/2026"),
        observaciones="Se presentó retraso en la entrega final.",
    )
    h_contra = list(lg_18_incumplimiento_y_sancionatorio(_ctx(Expediente(), inf_contrad)))
    assert h_contra[0].severidad is Severidad.ALTA

    inf_sancion = InformeSupervision(
        multas_y_sanciones="Se reportó multa por mora en entrega.",
        certificacion="Con la firma certifico incumplimiento parcial y remisión al ordenador.",
    )
    h_art86 = list(lg_18_incumplimiento_y_sancionatorio(_ctx(Expediente(), inf_sancion)))
    assert h_art86[0].severidad is Severidad.MEDIA
    assert "artículo 86 de la Ley 1474" in h_art86[0].recomendacion


# --------------------------------------------------------------------------------------
# LG-19: Anualidad presupuestal y vigencias futuras
# --------------------------------------------------------------------------------------


def test_lg19_alerta_cruce_de_vigencia_fiscal_inicial_y_prorrogada() -> None:
    assert list(lg_19_anualidad_presupuestal(_ctx(Expediente()))) == []

    exp_mismo = Expediente(fecha_inicio=date(2026, 11, 1), fecha_terminacion=date(2026, 12, 18))
    assert list(lg_19_anualidad_presupuestal(_ctx(exp_mismo))) == []

    exp_susc = Expediente(fecha_suscripcion=date(2026, 11, 1))
    inf_prorr = InformeSupervision(
        fecha_terminacion=Campo("18/12/2026"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.PRORROGA_PLAZO,
            dias_adicionales=30,
        ),
    )
    h_prorr = list(lg_19_anualidad_presupuestal(_ctx(exp_susc, inf_prorr)))
    assert h_prorr[0].severidad is Severidad.ALTA and "2026" in h_prorr[0].descripcion

    inf_fecha = InformeSupervision(
        fecha_inicio=Campo("01/11/2026"),
        fecha_terminacion=Campo("15/01/2027"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.PRORROGA_PLAZO,
            nueva_fecha_terminacion=date(2027, 2, 15),
        ),
    )
    h_fijo = list(lg_19_anualidad_presupuestal(_ctx(Expediente(), inf_fecha)))
    assert "15/02/2027" in h_fijo[0].descripcion

    inf_adicion_sin_dias = InformeSupervision(
        fecha_inicio=Campo("01/11/2026"),
        fecha_terminacion=Campo("15/12/2026"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
        ),
    )
    assert list(lg_19_anualidad_presupuestal(_ctx(Expediente(), inf_adicion_sin_dias))) == []


# --------------------------------------------------------------------------------------
# LG-20, LG-21 y LG-22
# --------------------------------------------------------------------------------------


def test_lg20_clasificacion_ley1712_y_soportes_sst_ambiental(
    informe_diligenciado: InformeSupervision,
) -> None:
    exp = Expediente(
        numero_contrato="CO1.PCCNTR.10",
        obligaciones=(Obligacion(1, "Cumplir SG-SST", grupo=GrupoObligacion.SEGURIDAD_SALUD),),
    )
    inf = InformeSupervision(
        clasificacion=Clasificacion.NO_MARCADA,
        garantias=informe_diligenciado.garantias,
    )
    hallazgos = list(lg_20_riesgos_clasificacion_y_vigilancia(_ctx(exp, inf)))
    assert len(hallazgos) == 2

    exp_sin_ob = Expediente(numero_contrato="CO1.PCCNTR.10")
    assert list(lg_20_riesgos_clasificacion_y_vigilancia(_ctx(exp_sin_ob, informe_diligenciado))) == []


def test_lg21_contratacion_directa_servicios_redam_menores_y_parafiscales() -> None:
    exp = Expediente(
        modalidad=ModalidadSeleccion.CONTRATACION_DIRECTA,
        ley_garantias_electorales=True,
        objeto="Prestación de servicios profesionales para capacitación de niños y niñas.",
        adjudicatario="FUNDACION EJEMPLO SAS",
        nit_adjudicatario="901498034-6",
    )
    inf = InformeSupervision(
        seguridad_social=(AporteSeguridadSocial(conceptos="SALUD, PENSIÓN", periodo="Noviembre", planilla="123"),)
    )
    hallazgos = list(lg_21_reglas_especiales_modalidad(_ctx(exp, inf)))
    textos = " ".join(h.descripcion for h in hallazgos)
    assert "contratación directa" in textos
    assert "Ley de Garantías Electorales" in textos
    assert "inexistencia" in textos
    assert "REDAM" in textos
    assert "delitos sexuales" in textos
    assert "parafiscales" in textos

    exp_ok = Expediente(
        modalidad=ModalidadSeleccion.CONTRATACION_DIRECTA,
        causal_contratacion_directa="Convenio interadministrativo",
        ley_garantias_electorales=False,
        objeto="Compra de materiales.",
        adjudicatario="ENTIDAD PUBLICA",
        nit_adjudicatario="899999034-1",
        antecedentes=(CertificadoAntecedente("redam", "MinTIC", fecha=date(2026, 11, 1)),),
    )
    inf_nit8 = InformeSupervision(
        seguridad_social=(AporteSeguridadSocial(conceptos="SALUD, PENSIÓN", periodo="Noviembre", planilla="123"),)
    )
    assert any("parafiscales" in h.descripcion for h in lg_21_reglas_especiales_modalidad(_ctx(exp_ok, inf_nit8)))
    assert list(lg_21_reglas_especiales_modalidad(_ctx(exp_ok))) == []

    exp_pn = Expediente(
        modalidad=ModalidadSeleccion.MINIMA_CUANTIA,
        objeto="Compra de materiales.",
        adjudicatario="JUAN PEREZ",
        nit_adjudicatario="79123456",
        antecedentes=(CertificadoAntecedente("redam", "MinTIC", fecha=date(2026, 11, 1)),),
    )
    assert list(lg_21_reglas_especiales_modalidad(_ctx(exp_pn, inf_nit8))) == []


def test_lg22_cufe_certificacion_bancaria_datos_personales_y_repositorio() -> None:
    exp = Expediente(
        documentos=(DocumentoExpediente("pila.pdf", TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL, 1),),
        facturas=(FacturaExpediente(numero="FE-1", cufe="", origen=Origen("f.pdf", 1)),),
        fecha_terminacion=date(2026, 10, 30),
    )
    inf = InformeSupervision(
        clasificacion=Clasificacion.PUBLICA,
        avance_financiero=(RegistroFinanciero(numero_factura="FE-1"),),
    )
    hallazgos = list(
        lg_22_proteccion_datos_y_cierre(_ctx(exp, inf, fecha_analisis=date(2026, 11, 20)))
    )
    assert len(hallazgos) == 4

    exp_ok = Expediente(
        documentos=(
            DocumentoExpediente("b.pdf", TipoDocumento.CERTIFICACION_BANCARIA, 1),
            DocumentoExpediente("rep.pdf", TipoDocumento.CERTIFICADO_REPOSITORIO, 1),
        ),
        facturas=(FacturaExpediente(numero="FE-1", cufe="cufe-valido-123"),),
        fecha_terminacion=date(2026, 12, 30),
    )
    inf_ok = InformeSupervision(
        clasificacion=Clasificacion.PUBLICA_CLASIFICADA,
        avance_financiero=(RegistroFinanciero(numero_factura="FE-1"),),
    )
    assert (
        list(lg_22_proteccion_datos_y_cierre(_ctx(exp_ok, inf_ok, fecha_analisis=date(2026, 11, 20))))
        == []
    )
