"""Validación pura de prefacturas contra el contrato vigente, el saldo y la entrega.

No hace entrada ni salida ni consulta el reloj del sistema: el instante ``ahora`` llega
por parámetro. Nunca inventa valores faltantes; lo que no se pudo leer del PDF queda
marcado con ``Certeza.SIN_VERIFICAR``.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from app.dominio.cruce_prefactura import (
    cantidades_recibidas_por_clave,
    cruzar_item,
    validar_partes_y_contrato,
    validar_requisitos_siif,
)
from app.dominio.modelos import (
    BitacoraModificaciones,
    Certeza,
    Expediente,
    InformeSupervision,
    Severidad,
    VerificacionEntrega,
)
from app.dominio.modelos_prefactura import (
    CENTAVO,
    NIT_SENA_BASE,
    TOLERANCIA_REDONDEO,
    ComparacionItemPrefactura,
    DatosPrefactura,
    EstadoCruceItem,
    HallazgoPrefactura,
    ItemPrefactura,
    ResultadoValidacionPrefactura,
    VeredictoPrefactura,
)
from app.dominio.normalizacion import formatear_pesos
from app.dominio.reporte_items import consolidar_items_contrato

if TYPE_CHECKING:
    from app.dominio.tramite_pago import GestionPagosContrato

__all__ = [
    "NIT_SENA_BASE",
    "VeredictoPrefactura",
    "EstadoCruceItem",
    "ItemPrefactura",
    "DatosPrefactura",
    "HallazgoPrefactura",
    "ComparacionItemPrefactura",
    "ResultadoValidacionPrefactura",
    "construir_observaciones_prefactura",
    "validar_prefactura",
]

_ETIQUETA_CAMPO: dict[str, str] = {
    "numero_prefactura": "número de prefactura",
    "nit_emisor": "NIT del emisor",
    "nit_adquirente": "NIT del adquirente",
    "referencia_contrato": "referencia del contrato",
    "total": "total de la prefactura",
    "items": "tabla de ítems",
}


def construir_observaciones_prefactura(
    datos: DatosPrefactura,
    numero_contrato: str,
    veredicto: VeredictoPrefactura,
    hallazgos: tuple[HallazgoPrefactura, ...],
) -> str:
    """Redacta observaciones formales en español de Colombia para remitir al contratista."""
    ref_pref = datos.numero_prefactura or datos.archivo or "sin número"
    ref_contrato = numero_contrato or datos.referencia_contrato or "el contrato vigente"
    if veredicto is VeredictoPrefactura.CONFORME:
        return (
            f"Asunto: Revisión de prefactura {ref_pref} — Contrato {ref_contrato}\n\n"
            f"Se revisó la prefactura {ref_pref} correspondiente al contrato {ref_contrato} "
            "y no se encontraron inconsistencias frente a los datos, precios y cantidades "
            "pactadas. Puede proceder con la expedición de la factura electrónica en los "
            "términos establecidos en el instructivo de pagos vigente."
        )
    lineas = [
        f"Asunto: Observaciones a la prefactura {ref_pref} — Contrato {ref_contrato}",
        "",
        (
            f"Una vez revisada la prefactura {ref_pref} frente al contrato {ref_contrato}, "
            "se solicitan las siguientes aclaraciones o ajustes antes de expedir la factura "
            "electrónica para radicación en SECOP II y SIIF Nación:"
        ),
        "",
    ]
    for idx, hallazgo in enumerate(hallazgos, start=1):
        lineas.append(f"{idx}. {hallazgo.titulo}: {hallazgo.detalle}")
    lineas.append("")
    lineas.append(
        "Agradecemos remitir la prefactura ajustada o la aclaración correspondiente "
        "para continuar con el trámite de pago."
    )
    return "\n".join(lineas)


def validar_prefactura(
    *,
    identificador: str,
    datos: DatosPrefactura,
    expediente: Expediente,
    informe: InformeSupervision | None,
    bitacora: BitacoraModificaciones | None,
    gestion_pagos: GestionPagosContrato | None,
    verificacion_entrega: VerificacionEntrega | None,
    ahora: datetime,
    pago_id: str = "",
    recibida_id: str = "",
) -> ResultadoValidacionPrefactura:
    """Evalúa integralmente una prefactura frente al contrato, saldo y entrega."""
    from app.dominio.tramite_pago import calcular_saldo_acumulado_pagos

    hallazgos: list[HallazgoPrefactura] = []
    campos_faltantes = list(dict.fromkeys(datos.campos_sin_verificar))
    if campos_faltantes:
        nombres = ", ".join(_ETIQUETA_CAMPO.get(c, c) for c in campos_faltantes)
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-LECT-01", categoria="lectura", severidad=Severidad.MEDIA,
            certeza=Certeza.SIN_VERIFICAR, titulo="Lectura incompleta del PDF",
            detalle=f"No se pudieron verificar con certeza: {nombres}.",
        ))

    validar_partes_y_contrato(datos, expediente, informe, hallazgos)
    validar_requisitos_siif(datos, expediente, informe, hallazgos)
    resumen_contrato = consolidar_items_contrato(expediente, informe, bitacora)
    mapa_recibidas = cantidades_recibidas_por_clave(verificacion_entrega, recibida_id)

    comparaciones: list[ComparacionItemPrefactura] = []
    suma_items = Decimal("0")
    hay_total_item = False
    for item in datos.items:
        comp, total_calc = cruzar_item(item, resumen_contrato.filas, mapa_recibidas, hallazgos)
        comparaciones.append(comp)
        if total_calc is not None:
            suma_items += total_calc
            hay_total_item = True
        elif item.total_linea is not None:
            suma_items += item.total_linea
            hay_total_item = True

    total_calculado_items = suma_items.quantize(CENTAVO) if hay_total_item else None
    if not datos.items:
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-ITEM-00", categoria="lectura", severidad=Severidad.MEDIA,
            certeza=Certeza.SIN_VERIFICAR, titulo="Sin ítems extraídos para cruzar",
            detalle=(
                "No se identificaron filas de ítems en el PDF. Puedes agregarlas o "
                "corregirlas en la sección «Revisar / corregir lectura» y revalidar."
            ),
        ))

    tolerancia_agregada = max(TOLERANCIA_REDONDEO, Decimal("0.50") * len(datos.items))
    if (
        datos.subtotal is not None
        and total_calculado_items is not None
        and abs(total_calculado_items - datos.subtotal) > tolerancia_agregada
    ):
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-ARIT-02", categoria="aritmetica", severidad=Severidad.ALTA,
            certeza=Certeza.VERIFICADO, titulo="La suma de ítems no coincide con el subtotal",
            detalle=f"Los ítems suman {formatear_pesos(total_calculado_items)} pero el subtotal declarado es {formatear_pesos(datos.subtotal)}.",
        ))

    if datos.subtotal is not None and datos.total is not None:
        esperado = (datos.subtotal + (datos.iva or Decimal("0"))).quantize(CENTAVO)
        if abs(esperado - datos.total) > TOLERANCIA_REDONDEO:
            hallazgos.append(HallazgoPrefactura(
                codigo="PF-ARIT-03", categoria="aritmetica", severidad=Severidad.ALTA,
                certeza=Certeza.VERIFICADO, titulo="El total no coincide con subtotal más IVA",
                detalle=f"Subtotal más IVA da {formatear_pesos(esperado)} y el total declarado es {formatear_pesos(datos.total)}.",
            ))

    tramites_previos = tuple(
        t for t in (gestion_pagos.tramites if gestion_pagos is not None else ())
        if not pago_id or t.identificador != pago_id
    )
    saldo = calcular_saldo_acumulado_pagos(
        expediente, informe or InformeSupervision(), tramites_previos
    )
    total_referencia = datos.total if datos.total is not None else total_calculado_items
    if (
        saldo.saldo_restante is not None
        and total_referencia is not None
        and total_referencia > saldo.saldo_restante + TOLERANCIA_REDONDEO
    ):
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-SALDO-01", categoria="saldo", severidad=Severidad.ALTA,
            certeza=Certeza.VERIFICADO, titulo="La prefactura supera el saldo disponible del contrato",
            detalle=f"Total de la prefactura: {formatear_pesos(total_referencia)}. Saldo disponible del contrato: {formatear_pesos(saldo.saldo_restante)}.",
        ))

    if any(h.severidad is Severidad.ALTA for h in hallazgos):
        veredicto = VeredictoPrefactura.NO_CONFORME
    elif any(h.severidad is Severidad.MEDIA or h.certeza is Certeza.SIN_VERIFICAR for h in hallazgos):
        veredicto = VeredictoPrefactura.CON_OBSERVACIONES
    else:
        veredicto = VeredictoPrefactura.CONFORME

    hallazgos_tupla = tuple(hallazgos)
    observaciones = construir_observaciones_prefactura(
        datos, resumen_contrato.numero_contrato, veredicto, hallazgos_tupla
    )
    return ResultadoValidacionPrefactura(
        identificador=identificador, validado_en=ahora, pago_id=pago_id,
        recibida_id=recibida_id, veredicto=veredicto, datos=datos,
        hallazgos=hallazgos_tupla, comparaciones=tuple(comparaciones),
        total_prefactura=datos.total, total_calculado_items=total_calculado_items,
        saldo_disponible=saldo.saldo_restante, observaciones_contratista=observaciones,
    )
