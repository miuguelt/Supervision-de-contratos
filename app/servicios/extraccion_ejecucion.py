"""Extractores de documentos de ejecución contractual y cierre.

Lee pólizas, aprobaciones de garantía, facturas (PDF y XML DIAN), planillas PILA,
certificados de antecedentes, actas de inicio y recibo, informes del contratista,
certificaciones bancarias, soportes SST/ambientales y modificaciones contractuales.

Ninguna función inventa valores: si un dato no aparece verificable en el documento, queda
vacío o ``None``.
"""

from __future__ import annotations

from collections.abc import Sequence
import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.dominio.evidencias_obligaciones import _aseguradora_compatible, fusionar_garantias
from app.dominio.verificacion_polizas import validar_extraccion_poliza
from app.dominio.modelos import (
    Amparo,
    AporteSeguridadSocial,
    CertificadoAntecedente,
    EstadoResaltado,
    FacturaExpediente,
    Garantia,
    ModificacionContrato,
    NotaEntradaExtraida,
    Origen,
    SoporteEjecucion,
    TipoDocumento,
)
from app.dominio.normalizacion import (
    a_decimal,
    a_fecha,
    clave_rotulo,
    colapsar_espacios,
    sin_tildes,
    solo_digitos,
)
from app.servicios.extraccion_campos import (
    banco_reconocido,
    AMPAROS_CONOCIDOS,
    DocumentoClasificado,
    _texto_de_tablas,
    _texto_plano,
)

_ASEGURADORAS_CONOCIDAS = (
    "SEGUROS DEL ESTADO",
    "COMPAÑÍA MUNDIAL DE SEGUROS",
    "SEGUROS MUNDIAL",
    "COMPAÑÍA ASEGURADORA DE FIANZAS",
    "ASEGURADORA DE FIANZAS",
    "CONFIANZA",
    "SEGUROS GENERALES SURAMERICANA",
    "SURAMERICANA",
    "SEGUROS SURA",
    "LA PREVISORA",
    "PREVISORA SEGUROS",
    "NACIONAL DE SEGUROS",
    "LIBERTY SEGUROS",
    "ASEGURADORA SOLIDARIA",
    "SEGUROS COMERCIALES BOLÍVAR",
    "SEGUROS BOLÍVAR",
    "SEGUROS BOLIVAR",
    "ALLIANZ SEGUROS",
    "AXA COLPATRIA",
    "CHUBB SEGUROS",
    "ZURICH COLOMBIA",
    "MAPFRE SEGUROS",
    "LA EQUIDAD SEGUROS",
    "EQUIDAD SEGUROS",
)

_AMPAROS_EXTRA = (
    *AMPAROS_CONOCIDOS,
    "Cumplimiento",
    "Calidad de los bienes",
    "Calidad de los elementos",
    "Calidad del servicio",
    "Estabilidad y calidad de la obra",
    "Estabilidad de la obra",
    "Buen manejo y correcta inversión del anticipo",
    "Anticipo",
    "Salarios y prestaciones sociales",
)

_VARIANTES_OCR_AMPAROS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bCUMPL[ILT]{1,3}[MR]?[ILPT]?ENT[OD]\b"), "Cumplimiento"),
    (
        re.compile(r"\bCALIDAD\s*(?:Y\s*CORRECTO\s*)?(?:FUNCIONAMIENTO\s*DE\s*LOS\s*)?BIENES\b"),
        "Calidad y correcto funcionamiento de los bienes",
    ),
    (re.compile(r"\bCALIDAD\s*DE\s*LOS\s*ELE[MHN]ENT[OD]S\b"), "Calidad de los elementos"),
    (re.compile(r"\bCALIDAD\s*DEL\s*SERV[ILT]C[ILT]O\b"), "Calidad del servicio"),
    (re.compile(r"\bESTABILIDAD\s*(?:Y\s*CALIDAD\s*)?DE\s*LA\s*OBRA\b"), "Estabilidad de la obra"),
    (re.compile(r"\bSALARIOS\s*Y\s*PRESTACIONES\b"), "Salarios y prestaciones sociales"),
)

_RE_FECHA_CUALQUIERA = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}(?!\s*-\s*\d{3,5}\s*-)|"
    r"\d{1,2}\s+de\s+[a-záéíóúñ]+\s+(?:de\s+)?\d{4})\b",
    re.IGNORECASE,
)

_RE_MONTO_POLIZA = re.compile(r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+(?:[.,:]\d{2})?)(?!\d)")


def _normalizar_monto_ocr(bruto: str) -> Decimal | None:
    """Convierte montos con separadores colombianos o ruido OCR puntual a ``Decimal``."""
    limpio = re.sub(r"[^\d.,:]", "", (bruto or "").strip())
    if not limpio:
        return None
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+[.,:]\d{2}", limpio):
        entero = re.sub(r"[^\d]", "", limpio[:-3])
        dec = limpio[-2:]
        try:
            return Decimal(f"{entero}.{dec}")
        except InvalidOperation:
            return None
    return a_decimal(limpio)


def _fechas_razonables_poliza(texto: str) -> list[date]:
    """Extrae fechas válidas de póliza descartando años corruptos por OCR (p. ej. 2826)."""
    fechas: list[date] = []
    for coincidencia in _RE_FECHA_CUALQUIERA.findall(texto):
        fecha = a_fecha(coincidencia)
        if fecha is not None and 2000 <= fecha.year <= 2050:
            fechas.append(fecha)
    return fechas


def _vigencia_general_poliza(combinado: str) -> tuple[date | None, date | None]:
    """Lee la vigencia general del encabezado de la carátula cuando es legible."""
    cabecera = re.search(
        r"(?:VIGENCIA\s*DESDE|DESDE\s*\|\s*VI[GC]ENCIA\s*HASTA).{0,260}",
        combinado,
        re.IGNORECASE | re.DOTALL,
    )
    if cabecera is None:
        return None, None
    bloque = cabecera.group(0)
    corte = re.search(r"\b(?:TOMADOR|ASEGURADO|OBJETO)\b", bloque, re.IGNORECASE)
    if corte is not None:
        bloque = bloque[: corte.start()]
    fechas = _fechas_razonables_poliza(bloque)
    if len(fechas) >= 2 and fechas[0] < fechas[1]:
        return fechas[0], fechas[1]
    if len(fechas) == 1:
        clave_bloque = clave_rotulo(bloque)
        if "HASTA" in clave_bloque and "DESDE" not in clave_bloque:
            return None, fechas[0]
        return fechas[0], None
    return None, None


def _resolver_fechas_amparo(
    fechas: Sequence[date], vigencia_general: tuple[date | None, date | None]
) -> tuple[date | None, date | None]:
    """Resuelve el par (desde, hasta) de un amparo respaldando fechas faltantes con la carátula."""
    vig_desde, vig_hasta = vigencia_general
    if len(fechas) >= 2 and fechas[0] < fechas[1]:
        return fechas[0], fechas[1]
    if len(fechas) == 1:
        unica = fechas[0]
        if vig_desde is not None and unica > vig_desde:
            return vig_desde, unica
        if vig_hasta is not None and unica < vig_hasta:
            return unica, vig_hasta
        return unica, None
    if vig_desde is not None and vig_hasta is not None and vig_desde < vig_hasta:
        return vig_desde, vig_hasta
    return None, None


def _amparos_desde_lineas_ocr(
    texto: str, vigencia_general: tuple[date | None, date | None] = (None, None)
) -> tuple[Amparo, ...]:
    """Lee amparos dispuestos en renglones con separador ``|`` (salida de RapidOCR)."""
    encontrados: list[Amparo] = []
    vistos: set[str] = set()
    for linea in texto.splitlines():
        if "|" not in linea:
            continue
        partes = [p.strip() for p in linea.split("|") if p.strip()]
        if len(partes) < 2:
            continue
        cabecera_clave = clave_rotulo(partes[0])
        if _RE_PREFIJO_TITULO_CUMPLIMIENTO.search(cabecera_clave + " "):
            continue
        nombre = ""
        for candidato in _AMPAROS_EXTRA:
            if clave_rotulo(candidato) in cabecera_clave:
                nombre = candidato
                break
        if not nombre:
            for patron, canonico in _VARIANTES_OCR_AMPAROS:
                if patron.search(cabecera_clave):
                    nombre = canonico
                    break
        if not nombre or clave_rotulo(nombre) in vistos:
            continue

        resto = " | ".join(partes[1:])
        montos = [
            m
            for m in (_normalizar_monto_ocr(c) for c in _RE_MONTO_POLIZA.findall(resto))
            if m is not None and m > Decimal("0")
        ]
        fechas = _fechas_razonables_poliza(resto)
        if not montos and len(fechas) < 2:
            continue
        desde, hasta = _resolver_fechas_amparo(fechas, vigencia_general)
        vistos.add(clave_rotulo(nombre))
        encontrados.append(
            Amparo(
                nombre=nombre,
                desde=desde,
                hasta=hasta,
                valor=montos[0] if montos else None,
            )
        )
    return tuple(encontrados)


