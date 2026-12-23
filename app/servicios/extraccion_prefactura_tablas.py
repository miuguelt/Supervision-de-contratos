"""Extracción determinista de filas de ítems desde tablas o texto plano de prefacturas."""

from __future__ import annotations

import re
from decimal import Decimal

from app.dominio.normalizacion import a_decimal, clave_rotulo, colapsar_espacios, solo_digitos
from app.dominio.validacion_prefactura import ItemPrefactura
from app.puertos.extraccion import DocumentoLeido

_RE_LINEA_ITEM = re.compile(
    r"^\s*(?:(\d{1,4})\s+)?([A-Za-zÁÉÍÓÚÑáéíóúñ][\wÁÉÍÓÚÑáéíóúñ.,()/% -]{4,90}?)"
    r"\s+(\d{1,6}(?:[.,]\d{1,2})?)\s+\$?\s*([\d.,]{2,18})\s+\$?\s*([\d.,]{2,18})\s*$"
)
_PALABRAS_RESUMEN = (
    "SUBTOTAL",
    "SUB TOTAL",
    "TOTAL",
    "IVA",
    "RETENCION",
    "DESCUENTO",
    "SON:",
    "OBSERVACIONES",
)


def _limpiar_numero_celda(valor: str) -> Decimal | None:
    limpio = (valor or "").strip()
    return a_decimal(limpio) if limpio else None


def _mapear_columnas(encabezado: tuple[str, ...]) -> dict[str, int]:
    mapa: dict[str, int] = {}
    indice_nombre_producto: int | None = None
    for idx, crudo in enumerate(encabezado):
        clave = clave_rotulo(crudo)
        if not clave:
            continue
        if "numero" not in mapa and clave in ("ITEM", "NO", "NRO", "NUM", "NUMERO", "#"):
            mapa["numero"] = idx
        elif "NOMBRE PRODUCTO" in clave or clave == "PRODUCTO":
            indice_nombre_producto = idx
            if "descripcion" not in mapa:
                mapa["descripcion"] = idx
        elif "descripcion" not in mapa and any(
            m in clave for m in ("DESCRIPCION", "CONCEPTO", "DETALLE", "ELEMENTO", "SERVICIO")
        ):
            mapa["descripcion"] = idx
        elif "unidad" not in mapa and any(m in clave for m in ("UNIDAD", "UND", "U M", "MEDIDA")):
            mapa["unidad"] = idx
        elif "cantidad" not in mapa and any(m in clave for m in ("CANTIDAD", "CANT", "QTY")):
            mapa["cantidad"] = idx
        elif "precio" not in mapa and any(
            m in clave for m in ("UNITARIO", "PRECIO UNIT", "VALOR UNIT", "V UNIT", "P UNIT", "VR UNIT")
        ):
            mapa["precio"] = idx
        elif "valor_iva" not in mapa and any(
            m in clave for m in ("VALOR IMPTO", "VALOR IMPUESTO", "VALOR IVA", "VLR IVA", "VR IVA")
        ):
            mapa["valor_iva"] = idx
        elif "porcentaje_iva" not in mapa and any(
            m in clave for m in ("IMPTO", "IMPUESTO", "TARIFA", "PORCENTAJE IVA", "IVA")
        ):
            mapa["porcentaje_iva"] = idx
        elif "total" not in mapa and any(
            m in clave for m in ("TOTAL", "SUBTOTAL", "IMPORTE", "VALOR LINEA", "VR TOTAL")
        ):
            mapa["total"] = idx
    if indice_nombre_producto is not None:
        mapa["descripcion"] = indice_nombre_producto
    return mapa


def _es_fila_resumen(texto_fila: str) -> bool:
    clave = clave_rotulo(texto_fila)
    if not clave:
        return True
    return any(clave.startswith(p) for p in _PALABRAS_RESUMEN)


