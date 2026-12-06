"""Verificación web asistida de pólizas de cumplimiento (dominio puro).

No ejecuta peticiones de red ni elude controles CAPTCHA. Centraliza el catálogo oficial de
portales de verificación por aseguradora, genera la ficha lista para consultar en línea
(incluidas variantes de caracteres ambiguos en OCR) y analiza de forma determinista el
resultado devuelto por el portal para completar la póliza en el informe sin inventar datos.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from app.dominio.evidencias_obligaciones import clave_amparo_canonica
from app.dominio.modelos import (
    Amparo,
    DatosPublicosSecop,
    EstadoConsulta,
    EstadoResaltado,
    Garantia,
    GarantiaExigida,
)
from app.dominio.normalizacion import (
    a_decimal,
    a_fecha,
    clave_rotulo,
    colapsar_espacios,
    formatear_fecha,
    formatear_pesos,
    sin_tildes,
)

_AMPAROS_PORTAL = (
    "Cumplimiento del contrato",
    "Calidad y correcto funcionamiento de los bienes",
    "Calidad de los bienes",
    "Calidad de los elementos",
    "Calidad del servicio",
    "Pago de salarios, prestaciones sociales legales e indemnizaciones laborales",
    "Salarios y prestaciones sociales",
    "Estabilidad y calidad de la obra",
    "Buen manejo y correcta inversión del anticipo",
    "Devolución del pago anticipado",
    "Responsabilidad civil extracontractual",
    "Seriedad de la oferta",
    "Cumplimiento",
)

_RE_FECHA = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})\b"
)
_RE_MONTO = re.compile(
    r"(?:\$\s*|COP\s*)([\d.,]{4,20})|([\d.,]{5,20})\s*COP",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PortalAseguradora:
    """Canal oficial de consulta de pólizas de cumplimiento para una aseguradora."""

    aseguradora: str
    aliases: tuple[str, ...]
    url_consulta: str
    ramo_sugerido: str
    campos_requeridos: tuple[str, ...]
    requiere_captcha: bool
    instrucciones: str
    correo_soporte: str = ""
    telefono_soporte: str = ""


CATALOGO_PORTALES_POLIZA: tuple[PortalAseguradora, ...] = (
    PortalAseguradora(
        aseguradora="Compañía Mundial de Seguros S.A.",
        aliases=("MUNDIAL", "SEGUROS MUNDIAL"),
        url_consulta="https://productos.mundialseguros.com.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Anexo / certificado", "Código de seguridad"),
        requiere_captcha=True,
        instrucciones=(
            "Ingresa al módulo de clientes, selecciona el ramo «Cumplimiento», digita el "
            "número de póliza, anexo o certificado y el código de seguridad, resuelve el "
            "reCAPTCHA y pega el resultado devuelto en pantalla."
        ),
        correo_soporte="mundial@segurosmundial.com.co",
        telefono_soporte="(601) 327 4712 / 01 8000 111 935",
    ),
    PortalAseguradora(
        aseguradora="Seguros del Estado S.A.",
        aliases=("SEGUROS DEL ESTADO",),
        url_consulta="https://consultapoliza.segurosdelestado.com/ConsultaPoliza/",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Número de anexo", "Identificación del tomador o asegurado"),
        requiere_captcha=True,
        instrucciones=(
            "Ingresa al portal de consulta, registra el número de póliza, el anexo y el "
            "documento del tomador o asegurado, completa la validación visual y pega los "
            "amparos y vigencias consultados."
        ),
        correo_soporte="verificacion.polizas.cumplimiento@segurosdelestado.com",
        telefono_soporte="310 327 9980",
    ),
    PortalAseguradora(
        aseguradora="Seguros Generales Suramericana S.A.",
        aliases=("SURAMERICANA", "SEGUROS SURA"),
        url_consulta="https://www.segurossura.com.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Documento del tomador o asegurado"),
        requiere_captcha=True,
        instrucciones=(
            "Consulta la autenticidad de la póliza en el portal de Seguros Sura o mediante "
            "su canal oficial de verificación de cumplimiento y registra el resultado."
        ),
    ),
    PortalAseguradora(
        aseguradora="La Previsora S.A. Compañía de Seguros",
        aliases=("PREVISORA",),
        url_consulta="https://www.previsora.gov.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Número de anexo o certificado"),
        requiere_captcha=True,
        instrucciones=(
            "Valida la carátula en el portal institucional de La Previsora y pega la "
            "información oficial de amparos, vigencias y valores asegurados."
        ),
    ),
    PortalAseguradora(
        aseguradora="Seguros Comerciales Bolívar S.A.",
        aliases=("BOLIVAR",),
        url_consulta="https://www.segurosbolivar.com",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Documento del tomador"),
        requiere_captcha=True,
        instrucciones=(
            "Verifica la póliza en la sección de consultas de Seguros Bolívar y registra "
            "los datos confirmados."
        ),
    ),
    PortalAseguradora(
        aseguradora="Aseguradora Solidaria de Colombia",
        aliases=("SOLIDARIA",),
        url_consulta="https://aseguradorasolidaria.com.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Anexo / certificado"),
        requiere_captcha=True,
        instrucciones=(
            "Valida la póliza en el portal de Aseguradora Solidaria y pega el detalle "
            "devuelto para completar el informe."
        ),
    ),
    PortalAseguradora(
        aseguradora="Allianz Seguros S.A.",
        aliases=("ALLIANZ",),
        url_consulta="https://www.allianz.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Documento del tomador"),
        requiere_captcha=True,
        instrucciones=(
            "Consulta la póliza en el portal oficial de Allianz Colombia y pega los amparos "
            "y vigencias confirmados."
        ),
    ),
    PortalAseguradora(
        aseguradora="AXA Colpatria Seguros S.A.",
        aliases=("AXA", "COLPATRIA"),
        url_consulta="https://www.axacolpatria.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Documento del tomador"),
        requiere_captcha=True,
        instrucciones=(
            "Verifica la póliza en el portal de AXA Colpatria y pega los datos confirmados."
        ),
    ),
    PortalAseguradora(
        aseguradora="Mapfre Seguros Generales de Colombia S.A.",
        aliases=("MAPFRE",),
        url_consulta="https://www.mapfre.com.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Documento del tomador"),
        requiere_captcha=True,
        instrucciones=(
            "Valida la póliza en el portal oficial de Mapfre Colombia y pega el resultado."
        ),
    ),
    PortalAseguradora(
        aseguradora="Chubb Seguros Colombia S.A.",
        aliases=("CHUBB",),
        url_consulta="https://www.chubb.com/co-es/",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Anexo / certificado"),
        requiere_captcha=True,
        instrucciones=(
            "Consulta la autenticidad de la póliza en Chubb Colombia y registra el detalle."
        ),
    ),
    PortalAseguradora(
        aseguradora="Liberty Seguros S.A.",
        aliases=("LIBERTY",),
        url_consulta="https://www.libertyseguros.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Documento del tomador"),
        requiere_captcha=True,
        instrucciones=(
            "Verifica la póliza en el portal de Liberty Seguros y pega el detalle confirmado."
        ),
    ),
    PortalAseguradora(
        aseguradora="Zurich Colombia Seguros S.A.",
        aliases=("ZURICH",),
        url_consulta="https://www.zurichseguros.com.co",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Documento del tomador"),
        requiere_captcha=True,
        instrucciones=(
            "Valida la póliza en Zurich Colombia y pega los amparos verificados."
        ),
    ),
    PortalAseguradora(
        aseguradora="La Equidad Seguros Generales O.C.",
        aliases=("EQUIDAD",),
        url_consulta="https://www.laequidadseguros.coop",
        ramo_sugerido="Cumplimiento",
        campos_requeridos=("Número de póliza", "Anexo / certificado"),
        requiere_captcha=True,
        instrucciones=(
            "Consulta la póliza en el portal oficial de La Equidad Seguros y pega el resultado."
        ),
    ),
)


@dataclass(frozen=True)
class FichaVerificacionPoliza:
    """Datos preparados para verificar una póliza en el portal de la aseguradora."""

    aseguradora: str
    portal: PortalAseguradora | None
    url_consulta: str
    requiere_captcha: bool
    campos_consulta: dict[str, str]
    variantes_codigo_seguridad: tuple[str, ...]
    campos_faltantes: tuple[str, ...]
    advertencias: tuple[str, ...]
    instrucciones: str
    contraste_secop: dict[str, str] = field(default_factory=dict)
    url_qr: str = ""


@dataclass(frozen=True)
class ResultadoVerificacionPortal:
    """Datos estructurados extraídos de la consulta en el portal de la aseguradora."""

    titulo: str = ""
    aseguradora: str = ""
    numero_poliza: str = ""
    anexo: str = ""
    certificado: str = ""
    codigo_seguridad: str = ""
    fecha_expedicion: date | None = None
    fecha_aprobacion: date | None = None
    estado_poliza: str = ""
    tomador: str = ""
    asegurado: str = ""
    amparos: tuple[Amparo, ...] = ()
    fuente: str = ""
    url_qr: str = ""


def buscar_portal_aseguradora(aseguradora: str) -> PortalAseguradora | None:
    """Busca el portal oficial correspondiente a una aseguradora por nombre o alias."""
    clave = clave_rotulo(aseguradora)
    if not clave:
        return None
    for portal in CATALOGO_PORTALES_POLIZA:
        if any(alias in clave for alias in portal.aliases):
            return portal
    return None


def generar_variantes_codigo_seguridad(codigo: str) -> tuple[str, ...]:
    """Genera variantes frecuentes ante confusión visual/OCR (0/O, 1/I/l y relleno Base64)."""
    limpio = codigo.strip()
    if not limpio:
        return ()
    cuerpo = limpio.rstrip("=")
    sufijo = limpio[len(cuerpo) :]
    candidatos: list[str] = [limpio]
    faltante = (-len(cuerpo)) % 4
    if len(cuerpo) >= 20 and faltante in (1, 2):
        rellenado = cuerpo + ("=" * faltante)
        if rellenado not in candidatos:
            candidatos.append(rellenado)
    bases = tuple(candidatos)
    for origen, destino in (("0", "O"), ("O", "0"), ("1", "I"), ("I", "1"), ("l", "1")):
        if origen not in cuerpo:
            continue
        for base in bases:
            base_cuerpo = base.rstrip("=")
            base_sufijo = base[len(base_cuerpo) :]
            variante = base_cuerpo.replace(origen, destino) + base_sufijo
            if variante not in candidatos:
                candidatos.append(variante)
    return tuple(candidatos[:4])


def _contraste_secop_poliza(
    datos_secop: DatosPublicosSecop | None,
    fecha_expedicion: date | None = None,
) -> dict[str, str]:
    if datos_secop is None or not datos_secop.consultado:
        return {}
    contraste: dict[str, str] = {}
    consulta_gar = next(
        (c for c in datos_secop.consultas if c.dataset == "gjp9-cutm" and c.verdad_del_conjunto is not None),
        None,
    )
    corte_txt = (
        formatear_fecha(consulta_gar.verdad_del_conjunto.date())
        if consulta_gar is not None and consulta_gar.verdad_del_conjunto is not None
        else ""
    )
    if corte_txt:
        contraste["corte_secop_garantias"] = corte_txt

    if datos_secop.garantias:
        numeros = ", ".join(
            g.numero_poliza or g.aseguradora or g.titulo for g in datos_secop.garantias
        )
        contraste["estado_secop_garantias"] = f"Publicada en gjp9-cutm ({numeros})"
    elif datos_secop.garantias_rechazadas:
        contraste["estado_secop_garantias"] = (
            f"Solo registra {len(datos_secop.garantias_rechazadas)} póliza(s) rechazada(s) en gjp9-cutm"
        )
    else:
        rezagada = bool(
            consulta_gar is not None
            and consulta_gar.verdad_del_conjunto is not None
            and (
                consulta_gar.estado is EstadoConsulta.REZAGADO
                or (
                    fecha_expedicion is not None
                    and consulta_gar.verdad_del_conjunto.date() < fecha_expedicion
                )
            )
        )
        if rezagada:
            contraste["estado_secop_garantias"] = (
                f"Sin publicación en gjp9-cutm todavía (corte público al {corte_txt}, "
                "anterior a la póliza)"
            )
        else:
            contraste["estado_secop_garantias"] = "Sin publicación en gjp9-cutm todavía"

    prov = datos_secop.proveedor_publico
    if prov is not None:
        if prov.nombre:
            contraste["proveedor_nombre"] = prov.nombre
        if prov.nit:
            contraste["proveedor_nit"] = prov.nit
        if prov.activo is not None:
            contraste["proveedor_activo"] = "Activo" if prov.activo else "Inactivo"
        if prov.direccion:
            contraste["proveedor_direccion"] = prov.direccion
        if prov.telefono:
            contraste["proveedor_telefono"] = prov.telefono
        ubicacion = ", ".join(p for p in (prov.municipio, prov.departamento) if p)
        if ubicacion:
            contraste["proveedor_ubicacion"] = ubicacion
    return contraste


def preparar_verificacion_poliza(
    garantia: Garantia,
    nit_contratista: str = "",
    numero_contrato: str = "",
    datos_secop: DatosPublicosSecop | None = None,
) -> FichaVerificacionPoliza:
    """Construye la ficha asistida de verificación web sin inventar datos faltantes."""
    portal = buscar_portal_aseguradora(garantia.aseguradora)
    campos_consulta = {
        "aseguradora": garantia.aseguradora.strip(),
        "numero_poliza": garantia.numero_poliza.strip(),
        "anexo": garantia.anexo.strip(),
        "certificado": garantia.certificado.strip(),
        "codigo_seguridad": garantia.codigo_seguridad.strip(),
        "nit_tomador": nit_contratista.strip(),
        "numero_contrato": numero_contrato.strip(),
    }

    faltantes: list[str] = []
    if not campos_consulta["numero_poliza"]:
        faltantes.append("Número de póliza")
    if not campos_consulta["certificado"] and not campos_consulta["anexo"]:
        faltantes.append("Anexo o certificado")
    if (
        portal is not None
        and "Código de seguridad" in portal.campos_requeridos
        and not campos_consulta["codigo_seguridad"]
    ):
        faltantes.append("Código de seguridad")

    variantes = generar_variantes_codigo_seguridad(campos_consulta["codigo_seguridad"])
    advertencias: list[str] = []
    if (
        not campos_consulta["numero_poliza"]
        or "confirmar" in campos_consulta["numero_poliza"].lower()
    ):
        advertencias.append(
            "El número de póliza no se leyó con certeza desde el PDF; confírmalo en la carátula antes de consultar."
        )
    if len(variantes) > 1:
        advertencias.append(
            "El código de seguridad contiene caracteres propensos a confusión visual (0/O o 1/I/l); prueba las variantes sugeridas si el portal rechaza la primera."
        )
    if portal is not None and portal.requiere_captcha:
        advertencias.append(
            "El portal oficial exige completar un control CAPTCHA humano; la aplicación no lo automatiza."
        )
    if (
        "APROB" in clave_rotulo(garantia.estado_secop_contrato)
        and garantia.fecha_aprobacion is None
    ):
        entrega = (
            f" (entregada el {formatear_fecha(garantia.fecha_entrega_secop)})"
            if garantia.fecha_entrega_secop is not None
            else ""
        )
        advertencias.append(
            f"El contrato en SECOP II reporta la garantía en estado «Aprobada»{entrega}, "
            "pero sin fecha explícita de aprobación; consúltala en el Detalle del proceso o importa su captura."
        )

    instrucciones = (
        portal.instrucciones
        if portal is not None
        else (
            "Consulta el portal oficial de la aseguradora o verifica la carátula en el Ítem 2 "
            "«Conditions › Detalle» del SECOP II y pega los datos confirmados."
        )
    )
    contraste = _contraste_secop_poliza(
        datos_secop, fecha_expedicion=garantia.fecha_expedicion
    )
    if garantia.id_garantia_secop:
        contraste["id_garantia_secop"] = garantia.id_garantia_secop
    if garantia.fecha_entrega_secop is not None:
        contraste["fecha_entrega_secop"] = formatear_fecha(garantia.fecha_entrega_secop)
    return FichaVerificacionPoliza(
        aseguradora=portal.aseguradora if portal is not None else campos_consulta["aseguradora"],
        portal=portal,
        url_consulta=portal.url_consulta if portal is not None else "",
        requiere_captcha=portal.requiere_captcha if portal is not None else False,
        campos_consulta=campos_consulta,
        variantes_codigo_seguridad=variantes,
        campos_faltantes=tuple(faltantes),
        advertencias=tuple(advertencias),
        instrucciones=instrucciones,
        contraste_secop=contraste,
        url_qr=garantia.url_qr.strip(),
    )


def validar_extraccion_poliza(
    garantia: Garantia,
    valor_contrato: Decimal | None = None,
    garantias_exigidas: tuple[GarantiaExigida, ...] = (),
    total_declarado: Decimal | None = None,
) -> Garantia:
    """Valida montos extraídos desde imagen (OCR o IA) mediante cruce aritmético determinista."""
    if garantia.origen_extraccion not in {"ocr_local", "ia_vision"}:
        return garantia
    con_valor = [a for a in garantia.amparos if a.valor is not None]
    if not con_valor:
        return garantia

    esperados: dict[str, Decimal] = {}
    if valor_contrato is not None and valor_contrato > 0:
        for exigida in garantias_exigidas:
            if exigida.porcentaje is not None and exigida.porcentaje > 0:
                clave = clave_amparo_canonica(exigida.amparo)
                esperados[clave] = (
                    valor_contrato * exigida.porcentaje / Decimal("100")
                ).quantize(Decimal("0.01"))

    suma_cuadra = False
    if total_declarado is not None and len(con_valor) == len(garantia.amparos):
        suma_total = sum((a.valor for a in con_valor if a.valor is not None), Decimal("0"))
        suma_cuadra = abs(suma_total - total_declarado) <= Decimal("2")

    actualizados: list[Amparo] = []
    discrepancias: list[str] = []
    sin_referencia = False

    for amparo in garantia.amparos:
        if amparo.valor is None:
            actualizados.append(amparo)
            continue
        esperado = esperados.get(clave_amparo_canonica(amparo.nombre))
        if esperado is not None:
            if abs(amparo.valor - esperado) <= Decimal("5"):
                actualizados.append(
                    replace(amparo, resaltado_valor=EstadoResaltado.NINGUNO)
                )
            else:
                actualizados.append(
                    replace(amparo, resaltado_valor=EstadoResaltado.POR_CONFIRMAR)
                )
                discrepancias.append(
                    f"{amparo.nombre}: leído {formatear_pesos(amparo.valor)} frente a "
                    f"{formatear_pesos(esperado)} esperado según el contrato"
                )
        elif suma_cuadra:
            actualizados.append(replace(amparo, resaltado_valor=EstadoResaltado.NINGUNO))
        else:
            actualizados.append(replace(amparo, resaltado_valor=EstadoResaltado.POR_CONFIRMAR))
            sin_referencia = True

    if discrepancias:
        nota = "Revisar en carátula: " + "; ".join(discrepancias) + "."
    elif sin_referencia:
        nota = (
            "Montos extraídos desde imagen sin cruce aritmético completo; "
            "confírmalos en la carátula."
        )
    else:
        nota = "Cruce aritmético verificado contra el contrato y la carátula."

    return replace(garantia, amparos=tuple(actualizados), nota_validacion=nota)


def _extraer_campo_texto(patron: str, texto: str) -> str:
    coincidencia = re.search(patron, texto, re.IGNORECASE)
    if coincidencia is None:
        return ""
    return colapsar_espacios(coincidencia.group(1))


def _siguiente_amparo(clave: str, inicio: int) -> int:
    fin = min(inicio + 240, len(clave))
    for candidato in _AMPAROS_PORTAL:
        pos = clave.find(clave_rotulo(candidato), inicio)
        if inicio <= pos < fin:
            fin = pos
    return fin


def _amparos_desde_texto_portal(texto: str) -> tuple[Amparo, ...]:
    limpio = sin_tildes(colapsar_espacios(texto))
    clave = limpio.upper()
    amparos: list[Amparo] = []
    vistos: set[str] = set()
    for nombre in _AMPAROS_PORTAL:
        clave_nombre = clave_rotulo(nombre)
        if clave_nombre in vistos or (
            clave_nombre == "CUMPLIMIENTO" and "CUMPLIMIENTO DEL CONTRATO" in vistos
        ):
            continue
        for coincidencia in re.finditer(rf"\b{re.escape(clave_nombre)}\b", clave):
            pos = coincidencia.start()
            if re.search(
                r"(?:POLIZA\s+DE(?:\s+SEGURO\s+DE)?|GARANTIA(?:\s+UNICA)?\s+DE|RAMO)\s+$",
                clave[max(0, pos - 40) : pos],
            ):
                continue
            fin = _siguiente_amparo(clave, pos + len(clave_nombre))
            ventana = limpio[pos:fin]
            fechas = [f for f in (a_fecha(m) for m in _RE_FECHA.findall(ventana)) if f is not None]
            monto_m = _RE_MONTO.search(ventana)
            valor = a_decimal(monto_m.group(1) or monto_m.group(2)) if monto_m else None
            if valor is None and len(fechas) < 2:
                continue
            vistos.add(clave_nombre)
            amparos.append(
                Amparo(
                    nombre=nombre,
                    desde=fechas[0] if fechas else None,
                    hasta=fechas[1] if len(fechas) > 1 else None,
                    valor=valor,
                    resaltado_valor=EstadoResaltado.NINGUNO,
                )
            )
            break
    return tuple(amparos)


def parsear_resultado_portal_poliza(
    texto: str,
    aseguradora_referencia: str = "",
    fuente: str = "",
) -> ResultadoVerificacionPortal:
    """Extrae de forma determinista los datos de verificación copiados del portal web."""
    crudo = (texto or "").strip()
    if not crudo:
        raise ValueError(
            "Pega el resultado devuelto por el portal de la aseguradora para verificar la póliza."
        )

    numero_poliza = _extraer_campo_texto(
        r"(?:N[úu]mero\s*(?:de\s*)?p[óo]liza|Nro\.?\s*(?:de\s*)?p[óo]liza|No\.?\s*p[óo]liza|P[óo]liza)[:\t #-]+([A-Z0-9-]*\d[A-Z0-9-]{2,29})",
        crudo,
    )
    anexo = _extraer_campo_texto(
        r"(?:No\.?\s*Anexo|Anexo(?:\s*No\.?)?)[:\t #-]+(\d{1,8})\b",
        crudo,
    )
    certificado = _extraer_campo_texto(
        r"(?:Certificado\s+o\s+(?:de\s+)?anexo|No\.?\s*Certificado|Certificado(?:\s*No\.?)?)[:\t #-]+(\d{1,12})\b",
        crudo,
    )
    codigo_seguridad = _extraer_campo_texto(
        r"C[óo]digo\s+de\s+Seguridad[:\t ]+([A-Za-z0-9+/=_-]{8,64})",
        crudo,
    )
    fecha_exp_txt = _extraer_campo_texto(
        r"Fecha\s*(?:de\s*)?expedici[óo]n[:\t ]+([^\n|;]{6,30})",
        crudo,
    )
    fecha_expedicion = a_fecha(fecha_exp_txt) if fecha_exp_txt else None
    fecha_apr_txt = _extraer_campo_texto(
        r"(?:Fecha\s*(?:de\s*)?aprobaci[óo]n(?:\s+de\s+(?:la\s+)?garant[ií]a)?|Aprobada\s+el|Aprobado\s+el)[:\t |]+([^\n|;]{6,30})",
        crudo,
    )
    fecha_aprobacion = a_fecha(fecha_apr_txt) if fecha_apr_txt else None
    estado_poliza = _extraer_campo_texto(
        r"Estado(?:\s+de\s+la\s+p[óo]liza)?[:\t ]+([A-Za-zÁÉÍÓÚÑáéíóúñ ]{3,30})",
        crudo,
    )
    aseguradora_txt = _extraer_campo_texto(
        r"Aseguradora[:\t ]+([^\n|]{3,80})",
        crudo,
    )
    tomador = _extraer_campo_texto(
        r"Tomador[:\t ]+([^\n|]{3,120})",
        crudo,
    )
    asegurado = _extraer_campo_texto(
        r"Asegurado(?:\s*/\s*Beneficiario)?[:\t ]+([^\n|]{3,120})",
        crudo,
    )
    amparos = _amparos_desde_texto_portal(crudo)

    clave_crudo = clave_rotulo(crudo)
    titulo = (
        "GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"
        if "RESPONSABILIDAD CIVIL" in clave_crudo and "CUMPLIMIENTO" not in clave_crudo
        else ""
    )

    portal = buscar_portal_aseguradora(aseguradora_txt or aseguradora_referencia or crudo)
    aseguradora = (
        portal.aseguradora
        if portal is not None
        else (aseguradora_txt or aseguradora_referencia.strip())
    )
    if not (
        numero_poliza
        or certificado
        or fecha_expedicion
        or fecha_aprobacion
        or amparos
        or estado_poliza
    ):
        raise ValueError(
            "No se reconocieron campos válidos de póliza (número, certificado, vigencia o amparos) en el texto pegado."
        )

    return ResultadoVerificacionPortal(
        titulo=titulo,
        aseguradora=aseguradora,
        numero_poliza=numero_poliza,
        anexo=anexo,
        certificado=certificado,
        codigo_seguridad=codigo_seguridad,
        fecha_expedicion=fecha_expedicion,
        fecha_aprobacion=fecha_aprobacion,
        estado_poliza=estado_poliza,
        tomador=tomador,
        asegurado=asegurado,
        amparos=amparos,
        fuente=fuente or (portal.url_consulta if portal is not None else "Portal aseguradora"),
    )


def _mismo_amparo(nombre_a: str, nombre_b: str) -> bool:
    clave_a = clave_rotulo(nombre_a)
    clave_b = clave_rotulo(nombre_b)
    if clave_a == clave_b:
        return True
    palabras_a = {p for p in clave_a.split() if len(p) > 3}
    palabras_b = {p for p in clave_b.split() if len(p) > 3}
    return bool(palabras_a and palabras_b and (palabras_a <= palabras_b or palabras_b <= palabras_a))


def _combinar_amparos_verificados(
    actuales: tuple[Amparo, ...], nuevos: tuple[Amparo, ...]
) -> tuple[Amparo, ...]:
    if not nuevos:
        return actuales
    resultado: list[Amparo] = list(actuales)
    for nuevo in nuevos:
        indice = next(
            (i for i, actual in enumerate(resultado) if _mismo_amparo(actual.nombre, nuevo.nombre)),
            None,
        )
        if indice is None:
            resultado.append(nuevo)
            continue
        previo = resultado[indice]
        valor = nuevo.valor if nuevo.valor is not None else previo.valor
        resaltado = (
            EstadoResaltado.NINGUNO
            if nuevo.valor is not None
            else previo.resaltado_valor
        )
        resultado[indice] = Amparo(
            nombre=previo.nombre or nuevo.nombre,
            desde=nuevo.desde or previo.desde,
            hasta=nuevo.hasta or previo.hasta,
            valor=valor,
            resaltado_valor=resaltado,
        )
    return tuple(resultado)


def aplicar_verificacion_poliza(
    garantia: Garantia,
    resultado: ResultadoVerificacionPortal,
) -> Garantia:
    """Aplica los datos confirmados en el portal web sobre la garantía existente."""
    return replace(
        garantia,
        titulo=resultado.titulo or garantia.titulo,
        aseguradora=resultado.aseguradora or garantia.aseguradora,
        numero_poliza=resultado.numero_poliza or garantia.numero_poliza,
        anexo=resultado.anexo or garantia.anexo,
        certificado=resultado.certificado or garantia.certificado,
        codigo_seguridad=resultado.codigo_seguridad or garantia.codigo_seguridad,
        fecha_expedicion=resultado.fecha_expedicion or garantia.fecha_expedicion,
        fecha_aprobacion=resultado.fecha_aprobacion or garantia.fecha_aprobacion,
        amparos=_combinar_amparos_verificados(garantia.amparos, resultado.amparos),
        estado_verificacion_web="verificada_portal",
        fuente_verificacion=resultado.fuente or garantia.fuente_verificacion,
        url_qr=resultado.url_qr or garantia.url_qr,
        origen_extraccion="portal_web",
        nota_validacion="Verificada con resultado del portal oficial de la aseguradora.",
    )
