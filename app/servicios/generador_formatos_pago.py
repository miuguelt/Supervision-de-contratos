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
import textwrap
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
from app.dominio.completitud_pago import (
    MAX_NOTAS_GRF087,
    pendientes_gil_f_010,
    pendientes_grf_f_087,
    pendientes_grf_f_089,
)
from app.dominio.modelos import Clasificacion
from app.dominio.normalizacion import formatear_pesos
from app.dominio.tramite_pago import (
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    es_codigo_pci,
    formatear_fecha_corta_ddmmyyyy,
    total_pago_comunicacion,
)

PLANTILLA_GIL_F_010 = os.path.join("plantillas", "GIL-F-010-acta-recibo-bienes.xlsx")
PLANTILLA_GRF_F_087 = os.path.join("plantillas", "GRF-F-087-relacion-entradas-almacen.xlsx")
PLANTILLA_GRF_F_089 = os.path.join(
    "plantillas", "GRF-F-089-comunicacion-registro-obligacion.docx"
)

_FILA_INICIO_NOTAS = 24
_POR_DILIGENCIAR = "POR DILIGENCIAR"


@dataclass(frozen=True)
class ResultadoFormatoPago:
    """Resultado de generar un formato oficial de pago."""

    ruta: str
    campos_pendientes: tuple[str, ...]


# --------------------------------------------------------------------------------------
# GIL-F-010 — Acta de recibo a satisfacción de bienes (.xlsx original)
# --------------------------------------------------------------------------------------


def _o_pendiente(valor: str) -> str:
    """Texto del campo o la marca que avisa que falta. Un código PCI no vale como rubro."""
    limpio = valor.strip()
    return _POR_DILIGENCIAR if not limpio or es_codigo_pci(limpio) else limpio


def _alto_para(texto: str, letras_por_linea: int, alto_linea: float) -> float:
    """Alto en puntos para que el texto se lea completo al imprimir.

    Excel no recalcula solo el alto de las celdas combinadas; sin esto el texto sale cortado.
    """
    lineas = sum(
        max(1, len(textwrap.wrap(parrafo, letras_por_linea))) for parrafo in texto.split("\n")
    )
    return lineas * alto_linea + 4


# Letras que caben en un renglón de C a J, con la letra de la plantilla.
_LETRAS_RENGLON_GIL010 = 95

# Las casillas son cuadros de texto anclados a las columnas B, E y H de la fila 9.
_CUADROS_CLASIFICACION_GIL010: dict[Clasificacion, dict[int, str]] = {
    Clasificacion.PUBLICA: {1: "X"},
    Clasificacion.PUBLICA_CLASIFICADA: {4: "X"},
    Clasificacion.PUBLICA_RESERVADA: {7: "X"},
}


