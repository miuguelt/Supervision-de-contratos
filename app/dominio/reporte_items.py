"""Consolidación pura de los ítems del contrato vigente para reporte en Excel y cruces.

No hace entrada ni salida ni supone valores: cuando un ítem no tiene precio unitario
verificable en el expediente ni en las adiciones formalizadas, lo reporta como ``None``
con ``precio_verificado=False``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.dominio.entrega_elementos import lotes_de_adicion
from app.dominio.modelos import (
    AccionBitacora,
    BitacoraModificaciones,
    Expediente,
    InformeSupervision,
    ItemPrecio,
)
from app.dominio.modificaciones import buscar_item_por_descripcion
from app.dominio.normalizacion import a_decimal, clave_rotulo, colapsar_espacios, formatear_pesos

_CENTAVO = Decimal("0.01")


@dataclass(frozen=True)
class FilaItemContrato:
    """Ítem consolidado del contrato vigente (contrato inicial más adiciones formalizadas)."""

    numero: int
    descripcion: str
    unidad: str
    cantidad_inicial: Decimal
    cantidad_adicionada: Decimal
    cantidad_vigente: Decimal
    precio_unitario: Decimal | None
    total: Decimal | None
    precio_verificado: bool
    origen_item: str
    nota: str = ""


@dataclass(frozen=True)
class ResumenReporteItems:
    """Consolidado completo del contrato vigente listo para exportar o cruzar."""

    numero_contrato: str
    numero_proceso: str
    contratista: str
    nit_contratista: str
    objeto: str
    valor_vigente: Decimal | None
    filas: tuple[FilaItemContrato, ...]
    total_calculado: Decimal
    items_sin_precio: int


def _clave_item(numero: int, descripcion: str) -> str:
    if numero > 0:
        return f"num:{numero}"
    return f"desc:{clave_rotulo(descripcion)[:80].strip()}"


def _resolver_precio_contrato(item: ItemPrecio) -> tuple[Decimal | None, bool]:
    """Determina el precio unitario contractual sin inventar valores."""
    if item.precio_unitario_adjudicado is not None:
        return item.precio_unitario_adjudicado.quantize(_CENTAVO), True
    if item.valor_adjudicado is not None and item.cantidad > Decimal("0"):
        return (item.valor_adjudicado / item.cantidad).quantize(_CENTAVO), True
    return None, False


def _precios_adicion_formalizada(
    bitacora: BitacoraModificaciones | None,
) -> dict[str, Decimal]:
    """Obtiene el último valor unitario formalizado por clave de ítem en la bitácora."""
    precios: dict[str, Decimal] = {}
    if bitacora is None:
        return precios
    for asiento in bitacora.asientos:
        if asiento.accion is not AccionBitacora.MODIFICACION_APLICADA:
            continue
        for item in asiento.items:
            if item.valor_unitario is None:
                continue
            valor = item.valor_unitario.quantize(_CENTAVO)
            precios[_clave_item(item.numero, item.descripcion)] = valor
            precios[_clave_item(0, item.descripcion)] = valor
    return precios


def _valor_vigente(
    expediente: Expediente,
    informe: InformeSupervision | None,
) -> Decimal | None:
    if informe is not None:
        desde_informe = a_decimal(informe.valor_actual.valor)
        if desde_informe is not None and desde_informe > Decimal("0"):
            return desde_informe
    return expediente.valor_adjudicado


@dataclass
class _AcumuladorFila:
    numero: int
    descripcion: str
    unidad: str
    cantidad_inicial: Decimal
    cantidad_adicionada: Decimal
    precio_unitario: Decimal | None
    precio_verificado: bool
    origen_item: str
    claves: set[str]


def _buscar_fila_existente(
    clave: str,
    descripcion: str,
    filas: list[_AcumuladorFila],
    items_expediente: tuple[ItemPrecio, ...],
) -> _AcumuladorFila | None:
    for fila in filas:
        if clave in fila.claves:
            return fila
    clave_desc = _clave_item(0, descripcion)
    for fila in filas:
        if clave_desc in fila.claves:
            return fila
    referencia = buscar_item_por_descripcion(descripcion, items_expediente)
    if referencia is not None:
        clave_ref = _clave_item(referencia.numero, referencia.descripcion)
        for fila in filas:
            if clave_ref in fila.claves:
                return fila
    return None


def _nota_fila(origen_item: str, cantidad_adicionada: Decimal, precio_verificado: bool) -> str:
    partes: list[str] = []
    if origen_item == "adicion":
        partes.append("Ítem incorporado por adición formalizada")
    elif cantidad_adicionada > Decimal("0"):
        partes.append(f"Incluye adición de {format(cantidad_adicionada.normalize(), 'f')}")
    elif cantidad_adicionada < Decimal("0"):
        partes.append(f"Incluye reducción de {format((-cantidad_adicionada).normalize(), 'f')}")
    if not precio_verificado:
        partes.append("Precio unitario sin verificar en el expediente")
    return " · ".join(partes)


def consolidar_items_contrato(
    expediente: Expediente,
    informe: InformeSupervision | None = None,
    bitacora: BitacoraModificaciones | None = None,
) -> ResumenReporteItems:
    """Consolida los ítems del contrato inicial con las adiciones formalizadas."""
    acumuladores: list[_AcumuladorFila] = []
    for indice, item in enumerate(expediente.items, start=1):
        descripcion = colapsar_espacios(item.descripcion)
        if not descripcion:
            continue
        numero = item.numero if item.numero > 0 else indice
        precio, verificado = _resolver_precio_contrato(item)
        acumuladores.append(
            _AcumuladorFila(
                numero=numero,
                descripcion=descripcion,
                unidad=colapsar_espacios(item.unidad) or "UND",
                cantidad_inicial=item.cantidad,
                cantidad_adicionada=Decimal("0"),
                precio_unitario=precio,
                precio_verificado=verificado,
                origen_item="contrato",
                claves={
                    _clave_item(item.numero, item.descripcion),
                    _clave_item(0, item.descripcion),
                },
            )
        )

    precios_adicion = _precios_adicion_formalizada(bitacora)
    lotes_formalizados = tuple(
        lote for lote in lotes_de_adicion(informe, bitacora) if not lote.en_curso
    )

    for lote in lotes_formalizados:
        for aporte in lote.aportes:
            fila = _buscar_fila_existente(
                aporte.clave, aporte.descripcion, acumuladores, expediente.items
            )
            if fila is not None:
                fila.cantidad_adicionada += aporte.cantidad
                fila.claves.add(aporte.clave)
                fila.claves.add(_clave_item(0, aporte.descripcion))
            else:
                if aporte.cantidad <= Decimal("0"):
                    continue
                precio_ad = precios_adicion.get(aporte.clave)
                if precio_ad is None:
                    precio_ad = precios_adicion.get(_clave_item(0, aporte.descripcion))
                acumuladores.append(
                    _AcumuladorFila(
                        numero=0,
                        descripcion=aporte.descripcion,
                        unidad=aporte.unidad or "UND",
                        cantidad_inicial=Decimal("0"),
                        cantidad_adicionada=aporte.cantidad,
                        precio_unitario=precio_ad,
                        precio_verificado=precio_ad is not None,
                        origen_item="adicion",
                        claves={aporte.clave, _clave_item(0, aporte.descripcion)},
                    )
                )

    siguiente_num = (
        max((f.numero for f in acumuladores if f.origen_item == "contrato"), default=0) + 1
    )
    filas_finales: list[FilaItemContrato] = []
    total_calculado = Decimal("0")
    items_sin_precio = 0

    for fila in acumuladores:
        if fila.origen_item == "adicion":
            fila.numero = siguiente_num
            siguiente_num += 1
        cantidad_vigente = fila.cantidad_inicial + fila.cantidad_adicionada
        if fila.precio_unitario is not None:
            total_fila: Decimal | None = (cantidad_vigente * fila.precio_unitario).quantize(
                _CENTAVO
            )
            total_calculado += total_fila
        else:
            total_fila = None
            items_sin_precio += 1
        nota = _nota_fila(fila.origen_item, fila.cantidad_adicionada, fila.precio_verificado)
        filas_finales.append(
            FilaItemContrato(
                numero=fila.numero,
                descripcion=fila.descripcion,
                unidad=fila.unidad,
                cantidad_inicial=fila.cantidad_inicial,
                cantidad_adicionada=fila.cantidad_adicionada,
                cantidad_vigente=cantidad_vigente,
                precio_unitario=fila.precio_unitario,
                total=total_fila,
                precio_verificado=fila.precio_verificado,
                origen_item=fila.origen_item,
                nota=nota,
            )
        )

    numero_contrato = (
        (informe.numero_contrato.valor if informe is not None else "").strip()
        or expediente.numero_contrato
    )
    contratista = (
        (informe.contratista.valor if informe is not None else "").strip()
        or expediente.adjudicatario
    )
    nit_contratista = (
        (informe.documento_contratista.valor if informe is not None else "").strip()
        or expediente.nit_adjudicatario
    )
    objeto = (
        (informe.objeto.valor if informe is not None else "").strip()
        or expediente.objeto
    )

    return ResumenReporteItems(
        numero_contrato=numero_contrato,
        numero_proceso=expediente.numero_proceso,
        contratista=contratista,
        nit_contratista=nit_contratista,
        objeto=objeto,
        valor_vigente=_valor_vigente(expediente, informe),
        filas=tuple(filas_finales),
        total_calculado=total_calculado.quantize(_CENTAVO),
        items_sin_precio=items_sin_precio,
    )


def detectar_descuadre_redondeo(resumen: ResumenReporteItems) -> str:
    """Advierte si la suma de ítems difiere del valor vigente del contrato (redondeo)."""
    if resumen.valor_vigente is None or resumen.items_sin_precio > 0:
        return ""
    diferencia = resumen.total_calculado - resumen.valor_vigente
    if diferencia == Decimal("0"):
        return ""
    if diferencia > Decimal("0"):
        return (
            f"Alerta de redondeo: la suma de ítems ({formatear_pesos(resumen.total_calculado)}) "
            f"supera el valor vigente del contrato ({formatear_pesos(resumen.valor_vigente)}) "
            f"en {formatear_pesos(diferencia)}. Revisa centavos en precios unitarios o pide "
            "Nota Crédito antes de aprobar la factura en SIIF Nación."
        )
    return (
        f"Alerta de redondeo: la suma de ítems ({formatear_pesos(resumen.total_calculado)}) "
        f"es inferior al valor vigente del contrato ({formatear_pesos(resumen.valor_vigente)}) "
        f"en {formatear_pesos(-diferencia)}."
    )
