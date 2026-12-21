"""Tier 1 — Pruebas puras del trámite de pago (100 % funciones y ramas, sin mocks)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    AporteSeguridadSocial,
    Campo,
    CertificadoDisponibilidad,
    Clasificacion,
    ElementoEntrega,
    Expediente,
    FacturaExpediente,
    InformeSupervision,
    ItemPrecio,
    PartidaRecibida,
    RecibidaEntrega,
    RegistroPresupuestal,
    SoporteEjecucion,
    TipoDocumento,
    VerificacionEntrega,
)
from app.dominio.tramite_pago import (
    CodigoHitoPago,
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    EstadoHitoPago,
    FilaPresupuestalRP,
    NaturalezaContratoPago,
    NotaEntradaAlmacen,
    PerfilSupervisor,
    TipoPago,
    TramitePago,
    VerificacionVigenciaDocumento,
    calcular_saldo_acumulado_pagos,
    construir_asunto_envio_manual_siif,
    construir_cadena_observaciones_siif,
    construir_correos_tramite_pago,
    construir_nombres_paquetes_secop,
    evaluar_plazo_siif,
    evaluar_requisitos_paquetes,
    formatear_fecha_corta_ddmmyyyy,
    inferir_naturaleza_contrato,
    pendientes_gil_f_010,
    pendientes_grf_f_087,
    pendientes_grf_f_089,
    precargar_tramite_pago,
    sincronizar_pagos_en_informe,
    total_pago_comunicacion,
)
from app.dominio.tramite_pago_catalogos import (
    GUIA_REGISTRO_SIIF,
    GUIAS_HITOS_PAGO,
    TIPOS_ADQUISICION_GIL010,
    TIPOS_MOVIMIENTO_GRF087,
)

pytestmark = pytest.mark.tier1


def _expediente_base() -> Expediente:
    return Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        numero_contrato="CO1.PCCNTR.9999001",
        objeto="Compra de señalización y elementos de dotación",
        tipo_contrato="Compraventa",
        adjudicatario="PROVEEDOR PRUEBA SAS",
        nit_adjudicatario="900123456-7",
        supervisor="Ana Pérez",
        lugar_ejecucion="Vélez, Santander",
        valor_adjudicado=Decimal("5000000"),
        fecha_suscripcion=date(2026, 3, 1),
        fecha_terminacion=date(2026, 6, 30),
        cdp=CertificadoDisponibilidad(numero="123", rubro="A-02-02-01"),
        registro_presupuestal=RegistroPresupuestal(
            numero="79020",
            fecha=date(2026, 3, 5),
            dependencia="954610",
            fuente="Propios",
        ),
        facturas=(
            FacturaExpediente(numero="FE-037", fecha=date(2026, 7, 10), valor=Decimal("2500000")),
        ),
    )


def test_catalogos_oficiales_estan_completos() -> None:
    assert len(GUIA_REGISTRO_SIIF) == 3
    assert len(GUIAS_HITOS_PAGO) == 6
    assert "CONTRATO" in TIPOS_ADQUISICION_GIL010
    assert TIPOS_MOVIMIENTO_GRF087[102] == "Nota de entrada elementos de consumo"
    assert TIPOS_MOVIMIENTO_GRF087[202] == "Nota de entrada elementos devolutivos"


def test_inferir_naturaleza_contrato_cubre_las_tres_ramas() -> None:
    exp_bienes = Expediente(objeto="Compra de materiales", items=(ItemPrecio(1, "Balón", "UND", Decimal("1"), Decimal("100")),))
    assert inferir_naturaleza_contrato(exp_bienes, InformeSupervision()) == NaturalezaContratoPago.BIENES

    exp_servicios = Expediente(objeto="Prestación de servicios de vigilancia")
    assert inferir_naturaleza_contrato(exp_servicios, InformeSupervision()) == NaturalezaContratoPago.SERVICIOS

    exp_mixto = Expediente(objeto="Suministro de equipos y servicio de mantenimiento")
    assert inferir_naturaleza_contrato(exp_mixto, InformeSupervision()) == NaturalezaContratoPago.MIXTO

    exp_vacio = Expediente(objeto="Objeto genérico")
    assert inferir_naturaleza_contrato(exp_vacio, InformeSupervision()) == NaturalezaContratoPago.BIENES


def test_precargar_tramite_pago_bienes_y_servicios() -> None:
    exp = _expediente_base()
    inf = InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.9999001"),
        clasificacion=Clasificacion.PUBLICA,
    )
    entrega = VerificacionEntrega(
        elementos=(
            ElementoEntrega(identificador="e1", numero=1, descripcion="Señal", cantidad_recibida=Decimal("10")),
        )
    )
    ahora = datetime(2026, 7, 15, 10, 0, tzinfo=timezone.utc)
    t1 = precargar_tramite_pago(
        exp, inf, entrega, numero_pago=1, hoy=date(2026, 7, 15), ahora=ahora
    )
    assert t1.tipo_pago == TipoPago.TOTAL
    assert t1.es_primer_desembolso is True
    assert t1.mes_cobro == "JUL"
    assert t1.acta_recibo.cantidad_consumo == 10
    assert t1.comunicacion_obligacion.numero_rp == "79020"
    assert len(t1.comunicacion_obligacion.filas_rp) == 1
    assert t1.hitos[2].estado == EstadoHitoPago.PENDIENTE

    exp_serv = Expediente(objeto="Servicios de consultoría")
    t2 = precargar_tramite_pago(
        exp_serv, InformeSupervision(), VerificacionEntrega(), numero_pago=2, hoy=date(2026, 8, 1)
    )
    assert t2.tipo_pago == TipoPago.PARCIAL
    assert t2.es_primer_desembolso is False
    assert t2.naturaleza == NaturalezaContratoPago.SERVICIOS
    hito_almacen = next(h for h in t2.hitos if h.codigo == CodigoHitoPago.INGRESO_ALMACEN.value)
    assert hito_almacen.estado == EstadoHitoPago.NO_APLICA
    assert t2.acta_recibo.cantidad_consumo is None
    assert t2.comunicacion_obligacion.filas_rp == ()
    assert t2.comunicacion_obligacion.concepto_pago == ""

    exp_sin_fact = Expediente(numero_contrato="C-123")
    t3 = precargar_tramite_pago(
        exp_sin_fact, InformeSupervision(), VerificacionEntrega(), numero_pago=1, hoy=date(2026, 9, 1)
    )
    assert t3.comunicacion_obligacion.concepto_pago == "Pago Contrato No. C-123"


def test_evaluar_plazo_siif_cubre_todos_los_niveles() -> None:
    hoy = date(2026, 7, 10)
    assert evaluar_plazo_siif(date(2026, 7, 1), True, hoy).nivel == "ok"
    assert evaluar_plazo_siif(None, False, hoy).nivel == "sin_fecha"
    assert evaluar_plazo_siif(date(2026, 7, 12), False, hoy).nivel == "ok"
    assert evaluar_plazo_siif(date(2026, 7, 9), False, hoy).nivel == "ok"
    assert evaluar_plazo_siif(date(2026, 7, 8), False, hoy).nivel == "alerta"
    assert evaluar_plazo_siif(date(2026, 7, 7), False, hoy).nivel == "critico"
    vencido = evaluar_plazo_siif(date(2026, 7, 5), False, hoy)
    assert vencido.nivel == "critico"
    assert "vencido" in vencido.mensaje.lower()


def test_cadenas_siif_y_nombres_paquetes() -> None:
    assert (
        construir_cadena_observaciones_siif("36-02-00-068-954610", "CO1.PCCNTR.1", "sup@sena.edu.co")
        == "#$36-02-00-068-954610;CO1.PCCNTR.1;sup@sena.edu.co#$"
    )
    assert "PENDIENTE_PCI" in construir_cadena_observaciones_siif("", "", "")
    assert (
        construir_asunto_envio_manual_siif("36-02-00-068-954610", "037", "sup@sena.edu.co")
        == "36-02-00-068-954610;037;sup@sena.edu.co"
    )
    nombres = construir_nombres_paquetes_secop("037", "45897657", "79020", "jul", 2026)
    assert nombres.fv == "FV_037_45897657_79020_JUL_2026.pdf"
    assert nombres.gf == "GF_45897657_79020_JUL_2026.pdf"
    assert nombres.gc == "GC_45897657_79020_JUL_2026.pdf"
    vacios = construir_nombres_paquetes_secop("", "", "", "", 2026)
    assert vacios.fv == "FV_FACTURA_NIT_RP_MES_2026.pdf"


def test_requisitos_paquetes_y_vigencias() -> None:
    hoy = date(2026, 7, 30)
    tramite_bienes = TramitePago(
        naturaleza=NaturalezaContratoPago.BIENES,
        es_primer_desembolso=True,
        es_persona_juridica=True,
        checklist_paquetes=("fv_factura", "gf_rut"),
        vigencias=VerificacionVigenciaDocumento(
            fecha_rut=date(2026, 5, 1),
            fecha_parafiscales=date(2026, 6, 1),
            fecha_certificacion_bancaria=None,
        ),
    )
    reqs = {r.clave: r for r in evaluar_requisitos_paquetes(tramite_bienes, hoy)}
    assert reqs["fv_factura"].marcado is True
    assert reqs["gf_rut"].estado_vigencia == "vigente"
    assert reqs["gf_parafiscales"].estado_vigencia == "vencido"
    assert reqs["gf_bancaria"].estado_vigencia == "sin_fecha"
    assert reqs["gf_ss_natural"].aplica is False
    assert reqs["gf_grf087"].aplica is True
    assert reqs["gc_notas_almacen"].aplica is True

    tramite_servicios = TramitePago(
        naturaleza=NaturalezaContratoPago.SERVICIOS,
        es_primer_desembolso=False,
        incluye_modificacion=False,
        es_persona_juridica=False,
    )
    reqs_s = {r.clave: r for r in evaluar_requisitos_paquetes(tramite_servicios, hoy)}
    assert reqs_s["gf_bancaria"].estado_vigencia == "no_aplica"
    assert reqs_s["gf_grf087"].aplica is False
    assert reqs_s["gc_notas_almacen"].aplica is False
    assert reqs_s["gf_ss_natural"].aplica is True


def test_correos_total_y_pendientes() -> None:
    com = DatosComunicacionObligacion(
        numero_contrato="CO1.PCCNTR.10",
        numero_factura="FE-1",
        objeto="Compra de insumos",
        proveedor="ACME SAS",
        nit_cedula="900111222",
        valor_antes_iva=Decimal("1000"),
        valor_iva=Decimal("190"),
        valor_notas_credito=Decimal("50"),
        valor_notas_debito=Decimal("10"),
        numero_rp="1234",
        filas_rp=(FilaPresupuestalRP(dependencia="954610", posicion_gasto="C-1", fuente="Propios", recurso="27", valor_pac=Decimal("1150")),),
        uso_presupuestal="A-02",
        numero_cuenta="123456",
        banco="BBVA",
    )
    assert total_pago_comunicacion(com) == Decimal("1150")
    assert total_pago_comunicacion(DatosComunicacionObligacion()) == Decimal("0")

    tramite = TramitePago(
        acta_recibo=DatosActaRecibo(valor_total=Decimal("1150"), supervisor_correo="sup@sena.edu.co"),
        comunicacion_obligacion=com,
        mes_cobro="JUL",
        anio_cobro=2026,
    )
    correos = construir_correos_tramite_pago(tramite, date(2026, 7, 31))
    assert correos.subdirector.asunto == "954610_PAGO_BIENES Y SERVICIOS_31JUL2026"
    assert "GF_900111222_1234_JUL_2026.pdf" in correos.subdirector.cuerpo
    assert "BBVA" in correos.subdirector.cuerpo
    assert "lreyeso@sena.edu.co" == correos.almacen.para
    assert "#$36-02-00-068-954610;CO1.PCCNTR.10;sup@sena.edu.co#$" in correos.proveedor_siif.cuerpo

    # Pendientes vacíos vs completos
    assert len(pendientes_gil_f_010(DatosActaRecibo(acta_numero=""))) == 12
    acta_ok = DatosActaRecibo(
        acta_numero="1",
        fecha=date(2026, 7, 1),
        ciudad_municipio="Vélez",
        numero_acto_administrativo="C-1",
        proveedor="ACME",
        nit_cedula="900",
        valor_total=Decimal("100"),
        objeto="Compra",
        observaciones_fichas="Ficha 1234",
        supervisor_nombre="Ana",
        supervisor_identificacion="123",
        supervisor_correo="a@sena.edu.co",
    )
    assert pendientes_gil_f_010(acta_ok) == ()

    assert len(pendientes_grf_f_087(DatosRelacionAlmacen())) == 9
    rel_ok = DatosRelacionAlmacen(
        numero_contrato="C-1",
        contratista="ACME",
        nit_cedula="900",
        numero_factura="FE-1",
        fecha_factura=date(2026, 7, 1),
        notas=(NotaEntradaAlmacen(numero_nota="10"),),
        supervisor_nombre="Ana",
        supervisor_cedula="123",
        supervisor_correo="a@sena.edu.co",
    )
    assert pendientes_grf_f_087(rel_ok) == ()

    assert len(pendientes_grf_f_089(DatosComunicacionObligacion())) == 10
    assert pendientes_grf_f_089(com) == ()

    assert formatear_fecha_corta_ddmmyyyy(None) == ""
    assert formatear_fecha_corta_ddmmyyyy(date(2026, 7, 1)) == "01/07/2026"


def test_precarga_integrada_perfil_facturas_banco_vigencias_y_recibidas() -> None:
    exp = Expediente(
        numero_contrato="CO1.PCCNTR.999",
        objeto="Suministro de equipos y materiales",
        adjudicatario="Proveedor Integral SAS",
        nit_adjudicatario="900555666-1",
        valor_adjudicado=Decimal("2000000"),
        supervisor="Nombre Expediente",
        facturas=(
            FacturaExpediente(
                numero="FE-10",
                fecha=date(2026, 7, 1),
                valor=Decimal("1190000"),
                subtotal=Decimal("1000000"),
                iva=Decimal("190000"),
            ),
            FacturaExpediente(
                numero="FE-11",
                fecha=date(2026, 7, 10),
                valor=Decimal("500000"),
                subtotal=Decimal("500000"),
                iva=None,
            ),
        ),
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.RUT,
                fecha=date(2026, 5, 1),
            ),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.CERTIFICACION_BANCARIA,
                fecha=date(2026, 7, 5),
                banco="Bancolombia",
                tipo_cuenta="corriente",
                numero_cuenta="123-456789-01",
            ),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 7, 6),
            ),
        ),
        aportes_seguridad_social=(
            AporteSeguridadSocial(periodo="2026-06", fecha_pago=date(2026, 7, 3)),
            AporteSeguridadSocial(periodo="2026-07", fecha_pago=None),
        ),
    )
    entrega = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e1",
                numero=1,
                descripcion="Resma papel",
                cantidad_recibida=Decimal("5"),
                clasificacion_bien="consumo",
            ),
            ElementoEntrega(
                identificador="e2",
                numero=2,
                descripcion="Computador",
                cantidad_recibida=Decimal("2"),
                clasificacion_bien="devolutivo",
            ),
            ElementoEntrega(
                identificador="e3",
                numero=3,
                descripcion="Sin recibir",
                cantidad_recibida=None,
                clasificacion_bien="consumo",
            ),
        ),
        recibidas=(
            RecibidaEntrega(
                identificador="r1",
                numero=1,
                partidas=(
                    PartidaRecibida(elemento_id="e1", cantidad=Decimal("3")),
                    PartidaRecibida(elemento_id="e2", cantidad=Decimal("1")),
                ),
            ),
            RecibidaEntrega(
                identificador="r2",
                numero=2,
                anulada_en=datetime(2026, 7, 2, tzinfo=timezone.utc),
                partidas=(PartidaRecibida(elemento_id="e1", cantidad=Decimal("99")),),
            ),
        ),
    )
    perfil = PerfilSupervisor(
        nombre="Ana María Pérez",
        identificacion="1098765432",
        cargo="Instructora",
        correo="aperez@sena.edu.co",
        contacto="3100001111",
    )

    t1 = precargar_tramite_pago(
        exp,
        InformeSupervision(),
        entrega,
        numero_pago=1,
        hoy=date(2026, 7, 15),
        perfil_supervisor=perfil,
        factura_numero="FE-10",
        recibidas_ids=("r1", "r2"),
    )
    assert t1.factura_seleccionada == "FE-10"
    assert t1.comunicacion_obligacion.valor_antes_iva == Decimal("1000000")
    assert t1.comunicacion_obligacion.valor_iva == Decimal("190000")
    assert t1.relacion_almacen.iva == Decimal("190000")
    assert t1.comunicacion_obligacion.banco == "Bancolombia"
    assert t1.comunicacion_obligacion.tipo_cuenta == "corriente"
    assert t1.comunicacion_obligacion.numero_cuenta == "123-456789-01"
    assert t1.vigencias.fecha_rut == date(2026, 5, 1)
    assert t1.vigencias.fecha_parafiscales == date(2026, 7, 3)
    assert t1.vigencias.fecha_certificacion_bancaria == date(2026, 7, 5)
    assert t1.acta_recibo.supervisor_nombre == "Ana María Pérez"
    assert t1.acta_recibo.supervisor_identificacion == "1098765432"
    assert t1.acta_recibo.supervisor_cargo == "Instructora"
    assert t1.acta_recibo.supervisor_correo == "aperez@sena.edu.co"
    assert t1.acta_recibo.supervisor_contacto == "3100001111"
    assert t1.acta_recibo.cantidad_consumo == 3
    assert t1.acta_recibo.cantidad_devolutivos == 1

    t2 = precargar_tramite_pago(
        exp,
        InformeSupervision(),
        entrega,
        numero_pago=2,
        hoy=date(2026, 7, 15),
        factura_numero="NO-EXISTE",
    )
    assert t2.factura_seleccionada == "FE-11"
    assert t2.comunicacion_obligacion.valor_antes_iva == Decimal("500000")
    assert t2.comunicacion_obligacion.valor_iva == Decimal("0")
    assert t2.acta_recibo.cantidad_consumo == 5
    assert t2.acta_recibo.cantidad_devolutivos == 2


def test_saldo_acumulado_y_sincronizacion_en_informe() -> None:
    exp_sin_valor = Expediente()
    inf_vacio = InformeSupervision()
    res_sin = calcular_saldo_acumulado_pagos(exp_sin_valor, inf_vacio, ())
    assert res_sin.valor_vigente is None
    assert res_sin.excede_valor_vigente is False

    assert sincronizar_pagos_en_informe(inf_vacio, exp_sin_valor, ()) is inf_vacio
    tramite_vacio = TramitePago(identificador="vacio", numero_pago=1)
    assert sincronizar_pagos_en_informe(inf_vacio, exp_sin_valor, (tramite_vacio,)) is inf_vacio

    exp = Expediente(valor_adjudicado=Decimal("500"))
    inf = InformeSupervision(valor_actual=Campo("$ 1.000.000"))
    t1 = TramitePago(
        identificador="p1",
        numero_pago=1,
        acta_recibo=DatosActaRecibo(fecha=date(2026, 7, 1)),
        relacion_almacen=DatosRelacionAlmacen(numero_factura="FE-1", fecha_factura=date(2026, 7, 2)),
        comunicacion_obligacion=DatosComunicacionObligacion(
            numero_factura="FE-1",
            valor_antes_iva=Decimal("400000"),
            valor_iva=Decimal("0"),
        ),
    )
    t2 = TramitePago(
        identificador="p2",
        numero_pago=2,
        acta_recibo=DatosActaRecibo(fecha=date(2026, 7, 10)),
        comunicacion_obligacion=DatosComunicacionObligacion(
            numero_factura="FE-2",
            valor_antes_iva=Decimal("600000"),
            valor_iva=Decimal("0"),
        ),
    )
    saldo_parcial = calcular_saldo_acumulado_pagos(exp, inf, (t1,))
    assert saldo_parcial.saldo_restante == Decimal("600000")
    assert saldo_parcial.porcentaje_ejecutado == Decimal("40.00")
    assert saldo_parcial.excede_valor_vigente is False

    saldo_total = calcular_saldo_acumulado_pagos(exp, inf, (t1, t2))
    assert saldo_total.saldo_restante == Decimal("0")
    assert saldo_total.excede_valor_vigente is False
    assert "100 %" in saldo_total.mensaje

    t3 = TramitePago(
        identificador="p3",
        numero_pago=3,
        comunicacion_obligacion=DatosComunicacionObligacion(
            numero_factura="FE-3",
            valor_antes_iva=Decimal("100000"),
        ),
    )
    saldo_excedido = calcular_saldo_acumulado_pagos(exp, inf, (t1, t2, t3))
    assert saldo_excedido.excede_valor_vigente is True
    assert saldo_excedido.saldo_restante == Decimal("-100000")

    inf_sinc = sincronizar_pagos_en_informe(inf, exp, (t2, t1))
    assert len(inf_sinc.avance_financiero) == 2
    assert inf_sinc.avance_financiero[0].numero_factura == "FE-1"
    assert inf_sinc.avance_financiero[0].valor_ejecutado == Decimal("400000")
    assert inf_sinc.avance_financiero[0].saldo == Decimal("600000")
    assert inf_sinc.avance_financiero[1].numero_factura == "FE-2"
    assert inf_sinc.avance_financiero[1].valor_ejecutado == Decimal("1000000")
    assert inf_sinc.avance_financiero[1].porcentaje == Decimal("100.00")

    inf_sin_val = sincronizar_pagos_en_informe(inf_vacio, exp_sin_valor, (t1,))
    assert inf_sin_val.avance_financiero[0].saldo is None
    assert inf_sin_val.avance_financiero[0].porcentaje is None

    saldo_exp = calcular_saldo_acumulado_pagos(
        Expediente(valor_adjudicado=Decimal("1000000")), inf_vacio, (t1,)
    )
    assert saldo_exp.valor_vigente == Decimal("1000000")