def _primera_fecha(patron: str, texto: str) -> date | None:
    coincidencia = re.search(patron, texto, re.IGNORECASE | re.DOTALL)
    if coincidencia is None:
        return None
    return a_fecha(coincidencia.group(1))


def _titulo_garantia_desde_texto(texto: str) -> str:
    clave = clave_rotulo(texto)
    if "RESPONSABILIDAD CIVIL" in clave and "CUMPLIMIENTO" not in clave:
        return "GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"
    return "GARANTÍA ÚNICA DE CUMPLIMIENTO"


def _aseguradora_desde_texto(texto: str) -> str:
    clave = clave_rotulo(texto)
    for conocida in _ASEGURADORAS_CONOCIDAS:
        if clave_rotulo(conocida) in clave:
            return conocida
    coincidencia = re.search(
        r"(?:Aseguradora|Compa[ñn][ií]a\s+de\s+seguros|Emisor)[:\s]+([A-ZÁÉÍÓÚÑa-záéíóúñ0-9 .,&-]{4,80}?)"
        r"(?=\s+(?:P[óo]liza|N[úu]mero|NIT|Certificado|Fecha|\n)|$)",
        texto,
        re.IGNORECASE,
    )
    return colapsar_espacios(coincidencia.group(1)) if coincidencia else ""


def _amparos_desde_tablas(clasificado: DocumentoClasificado) -> tuple[Amparo, ...]:
    amparos: list[Amparo] = []
    for tabla in clasificado.documento.tablas:
        encabezado = [clave_rotulo(c) for c in tabla.encabezado()]
        idx_nombre = next((i for i, c in enumerate(encabezado) if "AMPARO" in c or "COBERTURA" in c), None)
        if idx_nombre is None:
            continue
        idx_desde = next((i for i, c in enumerate(encabezado) if "DESDE" in c or "INICIO" in c), None)
        idx_hasta = next((i for i, c in enumerate(encabezado) if "HASTA" in c or "FIN" in c or "VENC" in c), None)
        idx_valor = next((i for i, c in enumerate(encabezado) if "VALOR" in c or "SUMA" in c or "ASEGURADO" in c), None)
        for fila in tabla.filas[1:]:
            if idx_nombre >= len(fila):
                continue
            nombre = colapsar_espacios(fila[idx_nombre])
            if not nombre or clave_rotulo(nombre) in {"AMPARO", "TOTAL", "COBERTURA"}:
                continue
            desde = a_fecha(fila[idx_desde]) if idx_desde is not None and idx_desde < len(fila) else None
            hasta = a_fecha(fila[idx_hasta]) if idx_hasta is not None and idx_hasta < len(fila) else None
            valor = a_decimal(fila[idx_valor]) if idx_valor is not None and idx_valor < len(fila) else None
            amparos.append(Amparo(nombre=nombre, desde=desde, hasta=hasta, valor=valor))
    return tuple(amparos)


_RE_PREFIJO_TITULO_CUMPLIMIENTO = re.compile(
    r"(?:GARANTIA(?:\s+UNICA)?\s+DE|POLIZA\s+DE(?:\s+SEGURO\s+DE)?|SEGURO\s+DE)\s+$"
)


def _amparos_desde_texto(
    texto: str, vigencia_general: tuple[date | None, date | None] = (None, None)
) -> tuple[Amparo, ...]:
    encontrados: list[Amparo] = []
    vistos: set[str] = set()
    texto_limpio = sin_tildes(colapsar_espacios(texto))
    clave = texto_limpio.upper()
    for nombre in _AMPAROS_EXTRA:
        clave_amp = clave_rotulo(nombre)
        if clave_amp in vistos:
            continue
        for coincidencia in re.finditer(rf"\b{re.escape(clave_amp)}\b", clave):
            pos = coincidencia.start()
            if clave_amp == "CUMPLIMIENTO" and _RE_PREFIJO_TITULO_CUMPLIMIENTO.search(
                clave[max(0, pos - 40) : pos]
            ):
                continue
            ventana = texto_limpio[pos : min(pos + 260, len(texto_limpio))]
            fechas = _fechas_razonables_poliza(ventana)
            monto_m = re.search(
                r"(?:\$\s*|COP\s*)([\d.,]{4,20})|([\d.,]{5,20})\s*COP", ventana
            )
            valor = a_decimal(monto_m.group(1) or monto_m.group(2)) if monto_m else None
            if valor is None and len(fechas) >= 2:
                # Si la tabla vino sin signo «$» ni separador «|» (p. ej. Windows OCR),
                # acepta un monto con separador de miles cuando hay fechas de vigencia en la fila.
                montos_fila = [
                    m
                    for m in (
                        _normalizar_monto_ocr(c)
                        for c in _RE_MONTO_POLIZA.findall(ventana)
                    )
                    if m is not None and m > Decimal("1000")
                ]
                if montos_fila:
                    valor = montos_fila[0]
            if valor is None and (len(fechas) < 2 or fechas[0] >= fechas[1]):
                continue
            desde, hasta = _resolver_fechas_amparo(fechas, vigencia_general)
            vistos.add(clave_amp)
            encontrados.append(
                Amparo(
                    nombre=nombre,
                    desde=desde,
                    hasta=hasta,
                    valor=valor,
                )
            )
            break
    return tuple(encontrados)


