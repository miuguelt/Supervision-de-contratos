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
_RE_NUMERO_SIIGO = re.compile(
    r"\bN[°º]\s*:\s*([A-Z]{1,6}\s*-?\s*\d[\w-]{0,20})",
    re.IGNORECASE,
)
_RE_NUMERO_PREFACTURA = re.compile(
    r"(?:Pre-?factura|Factura(?:\s+(?:de\s+Venta|Electr[óo]nica(?:\s+de\s+Venta)?))?|"
    r"Cuenta\s+de\s+cobro|Cotizaci[óo]n|Remisi[óo]n)"
    r"\s*(?:N[úu]mero|Nro\.?|No\.?|N[°º]\.?|#)?[:\s#-]*([A-Z]{0,6}-?\d[\w-]{0,20})",
    re.IGNORECASE,
)
_RE_FECHA = re.compile(
    r"Fecha(?:\s+y\s+hora)?(?:\s+(?:de\s+)?(?:emisi[óo]n|expedici[óo]n|documento|prefactura|factura|comprobante))?"
    r"[:\s\n]*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{1,2}\s+de\s+[a-záéíóúñ]+\s+(?:de\s+)?\d{4})",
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
    r"(?:Sub\s*-?\s*total|Valor\s+antes\s+de\s+IVA|Base\s+gravable|Total\s+Bruto)[:\s$]*([\d.,]{2,20})",
    re.IGNORECASE,
)
_RE_IVA = re.compile(
    r"(?:Valor\s+)?IVA(?:\s*\(\s*\d{1,2}(?:[.,]\d+)?\s*%\s*\)|\s+\d{1,2}(?:[.,]\d+)?\s*%)?[:\s$]+([\d.,]{1,20})(?!\s*%)",
    re.IGNORECASE,
)
_RE_TOTAL = re.compile(
    r"(?:Total\s+(?:a\s+pagar|prefactura|factura|general)|Valor\s+total)[:\s$]*([\d.,]{2,20})",
    re.IGNORECASE,
)
_RE_CADENA_SIIF = re.compile(r"(#\$[^#\n]{5,180}#\$)")
_RE_CORREO_SIIF = re.compile(
    r"(siifnacion\.facturaelectronica@minhacienda\.gov\.co)",
    re.IGNORECASE,
)
_RE_CORREO_CLIENTE = re.compile(
    r"Cliente[\s\S]{0,400}?Correo[:\s]+([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})",
    re.IGNORECASE,
)
_RE_DIRECCION_CLIENTE = re.compile(
    r"Cliente[\s\S]{0,300}?Direcci[óo]n[:\s]+([^\n]{4,80})",
    re.IGNORECASE,
)
_RE_DIRECCION_SUELTA = re.compile(
    r"(?:Calle|CL|Cra\.?|Carrera)\s*57[^\n]{0,40}",
    re.IGNORECASE,
)
_RE_CORREO_SUELTO = re.compile(
    r"\bCorreo[:\s]+([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})",
    re.IGNORECASE,
)
_RE_MEDIO_PAGO = re.compile(
    r"Medio\s+de\s+pago[:\s\n]+([^\n$]{3,40})",
    re.IGNORECASE,
)


def _extraer_nombre_previo_a_nit(texto: str, nit_emisor: str) -> str:
    """Respaldo seguro: busca la razón social en la línea inmediatamente anterior al NIT emisor."""
    if not nit_emisor:
        return ""
    nit_dig = solo_digitos(nit_emisor.split("-", 1)[0])
    lineas = [colapsar_espacios(ln) for ln in texto.splitlines() if colapsar_espacios(ln)]
    for idx, linea in enumerate(lineas):
        if nit_dig and nit_dig in solo_digitos(linea) and "SENA" not in linea.upper():
            if idx > 0:
                candidata = lineas[idx - 1]
                if (
                    4 <= len(candidata) <= 100
                    and "@" not in candidata
                    and "NIT" not in candidata.upper()
                    and "SOMOS " not in candidata.upper()
                    and not re.match(r"^\d", candidata)
                ):
                    return candidata
            break
    return ""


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

    m_siigo = _RE_NUMERO_SIIGO.search(combinado)
    if m_siigo:
        numero_prefactura = colapsar_espacios(m_siigo.group(1))
    else:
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
    nombre_emisor = (
        colapsar_espacios(m_nom.group(1)).strip(" :-")
        if m_nom
        else _extraer_nombre_previo_a_nit(texto_plano, nit_emisor)
    )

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

    m_cadena_siif = _RE_CADENA_SIIF.search(combinado)
    cadena_observaciones_siif = colapsar_espacios(m_cadena_siif.group(1)) if m_cadena_siif else ""

    m_correo_siif = _RE_CORREO_SIIF.search(combinado)
    if m_correo_siif:
        correo_adquirente = m_correo_siif.group(1).lower()
    else:
        m_correo_cli = _RE_CORREO_CLIENTE.search(combinado)
        if m_correo_cli:
            correo_adquirente = m_correo_cli.group(1).lower()
        else:
            m_correo_s = _RE_CORREO_SUELTO.search(combinado)
            correo_adquirente = m_correo_s.group(1).lower() if m_correo_s else ""

    m_dir_cli = _RE_DIRECCION_CLIENTE.search(combinado)
    if m_dir_cli:
        direccion_adquirente = colapsar_espacios(m_dir_cli.group(1))
    else:
        m_dir_s = _RE_DIRECCION_SUELTA.search(combinado)
        direccion_adquirente = colapsar_espacios(m_dir_s.group(0)) if m_dir_s else ""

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

    m_medio = _RE_MEDIO_PAGO.search(combinado)
    medio_pago = colapsar_espacios(m_medio.group(1)) if m_medio else ""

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
        cadena_observaciones_siif=cadena_observaciones_siif,
        correo_adquirente=correo_adquirente,
        direccion_adquirente=direccion_adquirente,
        medio_pago=medio_pago,
    )


def extraer_prefactura_pdf(ruta_pdf: str, nombre_archivo: str) -> DatosPrefactura:
    """Lee un PDF de prefactura usando ``pdfplumber`` y respaldo OCR automático."""
    documento = leer_documento(ruta_pdf, con_tablas=True, usar_cache=False)
    if documento.error:
        raise ValueError(documento.error)
    return extraer_prefactura_desde_documento(documento, nombre_archivo=nombre_archivo)
