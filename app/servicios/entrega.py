"""Servicio de archivos de evidencia, paquete ZIP y acta de verificación de entrega."""

from __future__ import annotations

import base64
import io
import json
import os
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import quote

import zxingcpp
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup
from PIL import Image, ImageOps

from app.dominio.entrega_acta import (
    GrupoActa,
    MAX_FOTOS_EN_FILA,
    LineaActa,
    ProyeccionActa,
    RecibidaResumen,
    normalizar_grupo_acta,
    proyectar_acta,
)
from app.dominio.entrega_elementos import lotes_de_adicion, resumen_entrega
from app.dominio.modelos import (
    EstadoElementoEntrega,
    EstadoRecibidaEntrega,
    EvidenciaEntrega,
    VerificacionEntrega,
)
from app.dominio.normalizacion import colapsar_espacios
from app.puertos.repositorio import AnalisisGuardado
from app.servicios.archivos_en_uso import eliminar_aunque_este_en_uso
from app.servicios.ingesta import CARPETA_ENTREGAS, Expedientes, nombre_seguro
from app.servicios.respaldos import sha256_bytes

EXTENSIONES_IMAGEN = (".jpg", ".jpeg", ".jfif", ".png", ".webp")
EXTENSIONES_EVIDENCIA = (*EXTENSIONES_IMAGEN, ".pdf")
MAX_BYTES_EVIDENCIA = 20 * 1024 * 1024  # 20 MB por archivo antes de optimizar
MAX_BYTES_FIRMA = 2 * 1024 * 1024  # 2 MB por firma táctil
LADO_MAXIMO_IMAGEN = 1600
CALIDAD_JPEG = 82
PLANTILLAS_WEB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "templates"
)
ESTATICOS_WEB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "static"
)
RUTA_CSS_REPORTE = os.path.join(ESTATICOS_WEB, "css", "modulos", "reporte_entrega.css")
_ENTORNO_PLANTILLAS = Environment(
    loader=FileSystemLoader(PLANTILLAS_WEB),
    autoescape=select_autoescape(["html", "xml"]),
    # Era el único entorno Jinja del proyecto sin esta compuerta, y alimenta un documento que
    # alguien firma: una variable olvidada tiene que romper el reporte en la primera petición
    # en vez de salir vacía en silencio dentro del acta.
    undefined=StrictUndefined,
)
_css_reporte_cache: tuple[float, Markup] | None = None
# El reporte se edita como cualquier otra hoja, pero se sirve incrustado. Se relee cuando el
# archivo cambia de fecha o tamaño, para no abrir el archivo en cada reporte.
_SELLO_CSS_REPORTE_SEG = 1.0


def css_reporte() -> Markup:
    """CSS del reporte imprimible, listo para incrustar en la plantilla.

    Devuelve ``Markup`` a propósito: el entorno escapa el HTML, y una cadena normal saldría
    con los ``>`` de los selectores convertidos en entidades, lo que rompería el diseño.
    """
    global _css_reporte_cache
    try:
        marca = os.stat(RUTA_CSS_REPORTE)
        sello = (marca.st_mtime, marca.st_size)
    except OSError:  # pragma: no cover - el archivo viaja en la imagen
        sello = (0.0, 0)
    if _css_reporte_cache is not None and _css_reporte_cache[0] == sello:
        return _css_reporte_cache[1]
    with open(RUTA_CSS_REPORTE, encoding="utf-8") as archivo:
        contenido = Markup(archivo.read())
    _css_reporte_cache = (sello, contenido)
    return contenido


def _parece_imagen_por_bytes(contenido: bytes) -> bool:
    """Detecta imágenes válidas por firma mágica cuando el navegador omite MIME y extensión."""
    if len(contenido) < 12:
        return contenido.startswith(b"\xff\xd8\xff") or contenido.startswith(b"\x89PNG\r\n\x1a\n")
    return (
        contenido.startswith(b"\xff\xd8\xff")
        or contenido.startswith(b"\x89PNG\r\n\x1a\n")
        or (contenido[:4] == b"RIFF" and contenido[8:12] == b"WEBP")
        or contenido.startswith((b"GIF87a", b"GIF89a"))
    )


def _es_heic_heif(nombre: str, tipo_mime: str, contenido: bytes) -> bool:
    """Identifica contenedores HEIC/HEIF de dispositivos móviles para dar guía clara si fallan."""
    ext = os.path.splitext(nombre.lower())[1]
    mime = tipo_mime.lower()
    if ext in {".heic", ".heif"} or mime in {"image/heic", "image/heif", "image/heic-sequence"}:
        return True
    if len(contenido) >= 12 and contenido[4:8] == b"ftyp":
        marca = contenido[8:12].lower()
        return marca in {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}
    return False


def _es_imagen(nombre: str, tipo_mime: str) -> bool:
    ext = os.path.splitext(nombre.lower())[1]
    if ext in EXTENSIONES_IMAGEN:
        return True
    return tipo_mime.lower().startswith("image/")


def _es_pdf(nombre: str, tipo_mime: str) -> bool:
    ext = os.path.splitext(nombre.lower())[1]
    return ext == ".pdf" or tipo_mime.lower() == "application/pdf"


def optimizar_evidencia(
    nombre: str, contenido: bytes, tipo_mime: str = ""
) -> tuple[bytes, str, str]:
    """Valida el archivo recibido y optimiza imágenes grandes de cámara móvil."""
    if not contenido:
        raise ValueError("El archivo de evidencia está vacío.")
    if len(contenido) > MAX_BYTES_EVIDENCIA:
        raise ValueError("El archivo supera el máximo permitido de 20 MB.")

    if _es_pdf(nombre, tipo_mime):
        if not contenido.lstrip().startswith(b"%PDF-"):
            raise ValueError("El archivo PDF no tiene un encabezado válido.")
        return contenido, ".pdf", "application/pdf"

    es_heic = _es_heic_heif(nombre, tipo_mime, contenido)
    if not (_es_imagen(nombre, tipo_mime) or _parece_imagen_por_bytes(contenido) or es_heic):
        raise ValueError("Formato no admitido. Sube una imagen (JPG, PNG, WEBP) o PDF.")

    try:
        with Image.open(io.BytesIO(contenido)) as img:
            corregida = ImageOps.exif_transpose(img)
            if corregida.mode in ("RGBA", "LA", "P"):
                fondo = Image.new("RGB", corregida.size, (255, 255, 255))
                convertida = corregida.convert("RGBA")
                fondo.paste(convertida, mask=convertida.split()[-1])
                rgb = fondo
            elif corregida.mode != "RGB":
                rgb = corregida.convert("RGB")
            else:
                rgb = corregida.copy()

            ancho, alto = rgb.size
            if max(ancho, alto) > LADO_MAXIMO_IMAGEN:
                rgb.thumbnail((LADO_MAXIMO_IMAGEN, LADO_MAXIMO_IMAGEN), Image.Resampling.LANCZOS)

            salida = io.BytesIO()
            rgb.save(salida, format="JPEG", quality=CALIDAD_JPEG, optimize=True)
            return salida.getvalue(), ".jpg", "image/jpeg"
    except Exception as error:
        if es_heic:
            raise ValueError(
                "El formato HEIC/HEIF de este dispositivo no se pudo convertir. "
                "Toma la foto con la cámara de la aplicación o súbela en JPG o PNG."
            ) from error
        raise ValueError(f"No se pudo procesar la imagen de evidencia: {error}") from error