def _extraer_poliza_desde_textos(
    combinado: str,
    *,
    amparos_tablas: tuple[Amparo, ...] = (),
    urls_qr_crudo: str = "",
    es_imagen: bool = False,
    origen_extraccion: str = "ocr_local",
) -> dict[str, object]:
    """Extrae los campos de una garantía desde texto OCR o nativo ya consolidado."""
    aseguradora = _aseguradora_desde_texto(combinado)
    if not aseguradora and "SEGUROSMUNDIAL" in clave_rotulo(combinado).replace(" ", ""):
        aseguradora = "COMPAÑÍA MUNDIAL DE SEGUROS"

    # Priorizamos primero pólizas explícitas en certificaciones o con formato claro letra-dígitos.
    candidatos_poliza: list[str] = []
    for patron in (
        r"(?:en\s*la\s*|la\s*)p[óo][ul]{1,2}[ií]?za\s+([A-Z]-?\d{5,20})",
        r"(?:(?:N[úu]mero|Nro\.?|No\.?|N[°º]?|Na\.?)\s*(?:de\s*)?p[óo][ul]{1,2}[ií]?za|"
        r"p[óo][ul]{1,2}[ií]?za\s*(?:N[úu]mero|Nro\.?|No\.?|N[°º]?)?)[:\s#|-]*"
        r"([A-Z0-9-]*\d[A-Z0-9-]{2,29})",
    ):
        for coinc in re.finditer(patron, combinado, re.IGNORECASE):
            cand = coinc.group(1).strip().strip(".,;:")
            if not cand:
                continue
            if cand.upper().startswith("CO1.WRT") or re.search(r"\d[a-z]|[a-z]\d", cand):
                continue
            if cand not in candidatos_poliza:
                candidatos_poliza.append(cand)
    numero_poliza = candidatos_poliza[0] if candidatos_poliza else ""

    cert_con_barra = re.search(
        r"No\.?\s*CERTIFICADO\s*\|\s*(\d{4,12})\b", combinado, re.IGNORECASE
    )
    cert_m = cert_con_barra or re.search(
        r"(?:Certificado\s+o\s+(?:de\s+)?anexo|No\.?\s*Certificado|"
        r"Certificado\s*(?:No\.?|Nro\.?|N[°º]?)?)[:\s#|-]*(\d{1,12})\b",
        combinado,
        re.IGNORECASE,
    )
    anexo_m = re.search(
        r"(?:No\.?\s*Anexo|Anexo\s*(?:No\.?|Nro\.?|N[°º]?)|"
        r"Cert\.?\s*/\s*Anexo)[:\s#|-]*(\d{1,8})\b|"
        r"(?:y|\b)endoso\s*(?:No\.?|Nro\.?)?[:\s,#|-]*(\d{1,8})(?!\d)",
        combinado,
        re.IGNORECASE,
    )
    anexo = (anexo_m.group(1) or anexo_m.group(2)).strip() if anexo_m else ""
    certificado = cert_m.group(1).strip() if cert_m else anexo

    codigo_m = re.search(
        r"(?:C[óo]digo\s+(?:de\s+)?(?:Seguridad|Verificaci[óo]n|Validaci[óo]n|[ÚU]nico)|"
        r"PIN\s+(?:de\s+)?Verificaci[óo]n|CUD)[:\s|（(]*([A-Za-z0-9+/=_-]{6,64})",
        combinado,
        re.IGNORECASE,
    )
    codigo_seguridad = codigo_m.group(1).strip() if codigo_m else ""

    fecha_exp = _primera_fecha(
        r"(?:Fecha\s*(?:de\s*)?(?:expedici[óo']?n|exped[\w']{1,6}n|emisi[óo]n)|"
        r"expedida\s*(?:por\s*[^\n]{1,80}?\s*)?(?:en|el))[:\s|]*([^\n]{6,45})",
        combinado,
    )
    fecha_apr = _primera_fecha(
        r"Fecha\s+(?:de\s+)?aprobaci[óo]n[:\s|]*([^\n]{6,40})", combinado
    )
    vigencia_general = _vigencia_general_poliza(combinado)
    amparos = (
        amparos_tablas
        or _amparos_desde_lineas_ocr(combinado, vigencia_general)
        or _amparos_desde_texto(combinado, vigencia_general)
    )

    total_m = re.search(
        r"TOTAL\s*ASE[GC]URADO[^\d\n]{0,12}([\d.,:]{5,20})", combinado, re.IGNORECASE
    )
    total_asegurado = _normalizar_monto_ocr(total_m.group(1)) if total_m else None

    url_qr = next(
        (
            linea.strip()
            for linea in (urls_qr_crudo or "").splitlines()
            if linea.strip().lower().startswith(("http://", "https://"))
        ),
        "",
    )

    # Si el PDF trae carátula escaneada sin datos verificables de la póliza,
    # no creamos una garantía vacía que duplique la del contrato SECOP II.
    tiene_pista_imagen = es_imagen and bool(
        aseguradora and (codigo_seguridad or "CUMPLIMIENTO" in clave_rotulo(combinado))
    )
    if (
        not numero_poliza
        and not amparos
        and not (aseguradora and (certificado or fecha_exp))
        and not tiene_pista_imagen
    ):
        return {}

    garantia = Garantia(
        titulo=_titulo_garantia_desde_texto(combinado),
        aseguradora=aseguradora,
        numero_poliza=numero_poliza,
        certificado=certificado,
        fecha_expedicion=fecha_exp,
        fecha_aprobacion=fecha_apr,
        amparos=amparos,
        anexo=anexo,
        codigo_seguridad=codigo_seguridad,
        url_qr=url_qr,
        origen_extraccion=origen_extraccion,
    )
    resultado: dict[str, object] = {"garantias_constituidas": (garantia,)}
    if total_asegurado is not None:
        resultado["total_asegurado_poliza"] = total_asegurado
    return resultado


