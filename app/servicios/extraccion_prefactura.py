"""Extracción determinista de prefacturas en PDF (pdfplumber + respaldo RapidOCR)."""

from __future__ import annotations

import re

from app.adaptadores.extractores import leer_documento
from app.dominio.normalizacion import a_decimal, a_fecha, colapsar_espacios, solo_digitos
from app.dominio.validacion_prefactura import NIT_SENA_BASE, DatosPrefactura
from app.puertos.extraccion import DocumentoLeido
from app.servicios.extraccion_prefactura_tablas import items_desde_tablas, items_desde_texto

_RE_CONTRATO_SECOP = re.compile(r"\b(CO1\.PCCNTR\.\d+)\b", re.IGNORECASE)
_RE_PROCESO_CGAO = re.compile(
    r"\b([A-Z]{2,6}-[A-Z]{1,5}-CGAO-\d{1,5}-\d{4})\b", re.IGNORECASE
)
_RE_NUMERO_PREFACTURA = re.compile(
    r"(?:Pre-?factura|Factura(?:\s+(?:de\s+Venta|Electr[óo]nica(?:\s+de\s+Venta)?))?|"
    r"Cuenta\s+de\s+cobro|Cotizaci[óo]n|Remisi[óo]n)"
    r"\s*(?:N[úu]mero|Nro\.?|No\.?|#)?[:\s#-]*([A-Z]{0,6}-?\d[\w-]{0,20})",
    re.IGNORECASE,
)
_RE_FECHA = re.compile(
    r"Fecha(?:\s+de\s+(?:emisi[óo]n|expedici[óo]n|documento|prefactura|factura))?"
    r"[:\s]*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{1,2}\s+de\s+[a-záéíóúñ]+\s+(?:de\s+)?\d{4})",
    re.IGNORECASE,
)
_RE_NIT_EMISOR = re.compile(
    r"(?:NIT\s*(?:del\s*)?(?:emisor|proveedor|vendedor|contratista)|"
    r"(?:Proveedor|Emisor|Contratista)[^\n]{0,40}NIT)[:\s.]*([\d.,-]{6,18})",
    re.IGNORECASE,
)
_RE_NIT_ADQUIRENTE = re.compile(
    r"(?:NIT\s*(?:del\s*)?(?:adquirente|comprador|cliente|entidad)|"
    r"(?:Cliente|Adquirente|Entidad)[^\n]{0,40}NIT)[:\s.]*([\d.,-]{6,18})",
    re.IGNORECASE,
)
_RE_NIT_CUALQUIERA = re.compile(r"\bNIT[:\s.]*([\d.,]{6,14}(?:-\d)?)\b", re.IGNORECASE)
_RE_NOMBRE_EMISOR = re.compile(
    r"(?:Raz[óo]n\s+social|Emisor|Proveedor|Contratista)[:\s]+([^\n]{3,90})",
    re.IGNORECASE,
)
_RE_SUBTOTAL = re.compile(
    r"(?:Sub\s*-?\s*total|Valor\s+antes\s+de\s+IVA|Base\s+gravable)[:\s$]*([\d.,]{2,20})",
    re.IGNORECASE,
)
_RE_IVA = re.compile(
    r"(?:Valor\s+)?IVA(?:\s*\(\d{1,2}(?:[.,]\d+)?\s*%\))?[:\s$]*([\d.,]{1,20})",
    re.IGNORECASE,
)
_RE_TOTAL = re.compile(
    r"(?:Total\s+(?:a\s+pagar|prefactura|factura|general)|Valor\s+total)[:\s$]*([\d.,]{2,20})",
    re.IGNORECASE,
)


