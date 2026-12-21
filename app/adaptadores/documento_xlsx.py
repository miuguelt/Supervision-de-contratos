"""Parcheo OOXML quirúrgico para libros Excel (.xlsx) oficiales del SENA.

No utiliza ``openpyxl.save()`` porque ``openpyxl`` elimina formas DrawingML
(``xl/drawings/*``) y extensiones de validación de datos (``<extLst>``). En su lugar,
copia bit a bit cada entrada del archivo ZIP y edita únicamente los nodos XML de las celdas
destino dentro de la hoja indicada, conservando estilos, combinaciones, dibujos, imágenes,
configuración de impresión, hojas auxiliares y todas las fórmulas.
"""

from __future__ import annotations

import os
import re
import zipfile
from datetime import date
from decimal import Decimal
from typing import Mapping, Sequence

from lxml import etree

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_XML = "http://www.w3.org/XML/1998/namespace"
_TAG_ROW = f"{{{NS_MAIN}}}row"
_TAG_C = f"{{{NS_MAIN}}}c"
_TAG_F = f"{{{NS_MAIN}}}f"
_TAG_V = f"{{{NS_MAIN}}}v"
_TAG_IS = f"{{{NS_MAIN}}}is"
_TAG_T = f"{{{NS_MAIN}}}t"
_TAG_SHEET_DATA = f"{{{NS_MAIN}}}sheetData"
_TAG_CALC_PR = f"{{{NS_MAIN}}}calcPr"

_EXCEL_EPOCH = date(1899, 12, 30)
_RE_CELDA = re.compile(r"^([A-Z]+)(\d+)$")


def fecha_a_serial_excel(fecha: date) -> int:
    """Convierte una fecha calendario al número serial de Excel (sistema 1900)."""
    return (fecha - _EXCEL_EPOCH).days


def _indice_columna(letras: str) -> int:
    indice = 0
    for ch in letras:
        indice = indice * 26 + (ord(ch) - 64)
    return indice


def _obtener_o_crear_fila(sheet_data: etree._Element, num_fila: int) -> etree._Element:
    for fila in sheet_data.findall(_TAG_ROW):
        actual = int(fila.get("r", "0"))
        if actual == num_fila:
            return fila
        if actual > num_fila:
            nueva = etree.Element(_TAG_ROW, r=str(num_fila))
            fila.addprevious(nueva)
            return nueva
    nueva = etree.Element(_TAG_ROW, r=str(num_fila))
    sheet_data.append(nueva)
    return nueva


def _obtener_o_crear_celda(fila: etree._Element, ref: str, col_letras: str) -> etree._Element:
    objetivo = _indice_columna(col_letras)
    for celda in fila.findall(_TAG_C):
        ref_actual = celda.get("r", "")
        if ref_actual == ref:
            return celda
        coinc = _RE_CELDA.match(ref_actual)
        if coinc and _indice_columna(coinc.group(1)) > objetivo:
            nueva = etree.Element(_TAG_C, r=ref)
            celda.addprevious(nueva)
            return nueva
    nueva = etree.Element(_TAG_C, r=ref)
    fila.append(nueva)
    return nueva


def _limpiar_hijos_valor(celda: etree._Element) -> None:
    for tag in (_TAG_V, _TAG_IS):
        nodo = celda.find(tag)
        if nodo is not None:
            celda.remove(nodo)


def _escribir_texto(celda: etree._Element, texto: str) -> None:
    if celda.find(_TAG_F) is not None:
        return
    _limpiar_hijos_valor(celda)
    celda.set("t", "inlineStr")
    nodo_is = etree.SubElement(celda, _TAG_IS)
    nodo_t = etree.SubElement(nodo_is, _TAG_T)
    nodo_t.set(f"{{{NS_XML}}}space", "preserve")
    nodo_t.text = texto


