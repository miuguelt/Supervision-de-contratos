"""Generación del informe de supervisión GCCON-F-031.

El informe se escribe sobre la plantilla derivada del formato real, llenando por rótulo y no
por posición: se busca la celda que dice «VALOR INICIAL DEL CONTRATO» y se escribe en la
celda vecina. Si el SENA agrega una fila al formato, el generador sigue funcionando.

Los campos sin dato quedan marcados como «POR DILIGENCIAR» y resaltados, nunca en blanco:
un informe que se firma con un campo vacío es un informe incompleto que nadie nota.
"""

from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass
from typing import Sequence

import docx
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.adaptadores.documento_docx import (
    MARCA_PENDIENTE,
    celdas_unicas,
    clonar_fila,
    clonar_parrafo,
    clonar_tabla,
    escribir_celda,
    escribir_parrafo,
    texto_o_pendiente,
)
from app.dominio.modelos import (
    AdvertenciaModificacion,
    Clasificacion,
    EstadoConsulta,
    EstadoResaltado,
    EstadoTramiteModificacion,
    Expediente,
    Garantia,
    InformeSupervision,
    Obligacion,
    RegistroFinanciero,
)
from app.dominio.modificaciones import (
    BloqueJustificacion,
    construir_bloque_justificacion,
    construir_constancia_modificacion,
)
from app.dominio.normalizacion import (
    a_decimal,
    clave_rotulo,
    formatear_fecha,
    formatear_pesos,
    formatear_porcentaje,
)

PLANTILLA_PREDETERMINADA = os.path.join(
    "plantillas", "GCCON-F-031-informe-supervision.docx"
)

# ``NO_MARCADA`` no aparece aquí a propósito: sin elección, no se marca ninguna casilla.
ETIQUETAS_CLASIFICACION: dict[Clasificacion, str] = {
    Clasificacion.PUBLICA: "PUBLICA",
    Clasificacion.PUBLICA_CLASIFICADA: "PUBLICA CLASIFICADA",
    Clasificacion.PUBLICA_RESERVADA: "PUBLICA RESERVADA",
}

NOTA_SIGA = (
    "**Nota: Este informe debe ser presentado tres (3) días antes de finalizar el contrato "
    "al supervisor de contrato, de acuerdo con el artículo 2.2.4.6.28 numeral 6 y Parágrafo "
    "del Decreto 1072/2015."
)


@dataclass
class ResultadoGeneracion:
    """Resultado de generar el informe."""

    ruta: str
    campos_pendientes: tuple[str, ...]


def generar_informe(
    informe: InformeSupervision,
    ruta_salida: str,
    ruta_plantilla: str = PLANTILLA_PREDETERMINADA,
    advertencias: Sequence[AdvertenciaModificacion] = (),
    modo_seccion_7: str = "completa",
) -> ResultadoGeneracion:
    """Escribe el informe de supervisión en formato Word sobre la plantilla del SENA.

    ``advertencias`` son las que la bitácora de la Sección 7 tiene vigentes o aceptadas con
    nota: entran como constancia al final de la justificación, para que el documento diga lo
    que el análisis encontró en lugar de callarlo. Con ``modo_seccion_7="final"``, la
    Sección 7 imprime una constancia histórica breve sin la tabla de solicitud de adición.
    """
    documento = docx.Document(ruta_plantilla)

    _marcar_clasificacion(documento, informe.clasificacion)
    _llenar_tablas(documento, informe)
    _reemplazar_marcas(documento, informe, advertencias, modo_seccion_7=modo_seccion_7)

    os.makedirs(os.path.dirname(os.path.abspath(ruta_salida)), exist_ok=True)
    documento.save(ruta_salida)
    return ResultadoGeneracion(ruta=ruta_salida, campos_pendientes=informe.pendientes())


# --------------------------------------------------------------------------------------
# Clasificación de la información
# --------------------------------------------------------------------------------------


def _marcar_clasificacion(documento, clasificacion: Clasificacion) -> None:
    objetivo = ETIQUETAS_CLASIFICACION.get(clasificacion, "")
    for tabla in documento.tables:
        for fila in tabla.rows:
            celdas = celdas_unicas(fila)
            claves = [clave_rotulo(c.text) for c in celdas]
            if "PUBLICA" not in claves:
                continue
            for indice, clave in enumerate(claves):
                if indice + 1 >= len(celdas):
                    continue
                if clave in ETIQUETAS_CLASIFICACION.values():
                    escribir_celda(celdas[indice + 1], "X" if clave == objetivo else "")


