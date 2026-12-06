"""Tier 3 — utilidades de escritura sobre documentos de Word.

Son las piezas de bajo nivel con las que el generador llena la plantilla sin perder el
formato. Se prueban sobre documentos construidos en el momento, no sobre la plantilla real,
para que un cambio del formato del SENA no esconda un defecto de estas funciones.
"""

from __future__ import annotations

import docx
import pytest
from docx.enum.text import WD_COLOR_INDEX

from app.adaptadores.documento_docx import (
    MARCA_PENDIENTE,
    celdas_unicas,
    clonar_fila,
    clonar_parrafo,
    clonar_tabla,
    eliminar_fila,
    escribir_celda,
    escribir_parrafo,
    texto_o_pendiente,
)

pytestmark = pytest.mark.tier3


@pytest.fixture
def documento():
    return docx.Document()


def test_escribir_en_un_parrafo_con_formato(documento) -> None:
    parrafo = documento.add_paragraph()
    primera = parrafo.add_run("original")
    primera.bold = True
    parrafo.add_run(" sobrante")

    escribir_parrafo(parrafo, "nuevo texto")

    assert parrafo.text == "nuevo texto"
    assert len(parrafo.runs) == 1
    assert parrafo.runs[0].bold is True


def test_escribir_en_un_parrafo_vacio(documento) -> None:
    parrafo = documento.add_paragraph()
    escribir_parrafo(parrafo, "contenido")
    assert parrafo.text == "contenido"


def test_el_resaltado_marca_y_se_quita(documento) -> None:
    parrafo = documento.add_paragraph("x")

    escribir_parrafo(parrafo, MARCA_PENDIENTE, resaltar=True)
    assert parrafo.runs[0].font.highlight_color == WD_COLOR_INDEX.YELLOW

    escribir_parrafo(parrafo, "ya diligenciado")
    assert parrafo.runs[0].font.highlight_color is None


def test_los_saltos_de_linea_no_parten_el_parrafo(documento) -> None:
    parrafo = documento.add_paragraph("x")
    escribir_parrafo(parrafo, "una línea\ny otra")
    assert parrafo.text == "una línea y otra"


def test_escribir_una_celda_con_varias_lineas(documento) -> None:
    tabla = documento.add_table(rows=1, cols=1)
    celda = tabla.rows[0].cells[0]
    celda.paragraphs[0].add_run("viejo")
    celda.add_paragraph("sobrante")

    escribir_celda(celda, "Periodo reportado:\n\nMes de Junio")

    assert [p.text for p in celda.paragraphs] == ["Periodo reportado:", "", "Mes de Junio"]


def test_la_celda_resaltada_marca_todas_sus_lineas(documento) -> None:
    tabla = documento.add_table(rows=1, cols=1)
    celda = tabla.rows[0].cells[0]

    escribir_celda(celda, "falta\nesto", resaltar=True)

    colores = [p.runs[0].font.highlight_color for p in celda.paragraphs]
    assert colores == [WD_COLOR_INDEX.YELLOW, WD_COLOR_INDEX.YELLOW]


def test_el_valor_vacio_se_convierte_en_marca() -> None:
    assert texto_o_pendiente("  dato  ") == ("dato", False)
    assert texto_o_pendiente("   ") == (MARCA_PENDIENTE, True)
    assert texto_o_pendiente("") == (MARCA_PENDIENTE, True)


def test_clonar_una_fila_conserva_las_columnas(documento) -> None:
    tabla = documento.add_table(rows=1, cols=3)
    for indice, celda in enumerate(tabla.rows[0].cells):
        escribir_celda(celda, f"columna {indice}")

    nueva = clonar_fila(tabla, tabla.rows[0])

    assert len(tabla.rows) == 2
    assert [c.text for c in nueva.cells] == ["columna 0", "columna 1", "columna 2"]


def test_eliminar_una_fila(documento) -> None:
    tabla = documento.add_table(rows=2, cols=1)
    eliminar_fila(tabla, tabla.rows[1])
    assert len(tabla.rows) == 1


def test_clonar_una_tabla_la_inserta_despues(documento) -> None:
    tabla = documento.add_table(rows=1, cols=2)
    escribir_celda(tabla.rows[0].cells[0], "primera")

    copia = clonar_tabla(tabla)
    escribir_celda(copia.rows[0].cells[0], "segunda")

    assert len(documento.tables) == 2
    assert documento.tables[0].rows[0].cells[0].text == "primera"
    assert documento.tables[1].rows[0].cells[0].text == "segunda"


def test_clonar_un_parrafo_lo_inserta_despues(documento) -> None:
    parrafo = documento.add_paragraph("uno")
    copia = clonar_parrafo(parrafo)
    escribir_parrafo(copia, "dos")
    assert [p.text for p in documento.paragraphs] == ["uno", "dos"]


def test_las_celdas_combinadas_se_cuentan_una_vez(documento) -> None:
    tabla = documento.add_table(rows=1, cols=3)
    fila = tabla.rows[0]
    fila.cells[0].merge(fila.cells[1])

    unicas = celdas_unicas(tabla.rows[0])

    assert len(fila.cells) == 3
    assert len(unicas) == 2
