"""Estilos, formatos y etiquetas compartidas para reportes Excel (.xlsx)."""

from __future__ import annotations

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from app.dominio.validacion_prefactura import (
    EstadoCruceItem,
    VeredictoPrefactura,
)

BORDE_FINO = Border(
    left=Side(style="thin", color="C7D2CE"),
    right=Side(style="thin", color="C7D2CE"),
    top=Side(style="thin", color="C7D2CE"),
    bottom=Side(style="thin", color="C7D2CE"),
)
RELLENO_TITULO = PatternFill(start_color="0F5132", end_color="0F5132", fill_type="solid")
RELLENO_ENCABEZADO = PatternFill(start_color="E6F0EC", end_color="E6F0EC", fill_type="solid")
RELLENO_TOTAL = PatternFill(start_color="F1F5F3", end_color="F1F5F3", fill_type="solid")
RELLENO_OK = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
RELLENO_ALERTA = PatternFill(start_color="FFF4E5", end_color="FFF4E5", fill_type="solid")
RELLENO_ERROR = PatternFill(start_color="FDECEA", end_color="FDECEA", fill_type="solid")

ETIQUETA_VEREDICTO: dict[VeredictoPrefactura, str] = {
    VeredictoPrefactura.CONFORME: "CONFORME",
    VeredictoPrefactura.CON_OBSERVACIONES: "CON OBSERVACIONES",
    VeredictoPrefactura.NO_CONFORME: "NO CONFORME",
}

ETIQUETA_ESTADO_ITEM: dict[EstadoCruceItem, str] = {
    EstadoCruceItem.CONFORME: "Conforme",
    EstadoCruceItem.PRECIO_DISTINTO: "Precio distinto",
    EstadoCruceItem.CANTIDAD_EXCEDIDA: "Cantidad excedida",
    EstadoCruceItem.EXCEDE_RECIBIDO: "Excede lo recibido",
    EstadoCruceItem.ERROR_ARITMETICO: "Error aritmético",
    EstadoCruceItem.NO_ENCONTRADO: "No encontrado en contrato",
    EstadoCruceItem.SIN_VERIFICAR: "Sin verificar",
}

FORMATO_MONEDA = '"$"#,##0'
FORMATO_CANTIDAD = "#,##0.##"


def configurar_impresion_horizontal(hoja) -> None:
    """Deja la hoja lista para imprimir en carta horizontal a una página de ancho."""
    hoja.page_setup.orientation = "landscape"
    hoja.page_setup.paperSize = hoja.PAPERSIZE_LETTER
    hoja.sheet_properties.pageSetUpPr.fitToPage = True
    hoja.page_setup.fitToWidth = 1
    hoja.page_setup.fitToHeight = 0


def estilizar_titulo(hoja, texto: str, columnas: int) -> None:
    """Pinta la franja institucional de título en la fila 1."""
    hoja.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columnas)
    celda = hoja.cell(row=1, column=1, value=texto)
    celda.font = Font(bold=True, size=13, color="FFFFFF")
    celda.fill = RELLENO_TITULO
    celda.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    hoja.row_dimensions[1].height = 28


def relleno_por_estado(estado: EstadoCruceItem) -> PatternFill | None:
    """Devuelve el color de fondo suave correspondiente al estado del ítem."""
    if estado is EstadoCruceItem.CONFORME:
        return RELLENO_OK
    if estado is EstadoCruceItem.SIN_VERIFICAR:
        return RELLENO_ALERTA
    return RELLENO_ERROR
