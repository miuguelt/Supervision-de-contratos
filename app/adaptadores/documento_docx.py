"""Utilidades de bajo nivel para escribir en un documento de Word sin perder su formato.

El informe se genera sobre la plantilla real del SENA, así que nunca se crea un párrafo ni
una celda desde cero: se reutiliza el elemento existente y se le cambia el texto, o se clona
el elemento que sirve de molde. Así se conservan estilos, bordes, sombreados, encabezados y
el escudo de la entidad.
"""

from __future__ import annotations

import copy
from docx.enum.text import WD_COLOR_INDEX
from docx.table import Table, _Cell, _Row
from docx.text.paragraph import Paragraph

MARCA_PENDIENTE = "POR DILIGENCIAR"


def escribir_parrafo(
    parrafo: Paragraph,
    texto: str,
    resaltar: bool = False,
    color: WD_COLOR_INDEX | None = None,
) -> None:
    """Cambia el texto de un párrafo conservando el formato de su primera ejecución.

    El texto queda en una sola ejecución. Los saltos de línea se resuelven con párrafos
    distintos dentro de la celda, no con saltos dentro del párrafo, porque así están escritas
    las celdas del formato original.
    """
    if not parrafo.runs:
        parrafo.add_run("")
    primera = parrafo.runs[0]
    for sobrante in list(parrafo.runs[1:]):
        sobrante._element.getparent().remove(sobrante._element)
    primera.text = texto.replace("\n", " ")
    if color is not None:
        primera.font.highlight_color = color
    else:
        primera.font.highlight_color = WD_COLOR_INDEX.YELLOW if resaltar else None


def escribir_celda(
    celda: _Cell,
    texto: str,
    resaltar: bool = False,
    color: WD_COLOR_INDEX | None = None,
) -> None:
    """Cambia el texto de una celda conservando su formato.

    Las líneas adicionales van a párrafos nuevos dentro de la misma celda, igual que en el
    formato original, donde «Periodo reportado» y su valor están en párrafos distintos.
    """
    lineas = texto.split("\n")
    parrafos = celda.paragraphs
    molde = parrafos[0]
    for sobrante in list(parrafos[1:]):
        sobrante._element.getparent().remove(sobrante._element)
    escribir_parrafo(molde, lineas[0], resaltar, color=color)
    anterior = molde
    for linea in lineas[1:]:
        copia = copy.deepcopy(molde._element)
        anterior._element.addnext(copia)
        nuevo = Paragraph(copia, celda)
        escribir_parrafo(nuevo, linea, resaltar, color=color)
        anterior = nuevo


def texto_o_pendiente(valor: str) -> tuple[str, bool]:
    """Devuelve el valor y si hay que resaltarlo por estar sin diligenciar."""
    limpio = (valor or "").strip()
    if limpio:
        return limpio, False
    return MARCA_PENDIENTE, True


def clonar_fila(tabla: Table, molde: _Row) -> _Row:
    """Agrega al final de la tabla una fila con el mismo formato que el molde."""
    copia = copy.deepcopy(molde._tr)
    tabla._tbl.append(copia)
    return tabla.rows[-1]


def eliminar_fila(tabla: Table, fila: _Row) -> None:
    """Quita una fila de la tabla."""
    tabla._tbl.remove(fila._tr)


def clonar_tabla(tabla: Table) -> Table:
    """Inserta una copia de la tabla justo después de la original y la devuelve."""
    copia = copy.deepcopy(tabla._tbl)
    tabla._tbl.addnext(copia)
    return Table(copia, tabla._parent)


def clonar_parrafo(parrafo: Paragraph) -> Paragraph:
    """Inserta una copia del párrafo justo después y la devuelve."""
    copia = copy.deepcopy(parrafo._element)
    parrafo._element.addnext(copia)
    return Paragraph(copia, parrafo._parent)


def celdas_unicas(fila: _Row) -> list[_Cell]:
    """Celdas de la fila sin repetir las combinadas.

    ``python-docx`` devuelve una celda combinada tantas veces como columnas ocupa. Para
    escribir una sola vez en ella hace falta esta lista.
    """
    vistas: list[_Cell] = []
    identificadores: set[int] = set()
    for celda in fila.cells:
        clave = id(celda._tc)
        if clave in identificadores:
            continue
        identificadores.add(clave)
        vistas.append(celda)
    return vistas
