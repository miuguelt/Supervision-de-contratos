"""Tier 1 — bitácora verificable de la modificación contractual.

Comprueba lo que hace creíble a la Sección 7: que cada advertencia nazca de un hecho del
expediente, que el estado que deja el supervisor sobreviva a una nueva derivación, que la
cadena de huellas delate cualquier cambio posterior y que una modificación formalizada quede
contando contra el tope legal de la siguiente.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.dominio.bitacora_modificaciones import (
    CODIGO_CDP_FUENTES,
    CODIGO_CDP_SALDO,
    CODIGO_DUPLICIDAD,
    CODIGO_FACTURA_EXCEDE,
    CODIGO_GARANTIA,
    CODIGO_TOPE_50,
    PREFIJO_FACTURA_DUPLICADA,
    PREFIJO_FACTURA_PLAZO,
    PREFIJO_FACTURA_SUSPENSION,
    PREFIJO_PARSEO,
    PREFIJO_PRECIO,
    PREFIJO_REDONDEO,
    acumular_modificacion_en_expediente,
    advertencias_de_diagnostico,
    advertencias_de_facturacion,
    advertencias_de_parseo,
    advertencias_persistentes,
    advertencias_vigentes,
    buscar_advertencia,
    combinar_advertencias,
    fusionar_advertencias,
    huella_asiento,
    marcar_advertencia,
    modificacion_formalizada,
    registrar,
    resumen_integridad,
    retirar_facturas_de_soporte,
    retirar_fuentes_por_archivo,
    texto_canonico,
    verificar,
)
from app.dominio.modelos import (
    AccionBitacora,
    AdvertenciaModificacion,
    AfectacionPresupuestal,
    BitacoraModificaciones,
    CambioInforme,
    Campo,
    CategoriaAdvertencia,
    CertificadoDisponibilidad,
    DetalleJustificacionModificacion,
    EstadoAdvertencia,
    EstadoTramiteModificacion,
    Expediente,
    FacturaExpediente,
    FuenteModificacion,
    InformeSupervision,
    ItemModificacion,
    ItemPrecio,
    ModificacionContrato,
    RegistroPresupuestal,
    Severidad,
    TipoFuenteModificacion,
    TipoModificacion,
)
from app.dominio.modificaciones import analizar_viabilidad_modificacion

pytestmark = pytest.mark.tier1

AHORA = datetime(2026, 12, 1, 9, 30, 0)
LUEGO = datetime(2026, 12, 2, 8, 0, 0)


# --------------------------------------------------------------------------------------
# Material de apoyo
# --------------------------------------------------------------------------------------


def expediente_con_items() -> Expediente:
    """Contrato de materiales deportivos con dos ítems y su CDP, como el de muestra."""
    return Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        objeto="Compra de materiales de formación del área de deportes.",
        valor_adjudicado=Decimal("10000000"),
        fecha_terminacion=date(2026, 12, 20),
        items=(
            ItemPrecio(
                numero=6,
                descripcion="Balón de voleibol profesional tamaño oficial.",
                unidad="UND",
                cantidad=Decimal("4"),
                precio_unitario_adjudicado=Decimal("187000"),
            ),
            ItemPrecio(
                numero=7,
                descripcion="Balón de fútbol sala para escenarios cubiertos.",
                unidad="UND",
                cantidad=Decimal("2"),
                precio_unitario_adjudicado=Decimal("197625"),
            ),
        ),
    )


def detalle_adicion(**extra) -> DetalleJustificacionModificacion:
    base = {
        "activa": True,
        "tipo": TipoModificacion.ADICION_VALOR,
        "area_solicitante": "Bienestar al Aprendiz",
        "necesidad_tecnica": "Atender la demanda del semestre.",
        "items": (
            ItemModificacion(
                numero=6,
                descripcion="Balón de voleibol profesional tamaño oficial.",
                unidad="UND",
                cantidad_modificada=Decimal("5"),
                valor_unitario=Decimal("187000"),
                origen_solicitud="Bienestar (5)",
            ),
        ),
    }
    base.update(extra)
    return DetalleJustificacionModificacion(**base)


def diagnosticar(expediente, detalle, informe=None):
    return analizar_viabilidad_modificacion(expediente, informe, detalle)


# --------------------------------------------------------------------------------------
# Advertencias de parseo
# --------------------------------------------------------------------------------------


def test_un_aviso_de_lectura_se_vuelve_advertencia_con_su_origen() -> None:
    advertencias = advertencias_de_parseo(
        [("Solicitud Deportes", "No se identificaron ítems válidos en la solicitud.")],
        AHORA,
    )
    assert len(advertencias) == 1
    advertencia = advertencias[0]
    assert advertencia.codigo.startswith(PREFIJO_PARSEO)
    assert advertencia.categoria is CategoriaAdvertencia.PARSEO
    assert advertencia.severidad is Severidad.MEDIA
    assert "Solicitud Deportes" in advertencia.mensaje
    assert advertencia.fuente == "Solicitud Deportes"
    assert advertencia.registrada == AHORA


def test_un_aviso_vacio_no_deja_advertencia() -> None:
    assert advertencias_de_parseo([("Hoja 1", "   "), ("Hoja 2", "")], AHORA) == ()


def test_el_aviso_sin_origen_queda_a_nombre_de_la_solicitud() -> None:
    advertencia = advertencias_de_parseo([("", "Encabezado ilegible.")], AHORA)[0]
    assert advertencia.fuente == "Solicitud"
    assert "«Solicitud»" in advertencia.mensaje


def test_el_codigo_no_se_queda_vacio_cuando_el_origen_no_tiene_letras() -> None:
    advertencia = advertencias_de_parseo([("###", "Encabezado ilegible.")], AHORA)[0]
    assert "SIN-NOMBRE" in advertencia.codigo


# --------------------------------------------------------------------------------------
# Advertencias del diagnóstico
# --------------------------------------------------------------------------------------


def test_la_adicion_dentro_del_tope_no_levanta_la_advertencia_legal() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion()
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    codigos = {a.codigo for a in advertencias}
    assert CODIGO_TOPE_50 not in codigos
    # Una adición sí obliga a ampliar amparos, y eso queda dicho.
    assert CODIGO_GARANTIA in codigos


def test_la_adicion_sobre_el_tope_levanta_la_advertencia_alta_con_las_cifras() -> None:
    expediente = replace(expediente_con_items(), valor_adjudicado=Decimal("1000000"))
    detalle = detalle_adicion()
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    tope = next(a for a in advertencias if a.codigo == CODIGO_TOPE_50)
    assert tope.severidad is Severidad.ALTA
    assert tope.categoria is CategoriaAdvertencia.TOPE_LEGAL
    assert "$500.000" in tope.mensaje
    assert "Ley 80 de 1993" in tope.recomendacion


def test_la_adicion_sin_saldo_en_el_cdp_queda_como_advertencia_alta() -> None:
    expediente = replace(
        expediente_con_items(),
        cdp=CertificadoDisponibilidad(
            numero="8526", valor_total=Decimal("100000"), saldo=Decimal("100000")
        ),
    )
    detalle = detalle_adicion()
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    saldo = next(a for a in advertencias if a.codigo == CODIGO_CDP_SALDO)
    assert saldo.severidad is Severidad.ALTA
    assert "Decreto 111 de 1996" in saldo.recomendacion


def test_el_cdp_con_varias_fuentes_informa_el_saldo_de_cada_dependencia() -> None:
    expediente = replace(
        expediente_con_items(),
        cdp=CertificadoDisponibilidad(
            numero="8526",
            valor_total=Decimal("20000000"),
            saldo=Decimal("20000000"),
            afectaciones=(
                AfectacionPresupuestal(
                    dependencia="Centro Agroempresarial",
                    fuente="Nación",
                    valor_inicial=Decimal("20000000"),
                ),
            ),
        ),
        registros_presupuestales=(
            RegistroPresupuestal(
                numero="1", valor_inicial=Decimal("500000"), dependencia="Centro Agroempresarial"
            ),
        ),
    )
    detalle = detalle_adicion()
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    fuentes = next(a for a in advertencias if a.codigo == CODIGO_CDP_FUENTES)
    assert fuentes.severidad is Severidad.INFORMATIVA
    assert "Centro Agroempresarial" in fuentes.mensaje


def test_los_items_repetidos_entre_areas_quedan_advertidos() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(
        items=(
            ItemModificacion(
                numero=6,
                descripcion="Balón de voleibol profesional tamaño oficial.",
                unidad="UND",
                cantidad_modificada=Decimal("9"),
                valor_unitario=Decimal("187000"),
                origen_solicitud="Bienestar (5) + Formación (4)",
            ),
        )
    )
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    duplicidad = next(a for a in advertencias if a.codigo == CODIGO_DUPLICIDAD)
    assert duplicidad.categoria is CategoriaAdvertencia.DUPLICIDAD
    assert "6" in duplicidad.mensaje


def test_el_precio_distinto_al_adjudicado_se_advierte_por_numero_de_item() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(
        items=(
            ItemModificacion(
                numero=6,
                descripcion="Balón de voleibol profesional tamaño oficial.",
                unidad="UND",
                cantidad_modificada=Decimal("2"),
                valor_unitario=Decimal("250000"),
                origen_solicitud="Bienestar (2)",
            ),
        )
    )
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    precio = next(a for a in advertencias if a.codigo == f"{PREFIJO_PRECIO}-6")
    assert precio.categoria is CategoriaAdvertencia.PRECIO
    assert precio.severidad is Severidad.MEDIA


def test_el_subtotal_que_no_cuadra_queda_como_nota_informativa() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(
        items=(
            ItemModificacion(
                numero=6,
                descripcion="Balón de voleibol profesional tamaño oficial.",
                unidad="UND",
                cantidad_modificada=Decimal("2"),
                valor_unitario=Decimal("187000"),
                subtotal_declarado=Decimal("374500"),
                origen_solicitud="Bienestar (2)",
            ),
        )
    )
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    redondeo = next(a for a in advertencias if a.codigo == f"{PREFIJO_REDONDEO}-6")
    assert redondeo.severidad is Severidad.INFORMATIVA


def test_la_modificacion_administrativa_no_pide_ampliar_amparos() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(
        tipo=TipoModificacion.MODIFICACION_ADMINISTRATIVA,
        items=(),
        clausula_anterior="Sede Vélez",
        clausula_nueva="Sede Vélez y Subsede Barbosa",
    )
    advertencias = advertencias_de_diagnostico(
        detalle, diagnosticar(expediente, detalle), AHORA
    )
    assert CODIGO_GARANTIA not in {a.codigo for a in advertencias}


def test_el_mensaje_de_precio_sin_numero_de_item_usa_el_texto_como_codigo() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion()
    diagnostico = replace(
        diagnosticar(expediente, detalle),
        diferencias_precio=("El precio de la solicitud no coincide con el adjudicado.",),
    )
    advertencias = advertencias_de_diagnostico(detalle, diagnostico, AHORA)
    precio = next(a for a in advertencias if a.codigo.startswith(PREFIJO_PRECIO))
    assert precio.codigo != f"{PREFIJO_PRECIO}-6"
    assert "EL-PRECIO" in precio.codigo


# --------------------------------------------------------------------------------------
# Advertencias de facturación
# --------------------------------------------------------------------------------------


def test_sin_facturas_no_hay_advertencias_de_facturacion() -> None:
    expediente = expediente_con_items()
    assert advertencias_de_facturacion(expediente, None, detalle_adicion(), AHORA) == ()


def test_la_factura_sin_numero_no_cuenta_como_radicada() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(FacturaExpediente(numero="   ", valor=Decimal("50000000")),),
    )
    assert advertencias_de_facturacion(expediente, None, detalle_adicion(), AHORA) == ()


def test_la_facturacion_sobre_el_valor_vigente_es_advertencia_alta() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-1", fecha=date(2026, 12, 1), valor=Decimal("11000000")
            ),
        ),
    )
    advertencias = advertencias_de_facturacion(
        expediente, None, detalle_adicion(), AHORA
    )
    excede = next(a for a in advertencias if a.codigo == CODIGO_FACTURA_EXCEDE)
    assert excede.severidad is Severidad.ALTA
    assert excede.categoria is CategoriaAdvertencia.FACTURACION
    assert "$1.000.000" in excede.mensaje


def test_el_valor_actual_del_informe_manda_sobre_el_adjudicado() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(FacturaExpediente(numero="FE-1", valor=Decimal("11000000")),),
    )
    informe = InformeSupervision(valor_actual=Campo("$14.000.000"))
    assert (
        advertencias_de_facturacion(expediente, informe, detalle_adicion(), AHORA) == ()
    )


def test_el_informe_sin_valor_actual_cae_en_el_valor_adjudicado() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(FacturaExpediente(numero="FE-1", valor=Decimal("11000000")),),
    )
    informe = InformeSupervision(valor_actual=Campo(""))
    advertencias = advertencias_de_facturacion(
        expediente, informe, detalle_adicion(), AHORA
    )
    assert CODIGO_FACTURA_EXCEDE in {a.codigo for a in advertencias}


def test_sin_valor_del_contrato_no_se_puede_comparar_la_facturacion() -> None:
    expediente = replace(
        expediente_con_items(),
        valor_adjudicado=None,
        facturas=(FacturaExpediente(numero="FE-1", valor=Decimal("11000000")),),
    )
    advertencias = advertencias_de_facturacion(
        expediente, None, detalle_adicion(), AHORA
    )
    assert CODIGO_FACTURA_EXCEDE not in {a.codigo for a in advertencias}


def test_la_factura_dentro_de_la_suspension_queda_advertida() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-9", fecha=date(2026, 11, 20), valor=Decimal("100000")
            ),
        ),
    )
    detalle = detalle_adicion(
        tipo=TipoModificacion.SUSPENSION_REINICIO,
        items=(),
        fecha_suspension=date(2026, 11, 15),
        fecha_reinicio=date(2026, 11, 30),
    )
    advertencias = advertencias_de_facturacion(expediente, None, detalle, AHORA)
    suspension = next(
        a for a in advertencias if a.codigo.startswith(PREFIJO_FACTURA_SUSPENSION)
    )
    assert "20/11/2026" in suspension.mensaje


def test_la_suspension_sin_reinicio_sigue_cubriendo_las_facturas_posteriores() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-9", fecha=date(2026, 11, 20), valor=Decimal("100000")
            ),
        ),
    )
    detalle = detalle_adicion(
        tipo=TipoModificacion.SUSPENSION_REINICIO,
        items=(),
        fecha_suspension=date(2026, 11, 15),
    )
    advertencias = advertencias_de_facturacion(expediente, None, detalle, AHORA)
    assert any(a.codigo.startswith(PREFIJO_FACTURA_SUSPENSION) for a in advertencias)


def test_la_factura_anterior_a_la_suspension_no_se_advierte() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-9", fecha=date(2026, 11, 1), valor=Decimal("100000")
            ),
        ),
    )
    detalle = detalle_adicion(
        tipo=TipoModificacion.SUSPENSION_REINICIO,
        items=(),
        fecha_suspension=date(2026, 11, 15),
        fecha_reinicio=date(2026, 11, 30),
    )
    advertencias = advertencias_de_facturacion(expediente, None, detalle, AHORA)
    assert not any(
        a.codigo.startswith(PREFIJO_FACTURA_SUSPENSION) for a in advertencias
    )


def test_la_factura_despues_del_reinicio_no_se_advierte_como_suspendida() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-9", fecha=date(2026, 12, 5), valor=Decimal("100000")
            ),
        ),
    )
    detalle = detalle_adicion(
        tipo=TipoModificacion.SUSPENSION_REINICIO,
        items=(),
        fecha_suspension=date(2026, 11, 15),
        fecha_reinicio=date(2026, 11, 30),
    )
    advertencias = advertencias_de_facturacion(expediente, None, detalle, AHORA)
    assert not any(
        a.codigo.startswith(PREFIJO_FACTURA_SUSPENSION) for a in advertencias
    )


def test_la_factura_posterior_a_la_terminacion_vigente_se_advierte() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-3", fecha=date(2027, 1, 10), valor=Decimal("100000")
            ),
        ),
    )
    advertencias = advertencias_de_facturacion(
        expediente, None, detalle_adicion(), AHORA
    )
    plazo = next(a for a in advertencias if a.codigo.startswith(PREFIJO_FACTURA_PLAZO))
    assert "20/12/2026" in plazo.mensaje


def test_la_prorroga_propuesta_corre_la_fecha_contra_la_que_se_compara() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-3", fecha=date(2027, 1, 10), valor=Decimal("100000")
            ),
        ),
    )
    detalle = detalle_adicion(
        tipo=TipoModificacion.PRORROGA_PLAZO,
        items=(),
        dias_adicionales=30,
        nueva_fecha_terminacion=date(2027, 1, 19),
    )
    advertencias = advertencias_de_facturacion(expediente, None, detalle, AHORA)
    assert not any(a.codigo.startswith(PREFIJO_FACTURA_PLAZO) for a in advertencias)


def test_sin_fecha_de_terminacion_no_se_juzga_el_plazo_de_la_factura() -> None:
    expediente = replace(
        expediente_con_items(),
        fecha_terminacion=None,
        facturas=(
            FacturaExpediente(
                numero="FE-3", fecha=date(2027, 1, 10), valor=Decimal("100000")
            ),
        ),
    )
    advertencias = advertencias_de_facturacion(
        expediente, None, detalle_adicion(), AHORA
    )
    assert not any(a.codigo.startswith(PREFIJO_FACTURA_PLAZO) for a in advertencias)


def test_la_factura_sin_fecha_no_dispara_las_comprobaciones_de_calendario() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(FacturaExpediente(numero="FE-3", valor=Decimal("100000")),),
    )
    advertencias = advertencias_de_facturacion(
        expediente, None, detalle_adicion(), AHORA
    )
    assert advertencias == ()


def test_dos_facturas_con_el_mismo_numero_y_otro_valor_se_advierten() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-7", fecha=date(2026, 12, 1), valor=Decimal("100000")
            ),
            FacturaExpediente(
                numero="FE-7", fecha=date(2026, 12, 1), valor=Decimal("250000")
            ),
        ),
    )
    advertencias = advertencias_de_facturacion(
        expediente, None, detalle_adicion(), AHORA
    )
    duplicada = next(
        a for a in advertencias if a.codigo.startswith(PREFIJO_FACTURA_DUPLICADA)
    )
    assert "FE-7" in duplicada.mensaje


def test_la_misma_factura_repetida_con_igual_valor_no_se_advierte() -> None:
    expediente = replace(
        expediente_con_items(),
        facturas=(
            FacturaExpediente(
                numero="FE-7", fecha=date(2026, 12, 1), valor=Decimal("100000")
            ),
            FacturaExpediente(
                numero="FE-7", fecha=date(2026, 12, 1), valor=Decimal("100000")
            ),
        ),
    )
    advertencias = advertencias_de_facturacion(
        expediente, None, detalle_adicion(), AHORA
    )
    assert not any(
        a.codigo.startswith(PREFIJO_FACTURA_DUPLICADA) for a in advertencias
    )


# --------------------------------------------------------------------------------------
# Memoria del conjunto vigente
# --------------------------------------------------------------------------------------


def advertencia(codigo: str, **extra) -> AdvertenciaModificacion:
    base = {
        "codigo": codigo,
        "categoria": CategoriaAdvertencia.TOPE_LEGAL,
        "severidad": Severidad.ALTA,
        "mensaje": f"Mensaje de {codigo}.",
        "registrada": AHORA,
        "actualizada": AHORA,
    }
    base.update(extra)
    return AdvertenciaModificacion(**base)


def test_una_advertencia_nueva_entra_tal_como_se_derivo() -> None:
    fusionadas = fusionar_advertencias((), (advertencia("TOPE-50"),), LUEGO)
    assert fusionadas[0].estado is EstadoAdvertencia.VIGENTE
    assert fusionadas[0].registrada == AHORA


def test_la_advertencia_aceptada_conserva_su_estado_y_su_nota() -> None:
    previa = advertencia(
        "TOPE-50",
        estado=EstadoAdvertencia.ACEPTADA,
        nota_supervisor="Se ajustará en el otrosí.",
    )
    fusionadas = fusionar_advertencias(
        (previa,), (advertencia("TOPE-50", mensaje="Mensaje nuevo."),), LUEGO
    )
    assert fusionadas[0].estado is EstadoAdvertencia.ACEPTADA
    assert fusionadas[0].nota_supervisor == "Se ajustará en el otrosí."
    assert fusionadas[0].mensaje == "Mensaje nuevo."
    assert fusionadas[0].actualizada == LUEGO


def test_la_advertencia_atendida_que_reaparece_vuelve_a_estar_vigente() -> None:
    previa = advertencia("TOPE-50", estado=EstadoAdvertencia.ATENDIDA)
    fusionadas = fusionar_advertencias((previa,), (advertencia("TOPE-50"),), LUEGO)
    assert fusionadas[0].estado is EstadoAdvertencia.VIGENTE


def test_la_advertencia_que_ya_no_se_levanta_sale_del_conjunto_vigente() -> None:
    previa = advertencia("CDP-SALDO")
    assert fusionar_advertencias((previa,), (), LUEGO) == ()


def test_el_aviso_de_lectura_sigue_vigente_aunque_no_se_vuelva_a_derivar() -> None:
    parseo = advertencia(
        "PARSEO-HOJA-1",
        categoria=CategoriaAdvertencia.PARSEO,
        severidad=Severidad.MEDIA,
    )
    assert advertencias_persistentes((parseo,)) == (parseo,)


def test_el_aviso_de_lectura_atendido_ya_no_se_arrastra() -> None:
    parseo = advertencia(
        "PARSEO-HOJA-1",
        categoria=CategoriaAdvertencia.PARSEO,
        estado=EstadoAdvertencia.ATENDIDA,
    )
    assert advertencias_persistentes((parseo,)) == ()


def test_combinar_grupos_deja_una_sola_advertencia_por_codigo() -> None:
    vieja = advertencia("TOPE-50", mensaje="Vieja.")
    nueva = advertencia("TOPE-50", mensaje="Nueva.")
    combinadas = combinar_advertencias((vieja,), (nueva,), (advertencia("CDP-SALDO"),))
    assert [a.mensaje for a in combinadas] == ["Nueva.", "Mensaje de CDP-SALDO."]


def test_las_vigentes_se_distinguen_de_las_resueltas() -> None:
    bitacora = BitacoraModificaciones(
        advertencias=(
            advertencia("TOPE-50"),
            advertencia("CDP-SALDO", estado=EstadoAdvertencia.ATENDIDA),
        )
    )
    assert [a.codigo for a in advertencias_vigentes(bitacora)] == ["TOPE-50"]


def test_buscar_una_advertencia_que_no_esta_devuelve_nada() -> None:
    bitacora = BitacoraModificaciones(advertencias=(advertencia("TOPE-50"),))
    assert buscar_advertencia(bitacora, "TOPE-50") is not None
    assert buscar_advertencia(bitacora, "CDP-SALDO") is None


# --------------------------------------------------------------------------------------
# Huella, cadena y asientos
# --------------------------------------------------------------------------------------


def bitacora_de_tres() -> BitacoraModificaciones:
    bitacora = registrar(
        BitacoraModificaciones(),
        AccionBitacora.ITEMS_CARGADOS,
        AHORA,
        resumen="Se integraron 1 materiales desde 1 archivo.",
        tipo=TipoModificacion.ADICION_VALOR,
        valor_modificacion=Decimal("935000"),
        items=detalle_adicion().items,
        advertencias=(advertencia("TOPE-50"),),
        fuentes=(
            FuenteModificacion(
                nombre="Solicitud.xlsx",
                hoja="Deportes",
                tipo=TipoFuenteModificacion.SOLICITUD,
                sha256="a" * 64,
                bytes=120,
                items_aportados=1,
                cargada=AHORA,
            ),
        ),
    )
    bitacora = registrar(
        bitacora,
        AccionBitacora.SOPORTE_AGREGADO,
        LUEGO,
        resumen="Se registró una factura.",
        advertencias=(advertencia("TOPE-50"),),
        facturas=(
            FacturaExpediente(
                numero="FE-1", fecha=date(2026, 12, 1), valor=Decimal("100000")
            ),
        ),
    )
    return registrar(
        bitacora,
        AccionBitacora.MODIFICACION_APLICADA,
        LUEGO,
        resumen="Adición aplicada al informe.",
        advertencias=(advertencia("TOPE-50"),),
        cambios=(
            CambioInforme(
                "Sección 7", "JUSTIFICACIÓN", "N/A", "Adición", "Construida por tipo."
            ),
        ),
    )


def test_el_primer_asiento_abre_la_cadena_y_el_siguiente_la_encadena() -> None:
    bitacora = bitacora_de_tres()
    assert [a.secuencia for a in bitacora.asientos] == [1, 2, 3]
    assert bitacora.asientos[0].huella_previa == ""
    assert bitacora.asientos[1].huella_previa == bitacora.asientos[0].huella
    assert bitacora.asientos[2].huella_previa == bitacora.asientos[1].huella
    assert verificar(bitacora) == ()


def test_el_texto_canonico_nombra_cada_parte_del_asiento() -> None:
    canonico = texto_canonico(bitacora_de_tres().asientos[0])
    assert "secuencia=1" in canonico
    assert "accion=items_cargados" in canonico
    assert canonico.count("item=") == 1
    assert canonico.count("advertencia=") == 1
    assert canonico.count("fuente=") == 1
    assert canonico.endswith("\n")


def test_el_canonico_aplana_los_saltos_de_linea_y_las_barras() -> None:
    asiento = replace(
        bitacora_de_tres().asientos[0], resumen="Dos\nlíneas | con barra"
    )
    assert "resumen=Dos líneas / con barra" in texto_canonico(asiento)


def test_cambiar_un_dato_del_asiento_cambia_su_huella() -> None:
    asiento = bitacora_de_tres().asientos[0]
    assert huella_asiento(replace(asiento, resumen="Otro resumen.")) != asiento.huella


def test_alterar_un_asiento_registrado_rompe_la_comprobacion() -> None:
    bitacora = bitacora_de_tres()
    alterado = replace(bitacora.asientos[0], resumen="Resumen cambiado a mano.")
    manipulada = replace(
        bitacora, asientos=(alterado,) + bitacora.asientos[1:]
    )
    motivos = [p.motivo for p in verificar(manipulada)]
    assert any("no corresponde a la huella registrada" in m for m in motivos)


def test_quitar_un_asiento_del_medio_interrumpe_la_cadena() -> None:
    bitacora = bitacora_de_tres()
    manipulada = replace(
        bitacora, asientos=(bitacora.asientos[0], bitacora.asientos[2])
    )
    motivos = [p.motivo for p in verificar(manipulada)]
    assert any("secuencia esperada era 2" in m for m in motivos)
    assert any("cadena quedó interrumpida" in m for m in motivos)


def test_el_resumen_de_integridad_habla_claro_en_los_tres_casos() -> None:
    assert "no tiene asientos" in resumen_integridad(BitacoraModificaciones())
    bitacora = bitacora_de_tres()
    assert "está íntegra" in resumen_integridad(bitacora)
    manipulada = replace(
        bitacora, asientos=(replace(bitacora.asientos[0], resumen="Cambiado."),)
    )
    texto = resumen_integridad(manipulada)
    assert "problema" in texto and "asiento 1" in texto


def test_un_solo_asiento_se_nombra_en_singular() -> None:
    bitacora = registrar(
        BitacoraModificaciones(), AccionBitacora.ITEMS_CARGADOS, AHORA, resumen="Uno."
    )
    assert "1 asiento está íntegra" in resumen_integridad(bitacora)


def test_las_fuentes_se_acumulan_sin_repetir_el_mismo_archivo() -> None:
    fuente = FuenteModificacion(
        nombre="Solicitud.xlsx", hoja="Deportes", sha256="b" * 64, items_aportados=3
    )
    bitacora = registrar(
        BitacoraModificaciones(),
        AccionBitacora.ITEMS_CARGADOS,
        AHORA,
        fuentes=(fuente,),
    )
    bitacora = registrar(
        bitacora, AccionBitacora.ITEMS_CARGADOS, LUEGO, fuentes=(fuente,)
    )
    assert len(bitacora.fuentes) == 1
    bitacora = registrar(
        bitacora,
        AccionBitacora.ITEMS_CARGADOS,
        LUEGO,
        fuentes=(replace(fuente, nombre="Otra.xlsx"),),
    )
    assert len(bitacora.fuentes) == 2


def test_marcar_una_advertencia_escribe_un_asiento_y_no_corrige_el_anterior() -> None:
    bitacora = bitacora_de_tres()
    huella_inicial = bitacora.asientos[0].huella
    marcada = marcar_advertencia(
        bitacora,
        "TOPE-50",
        EstadoAdvertencia.ACEPTADA,
        "El excedente se tramitará en un proceso nuevo.",
        LUEGO,
    )
    assert len(marcada.asientos) == 4
    assert marcada.asientos[0].huella == huella_inicial
    assert marcada.asientos[-1].accion is AccionBitacora.ADVERTENCIA_RESUELTA
    assert "Constancia:" in marcada.asientos[-1].resumen
    assert marcada.advertencias[0].estado is EstadoAdvertencia.ACEPTADA
    assert verificar(marcada) == ()


def test_aceptar_sin_constancia_deja_la_advertencia_vigente() -> None:
    bitacora = bitacora_de_tres()
    marcada = marcar_advertencia(
        bitacora, "TOPE-50", EstadoAdvertencia.ACEPTADA, "   ", LUEGO
    )
    assert marcada.advertencias[0].estado is EstadoAdvertencia.VIGENTE
    assert "«vigente»" in marcada.asientos[-1].resumen


def test_marcar_como_atendida_no_exige_constancia() -> None:
    marcada = marcar_advertencia(
        bitacora_de_tres(), "TOPE-50", EstadoAdvertencia.ATENDIDA, "", LUEGO
    )
    assert marcada.advertencias[0].estado is EstadoAdvertencia.ATENDIDA


def test_marcar_una_advertencia_que_no_existe_no_cambia_nada() -> None:
    bitacora = bitacora_de_tres()
    assert (
        marcar_advertencia(
            bitacora, "NO-EXISTE", EstadoAdvertencia.ATENDIDA, "", LUEGO
        )
        is bitacora
    )


def test_otras_advertencias_quedan_intactas_al_marcar_una() -> None:
    bitacora = replace(
        bitacora_de_tres(),
        advertencias=(advertencia("TOPE-50"), advertencia("CDP-SALDO")),
    )
    marcada = marcar_advertencia(
        bitacora, "TOPE-50", EstadoAdvertencia.ATENDIDA, "", LUEGO
    )
    por_codigo = {a.codigo: a for a in marcada.advertencias}
    assert por_codigo["CDP-SALDO"].estado is EstadoAdvertencia.VIGENTE


# --------------------------------------------------------------------------------------
# Acumulación en el expediente
# --------------------------------------------------------------------------------------


def test_la_solicitud_previa_no_se_registra_como_modificacion_del_contrato() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion()
    igual = acumular_modificacion_en_expediente(
        expediente, detalle, diagnosticar(expediente, detalle)
    )
    assert igual.modificaciones == ()


def test_la_modificacion_inactiva_no_se_registra() -> None:
    expediente = expediente_con_items()
    detalle = DetalleJustificacionModificacion(activa=False)
    assert (
        acumular_modificacion_en_expediente(
            expediente, detalle, diagnosticar(expediente, detalle)
        ).modificaciones
        == ()
    )


def test_la_modificacion_sin_tipo_no_se_registra() -> None:
    expediente = expediente_con_items()
    detalle = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.NINGUNA,
        estado_tramite=EstadoTramiteModificacion.FORMALIZADA,
    )
    assert (
        acumular_modificacion_en_expediente(
            expediente, detalle, diagnosticar(expediente, detalle)
        ).modificaciones
        == ()
    )


def test_la_adicion_formalizada_queda_en_la_memoria_del_expediente() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(estado_tramite=EstadoTramiteModificacion.FORMALIZADA)
    con_memoria = acumular_modificacion_en_expediente(
        expediente, detalle, diagnosticar(expediente, detalle)
    )
    assert len(con_memoria.modificaciones) == 1
    registro = con_memoria.modificaciones[0]
    assert registro.valor == Decimal("935000")
    assert "Adición" in registro.tipo
    assert registro.justificacion == "Atender la demanda del semestre."


def test_aplicar_dos_veces_la_misma_modificacion_no_la_duplica() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(estado_tramite=EstadoTramiteModificacion.FORMALIZADA)
    diagnostico = diagnosticar(expediente, detalle)
    una = acumular_modificacion_en_expediente(expediente, detalle, diagnostico)
    dos = acumular_modificacion_en_expediente(una, detalle, diagnostico)
    assert len(dos.modificaciones) == 1


def test_la_segunda_adicion_cuenta_la_primera_contra_el_tope_del_50() -> None:
    expediente = replace(expediente_con_items(), valor_adjudicado=Decimal("1500000"))
    primera = detalle_adicion(estado_tramite=EstadoTramiteModificacion.FORMALIZADA)
    con_memoria = acumular_modificacion_en_expediente(
        expediente, primera, diagnosticar(expediente, primera)
    )
    segunda = detalle_adicion(
        items=(
            ItemModificacion(
                numero=7,
                descripcion="Balón de fútbol sala para escenarios cubiertos.",
                unidad="UND",
                cantidad_modificada=Decimal("1"),
                valor_unitario=Decimal("197625"),
                origen_solicitud="Formación (1)",
            ),
        )
    )
    sin_memoria = diagnosticar(expediente, segunda)
    con = diagnosticar(con_memoria, segunda)
    assert sin_memoria.adiciones_previas == Decimal("0")
    assert con.adiciones_previas == Decimal("935000")
    assert sin_memoria.cumple_tope_50 is True
    assert con.cumple_tope_50 is False


def test_una_modificacion_distinta_se_suma_junto_a_la_anterior() -> None:
    expediente = replace(
        expediente_con_items(),
        modificaciones=(
            ModificacionContrato(
                tipo="Prórroga en plazo de ejecución",
                dias=10,
                nueva_fecha_terminacion=date(2026, 12, 30),
            ),
        ),
    )
    detalle = detalle_adicion(estado_tramite=EstadoTramiteModificacion.FORMALIZADA)
    con_memoria = acumular_modificacion_en_expediente(
        expediente, detalle, diagnosticar(expediente, detalle)
    )
    assert len(con_memoria.modificaciones) == 2
    assert con_memoria.modificaciones[0].dias == 10


def test_la_prorroga_formalizada_se_registra_sin_valor() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(
        tipo=TipoModificacion.PRORROGA_PLAZO,
        items=(),
        dias_adicionales=15,
        nueva_fecha_terminacion=date(2027, 1, 4),
        estado_tramite=EstadoTramiteModificacion.FORMALIZADA,
    )
    registro = modificacion_formalizada(detalle, diagnosticar(expediente, detalle))
    assert registro.valor is None
    assert registro.dias == 15
    assert registro.nueva_fecha_terminacion == date(2027, 1, 4)


def test_sin_necesidad_escrita_el_registro_usa_el_resumen_del_catalogo() -> None:
    expediente = expediente_con_items()
    detalle = detalle_adicion(necesidad_tecnica="  ")
    registro = modificacion_formalizada(detalle, diagnosticar(expediente, detalle))
    assert "Amplía el alcance" in registro.justificacion


def test_retirar_fuentes_y_facturas_conserva_documentos_del_expediente_y_cadena_valida() -> None:
    from app.dominio.modelos import FuenteModificacion, Origen, TipoFuenteModificacion

    fuentes = (
        FuenteModificacion(
            nombre="Contrato.pdf",
            tipo=TipoFuenteModificacion.DOCUMENTO,
            ruta_relativa="fuentes/Contrato.pdf",
        ),
        FuenteModificacion(
            nombre="Cotizacion.xlsx",
            tipo=TipoFuenteModificacion.COTIZACION,
            ruta_relativa="modificacion/Cotizacion.xlsx",
        ),
        FuenteModificacion(
            nombre="Factura_1.xml",
            tipo=TipoFuenteModificacion.FACTURA,
            ruta_relativa="modificacion/Factura_1.xml",
        ),
    )
    assert retirar_fuentes_por_archivo(fuentes, ()) == fuentes
    filtradas = retirar_fuentes_por_archivo(fuentes, ("modificacion/Factura_1.xml",))
    assert [f.nombre for f in filtradas] == ["Contrato.pdf", "Cotizacion.xlsx"]

    facturas = (
        FacturaExpediente(numero="FE-0", valor=Decimal("100"), origen=None),
        FacturaExpediente(
            numero="FE-1",
            valor=Decimal("200"),
            origen=Origen(documento="modificacion/Factura_1.xml"),
        ),
        FacturaExpediente(
            numero="FE-2",
            valor=Decimal("300"),
            origen=Origen(documento="fuentes/Factura_principal.pdf"),
        ),
    )
    assert retirar_facturas_de_soporte(facturas, ()) == facturas
    restantes = retirar_facturas_de_soporte(facturas, ("Factura_1.xml",))
    assert [f.numero for f in restantes] == ["FE-0", "FE-2"]

    bitacora = registrar(
        BitacoraModificaciones(),
        AccionBitacora.SOPORTE_AGREGADO,
        AHORA,
        resumen="Se agregó soporte.",
        fuentes=fuentes[1:],
    )
    bitacora = registrar(
        bitacora,
        AccionBitacora.SOPORTE_ELIMINADO,
        AHORA,
        resumen="Se eliminó Factura_1.xml.",
        fuentes_vigentes=filtradas,
    )
    assert verificar(bitacora) == ()
    assert len(bitacora.asientos) == 2
    assert bitacora.asientos[0].accion is AccionBitacora.SOPORTE_AGREGADO
    assert bitacora.asientos[1].accion is AccionBitacora.SOPORTE_ELIMINADO
    assert [f.nombre for f in bitacora.fuentes] == ["Contrato.pdf", "Cotizacion.xlsx"]


def test_re_evaluar_modificacion_formalizada_no_la_cuenta_doble() -> None:
    expediente = replace(
        expediente_con_items(),
        valor_adjudicado=Decimal("2000000"),
        modificaciones=(
            ModificacionContrato(tipo="Prórroga en plazo de ejecución", dias=5),
        ),
    )
    detalle = detalle_adicion(estado_tramite=EstadoTramiteModificacion.FORMALIZADA)
    primero = diagnosticar(expediente, detalle)
    con_memoria = acumular_modificacion_en_expediente(expediente, detalle, primero)
    re_evaluado = diagnosticar(con_memoria, detalle)
    assert re_evaluado.adiciones_previas == Decimal("0")
    assert re_evaluado.valor_modificacion == Decimal("935000")
    assert re_evaluado.nuevo_valor_proyectado == Decimal("2935000")
    assert re_evaluado.cumple_tope_50 is True
