"""Generación de los tres formatos oficiales de pago y ensamblador PDF SECOP II.

- ``GIL-F-010`` (.xlsx): parcheo OOXML sobre la plantilla original (preserva logo,
  combinaciones, validaciones ``<extLst>`` y fórmula ``G13=VLOOKUP(...)``).
- ``GRF-F-087`` (.xlsx): parcheo OOXML sobre la plantilla original (preserva formas
  DrawingML, imágenes, listado de PCI y fórmulas ``VLOOKUP`` / ``SUM`` / ``=+I57+I58``).
- ``GRF-F-089`` (.docx): plantilla derivada conservando encabezado institucional, pie
  ``GRF-F-089 V04`` y estructura de la Tabla No. 1 del RP.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from decimal import Decimal
from typing import BinaryIO, Sequence

import docx
from docx.oxml.ns import qn
from pypdf import PdfReader, PdfWriter

from app.adaptadores.documento_docx import (
    celdas_unicas,
    escribir_celda,
)
from app.adaptadores.documento_xlsx import fecha_a_serial_excel, parchear_hoja_xlsx
from app.dominio.modelos import Clasificacion
from app.dominio.normalizacion import formatear_pesos
from app.dominio.tramite_pago import (
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    formatear_fecha_corta_ddmmyyyy,
    pendientes_gil_f_010,
    pendientes_grf_f_087,
    pendientes_grf_f_089,
    total_pago_comunicacion,
)

PLANTILLA_GIL_F_010 = os.path.join("plantillas", "GIL-F-010-acta-recibo-bienes.xlsx")
PLANTILLA_GRF_F_087 = os.path.join("plantillas", "GRF-F-087-relacion-entradas-almacen.xlsx")
PLANTILLA_GRF_F_089 = os.path.join(
    "plantillas", "GRF-F-089-comunicacion-registro-obligacion.docx"
)

_FILA_INICIO_NOTAS = 24
_MAX_NOTAS_GRF087 = 33  # Filas 24..56 inclusive


@dataclass(frozen=True)
class ResultadoFormatoPago:
    """Resultado de generar un formato oficial de pago."""

    ruta: str
    campos_pendientes: tuple[str, ...]


# --------------------------------------------------------------------------------------
# GIL-F-010 — Acta de recibo a satisfacción de bienes (.xlsx original)
# --------------------------------------------------------------------------------------


def _celda_clasificacion_gil010(clasificacion: Clasificacion) -> str | None:
    return {
        Clasificacion.PUBLICA: "C9",
        Clasificacion.PUBLICA_CLASIFICADA: "F9",
        Clasificacion.PUBLICA_RESERVADA: "J9",
    }.get(clasificacion)


def generar_gil_f_010(
    datos: DatosActaRecibo,
    ruta_salida: str,
    ruta_plantilla: str = PLANTILLA_GIL_F_010,
) -> ResultadoFormatoPago:
    """Genera el formato oficial GIL-F-010 v08 sin alterar su diseño ni fórmulas."""
    textos: dict[str, str] = {}
    numeros: dict[str, int | float | Decimal] = {}

    celda_clas = _celda_clasificacion_gil010(datos.clasificacion)
    if celda_clas:
        textos[celda_clas] = "X"

    if datos.acta_numero.strip():
        textos["G11"] = datos.acta_numero.strip()
    if datos.fecha is not None:
        textos["C12"] = formatear_fecha_corta_ddmmyyyy(datos.fecha)
    if datos.ciudad_municipio.strip():
        textos["H12"] = datos.ciudad_municipio.strip()
    # C13 debe ser texto ('68') para coincidir con DATOS!A23 en el VLOOKUP de G13.
    if datos.codigo_regional.strip():
        textos["C13"] = datos.codigo_regional.strip()
    if datos.centro_costo.strip():
        textos["C14"] = datos.centro_costo.strip()
    if datos.codigo_centro_costo.strip():
        textos["C15"] = datos.codigo_centro_costo.strip()
    if datos.tipo_adquisicion.strip():
        textos["C16"] = datos.tipo_adquisicion.strip()
    if datos.tipo_entrega.strip():
        textos["H16"] = datos.tipo_entrega.strip()
    if datos.numero_acto_administrativo.strip():
        textos["C17"] = datos.numero_acto_administrativo.strip()
    if datos.fecha_acto_administrativo is not None:
        textos["H17"] = formatear_fecha_corta_ddmmyyyy(datos.fecha_acto_administrativo)
    if datos.rubro_presupuestal.strip():
        textos["C18"] = datos.rubro_presupuestal.strip()
    if datos.proveedor.strip():
        textos["C19"] = datos.proveedor.strip()
    if datos.nit_cedula.strip():
        textos["C20"] = datos.nit_cedula.strip()
    if datos.valor_total is not None:
        numeros["C21"] = datos.valor_total
    if datos.fecha_vencimiento is not None:
        textos["C22"] = formatear_fecha_corta_ddmmyyyy(datos.fecha_vencimiento)
    if datos.objeto.strip():
        textos["C23"] = datos.objeto.strip()
    if datos.cantidad_devolutivos is not None:
        numeros["D30"] = datos.cantidad_devolutivos
    if datos.cantidad_consumo is not None:
        numeros["H30"] = datos.cantidad_consumo
    if datos.observaciones_fichas.strip():
        textos["C33"] = datos.observaciones_fichas.strip()
    if datos.supervisor_nombre.strip():
        textos["C40"] = datos.supervisor_nombre.strip()
    if datos.supervisor_identificacion.strip():
        textos["C41"] = datos.supervisor_identificacion.strip()
    if datos.supervisor_correo.strip():
        textos["C42"] = datos.supervisor_correo.strip()
    if datos.supervisor_cargo.strip():
        textos["C43"] = datos.supervisor_cargo.strip()
    if datos.supervisor_contacto.strip():
        textos["G43"] = datos.supervisor_contacto.strip()

    parchear_hoja_xlsx(
        ruta_plantilla,
        ruta_salida,
        "xl/worksheets/sheet1.xml",
        celdas_texto=textos,
        celdas_numero=numeros,
        celdas_formula_limpiar=("G13",),
        recalcular_al_abrir=True,
    )
    return ResultadoFormatoPago(
        ruta=ruta_salida,
        campos_pendientes=pendientes_gil_f_010(datos),
    )


# --------------------------------------------------------------------------------------
# GRF-F-087 — Relación de notas de entrada de almacén (.xlsx original)
# --------------------------------------------------------------------------------------


def generar_grf_f_087(
    datos: DatosRelacionAlmacen,
    ruta_salida: str,
    ruta_plantilla: str = PLANTILLA_GRF_F_087,
) -> ResultadoFormatoPago:
    """Genera el formato oficial GRF-F-087 v03 conservando dibujos y fórmulas."""
    textos: dict[str, str] = {}
    numeros: dict[str, int | float | Decimal] = {}
    formulas_limpiar: list[str] = ["H16", "I57", "I59"]

    if datos.fecha_diligenciamiento is not None:
        numeros["I12"] = fecha_a_serial_excel(datos.fecha_diligenciamiento)
    if datos.numero_contrato.strip():
        textos["D15"] = datos.numero_contrato.strip()
    if datos.fecha_suscripcion is not None:
        numeros["H15"] = fecha_a_serial_excel(datos.fecha_suscripcion)
    if datos.regional_centro_ejecucion.strip():
        textos["D16"] = datos.regional_centro_ejecucion.strip()
    if datos.contratista.strip():
        textos["D17"] = datos.contratista.strip()
    if datos.nit_cedula.strip():
        textos["H17"] = datos.nit_cedula.strip()
    if datos.objeto.strip():
        textos["D18"] = datos.objeto.strip()
    if datos.numero_factura.strip():
        textos["D19"] = datos.numero_factura.strip()
    if datos.fecha_factura is not None:
        numeros["H19"] = fecha_a_serial_excel(datos.fecha_factura)
    if datos.ordenador_gasto.strip():
        textos["D20"] = datos.ordenador_gasto.strip()
    if datos.cargo_ordenador.strip():
        textos["H20"] = datos.cargo_ordenador.strip()

    for idx, nota in enumerate(datos.notas[:_MAX_NOTAS_GRF087]):
        fila = _FILA_INICIO_NOTAS + idx
        numeros[f"B{fila}"] = nota.item if nota.item > 0 else idx + 1
        if nota.regional_centro.strip():
            textos[f"C{fila}"] = nota.regional_centro.strip()
        # E{fila} debe ser numérico (102/202/204/208) para coincidir con LISTADO PCI's!J:K.
        numeros[f"E{fila}"] = int(nota.codigo_movimiento)
        if nota.numero_nota.strip():
            textos[f"G{fila}"] = nota.numero_nota.strip()
        if nota.fecha is not None:
            numeros[f"H{fila}"] = fecha_a_serial_excel(nota.fecha)
        numeros[f"I{fila}"] = nota.valor
        formulas_limpiar.extend((f"D{fila}", f"F{fila}"))

    if datos.observaciones.strip():
        textos["B58"] = datos.observaciones.strip()
    numeros["I58"] = datos.iva

    if datos.supervisor_nombre.strip():
        textos["D62"] = datos.supervisor_nombre.strip()
    if datos.supervisor_cargo.strip():
        textos["G62"] = datos.supervisor_cargo.strip()
    if datos.supervisor_cedula.strip():
        textos["D63"] = datos.supervisor_cedula.strip()
    if datos.supervisor_correo.strip():
        textos["D64"] = datos.supervisor_correo.strip()

    parchear_hoja_xlsx(
        ruta_plantilla,
        ruta_salida,
        "xl/worksheets/sheet2.xml",
        celdas_texto=textos,
        celdas_numero=numeros,
        celdas_formula_limpiar=formulas_limpiar,
        recalcular_al_abrir=True,
    )
    return ResultadoFormatoPago(
        ruta=ruta_salida,
        campos_pendientes=pendientes_grf_f_087(datos),
    )


# --------------------------------------------------------------------------------------
# GRF-F-089 — Comunicación interna para registro de obligaciones (.docx)
# --------------------------------------------------------------------------------------


def _marcar_clasificacion_grf089(documento: docx.Document, clasificacion: Clasificacion) -> None:
    """Coloca ``X`` en el cuadro de texto correspondiente (0=Pública, 1=Clasificada, 2=Reservada)."""
    indice_objetivo = {
        Clasificacion.PUBLICA: 0,
        Clasificacion.PUBLICA_CLASIFICADA: 1,
        Clasificacion.PUBLICA_RESERVADA: 2,
    }.get(clasificacion)
    if indice_objetivo is None:
        return
    cajas = documento.element.findall(".//" + qn("w:txbxContent"))
    # Word duplica cada cuadro en mc:AlternateContent (Choice + Fallback): dos cajas por casilla.
    pares = [(0, 1), (2, 3), (4, 5)]
    if indice_objetivo >= len(pares):
        return
    for idx in pares[indice_objetivo]:
        if idx < len(cajas):
            nodos_t = cajas[idx].findall(".//" + qn("w:t"))
            if nodos_t:
                nodos_t[0].text = "X"
            else:
                parrafos = cajas[idx].findall(".//" + qn("w:p"))
                if parrafos:
                    r = docx.oxml.OxmlElement("w:r")
                    t = docx.oxml.OxmlElement("w:t")
                    t.text = "X"
                    r.append(t)
                    parrafos[0].append(r)


def _llenar_tabla_rp(tabla, datos: DatosComunicacionObligacion) -> None:
    filas_rp = datos.filas_rp
    molde = tabla.rows[1]
    total_valor = Decimal("0")

    if not filas_rp:
        escribir_celda(celdas_unicas(molde)[0], "POR DILIGENCIAR")
        return

    for idx, item in enumerate(filas_rp):
        if idx == 0:
            fila = molde
        else:
            copia = copy.deepcopy(molde._tr)
            tabla.rows[-2]._tr.addprevious(copia)
            fila = tabla.rows[-3]
        celdas = celdas_unicas(fila)
        total_valor += item.valor_pac
        if len(celdas) >= 7:
            escribir_celda(celdas[0], item.dependencia or "POR DILIGENCIAR")
            escribir_celda(celdas[1], item.posicion_gasto or "POR DILIGENCIAR")
            escribir_celda(celdas[2], item.fuente or "POR DILIGENCIAR")
            escribir_celda(celdas[4], item.recurso or "POR DILIGENCIAR")
            escribir_celda(celdas[5], item.situacion or "CSF")
            escribir_celda(celdas[6], formatear_pesos(item.valor_pac))

    fila_total = tabla.rows[-2]
    celdas_total = celdas_unicas(fila_total)
    if len(celdas_total) >= 2:
        escribir_celda(celdas_total[1], formatear_pesos(total_valor))


def _escribir_parrafo_segmentado(
    parrafo, segmentos: Sequence[tuple[str, bool]]
) -> None:
    """Reescribe un párrafo aplicando negrilla o texto regular por segmento.

    Conserva el nombre de fuente y el tamaño del primer run existente (si lo hay).
    """
    nombre_fuente = None
    tamano_fuente = None
    for run_prev in parrafo.runs:
        if run_prev.font.name is not None and nombre_fuente is None:
            nombre_fuente = run_prev.font.name
        if run_prev.font.size is not None and tamano_fuente is None:
            tamano_fuente = run_prev.font.size
        if nombre_fuente is not None and tamano_fuente is not None:
            break

    elemento_p = parrafo._p
    for hijo in list(elemento_p):
        if hijo.tag != qn("w:pPr"):
            elemento_p.remove(hijo)

    for texto, es_negrilla in segmentos:
        run = parrafo.add_run(texto)
        run.bold = es_negrilla
        if nombre_fuente is not None:
            run.font.name = nombre_fuente
        if tamano_fuente is not None:
            run.font.size = tamano_fuente


def generar_grf_f_089(
    datos: DatosComunicacionObligacion,
    ruta_salida: str,
    ruta_plantilla: str = PLANTILLA_GRF_F_089,
) -> ResultadoFormatoPago:
    """Genera el formato oficial GRF-F-089 V04 sobre la plantilla derivada del CGAO."""
    documento = docx.Document(ruta_plantilla)
    _marcar_clasificacion_grf089(documento, datos.clasificacion)

    total = total_pago_comunicacion(datos)
    para = datos.para or "POR DILIGENCIAR"
    de = (
        f"{datos.ordenador_gasto} – {datos.cargo_ordenador}".strip(" –")
        or "POR DILIGENCIAR"
    )
    asunto = (
        f"Pago contrato No. {datos.numero_contrato or 'POR DILIGENCIAR'}, "
        f"No. Factura {datos.numero_factura or 'POR DILIGENCIAR'} "
        f"Valor total {formatear_pesos(total)}."
    )
    objeto = datos.objeto or "POR DILIGENCIAR"
    proveedor = datos.proveedor or "POR DILIGENCIAR"
    nit = datos.nit_cedula or "POR DILIGENCIAR"
    tipo_doc = datos.tipo_documento_contractual or (
        f"Contrato No. {datos.numero_contrato}"
        if datos.numero_contrato
        else "POR DILIGENCIAR"
    )
    concepto = datos.concepto_pago or (
        f"Pago Contrato No. {datos.numero_contrato}, Factura No. {datos.numero_factura}"
        if datos.numero_contrato or datos.numero_factura
        else "POR DILIGENCIAR"
    )
    val_antes_iva = (
        formatear_pesos(datos.valor_antes_iva)
        if datos.valor_antes_iva is not None
        else "POR DILIGENCIAR"
    )
    val_iva = formatear_pesos(datos.valor_iva)
    val_nc = formatear_pesos(datos.valor_notas_credito)
    val_nd = formatear_pesos(datos.valor_notas_debito)
    val_total = formatear_pesos(total)
    num_rp = datos.numero_rp or "POR DILIGENCIAR"
    anio_rp = datos.anio_rp or "POR DILIGENCIAR"
    uso = datos.uso_presupuestal or "POR DILIGENCIAR"
    tipo_cuenta = datos.tipo_cuenta or "POR DILIGENCIAR"
    numero_cuenta = datos.numero_cuenta or "POR DILIGENCIAR"
    banco = datos.banco or "POR DILIGENCIAR"

    mapeo_segmentado: tuple[tuple[str, list[tuple[str, bool]]], ...] = (
        ("{{PARA}}", [("PARA:  ", True), (para, False)]),
        ("{{DE}}", [("DE:       ", True), (de, False)]),
        ("{{ASUNTO}}", [("ASUNTO: ", True), (asunto, False)]),
        ("{{OBJETO}}", [("Objeto: ", True), (objeto, False)]),
        (
            "{{TIPO_DOCUMENTO}}",
            [("TIPO DE DOCUMENTO CONTRACTUAL: ", True), (tipo_doc, False)],
        ),
        ("{{CONCEPTO_PAGO}}", [("CONCEPTO DEL PAGO: ", True), (concepto, False)]),
        ("{{VALOR_ANTES_IVA}}", [("Valor antes de IVA\t\t", True), (val_antes_iva, False)]),
        ("{{VALOR_IVA}}", [("Valor del IVA\t\t", True), (val_iva, False)]),
        (
            "{{VALOR_NOTAS_CREDITO}}",
            [("Valor Total Notas Crédito\t", True), (val_nc, False)],
        ),
        (
            "{{VALOR_NOTAS_DEBITO}}",
            [("Valor total Notas Debito\t", True), (val_nd, False)],
        ),
        ("{{VALOR_TOTAL_PAGO}}", [("Valor total Pago\t\t", True), (val_total, False)]),
        (
            "{{NUMERO_RP}}",
            [("TABLA No. 1 ", True), (f"Registro presupuestal {num_rp} de {anio_rp}", False)],
        ),
        ("{{USO_PRESUPUESTAL}}", [("USO PRESUPUESTAL: ", True), (uso, False)]),
        (
            "{{TIPO_CUENTA}}",
            [
                (
                    f"El giro de los recursos debe realizarse a la cuenta {tipo_cuenta} "
                    f"No. {numero_cuenta} del Banco {banco}, "
                    f"a nombre de {proveedor} NIT: {nit}.",
                    False,
                )
            ],
        ),
    )

    for parrafo in documento.paragraphs:
        texto = parrafo.text
        if "{{" not in texto:
            continue
        if (
            texto.strip().startswith("NOMBRE DE LA PERSONA")
            and "{{PROVEEDOR}}" in texto
            and "{{NIT}}" in texto
        ):
            _escribir_parrafo_segmentado(
                parrafo,
                [
                    ("NOMBRE DE LA PERSONA JURIDICA O NATURAL: ", True),
                    (proveedor, False),
                    ("  NIT: ", True),
                    (nit, False),
                ],
            )
            continue
        for marca, segmentos in mapeo_segmentado:
            if marca in texto:
                _escribir_parrafo_segmentado(parrafo, segmentos)
                break

    if len(documento.tables) >= 2:
        _llenar_tabla_rp(documento.tables[1], datos)

    os.makedirs(os.path.dirname(os.path.abspath(ruta_salida)), exist_ok=True)
    documento.save(ruta_salida)
    return ResultadoFormatoPago(
        ruta=ruta_salida,
        campos_pendientes=pendientes_grf_f_089(datos),
    )


# --------------------------------------------------------------------------------------
# Ensamblador opcional de paquetes PDF SECOP II (FV_, GF_, GC_)
# --------------------------------------------------------------------------------------


def ensamblar_paquete_pdf(
    fuentes: Sequence[BinaryIO],
    ruta_salida: str,
) -> int:
    """Une una secuencia ordenada de PDF válidos en un único archivo y retorna páginas."""
    if not fuentes:
        raise ValueError("Debe seleccionar al menos un archivo PDF para ensamblar el paquete.")
    escritor = PdfWriter()
    total_paginas = 0
    for idx, flujo in enumerate(fuentes, start=1):
        lector = PdfReader(flujo)
        if not lector.pages:
            raise ValueError(f"El archivo PDF #{idx} no contiene páginas legibles.")
        for pagina in lector.pages:
            escritor.add_page(pagina)
            total_paginas += 1
    os.makedirs(os.path.dirname(os.path.abspath(ruta_salida)), exist_ok=True)
    with open(ruta_salida, "wb") as salida:
        escritor.write(salida)
    return total_paginas