def carpeta_entregas(expedientes: Expedientes, carpeta: str) -> str:
    """Devuelve y crea la subcarpeta ``entregas`` dentro de la carpeta del contrato."""
    ruta_base = os.path.abspath(expedientes.ruta(carpeta))
    destino = os.path.abspath(os.path.join(ruta_base, CARPETA_ENTREGAS))
    if os.path.commonpath([ruta_base, destino]) != ruta_base:
        raise ValueError("Carpeta de contrato inválida.")
    os.makedirs(destino, exist_ok=True)
    return destino


def ruta_archivo_evidencia(expedientes: Expedientes, carpeta: str, archivo: str) -> str:
    """Resuelve la ruta segura de una evidencia ya almacenada."""
    limpio = nombre_seguro(archivo)
    if not limpio or limpio != archivo:
        limpio = nombre_seguro(os.path.basename(archivo))
    raiz = carpeta_entregas(expedientes, carpeta)
    objetivo = os.path.abspath(os.path.join(raiz, limpio))
    if os.path.commonpath([raiz, objetivo]) != raiz:
        raise ValueError("Ruta de evidencia no permitida.")
    return objetivo


def guardar_archivo_evidencia(
    expedientes: Expedientes,
    carpeta: str,
    *,
    elemento_id: str,
    nombre_original: str,
    contenido: bytes,
    tipo_mime: str = "",
    ahora: datetime,
    verificador: str = "",
    via_publica: bool = False,
    nota: str = "",
    recibida_id: str = "",
) -> EvidenciaEntrega:
    """Optimiza y almacena en disco una foto o soporte de entrega."""
    datos_finales, ext, mime_final = optimizar_evidencia(nombre_original, contenido, tipo_mime)
    evidencia_id = uuid.uuid4().hex[:12]
    prefijo = nombre_seguro(elemento_id)[:24] or "elem"
    nombre_archivo = nombre_seguro(f"{prefijo}_{evidencia_id}{ext}")
    ruta_destino = ruta_archivo_evidencia(expedientes, carpeta, nombre_archivo)
    with open(ruta_destino, "wb") as archivo:
        archivo.write(datos_finales)

    return EvidenciaEntrega(
        identificador=evidencia_id,
        archivo=nombre_archivo,
        nombre_original=nombre_seguro(nombre_original),
        tipo_mime=mime_final,
        tamano_bytes=len(datos_finales),
        sha256=sha256_bytes(datos_finales),
        subido_en=ahora,
        subido_por=colapsar_espacios(verificador),
        via_publica=via_publica,
        nota=nota.strip(),
        recibida_id=recibida_id.strip(),
    )


def generar_qr_svg(url: str) -> str:
    """Genera un código QR en SVG sin dependencias externas ni internet."""
    limpia = url.strip()
    if not limpia:
        raise ValueError("La dirección del enlace público es obligatoria para generar el código QR.")
    codigo = zxingcpp.create_barcode(limpia, zxingcpp.BarcodeFormat.QRCode)
    return codigo.to_svg(scale=6)


def guardar_firma_data_url(
    expedientes: Expedientes,
    carpeta: str,
    *,
    recibida_id: str,
    rol: str,
    data_url: str,
) -> str:
    """Decodifica una firma trazada en pantalla (PNG base64) y la guarda en ``entregas``."""
    prefijo_esperado = "data:image/png;base64,"
    bruto = (data_url or "").strip()
    if not bruto.startswith(prefijo_esperado):
        raise ValueError("La firma debe enviarse en formato PNG codificado en base64.")
    carga = bruto[len(prefijo_esperado) :]
    try:
        crudo = base64.b64decode(carga, validate=True)
    except Exception as error:
        raise ValueError("No se pudo decodificar la firma enviada.") from error
    if not crudo or len(crudo) > MAX_BYTES_FIRMA:
        raise ValueError("El tamaño de la firma no es válido.")

    try:
        with Image.open(io.BytesIO(crudo)) as img:
            rgba = img.convert("RGBA")
            fondo = Image.new("RGB", rgba.size, (255, 255, 255))
            fondo.paste(rgba, mask=rgba.split()[-1])
            fondo.thumbnail((900, 360), Image.Resampling.LANCZOS)
            salida = io.BytesIO()
            fondo.save(salida, format="PNG", optimize=True)
            datos_png = salida.getvalue()
    except Exception as error:
        raise ValueError(f"La imagen de firma no es válida: {error}") from error

    prefijo = nombre_seguro(recibida_id)[:18] or "rec"
    rol_limpio = nombre_seguro(rol)[:14] or "firma"
    nombre_archivo = nombre_seguro(f"firma_{prefijo}_{rol_limpio}_{uuid.uuid4().hex[:8]}.png")
    ruta_destino = ruta_archivo_evidencia(expedientes, carpeta, nombre_archivo)
    with open(ruta_destino, "wb") as archivo:
        archivo.write(datos_png)
    return nombre_archivo


def eliminar_archivo_evidencia(
    expedientes: Expedientes, carpeta: str, archivo: str
) -> None:
    """Elimina del disco el archivo de una evidencia si existe."""
    if not archivo:
        return
    ruta = ruta_archivo_evidencia(expedientes, carpeta, archivo)
    if os.path.isfile(ruta):
        eliminar_aunque_este_en_uso(ruta)


ZONA_COLOMBIA = timezone(timedelta(hours=-5))
"""Los instantes se guardan en UTC y el acta se lee en Colombia.

Sin convertir, una constancia de una entrega de las 14:40 salía impresa a las 19:40.
"""

LONGITUD_HUELLA_VISIBLE = 16
"""Caracteres de la huella SHA-256 que se muestran a una persona.

El reporte mostraba doce y el acta dieciséis, de modo que la misma evidencia tenía dos
huellas según el documento. La huella completa de 64 caracteres vive en el manifiesto del ZIP.
"""


def _texto_fecha_hora(valor: datetime | None, *, vacio: str = "Sin fecha") -> str:
    """Escribe un instante en hora de Colombia, como ``dd/mm/aaaa hh:mm``."""
    if valor is None:
        return vacio
    if valor.tzinfo is None:
        # Los respaldos antiguos guardaron instantes sin zona; eran UTC por construcción.
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(ZONA_COLOMBIA).strftime("%d/%m/%Y %H:%M")


def _texto_fecha_corta(valor: datetime | None, *, vacio: str = "") -> str:
    """Escribe solo el día de un instante, en hora de Colombia."""
    texto = _texto_fecha_hora(valor, vacio="")
    return texto.split(" ")[0] if texto else vacio


def _texto_canal(via_publica: bool) -> str:
    """Nombra el canal por el que entró un dato, para la trazabilidad del acta."""
    return "enlace público" if via_publica else "aplicación"


def _huella_visible(sha256: str) -> str:
    """Prefijo verificable de la huella de una evidencia, o aviso si no la tiene."""
    if not sha256:
        return "sin huella"
    return sha256[:LONGITUD_HUELLA_VISIBLE]


