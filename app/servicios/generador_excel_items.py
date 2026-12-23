"""Generación de libros Excel (.xlsx) para ítems del contrato y comparativo de prefactura."""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.dominio.modelos import Expediente
from app.dominio.reporte_items import ResumenReporteItems, detectar_descuadre_redondeo
from app.dominio.validacion_prefactura import (
    ResultadoValidacionPrefactura,
    VeredictoPrefactura,
)
from app.servicios.estilos_excel import (
    BORDE_FINO,
    ETIQUETA_ESTADO_ITEM,
    ETIQUETA_VEREDICTO,
    FORMATO_CANTIDAD,
    FORMATO_MONEDA,
    RELLENO_ALERTA,
    RELLENO_ENCABEZADO,
    RELLENO_ERROR,
    RELLENO_OK,
    RELLENO_TOTAL,
    configurar_impresion_horizontal,
    estilizar_titulo,
    relleno_por_estado,
)


def generar_excel_items_contrato(resumen: ResumenReporteItems) -> bytes:
    """Genera un libro de una sola hoja con los ítems vigentes y fórmulas de Excel."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Ítems del contrato"
    configurar_impresion_horizontal(hoja)
    estilizar_titulo(hoja, "REPORTE DE ÍTEMS DEL CONTRATO VIGENTE", 7)

    pares_cabecera = (
        (2, "Contrato / Proceso", f"{resumen.numero_contrato or 'Sin número'} · {resumen.numero_proceso or 'Sin proceso'}"),
        (3, "Contratista", f"{resumen.contratista or 'Sin definir'}{' · NIT ' + resumen.nit_contratista if resumen.nit_contratista else ''}"),
        (4, "Objeto", resumen.objeto or "Sin definir"),
        (5, "Valor vigente del contrato", float(resumen.valor_vigente) if resumen.valor_vigente is not None else "Sin verificar"),
    )
    for fila, etiqueta, valor in pares_cabecera:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=2)
        hoja.merge_cells(start_row=fila, start_column=3, end_row=fila, end_column=7)
        c_etq = hoja.cell(row=fila, column=1, value=etiqueta)
        c_etq.font = Font(bold=True, color="1F2933")
        c_etq.fill = RELLENO_ENCABEZADO
        c_etq.alignment = Alignment(vertical="center")
        c_val = hoja.cell(row=fila, column=3, value=valor)
        c_val.alignment = Alignment(vertical="center", wrap_text=True)
        if fila == 5 and isinstance(valor, float):
            c_val.number_format = FORMATO_MONEDA
            c_val.font = Font(bold=True)
        for col in range(1, 8):
            hoja.cell(row=fila, column=col).border = BORDE_FINO
    hoja.row_dimensions[4].height = 30

    fila_encabezado = 7
    encabezados = ("Ítem", "Descripción", "Unidad", "Cantidad", "Precio unitario", "Total", "Origen / Nota")
    for col_idx, titulo in enumerate(encabezados, start=1):
        celda = hoja.cell(row=fila_encabezado, column=col_idx, value=titulo)
        celda.font = Font(bold=True, color="0F5132")
        celda.fill = RELLENO_ENCABEZADO
        celda.border = BORDE_FINO
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    hoja.row_dimensions[fila_encabezado].height = 24

    fila_inicio_datos = fila_encabezado + 1
    fila_actual = fila_inicio_datos
    for item in resumen.filas:
        nota_base = "Adición" if item.origen_item == "adicion" else "Contrato inicial"
        texto_nota = f"{nota_base} · {item.nota}" if item.nota else nota_base
        valores = (
            item.numero,
            item.descripcion,
            item.unidad,
            float(item.cantidad_vigente),
            float(item.precio_unitario) if item.precio_unitario is not None else None,
            f"=D{fila_actual}*E{fila_actual}" if item.precio_unitario is not None else None,
            texto_nota,
        )
        alineaciones = ("center", "left", "center", "right", "right", "right", "left")
        for col_idx, (val, aln) in enumerate(zip(valores, alineaciones), start=1):
            celda = hoja.cell(row=fila_actual, column=col_idx, value=val)
            celda.border = BORDE_FINO
            celda.alignment = Alignment(horizontal=aln, vertical="center", wrap_text=col_idx in (2, 7))
            if col_idx == 4:
                celda.number_format = FORMATO_CANTIDAD
            elif col_idx in (5, 6):
                celda.number_format = FORMATO_MONEDA
        fila_actual += 1

    fila_total = fila_actual
    hoja.merge_cells(start_row=fila_total, start_column=1, end_row=fila_total, end_column=5)
    c_etq_total = hoja.cell(row=fila_total, column=1, value="GRAN TOTAL")
    c_etq_total.font = Font(bold=True, size=11)
    c_etq_total.alignment = Alignment(horizontal="right", vertical="center")
    c_gran_total = hoja.cell(
        row=fila_total,
        column=6,
        value=f"=SUM(F{fila_inicio_datos}:F{fila_total - 1})" if resumen.filas else "=0",
    )
    c_gran_total.font = Font(bold=True, size=11)
    c_gran_total.number_format = FORMATO_MONEDA
    c_gran_total.alignment = Alignment(horizontal="right", vertical="center")
    aviso = (
        f"{resumen.items_sin_precio} ítem(s) sin precio verificable"
        if resumen.items_sin_precio
        else "Todos los ítems tienen precio unitario"
    )
    hoja.cell(row=fila_total, column=7, value=aviso).font = Font(italic=True, size=10)
    for col in range(1, 8):
        celda = hoja.cell(row=fila_total, column=col)
        celda.fill = RELLENO_TOTAL
        celda.border = BORDE_FINO

    alerta_redondeo = detectar_descuadre_redondeo(resumen)
    if alerta_redondeo:
        fila_alerta = fila_total + 1
        hoja.merge_cells(start_row=fila_alerta, start_column=1, end_row=fila_alerta, end_column=7)
        c_alerta = hoja.cell(row=fila_alerta, column=1, value=alerta_redondeo)
        c_alerta.font = Font(bold=True, size=9, color="7A4B00")
        c_alerta.fill = RELLENO_ALERTA
        c_alerta.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        hoja.row_dimensions[fila_alerta].height = 28
        for col in range(1, 8):
            hoja.cell(row=fila_alerta, column=col).border = BORDE_FINO
    hoja.row_dimensions[fila_total].height = 24

    for idx, ancho in enumerate((8, 52, 12, 13, 18, 18, 34), start=1):
        hoja.column_dimensions[get_column_letter(idx)].width = ancho
    hoja.freeze_panes = f"A{fila_inicio_datos}"
    hoja.print_area = f"A1:G{fila_total}"

    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _escribir_cabecera_prefactura(hoja, resultado: ResultadoValidacionPrefactura, expediente: Expediente, total_cols: int) -> None:
    datos = resultado.datos
    total_txt = f"Total: {float(resultado.total_prefactura):,.0f}" if resultado.total_prefactura is not None else "Total: Sin verificar"
    saldo_txt = f"Saldo: {float(resultado.saldo_disponible):,.0f}" if resultado.saldo_disponible is not None else "Saldo: Sin verificar"
    resumen_filas = (
        (2, "Veredicto", ETIQUETA_VEREDICTO[resultado.veredicto]),
        (3, "Contrato / Proceso", f"{expediente.numero_contrato or 'Sin número'} · {expediente.numero_proceso or 'Sin proceso'}"),
        (4, "Prefactura / Archivo", f"{datos.numero_prefactura or 'Sin número'} · {datos.archivo or 'Sin archivo'}"),
        (5, "Fecha / NIT emisor", f"{datos.fecha.isoformat() if datos.fecha else 'Sin fecha'} · NIT {datos.nit_emisor or 'Sin verificar'}"),
        (6, "Total prefactura / Saldo disponible", f"{total_txt} · {saldo_txt}"),
    )
    for fila, etiqueta, valor in resumen_filas:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=3)
        hoja.merge_cells(start_row=fila, start_column=4, end_row=fila, end_column=total_cols)
        c_etq = hoja.cell(row=fila, column=1, value=etiqueta)
        c_etq.font = Font(bold=True)
        c_etq.fill = RELLENO_ENCABEZADO
        c_val = hoja.cell(row=fila, column=4, value=valor)
        if fila == 2:
            c_val.font = Font(bold=True)
            c_val.fill = (
                RELLENO_OK
                if resultado.veredicto is VeredictoPrefactura.CONFORME
                else (RELLENO_ALERTA if resultado.veredicto is VeredictoPrefactura.CON_OBSERVACIONES else RELLENO_ERROR)
            )
        for col in range(1, total_cols + 1):
            hoja.cell(row=fila, column=col).border = BORDE_FINO


def _escribir_hallazgos_prefactura(hoja, resultado: ResultadoValidacionPrefactura, fila: int, total_cols: int) -> int:
    hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=total_cols)
    t_hall = hoja.cell(row=fila, column=1, value="HALLAZGOS DE LA REVISIÓN")
    t_hall.font = Font(bold=True, color="0F5132")
    t_hall.fill = RELLENO_ENCABEZADO
    fila += 1
    rangos = ((1, 2), (3, 3), (4, 4), (5, 5), (6, 8), (9, 13))
    for titulo, (c_ini, c_fin) in zip(("Código", "Categoría", "Severidad", "Certeza", "Título", "Detalle"), rangos):
        if c_ini != c_fin:
            hoja.merge_cells(start_row=fila, start_column=c_ini, end_row=fila, end_column=c_fin)
        celda = hoja.cell(row=fila, column=c_ini, value=titulo)
        celda.font = Font(bold=True)
        celda.fill = RELLENO_TOTAL
        for col in range(c_ini, c_fin + 1):
            hoja.cell(row=fila, column=col).border = BORDE_FINO
    fila += 1
    if not resultado.hallazgos:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=total_cols)
        hoja.cell(row=fila, column=1, value="Sin novedades: la prefactura coincide con el contrato.").fill = RELLENO_OK
        for col in range(1, total_cols + 1):
            hoja.cell(row=fila, column=col).border = BORDE_FINO
        return fila + 1
    for h in resultado.hallazgos:
        for val, (c_ini, c_fin) in zip((h.codigo, h.categoria, h.severidad.value, h.certeza.value, h.titulo, h.detalle), rangos):
            if c_ini != c_fin:
                hoja.merge_cells(start_row=fila, start_column=c_ini, end_row=fila, end_column=c_fin)
            celda = hoja.cell(row=fila, column=c_ini, value=val)
            celda.alignment = Alignment(wrap_text=True, vertical="center")
            for col in range(c_ini, c_fin + 1):
                hoja.cell(row=fila, column=col).border = BORDE_FINO
        fila += 1
    return fila


def generar_excel_validacion_prefactura(
    resultado: ResultadoValidacionPrefactura,
    expediente: Expediente,
) -> bytes:
    """Exporta el resultado de validación y comparativo ítem por ítem de una prefactura."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Validación prefactura"
    total_cols = 13
    configurar_impresion_horizontal(hoja)
    estilizar_titulo(hoja, "VALIDACIÓN DE PREFACTURA FRENTE AL CONTRATO", total_cols)
    _escribir_cabecera_prefactura(hoja, resultado, expediente, total_cols)

    fila = _escribir_hallazgos_prefactura(hoja, resultado, 8, total_cols) + 1
    hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=total_cols)
    t_comp = hoja.cell(row=fila, column=1, value="COMPARATIVO ÍTEM POR ÍTEM")
    t_comp.font = Font(bold=True, color="0F5132")
    t_comp.fill = RELLENO_ENCABEZADO
    fila += 1

    enc_comp = (
        "Ítem pref.", "Descripción prefactura", "Ítem contrato", "Estado",
        "Cant. pref.", "Cant. contrato", "Cant. recibida", "Precio unit. pref.",
        "Precio unit. contrato", "Total pref.", "Total calc.", "Diferencia", "Detalle",
    )
    for col_idx, titulo in enumerate(enc_comp, start=1):
        celda = hoja.cell(row=fila, column=col_idx, value=titulo)
        celda.font = Font(bold=True)
        celda.fill = RELLENO_TOTAL
        celda.border = BORDE_FINO
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    fila += 1

    for comp in resultado.comparaciones:
        valores = (
            comp.numero_prefactura, comp.descripcion_prefactura, comp.numero_contrato,
            ETIQUETA_ESTADO_ITEM[comp.estado],
            float(comp.cantidad_prefactura) if comp.cantidad_prefactura is not None else None,
            float(comp.cantidad_contrato) if comp.cantidad_contrato is not None else None,
            float(comp.cantidad_recibida) if comp.cantidad_recibida is not None else None,
            float(comp.precio_prefactura) if comp.precio_prefactura is not None else None,
            float(comp.precio_contrato) if comp.precio_contrato is not None else None,
            float(comp.total_prefactura) if comp.total_prefactura is not None else None,
            float(comp.total_calculado) if comp.total_calculado is not None else None,
            float(comp.diferencia_valor) if comp.diferencia_valor is not None else None,
            comp.detalle,
        )
        relleno_est = relleno_por_estado(comp.estado)
        for col_idx, val in enumerate(valores, start=1):
            celda = hoja.cell(row=fila, column=col_idx, value=val)
            celda.border = BORDE_FINO
            celda.alignment = Alignment(
                horizontal="left" if col_idx in (2, 13) else "center" if col_idx in (1, 3, 4) else "right",
                vertical="center", wrap_text=col_idx in (2, 4, 13),
            )
            if col_idx in (5, 6, 7) and isinstance(val, float):
                celda.number_format = FORMATO_CANTIDAD
            if col_idx in (8, 9, 10, 11, 12) and isinstance(val, float):
                celda.number_format = FORMATO_MONEDA
            if col_idx == 4 and relleno_est is not None:
                celda.fill = relleno_est
        fila += 1

    for idx, ancho in enumerate((9, 34, 10, 19, 11, 12, 12, 15, 16, 15, 15, 14, 34), start=1):
        hoja.column_dimensions[get_column_letter(idx)].width = ancho

    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()
