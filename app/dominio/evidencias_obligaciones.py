"""Cruce de evidencias de ejecución con garantías y obligaciones contractuales.

Es dominio puro: no lee archivos ni consulta servicios externos. Cruza únicamente
datos reales ya presentes en el expediente y en las garantías extraídas, sin inventar
números de póliza, fechas, archivos ni soportes inexistentes.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

from app.dominio.modelos import (
    Amparo,
    AporteSeguridadSocial,
    CertificadoAntecedente,
    EstadoResaltado,
    Expediente,
    FacturaExpediente,
    Garantia,
    GrupoObligacion,
    Obligacion,
    RegistroPresupuestal,
    SoporteEjecucion,
    TipoDocumento,
)
from app.dominio.normalizacion import clave_rotulo, formatear_fecha, formatear_pesos

_RE_NO_APLICA = re.compile(
    r"\b(?:"
    r"NO SE EXIGIR[A]?(?:\s+(?:DICHA|ESTA|LA))?\s+OBLIGACION"
    r"|NO SE EXIGE(?:\s+(?:DICHA|ESTA|LA))?\s+OBLIGACION"
    r"|NO SE INCLUIR[A]?(?:\s+(?:DICHA|ESTA|LA))?\s+OBLIGACION"
    r"|NO SE INCLUYE(?:\s+(?:DICHA|ESTA|LA))?\s+OBLIGACION"
    r"|NO (?:ES|SERA|RESULTA) EXIGIBLE"
    r"|NO APLICA(?:RA)?\s+(?:PARA|EN)\s+(?:EL|ESTE)\s+(?:PRESENTE\s+)?(?:CONTRATO|PROCESO)"
    r"|NO RESULTA APLICABLE"
    r"|NO HACEN RAZONABLE EXIGIRLA"
    r")\b"
)
_RE_GARANTIA = re.compile(r"\b(?:GARANTIAS?|POLIZAS?|AMPAROS?)\b")
_RE_COPIA_ARCHIVO = re.compile(r"\s*\(\d+\)(?=\.[^.]+$)")
_RE_SOPORTE_AMBIENTAL = re.compile(
    r"\b(?:AMBIENTAL\w*|RESIDUOS?|PGIRS|EMPAQUES?|EMBALAJES?|DISPOSICION|RECICLAJE|DERRAMES?|ECOLOGIC\w*)\b"
)
_RE_SOPORTE_AMBIENTAL_NORMATIVO = re.compile(
    r"\b(?:NORMATIVIDAD\s+AMBIENTAL|CUMPLIMIENTO\s+(?:DE\s+(?:LA\s+)?)?NORMATIV\w*\s+AMBIENTAL|COMPROMISO\s+AMBIENTAL)\b"
)
_RE_OBLIGACION_AMBIENTAL_FISICA = re.compile(
    r"\b(?:EMPAQUES?|EMBALAJES?|RESIDUOS?|SEPARAR|DISPOSICION\s+FINAL|DERRAMES?|VERTIMIENTOS?|TRANSPORTE|ALMACENAMIENTO|REUTILIZABLES?|BIODEGRADABLES?)\b"
)
_RE_SOPORTE_PESV = re.compile(r"\b(?:SEGURIDAD VIAL|PESV)\b")
_RE_OBLIGACION_VIAL = re.compile(r"\b(?:SEGURIDAD VIAL|PESV|VEHICULO\w*|AUTOMOTOR|TRANSPORTE)\b")
_RE_SOPORTE_SST_PRECONTRACTUAL = re.compile(
    r"\b(?:SUBSANACION|LICENCIA|RESOLUCIONLICENCIA\w*|20\s+HORAS|50\s+HORAS|CURSO\s+VIRTUAL|EVALUACION\s+INICIAL|ESTANDARES\s+MINIMOS)\b"
)
_RE_OBLIGACION_SST_SISTEMA = re.compile(
    r"\b(?:SG[\s-]?SST|SISTEMA DE GESTION|ESTANDARES MINIMOS|LICENCIA|RESPONSABLE DEL SG|RESOLUCION 0312|DECRETO 1072|PLAN DE TRABAJO|MATRIZ DE PELIGROS)\b"
)
_RE_GARANTIA_CONTRACTUAL = re.compile(r"\b(?:POLIZAS?|AMPAROS?|GARANTIA UNICA)\b")
_RE_GARANTIA_COMERCIAL = re.compile(
    r"\b(?:GARANTIA TECNICA|CERTIFICADOS? DE GARANTIA|TERMINO DE GARANTIA|"
    r"GARANTIA (?:DEL )?FABRICANTE|GARANTIA DE FABRICA|GARANTIA COMERCIAL|"
    r"CONDICIONES\b.*\bDE GARANTIA)\b"
)
_RE_SEGURIDAD_SOCIAL = re.compile(
    r"\b(?:SEGURIDAD SOCIAL|PILA|ARL|PARAFISCAL(?:ES)?|SALUD(?:,| Y) PENSION)\b"
)
_RE_FACTURA = re.compile(r"\b(?:FACTUR\w*|CUENTAS? DE COBRO|DOCUMENTOS? EQUIVALENTES?)\b")
_RE_ANTECEDENTES = re.compile(
    r"\b(?:ANTECEDENTES?|INHABILIDAD\w*|RESPONSABLES FISCALES|MEDIDAS CORRECTIVAS)\b"
)
_RE_REGISTRO_PRESUPUESTAL = re.compile(
    r"\b(?:REGISTROS? PRESUPUESTAL(?:ES)?|CRP|DISPONIBILIDAD PRESUPUESTAL)\b"
)
_RE_BANCARIA = re.compile(
    r"\b(?:CERTIFICACION BANCARIA|CERTIFICADO BANCARIO|CUENTA BANCARIA)\b"
)
_RE_SST_AMBIENTAL = re.compile(
    r"\b(?:SST|SEGURIDAD Y SALUD|AMBIENTAL\w*|RESIDUOS?|PROTECCION PERSONAL|EPP|SIGA)\b"
)
_RE_EJECUCION = re.compile(
    r"\b(?:INFORME\w*|ACTA DE RECIBO|RECIBO A SATISFACCION|ENTREG\w*|SUMINISTR\w*|"
    r"MANTENIMIENTO\w*|OBJETO|EJECUCION|SERVICIO\w*|BIENES)\b"
)


# --------------------------------------------------------------------------------------
# Fusión de garantías
# --------------------------------------------------------------------------------------


_PRIORIDAD_ORIGEN_GARANTIA: dict[str, int] = {
    "contrato_secop": 1,
    "ocr_local": 2,
    "ia_vision": 3,
    "texto_pdf": 4,
    "secop_abierto": 5,
    "portal_web": 6,
}


def clave_amparo_canonica(nombre: str) -> str:
    """Normaliza variantes de nombre de amparo entre póliza y contrato del SECOP II."""
    clave = clave_rotulo(nombre)
    if not clave:
        return ""
    if "RESPONSABILIDAD CIVIL" in clave:
        return "RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"
    if "SALARIOS" in clave or "PRESTACIONES" in clave:
        return "SALARIOS Y PRESTACIONES SOCIALES"
    if "ESTABILIDAD" in clave and "OBRA" in clave:
        return "ESTABILIDAD Y CALIDAD DE LA OBRA"
    if "CALIDAD" in clave and "SERVICIO" in clave:
        return "CALIDAD DEL SERVICIO"
    if "CALIDAD" in clave and ("BIEN" in clave or "ELEMENTO" in clave or "FUNCIONAMIENTO" in clave):
        return "CALIDAD DE LOS BIENES"
    if "ANTICIPO" in clave and "PAGO ANTICIPADO" not in clave:
        return "ANTICIPO"
    if "PAGO ANTICIPADO" in clave:
        return "PAGO ANTICIPADO"
    if "SERIEDAD" in clave:
        return "SERIEDAD DE LA OFERTA"
    if "CUMPLIMIENTO" in clave:
        return "CUMPLIMIENTO"
    return clave


def _amparos_coinciden(a: Amparo, b: Amparo) -> bool:
    return clave_amparo_canonica(a.nombre) == clave_amparo_canonica(b.nombre)


def _fusionar_amparos(
    base: tuple[Amparo, ...],
    adicionales: tuple[Amparo, ...],
    *,
    preferir_nuevo: bool = False,
) -> tuple[Amparo, ...]:
    resultado: list[Amparo] = list(base)
    for nuevo in adicionales:
        indice = next(
            (i for i, actual in enumerate(resultado) if _amparos_coinciden(actual, nuevo)),
            None,
        )
        if indice is None:
            resultado.append(nuevo)
            continue
        actual = resultado[indice]
        reemplazar_valor = nuevo.valor is not None and (
            preferir_nuevo
            or actual.valor is None
            or actual.resaltado_valor is EstadoResaltado.POR_CONFIRMAR
        )
        valor = nuevo.valor if reemplazar_valor else actual.valor
        resaltado = nuevo.resaltado_valor if reemplazar_valor else actual.resaltado_valor
        nombre = actual.nombre if len(actual.nombre) >= len(nuevo.nombre) else nuevo.nombre
        actual_valido = (
            actual.desde is not None and actual.hasta is not None and actual.desde < actual.hasta
        )
        nuevo_valido = (
            nuevo.desde is not None and nuevo.hasta is not None and nuevo.desde < nuevo.hasta
        )
        if preferir_nuevo and nuevo_valido:
            desde, hasta = nuevo.desde, nuevo.hasta
        elif not actual_valido and nuevo_valido:
            desde, hasta = nuevo.desde, nuevo.hasta
        else:
            desde = actual.desde or nuevo.desde
            hasta = actual.hasta or nuevo.hasta
        resultado[indice] = Amparo(
            nombre=nombre,
            desde=desde,
            hasta=hasta,
            valor=valor,
            resaltado_valor=resaltado,
        )
    return tuple(resultado)


def _mejor_origen_extraccion(actual: str, nuevo: str) -> str:
    if _PRIORIDAD_ORIGEN_GARANTIA.get(nuevo, 0) >= _PRIORIDAD_ORIGEN_GARANTIA.get(actual, 0):
        return nuevo or actual
    return actual


def _aseguradora_compatible(a: str, b: str) -> bool:
    clave_a = clave_rotulo(a)
    clave_b = clave_rotulo(b)
    if not clave_a or not clave_b or clave_a == clave_b:
        return True
    if "MUNDIAL" in clave_a and "MUNDIAL" in clave_b:
        return True
    return False


def _puntaje_codigo_seguridad(codigo: str) -> tuple[int, int]:
    """Califica integridad estructural de un código de seguridad (Base64 / alfanumérico)."""
    limpio = codigo.strip()
    tiene_igual = 1 if limpio.endswith("=") else 0
    largo_b64 = 1 if len(limpio) >= 22 else 0
    mixto = 1 if (any(c.isupper() for c in limpio) and any(c.islower() for c in limpio)) else 0
    return (tiene_igual * 4 + largo_b64 * 2 + mixto, len(limpio))


def _mejor_codigo_seguridad(actual: str, nuevo: str) -> str:
    """Prefiere el código de seguridad más íntegro y sin truncamiento."""
    if not actual.strip():
        return nuevo
    if not nuevo.strip():
        return actual
    return nuevo if _puntaje_codigo_seguridad(nuevo) > _puntaje_codigo_seguridad(actual) else actual


def _clave_poliza(numero: str) -> str:
    return re.sub(r"[\s-]+", "", clave_rotulo(numero))


def _garantias_coinciden(a: Garantia, b: Garantia) -> bool:
    poliza_a = _clave_poliza(a.numero_poliza)
    poliza_b = _clave_poliza(b.numero_poliza)
    if poliza_a and poliza_b:
        return poliza_a == poliza_b

    aseg_a = clave_rotulo(a.aseguradora)
    aseg_b = clave_rotulo(b.aseguradora)
    if not _aseguradora_compatible(a.aseguradora, b.aseguradora):
        return False

    titulo_a = clave_rotulo(a.titulo)
    titulo_b = clave_rotulo(b.titulo)
    if titulo_a and titulo_b and titulo_a == titulo_b:
        return True

    nombres_a = {clave_rotulo(amp.nombre) for amp in a.amparos if amp.nombre.strip()}
    nombres_b = {clave_rotulo(amp.nombre) for amp in b.amparos if amp.nombre.strip()}
    if nombres_a and nombres_b and (nombres_a & nombres_b):
        return True

    return bool(aseg_a and aseg_b and _aseguradora_compatible(a.aseguradora, b.aseguradora) and (not nombres_a or not nombres_b))


def _numero_anexo(anexo: str) -> int | None:
    """Devuelve el número entero de un anexo o ``None`` si no es numérico."""
    limpio = anexo.strip()
    return int(limpio) if limpio.isdigit() else None


def _candidata_mas_reciente(actual: Garantia, candidata: Garantia) -> bool:
    """Indica si ``candidata`` corresponde a una modificación posterior de la misma póliza."""
    anexo_act = _numero_anexo(actual.anexo)
    anexo_cand = _numero_anexo(candidata.anexo)
    if anexo_cand is not None and anexo_act is not None and anexo_cand != anexo_act:
        return anexo_cand > anexo_act
    if (
        anexo_cand is not None
        and anexo_cand > 0
        and anexo_act is None
        and bool(actual.numero_poliza.strip())
        and bool(candidata.numero_poliza.strip())
    ):
        return True
    if (
        anexo_act == anexo_cand
        and actual.fecha_expedicion is not None
        and candidata.fecha_expedicion is not None
    ):
        return candidata.fecha_expedicion > actual.fecha_expedicion
    return False


def fusionar_garantias(
    base: tuple[Garantia, ...],
    adicionales: tuple[Garantia, ...],
    fecha_aprobacion_global: date | None = None,
) -> tuple[Garantia, ...]:
    """Fusiona garantías sin duplicar ni inventar valores.

    Enriquece ``numero_poliza``, ``certificado``, ``fecha_expedicion``,
    ``fecha_aprobacion`` y ``amparo.valor`` cuando coinciden póliza, título,
    aseguradora o amparos. Cuando llega un anexo posterior de la misma póliza
    (p. ej. Anexo 1 frente a Anexo 0), actualiza certificado, anexo, fecha de
    expedición y montos de los amparos a la versión vigente. Si llega
    ``fecha_aprobacion_global``, completa las garantías que aún no tengan fecha
    de aprobación.
    """
    acumuladas: list[Garantia] = []
    for candidata in (*base, *adicionales):
        indice = next(
            (i for i, actual in enumerate(acumuladas) if _garantias_coinciden(actual, candidata)),
            None,
        )
        if indice is None:
            acumuladas.append(candidata)
            continue
        actual = acumuladas[indice]
        preferir_nueva = _candidata_mas_reciente(actual, candidata)
        estado_web = (
            actual.estado_verificacion_web
            if actual.estado_verificacion_web == "verificada_portal"
            else (candidata.estado_verificacion_web or actual.estado_verificacion_web)
        )
        acumuladas[indice] = Garantia(
            titulo=actual.titulo or candidata.titulo,
            aseguradora=actual.aseguradora or candidata.aseguradora,
            numero_poliza=actual.numero_poliza or candidata.numero_poliza,
            certificado=(
                (candidata.certificado or actual.certificado)
                if preferir_nueva
                else (actual.certificado or candidata.certificado)
            ),
            fecha_expedicion=(
                (candidata.fecha_expedicion or actual.fecha_expedicion)
                if preferir_nueva
                else (actual.fecha_expedicion or candidata.fecha_expedicion)
            ),
            fecha_aprobacion=actual.fecha_aprobacion or candidata.fecha_aprobacion,
            amparos=_fusionar_amparos(
                actual.amparos, candidata.amparos, preferir_nuevo=preferir_nueva
            ),
            anexo=(
                (candidata.anexo or actual.anexo)
                if preferir_nueva
                else (actual.anexo or candidata.anexo)
            ),
            codigo_seguridad=(
                candidata.codigo_seguridad
                if preferir_nueva and candidata.codigo_seguridad.strip()
                else _mejor_codigo_seguridad(
                    actual.codigo_seguridad, candidata.codigo_seguridad
                )
            ),
            estado_verificacion_web=estado_web,
            fuente_verificacion=actual.fuente_verificacion or candidata.fuente_verificacion,
            verificacion=actual.verificacion or candidata.verificacion,
            url_qr=(
                (candidata.url_qr or actual.url_qr)
                if preferir_nueva
                else (actual.url_qr or candidata.url_qr)
            ),
            origen_extraccion=_mejor_origen_extraccion(
                actual.origen_extraccion, candidata.origen_extraccion
            ),
            estado_secop_contrato=actual.estado_secop_contrato or candidata.estado_secop_contrato,
            nota_validacion=candidata.nota_validacion or actual.nota_validacion,
            id_garantia_secop=actual.id_garantia_secop or candidata.id_garantia_secop,
            fecha_entrega_secop=actual.fecha_entrega_secop or candidata.fecha_entrega_secop,
        )

    if fecha_aprobacion_global is not None:
        return tuple(
            replace(g, fecha_aprobacion=fecha_aprobacion_global)
            if g.fecha_aprobacion is None
            else g
            for g in acumuladas
        )
    return tuple(acumuladas)


# --------------------------------------------------------------------------------------
# Enriquecimiento de obligaciones con soportes reales
# --------------------------------------------------------------------------------------


def _archivo_de_tipos(expediente: Expediente, *tipos: TipoDocumento) -> str:
    for tipo in tipos:
        for documento in expediente.documentos:
            if documento.tipo is tipo:
                return documento.nombre
    return ""


def _evidencia_garantias(expediente: Expediente) -> tuple[str, str] | None:
    verificadas = [
        g
        for g in expediente.garantias_constituidas
        if g.numero_poliza.strip()
        and (g.fecha_aprobacion is not None or g.fecha_expedicion is not None)
    ]
    if not verificadas:
        return None
    archivo = _archivo_de_tipos(
        expediente, TipoDocumento.POLIZA, TipoDocumento.APROBACION_GARANTIA
    )
    detalles: list[str] = []
    for g in verificadas:
        partes = [f"póliza {g.numero_poliza}"]
        if g.fecha_expedicion is not None:
            partes.append(f"expedida el {formatear_fecha(g.fecha_expedicion)}")
        if g.fecha_aprobacion is not None:
            partes.append(f"aprobada el {formatear_fecha(g.fecha_aprobacion)}")
        detalles.append(", ".join(partes))
    prefijo = f"Archivo «{archivo}»: " if archivo else ""
    return (
        "El contratista constituyó las garantías contractuales y se verificó su aprobación.",
        f"{prefijo}{'; '.join(detalles)}.",
    )


def _evidencia_seguridad_social(expediente: Expediente) -> tuple[str, str] | None:
    aportes: list[AporteSeguridadSocial] = [
        a
        for a in expediente.aportes_seguridad_social
        if a.planilla.strip() and (a.fecha_pago is not None or a.periodo.strip())
    ]
    if not aportes:
        return None
    archivo = _archivo_de_tipos(expediente, TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL)
    detalles: list[str] = []
    for aporte in aportes:
        partes = [f"planilla {aporte.planilla}"]
        if aporte.periodo.strip():
            partes.append(f"periodo {aporte.periodo}")
        if aporte.fecha_pago is not None:
            partes.append(f"pago del {formatear_fecha(aporte.fecha_pago)}")
        detalles.append(", ".join(partes))
    prefijo = f"Archivo «{archivo}»: " if archivo else ""
    return (
        "El contratista acreditó el pago de aportes al Sistema de Seguridad Social Integral.",
        f"{prefijo}{'; '.join(detalles)}.",
    )


def _evidencia_facturas(expediente: Expediente) -> tuple[str, str] | None:
    facturas: list[FacturaExpediente] = [
        f
        for f in expediente.facturas
        if f.numero.strip() and (f.fecha is not None or f.valor is not None)
    ]
    if not facturas:
        return None
    archivo_defecto = _archivo_de_tipos(expediente, TipoDocumento.FACTURA)
    detalles: list[str] = []
    for factura in facturas:
        partes = [f"factura {factura.numero}"]
        if factura.fecha is not None:
            partes.append(f"fecha {formatear_fecha(factura.fecha)}")
        if factura.valor is not None:
            partes.append(f"valor {formatear_pesos(factura.valor)}")
        archivo = factura.origen.documento if factura.origen is not None else archivo_defecto
        if archivo:
            partes.append(f"archivo «{archivo}»")
        detalles.append(", ".join(partes))
    return (
        "El contratista radicó la facturación electrónica correspondiente al periodo.",
        f"{'; '.join(detalles)}.",
    )


def _evidencia_antecedentes(expediente: Expediente) -> tuple[str, str] | None:
    verificados: list[CertificadoAntecedente] = [
        a for a in expediente.antecedentes if a.fecha is not None
    ]
    if not verificados:
        return None
    archivo_defecto = _archivo_de_tipos(expediente, TipoDocumento.ANTECEDENTES)
    detalles: list[str] = []
    for cert in verificados:
        partes = [f"{cert.tipo} ({formatear_fecha(cert.fecha)})"]
        archivo = cert.origen.documento if cert.origen is not None else archivo_defecto
        if archivo:
            partes.append(f"archivo «{archivo}»")
        detalles.append(", ".join(partes))
    return (
        "Se verificaron los certificados de antecedentes del contratista.",
        f"{'; '.join(detalles)}.",
    )


def _evidencia_registro_presupuestal(expediente: Expediente) -> tuple[str, str] | None:
    rp: RegistroPresupuestal | None = expediente.registro_presupuestal
    if rp is None or not rp.numero.strip():
        return None
    if rp.fecha is None and rp.valor_actual is None and rp.valor_inicial is None:
        return None
    archivo = _archivo_de_tipos(expediente, TipoDocumento.REGISTRO_PRESUPUESTAL)
    partes = [f"Registro presupuestal {rp.numero}"]
    if rp.fecha is not None:
        partes.append(f"fecha {formatear_fecha(rp.fecha)}")
    valor = rp.valor_actual if rp.valor_actual is not None else rp.valor_inicial
    if valor is not None:
        partes.append(f"valor {formatear_pesos(valor)}")
    if archivo:
        partes.append(f"archivo «{archivo}»")
    return (
        "El compromiso cuenta con registro presupuestal expedido en el SIIF Nación.",
        ", ".join(partes) + ".",
    )


def _clave_archivo_unico(nombre: str) -> str:
    """Normaliza nombres de archivo eliminando sufijos de copia como ``(1)`` o ``(2)``."""
    return clave_rotulo(_RE_COPIA_ARCHIVO.sub("", nombre))


def _deduplicar_soportes(soportes: list[SoporteEjecucion]) -> list[SoporteEjecucion]:
    """Conserva una sola entrada por archivo lógico, prefiriendo el nombre sin ``(1)``."""
    elegidos: dict[str, SoporteEjecucion] = {}
    orden: list[str] = []
    for soporte in soportes:
        nombre = soporte.origen.documento if soporte.origen is not None else ""
        clave = _clave_archivo_unico(nombre) if nombre else f"sin_archivo_{len(orden)}"
        previo = elegidos.get(clave)
        if previo is None:
            elegidos[clave] = soporte
            orden.append(clave)
            continue
        nombre_previo = previo.origen.documento if previo.origen is not None else ""
        if len(nombre) < len(nombre_previo):
            elegidos[clave] = soporte
    return [elegidos[clave] for clave in orden]


def _clave_soporte(soporte: SoporteEjecucion) -> str:
    nombre = soporte.origen.documento if soporte.origen is not None else ""
    bruto = re.sub(r"[_\-.]+", " ", f"{nombre} {soporte.resumen}")
    return clave_rotulo(bruto)


def _es_soporte_ambiental(soporte: SoporteEjecucion) -> bool:
    return bool(_RE_SOPORTE_AMBIENTAL.search(_clave_soporte(soporte)))


def _es_soporte_pesv(soporte: SoporteEjecucion) -> bool:
    return bool(_RE_SOPORTE_PESV.search(_clave_soporte(soporte)))


def _es_soporte_sst_precontractual(soporte: SoporteEjecucion) -> bool:
    return bool(_RE_SOPORTE_SST_PRECONTRACTUAL.search(_clave_soporte(soporte)))


def _soporte_sst_aplica(soporte: SoporteEjecucion, texto_obligacion: str) -> bool:
    if _es_soporte_pesv(soporte):
        return bool(_RE_OBLIGACION_VIAL.search(texto_obligacion))
    if _es_soporte_sst_precontractual(soporte):
        return bool(_RE_OBLIGACION_SST_SISTEMA.search(texto_obligacion))
    return True


def _soporte_ambiental_aplica(soporte: SoporteEjecucion, texto_obligacion: str) -> bool:
    if _RE_SOPORTE_AMBIENTAL_NORMATIVO.search(_clave_soporte(soporte)):
        return not bool(_RE_OBLIGACION_AMBIENTAL_FISICA.search(texto_obligacion))
    return True


def _formatear_soporte(soporte: SoporteEjecucion, archivo_defecto: str) -> str:
    partes: list[str] = []
    archivo = soporte.origen.documento if soporte.origen is not None else archivo_defecto
    if archivo:
        partes.append(f"archivo «{archivo}»")
    if soporte.numero.strip():
        partes.append(f"número {soporte.numero}")
    if soporte.fecha is not None:
        partes.append(f"fecha {formatear_fecha(soporte.fecha)}")
    return ", ".join(partes) + "."


def _soporte_valido(soporte: SoporteEjecucion) -> bool:
    return bool(
        soporte.origen is not None
        or soporte.numero.strip()
        or soporte.fecha is not None
        or soporte.items_siga
    )


def _evidencia_bancaria(expediente: Expediente) -> tuple[str, str] | None:
    soportes = [
        s
        for s in expediente.soportes_ejecucion
        if s.tipo_documento is TipoDocumento.CERTIFICACION_BANCARIA and _soporte_valido(s)
    ]
    if not soportes:
        return None
    archivo = _archivo_de_tipos(expediente, TipoDocumento.CERTIFICACION_BANCARIA)
    return (
        "El contratista aportó la certificación bancaria para el trámite de pago.",
        _formatear_soporte(soportes[0], archivo),
    )


def _evidencia_sst_ambiental(
    expediente: Expediente, grupo: GrupoObligacion, texto_obligacion: str = ""
) -> tuple[str, str] | None:
    if grupo is GrupoObligacion.AMBIENTAL:
        soportes = [
            s
            for s in expediente.soportes_ejecucion
            if _soporte_valido(s)
            and s.tipo_documento is TipoDocumento.SOPORTE_SST_AMBIENTAL
            and _es_soporte_ambiental(s)
            and _soporte_ambiental_aplica(s, texto_obligacion)
        ]
        actividad = "El contratista presentó los soportes de gestión ambiental del contrato."
    elif grupo is GrupoObligacion.SEGURIDAD_SALUD:
        soportes = [
            s
            for s in expediente.soportes_ejecucion
            if _soporte_valido(s)
            and s.tipo_documento is TipoDocumento.SOPORTE_SST_AMBIENTAL
            and not _es_soporte_ambiental(s)
            and _soporte_sst_aplica(s, texto_obligacion)
        ]
        actividad = "El contratista presentó los soportes de seguridad y salud en el trabajo."
    else:
        soportes = [
            s
            for s in expediente.soportes_ejecucion
            if _soporte_valido(s)
            and (
                (
                    s.tipo_documento is TipoDocumento.SOPORTE_SST_AMBIENTAL
                    and (
                        _soporte_ambiental_aplica(s, texto_obligacion)
                        if _es_soporte_ambiental(s)
                        else _soporte_sst_aplica(s, texto_obligacion)
                    )
                )
                or bool(s.items_siga)
            )
        ]
        actividad = (
            "El contratista presentó los soportes de seguridad y salud en el trabajo, "
            "gestión ambiental y sistema integrado de gestión."
        )
    if not soportes:
        return None
    unicos = _deduplicar_soportes(soportes)
    detalles = dict.fromkeys(
        _formatear_soporte(
            soporte,
            _archivo_de_tipos(
                expediente, soporte.tipo_documento, TipoDocumento.SOPORTE_SST_AMBIENTAL
            ),
        ).rstrip(".")
        for soporte in unicos
    )
    return (actividad, "; ".join(detalles) + ".")


def _evidencia_seguridad_social_y_sst(
    expediente: Expediente, grupo: GrupoObligacion, texto_obligacion: str = ""
) -> tuple[str, str] | None:
    pila = _evidencia_seguridad_social(expediente)
    sst = _evidencia_sst_ambiental(expediente, grupo, texto_obligacion)
    if pila is not None and sst is not None:
        return (
            "El contratista acreditó el pago de aportes al Sistema de Seguridad Social Integral "
            "y presentó los soportes de seguridad y salud en el trabajo.",
            f"{pila[1]} {sst[1]}",
        )
    return pila or sst


def _evidencia_no_aplica(
    expediente: Expediente, obligacion: Obligacion
) -> tuple[str, str]:
    if obligacion.origen is not None:
        referencia = f"«{obligacion.origen.citar()}»"
    else:
        archivo = _archivo_de_tipos(expediente, TipoDocumento.ESTUDIOS_PREVIOS)
        referencia = f"«{archivo}»" if archivo else "del proceso"
    return (
        "No aplica según estudios previos.",
        f"Exclusión expresa en estudios previos ({referencia}).",
    )


def _es_obligacion_garantia(texto: str) -> bool:
    if _RE_GARANTIA_CONTRACTUAL.search(texto):
        return True
    return bool(_RE_GARANTIA.search(texto) and not _RE_GARANTIA_COMERCIAL.search(texto))


def _evidencia_ejecucion(expediente: Expediente) -> tuple[str, str] | None:
    soportes = [
        s
        for s in expediente.soportes_ejecucion
        if s.tipo_documento in (TipoDocumento.ACTA_RECIBO, TipoDocumento.INFORME_CONTRATISTA)
        and _soporte_valido(s)
    ]
    if not soportes:
        return None
    soporte = soportes[0]
    archivo = _archivo_de_tipos(
        expediente, soporte.tipo_documento, TipoDocumento.ACTA_RECIBO, TipoDocumento.INFORME_CONTRATISTA
    )
    return (
        "El contratista cumplió las actividades del periodo según el soporte de ejecución.",
        _formatear_soporte(soporte, archivo),
    )


def _resolver_evidencia(
    expediente: Expediente, obligacion: Obligacion
) -> tuple[str, str] | None:
    texto = clave_rotulo(obligacion.texto)
    if _RE_NO_APLICA.search(texto):
        return _evidencia_no_aplica(expediente, obligacion)
    if obligacion.grupo is GrupoObligacion.SEGURIDAD_SALUD and _RE_SEGURIDAD_SOCIAL.search(texto):
        return _evidencia_seguridad_social_y_sst(expediente, obligacion.grupo, texto)
    if _RE_SEGURIDAD_SOCIAL.search(texto):
        return _evidencia_seguridad_social(expediente)
    if _es_obligacion_garantia(texto):
        return _evidencia_garantias(expediente)
    if _RE_FACTURA.search(texto):
        return _evidencia_facturas(expediente)
    if _RE_ANTECEDENTES.search(texto):
        return _evidencia_antecedentes(expediente)
    if _RE_REGISTRO_PRESUPUESTAL.search(texto):
        return _evidencia_registro_presupuestal(expediente)
    if _RE_BANCARIA.search(texto):
        return _evidencia_bancaria(expediente)
    if (
        obligacion.grupo
        in (GrupoObligacion.SEGURIDAD_SALUD, GrupoObligacion.AMBIENTAL, GrupoObligacion.SIGA)
        or _RE_SST_AMBIENTAL.search(texto)
    ):
        return _evidencia_sst_ambiental(expediente, obligacion.grupo, texto)
    if _RE_EJECUCION.search(texto):
        return _evidencia_ejecucion(expediente)
    return None


def enriquecer_obligaciones(
    expediente: Expediente, obligaciones: tuple[Obligacion, ...]
) -> tuple[Obligacion, ...]:
    """Completa actividad y evidencia de obligaciones vacías con soportes reales.

    Respeta las obligaciones que ya tengan actividad o evidencia diligenciada o que el
    supervisor haya excluido. Las que no cuenten con soporte verificable permanecen vacías.
    """
    resultado: list[Obligacion] = []
    for obligacion in obligaciones:
        if not obligacion.incluida:
            resultado.append(obligacion)
            continue
        ya_diligenciada = bool(obligacion.actividad.strip() or obligacion.evidencia.strip())
        if ya_diligenciada and obligacion.resaltado is EstadoResaltado.NINGUNO:
            resultado.append(obligacion)
            continue
        hallado = _resolver_evidencia(expediente, obligacion)
        if hallado is None:
            resultado.append(obligacion)
            continue
        actividad, evidencia = hallado
        resultado.append(
            replace(
                obligacion,
                actividad=actividad,
                evidencia=evidencia,
                resaltado=EstadoResaltado.NINGUNO,
            )
        )
    return tuple(resultado)