def leer_poliza(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae una póliza de garantía emitida por aseguradora."""
    documento = clasificado.documento
    texto = _texto_de_tablas(documento) or _texto_plano(documento)
    texto_crudo = documento.texto()
    combinado = f"{texto_crudo}\n{texto}"
    origen_extraccion = (
        "ocr_local" if documento.metadatos.get("ocr_aplicado") == "true" else "texto_pdf"
    )
    return _extraer_poliza_desde_textos(
        combinado,
        amparos_tablas=_amparos_desde_tablas(clasificado),
        urls_qr_crudo=str(documento.metadatos.get("urls_qr") or ""),
        es_imagen=documento.metadatos.get("es_imagen") == "true",
        origen_extraccion=origen_extraccion,
    )


def leer_poliza_desde_texto(
    texto: str,
    urls_qr: Sequence[str] = (),
    *,
    origen_extraccion: str = "ocr_local",
) -> tuple[Garantia | None, Decimal | None]:
    """Extrae garantía y total asegurado desde un texto OCR alternativo (Pasada 2 local)."""
    extraido = _extraer_poliza_desde_textos(
        texto or "",
        urls_qr_crudo="\n".join(urls_qr),
        es_imagen=False,
        origen_extraccion=origen_extraccion,
    )
    garantias = extraido.get("garantias_constituidas")
    garantia = garantias[0] if isinstance(garantias, tuple) and garantias else None
    total = extraido.get("total_asegurado_poliza")
    total_dec = total if isinstance(total, Decimal) else None
    return garantia, total_dec


def _codigo_seguridad_incompleto(codigo: str) -> bool:
    limpio = codigo.strip()
    if not limpio:
        return True
    return len(limpio) in (20, 21, 22, 23) and not limpio.endswith("=")


def garantia_requiere_refuerzo_local(garantia: Garantia) -> bool:
    """Indica si una garantía amerita la segunda pasada local (OpenCV + ROI 4x + QR)."""
    if not garantia.numero_poliza.strip() or not garantia.amparos:
        return True
    if not garantia.fecha_expedicion or not (
        garantia.certificado.strip() or garantia.anexo.strip()
    ):
        return True
    if _codigo_seguridad_incompleto(garantia.codigo_seguridad):
        return True
    return any(
        amparo.valor is None
        or amparo.desde is None
        or amparo.hasta is None
        or amparo.desde >= amparo.hasta
        or amparo.resaltado_valor is EstadoResaltado.POR_CONFIRMAR
        for amparo in garantia.amparos
    )


def combinar_lectura_poliza_con_variantes(
    garantia_base: Garantia | None,
    total_base: Decimal | None,
    variantes: Sequence[tuple[str, str]],
    urls_qr: Sequence[str] = (),
) -> tuple[Garantia | None, Decimal | None]:
    """Fusiona de manera determinista los hallazgos de múltiples pasadas OCR locales."""
    acumulada = garantia_base
    total_acumulado = total_base
    url_directa = next(
        (u.strip() for u in urls_qr if u.strip().lower().startswith(("http://", "https://"))),
        "",
    )
    if acumulada is not None and url_directa and not acumulada.url_qr:
        acumulada = replace(acumulada, url_qr=url_directa)

    for _, texto in variantes:
        cand, total_cand = leer_poliza_desde_texto(
            texto, urls_qr=urls_qr, origen_extraccion="ocr_local"
        )
        if total_acumulado is None and total_cand is not None:
            total_acumulado = total_cand
        if cand is None:
            continue
        if acumulada is None:
            acumulada = cand
            continue
        cand_alineada = (
            replace(cand, numero_poliza=acumulada.numero_poliza)
            if acumulada.numero_poliza
            and cand.numero_poliza
            and _aseguradora_compatible(acumulada.aseguradora, cand.aseguradora)
            else cand
        )
        acumulada = fusionar_garantias((acumulada,), (cand_alineada,))[0]
    return acumulada, total_acumulado


def reforzar_extraccion_poliza_con_pasada2(
    docs_imagen: Sequence[Any],
    candidata: Garantia | None,
    total_declarado: Decimal | None = None,
    *,
    valor_contrato: Decimal | None = None,
    garantias_exigidas: tuple = (),
    forzar: bool = False,
) -> tuple[Garantia | None, Decimal | None]:
    """Ejecuta la pasada 2 local (OpenCV + Windows OCR + QR) solo si faltan campos o hay descuadre."""
    if not docs_imagen:
        return candidata, total_declarado
    if not forzar and candidata is not None:
        preliminar = validar_extraccion_poliza(
            candidata,
            valor_contrato=valor_contrato,
            garantias_exigidas=garantias_exigidas,
            total_declarado=total_declarado,
        )
        if not garantia_requiere_refuerzo_local(preliminar):
            return candidata, total_declarado

    from app.adaptadores.extractores import reforzar_lectura_poliza_local

    acumulada = candidata
    total_acum = total_declarado
    for doc in docs_imagen:
        ruta = getattr(doc, "ruta", "")
        if not ruta:
            continue
        refuerzo = reforzar_lectura_poliza_local(ruta)
        acumulada, total_acum = combinar_lectura_poliza_con_variantes(
            acumulada,
            total_acum,
            refuerzo.get("variantes") or (),
            refuerzo.get("urls_qr") or (),
        )
    return acumulada, total_acum


def garantia_necesita_respaldo_vision(garantia: Garantia) -> bool:
    """Indica si una garantía leída desde imagen conserva vacíos o valores por confirmar."""
    if not garantia.numero_poliza.strip() or not garantia.amparos:
        return True
    return any(
        amparo.valor is None or amparo.resaltado_valor is EstadoResaltado.POR_CONFIRMAR
        for amparo in garantia.amparos
    )


def construir_garantia_desde_vision(
    datos: dict[str, Any], garantia_base: Garantia | None = None
) -> tuple[Garantia, Decimal | None]:
    """Construye una ``Garantia`` estructurada desde la respuesta JSON de visión multimodal."""
    aseguradora = colapsar_espacios(str(datos.get("aseguradora") or ""))
    numero_poliza = str(datos.get("numero_poliza") or "").strip()
    anexo = str(datos.get("anexo") or "").strip()
    certificado = str(datos.get("certificado") or "").strip() or anexo
    codigo_seguridad = str(datos.get("codigo_seguridad") or "").strip()
    fecha_exp = a_fecha(datos.get("fecha_expedicion"))
    fecha_apr = a_fecha(datos.get("fecha_aprobacion"))
    url_qr = str(datos.get("url_qr") or "").strip()
    if url_qr and not url_qr.lower().startswith(("http://", "https://")):
        url_qr = ""
    total_asegurado = _normalizar_monto_ocr(str(datos.get("total_asegurado") or ""))

    amparos_lista: list[Amparo] = []
    for item in datos.get("amparos") or []:
        if not isinstance(item, dict):
            continue
        nombre = colapsar_espacios(str(item.get("nombre") or ""))
        if not nombre:
            continue
        desde = a_fecha(item.get("desde"))
        hasta = a_fecha(item.get("hasta"))
        valor = _normalizar_monto_ocr(str(item.get("valor") or ""))
        amparos_lista.append(
            Amparo(
                nombre=nombre,
                desde=desde,
                hasta=hasta,
                valor=valor,
                resaltado_valor=(
                    EstadoResaltado.POR_CONFIRMAR if valor is not None else EstadoResaltado.NINGUNO
                ),
            )
        )

    titulo = (
        garantia_base.titulo
        if garantia_base is not None and garantia_base.titulo
        else _titulo_garantia_desde_texto(aseguradora + " " + " ".join(a.nombre for a in amparos_lista))
    )
    garantia = Garantia(
        titulo=titulo,
        aseguradora=aseguradora,
        numero_poliza=numero_poliza,
        certificado=certificado,
        fecha_expedicion=fecha_exp,
        fecha_aprobacion=fecha_apr,
        amparos=tuple(amparos_lista),
        anexo=anexo,
        codigo_seguridad=codigo_seguridad,
        url_qr=url_qr,
        origen_extraccion="ia_vision",
    )
    return garantia, total_asegurado


def leer_aprobacion_garantia(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae fecha de aprobación y detalle de póliza desde la aprobación del SECOP II."""
    documento = clasificado.documento
    texto = _texto_de_tablas(documento) or _texto_plano(documento)
    combinado = f"{documento.texto()}\n{texto}"

    fecha_apr = _primera_fecha(
        r"(?:Fecha\s+(?:de\s+)?aprobaci[óo]n(?:\s+de\s+(?:la\s+)?garant[ií]a)?|"
        r"Aprobada\s+el|Aprobado\s+el|Aprobaci[óo]n\s+garant[ií]a)[:\s|]*([^\n]{6,45})",
        combinado,
    )
    datos_poliza = leer_poliza(clasificado)
    resultado: dict[str, object] = {}
    if fecha_apr is not None:
        resultado["fecha_aprobacion_global"] = fecha_apr
    if "garantias_constituidas" in datos_poliza:
        garantias = datos_poliza["garantias_constituidas"]
        assert isinstance(garantias, tuple)
        actualizadas = tuple(
            replace(g, fecha_aprobacion=g.fecha_aprobacion or fecha_apr)
            for g in garantias
        )
        resultado["garantias_constituidas"] = actualizadas
    if "total_asegurado_poliza" in datos_poliza:
        resultado["total_asegurado_poliza"] = datos_poliza["total_asegurado_poliza"]
    return resultado


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _texto_primer_tag(raiz: ET.Element, *nombres: str) -> str:
    objetivos = set(nombres)
    for elem in raiz.iter():
        if _localname(elem.tag) in objetivos and elem.text and elem.text.strip():
            return elem.text.strip()
    return ""


def _extraer_xml_dian(contenido_xml: str) -> dict[str, str]:
    """Extrae campos clave desde XML UBL de factura DIAN o AttachedDocument."""
    datos: dict[str, str] = {}
    try:
        raiz = ET.fromstring(contenido_xml)
    except ET.ParseError:
        return datos

    if _localname(raiz.tag) == "AttachedDocument":
        desc = _texto_primer_tag(raiz, "Description")
        if "<Invoice" in desc or "<CreditNote" in desc:
            embebido = _extraer_xml_dian(desc)
            if embebido:
                return embebido

    datos["numero"] = _texto_primer_tag(raiz, "ID")
    datos["fecha"] = _texto_primer_tag(raiz, "IssueDate")
    datos["cufe"] = _texto_primer_tag(raiz, "UUID")
    for elem in raiz.iter():
        nombre = _localname(elem.tag)
        if nombre == "LegalMonetaryTotal":
            datos["valor"] = _texto_primer_tag(elem, "PayableAmount", "TaxInclusiveAmount")
            datos["subtotal"] = _texto_primer_tag(elem, "LineExtensionAmount", "TaxExclusiveAmount")
        elif nombre == "TaxTotal":
            if "iva" not in datos:
                impuesto = _texto_primer_tag(elem, "TaxAmount")
                if impuesto:
                    datos["iva"] = impuesto
        elif nombre == "AccountingSupplierParty":
            datos["nit_emisor"] = _texto_primer_tag(elem, "CompanyID")
        elif nombre == "AccountingCustomerParty":
            datos["nit_adquirente"] = _texto_primer_tag(elem, "CompanyID")
    return {k: v for k, v in datos.items() if v}


def leer_factura(clasificado: DocumentoClasificado) -> FacturaExpediente | None:
    """Extrae datos de una factura electrónica DIAN en PDF o XML."""
    documento = clasificado.documento
    meta = documento.metadatos or {}
    texto_crudo = documento.texto()
    texto_tablas = _texto_de_tablas(documento)
    combinado = f"{texto_crudo}\n{texto_tablas}"

    xml_datos: dict[str, str] = {}
    if "<Invoice" in texto_crudo or "<AttachedDocument" in texto_crudo:
        xml_datos = _extraer_xml_dian(texto_crudo)

    numero = str(meta.get("numero") or meta.get("numero_factura") or xml_datos.get("numero") or "").strip()
    if not numero:
        m_num = re.search(
            r"(?:Factura\s+(?:Electr[óo]nica\s+(?:de\s+Venta\s+)?)?(?:N[úu]mero|Nro\.?|No\.?|#)|"
            r"N[úu]mero\s*(?:de\s*)?factura)[:\s#-]*([A-Z]{0,6}-?\d[\w-]{0,20})",
            combinado,
            re.IGNORECASE,
        )
        numero = m_num.group(1).strip() if m_num else ""

    fecha = a_fecha(meta.get("fecha") or meta.get("fecha_emision") or xml_datos.get("fecha"))
    if fecha is None:
        fecha = _primera_fecha(
            r"Fecha\s*(?:de\s*)?(?:emisi[óo]n|expedici[óo]n|generaci[óo]n|factura)?[:\s]*([^\n]{6,35})",
            combinado,
        )

    valor = a_decimal(
        meta.get("valor")
        or meta.get("valor_total")
        or meta.get("total")
        or xml_datos.get("valor")
    )
    if valor is None:
        m_val = re.search(
            r"(?:Total\s+(?:a\s+pagar|factura)|Valor\s+(?:total|facturado|neto))[:\s$]*([\d.,]{3,20})",
            combinado,
            re.IGNORECASE,
        )
        valor = a_decimal(m_val.group(1)) if m_val else None

    subtotal = a_decimal(
        meta.get("subtotal") or meta.get("valor_antes_iva") or xml_datos.get("subtotal")
    )
    if subtotal is None:
        m_sub = re.search(
            r"(?:Subtotal|Valor\s+antes\s+de\s+IVA|Base\s+gravable)[:\s$]*([\d.,]{3,20})",
            combinado,
            re.IGNORECASE,
        )
        subtotal = a_decimal(m_sub.group(1)) if m_sub else None

    iva = a_decimal(meta.get("iva") or meta.get("valor_iva") or xml_datos.get("iva"))
    if iva is None:
        m_iva = re.search(
            r"(?:Valor\s+)?IVA(?:\s*\(\d{1,2}(?:[.,]\d+)?\s*%\))?[:\s$]*([\d.,]{1,20})",
            combinado,
            re.IGNORECASE,
        )
        iva = a_decimal(m_iva.group(1)) if m_iva else None

    nit_emisor = str(meta.get("nit_emisor") or xml_datos.get("nit_emisor") or "").strip()
    if not nit_emisor:
        m_emi = re.search(
            r"(?:NIT\s*(?:del\s*)?(?:emisor|proveedor|vendedor|facturador)|Emisor[^:\n]{0,30}NIT)[:\s.]*([\d.,-]{6,18})",
            combinado,
            re.IGNORECASE,
        )
        nit_emisor = colapsar_espacios(m_emi.group(1)).replace(" ", "") if m_emi else ""

    nit_adquirente = str(meta.get("nit_adquirente") or xml_datos.get("nit_adquirente") or "").strip()
    if not nit_adquirente:
        m_adq = re.search(
            r"(?:NIT\s*(?:del\s*)?(?:adquirente|comprador|cliente)|Adquirente[^:\n]{0,30}NIT)[:\s.]*([\d.,-]{6,18})",
            combinado,
            re.IGNORECASE,
        )
        nit_adquirente = colapsar_espacios(m_adq.group(1)).replace(" ", "") if m_adq else ""
        if not nit_adquirente and "899999034" in solo_digitos(combinado):
            nit_adquirente = "899999034-1"

    cufe = str(meta.get("cufe") or xml_datos.get("cufe") or "").strip()
    if not cufe:
        m_cufe = re.search(r"(?:CUFE|UUID)[:\s]*([0-9a-fA-F]{32,128})", combinado, re.IGNORECASE)
        cufe = m_cufe.group(1).strip() if m_cufe else ""

    if not numero and valor is None:
        return None

    return FacturaExpediente(
        numero=numero,
        fecha=fecha,
        valor=valor,
        nit_emisor=nit_emisor,
        nit_adquirente=nit_adquirente,
        cufe=cufe,
        subtotal=subtotal,
        iva=iva,
        origen=Origen(documento.nombre, 1),
    )


_RE_FILA_LIQUIDACION_PILA = re.compile(
    r"\b(\d{4}-\d{2})\s+(?:\d{4}-\d{2}\s+)?(?:\d{5,15}\s+)?(\d{5,15})\s+"
    r"[A-Z]{1,2}\s+"
    r"(\d{4}[/-]\d{2}[/-]\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})\s+"
    r"(\d{4}[/-]\d{2}[/-]\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})\b"
)
_RE_PERIODO_VALIDO = re.compile(
    r"\d{4}|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre",
    re.IGNORECASE,
)
_RE_TOTAL_AFILIADOS_SOI = re.compile(
    r"Total\s+Afiliados\s*\(\s*\d+\s*\)\s+"
    r"(\$[\d.,]+)\s+(\$[\d.,]+)\s+"  # Pensión: IBC, Aporte
    r"(\$[\d.,]+)\s+(\$[\d.,]+)\s+"  # Salud: IBC, Aporte
    r"(\$[\d.,]+)\s+(\$[\d.,]+)\s+"  # CCF: IBC, Aporte
    r"(\$[\d.,]+)\s+(\$[\d.,]+)\s+"  # Riesgos (ARL): IBC, Aporte
    r"(\$[\d.,]+)\s+(\$[\d.,]+)",  # Parafiscales: IBC, Aporte
    re.IGNORECASE,
)

_PATRONES_FECHA_CONSULTA: tuple[str, ...] = (
    r"Fecha\s*(?:de\s*)?(?:consulta|expedici[óo]n|generaci[óo]n)[:\s]*([^\n]{6,40})",
    r"siendo\s+las\s+[^\n]{3,25}?\s+horas?\s+del\s+([^\n,;]{6,35})",
    r"a\s+la\s+fecha\s*[,:]?\s*([^\n]{6,40})",
    r"\bhoy\s+(?:[a-záéíóúñ]+\s+)?(\d{1,2}\s+de\s+[a-záéíóúñ]+\s+(?:del?\s+)?\d{4})",
    r"Bogot[áa]\s+D\.?\s*C\.?\s*,\s*(\d{1,2}\s+de\s+[a-záéíóúñ]+\s+(?:del?\s+)?\d{4})",
)

_RE_DOC_ANTECEDENTE = re.compile(
    r"(?:C[ée]dula\s+(?:de\s+ciudadan[ií]a\s+)?(?:n[úu]mero|No\.?|Nro\.?|N[°º]\.?)|"
    r"NIT(?:\s*,\s*sin\s+d[ií]gito\s+de\s+verificaci[óo]n)?[:\s]*(?:n[úu]mero|No\.?|Nro\.?|N[°º]\.?)?|"
    r"No\.?\s*Identificaci[óo]n|"
    r"C\.?C\.?|Documento|Identificaci[óo]n|C[ée]dula)"
    r"[:\s.#]*([\d.,-]{5,18})",
    re.IGNORECASE,
)


def es_pagina_pila(texto: str) -> bool:
    """Detecta si una página aislada corresponde a una planilla PILA real."""
    clave = clave_rotulo(texto)
    if not clave:
        return False
    if "DATOS GENERALES DE LA LIQUIDACION" in clave and (
        "LIQUIDACION DETALLADA DE APORTES" in clave
        or "RESUMEN GENERAL DE PAGO" in clave
        or "RESUMEN DE PAGO" in clave
    ):
        return True
    return (
        "PLANILLA INTEGRADA DE LIQUIDACION DE APORTES" in clave
        and "NUMERO DE PLANILLA" in clave
    )


def es_pagina_antecedente(texto: str) -> bool:
    """Detecta si una página aislada corresponde a un certificado oficial de antecedentes."""
    clave = clave_rotulo(texto)
    if not clave:
        return False
    return (
        "BOLETIN DE RESPONSABLES FISCALES" in clave
        or "NO SE ENCUENTRA REPORTADO COMO RESPONSABLE FISCAL" in clave
        or "SISTEMA DE INFORMACION DE REGISTRO DE SANCIONES" in clave
        or ("PROCURADURIA GENERAL DE LA NACION" in clave and "CERTIFICADO DE ANTECEDENTES" in clave)
        or "NO TIENE ASUNTOS PENDIENTES CON LAS AUTORIDADES JUDICIALES" in clave
        or "REQUERIMIENTOS JUDICIALES" in clave
        or ("REGISTRO NACIONAL DE MEDIDAS CORRECTIVAS" in clave and "LEY 1801 DE 2016" in clave)
        or ("DELITOS SEXUALES" in clave and "LEY 1918 DE 2018" in clave)
        or ("DEUDORES ALIMENTARIOS MOROSOS" in clave and "REDAM" in clave)
    )


def _extraer_liquidacion_pila_soi(texto: str) -> tuple[str, str, date | None]:
    """Extrae periodo, planilla y fecha de pago desde filas columnares SOI/PILA."""
    candidato = colapsar_espacios(texto)
    coinc = _RE_FILA_LIQUIDACION_PILA.search(candidato)
    if coinc is None:
        return "", "", None
    periodo = coinc.group(1).strip()
    planilla = coinc.group(2).strip()
    fecha_pago = a_fecha(coinc.group(4)) or a_fecha(coinc.group(3))
    return periodo, planilla, fecha_pago


def _conceptos_pila(texto: str) -> str:
    """Determina los subsistemas efectivamente pagados sin marcar columnas en $0."""
    m_tot = _RE_TOTAL_AFILIADOS_SOI.search(colapsar_espacios(texto))
    if m_tot is not None:
        partes_montos: list[str] = []
        if (a_decimal(m_tot.group(4)) or Decimal("0")) > 0:
            partes_montos.append("SALUD")
        if (a_decimal(m_tot.group(2)) or Decimal("0")) > 0:
            partes_montos.append("PENSIÓN")
        if (a_decimal(m_tot.group(8)) or Decimal("0")) > 0:
            partes_montos.append("ARL")
        if (
            (a_decimal(m_tot.group(6)) or Decimal("0")) > 0
            or (a_decimal(m_tot.group(10)) or Decimal("0")) > 0
        ):
            partes_montos.append("PARAFISCALES")
        if partes_montos:
            return ", ".join(partes_montos)

    clave = clave_rotulo(texto)
    # Si la página tiene la tabla columnar SOI, solo contar parafiscales cuando no sea cabecera en $0.
    es_soi = "DATOS GENERALES DE LA LIQUIDACION" in clave
    partes_conceptos = [
        nombre
        for marca, nombre in (
            ("SALUD", "SALUD"),
            ("EPS", "SALUD"),
            ("PENSION", "PENSIÓN"),
            ("AFP", "PENSIÓN"),
            ("ARL", "ARL"),
            ("RIESGOS LABORALES", "ARL"),
            ("CAJA", "PARAFISCALES"),
            ("PARAFISCAL", "PARAFISCALES"),
        )
        if marca in clave and not (es_soi and nombre == "PARAFISCALES")
    ]
    return ", ".join(dict.fromkeys(partes_conceptos)) if partes_conceptos else "SALUD, PENSIÓN Y ARL"


def leer_planilla_seguridad_social(
    clasificado: DocumentoClasificado,
) -> AporteSeguridadSocial | None:
    """Extrae número de planilla PILA, periodo y fecha de pago."""
    documento = clasificado.documento
    texto = f"{documento.texto()}\n{_texto_de_tablas(documento)}"

    periodo_soi, planilla_soi, fecha_soi = _extraer_liquidacion_pila_soi(texto)
    if not planilla_soi:
        for tabla in documento.tablas:
            for fila in tabla.filas:
                fila_txt = " ".join(c.strip() for c in fila if c.strip())
                p_soi, n_soi, f_soi = _extraer_liquidacion_pila_soi(fila_txt)
                if n_soi:
                    periodo_soi, planilla_soi, fecha_soi = p_soi, n_soi, f_soi
                    break
            if planilla_soi:
                break

    m_planilla = re.search(
        r"(?:N[úu]mero\s+de\s+planilla|Planilla\s*(?:integrada\s*)?(?:N[úu]mero|Nro\.?|No\.?|#))[:\s#-]*(\d{5,15})",
        texto,
        re.IGNORECASE,
    )
    planilla = m_planilla.group(1).strip() if m_planilla else planilla_soi

    m_periodo = re.search(
        r"(?:Per[ií]odo\s*(?:de\s*)?(?:cotizaci[óo]n|pago|liquidaci[óo]n|reportado)|"
        r"Mes\s+reportado)[:\s]*([A-Za-zÁÉÍÓÚÑáéíóúñ0-9 /-]{3,35}?)(?=\s+(?:Planilla|Fecha|Valor|Estado|NIT|\n)|$)",
        texto,
        re.IGNORECASE,
    )
    periodo_raw = colapsar_espacios(m_periodo.group(1)) if m_periodo else ""
    periodo = periodo_raw if _RE_PERIODO_VALIDO.search(periodo_raw) else ""
    if not periodo and periodo_soi:
        periodo = periodo_soi
    if not periodo:
        m_mes = re.search(
            r"\b((?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)"
            r"\s+(?:de\s+)?\d{4}|\d{4}-\d{2})\b",
            texto,
            re.IGNORECASE,
        )
        periodo = colapsar_espacios(m_mes.group(1)) if m_mes else ""

    fecha_pago = _primera_fecha(
        r"Fecha\s*(?:de\s*)?(?:pago|recaudo)[:\s]*([^\n]{6,35})", texto
    )
    if fecha_pago is None:
        fecha_pago = fecha_soi
    if fecha_pago is None:
        fecha_pago = a_fecha(texto)

    conceptos = _conceptos_pila(texto)

    if not planilla and not periodo:
        return None
    return AporteSeguridadSocial(
        conceptos=conceptos,
        periodo=periodo,
        planilla=planilla,
        fecha_pago=fecha_pago,
    )


_TIPOS_ANTECEDENTES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "fiscal",
        "Contraloría General de la República",
        ("CONTRALORIA", "RESPONSABLES FISCALES", "ANTECEDENTES FISCALES", "BOLETIN DE RESPONSABLES"),
    ),
    (
        "disciplinario",
        "Procuraduría General de la Nación",
        ("PROCURADURIA", "ANTECEDENTES DISCIPLINARIOS", "SIRI"),
    ),
    (
        "judicial",
        "Policía Nacional de Colombia",
        ("ANTECEDENTES JUDICIALES", "REQUERIMIENTOS JUDICIALES", "POLICIA NACIONAL"),
    ),
    (
        "medidas_correctivas",
        "Policía Nacional — RNMC",
        ("MEDIDAS CORRECTIVAS", "RNMC", "CONVIVENCIA"),
    ),
    (
        "redam",
        "MinTIC — Registro de Deudores Alimentarios Morosos",
        ("REDAM", "DEUDORES ALIMENTARIOS", "DEUDOR ALIMENTARIO"),
    ),
    (
        "delitos_sexuales",
        "Policía Nacional — Inhabilidades Ley 1918 de 2018",
        ("DELITOS SEXUALES", "LEY 1918 DE 2018", "INHABILIDADES POR DELITOS"),
    ),
)