# --------------------------------------------------------------------------------------
# Tablas
# --------------------------------------------------------------------------------------


COLOR_POR_RESALTADO: dict[EstadoResaltado, WD_COLOR_INDEX | None] = {
    EstadoResaltado.NINGUNO: None,
    EstadoResaltado.POR_CONFIRMAR: WD_COLOR_INDEX.YELLOW,
    EstadoResaltado.ELIMINAR_EJEMPLO: WD_COLOR_INDEX.TURQUOISE,
}


def _color(estado: EstadoResaltado) -> WD_COLOR_INDEX | None:
    return COLOR_POR_RESALTADO.get(estado)


def _llenar_tablas(documento, informe: InformeSupervision) -> None:
    for tabla in list(documento.tables):
        clase = _clasificar_tabla(tabla)
        if clase == "aspectos":
            _llenar_aspectos_generales(tabla, informe)
        elif clase == "garantia":
            _llenar_garantias(tabla, informe)
        elif clase == "obligaciones":
            _llenar_obligaciones(tabla, informe.obligaciones)
        elif clase == "avance":
            _llenar_avance(tabla, informe.avance_financiero, informe)
        elif clase == "seguridad_social":
            _llenar_seguridad_social(tabla, informe)


def _clasificar_tabla(tabla: Table) -> str:
    claves = [
        clave_rotulo(celda.text)
        for fila in tabla.rows[:2]
        for celda in celdas_unicas(fila)
    ]
    if "CONTRATANTE" in claves:
        return "aspectos"
    if "ASEGURADORA" in claves:
        return "garantia"
    if "OBLIGACIONES" in claves and any("ACTIVIDADES" in c for c in claves):
        return "obligaciones"
    if any("VALOR FACTURADO" in c for c in claves):
        return "avance"
    if len(tabla.rows) == 1 and len(tabla.columns) == 3:
        return "seguridad_social"
    return ""


def _llenar_aspectos_generales(tabla: Table, informe: InformeSupervision) -> None:
    campos = {clave_rotulo(rotulo): campo for rotulo, campo in informe.campos_generales().items()}
    for fila in tabla.rows:
        celdas = celdas_unicas(fila)
        if len(celdas) < 2:
            continue
        campo = campos.get(clave_rotulo(celdas[0].text))
        if campo is None:
            continue
        texto, resaltar = texto_o_pendiente(campo.valor)
        color = _color(campo.resaltado) if not resaltar else WD_COLOR_INDEX.YELLOW
        escribir_celda(celdas[1], texto, resaltar, color=color)


AVISO_SIN_VERIFICAR = "Confirmar en carátula / Detalle SECOP II"


def _aviso_de_verificacion(garantia: Garantia) -> str:
    """Qué decir de un dato de la póliza que el expediente no trae.

    La plantilla GCCON-F-031 no se modifica: el rastro de la verificación se escribe en el
    contenido que el formato ya tiene. Cuando la consulta pública respalda la póliza, la
    celda dice contra qué conjunto y en qué momento se verificó, en lugar de limitarse a
    pedir que alguien lo confirme.
    """
    consulta = garantia.verificacion
    if consulta is None or not consulta.trajo_datos() or consulta.momento is None:
        return AVISO_SIN_VERIFICAR
    cuando = consulta.momento.strftime("%d/%m/%Y")
    conjunto = f" ({consulta.dataset})" if consulta.dataset else ""
    if consulta.estado is EstadoConsulta.REZAGADO:
        return (
            f"Verificado en {consulta.fuente}{conjunto} el {cuando}, con datos rezagados: "
            "confirmar en la carátula de la póliza"
        )
    return f"Verificado en {consulta.fuente}{conjunto} el {cuando}"


def _llenar_garantias(tabla: Table, informe: InformeSupervision) -> None:
    """Llena una tabla por garantía, clonando la plantilla cuando hay más de una."""
    if not informe.garantias:
        _llenar_una_garantia(tabla, None, borrador_activo=informe.borrador_activo)
        return
    # Las copias se hacen antes de escribir: clonar una tabla ya llena arrastraría sus
    # amparos a la garantía siguiente.
    tablas = [tabla]
    ultima = tabla
    for _ in informe.garantias[1:]:
        ultima = clonar_tabla(ultima)
        tablas.append(ultima)
    for objetivo, garantia in zip(tablas, informe.garantias):
        _llenar_una_garantia(objetivo, garantia, borrador_activo=informe.borrador_activo)


