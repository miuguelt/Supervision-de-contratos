"""Servicio de archivos de evidencia, paquete ZIP y acta de verificación de entrega."""

from __future__ import annotations

import base64
import io
import json
import os
import uuid
import zipfile
from datetime import datetime
from decimal import Decimal
from urllib.parse import quote

import zxingcpp
from docx import Document
from docx.shared import Inches, Pt
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageOps

from app.dominio.entrega_elementos import lotes_de_adicion, resumen_entrega
from app.dominio.modelos import (
    EstadoElementoEntrega,
    EstadoRecibidaEntrega,
    EvidenciaEntrega,
    RecibidaEntrega,
    VerificacionEntrega,
)
from app.dominio.normalizacion import colapsar_espacios
from app.puertos.repositorio import AnalisisGuardado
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
_ENTORNO_PLANTILLAS = Environment(
    loader=FileSystemLoader(PLANTILLAS_WEB),
    autoescape=select_autoescape(["html", "xml"]),
)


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
        os.remove(ruta)


def _etiqueta_estado(estado: EstadoElementoEntrega) -> str:
    if estado is EstadoElementoEntrega.RECIBIDO:
        return "Recibido"
    if estado is EstadoElementoEntrega.PARCIAL:
        return "Parcial"
    return "Pendiente"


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


def _buscar_recibida(
    verificacion: VerificacionEntrega, recibida_id: str | None
) -> RecibidaEntrega | None:
    limpio = (recibida_id or "").strip()
    if not limpio:
        return None
    for rec in verificacion.recibidas:
        if rec.identificador == limpio:
            return rec
    raise KeyError(f"No existe la recibida {limpio}.")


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


def _ultima_recibida_con_firma(verificacion: VerificacionEntrega) -> RecibidaEntrega | None:
    candidatas = [
        rec
        for rec in verificacion.recibidas
        if rec.estado is not EstadoRecibidaEntrega.ANULADA
        and (rec.firma_recibe_archivo or rec.firma_entrega_archivo)
    ]
    return candidatas[-1] if candidatas else None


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