def _escribir_numero(celda: etree._Element, valor: int | float | Decimal) -> None:
    if celda.find(_TAG_F) is not None:
        return
    _limpiar_hijos_valor(celda)
    if "t" in celda.attrib:
        del celda.attrib["t"]
    nodo_v = etree.SubElement(celda, _TAG_V)
    if isinstance(valor, Decimal):
        texto = format(valor.normalize(), "f")
        nodo_v.text = texto if texto else "0"
    else:
        nodo_v.text = str(valor)


def _limpiar_cache_formula(sheet_data: etree._Element, ref: str) -> None:
    coinc = _RE_CELDA.match(ref)
    if not coinc:
        return
    num_fila = coinc.group(2)
    for fila in sheet_data.findall(_TAG_ROW):
        if fila.get("r") == num_fila:
            for celda in fila.findall(_TAG_C):
                if celda.get("r") == ref and celda.find(_TAG_F) is not None:
                    v = celda.find(_TAG_V)
                    if v is not None:
                        celda.remove(v)
                    return


def _activar_recalculo_workbook(datos_xml: bytes) -> bytes:
    parser = etree.XMLParser(remove_blank_text=False)
    raiz = etree.fromstring(datos_xml, parser)
    calc_pr = raiz.find(_TAG_CALC_PR)
    if calc_pr is None:
        calc_pr = etree.SubElement(raiz, _TAG_CALC_PR)
    calc_pr.set("fullCalcOnLoad", "1")
    return etree.tostring(raiz, xml_declaration=True, encoding="UTF-8", standalone=True)


def parchear_hoja_xlsx(
    ruta_plantilla: str,
    ruta_salida: str,
    nombre_hoja_xml: str,
    *,
    celdas_texto: Mapping[str, str] = (),  # type: ignore[assignment]
    celdas_numero: Mapping[str, int | float | Decimal] = (),  # type: ignore[assignment]
    celdas_formula_limpiar: Sequence[str] = (),
    recalcular_al_abrir: bool = True,
) -> str:
    """Copia un ``.xlsx`` original y actualiza únicamente las celdas indicadas.

    Preserva estilos (atributo ``s``), combinaciones, validaciones ``<extLst>``, imágenes,
    dibujos DrawingML, configuración de impresión y todas las celdas con fórmula.
    """
    textos = dict(celdas_texto) if celdas_texto else {}
    numeros = dict(celdas_numero) if celdas_numero else {}
    os.makedirs(os.path.dirname(os.path.abspath(ruta_salida)), exist_ok=True)

    with zipfile.ZipFile(ruta_plantilla, "r") as origen, zipfile.ZipFile(
        ruta_salida, "w", compression=zipfile.ZIP_DEFLATED
    ) as destino:
        for info in origen.infolist():
            contenido = origen.read(info.filename)
            if info.filename == nombre_hoja_xml:
                parser = etree.XMLParser(remove_blank_text=False)
                raiz = etree.fromstring(contenido, parser)
                sheet_data = raiz.find(_TAG_SHEET_DATA)
                if sheet_data is None:
                    raise ValueError(f"Hoja sin sheetData: {nombre_hoja_xml}")
                for ref, valor in textos.items():
                    coinc = _RE_CELDA.match(ref)
                    if not coinc:
                        continue
                    fila = _obtener_o_crear_fila(sheet_data, int(coinc.group(2)))
                    celda = _obtener_o_crear_celda(fila, ref, coinc.group(1))
                    _escribir_texto(celda, valor)
                for ref, valor in numeros.items():
                    coinc = _RE_CELDA.match(ref)
                    if not coinc:
                        continue
                    fila = _obtener_o_crear_fila(sheet_data, int(coinc.group(2)))
                    celda = _obtener_o_crear_celda(fila, ref, coinc.group(1))
                    _escribir_numero(celda, valor)
                for ref in celdas_formula_limpiar:
                    _limpiar_cache_formula(sheet_data, ref)
                contenido = etree.tostring(
                    raiz, xml_declaration=True, encoding="UTF-8", standalone=True
                )
            elif info.filename == "xl/workbook.xml" and recalcular_al_abrir:
                contenido = _activar_recalculo_workbook(contenido)
            destino.writestr(info, contenido)

    return ruta_salida