ROTULOS_GARANTIA = (
    ("ASEGURADORA", "aseguradora"),
    ("NRO. DE POLIZA", "numero_poliza"),
    ("CERTIFICADO O ANEXO", "certificado"),
    ("CERTIFICADO O DE ANEXO", "certificado"),
    ("FECHA EXPEDICION", "fecha_expedicion"),
    ("FECHA APROBACION", "fecha_aprobacion"),
)


def _llenar_una_garantia(
    tabla: Table, garantia: Garantia | None, *, borrador_activo: bool = False
) -> None:
    titulo = garantia.titulo if garantia else ""
    texto_titulo, resaltar_titulo = texto_o_pendiente(titulo)
    escribir_celda(celdas_unicas(tabla.rows[0])[0], texto_titulo, resaltar_titulo)

    rotulos = dict(ROTULOS_GARANTIA)
    molde_amparo = None
    for fila in tabla.rows[1:]:
        celdas = celdas_unicas(fila)
        clave = clave_rotulo(celdas[0].text)
        if clave == "AMPARO":
            molde_amparo = fila
            continue
        atributo = rotulos.get(clave)
        if atributo is None or len(celdas) < 2:
            continue
        valor = getattr(garantia, atributo, None) if garantia else None
        if atributo.startswith("fecha"):
            bruto = formatear_fecha(valor)
        elif atributo == "certificado" and garantia is not None:
            cert_txt = str(garantia.certificado or "").strip()
            anexo_txt = str(garantia.anexo or "").strip()
            if cert_txt and anexo_txt and anexo_txt != cert_txt:
                bruto = f"{cert_txt} (Anexo {anexo_txt})"
            elif cert_txt:
                bruto = cert_txt
            elif anexo_txt:
                bruto = f"Anexo {anexo_txt}"
            else:
                bruto = ""
        else:
            bruto = str(valor or "")
        if not bruto and borrador_activo and garantia is not None:
            escribir_celda(
                celdas[1],
                _aviso_de_verificacion(garantia),
                True,
                color=WD_COLOR_INDEX.YELLOW,
            )
            continue
        texto, resaltar = texto_o_pendiente(bruto)
        escribir_celda(celdas[1], texto, resaltar)

    if molde_amparo is None:
        return
    molde = tabla.rows[-1]
    amparos = garantia.amparos if garantia else ()
    if not amparos:
        for celda in celdas_unicas(molde):
            escribir_celda(celda, MARCA_PENDIENTE, True)
        return
    for indice, amparo in enumerate(amparos):
        fila = molde if indice == 0 else clonar_fila(tabla, molde)
        celdas = celdas_unicas(fila)
        valores = (
            amparo.nombre,
            formatear_fecha(amparo.desde) or "N/A",
            formatear_fecha(amparo.hasta) or "N/A",
            formatear_pesos(amparo.valor) or "N/A",
        )
        colores = (None, None, None, _color(amparo.resaltado_valor))
        for celda, valor, color in zip(celdas, valores, colores):
            escribir_celda(celda, valor, color=color)


_RE_PREFIJO_NUMERAL = re.compile(r"^\s*(\d{1,3})\s*[\.\)]\s*")


def _textos_obligaciones_numeradas(obligaciones: tuple[Obligacion, ...]) -> tuple[str, ...]:
    """Asegura numeración continua 1..N en el Word sin alterar informes ya numerados."""
    ya_continua = True
    for indice, obligacion in enumerate(obligaciones, start=1):
        coincidencia = _RE_PREFIJO_NUMERAL.match(obligacion.texto)
        if coincidencia is None or int(coincidencia.group(1)) != indice:
            ya_continua = False
            break
    if ya_continua:
        return tuple(o.texto for o in obligaciones)

    numeradas: list[str] = []
    for indice, obligacion in enumerate(obligaciones, start=1):
        cuerpo = _RE_PREFIJO_NUMERAL.sub("", obligacion.texto.strip(), count=1).strip()
        numeradas.append(f"{indice}. {cuerpo}")
    return tuple(numeradas)