def _etiqueta_estado(estado: EstadoElementoEntrega) -> str:
    if estado is EstadoElementoEntrega.RECIBIDO:
        return "Recibido"
    if estado is EstadoElementoEntrega.PARCIAL:
        return "Parcial"
    return "Pendiente"


MARCAS_ESTADO_ELEMENTO = {
    "recibido": "●",
    "parcial": "◐",
    "pendiente": "○",
}
"""Refuerzo no cromático del estado para el acta impresa.

Chrome imprime sin gráficos de fondo por omisión y las tres insignias salían como el mismo
texto gris. Con la marca, el estado se distingue sin depender del color ni de una casilla del
diálogo de impresión.
"""


def _marca_estado(estado: EstadoElementoEntrega) -> str:
    """Marca que acompaña a la insignia de estado cuando el color no se imprime."""
    return MARCAS_ESTADO_ELEMENTO.get(estado.value, "○")


def _etiqueta_estado_recibida(estado: EstadoRecibidaEntrega) -> str:
    if estado is EstadoRecibidaEntrega.FINALIZADA:
        return "Finalizada"
    if estado is EstadoRecibidaEntrega.ANULADA:
        return "Anulada"
    return "En curso"


def _texto_decimal(valor: Decimal | None) -> str:
    if valor is None:
        return "—"
    normalizado = valor.normalize()
    texto = format(normalizado, "f")
    if "." in texto:
        texto = texto.rstrip("0").rstrip(".")
    return texto.replace(".", ",")



def _metadatos_contrato_reporte(analisis: AnalisisGuardado) -> tuple[str, str, str]:
    contrato = (
        analisis.informe.numero_contrato.valor.strip()
        or analisis.expediente.numero_contrato.strip()
        or analisis.numero_proceso
        or "Sin número"
    )
    contratista = (
        analisis.informe.contratista.valor.strip()
        or analisis.expediente.adjudicatario.strip()
        or "No registrado"
    )
    supervisor = (
        analisis.expediente.supervisor.strip()
        or "Supervisor del contrato"
    )
    return contrato, contratista, supervisor



def generar_zip_evidencias(
    analisis: AnalisisGuardado, expedientes: Expedientes, carpeta: str
) -> bytes:
    """Empaqueta el manifiesto JSON, fotos/PDF y firmas en un archivo ZIP."""
    verificacion: VerificacionEntrega = analisis.verificacion_entrega
    resumen = resumen_entrega(verificacion)
    contrato = (
        analisis.informe.numero_contrato.valor.strip()
        or analisis.expediente.numero_contrato.strip()
        or analisis.numero_proceso
    )
    manifiesto = {
        "contrato": contrato,
        "numero_proceso": analisis.numero_proceso,
        "objeto": analisis.objeto,
        "resumen": resumen,
        "cerrada": verificacion.cerrada,
        "recibidas": [
            {
                "identificador": rec.identificador,
                "numero": rec.numero,
                "estado": rec.estado.value,
                "iniciada_en": rec.iniciada_en.isoformat() if rec.iniciada_en else None,
                "finalizada_en": rec.finalizada_en.isoformat() if rec.finalizada_en else None,
                "recibido_por": rec.recibido_por,
                "entregado_por": rec.entregado_por,
                "numero_remision": rec.numero_remision,
                "observacion": rec.observacion,
                "partidas": [
                    {
                        "elemento_id": p.elemento_id,
                        "cantidad": str(p.cantidad),
                        "observacion": p.observacion,
                        "registrado_por": p.registrado_por,
                        "registrado_en": p.registrado_en.isoformat() if p.registrado_en else None,
                    }
                    for p in rec.partidas
                ],
                "firma_recibe_archivo": rec.firma_recibe_archivo,
                "firma_entrega_archivo": rec.firma_entrega_archivo,
            }
            for rec in verificacion.recibidas
        ],
        "elementos": [
            {
                "numero": elem.numero,
                "descripcion": elem.descripcion,
                "unidad": elem.unidad,
                "cantidad_contratada": str(elem.cantidad_contratada),
                "cantidad_recibida": str(elem.cantidad_recibida)
                if elem.cantidad_recibida is not None
                else None,
                "estado": elem.estado.value,
                "verificado_por": elem.verificado_por,
                "verificado_en": elem.verificado_en.isoformat() if elem.verificado_en else None,
                "via_publica": elem.via_publica,
                "observacion": elem.observacion,
                "evidencias": [
                    {
                        "archivo": ev.archivo,
                        "nombre_original": ev.nombre_original,
                        "sha256": ev.sha256,
                        "subido_por": ev.subido_por,
                        "subido_en": ev.subido_en.isoformat() if ev.subido_en else None,
                        "via_publica": ev.via_publica,
                        "recibida_id": ev.recibida_id,
                    }
                    for ev in elem.evidencias
                ],
            }
            for elem in verificacion.elementos
        ],
    }

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "resumen_entrega.json",
            json.dumps(manifiesto, ensure_ascii=False, indent=2),
        )
        vistos: set[str] = set()
        for elem in verificacion.elementos:
            for ev in elem.evidencias:
                ruta = ruta_archivo_evidencia(expedientes, carpeta, ev.archivo)
                if not os.path.isfile(ruta) or ev.archivo in vistos:
                    continue
                vistos.add(ev.archivo)
                zf.write(ruta, arcname=f"evidencias/{elem.numero:02d}_{ev.archivo}")
        for rec in verificacion.recibidas:
            for archivo_firma in (rec.firma_entrega_archivo, rec.firma_recibe_archivo):
                if not archivo_firma or archivo_firma in vistos:
                    continue
                ruta_firma = ruta_archivo_evidencia(expedientes, carpeta, archivo_firma)
                if os.path.isfile(ruta_firma):
                    vistos.add(archivo_firma)
                    zf.write(ruta_firma, arcname=f"firmas/r{rec.numero:02d}_{archivo_firma}")
    return buffer.getvalue()


def _agregar_celda_firma_docx(
    celda,
    *,
    titulo: str,
    nombre: str,
    archivo_firma: str,
    expedientes: Expedientes,
    carpeta: str,
) -> None:
    p = celda.paragraphs[0]
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(4)
    if archivo_firma:
        ruta = ruta_archivo_evidencia(expedientes, carpeta, archivo_firma)
        if os.path.isfile(ruta):
            p.add_run().add_picture(ruta, width=Inches(1.65))
            p.add_run("\n")
        else:
            p.add_run("\n\n")
    else:
        p.add_run("\n\n")
    p.add_run("___________________________\n").font.size = Pt(9)
    r_nom = p.add_run(f"{nombre}\n")
    r_nom.bold = True
    r_nom.font.size = Pt(9)
    r_rol = p.add_run(titulo)
    r_rol.font.size = Pt(8)