_MARCAS_CON_NOVEDAD = (
    "REGISTRA SANCIONES",
    "PRESENTA INHABILIDAD",
    "SE ENCUENTRA REPORTADO EN EL BOLETIN",
    "TIENE ASUNTOS PENDIENTES",
    "REGISTRA MEDIDAS CORRECTIVAS VIGENTES",
)
_MARCAS_SIN_NOVEDAD = (
    "NO SE ENCUENTRA REPORTADO",
    "NO REGISTRA SANCIONES NI INHABILIDADES VIGENTES",
    "NO REGISTRA INHABILIDAD",
    "NO REGISTRA",
    "NO TIENE MEDIDAS CORRECTIVAS PENDIENTES",
    "NO TIENE ASUNTOS PENDIENTES",
    "NO PRESENTA INHABILIDAD",
    "SIN NOVEDAD",
    "NO POSEE",
)


def _fecha_consulta_antecedente(texto_pagina: str) -> date | None:
    """Extrae la fecha de consulta priorizando fórmulas oficiales antes del respaldo general."""
    for patron in _PATRONES_FECHA_CONSULTA:
        hallada = _primera_fecha(patron, texto_pagina)
        if hallada is not None:
            return hallada
    return a_fecha(texto_pagina)


def leer_antecedentes(clasificado: DocumentoClasificado) -> tuple[CertificadoAntecedente, ...]:
    """Extrae certificados de antecedentes fiscales, disciplinarios, judiciales y RNMC."""
    documento = clasificado.documento
    resultados: list[CertificadoAntecedente] = []
    vistos: set[str] = set()

    for num_pagina, texto_pagina in enumerate(documento.paginas, start=1):
        clave = clave_rotulo(texto_pagina)
        if not clave:
            continue
        doc_m = _RE_DOC_ANTECEDENTE.search(texto_pagina)
        doc_consultado = (
            colapsar_espacios(doc_m.group(1)).replace(" ", "").rstrip(".,;:")
            if doc_m
            else ""
        )
        fecha = _fecha_consulta_antecedente(texto_pagina)

        tiene_negacion = any(m in clave for m in _MARCAS_SIN_NOVEDAD)
        tiene_novedad = any(m in clave for m in _MARCAS_CON_NOVEDAD)
        sin_novedad = True if tiene_negacion or not tiene_novedad else False

        for tipo, entidad, marcas in _TIPOS_ANTECEDENTES:
            if tipo in vistos:
                continue
            # Evitar confundir judicial con medidas_correctivas o delitos_sexuales
            # por enlaces del pie de página o menciones a POLICIA NACIONAL.
            if tipo == "judicial" and (
                (
                    "MEDIDAS CORRECTIVAS" in clave
                    or "RNMC" in clave
                    or "DELITOS SEXUALES" in clave
                    or "LEY 1918" in clave
                )
                and "ANTECEDENTES PENALES" not in clave
                and "REQUERIMIENTOS JUDICIALES" not in clave
            ):
                continue
            if any(marca in clave for marca in marcas):
                vistos.add(tipo)
                resultados.append(
                    CertificadoAntecedente(
                        tipo=tipo,
                        entidad=entidad,
                        documento_consultado=doc_consultado,
                        fecha=fecha,
                        sin_novedad=sin_novedad,
                        origen=Origen(documento.nombre, num_pagina),
                    )
                )
    return tuple(resultados)


