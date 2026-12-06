"""Servicio de vista previa estructurada para todos los documentos del expediente.

Convierte cualquier archivo admitido (.pdf, .png, .jpg, .jpeg, .docx, .dotx, .xlsx, .xlsm,
.xml) en una representación uniforme de páginas o hojas con su texto extraído, tablas y
metadatos de procedencia para mostrar, buscar y copiar desde la ventana emergente.
"""

from __future__ import annotations

import csv
import io
import json
import os
from typing import Any

from app.adaptadores.clasificador import (
    clasificar_por_nombre,
    codigo_formato as detectar_codigo_formato,
)
from app.adaptadores.extractores import leer_documento
from app.dominio.fuentes_documentales import CATALOGO_FUENTES, NOMBRE_ETAPA
from app.dominio.modelos import TipoDocumento
from app.servicios.cache_vista_previa import escribir_vista, leer_vista

_EXTENSIONES_VISUALES = {".pdf", ".png", ".jpg", ".jpeg"}
_EXTENSIONES_WORD = {".docx", ".dotx"}
_EXTENSIONES_EXCEL = {".xlsx", ".xlsm"}
_EXTENSIONES_TEXTO = {".csv", ".tsv", ".txt"}
_MAX_FILAS_TABLA_VISTA = 300
_MAX_CARACTERES_XML = 200_000


def _indices_metadato(crudo: str) -> set[int]:
    indices: set[int] = set()
    for parte in (crudo or "").split(","):
        limpio = parte.strip()
        if limpio.isdigit():
            indices.add(int(limpio))
    return indices


def _fuente_por_tipo(tipo: str) -> dict[str, Any] | None:
    for fuente in CATALOGO_FUENTES:
        if fuente.tipo.value == tipo:
            return {
                "tipo": fuente.tipo.value,
                "nombre": fuente.nombre,
                "etapa": fuente.etapa.value,
                "etapa_legible": NOMBRE_ETAPA[fuente.etapa],
                "expide": fuente.expide,
                "donde": fuente.donde,
                "campos": list(fuente.campos),
                "obligatorio": fuente.obligatorio_para_informe,
            }
    return None


def _leer_texto_legible(ruta: str) -> tuple[str, bool]:
    try:
        with open(ruta, "rb") as archivo:
            crudo = archivo.read(_MAX_CARACTERES_XML * 4 + 1)
    except OSError:
        return "", False
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = crudo.decode("latin-1", errors="replace")
    if len(texto) > _MAX_CARACTERES_XML:
        return texto[:_MAX_CARACTERES_XML], True
    return texto, False


def _vista_previa_texto_plano(
    ruta: str,
    nombre: str,
    ext: str,
    tamano: int,
    tipo_resuelto: str,
    codigo_formato: str | None,
) -> dict[str, Any]:
    texto, _ = _leer_texto_legible(ruta)
    tablas: list[dict[str, Any]] = []
    if ext in {".csv", ".tsv"} and texto.strip():
        delimitador = "\t" if ext == ".tsv" else ","
        if ext == ".csv" and texto.count(";") > texto.count(","):
            delimitador = ";"
        filas = [
            [celda.strip() for celda in fila]
            for fila in csv.reader(io.StringIO(texto), delimiter=delimitador)
            if any(celda.strip() for celda in fila)
        ]
        if filas:
            tablas.append(
                {
                    "filas": filas[:_MAX_FILAS_TABLA_VISTA],
                    "total_filas": len(filas),
                    "truncada": len(filas) > _MAX_FILAS_TABLA_VISTA,
                }
            )
    return {
        "nombre": nombre,
        "extension": ext,
        "tamano_bytes": tamano,
        "tipo": tipo_resuelto,
        "codigo_formato": codigo_formato,
        "modo": "texto_plano",
        "visualizable": False,
        "total_paginas": 1,
        "paginas_sin_texto": [],
        "paginas_ocr": [],
        "error": None,
        "metadatos": {},
        "fuente": _fuente_por_tipo(tipo_resuelto),
        "paginas": [
            {
                "numero": 1,
                "titulo": "Archivo tabular / texto",
                "texto": texto,
                "es_imagen": False,
                "ocr_aplicado": False,
                "tablas": tablas,
            }
        ],
        "xml_fuente": "",
        "xml_truncado": False,
    }


def _nombres_hojas(documento) -> list[str]:
    crudo = documento.metadatos.get("nombres_hojas", "")
    if not crudo:
        return []
    try:
        datos = json.loads(crudo)
    except json.JSONDecodeError:
        return []
    return [str(nombre) for nombre in datos] if isinstance(datos, list) else []


def _con_datos_de_quien_pide(
    vista: dict[str, Any],
    nombre: str,
    tamano: int,
    tipo_resuelto: str,
    codigo_formato: str | None,
) -> dict[str, Any]:
    """Completa una vista guardada con lo que depende de la petición y no del archivo.

    El tipo documental lo puede cambiar el supervisor sin tocar el archivo, y el nombre difiere
    cuando el mismo documento está cargado en dos carpetas del almacén. Lo caro —texto, tablas,
    páginas en imagen y metadatos de extracción— es lo único que se guardó.
    """
    completa = dict(vista)
    completa["nombre"] = nombre
    completa["tamano_bytes"] = tamano
    completa["tipo"] = tipo_resuelto
    completa["codigo_formato"] = codigo_formato
    completa["fuente"] = _fuente_por_tipo(tipo_resuelto)
    return completa