def _agregar_campo_docx(parrafo, instruccion: str, *, tamano: int = 8) -> None:
    """Inserta un campo de Word (``PAGE``, ``NUMPAGES``) en un párrafo.

    Word resuelve el campo al abrir y al imprimir el acta, así que la numeración sale igual
    en Windows y en el contenedor. Es la razón por la que no hace falta un motor de PDF en el
    servidor solo para numerar las páginas.
    """
    corrida = parrafo.add_run()
    corrida.font.size = Pt(tamano)
    inicio = OxmlElement("w:fldChar")
    inicio.set(qn("w:fldCharType"), "begin")
    texto = OxmlElement("w:instrText")
    texto.set(qn("xml:space"), "preserve")
    texto.text = instruccion
    cierre = OxmlElement("w:fldChar")
    cierre.set(qn("w:fldCharType"), "end")
    for nodo in (inicio, texto, cierre):
        corrida._r.append(nodo)


def _agregar_pie_con_numeracion_docx(
    seccion, *, contrato: str, generado_en_texto: str
) -> None:
    """Pone en el pie el contrato, el sello de generación y «Página X de Y»."""
    parrafo = seccion.footer.paragraphs[0]
    primera = parrafo.add_run(
        f"{contrato} · Generada el {generado_en_texto} · Página "
    )
    primera.font.size = Pt(8)
    _agregar_campo_docx(parrafo, "PAGE")
    entre = parrafo.add_run(" de ")
    entre.font.size = Pt(8)
    _agregar_campo_docx(parrafo, "NUMPAGES")


def _encabezar_tabla_docx(tabla, titulos: tuple[str, ...]) -> None:
    """Escribe en negrita la fila de encabezados de una tabla del acta."""
    for indice, titulo in enumerate(titulos):
        celda = tabla.rows[0].cells[indice]
        celda.text = titulo
        for parrafo in celda.paragraphs:
            for corrida in parrafo.runs:
                corrida.bold = True
                corrida.font.size = Pt(9)


def _agregar_fila_docx(tabla, valores: tuple[str, ...]) -> None:
    """Agrega una fila de datos con el cuerpo de letra del acta."""
    celdas = tabla.add_row().cells
    for indice, valor in enumerate(valores):
        celdas[indice].text = valor
    for celda in celdas:
        for parrafo in celda.paragraphs:
            for corrida in parrafo.runs:
                corrida.font.size = Pt(9)


def _agregar_soportes_a_celda_docx(
    celda,
    *,
    fila: dict[str, object],
    expedientes: Expedientes,
    carpeta: str,
) -> None:
    """Pone hasta dos miniaturas compactas con código corto dentro de la fila en Word."""
    soportes_fila = fila["soportes_fila"]
    excedentes = int(fila["soportes_excedentes"])
    parrafo = celda.paragraphs[0]
    parrafo.paragraph_format.space_before = Pt(2)
    parrafo.paragraph_format.space_after = Pt(2)
    if not soportes_fila:
        r_vacio = parrafo.add_run("—")
        r_vacio.font.size = Pt(8)
        return

    ancho_in = Inches(1.25) if len(soportes_fila) == 1 else Inches(0.68)
    for idx, soporte in enumerate(soportes_fila):
        if idx > 0:
            parrafo.add_run(" ")
        ruta = ruta_archivo_evidencia(expedientes, carpeta, str(soporte["archivo"]))
        if soporte["es_imagen"] and os.path.isfile(ruta):
            parrafo.add_run().add_picture(ruta, width=ancho_in)
        else:
            r_pdf = parrafo.add_run(f"[PDF]")
            r_pdf.font.size = Pt(7)

    codigos = " · ".join(str(s["codigo"]) for s in soportes_fila)
    texto_pie = f"\n{codigos}" + (f" (+{excedentes})" if excedentes > 0 else "")
    r_pie = parrafo.add_run(texto_pie)
    r_pie.font.size = Pt(7)


def _ajustar_anchos_tabla_detalle_docx(tabla, anchos_in: tuple[float, ...]) -> None:
    """Fija anchos de columna en Word para que la foto no comprima la descripción."""
    tabla.autofit = False
    for indice, ancho in enumerate(anchos_in):
        tabla.columns[indice].width = Inches(ancho)
        for fila in tabla.rows:
            fila.cells[indice].width = Inches(ancho)