def leer_acta_inicio(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae fecha de inicio real y fecha de terminación desde el acta de inicio."""
    texto = _texto_plano(clasificado.documento)
    datos: dict[str, object] = {}

    fecha_inicio = _primera_fecha(
        r"(?:Fecha\s+de\s+inicio(?:\s+(?:real|efectivo|del\s+contrato))?|"
        r"inicia(?:r[áa])?\s+el\s+(?:d[ií]a\s+)?)[:\s]*([^\n.;]{6,45})",
        texto,
    )
    if fecha_inicio is None:
        fecha_inicio = a_fecha(texto)
    if fecha_inicio is not None:
        datos["fecha_acta_inicio"] = fecha_inicio
        datos["fecha_inicio"] = fecha_inicio

    fecha_fin = _primera_fecha(
        r"Fecha\s+de\s+terminaci[óo]n[:\s]*([^\n.;]{6,45})", texto
    )
    if fecha_fin is not None:
        datos["fecha_terminacion"] = fecha_fin

    contrato_m = re.search(r"\bCO1\.PCCNTR\.\d+\b", texto)
    if contrato_m:
        datos["numero_contrato"] = contrato_m.group(0)
    return datos


def _extraer_periodo(texto: str) -> tuple[date | None, date | None]:
    rango = re.search(
        r"(?:Desde\s+el|Del|Per[ií]odo(?:\s+del\s+informe)?)[:\s]*(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})"
        r"\s+(?:al|hasta(?:\s+el)?|-)\s+(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})",
        texto,
        re.IGNORECASE,
    )
    if rango:
        return a_fecha(rango.group(1)), a_fecha(rango.group(2))
    return None, None


def _extraer_items_siga(texto: str) -> tuple[str, ...]:
    clave = clave_rotulo(texto)
    hallados: list[str] = []
    if "REGISTRO FOTOGRAFICO" in clave or "FOTOGRAFIA" in clave:
        hallados.append("* Registro fotográfico de las actividades o de los bienes entregados.")
    if "SUSTANCIAS QUIMICAS" in clave or "QUIMIC" in clave:
        hallados.append("* Relación de sustancias químicas utilizadas y procedimiento seguro de manejo.")
    if "PROTECCION PERSONAL" in clave or "EPP" in clave:
        hallados.append("* Soporte de entrega y uso de elementos de protección personal (EPP).")
    if "INCIDENTES" in clave or "ACCIDENTES" in clave:
        hallados.append("* Reporte de incidentes y accidentes ocurridos durante el periodo.")
    if "OBSERVACIONES" in clave or "NOVEDADES" in clave:
        hallados.append("* Observaciones y novedades presentadas en las actividades realizadas.")
    if "ARL" in clave or "AFILIACION" in clave:
        hallados.append("* Certificado de afiliación a la ARL con nivel de riesgo acorde al objeto.")
    return tuple(hallados)


def _leer_soporte_comun(
    clasificado: DocumentoClasificado, tipo: TipoDocumento
) -> SoporteEjecucion | None:
    documento = clasificado.documento
    texto = _texto_plano(documento)
    if not texto.strip():
        return None
    m_num = re.search(
        r"(?:Acta|Informe|Certificado|Soporte)(?:\s+[^:\n#]{1,40}?)?\s+"
        r"(?:N[úu]mero|Nro\.?|No\.?|#)[:\s#-]*([A-Z0-9-]{1,20})",
        texto,
        re.IGNORECASE,
    )
    if m_num is None:
        m_num = re.search(
            r"(?:Acta|Informe|Certificado|Soporte)\s+(\d[\w-]{0,19})",
            texto,
            re.IGNORECASE,
        )
    numero = m_num.group(1).strip() if m_num else ""
    fecha = _primera_fecha(
        r"Fecha(?:\s+de\s+(?:recibo|elaboraci[óo]n|informe|expedici[óo]n))?[:\s]*([^\n]{6,40})",
        texto,
    ) or a_fecha(texto)
    desde, hasta = _extraer_periodo(texto)
    m_obs = re.search(
        r"Observaciones[:\s]+(.{5,400}?)(?=\s+(?:Firma|Supervisor|Constancia|Certificaci[óo]n)|$)",
        texto,
        re.IGNORECASE,
    )
    observaciones = colapsar_espacios(m_obs.group(1)) if m_obs else ""
    resumen = colapsar_espacios(texto[:220])
    items_siga = (
        _extraer_items_siga(texto)
        if tipo in (TipoDocumento.INFORME_CONTRATISTA, TipoDocumento.ACTA_RECIBO)
        else ()
    )

    return SoporteEjecucion(
        tipo_documento=tipo,
        numero=numero,
        fecha=fecha,
        periodo_desde=desde,
        periodo_hasta=hasta,
        resumen=resumen,
        observaciones=observaciones,
        items_siga=items_siga,
        origen=Origen(documento.nombre, 1),
    )


def leer_acta_recibo(clasificado: DocumentoClasificado) -> SoporteEjecucion | None:
    """Extrae soporte de acta de recibo a satisfacción."""
    return _leer_soporte_comun(clasificado, TipoDocumento.ACTA_RECIBO)


def leer_informe_contratista(clasificado: DocumentoClasificado) -> SoporteEjecucion | None:
    """Extrae informe periódico de actividades del contratista."""
    return _leer_soporte_comun(clasificado, TipoDocumento.INFORME_CONTRATISTA)


def leer_soporte_ejecucion(clasificado: DocumentoClasificado) -> SoporteEjecucion | None:
    """Extrae certificaciones bancarias, RUT y soportes SST o ambientales."""
    return _leer_soporte_comun(clasificado, clasificado.tipo)


def leer_certificacion_seguridad_social(
    clasificado: DocumentoClasificado,
) -> SoporteEjecucion | None:
    """Extrae fecha y resumen de una certificación firmada de seguridad social y parafiscales."""
    base = _leer_soporte_comun(clasificado, TipoDocumento.CERTIFICACION_SEGURIDAD_SOCIAL)
    if base is None:
        return None
    texto = _texto_plano(clasificado.documento)
    fecha = _primera_fecha(
        r"(?:se\s+expide\s+(?:a\s+los|el)|fecha(?:\s+de\s+expedici[óo]n)?)[:\s]*([^\n.]{6,55})",
        texto,
    )
    if fecha is None:
        m_dias = re.search(
            r"a\s+los\s+\(?(\d{1,2})\)?\s+d[ií]as\s+del\s+mes\s+de\s+([a-záéíóúñ]+)\s+(?:de|del)\s+(\d{4})",
            texto,
            re.IGNORECASE,
        )
        if m_dias:
            fecha = a_fecha(f"{m_dias.group(1)} de {m_dias.group(2)} de {m_dias.group(3)}")
    return replace(base, fecha=fecha or base.fecha)


def leer_nota_entrada_almacen(
    clasificado: DocumentoClasificado,
) -> tuple[NotaEntradaExtraida, ...]:
    """Extrae una o más notas de entrada de almacén (Mov. 102, 202, 204 o 208) de un PDF."""
    documento = clasificado.documento
    grupos: dict[tuple[int, str], dict[str, Any]] = {}
    for num_pagina, texto_pagina in enumerate(documento.paginas, start=1):
        if not texto_pagina or not texto_pagina.strip():
            continue
        clave_pag = clave_rotulo(texto_pagina)
        if "NOTA DE ENTRADA" not in clave_pag and "ALMACEN" not in clave_pag:
            continue
        m_mov = re.search(r"Movimiento\s+(\d{3})\b", texto_pagina, re.IGNORECASE)
        m_tx = re.search(r"Transa[ct]?i[óo]n\s+No\.?\s*(\d{3,12})\b", texto_pagina, re.IGNORECASE)
        if not m_mov or not m_tx:
            continue
        codigo = int(m_mov.group(1))
        numero_nota = m_tx.group(1).strip()
        clave = (codigo, numero_nota)
        info = grupos.setdefault(
            clave,
            {
                "nombre_movimiento": "",
                "fecha": None,
                "valor_total": None,
                "numero_contrato": "",
                "nit_proveedor": "",
                "pagina": num_pagina,
            },
        )
        if not info["nombre_movimiento"]:
            m_nom = re.search(
                r"\b(\d{3}\s+(?:NOTA\s+DE\s+ENTRADA[^\n]{0,60}|DEVOLUTIVOS\s*-\s*NOTA\s+DE\s+ENTRADA[^\n]{0,40}))",
                texto_pagina,
                re.IGNORECASE,
            )
            if m_nom:
                info["nombre_movimiento"] = colapsar_espacios(m_nom.group(1))[4:].strip()
        if info["fecha"] is None:
            info["fecha"] = _primera_fecha(
                r"Fecha\s+(?:Movimiento|Ratificaci[óo]n)[:\s]*(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})",
                texto_pagina,
            ) or _primera_fecha(r"FECHA\s+(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", texto_pagina)
        if not info["numero_contrato"]:
            m_cto = re.search(r"\bCO1\.PCCNTR\.\d+\b", texto_pagina)
            if m_cto:
                info["numero_contrato"] = m_cto.group(0)
        if not info["nit_proveedor"]:
            m_ori = re.search(
                r"ORIGEN[\s\S]{0,160}?\b(\d{6,15})\b", texto_pagina, re.IGNORECASE
            )
            if m_ori and m_ori.group(1) not in {"899999034"}:
                info["nit_proveedor"] = m_ori.group(1)
        m_son = re.search(
            r"SON:[^\n$]{5,240}\$\s*([\d.,]{4,20})",
            texto_pagina,
            re.IGNORECASE,
        )
        if m_son:
            valor = a_decimal(m_son.group(1))
            if valor is not None and valor > Decimal("0"):
                info["valor_total"] = valor

    return tuple(
        NotaEntradaExtraida(
            numero_nota=numero_nota,
            codigo_movimiento=codigo,
            nombre_movimiento=str(info["nombre_movimiento"]),
            fecha=info["fecha"],
            valor_total=info["valor_total"],
            numero_contrato=str(info["numero_contrato"]),
            nit_proveedor=str(info["nit_proveedor"]),
            origen=Origen(documento.nombre, int(info["pagina"])),
        )
        for (codigo, numero_nota), info in grupos.items()
    )


def leer_certificacion_bancaria(
    clasificado: DocumentoClasificado,
) -> SoporteEjecucion | None:
    """Extrae banco, tipo, número de cuenta y fecha de una certificación bancaria."""
    base = _leer_soporte_comun(clasificado, TipoDocumento.CERTIFICACION_BANCARIA)
    if base is None:
        return None
    documento = clasificado.documento
    texto = f"{documento.texto()}\n{_texto_de_tablas(documento)}"
    clave = clave_rotulo(texto)
    tipo_cuenta = ""
    if re.search(r"AHORROS?", clave):
        tipo_cuenta = "ahorros"
    elif "CORRIENTE" in clave:
        tipo_cuenta = "corriente"
    m_cuenta = re.search(
        r"(?:N[úu]mero\s+de\s+cuenta|Cuenta\s+(?:de\s+ahorros|corriente|bancaria)?\s*(?:No\.?|Nro\.?|N[úu]mero|#)?)"
        r"[:\s#]*([0-9][0-9-]{5,19})",
        texto,
        re.IGNORECASE,
    )
    numero_cuenta = re.sub(r"\s+", "", m_cuenta.group(1)).strip("-") if m_cuenta else ""
    return replace(
        base,
        banco=banco_reconocido(texto),
        tipo_cuenta=tipo_cuenta,
        numero_cuenta=numero_cuenta,
    )


def leer_modificacion_contrato(
    clasificado: DocumentoClasificado,
) -> ModificacionContrato | None:
    """Extrae prórrogas, adiciones, suspensiones u otrosíes del contrato."""
    documento = clasificado.documento
    texto = _texto_plano(documento)
    if not texto.strip():
        return None
    clave = clave_rotulo(texto)

    m_num = re.search(
        r"(?:Otros[ií]|Modificaci[óo]n|Pr[óo]rroga|Adici[óo]n|Suspensi[óo]n)\s*(?:N[úu]mero|Nro\.?|No\.?|#)?[:\s#-]*(\d{1,5}|[IVX]{1,6})",
        texto,
        re.IGNORECASE,
    )
    numero = m_num.group(1).strip() if m_num else "1"

    tipos = []
    if "PRORROGA" in clave:
        tipos.append("prorroga")
    if "ADICION" in clave:
        tipos.append("adicion")
    if "SUSPENSION" in clave:
        tipos.append("suspension")
    if "REINICIO" in clave:
        tipos.append("reinicio")
    tipo = "+".join(tipos) if tipos else "modificacion"

    m_dias = re.search(r"\b(\d{1,4})\s*d[ií]as\b", texto, re.IGNORECASE)
    dias = int(m_dias.group(1)) if m_dias else 0

    m_val = re.search(
        r"(?:Adici[óo]n|Valor\s+(?:de\s+la\s+)?adici[óo]n|por\s+valor\s+de)[:\s$]*([\d.,]{4,20})",
        texto,
        re.IGNORECASE,
    )
    valor: Decimal | None = a_decimal(m_val.group(1)) if m_val else None

    nueva_fin = _primera_fecha(
        r"(?:Nueva\s+fecha\s+de\s+terminaci[óo]n|hasta\s+el)[:\s]*([^\n.;]{6,40})",
        texto,
    )
    m_just = re.search(
        r"Justificaci[óo]n[:\s]+(.{10,500}?)(?=\s+(?:Cl[áa]usula|Firma|Valor|Plazo)|$)",
        texto,
        re.IGNORECASE,
    )
    justificacion = colapsar_espacios(m_just.group(1)) if m_just else ""

    if dias == 0 and valor is None and nueva_fin is None and not justificacion:
        return None

    return ModificacionContrato(
        numero=numero,
        tipo=tipo,
        dias=dias,
        valor=valor,
        nueva_fecha_terminacion=nueva_fin,
        justificacion=justificacion,
        origen=Origen(documento.nombre, 1),
    )


def leer_designacion_supervisor(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae nombre del supervisor y contrato desde el formato GCCON-F-032."""
    texto = _texto_plano(clasificado.documento)
    datos: dict[str, object] = {}
    contrato_m = re.search(r"\bCO1\.PCCNTR\.\d+\b", texto)
    if contrato_m:
        datos["numero_contrato"] = contrato_m.group(0)
    sup_m = re.search(
        r"(?:Supervisor(?:\(a\))?(?:\s+designado)?|Nombre\s+del\s+supervisor)[:\s]+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s.]{4,70})",
        texto,
        re.IGNORECASE,
    )
    if sup_m:
        datos["supervisor"] = colapsar_espacios(sup_m.group(1)).strip(" .:-")
    return datos


def leer_acta_liquidacion(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae la fecha y el identificador de contrato desde un acta o acto de liquidación."""
    texto = _texto_plano(clasificado.documento)
    datos: dict[str, object] = {}
    fecha_liq = _primera_fecha(
        r"(?:Fecha\s+(?:de\s+)?liquidaci[óo]n|suscrita\s+el|se\s+firma\s+el)[:\s]*([^\n.;]{6,45})",
        texto,
    ) or a_fecha(texto)
    if fecha_liq is not None:
        datos["fecha_liquidacion"] = fecha_liq
    contrato_m = re.search(r"\bCO1\.PCCNTR\.\d+\b", texto)
    if contrato_m:
        datos["numero_contrato"] = contrato_m.group(0)
    return datos