def generar_gil_f_010(
    datos: DatosActaRecibo,
    ruta_salida: str,
    ruta_plantilla: str = PLANTILLA_GIL_F_010,
    *,
    por_confirmar: tuple[str, ...] = (),
) -> ResultadoFormatoPago:
    """Genera el formato oficial GIL-F-010 v08 sin alterar su diseño ni fórmulas."""
    textos: dict[str, str] = {}
    numeros: dict[str, int | float | Decimal] = {}

    textos |= {
        "H10": _o_pendiente(datos.acta_numero),  # Renglón de «Acta N°», combinado H10:J11.
        "C12": _o_pendiente(formatear_fecha_corta_ddmmyyyy(datos.fecha)),
        "H12": _o_pendiente(datos.ciudad_municipio),
        "C14": _o_pendiente(datos.centro_costo),
        "C15": _o_pendiente(datos.codigo_centro_costo),
        "C16": _o_pendiente(datos.tipo_adquisicion),
        "H16": _o_pendiente(datos.tipo_entrega),
        "C17": _o_pendiente(datos.numero_acto_administrativo),
        "H17": _o_pendiente(formatear_fecha_corta_ddmmyyyy(datos.fecha_acto_administrativo)),
        "C18": _o_pendiente(datos.rubro_presupuestal),
        "C19": _o_pendiente(datos.proveedor),
        "C20": _o_pendiente(datos.nit_cedula),
        "C22": _o_pendiente(formatear_fecha_corta_ddmmyyyy(datos.fecha_vencimiento)),
        "C23": _o_pendiente(datos.objeto),
        "B34": _o_pendiente(datos.observaciones_fichas),
        "C40": _o_pendiente(datos.supervisor_nombre),
        "C41": _o_pendiente(datos.supervisor_identificacion),
        "C42": _o_pendiente(datos.supervisor_correo),
        "C43": _o_pendiente(datos.supervisor_cargo),
        "H43": _o_pendiente(datos.supervisor_contacto),
    }
    # C13 debe ser texto ('68') para coincidir con DATOS!A23 en el VLOOKUP de G13. Vacío se
    # deja vacío: un aviso escrito ahí rompería la fórmula.
    if datos.codigo_regional.strip():
        textos["C13"] = datos.codigo_regional.strip()
    if datos.valor_total is None:
        textos["C21"] = _POR_DILIGENCIAR
    else:
        numeros["C21"] = datos.valor_total
    for celda, clave, cantidad in (
        ("C30", "cantidad_devolutivos", datos.cantidad_devolutivos),
        ("H30", "cantidad_consumo", datos.cantidad_consumo),
    ):
        if cantidad is None:
            textos[celda] = _POR_DILIGENCIAR
        elif clave in por_confirmar:
            # El acta certifica lo recibido: una propuesta no puede pasar por cantidad real.
            textos[celda] = f"POR CONFIRMAR ({cantidad})"
        else:
            numeros[celda] = cantidad

    parchear_hoja_xlsx(
        ruta_plantilla,
        ruta_salida,
        "xl/worksheets/sheet1.xml",
        celdas_texto=textos,
        celdas_numero=numeros,
        celdas_formula_limpiar=("G13",),
        recalcular_al_abrir=True,
        dibujo_xml="xl/drawings/drawing1.xml",
        cuadros_texto=_CUADROS_CLASIFICACION_GIL010.get(datos.clasificacion),
        ajustar_texto=("C18", "C23", "B34"),
        fuente_como={"H10": "H12"},  # La plantilla trae ese renglón con letra blanca.
        combinar=("C18:J18",),
        altos_fila={
            18: _alto_para(textos["C18"], _LETRAS_RENGLON_GIL010, 13),
            23: _alto_para(textos["C23"], _LETRAS_RENGLON_GIL010, 13),
            34: _alto_para(textos["B34"], _LETRAS_RENGLON_GIL010, 13),
        },
    )
    return ResultadoFormatoPago(
        ruta=ruta_salida,
        campos_pendientes=pendientes_gil_f_010(datos, por_confirmar),
    )


# --------------------------------------------------------------------------------------
# GRF-F-087 — Relación de notas de entrada de almacén (.xlsx original)
# --------------------------------------------------------------------------------------


# Las casillas son cuadros de texto anclados a las columnas C, F e I de la fila 9.
_CUADROS_CLASIFICACION_GRF087: dict[Clasificacion, dict[int, str]] = {
    Clasificacion.PUBLICA: {2: "X"},
    Clasificacion.PUBLICA_CLASIFICADA: {5: "X"},
    Clasificacion.PUBLICA_RESERVADA: {8: "X"},
}