def generar_acta_entrega_docx(
    analisis: AnalisisGuardado,
    expedientes: Expedientes,
    carpeta: str,
    *,
    recibida_id: str | None = None,
    incluir_fotos: bool = True,
    grupo: str = "agrupado",
    generado_en: datetime,
) -> bytes:
    """Genera el acta de entrega en Word (acumulada o de una recibida específica).

    Comparte con el reporte imprimible la misma proyección (``_vista_acta``): las cantidades,
    las fechas, el canal de registro y la huella de cada evidencia se calculan una sola vez,
    así que los dos documentos del mismo contrato no pueden volver a contradecirse.
    """
    vista = _vista_acta(analisis, recibida_id=recibida_id, grupo=grupo)
    alcance_rec = vista.proyeccion.recibida_alcance
    por_recibida = alcance_rec is not None
    resumen = vista.resumen

    doc = Document()
    seccion = doc.sections[0]
    seccion.left_margin = Inches(0.65)
    seccion.right_margin = Inches(0.65)
    _agregar_pie_con_numeracion_docx(
        seccion,
        contrato=vista.contrato,
        generado_en_texto=_texto_fecha_hora(generado_en),
    )

    if por_recibida:
        if vista.grupo == GrupoActa.POR_ENTREGAR.value:
            titulo_docx = f"Acta de recibida #{alcance_rec.numero} — Elementos por entregar"
        elif vista.grupo == GrupoActa.ENTREGADOS.value:
            titulo_docx = f"Acta de recibida #{alcance_rec.numero} — Elementos entregados"
        else:
            titulo_docx = f"Acta de recibida #{alcance_rec.numero} — Verificación de entrega"
    elif vista.grupo == GrupoActa.POR_ENTREGAR.value:
        titulo_docx = "Listado de elementos por entregar"
    elif vista.grupo == GrupoActa.ENTREGADOS.value:
        titulo_docx = "Acta de verificación de entrega — Elementos entregados"
    else:
        titulo_docx = "Acta de verificación de entrega de elementos del contrato"
    doc.add_heading(titulo_docx, level=1)

    intro = doc.add_paragraph()
    intro.add_run("Entidad: ").bold = True
    intro.add_run("Centro de Gestión Agroempresarial del Oriente — SENA\n")
    intro.add_run("Contrato / Proceso: ").bold = True
    intro.add_run(f"{vista.contrato} ({vista.numero_proceso})\n")
    intro.add_run("Contratista: ").bold = True
    intro.add_run(f"{vista.contratista}\n")
    intro.add_run("Objeto: ").bold = True
    intro.add_run(f"{vista.objeto}\n")
    if vista.recibida_actual is not None:
        actual = vista.recibida_actual
        intro.add_run("Recibida: ").bold = True
        intro.add_run(
            f"#{actual['numero']} ({actual['estado_etiqueta']}) · {actual['fecha_texto']}\n"
        )
        intro.add_run("Quien recibe: ").bold = True
        intro.add_run(f"{actual['recibido_por']}\n")
        intro.add_run("Quien entrega / Remisión: ").bold = True
        intro.add_run(f"{actual['entrega_remision']}\n")
        if actual["observacion"]:
            intro.add_run("Observación de la jornada: ").bold = True
            intro.add_run(f"{actual['observacion']}\n")
    intro.add_run("Avance acumulado: ").bold = True
    intro.add_run(
        f"{resumen['recibidos']} recibidos, {resumen['parciales']} parciales, "
        f"{resumen['pendientes']} pendientes de {resumen['total']} elementos "
        f"({resumen['porcentaje']} %). Total de evidencias: {resumen['total_evidencias']}."
    )
    if vista.grupo in (GrupoActa.POR_ENTREGAR.value, GrupoActa.ENTREGADOS.value):
        intro.add_run("\nÍtems en este grupo: ").bold = True
        intro.add_run(f"{len(vista.filas)}.")

    # El alcance faltaba en el acta y sí estaba en el reporte: el mismo contrato se describía
    # con dos alcances distintos según el documento que se abriera.
    if vista.alcance:
        doc.add_heading(
            f"{vista.numeracion['alcance']}. Alcance contratado y sus adiciones", level=2
        )
        resumen_alcance = doc.add_paragraph()
        resumen_alcance.add_run(
            f"Contrato inicial: {vista.alcance['unidades_base']} unidades en "
            f"{vista.alcance['items_iniciales']} ítems. "
            f"Adiciones: +{vista.alcance['unidades_adicionadas']} unidades, "
            f"{vista.alcance['items_con_adicion']} ítems ampliados y "
            f"{vista.alcance['items_nuevos']} ítems nuevos. "
            f"Total consolidado a entregar: {vista.alcance['unidades_total']} unidades."
        )
        for lote in vista.alcance["lotes"]:
            etiqueta = lote["etiqueta"]
            if lote["en_curso"]:
                etiqueta = f"{etiqueta} (sin aplicar al informe)"
            doc.add_heading(etiqueta, level=3)
            doc.add_paragraph(
                f"{lote['total_items']} ítem(s) · {lote['unidades']} unidades aportadas "
                "al alcance del contrato."
            )
            tabla_lote = doc.add_table(rows=1, cols=4)
            tabla_lote.style = "Table Grid"
            _encabezar_tabla_docx(
                tabla_lote,
                ("Ítem del contrato", "Elemento", "Unidad", "Cantidad que aporta"),
            )
            for aporte in lote["aportes"]:
                signo = "" if aporte["es_retiro"] else "+"
                _agregar_fila_docx(
                    tabla_lote,
                    (
                        str(aporte["numero"]),
                        aporte["descripcion"],
                        aporte["unidad"],
                        f"{signo}{aporte['cantidad']}",
                    ),
                )

    if vista.historial_recibidas:
        doc.add_heading(
            f"{vista.numeracion['historial']}. Historial de recibidas", level=2
        )
        tabla_rec = doc.add_table(rows=1, cols=6)
        tabla_rec.style = "Table Grid"
        _encabezar_tabla_docx(
            tabla_rec,
            ("Recibida", "Estado", "Fecha", "Quien recibe", "Remisión / Entrega", "Ítems"),
        )
        for rec in vista.historial_recibidas:
            _agregar_fila_docx(
                tabla_rec,
                (
                    f"#{rec['numero']}",
                    str(rec["estado_etiqueta"]),
                    str(rec["fecha_texto"]),
                    str(rec["recibido_por"]),
                    str(rec["entrega_remision"]),
                    str(rec["total_partidas"]),
                ),
            )

    doc.add_heading(f"{vista.numeracion['tabla']}. Detalle de elementos verificados", level=2)
    if not vista.grupos_filas:
        doc.add_paragraph("No hay elementos para el grupo y alcance seleccionados.")
    for grupo_sec in vista.grupos_filas:
        if vista.grupo != GrupoActa.TODOS.value:
            doc.add_heading(
                f"{grupo_sec['titulo']} ({len(grupo_sec['filas'])})", level=3
            )
            if grupo_sec["descripcion"]:
                doc.add_paragraph(str(grupo_sec["descripcion"]))
        con_evidencia = incluir_fotos and bool(grupo_sec["tiene_soportes"])
        columnas = (
            ("#", "Elemento", "Total contratado")
            + (("En esta recibida",) if por_recibida else ())
            + ("Acumulado", "Pendiente", "Estado")
            + (("Evidencia",) if con_evidencia else ())
        )
        anchos = (
            (0.35, 2.45 if con_evidencia else 3.55, 0.65)
            + ((0.62,) if por_recibida else ())
            + (0.62, 0.62, 0.85)
            + ((1.65,) if con_evidencia else ())
        )
        tabla = doc.add_table(rows=1, cols=len(columnas))
        tabla.style = "Table Grid"
        _encabezar_tabla_docx(tabla, columnas)
        for fila in grupo_sec["filas"]:
            desc_con_meta = f"{fila['descripcion']}\nUnidad: {fila['unidad']}"
            if fila["detalle"] and fila["detalle"] != "—":
                desc_con_meta += f" · {fila['detalle']}"
            valores = (
                (str(fila["numero"]), desc_con_meta, str(fila["contratado"]))
                + ((str(fila["en_esta_recibida"]),) if por_recibida else ())
                + (
                    str(fila["acumulado"]),
                    str(fila["pendiente"]),
                    str(fila["estado"]),
                )
            )
            celdas = tabla.add_row().cells
            for indice, valor in enumerate(valores):
                celdas[indice].text = valor
            for celda in celdas:
                for parrafo in celda.paragraphs:
                    for corrida in parrafo.runs:
                        corrida.font.size = Pt(8.5)
            if con_evidencia:
                _agregar_soportes_a_celda_docx(
                    celdas[-1],
                    fila=fila,
                    expedientes=expedientes,
                    carpeta=carpeta,
                )
        _ajustar_anchos_tabla_detalle_docx(tabla, anchos)

    if incluir_fotos:
        doc.add_heading(
            f"{vista.numeracion['fotos']}. Anexo de soportes y trazabilidad", level=2
        )
        if not vista.indice_soportes:
            doc.add_paragraph("No se adjuntaron evidencias fotográficas o documentales.")
        else:
            if vista.bloques_excedentes:
                doc.add_paragraph(
                    "Fotos adicionales que superan las miniaturas mostradas en la tabla:"
                )
                for bloque in vista.bloques_excedentes:
                    doc.add_heading(
                        f"Elemento {bloque['numero']}: {bloque['descripcion']}", level=3
                    )
                    for foto in bloque["fotos"]:
                        parrafo = doc.add_paragraph()
                        parrafo.add_run(f"{foto['codigo']} · ").bold = True
                        parrafo.add_run(
                            f"Archivo: {foto['nombre']} · "
                            f"Registrado por: {foto['autor']} ({foto['canal']}) el {foto['fecha']} · "
                            f"{foto['etiqueta_recibida']} · "
                            f"Huella SHA-256: {foto['huella']}..."
                        )
                        if foto["nota"]:
                            parrafo.add_run(f"\nNota: {foto['nota']}")
                        ruta = ruta_archivo_evidencia(
                            expedientes, carpeta, str(foto["archivo"])
                        )
                        if foto["es_imagen"] and os.path.isfile(ruta):
                            doc.add_paragraph().add_run().add_picture(ruta, width=Inches(2.8))

            doc.add_heading("Índice y trazabilidad de soportes", level=3)
            tabla_sop = doc.add_table(rows=1, cols=6)
            tabla_sop.style = "Table Grid"
            _encabezar_tabla_docx(
                tabla_sop,
                ("Código", "Elemento", "Registró", "Fecha", "Recibida", "Huella SHA-256 / Nota"),
            )
            for sop in vista.indice_soportes:
                huella_y_nota = str(sop["huella"])
                if sop["nota"]:
                    huella_y_nota += f" · {sop['nota']}"
                _agregar_fila_docx(
                    tabla_sop,
                    (
                        str(sop["codigo"]),
                        f"#{sop['elemento_numero']} {sop['elemento_descripcion']}",
                        f"{sop['autor']} ({sop['canal']})",
                        str(sop["fecha"]),
                        str(sop["etiqueta_recibida"]),
                        huella_y_nota,
                    ),
                )

    if vista.mostrar_firmas and (vista.historial_recibidas or por_recibida):
        doc.add_heading("Firmas de constancia", level=2)
        tabla_firmas = doc.add_table(rows=1, cols=3)
        tabla_firmas.style = "Table Grid"
        for indice, (titulo, nombre, archivo) in enumerate(
            (
                ("Quien entrega", vista.nombre_firma_entrega, vista.firma_entrega_archivo),
                ("Quien recibe en sitio", vista.nombre_firma_recibe, vista.firma_recibe_archivo),
                ("Supervisor del contrato", vista.supervisor, ""),
            )
        ):
            _agregar_celda_firma_docx(
                tabla_firmas.rows[0].cells[indice],
                titulo=titulo,
                nombre=nombre,
                archivo_firma=archivo,
                expedientes=expedientes,
                carpeta=carpeta,
            )

    salida = io.BytesIO()
    doc.save(salida)
    return salida.getvalue()