def extraer_prefactura_desde_documento(
    documento: DocumentoLeido,
    nombre_archivo: str = "",
) -> DatosPrefactura:
    """Interpreta un ``DocumentoLeido`` como ``DatosPrefactura`` sin inventar valores."""
    texto_plano = documento.texto()
    texto_tablas = "\n".join(
        " | ".join(colapsar_espacios(c) for c in fila)
        for tabla in documento.tablas
        for fila in tabla.filas
    )
    combinado = f"{texto_plano}\n{texto_tablas}".strip()

    m_num = _RE_NUMERO_PREFACTURA.search(combinado)
    numero_prefactura = m_num.group(1).strip() if m_num else ""

    m_fecha = _RE_FECHA.search(combinado)
    fecha = a_fecha(m_fecha.group(1)) if m_fecha else None

    m_emi = _RE_NIT_EMISOR.search(combinado)
    nit_emisor = colapsar_espacios(m_emi.group(1)).replace(" ", "") if m_emi else ""

    m_adq = _RE_NIT_ADQUIRENTE.search(combinado)
    nit_adquirente = colapsar_espacios(m_adq.group(1)).replace(" ", "") if m_adq else ""
    if not nit_adquirente and NIT_SENA_BASE in solo_digitos(combinado):
        nit_adquirente = "899999034-1"

    if not nit_emisor:
        for hallado in _RE_NIT_CUALQUIERA.findall(combinado):
            limpio = colapsar_espacios(hallado).replace(" ", "")
            if solo_digitos(limpio).startswith(NIT_SENA_BASE):
                continue
            nit_emisor = limpio
            break

    m_nom = _RE_NOMBRE_EMISOR.search(combinado)
    nombre_emisor = colapsar_espacios(m_nom.group(1)).strip(" :-") if m_nom else ""

    m_contrato = _RE_CONTRATO_SECOP.search(combinado)
    if m_contrato:
        referencia_contrato = m_contrato.group(1).upper()
    else:
        m_proc = _RE_PROCESO_CGAO.search(combinado)
        referencia_contrato = m_proc.group(1).upper() if m_proc else ""

    m_sub = _RE_SUBTOTAL.search(combinado)
    subtotal = a_decimal(m_sub.group(1)) if m_sub else None

    m_iva = _RE_IVA.search(combinado)
    iva = a_decimal(m_iva.group(1)) if m_iva else None

    m_tot = _RE_TOTAL.search(combinado)
    total = a_decimal(m_tot.group(1)) if m_tot else None

    items = items_desde_tablas(documento)
    origen_lectura = "pdf_ocr" if documento.metadatos.get("ocr_aplicado") == "true" else "pdf_tablas"
    if not items:
        items = items_desde_texto(texto_plano)
        if items and origen_lectura != "pdf_ocr":
            origen_lectura = "pdf_texto"

    sin_verificar: list[str] = []
    if not numero_prefactura:
        sin_verificar.append("numero_prefactura")
    if not nit_emisor:
        sin_verificar.append("nit_emisor")
    if not nit_adquirente:
        sin_verificar.append("nit_adquirente")
    if not referencia_contrato:
        sin_verificar.append("referencia_contrato")
    if total is None:
        sin_verificar.append("total")
    if not items:
        sin_verificar.append("items")

    return DatosPrefactura(
        archivo=nombre_archivo or documento.nombre,
        numero_prefactura=numero_prefactura,
        fecha=fecha,
        nit_emisor=nit_emisor,
        nombre_emisor=nombre_emisor,
        nit_adquirente=nit_adquirente,
        referencia_contrato=referencia_contrato,
        subtotal=subtotal,
        iva=iva,
        total=total,
        items=items,
        campos_sin_verificar=tuple(sin_verificar),
        origen_lectura=origen_lectura,
    )


def extraer_prefactura_pdf(ruta_pdf: str, nombre_archivo: str) -> DatosPrefactura:
    """Lee un PDF de prefactura usando ``pdfplumber`` y respaldo OCR automático."""
    documento = leer_documento(ruta_pdf, con_tablas=True, usar_cache=False)
    if documento.error:
        raise ValueError(documento.error)
    return extraer_prefactura_desde_documento(documento, nombre_archivo=nombre_archivo)