def _llenar_obligaciones(tabla: Table, obligaciones: tuple[Obligacion, ...]) -> None:
    molde = tabla.rows[-1]
    aplicables = tuple(o for o in obligaciones if o.incluida)
    if not aplicables:
        for celda in celdas_unicas(molde):
            escribir_celda(celda, MARCA_PENDIENTE, True)
        return
    textos_numerados = _textos_obligaciones_numeradas(aplicables)
    for indice, obligacion in enumerate(aplicables):
        fila = molde if indice == 0 else clonar_fila(tabla, molde)
        celdas = celdas_unicas(fila)
        act_texto, act_pend = texto_o_pendiente(obligacion.actividad)
        ev_texto, ev_pend = texto_o_pendiente(obligacion.evidencia)
        color_ob = _color(obligacion.resaltado)
        color_texto = color_ob if obligacion.resaltado is EstadoResaltado.ELIMINAR_EJEMPLO else None
        valores = (textos_numerados[indice], act_texto, ev_texto)
        resaltados = (False, act_pend, ev_pend)
        colores = (
            color_texto,
            WD_COLOR_INDEX.YELLOW if act_pend else color_ob,
            WD_COLOR_INDEX.YELLOW if ev_pend else color_ob,
        )
        for celda, valor, resaltar, color in zip(celdas, valores, resaltados, colores):
            escribir_celda(celda, valor, resaltar, color=color)
            for parrafo in celda.paragraphs:
                parrafo.alignment = WD_ALIGN_PARAGRAPH.LEFT


def _llenar_avance(
    tabla: Table,
    registros: tuple[RegistroFinanciero, ...],
    informe: InformeSupervision | None = None,
) -> None:
    molde = tabla.rows[-1]
    if not registros:
        es_solicitud_previa = (
            informe is not None
            and informe.detalle_modificacion.activa
            and informe.detalle_modificacion.estado_tramite
            is EstadoTramiteModificacion.SOLICITUD_PREVIA
        )
        for celda in celdas_unicas(molde):
            if es_solicitud_previa:
                escribir_celda(celda, "", False)
            else:
                escribir_celda(celda, MARCA_PENDIENTE, True)
        return
    for indice, registro in enumerate(registros):
        fila = molde if indice == 0 else clonar_fila(tabla, molde)
        celdas = celdas_unicas(fila)
        valores = (
            formatear_fecha(registro.fecha),
            registro.numero_factura,
            _pesos_con_espacio(registro.valor_facturado),
            _pesos_con_espacio(registro.valor_ejecutado),
            _pesos_con_espacio(registro.saldo),
            formatear_porcentaje(registro.porcentaje),
        )
        for celda, valor in zip(celdas, valores):
            texto, resaltar = texto_o_pendiente(valor)
            escribir_celda(celda, texto, resaltar)


def _pesos_con_espacio(valor) -> str:
    """Escribe el monto como lo hace el formato en la tabla de avance: ``$ 57.762.500``."""
    texto = formatear_pesos(valor)
    return texto.replace("$", "$ ", 1) if texto else ""


def _llenar_seguridad_social(tabla: Table, informe: InformeSupervision) -> None:
    molde = tabla.rows[-1]
    if not informe.seguridad_social:
        for celda in celdas_unicas(molde):
            escribir_celda(celda, MARCA_PENDIENTE, True)
        return
    for indice, aporte in enumerate(informe.seguridad_social):
        fila = molde if indice == 0 else clonar_fila(tabla, molde)
        celdas = celdas_unicas(fila)
        fecha_txt = formatear_fecha(aporte.fecha_pago)
        planilla_txt = aporte.planilla.strip()
        if planilla_txt and fecha_txt and fecha_txt not in planilla_txt:
            planilla_col = f"Planilla nro. \n\n{planilla_txt} del {fecha_txt}"
        elif planilla_txt:
            planilla_col = f"Planilla nro. \n\n{planilla_txt}"
        elif fecha_txt:
            planilla_col = f"Pago del {fecha_txt}"
        else:
            planilla_col = MARCA_PENDIENTE
        valores = (
            aporte.conceptos,
            f"Periodo reportado:\n\n{aporte.periodo}",
            planilla_col,
        )
        for celda, valor in zip(celdas, valores):
            escribir_celda(celda, valor)