def _contexto_alcance(analisis: AnalisisGuardado) -> dict[str, object] | None:
    """Arma el cuadro de alcance: lo pactado al inicio, lo que sumó cada adición y el total.

    Devuelve ``None`` cuando el contrato no tiene adiciones, para que el reporte de un
    contrato sin modificaciones quede exactamente como estaba.
    """
    verificacion = analisis.verificacion_entrega
    lotes = lotes_de_adicion(analisis.informe, analisis.bitacora)
    con_adicion = [
        e
        for e in verificacion.elementos
        if e.cantidad_adicionada > Decimal(0) and e.cantidad_base > Decimal(0)
    ]
    nuevos_por_adicion = [e for e in verificacion.elementos if e.origen_item == "adicion"]
    if not lotes and not con_adicion and not nuevos_por_adicion:
        return None

    unidades_base = sum(
        (e.cantidad_base for e in verificacion.elementos), Decimal(0)
    )
    unidades_adicionadas = sum(
        (e.cantidad_adicionada for e in verificacion.elementos), Decimal(0)
    )
    unidades_total = sum(
        (e.cantidad_contratada for e in verificacion.elementos), Decimal(0)
    )
    items_iniciales = sum(1 for e in verificacion.elementos if e.cantidad_base > Decimal(0))
    items_nuevos = len(nuevos_por_adicion)

    lotes_ctx = []
    for lote in lotes:
        aportes_ctx = [
            {
                "numero": aporte.numero if aporte.numero > 0 else "—",
                "descripcion": aporte.descripcion,
                "unidad": aporte.unidad,
                "cantidad": _texto_decimal(aporte.cantidad),
                "es_retiro": aporte.cantidad < Decimal(0),
            }
            for aporte in lote.aportes
        ]
        lotes_ctx.append(
            {
                "secuencia": lote.secuencia,
                "etiqueta": lote.etiqueta,
                "en_curso": lote.en_curso,
                "total_items": len(aportes_ctx),
                "unidades": _texto_decimal(
                    sum((a.cantidad for a in lote.aportes), Decimal(0))
                ),
                "aportes": aportes_ctx,
            }
        )

    return {
        "unidades_base": _texto_decimal(unidades_base),
        "unidades_adicionadas": _texto_decimal(unidades_adicionadas),
        "unidades_total": _texto_decimal(unidades_total),
        "items_iniciales": items_iniciales,
        "items_nuevos": items_nuevos,
        "items_con_adicion": len(con_adicion),
        "lotes": lotes_ctx,
    }

@dataclass(frozen=True)
class VistaActa:
    """La proyección del acta ya escrita en texto, lista para el reporte y para el Word.

    Único lugar donde se decide cómo se escribe una cantidad, una fecha, un canal o una
    huella. Cada consumidor le agrega lo único que de verdad los distingue: el reporte, las
    direcciones de las evidencias; el acta, las imágenes leídas del disco.
    """

    proyeccion: ProyeccionActa
    titulo: str
    subtitulo: str
    contrato: str
    numero_proceso: str
    contratista: str
    supervisor: str
    objeto: str
    resumen: dict[str, object]
    alcance: dict[str, object] | None
    recibida_actual: dict[str, object] | None
    recibidas_disponibles: tuple[dict[str, object], ...]
    historial_recibidas: tuple[dict[str, object], ...]
    filas: tuple[dict[str, object], ...]
    grupos_filas: tuple[dict[str, object], ...]
    bloques_soportes: tuple[dict[str, object], ...]
    bloques_excedentes: tuple[dict[str, object], ...]
    indice_soportes: tuple[dict[str, object], ...]
    total_soportes: int
    grupo: str
    mostrar_firmas: bool
    nombre_firma_entrega: str
    nombre_firma_recibe: str
    firma_entrega_archivo: str
    firma_recibe_archivo: str
    numeracion: dict[str, int]


def _vista_recibida(recibida: RecibidaResumen) -> dict[str, object]:
    """Escribe una jornada de recepción para el selector, la ficha y el historial."""
    anulacion = None
    if recibida.anulacion is not None:
        anulacion = {
            "motivo": recibida.anulacion.motivo or "Sin motivo registrado",
            "por": recibida.anulacion.anulada_por or "Sin registro",
            "fecha_texto": _texto_fecha_hora(recibida.anulacion.anulada_en),
        }
    return {
        "identificador": recibida.identificador,
        "numero": recibida.numero,
        "estado_etiqueta": _etiqueta_estado_recibida(recibida.estado),
        "fecha_corta": _texto_fecha_corta(recibida.fecha),
        "fecha_texto": _texto_fecha_hora(recibida.fecha),
        "recibido_por": recibida.recibido_por or "Sin registro",
        "entrega_remision": " · ".join(
            parte for parte in (recibida.numero_remision, recibida.entregado_por) if parte
        )
        or "Sin registro",
        "observacion": recibida.observacion,
        "canal": _texto_canal(recibida.via_publica),
        "total_partidas": recibida.total_partidas,
        "total_fotos": recibida.total_soportes,
        "anulacion": anulacion,
    }