def generar_acta_entrega_docx(
    analisis: AnalisisGuardado,
    expedientes: Expedientes,
    carpeta: str,
    *,
    recibida_id: str | None = None,
    incluir_fotos: bool = True,
) -> bytes:
    """Genera el acta de entrega en Word (acumulada o de una recibida específica)."""
    verificacion = analisis.verificacion_entrega
    resumen = resumen_entrega(verificacion)
    contrato, contratista, supervisor = _metadatos_contrato_reporte(analisis)
    recibida_obj = _buscar_recibida(verificacion, recibida_id)

    doc = Document()
    if recibida_obj is None:
        doc.add_heading("Acta de verificación de entrega de elementos del contrato", level=1)
    else:
        doc.add_heading(
            f"Acta de recibida #{recibida_obj.numero} — Verificación de entrega", level=1
        )

    intro = doc.add_paragraph()
    intro.add_run("Entidad: ").bold = True
    intro.add_run("Centro de Gestión Agroempresarial del Oriente — SENA\n")
    intro.add_run("Contrato / Proceso: ").bold = True
    intro.add_run(f"{contrato} ({analisis.numero_proceso or 'Sin proceso'})\n")
    intro.add_run("Contratista: ").bold = True
    intro.add_run(f"{contratista}\n")
    intro.add_run("Objeto: ").bold = True
    intro.add_run(f"{analisis.objeto or 'No registrado'}\n")
    if recibida_obj is not None:
        fecha_rec = (
            (recibida_obj.finalizada_en or recibida_obj.iniciada_en).strftime("%d/%m/%Y %H:%M")
            if (recibida_obj.finalizada_en or recibida_obj.iniciada_en)
            else "Sin fecha"
        )
        intro.add_run("Recibida: ").bold = True
        intro.add_run(
            f"#{recibida_obj.numero} ({_etiqueta_estado_recibida(recibida_obj.estado)}) · {fecha_rec}\n"
        )
        intro.add_run("Quien recibe: ").bold = True
        intro.add_run(f"{recibida_obj.recibido_por or 'Sin registro'}\n")
        if recibida_obj.entregado_por:
            intro.add_run("Quien entrega: ").bold = True
            intro.add_run(f"{recibida_obj.entregado_por}\n")
        if recibida_obj.numero_remision:
            intro.add_run("Remisión / Factura: ").bold = True
            intro.add_run(f"{recibida_obj.numero_remision}\n")
        if recibida_obj.observacion:
            intro.add_run("Observación de la jornada: ").bold = True
            intro.add_run(f"{recibida_obj.observacion}\n")
    intro.add_run("Avance acumulado: ").bold = True
    intro.add_run(
        f"{resumen['recibidos']} recibidos, {resumen['parciales']} parciales, "
        f"{resumen['pendientes']} pendientes de {resumen['total']} elementos "
        f"({resumen['porcentaje']} %). Total de evidencias: {resumen['total_evidencias']}."
    )

    seccion_num = 1
    if recibida_obj is None and verificacion.recibidas:
        doc.add_heading(f"{seccion_num}. Historial de recibidas", level=2)
        seccion_num += 1
        tabla_rec = doc.add_table(rows=1, cols=6)
        tabla_rec.style = "Table Grid"
        for idx, titulo in enumerate(
            ("Recibida", "Estado", "Fecha", "Quien recibe", "Remisión / Entrega", "Ítems")
        ):
            c = tabla_rec.rows[0].cells[idx]
            c.text = titulo
            for p in c.paragraphs:
                for run in p.runs:
                    run.bold = True
                    run.font.size = Pt(9)
        for rec in verificacion.recibidas:
            fila_r = tabla_rec.add_row().cells
            fecha_r = rec.finalizada_en or rec.iniciada_en
            fila_r[0].text = f"#{rec.numero}"
            fila_r[1].text = _etiqueta_estado_recibida(rec.estado)
            fila_r[2].text = fecha_r.strftime("%d/%m/%Y %H:%M") if fecha_r else "—"
            fila_r[3].text = rec.recibido_por or "—"
            fila_r[4].text = " · ".join(
                p for p in (rec.numero_remision, rec.entregado_por) if p
            ) or "—"
            fila_r[5].text = str(len(rec.partidas))
            for celda in fila_r:
                for p in celda.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(9)

    doc.add_heading(f"{seccion_num}. Detalle de elementos verificados", level=2)
    seccion_num += 1

    partidas_rec = (
        {p.elemento_id: p for p in recibida_obj.partidas} if recibida_obj is not None else {}
    )
    if recibida_obj is not None:
        encabezados = (
            "#",
            "Elemento",
            "Unidad",
            "Contratado",
            "En esta recibida",
            "Acumulado",
            "Pendiente",
            "Verificación y notas",
        )
    else:
        encabezados = (
            "#",
            "Elemento",
            "Unidad",
            "Contratado",
            "Recibido",
            "Estado",
            "Verificación y notas",
        )

    tabla = doc.add_table(rows=1, cols=len(encabezados))
    tabla.style = "Table Grid"
    for idx, titulo in enumerate(encabezados):
        celda = tabla.rows[0].cells[idx]
        celda.text = titulo
        for parrafo in celda.paragraphs:
            for run in parrafo.runs:
                run.bold = True
                run.font.size = Pt(9)

    for elem in verificacion.elementos:
        if recibida_obj is not None:
            tiene_foto_rec = any(ev.recibida_id == recibida_obj.identificador for ev in elem.evidencias)
            if elem.identificador not in partidas_rec and not tiene_foto_rec:
                continue

        fila = tabla.add_row().cells
        fila[0].text = str(elem.numero)
        fila[1].text = elem.descripcion
        fila[2].text = elem.unidad or "UND"
        fila[3].text = _texto_decimal(elem.cantidad_contratada)

        acum = elem.cantidad_recibida or Decimal(0)
        pendiente = max(Decimal(0), elem.cantidad_contratada - acum)
        if recibida_obj is not None:
            partida = partidas_rec.get(elem.identificador)
            fila[4].text = _texto_decimal(partida.cantidad) if partida else "0"
            fila[5].text = _texto_decimal(elem.cantidad_recibida)
            fila[6].text = _texto_decimal(pendiente)
            partes_detalle = []
            if partida and partida.observacion:
                partes_detalle.append(partida.observacion)
            elif elem.observacion:
                partes_detalle.append(elem.observacion)
            evs_rec = [ev for ev in elem.evidencias if ev.recibida_id == recibida_obj.identificador]
            if evs_rec:
                partes_detalle.append(f"Fotos en esta recibida: {len(evs_rec)}")
            fila[7].text = " · ".join(partes_detalle) or "—"
        else:
            fila[4].text = _texto_decimal(elem.cantidad_recibida)
            fila[5].text = _etiqueta_estado(elem.estado)
            partes_detalle = []
            if elem.verificado_por:
                canal = "enlace público" if elem.via_publica else "supervisor"
                fecha_txt = elem.verificado_en.strftime("%d/%m/%Y %H:%M") if elem.verificado_en else ""
                partes_detalle.append(f"{elem.verificado_por} ({canal}) {fecha_txt}".strip())
            if elem.observacion:
                partes_detalle.append(elem.observacion)
            if elem.evidencias:
                partes_detalle.append(f"Evidencias: {len(elem.evidencias)}")
            fila[6].text = " · ".join(partes_detalle) or "—"

        for celda in fila:
            for parrafo in celda.paragraphs:
                for run in parrafo.runs:
                    run.font.size = Pt(9)

    if incluir_fotos:
        doc.add_heading(f"{seccion_num}. Registro fotográfico y soportes de entrega", level=2)
        elementos_con_ev: list[tuple[int, str, list[EvidenciaEntrega]]] = []
        for elem in verificacion.elementos:
            evs = [
                ev
                for ev in elem.evidencias
                if recibida_obj is None or ev.recibida_id == recibida_obj.identificador
            ]
            if evs:
                elementos_con_ev.append((elem.numero, elem.descripcion, evs))

        if not elementos_con_ev:
            doc.add_paragraph("No se adjuntaron evidencias fotográficas o documentales.")
        else:
            for num_elem, desc_elem, evs in elementos_con_ev:
                doc.add_heading(f"Elemento {num_elem}: {desc_elem}", level=3)
                for ev in evs:
                    fecha_ev = ev.subido_en.strftime("%d/%m/%Y %H:%M") if ev.subido_en else "Sin fecha"
                    autor = ev.subido_por or "Sin nombre"
                    canal = "enlace público" if ev.via_publica else "aplicación"
                    p = doc.add_paragraph()
                    p.add_run(
                        f"Archivo: {ev.nombre_original or ev.archivo} · "
                        f"Registrado por: {autor} ({canal}) el {fecha_ev} · "
                        f"Huella SHA-256: {ev.sha256[:16]}..."
                    )
                    if ev.nota:
                        p.add_run(f"\nNota: {ev.nota}")
                    ruta = ruta_archivo_evidencia(expedientes, carpeta, ev.archivo)
                    if ev.tipo_mime.startswith("image/") and os.path.isfile(ruta):
                        img_p = doc.add_paragraph()
                        img_p.add_run().add_picture(ruta, width=Inches(3.2))

    # Bloque de firmas al cierre del acta
    referencia_firma = recibida_obj or _ultima_recibida_con_firma(verificacion)
    if verificacion.recibidas or recibida_obj is not None:
        doc.add_heading("Firmas de constancia", level=2)
        tabla_firmas = doc.add_table(rows=1, cols=3)
        tabla_firmas.style = "Table Grid"
        _agregar_celda_firma_docx(
            tabla_firmas.rows[0].cells[0],
            titulo="Quien entrega",
            nombre=(
                (referencia_firma.entregado_por if referencia_firma else "")
                or contratista
            ),
            archivo_firma=referencia_firma.firma_entrega_archivo if referencia_firma else "",
            expedientes=expedientes,
            carpeta=carpeta,
        )
        _agregar_celda_firma_docx(
            tabla_firmas.rows[0].cells[1],
            titulo="Quien recibe en sitio",
            nombre=(referencia_firma.recibido_por if referencia_firma else "") or "Almacén / Receptor",
            archivo_firma=referencia_firma.firma_recibe_archivo if referencia_firma else "",
            expedientes=expedientes,
            carpeta=carpeta,
        )
        _agregar_celda_firma_docx(
            tabla_firmas.rows[0].cells[2],
            titulo="Supervisor del contrato",
            nombre=supervisor,
            archivo_firma="",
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


def generar_reporte_html_entrega(
    analisis: AnalisisGuardado,
    *,
    recibida_id: str | None = None,
    url_base_evidencias: str,
    url_base_reporte: str,
    incluir_fotos: bool = True,
) -> str:
    """Renderiza el reporte HTML limpio e imprimible (acumulado o por recibida)."""
    verificacion = analisis.verificacion_entrega
    resumen = resumen_entrega(verificacion)
    contrato, contratista, supervisor = _metadatos_contrato_reporte(analisis)
    recibida_obj = _buscar_recibida(verificacion, recibida_id)
    base_ev = url_base_evidencias.rstrip("/")

    recibidas_disponibles = []
    historial_recibidas = []
    for rec in verificacion.recibidas:
        fecha_r = rec.finalizada_en or rec.iniciada_en
        fecha_corta = fecha_r.strftime("%d/%m/%Y") if fecha_r else ""
        fecha_texto = fecha_r.strftime("%d/%m/%Y %H:%M") if fecha_r else "Sin fecha"
        fotos_rec = sum(
            1
            for e in verificacion.elementos
            for ev in e.evidencias
            if ev.recibida_id == rec.identificador
        )
        entrega_rem = " · ".join(
            p for p in (rec.numero_remision, rec.entregado_por) if p
        ) or "Sin registro"
        item_rec = {
            "identificador": rec.identificador,
            "numero": rec.numero,
            "estado_etiqueta": _etiqueta_estado_recibida(rec.estado),
            "fecha_corta": fecha_corta,
            "fecha_texto": fecha_texto,
            "recibido_por": rec.recibido_por or "Sin registro",
            "entrega_remision": entrega_rem,
            "observacion": rec.observacion,
            "total_partidas": len(rec.partidas),
            "total_fotos": fotos_rec,
        }
        if rec.estado is not EstadoRecibidaEntrega.ANULADA:
            recibidas_disponibles.append(item_rec)
        historial_recibidas.append(item_rec)

    recibida_actual_ctx = None
    if recibida_obj is not None:
        fecha_r = recibida_obj.finalizada_en or recibida_obj.iniciada_en
        recibida_actual_ctx = {
            "identificador": recibida_obj.identificador,
            "numero": recibida_obj.numero,
            "estado_etiqueta": _etiqueta_estado_recibida(recibida_obj.estado),
            "fecha_texto": fecha_r.strftime("%d/%m/%Y %H:%M") if fecha_r else "Sin fecha",
            "recibido_por": recibida_obj.recibido_por or "Sin registro",
            "entrega_remision": " · ".join(
                p for p in (recibida_obj.numero_remision, recibida_obj.entregado_por) if p
            )
            or "Sin registro",
            "observacion": recibida_obj.observacion,
        }

    partidas_rec = (
        {p.elemento_id: p for p in recibida_obj.partidas} if recibida_obj is not None else {}
    )
    filas = []
    bloques_fotos = []
    total_fotos_reporte = 0

    for elem in verificacion.elementos:
        evs_elem = [
            ev
            for ev in elem.evidencias
            if recibida_obj is None or ev.recibida_id == recibida_obj.identificador
        ]
        if recibida_obj is not None and elem.identificador not in partidas_rec and not evs_elem:
            continue

        acum = elem.cantidad_recibida or Decimal(0)
        pendiente = max(Decimal(0), elem.cantidad_contratada - acum)
        partida = partidas_rec.get(elem.identificador)

        detalles = []
        if recibida_obj is not None:
            if partida and partida.observacion:
                detalles.append(partida.observacion)
            elif elem.observacion:
                detalles.append(elem.observacion)
        else:
            if elem.verificado_por:
                fecha_txt = elem.verificado_en.strftime("%d/%m/%Y %H:%M") if elem.verificado_en else ""
                detalles.append(f"{elem.verificado_por} {fecha_txt}".strip())
            if elem.observacion:
                detalles.append(elem.observacion)
        if evs_elem:
            detalles.append(f"Fotos: {len(evs_elem)}")

        aportes_texto = " · ".join(
            f"{aporte.etiqueta}: {'+' if aporte.cantidad >= Decimal(0) else ''}"
            f"{_texto_decimal(aporte.cantidad)}"
            for aporte in elem.aportes
        )
        filas.append(
            {
                "numero": elem.numero,
                "descripcion": elem.descripcion,
                "unidad": elem.unidad or "UND",
                "contratado": _texto_decimal(elem.cantidad_contratada),
                "base": _texto_decimal(elem.cantidad_base),
                "adicionado": _texto_decimal(elem.cantidad_adicionada),
                "tiene_adicion": elem.cantidad_adicionada > Decimal(0),
                "solo_adicion": elem.origen_item == "adicion",
                "aportes_texto": aportes_texto,
                "en_esta_recibida": _texto_decimal(partida.cantidad) if partida else "0",
                "acumulado": _texto_decimal(elem.cantidad_recibida),
                "pendiente": _texto_decimal(pendiente),
                "estado": _etiqueta_estado(elem.estado),
                "estado_clave": elem.estado.value,
                "detalle": " · ".join(detalles) or "—",
            }
        )

        if evs_elem:
            fotos_ctx = []
            for ev in evs_elem:
                total_fotos_reporte += 1
                fecha_ev = ev.subido_en.strftime("%d/%m/%Y %H:%M") if ev.subido_en else "Sin fecha"
                fotos_ctx.append(
                    {
                        "url": f"{base_ev}/{quote(ev.archivo)}",
                        "es_imagen": ev.tipo_mime.startswith("image/"),
                        "nombre": ev.nombre_original or ev.archivo,
                        "autor": ev.subido_por or "Sin nombre",
                        "fecha": fecha_ev,
                        "huella": ev.sha256[:12] if ev.sha256 else "sin huella",
                        "nota": ev.nota,
                    }
                )
            bloques_fotos.append(
                {
                    "numero": elem.numero,
                    "descripcion": elem.descripcion,
                    "fotos": fotos_ctx,
                }
            )

    ref_firma = recibida_obj or _ultima_recibida_con_firma(verificacion)
    url_firma_entrega = (
        f"{base_ev}/{quote(ref_firma.firma_entrega_archivo)}"
        if ref_firma and ref_firma.firma_entrega_archivo
        else ""
    )
    url_firma_recibe = (
        f"{base_ev}/{quote(ref_firma.firma_recibe_archivo)}"
        if ref_firma and ref_firma.firma_recibe_archivo
        else ""
    )
    nombre_firma_entrega = (
        (ref_firma.entregado_por if ref_firma else "") or contratista
    )
    nombre_firma_recibe = (
        (ref_firma.recibido_por if ref_firma else "") or "Quien recibe en sitio"
    )

    alcance = _contexto_alcance(analisis) if recibida_obj is None else None
    mostrar_historial = recibida_obj is None and bool(historial_recibidas)
    seccion_alcance_numero = 1
    seccion_historial_numero = seccion_alcance_numero + (1 if alcance else 0)
    seccion_tabla_numero = seccion_historial_numero + (1 if mostrar_historial else 0)
    seccion_fotos_numero = seccion_tabla_numero + 1

    titulo_reporte = (
        f"Reporte de recibida #{recibida_obj.numero}"
        if recibida_obj is not None
        else "Reporte acumulado de verificación de entrega"
    )
    subtitulo_reporte = (
        "Constancia parcial o total de elementos recibidos en jornada de entrega física."
        if recibida_obj is not None
        else "Consolidado general de todas las recibidas y saldos pendientes del contrato."
    )

    plantilla = _ENTORNO_PLANTILLAS.get_template("reporte_entrega.html")
    return plantilla.render(
        titulo_pagina=f"{titulo_reporte} — {contrato}",
        titulo_reporte=titulo_reporte,
        subtitulo_reporte=subtitulo_reporte,
        contrato=contrato,
        numero_proceso=analisis.numero_proceso or "Sin proceso",
        contratista=contratista,
        objeto=analisis.objeto or "No registrado",
        resumen=resumen,
        alcance=alcance,
        seccion_alcance_numero=seccion_alcance_numero,
        seccion_historial_numero=seccion_historial_numero,
        recibida_id=recibida_obj.identificador if recibida_obj is not None else "",
        recibida_actual=recibida_actual_ctx,
        recibidas_disponibles=recibidas_disponibles,
        mostrar_historial=mostrar_historial,
        historial_recibidas=historial_recibidas,
        seccion_tabla_numero=seccion_tabla_numero,
        seccion_fotos_numero=seccion_fotos_numero,
        filas=filas,
        bloques_fotos=bloques_fotos,
        total_fotos_reporte=total_fotos_reporte,
        incluir_fotos=incluir_fotos,
        url_base_reporte=url_base_reporte,
        url_firma_entrega=url_firma_entrega,
        url_firma_recibe=url_firma_recibe,
        nombre_firma_entrega=nombre_firma_entrega,
        nombre_firma_recibe=nombre_firma_recibe,
        nombre_supervisor=supervisor,
    )