# --------------------------------------------------------------------------------------
# Marcas de párrafo
# --------------------------------------------------------------------------------------


def _reemplazar_marcas(
    documento,
    informe: InformeSupervision,
    advertencias: Sequence[AdvertenciaModificacion] = (),
    *,
    modo_seccion_7: str = "completa",
) -> None:
    sencillas = {
        "{{TITULO}}": (informe.titulo, EstadoResaltado.NINGUNO),
        "{{CONTRATO}}": (f"CONTRATO NRO. {informe.numero_contrato.valor}".strip(), EstadoResaltado.NINGUNO),
        "{{MULTAS}}": (informe.multas_y_sanciones, EstadoResaltado.NINGUNO),
        "{{JUSTIFICACION}}": (informe.justificacion_modificacion, EstadoResaltado.NINGUNO),
        "{{CERTIFICACION}}": (informe.certificacion, EstadoResaltado.NINGUNO),
        "{{OBSERVACIONES}}": (informe.observaciones, informe.resaltado_observaciones),
        "{{CONSTANCIA}}": (informe.constancia_firma, informe.resaltado_constancia),
        "{{ELABORO}}": (informe.elaboro, EstadoResaltado.NINGUNO),
    }
    listas = {
        "{{SIGA}}": (informe.obligaciones_siga or (NOTA_SIGA,), informe.resaltado_siga),
        "{{ANTECEDENTES}}": (informe.antecedentes_verificados, ()),
    }
    firmas = {
        "{{FIRMA_1}}": informe.firmas[0] if informe.firmas else None,
        "{{FIRMA_2}}": informe.firmas[1] if len(informe.firmas) > 1 else None,
    }

    for parrafo in list(documento.paragraphs):
        marca = parrafo.text.strip()
        if marca == "{{JUSTIFICACION}}" and informe.detalle_modificacion.activa:
            if modo_seccion_7 == "final":
                escribir_parrafo(parrafo, construir_constancia_modificacion(informe))
            else:
                _escribir_justificacion_modificacion(
                    documento, parrafo, informe, advertencias
                )
        elif marca in sencillas:
            bruto, estado_res = sencillas[marca]
            texto, resaltar = texto_o_pendiente(bruto)
            color = WD_COLOR_INDEX.YELLOW if resaltar else _color(estado_res)
            escribir_parrafo(parrafo, texto, resaltar, color=color)
        elif marca in listas:
            lineas, estados = listas[marca]
            _escribir_lista(parrafo, lineas, estados)

    for tabla in documento.tables:
        for fila in tabla.rows:
            for celda in celdas_unicas(fila):
                marca = celda.text.strip()
                if marca not in firmas:
                    continue
                firma = firmas[marca]
                if firma is None:
                    escribir_celda(celda, f"N/A\nApoyo a la supervisión")
                else:
                    escribir_celda(celda, f"{firma.nombre}\n{firma.rol}")


def _escribir_lista(
    parrafo,
    lineas: tuple[str, ...],
    estados: tuple[EstadoResaltado, ...] = (),
) -> None:
    if not lineas:
        escribir_parrafo(parrafo, MARCA_PENDIENTE, True)
        return
    primer_color = _color(estados[0]) if estados else None
    escribir_parrafo(parrafo, lineas[0], color=primer_color)
    anterior = parrafo
    for indice, linea in enumerate(lineas[1:], start=1):
        anterior = clonar_parrafo(anterior)
        color = _color(estados[indice]) if indice < len(estados) else None
        escribir_parrafo(anterior, linea, color=color)


def _aplicar_bordes_tabla(tabla: Table) -> None:
    tbl_pr = tabla._tbl.tblPr
    bordes = OxmlElement("w:tblBorders")
    for lado in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{lado}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "7A8A99")
        bordes.append(el)
    tbl_pr.append(bordes)


def _sombrear_celda(celda, color_hex: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color_hex)
    celda._tc.get_or_add_tcPr().append(shd)


def _agregar_margen_celda(celda) -> None:
    """Da aire al texto de la tabla de la Sección 7 sin cambiar la plantilla oficial."""
    margenes = OxmlElement("w:tcMar")
    for lado in ("top", "start", "bottom", "end"):
        margen = OxmlElement(f"w:{lado}")
        margen.set(qn("w:w"), "70" if lado in ("top", "bottom") else "90")
        margen.set(qn("w:type"), "dxa")
        margenes.append(margen)
    celda._tc.get_or_add_tcPr().append(margenes)