def generar_grf_f_087(
    datos: DatosRelacionAlmacen,
    ruta_salida: str,
    ruta_plantilla: str = PLANTILLA_GRF_F_087,
    *,
    por_confirmar: tuple[str, ...] = (),
) -> ResultadoFormatoPago:
    """Genera el formato oficial GRF-F-087 v03 conservando dibujos y fórmulas."""
    textos: dict[str, str] = {}
    numeros: dict[str, int | float | Decimal] = {}
    formulas_limpiar: list[str] = ["H16", "I57", "I59"]

    for celda, fecha in (
        ("I12", datos.fecha_diligenciamiento),
        ("H15", datos.fecha_suscripcion),
        ("H19", datos.fecha_factura),
    ):
        if fecha is None:
            textos[celda] = _POR_DILIGENCIAR
        else:
            numeros[celda] = fecha_a_serial_excel(fecha)
    textos |= {
        "D15": _o_pendiente(datos.numero_contrato),
        "D17": _o_pendiente(datos.contratista),
        "H17": _o_pendiente(datos.nit_cedula),
        "D18": _o_pendiente(datos.objeto),
        "D19": _o_pendiente(datos.numero_factura),
        "D20": _o_pendiente(datos.ordenador_gasto),
        "H20": _o_pendiente(datos.cargo_ordenador),
        "D62": _o_pendiente(datos.supervisor_nombre),
        "G62": _o_pendiente(datos.supervisor_cargo),
        "D63": _o_pendiente(datos.supervisor_cedula),
        "D64": _o_pendiente(datos.supervisor_correo),
    }
    # D16 alimenta el VLOOKUP de H16: vacío se deja vacío.
    if datos.regional_centro_ejecucion.strip():
        textos["D16"] = datos.regional_centro_ejecucion.strip()

    if not datos.notas:
        textos[f"G{_FILA_INICIO_NOTAS}"] = _POR_DILIGENCIAR
    for idx, nota in enumerate(datos.notas[:MAX_NOTAS_GRF087]):
        fila = _FILA_INICIO_NOTAS + idx
        numeros[f"B{fila}"] = nota.item if nota.item > 0 else idx + 1
        if nota.regional_centro.strip():
            textos[f"C{fila}"] = nota.regional_centro.strip()
        # E{fila} debe ser numérico (102/202/204/208) para coincidir con LISTADO PCI's!J:K.
        numeros[f"E{fila}"] = int(nota.codigo_movimiento)
        textos[f"G{fila}"] = _o_pendiente(nota.numero_nota)
        if nota.fecha is None:
            textos[f"H{fila}"] = _POR_DILIGENCIAR
        else:
            numeros[f"H{fila}"] = fecha_a_serial_excel(nota.fecha)
        numeros[f"I{fila}"] = nota.valor
        formulas_limpiar.extend((f"D{fila}", f"F{fila}"))

    if datos.observaciones.strip():
        textos["B58"] = datos.observaciones.strip()
    numeros["I58"] = datos.iva

    parchear_hoja_xlsx(
        ruta_plantilla,
        ruta_salida,
        "xl/worksheets/sheet2.xml",
        celdas_texto=textos,
        celdas_numero=numeros,
        celdas_formula_limpiar=formulas_limpiar,
        recalcular_al_abrir=True,
        dibujo_xml="xl/drawings/drawing2.xml",
        cuadros_texto=_CUADROS_CLASIFICACION_GRF087.get(datos.clasificacion),
        ajustar_texto=("D17", "D18", "D20", "H20", "B58", "D62", "G62"),
        altos_fila={
            17: _alto_para(textos["D17"], 50, 14.5),
            18: _alto_para(textos["D18"], 100, 14.5),
            20: max(_alto_para(textos["D20"], 50, 14.5), _alto_para(textos["H20"], 28, 14.5)),
            # Las observaciones ocupan dos filas combinadas: la 58 ya aporta 18 puntos.
            59: _alto_para(textos.get("B58", ""), 100, 14.5) - 18,
            62: max(_alto_para(textos["D62"], 28, 14.5), _alto_para(textos["G62"], 50, 14.5)),
        },
    )
    return ResultadoFormatoPago(
        ruta=ruta_salida,
        campos_pendientes=pendientes_grf_f_087(datos, por_confirmar),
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
            escribir_celda(celdas[0], _o_pendiente(item.dependencia))
            escribir_celda(celdas[1], _o_pendiente(item.posicion_gasto))
            escribir_celda(celdas[2], item.fuente or "POR DILIGENCIAR")
            escribir_celda(celdas[4], item.recurso or "POR DILIGENCIAR")
            escribir_celda(celdas[5], item.situacion or "CSF")
            escribir_celda(
                celdas[6],
                formatear_pesos(item.valor_pac) if item.valor_pac else _POR_DILIGENCIAR,
            )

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
    *,
    por_confirmar: tuple[str, ...] = (),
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
        campos_pendientes=pendientes_grf_f_089(datos, por_confirmar),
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
