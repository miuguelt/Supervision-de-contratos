"""Tier 1 — Dominio puro del Paso 7: Autorización de pago (100 % funciones y ramas)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.dominio.autorizacion_pago import (
    CATALOGO_DOCUMENTOS_AUTORIZACION,
    GrupoPaqueteAutorizacion,
    PaginaDocumentoDetectada,
    SeveridadAlertaAutorizacion,
    completar_notas_desde_expediente,
    construir_correos_autorizacion,
    definicion_rol,
    evaluar_autorizacion_pago,
    identificar_roles_de_pagina,
    mapear_documentos_autorizacion,
    validar_cruzado_autorizacion,
)
from app.dominio.modelos import (
    CertificadoAntecedente,
    Expediente,
    InformeSupervision,
    NotaEntradaExtraida,
    Origen,
    RegistroPresupuestal,
    TipoDocumento,
)
from app.dominio.tramite_pago import (
    ConfiguracionAutorizacionPago,
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    NaturalezaContratoPago,
    NotaEntradaAlmacen,
    TipoPago,
    TramitePago,
    VerificacionVigenciaDocumento,
)

pytestmark = pytest.mark.tier1


def _tramite_base(
    *,
    naturaleza: NaturalezaContratoPago = NaturalezaContratoPago.BIENES,
    tipo_pago: TipoPago = TipoPago.TOTAL,
    nit: str = "1039695302",
    rp: str = "399326",
    cuenta: str = "37923730568",
    valor_antes_iva: Decimal = Decimal("43277425.86"),
    valor_iva: Decimal = Decimal("8222710.92"),
    notas: tuple[NotaEntradaAlmacen, ...] = (),
    asignaciones: dict[str, str] | None = None,
    vigencias: VerificacionVigenciaDocumento | None = None,
    fecha_acta: date | None = date(2026, 12, 21),
    fecha_rel: date | None = date(2026, 12, 22),
    fecha_factura: date | None = date(2026, 12, 20),
    codigo_centro: str = "954610",
) -> TramitePago:
    return TramitePago(
        identificador="pago-1",
        numero_pago=1,
        naturaleza=naturaleza,
        tipo_pago=tipo_pago,
        anio_cobro=2026,
        asignaciones_autorizacion=asignaciones or {},
        vigencias=vigencias or VerificacionVigenciaDocumento(),
        acta_recibo=DatosActaRecibo(
            fecha=fecha_acta,
            codigo_centro_costo=codigo_centro,
            nit_cedula=nit,
            supervisor_correo="sup@sena.edu.co",
            supervisor_nombre="Luis Reyes",
        ),
        relacion_almacen=DatosRelacionAlmacen(
            fecha_diligenciamiento=fecha_rel,
            fecha_factura=fecha_factura,
            numero_contrato="CO1.PCCNTR.10228698",
            numero_factura="FV 123",
            nit_cedula=nit,
            iva=valor_iva,
            notas=notas,
        ),
        comunicacion_obligacion=DatosComunicacionObligacion(
            ordenador_gasto="Clara Inés Peña Cárdenas",
            cargo_ordenador="Subdirectora (E)",
            numero_contrato="CO1.PCCNTR.10228698",
            numero_factura="FV 123",
            objeto="Contratar la compra de menaje",
            proveedor="CARLOS ALBERTO GUTIERREZ HOYOS",
            nit_cedula=nit,
            numero_rp=rp,
            numero_cuenta=cuenta,
            valor_antes_iva=valor_antes_iva,
            valor_iva=valor_iva,
        ),
    )


def _expediente_base(
    *,
    nit: str = "1039695302-4",
    rp: RegistroPresupuestal | None = None,
    antecedentes: tuple[CertificadoAntecedente, ...] = (),
) -> Expediente:
    return Expediente(
        numero_contrato="CO1.PCCNTR.10228698",
        nit_adjudicatario=nit,
        registro_presupuestal=rp
        or RegistroPresupuestal(
            numero="399326",
            nit_tercero="1039695302",
            numero_cuenta="37923730568",
        ),
        antecedentes=antecedentes,
    )


def test_definicion_rol_encontrado_y_ausente() -> None:
    assert definicion_rol("rp_siif") is not None
    assert definicion_rol("rp_siif").grupo is GrupoPaqueteAutorizacion.GF
    assert definicion_rol("inexistente") is None
    assert len(CATALOGO_DOCUMENTOS_AUTORIZACION) == 17


@pytest.mark.parametrize(
    ("pagina", "esperado"),
    [
        (PaginaDocumentoDetectada("acta.pdf", 1, "texto", codigo_formato="GIL-F-010"), ("gil_f_010",)),
        (PaginaDocumentoDetectada("GRF-F-087_pago.pdf", 1, "otro"), ("grf_f_087",)),
        (PaginaDocumentoDetectada("inf.pdf", 1, "otro", codigo_formato="GCCON-F-031"), ("gccon_f_031",)),
        (PaginaDocumentoDetectada("pol.pdf", 1, "CONSULTA INHABILIDADES DELITOS SEXUALES LEY 1918 DE 2018 POLICIA NACIONAL"), ("ant_delitos_sexuales",)),
        (PaginaDocumentoDetectada("rnmc.pdf", 1, "REGISTRO NACIONAL DE MEDIDAS CORRECTIVAS POLICIA NACIONAL"), ("ant_rnmc",)),
        (PaginaDocumentoDetectada("nota.pdf", 1, "NOTA DE ENTRADA CONSUMO 88839"), ("notas_almacen",)),
        (PaginaDocumentoDetectada("ss.pdf", 1, "CERTIFICACION DE PAGOS A SEGURIDAD SOCIAL Y APORTES PARAFISCALES"), ("cert_seguridad_social",)),
        (PaginaDocumentoDetectada("lista.pdf", 1, "LISTA DE DOCUMENTOS CONTRALORIA GENERAL PROCURADURIA GENERAL"), ()),
        (PaginaDocumentoDetectada("rp.pdf", 1, "REGISTRO PRESUPUESTAL DEL COMPROMISO"), ("rp_siif",)),
        (PaginaDocumentoDetectada("rut.pdf", 1, "REGISTRO UNICO TRIBUTARIO"), ("rut",)),
        (PaginaDocumentoDetectada("pila.pdf", 1, "PLANILLA INTEGRADA"), ("planilla_pila",)),
        (PaginaDocumentoDetectada("banco.pdf", 1, "CERTIFICADO BANCARIO CUENTA DE AHORROS"), ("cert_bancaria",)),
        (PaginaDocumentoDetectada("sibor.pdf", 1, "BOLETIN DE RESPONSABLES FISCALES SIBOR"), ("ant_fiscal",)),
        (PaginaDocumentoDetectada("siri.pdf", 1, "PROCURADURIA GENERAL DE LA NACION SIRI"), ("ant_disciplinario",)),
        (PaginaDocumentoDetectada("jud.pdf", 1, "ANTECEDENTES PENALES Y REQUERIMIENTOS JUDICIALES"), ("ant_judicial",)),
        (PaginaDocumentoDetectada("secop.pdf", 1, "ID DEL CONTRATO EN SECOP"), ("contrato_secop",)),
        (PaginaDocumentoDetectada("fv.pdf", 1, "FACTURA ELECTRONICA DE VENTA CUFE"), ("factura_fv",)),
        # Respaldos por tipo_documento y nombre de archivo
        (PaginaDocumentoDetectada("x.pdf", 1, "escaneo", tipo_documento=TipoDocumento.RUT), ("rut",)),
        (PaginaDocumentoDetectada("Factura_123.pdf", 1, "escaneo"), ("factura_fv",)),
        (PaginaDocumentoDetectada("GRF_factura.pdf", 1, "escaneo"), ()),
        (PaginaDocumentoDetectada("Delitos_sexuales.pdf", 1, "escaneo"), ("ant_delitos_sexuales",)),
        (PaginaDocumentoDetectada("contraloria.pdf", 1, "escaneo"), ("ant_fiscal",)),
        (PaginaDocumentoDetectada("procuraduria.pdf", 1, "escaneo"), ("ant_disciplinario",)),
        (PaginaDocumentoDetectada("antecedentes_policia.pdf", 1, "escaneo"), ("ant_judicial",)),
        (PaginaDocumentoDetectada("rnmc_2026.pdf", 1, "escaneo"), ("ant_rnmc",)),
        (PaginaDocumentoDetectada("nota_entrada_202.pdf", 1, "escaneo"), ("notas_almacen",)),
    ],
)
def test_identificar_roles_de_pagina(pagina: PaginaDocumentoDetectada, esperado: tuple[str, ...]) -> None:
    assert identificar_roles_de_pagina(pagina) == esperado


def test_mapear_documentos_prioriza_manual_y_factura_mas_corta() -> None:
    paginas = (
        PaginaDocumentoDetectada("paquete.pdf", 1, "FACTURA ELECTRONICA DE VENTA CUFE"),
        PaginaDocumentoDetectada("paquete.pdf", 2, "REGISTRO PRESUPUESTAL DEL COMPROMISO"),
        PaginaDocumentoDetectada("paquete.pdf", 3, "otra pagina"),
        PaginaDocumentoDetectada("fv_suelta.pdf", 1, "FACTURA ELECTRONICA DE VENTA CUFE"),
        PaginaDocumentoDetectada("rp_manual.pdf", 1, "escaneado"),
    )
    mapa = mapear_documentos_autorizacion(paginas, {"rp_siif": "rp_manual.pdf", "rut": "no_existe.pdf"})
    assert mapa["factura_fv"][0].archivo == "fv_suelta.pdf"
    assert mapa["factura_gf"][0].archivo == "fv_suelta.pdf"
    assert mapa["rp_siif"][0].archivo == "rp_manual.pdf"
    assert mapa["rp_siif"][0].origen == "manual"
    assert mapa["rut"] == ()


def test_validar_cruzado_detecta_errores_de_referencia_y_calla_cuando_todo_cuadra() -> None:
    hoy = date(2026, 12, 23)
    # Caso limpio: cero alertas
    exp_ok = _expediente_base(
        antecedentes=(
            CertificadoAntecedente(
                tipo="fiscal",
                entidad="Contraloría",
                documento_consultado="1039695302",
                fecha=hoy,
                sin_novedad=True,
                origen=Origen("contraloria.pdf", 1),
            ),
        )
    )
    tramite_ok = _tramite_base(
        notas=(
            NotaEntradaAlmacen(1, valor=Decimal("43277425.86"), numero_nota="88839", fecha=date(2026, 12, 22)),
        ),
        vigencias=VerificacionVigenciaDocumento(
            fecha_rut=date(2026, 12, 1),
            fecha_parafiscales=date(2026, 12, 19),
            fecha_certificacion_bancaria=date(2026, 12, 18),
        ),
    )
    assert validar_cruzado_autorizacion(exp_ok, InformeSupervision(), tramite_ok, hoy) == ()

    # Caso con múltiples inconsistencias reales del ejemplo (RP, NIT, antecedente, novedad, notas, cuenta, vigencia, año)
    exp_mal = _expediente_base(
        rp=RegistroPresupuestal(numero="399326", nit_tercero="1039695302", numero_cuenta="99999999999"),
        antecedentes=(
            CertificadoAntecedente(
                tipo="fiscal",
                entidad="Contraloría",
                documento_consultado="1039463583",
                sin_novedad=True,
                origen=Origen("sibor.pdf", 1),
            ),
            CertificadoAntecedente(
                tipo="disciplinario",
                entidad="Procuraduría",
                documento_consultado="1039695302",
                sin_novedad=False,
                origen=None,
            ),
        ),
    )
    tramite_mal = _tramite_base(
        nit="901539681",
        rp="182626",
        notas=(NotaEntradaAlmacen(1, valor=Decimal("1000"), numero_nota="1"),),
        vigencias=VerificacionVigenciaDocumento(fecha_rut=date(2025, 1, 1)),
        fecha_acta=date(2027, 12, 21),
    )
    alertas = validar_cruzado_autorizacion(exp_mal, InformeSupervision(), tramite_mal, hoy)
    codigos = {a.codigo for a in alertas}
    assert "rp_no_coincide" in codigos
    assert "nit_no_coincide_grf_f_089" in codigos
    assert "antecedente_documento_distinto_fiscal" in codigos
    assert "antecedente_con_novedad_disciplinario" in codigos
    assert "notas_no_cuadran_con_pago" in codigos
    assert "cuenta_distinta_rp" in codigos
    assert "vigencia_rut" in codigos
    assert "anio_sospechoso_acta_fecha" in codigos

    # Sin NIT base no se lanzan falsas alertas de NIT
    exp_sin_nit = _expediente_base(nit="")
    tramite_sin_nit = _tramite_base(nit="")
    assert validar_cruzado_autorizacion(exp_sin_nit, InformeSupervision(), tramite_sin_nit, hoy) == ()

    # Sin RP en expediente o sin cuenta bancaria en RP
    exp_sin_rp = _expediente_base(rp=RegistroPresupuestal(numero="", nit_tercero="1039695302"))
    assert validar_cruzado_autorizacion(exp_sin_rp, InformeSupervision(), _tramite_base(), hoy) == ()


def test_completar_notas_desde_expediente_no_sobrescribe_lo_escrito() -> None:
    nota_ext = NotaEntradaExtraida(
        numero_nota="88839",
        codigo_movimiento=102,
        fecha=date(2026, 12, 22),
        valor_total=Decimal("33109518.86"),
    )
    nota_sin_valor = NotaEntradaExtraida(numero_nota="88840", codigo_movimiento=202)
    actualizado, cant = completar_notas_desde_expediente(_tramite_base(), (nota_ext, nota_sin_valor))
    assert cant == 2
    assert actualizado.relacion_almacen.notas[0].numero_nota == "88839"
    assert actualizado.relacion_almacen.notas[1].valor == Decimal("0")

    # Si ya tiene notas, no las sobrescribe
    otra, cant2 = completar_notas_desde_expediente(actualizado, (nota_ext,))
    assert cant2 == 0
    assert otra == actualizado


def test_correos_autorizacion_y_evaluacion_bienes_vs_servicios() -> None:
    hoy = date(2026, 12, 23)
    cfg = ConfiguracionAutorizacionPago(
        nombre_subdireccion="Clara Inés Peña Cárdenas",
        correo_subdireccion="cipena@sena.edu.co",
        nombre_recursos_financieros="Grupo Recursos Financieros Rivera",
        correo_recursos_financieros="jalarotta@sena.edu.co",
    )
    correos = construir_correos_autorizacion(_tramite_base(), cfg, hoy)
    assert correos.asunto_estandar == "9546_PAGO_BIENES Y SERVICIOS_23DIC2026"
    assert "cipena@sena.edu.co" in correos.solicitud_supervisor.para
    assert "jalarotta@sena.edu.co" in correos.autorizacion_subdireccion.para
    assert "pago total." in correos.autorizacion_subdireccion.cuerpo

    # Contrato parcial y sin correo de subdirección ni código de 6 dígitos
    correos_parcial = construir_correos_autorizacion(
        _tramite_base(tipo_pago=TipoPago.PARCIAL, codigo_centro="9546"),
        ConfiguracionAutorizacionPago(),
        hoy,
    )
    assert correos_parcial.asunto_estandar == "9546_PAGO_BIENES Y SERVICIOS_23DIC2026"
    assert "pago parcial." in correos_parcial.autorizacion_subdireccion.cuerpo

    # Evaluación bienes vs servicios (con RNMC opcional presente)
    paginas = (
        PaginaDocumentoDetectada("fv.pdf", 1, "FACTURA ELECTRONICA DE VENTA"),
        PaginaDocumentoDetectada("rnmc.pdf", 1, "REGISTRO NACIONAL DE MEDIDAS CORRECTIVAS"),
    )
    diag_bienes = evaluar_autorizacion_pago(
        _expediente_base(), InformeSupervision(), _tramite_base(), paginas, cfg, hoy
    )
    diag_serv = evaluar_autorizacion_pago(
        _expediente_base(),
        InformeSupervision(),
        _tramite_base(naturaleza=NaturalezaContratoPago.SERVICIOS),
        paginas,
        cfg,
        hoy,
    )
    assert diag_bienes.exigidos_total == 16  # 17 - 1 opcional (rnmc)
    assert diag_serv.exigidos_total == 13  # oculta gil_f_010, grf_f_087 y notas_almacen
    assert diag_bienes.es_borrador is True
    assert any(i.definicion.rol == "ant_rnmc" and i.cubierto for i in diag_bienes.cubiertos)
    assert any(i.definicion.rol == "gil_f_010" and i.aviso for i in diag_bienes.faltantes)
    assert diag_serv.listos_total == 2  # factura_fv y factura_gf
    # Sin alertas altas y todo cubierto -> no es borrador
    paginas_full = (
        PaginaDocumentoDetectada("fv.pdf", 1, "FACTURA ELECTRONICA DE VENTA"),
        PaginaDocumentoDetectada("rp.pdf", 1, "REGISTRO PRESUPUESTAL DEL COMPROMISO"),
        PaginaDocumentoDetectada("rut.pdf", 1, "REGISTRO UNICO TRIBUTARIO"),
        PaginaDocumentoDetectada("ss.pdf", 1, "CERTIFICACION DE PAGOS A SEGURIDAD SOCIAL Y APORTES PARAFISCALES"),
        PaginaDocumentoDetectada("pila.pdf", 1, "PLANILLA INTEGRADA"),
        PaginaDocumentoDetectada("banco.pdf", 1, "CERTIFICADO BANCARIO CUENTA DE AHORROS"),
        PaginaDocumentoDetectada("inf.pdf", 1, "GCCON-F-031"),
        PaginaDocumentoDetectada("sibor.pdf", 1, "BOLETIN DE RESPONSABLES FISCALES SIBOR"),
        PaginaDocumentoDetectada("siri.pdf", 1, "PROCURADURIA GENERAL DE LA NACION SIRI"),
        PaginaDocumentoDetectada("jud.pdf", 1, "ANTECEDENTES PENALES Y REQUERIMIENTOS JUDICIALES"),
        PaginaDocumentoDetectada("del.pdf", 1, "DELITOS SEXUALES LEY 1918 DE 2018"),
        PaginaDocumentoDetectada("sec.pdf", 1, "ID DEL CONTRATO EN SECOP"),
    )
    diag_listo = evaluar_autorizacion_pago(
        _expediente_base(),
        InformeSupervision(),
        _tramite_base(naturaleza=NaturalezaContratoPago.SERVICIOS),
        paginas_full,
        cfg,
        hoy,
    )
    assert diag_listo.es_borrador is False
    assert diag_listo.faltantes == ()
    assert diag_listo.listos_total == diag_listo.exigidos_total
    assert all(a.severidad != SeveridadAlertaAutorizacion.ALTA for a in diag_listo.alertas)