def _clonar_despues_de_elemento(elemento_xml, molde_parrafo: Paragraph, texto: str) -> Paragraph:
    copia = copy.deepcopy(molde_parrafo._element)
    elemento_xml.addnext(copia)
    nuevo = Paragraph(copia, molde_parrafo._parent)
    color = WD_COLOR_INDEX.YELLOW if texto.startswith("ADVERTENCIA CRÍTICA") else None
    escribir_parrafo(nuevo, texto, resaltar=False, color=color)
    return nuevo


def _escribir_justificacion_modificacion(
    documento,
    parrafo: Paragraph,
    informe: InformeSupervision,
    advertencias: Sequence[AdvertenciaModificacion] = (),
) -> None:
    """Escribe la Sección 7 estructurada, insertando la tabla de 4 columnas si aplica."""
    expediente_min = Expediente(
        objeto=informe.objeto.valor,
        valor_adjudicado=a_decimal(informe.valor_inicial.valor),
    )
    bloque: BloqueJustificacion = construir_bloque_justificacion(
        expediente_min, informe, informe.detalle_modificacion, None, advertencias
    )
    if not bloque.filas_tabla:
        lineas = bloque.parrafos_previos + bloque.parrafos_posteriores
        _escribir_lista(parrafo, lineas)
        return

    # Escribir párrafos previos clonando el molde del párrafo original.
    molde = copy.deepcopy(parrafo._element)
    molde_p = Paragraph(molde, parrafo._parent)
    escribir_parrafo(parrafo, bloque.parrafos_previos[0])
    ultimo_xml = parrafo._element
    for linea in bloque.parrafos_previos[1:]:
        p_sig = _clonar_despues_de_elemento(ultimo_xml, molde_p, linea)
        ultimo_xml = p_sig._element

    # Construir tabla de 4 columnas idéntica al formato del ejemplo CO1.PCCNTR.8641245.
    encabezados = ("ITEM", "DESCRIPCIÓN DEL ELEMENTO", "UNIDAD DE MEDIDA", "CANT.")
    tabla = documento.add_table(rows=1 + len(bloque.filas_tabla), cols=4)
    _aplicar_bordes_tabla(tabla)
    tabla.autofit = False
    anchos = (Inches(0.55), Inches(4.35), Inches(1.05), Inches(0.55))
    for col_idx, ancho in enumerate(anchos):
        tabla.columns[col_idx].width = ancho

    for col_idx, titulo in enumerate(encabezados):
        celda = tabla.rows[0].cells[col_idx]
        celda.width = anchos[col_idx]
        celda.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        escribir_celda(celda, titulo)
        if celda.paragraphs and celda.paragraphs[0].runs:
            celda.paragraphs[0].runs[0].bold = True
            celda.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        _sombrear_celda(celda, "E6ECEF")
        _agregar_margen_celda(celda)

    encabezado = OxmlElement("w:tblHeader")
    encabezado.set(qn("w:val"), "true")
    tabla.rows[0]._tr.get_or_add_trPr().append(encabezado)

    for row_idx, fila_datos in enumerate(bloque.filas_tabla, start=1):
        fila = tabla.rows[row_idx]
        no_dividir = OxmlElement("w:cantSplit")
        fila._tr.get_or_add_trPr().append(no_dividir)
        for col_idx, valor in enumerate(fila_datos):
            celda = fila.cells[col_idx]
            celda.width = anchos[col_idx]
            celda.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            escribir_celda(celda, valor)
            _agregar_margen_celda(celda)
            if col_idx in (0, 2, 3) and celda.paragraphs:
                celda.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif col_idx == 1:
                for parrafo in celda.paragraphs:
                    parrafo.alignment = WD_ALIGN_PARAGRAPH.LEFT

    no_dividir_encabezado = OxmlElement("w:cantSplit")
    tabla.rows[0]._tr.get_or_add_trPr().append(no_dividir_encabezado)

    ultimo_xml.addnext(tabla._tbl)
    ultimo_xml = tabla._tbl

    for linea in bloque.parrafos_posteriores:
        p_post = _clonar_despues_de_elemento(ultimo_xml, molde_p, linea)
        ultimo_xml = p_post._element