def generar_vista_previa(
    ruta: str,
    tipo_documento: str = "",
    codigo_formato: str | None = None,
    usar_cache: bool = True,
) -> dict[str, Any]:
    """Construye la vista previa estructurada de un archivo del expediente."""
    if not os.path.isfile(ruta):
        raise FileNotFoundError(f"No existe el archivo {os.path.basename(ruta)}.")

    nombre = os.path.basename(ruta)
    ext = os.path.splitext(nombre)[1].lower()
    tamano = os.path.getsize(ruta)
    tipo_resuelto = tipo_documento or (
        (clasificar_por_nombre(nombre) or TipoDocumento.DESCONOCIDO).value
    )
    if ext in _EXTENSIONES_TEXTO:
        return _vista_previa_texto_plano(
            ruta, nombre, ext, tamano, tipo_resuelto, codigo_formato
        )

    if usar_cache:
        guardada = leer_vista(ruta)
        if guardada is not None:
            return _con_datos_de_quien_pide(
                guardada, nombre, tamano, tipo_resuelto, codigo_formato
            )

    documento = leer_documento(ruta, con_tablas=True)
    # El código de formato se lee del documento que acabamos de abrir, y no de una segunda
    # clasificación: ``detectar_codigo_formato`` solo busca el rótulo del SENA en el texto ya
    # extraído, así que no cuesta nada y evita volver a leer el archivo entero.
    if codigo_formato is None:
        codigo_formato = detectar_codigo_formato(documento)
    visualizable = ext in _EXTENSIONES_VISUALES

    if ext in _EXTENSIONES_VISUALES:
        modo = "visual_y_texto"
    elif ext in _EXTENSIONES_WORD:
        modo = "documento_word"
    elif ext in _EXTENSIONES_EXCEL:
        modo = "hojas_calculo"
    elif ext == ".xml":
        modo = "xml_dian"
    else:
        modo = "error"

    paginas_imagen = set(documento.paginas_sin_texto) | _indices_metadato(
        documento.metadatos.get("paginas_en_imagen", "")
    )
    paginas_ocr = _indices_metadato(documento.metadatos.get("paginas_ocr", ""))
    nombres_hojas = _nombres_hojas(documento)

    tablas_por_pagina: dict[int, list[dict[str, Any]]] = {}
    for tabla in documento.tablas:
        total_filas = len(tabla.filas)
        recortadas = [list(fila) for fila in tabla.filas[:_MAX_FILAS_TABLA_VISTA]]
        tablas_por_pagina.setdefault(tabla.pagina, []).append(
            {
                "filas": recortadas,
                "total_filas": total_filas,
                "truncada": total_filas > _MAX_FILAS_TABLA_VISTA,
            }
        )

    total_paginas = documento.total_paginas
    if total_paginas == 0 and (documento.error or ext == ".xml"):
        total_paginas = 1

    paginas_salida: list[dict[str, Any]] = []
    for numero in range(1, total_paginas + 1):
        texto = (
            documento.paginas[numero - 1]
            if numero - 1 < len(documento.paginas)
            else ""
        )
        if modo == "hojas_calculo":
            titulo = (
                nombres_hojas[numero - 1]
                if numero - 1 < len(nombres_hojas)
                else f"Hoja {numero}"
            )
        elif modo == "documento_word":
            titulo = "Documento Word"
        elif modo == "xml_dian":
            titulo = "Factura electrónica DIAN (XML)"
        else:
            titulo = f"Página {numero}"

        paginas_salida.append(
            {
                "numero": numero,
                "titulo": titulo,
                "texto": texto,
                "es_imagen": numero in paginas_imagen,
                "ocr_aplicado": numero in paginas_ocr,
                "tablas": tablas_por_pagina.get(numero, []),
            }
        )

    xml_fuente = ""
    xml_truncado = False
    if ext == ".xml":
        xml_fuente, xml_truncado = _leer_texto_legible(ruta)

    vista = {
        "nombre": nombre,
        "extension": ext,
        "tamano_bytes": tamano,
        "tipo": tipo_resuelto,
        "codigo_formato": codigo_formato,
        "modo": modo,
        "visualizable": visualizable,
        "total_paginas": total_paginas,
        "paginas_sin_texto": sorted(paginas_imagen),
        "paginas_ocr": sorted(paginas_ocr),
        "error": documento.error,
        "metadatos": dict(documento.metadatos),
        "fuente": _fuente_por_tipo(tipo_resuelto),
        "paginas": paginas_salida,
        "xml_fuente": xml_fuente,
        "xml_truncado": xml_truncado,
    }
    if usar_cache:
        escribir_vista(ruta, vista)
    return vista