def items_desde_tablas(documento: DocumentoLeido) -> tuple[ItemPrefactura, ...]:
    """Extrae líneas de ítems desde las tablas detectadas en el PDF."""
    items: list[ItemPrefactura] = []
    secuencia = 1
    for tabla in documento.tablas:
        if len(tabla.filas) < 2:
            continue
        mapa = _mapear_columnas(tabla.filas[0])
        if "descripcion" not in mapa or (
            "cantidad" not in mapa and "precio" not in mapa and "total" not in mapa
        ):
            continue
        for fila in tabla.filas[1:]:
            if not any((c or "").strip() for c in fila):
                continue
            raw_num = (
                solo_digitos(fila[mapa["numero"]])
                if "numero" in mapa and mapa["numero"] < len(fila)
                else ""
            )
            cantidad = (
                _limpiar_numero_celda(fila[mapa["cantidad"]])
                if "cantidad" in mapa and mapa["cantidad"] < len(fila)
                else None
            )
            precio = (
                _limpiar_numero_celda(fila[mapa["precio"]])
                if "precio" in mapa and mapa["precio"] < len(fila)
                else None
            )
            total = (
                _limpiar_numero_celda(fila[mapa["total"]])
                if "total" in mapa and mapa["total"] < len(fila)
                else None
            )
            porcentaje_iva = (
                _limpiar_numero_celda(fila[mapa["porcentaje_iva"]])
                if "porcentaje_iva" in mapa and mapa["porcentaje_iva"] < len(fila)
                else None
            )
            valor_iva = (
                _limpiar_numero_celda(fila[mapa["valor_iva"]])
                if "valor_iva" in mapa and mapa["valor_iva"] < len(fila)
                else None
            )
            # Fila de continuación multipágina (sin número, cantidad, precio ni total): no crea ítem fantasma.
            if not raw_num and cantidad is None and precio is None and total is None:
                continue
            desc = (
                colapsar_espacios(fila[mapa["descripcion"]])
                if mapa["descripcion"] < len(fila)
                else ""
            )
            if not desc or _es_fila_resumen(desc):
                continue
            if clave_rotulo(desc) in ("DESCRIPCION", "CONCEPTO", "DETALLE", "NOMBRE PRODUCTO"):
                continue
            numero = int(raw_num) if raw_num else secuencia
            unidad = (
                colapsar_espacios(fila[mapa["unidad"]])
                if "unidad" in mapa and mapa["unidad"] < len(fila)
                else ""
            )
            sin_verificar = cantidad is None or precio is None
            items.append(
                ItemPrefactura(
                    numero=numero,
                    descripcion=desc,
                    unidad=unidad,
                    cantidad=cantidad,
                    precio_unitario=precio,
                    total_linea=total,
                    sin_verificar=sin_verificar,
                    nota_extraccion="Falta cantidad o precio unitario en la fila extraída." if sin_verificar else "",
                    porcentaje_iva=porcentaje_iva,
                    valor_iva=valor_iva,
                )
            )
            secuencia += 1
    return tuple(items)


def items_desde_texto(texto: str) -> tuple[ItemPrefactura, ...]:
    """Respaldo determinista línea por línea cuando el PDF no trae tablas estructuradas."""
    items: list[ItemPrefactura] = []
    secuencia = 1
    for linea in texto.splitlines():
        candidata = linea.strip()
        if not candidata or _es_fila_resumen(candidata):
            continue
        m = _RE_LINEA_ITEM.match(candidata)
        if m is None:
            continue
        numero = int(m.group(1)) if m.group(1) else secuencia
        desc = colapsar_espacios(m.group(2))
        if _es_fila_resumen(desc):
            continue
        cantidad = a_decimal(m.group(3))
        precio = a_decimal(m.group(4))
        total = a_decimal(m.group(5))
        sin_verificar = cantidad is None or precio is None
        items.append(
            ItemPrefactura(
                numero=numero,
                descripcion=desc,
                cantidad=cantidad,
                precio_unitario=precio,
                total_linea=total,
                sin_verificar=sin_verificar,
                nota_extraccion=(
                    "Extraído desde texto plano; confirma cantidades y valores."
                    if not sin_verificar
                    else "Fila incompleta en texto plano."
                ),
            )
        )
        secuencia += 1
    return tuple(items)
