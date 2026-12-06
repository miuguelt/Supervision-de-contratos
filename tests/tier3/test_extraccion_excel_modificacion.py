"""Tier 3 — adaptador de extracción y generación Excel para solicitudes de modificación."""

from __future__ import annotations

import io
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from app.adaptadores.extractores import (
    extraer_hojas_excel_solicitud,
    generar_excel_items_modificacion,
)
from app.dominio.modificaciones import parsear_solicitud_filas
from app.dominio.modelos import ItemModificacion

pytestmark = pytest.mark.tier3


def test_extraer_hojas_excel_maneja_combinadas_numeros_y_errores() -> None:
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Hoja1"
    hoja.append(["SOLICITUD DE MATERIALES", "", "", ""])
    hoja.merge_cells("A1:D1")
    hoja.append(["ITEM", "DESCRIPCION", "UNIDAD", "CANTIDAD"])
    hoja.append([1, "Balón", "UND", 5.0])
    hoja.append([2, "Cable", "MTS", 2.5])
    hoja.append([3, "Activo", "UND", True])
    hoja.append([4, "Inactivo", "UND", False])

    buf = io.BytesIO()
    libro.save(buf)

    hojas, errores = extraer_hojas_excel_solicitud(buf.getvalue(), "materiales.xlsx")
    assert not errores
    assert len(hojas) == 1
    etiqueta, filas = hojas[0]
    assert etiqueta == "materiales"
    assert filas[2] == ("1", "Balón", "UND", "5")
    assert filas[3] == ("2", "Cable", "MTS", "2.5")
    assert filas[4] == ("3", "Activo", "UND", "Sí")
    assert filas[5] == ("4", "Inactivo", "UND", "No")

    # Libro vacío
    vacio_buf = io.BytesIO()
    Workbook().save(vacio_buf)
    hojas_vacias, err_vacio = extraer_hojas_excel_solicitud(vacio_buf.getvalue(), "vacio.xlsx")
    assert not hojas_vacias
    assert "no contiene filas con datos" in err_vacio[0]

    # Formato .xls antiguo, extensión no admitida y archivo corrupto
    _, err_xls = extraer_hojas_excel_solicitud(b"dummy", "viejo.xls")
    assert ".xls" in err_xls[0]
    _, err_ext = extraer_hojas_excel_solicitud(b"dummy", "archivo.pdf")
    assert "extensión no compatible" in err_ext[0]
    _, err_corrupto = extraer_hojas_excel_solicitud(b"no es un zip", "danado.xlsx")
    assert "no se pudo abrir" in err_corrupto[0]


def test_excel_con_celdas_combinadas_conserva_continuaciones_sin_duplicar_items() -> None:
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Hoja1"
    hoja.append(["ITEM", "DESCRIPCION DEL ELEMENTO", "UNIDAD DE", "Cantidad", "Valor Unitario", "subtotal", None])
    hoja.append([None, None, "MEDIDA", None, None, None, None])
    hoja.append([3, "Jabalinas para entrenamiento", "UND", 1, 304130, None, 304130])
    hoja.append([None, "Descripción técnica en una segunda fila.", None, None, None, None, None])
    hoja.append([6, "Balón de voleibol", "UND", 5, 187000, None, 935000])
    hoja.append([7, "Balón de fútbol sala", "UND", 2, 197625, None, 395250])
    hoja.append([21, "Peto deportivo", "UND", 9, 22525, None, 202725])
    hoja.append(["Total", None, None, None, None, None, 1837105])
    for rango in (
        "A1:A2", "B1:B2", "D1:D2", "E1:E2", "F1:G2", "A3:A4", "C3:C4", "D3:D4",
        "E3:F4", "G3:G4",
    ):
        hoja.merge_cells(rango)

    buf = io.BytesIO()
    libro.save(buf)

    hojas, errores = extraer_hojas_excel_solicitud(buf.getvalue(), "Materiales 1.xlsx")

    assert not errores
    assert len(hojas) == 1
    origen, filas = hojas[0]
    resultado = parsear_solicitud_filas(filas, origen)
    assert len(resultado.items) == 4
    assert [item.numero for item in resultado.items] == [3, 6, 7, 21]
    assert "Descripción técnica en una segunda fila." in resultado.items[0].descripcion
    assert [item.cantidad_modificada for item in resultado.items] == [
        Decimal("1"), Decimal("5"), Decimal("2"), Decimal("9")
    ]
    assert [item.subtotal_declarado for item in resultado.items] == [
        Decimal("304130"), Decimal("935000"), Decimal("395250"), Decimal("202725")
    ]


def test_generar_excel_items_modificacion_construye_libro_valido() -> None:
    items = (
        ItemModificacion(
            numero=3,
            descripcion="Jabalinas",
            unidad="UND",
            cantidad_inicial=Decimal("2"),
            cantidad_modificada=Decimal("1"),
            valor_unitario=Decimal("304130"),
            origen_solicitud="Bienestar",
        ),
        ItemModificacion(
            numero=9,
            descripcion="Colchoneta",
            unidad="UND",
            cantidad_modificada=Decimal("2"),
            subtotal_declarado=Decimal("182750"),
        ),
    )
    contenido = generar_excel_items_modificacion(items)
    libro = load_workbook(io.BytesIO(contenido), data_only=True)
    hoja = libro.active
    assert hoja.title == "Materiales"
    assert hoja.cell(row=2, column=1).value == 3
    assert hoja.cell(row=2, column=7).value == 304130
    assert hoja.cell(row=4, column=2).value == "TOTAL"
    assert hoja.cell(row=4, column=7).value == 486880


def test_excel_con_membrete_largo_y_encabezado_combinado_despues_de_fila_15() -> None:
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Deportes"
    for idx in range(1, 18):
        hoja.append([f"Línea membrete {idx}"])
    hoja.append(["N°", "DESCRIPCIÓN", "UND", "CANTIDAD", "TOTAL", None])
    hoja.merge_cells("E18:F18")
    hoja.append([1, "Malla de voleibol", "UND", 2, None, 240000])

    buf = io.BytesIO()
    libro.save(buf)

    hojas, errores = extraer_hojas_excel_solicitud(buf.getvalue(), "deportes.xlsx")
    assert not errores
    origen, filas = hojas[0]
    resultado = parsear_solicitud_filas(filas, origen)
    assert len(resultado.items) == 1
    assert resultado.items[0].numero == 1
    assert resultado.items[0].subtotal_declarado == Decimal("240000")
    assert resultado.items[0].valor_unitario == Decimal("120000.00")