def _detalle_de_linea(linea: LineaActa, *, por_recibida: bool) -> str:
    """Concatena la trazabilidad y las notas de un elemento en una sola celda.

    El acta Word escribía el canal del registro y el reporte no, así que el mismo elemento
    tenía dos historias. Aquí se escribe una vez para los dos documentos.
    """
    partes: list[str] = []
    if not por_recibida and linea.verificado_por:
        fecha = _texto_fecha_hora(linea.verificado_en, vacio="")
        canal = _texto_canal(linea.via_publica)
        partes.append(f"{linea.verificado_por} ({canal}) {fecha}".strip())
    if linea.observacion:
        partes.append(linea.observacion)
    if linea.soportes:
        rotulo = "Soportes en esta recibida" if por_recibida else "Soportes"
        partes.append(f"{rotulo}: {len(linea.soportes)}")
    return " · ".join(partes) or "—"


def _vista_soporte(soporte, *, elemento_numero: int, elemento_descripcion: str) -> dict[str, object]:
    """Serializa un soporte con su código corto y sus metadatos verificables."""
    return {
        "codigo": soporte.codigo,
        "elemento_numero": elemento_numero,
        "elemento_descripcion": elemento_descripcion,
        "archivo": soporte.evidencia.archivo,
        "es_imagen": soporte.evidencia.tipo_mime.startswith("image/"),
        "nombre": soporte.evidencia.nombre_original or soporte.evidencia.archivo,
        "autor": soporte.evidencia.subido_por or "Sin nombre",
        "canal": _texto_canal(soporte.evidencia.via_publica),
        "fecha": _texto_fecha_hora(soporte.evidencia.subido_en),
        "huella": _huella_visible(soporte.evidencia.sha256),
        "nota": soporte.evidencia.nota,
        "etiqueta_recibida": soporte.etiqueta_recibida,
    }


def _vista_fila(linea: LineaActa, *, por_recibida: bool) -> dict[str, object]:
    """Escribe en texto la fila de un elemento del contrato."""
    soportes = tuple(
        _vista_soporte(
            soporte,
            elemento_numero=linea.numero,
            elemento_descripcion=linea.descripcion,
        )
        for soporte in linea.soportes
    )
    return {
        "numero": linea.numero,
        "descripcion": linea.descripcion,
        "unidad": linea.unidad,
        "contratado": _texto_decimal(linea.contratado),
        "base": _texto_decimal(linea.base),
        "adicionado": _texto_decimal(linea.adicionado),
        "tiene_adicion": linea.tiene_adicion,
        "solo_adicion": linea.solo_adicion,
        "aportes_texto": " · ".join(
            f"{aporte.etiqueta}: {'+' if aporte.cantidad >= Decimal(0) else ''}"
            f"{_texto_decimal(aporte.cantidad)}"
            for aporte in linea.aportes
        ),
        "en_esta_recibida": (
            _texto_decimal(linea.en_esta_recibida) if linea.en_esta_recibida is not None else "—"
        ),
        "acumulado": _texto_decimal(linea.acumulado),
        "pendiente": _texto_decimal(linea.pendiente),
        "estado": _etiqueta_estado(linea.estado),
        "estado_clave": linea.estado.value,
        "marca_estado": _marca_estado(linea.estado),
        "detalle": _detalle_de_linea(linea, por_recibida=por_recibida),
        "soportes": soportes,
        "soportes_fila": soportes[:MAX_FOTOS_EN_FILA],
        "soportes_excedentes": max(0, len(soportes) - MAX_FOTOS_EN_FILA),
    }


def _vista_soportes(proyeccion: ProyeccionActa) -> tuple[dict[str, object], ...]:
    """Agrupa los soportes por elemento, rotulando de qué jornada salió cada uno."""
    bloques = []
    for linea in proyeccion.lineas:
        if not linea.soportes:
            continue
        bloques.append(
            {
                "numero": linea.numero,
                "descripcion": linea.descripcion,
                "fotos": tuple(
                    _vista_soporte(
                        soporte,
                        elemento_numero=linea.numero,
                        elemento_descripcion=linea.descripcion,
                    )
                    for soporte in linea.soportes
                ),
            }
        )
    return tuple(bloques)


def _vista_excedentes(bloques_soportes: tuple[dict[str, object], ...]) -> tuple[dict[str, object], ...]:
    """Conserva únicamente las fotos que exceden el límite de miniaturas por fila."""
    excedentes = []
    for bloque in bloques_soportes:
        extras = bloque["fotos"][MAX_FOTOS_EN_FILA:]
        if extras:
            excedentes.append({**bloque, "fotos": extras})
    return tuple(excedentes)


def _titulo_y_subtitulo_acta(
    alcance_rec: RecibidaResumen | None, grupo: GrupoActa
) -> tuple[str, str]:
    """Determina el título y subtítulo coherentes entre HTML y Word."""
    if grupo is GrupoActa.POR_ENTREGAR:
        titulo = (
            f"Elementos por entregar — Recibida #{alcance_rec.numero}"
            if alcance_rec is not None
            else "Reporte de elementos por entregar"
        )
        subtitulo = (
            "Listado de ítems pendientes y parciales con saldo por recibir "
            "(no constituye acta de recibo)."
        )
        return titulo, subtitulo
    if grupo is GrupoActa.ENTREGADOS:
        titulo = (
            f"Elementos entregados — Recibida #{alcance_rec.numero}"
            if alcance_rec is not None
            else "Reporte de elementos entregados"
        )
        subtitulo = "Constancia de elementos recibidos por completo en el contrato."
        return titulo, subtitulo
    if alcance_rec is not None:
        return (
            f"Reporte de recibida #{alcance_rec.numero}",
            "Constancia parcial o total de elementos recibidos en jornada de entrega física.",
        )
    return (
        "Reporte acumulado de verificación de entrega",
        "Consolidado general de todas las recibidas y saldos pendientes del contrato.",
    )


def _vista_acta(
    analisis: AnalisisGuardado,
    *,
    recibida_id: str | None = None,
    grupo: GrupoActa | str | None = None,
) -> VistaActa:
    """Traduce la proyección del dominio a los textos que el acta y el reporte imprimen.

    Levanta ``RecibidaInexistente`` —que es un ``KeyError``— si el alcance no existe.
    """
    grupo_efectivo = (
        grupo if isinstance(grupo, GrupoActa) else normalizar_grupo_acta(grupo)
    )
    proyeccion = proyectar_acta(
        analisis.verificacion_entrega,
        recibida_id=recibida_id,
        grupo=grupo_efectivo,
    )
    contrato, contratista, supervisor = _metadatos_contrato_reporte(analisis)
    alcance_rec = proyeccion.recibida_alcance
    por_recibida = alcance_rec is not None

    historial = tuple(_vista_recibida(rec) for rec in proyeccion.recibidas)
    disponibles = tuple(
        vista
        for vista, rec in zip(historial, proyeccion.recibidas)
        if rec.disponible
    )

    # El alcance y el historial solo tienen sentido en el consolidado: el acta de una jornada
    # habla de esa jornada.
    alcance = _contexto_alcance(analisis) if not por_recibida else None
    mostrar_historial = not por_recibida and bool(historial)
    numero_alcance = 1
    numero_historial = numero_alcance + (1 if alcance else 0)
    numero_tabla = numero_historial + (1 if mostrar_historial else 0)

    referencia = proyeccion.firma_referencia
    filas_por_id = {
        linea.identificador: _vista_fila(linea, por_recibida=por_recibida)
        for linea in proyeccion.lineas
    }
    grupos_filas = tuple(
        {
            "clave": seccion.clave,
            "titulo": seccion.titulo,
            "descripcion": seccion.descripcion,
            "filas": tuple(filas_por_id[linea.identificador] for linea in seccion.lineas),
            "tiene_soportes": any(linea.soportes for linea in seccion.lineas),
        }
        for seccion in proyeccion.grupos
    )
    bloques_soportes = _vista_soportes(proyeccion)
    bloques_excedentes = _vista_excedentes(bloques_soportes)
    indice_soportes = tuple(
        foto for bloque in bloques_soportes for foto in bloque["fotos"]
    )
    titulo, subtitulo = _titulo_y_subtitulo_acta(alcance_rec, grupo_efectivo)

    return VistaActa(
        proyeccion=proyeccion,
        titulo=titulo,
        subtitulo=subtitulo,
        contrato=contrato,
        numero_proceso=analisis.numero_proceso or "Sin proceso",
        contratista=contratista,
        supervisor=supervisor,
        objeto=analisis.objeto or "No registrado",
        resumen=proyeccion.resumen,
        alcance=alcance,
        recibida_actual=_vista_recibida(alcance_rec) if alcance_rec is not None else None,
        recibidas_disponibles=disponibles,
        historial_recibidas=historial if mostrar_historial else (),
        filas=tuple(filas_por_id[linea.identificador] for linea in proyeccion.lineas),
        grupos_filas=grupos_filas,
        bloques_soportes=bloques_soportes,
        bloques_excedentes=bloques_excedentes,
        indice_soportes=indice_soportes,
        total_soportes=proyeccion.total_soportes_alcance,
        grupo=grupo_efectivo.value,
        mostrar_firmas=proyeccion.mostrar_firmas,
        nombre_firma_entrega=(
            (referencia.entregado_por if referencia else "") or contratista
        ),
        nombre_firma_recibe=(
            (referencia.recibido_por if referencia else "") or "Almacén / Receptor"
        ),
        firma_entrega_archivo=referencia.firma_entrega_archivo if referencia else "",
        firma_recibe_archivo=referencia.firma_recibe_archivo if referencia else "",
        numeracion={
            "alcance": numero_alcance,
            "historial": numero_historial,
            "tabla": numero_tabla,
            "fotos": numero_tabla + 1,
        },
    )


COLUMNAS_CON_DESGLOSE = "completo"
"""Valor de ``columnas`` que agrega a la tabla el desglose del contrato y de las adiciones.

Por omisión la tabla muestra solo el total contratado: el desglose por lote ya está en la
sección de alcance y como tres columnas más volvía ilegible el detalle en papel.
"""


def _con_url_soporte(soporte: dict[str, object], base_ev: str) -> dict[str, object]:
    return {**soporte, "url": f"{base_ev}/{quote(str(soporte['archivo']))}"}


def generar_reporte_html_entrega(
    analisis: AnalisisGuardado,
    *,
    recibida_id: str | None = None,
    url_base_evidencias: str,
    url_base_reporte: str,
    url_retorno: str,
    incluir_fotos: bool = True,
    columnas: str = "esencial",
    grupo: str = "agrupado",
    generado_en: datetime,
    huella_recursos: str = "",
    commit: str = "",
) -> str:
    """Renderiza el reporte HTML limpio e imprimible (acumulado o por recibida).

    ``generado_en`` no tiene valor por omisión a propósito: el servicio no consulta el reloj y
    una ruta nueva no puede olvidarse de sellar el documento con su fecha de emisión.
    """
    vista = _vista_acta(analisis, recibida_id=recibida_id, grupo=grupo)
    base_ev = url_base_evidencias.rstrip("/")

    grupos_html = tuple(
        {
            **seccion,
            "filas": tuple(
                {
                    **fila,
                    "soportes_fila": tuple(
                        _con_url_soporte(s, base_ev) for s in fila["soportes_fila"]
                    ),
                }
                for fila in seccion["filas"]
            ),
        }
        for seccion in vista.grupos_filas
    )
    bloques_excedentes = tuple(
        {
            **bloque,
            "fotos": tuple(_con_url_soporte(foto, base_ev) for foto in bloque["fotos"]),
        }
        for bloque in vista.bloques_excedentes
    )
    indice_soportes = tuple(
        _con_url_soporte(sop, base_ev) for sop in vista.indice_soportes
    )
    codigos_en_excedentes = {
        str(foto["codigo"]) for bloque in bloques_excedentes for foto in bloque["fotos"]
    }

    plantilla = _ENTORNO_PLANTILLAS.get_template("reporte_entrega.html")
    return plantilla.render(
        css_reporte=css_reporte(),
        titulo_pagina=f"{vista.titulo} — {vista.contrato}",
        titulo_reporte=vista.titulo,
        subtitulo_reporte=vista.subtitulo,
        contrato=vista.contrato,
        numero_proceso=vista.numero_proceso,
        contratista=vista.contratista,
        objeto=vista.objeto,
        resumen=vista.resumen,
        alcance=vista.alcance,
        seccion_alcance_numero=vista.numeracion["alcance"],
        seccion_historial_numero=vista.numeracion["historial"],
        recibida_id=(
            vista.proyeccion.recibida_alcance.identificador
            if vista.proyeccion.recibida_alcance is not None
            else ""
        ),
        recibida_actual=vista.recibida_actual,
        recibidas_disponibles=vista.recibidas_disponibles,
        mostrar_historial=bool(vista.historial_recibidas),
        historial_recibidas=vista.historial_recibidas,
        seccion_tabla_numero=vista.numeracion["tabla"],
        seccion_fotos_numero=vista.numeracion["fotos"],
        filas=vista.filas,
        grupos_filas=grupos_html,
        grupo=vista.grupo,
        grupo_filtrado=vista.grupo in (GrupoActa.POR_ENTREGAR.value, GrupoActa.ENTREGADOS.value),
        total_grupo=len(vista.filas),
        mostrar_firmas=vista.mostrar_firmas,
        bloques_excedentes=bloques_excedentes,
        indice_soportes=indice_soportes,
        codigos_en_excedentes=codigos_en_excedentes,
        total_fotos_reporte=vista.total_soportes,
        incluir_fotos=incluir_fotos,
        columnas=columnas,
        mostrar_desglose=bool(vista.alcance) and columnas == COLUMNAS_CON_DESGLOSE,
        url_base_reporte=url_base_reporte,
        url_retorno=url_retorno,
        generado_en_texto=_texto_fecha_hora(generado_en),
        huella_recursos=huella_recursos,
        commit=commit or "desconocida",
        url_firma_entrega=(
            f"{base_ev}/{quote(vista.firma_entrega_archivo)}"
            if vista.firma_entrega_archivo
            else ""
        ),
        url_firma_recibe=(
            f"{base_ev}/{quote(vista.firma_recibe_archivo)}"
            if vista.firma_recibe_archivo
            else ""
        ),
        nombre_firma_entrega=vista.nombre_firma_entrega,
        nombre_firma_recibe=vista.nombre_firma_recibe,
        nombre_supervisor=vista.supervisor,
    )
