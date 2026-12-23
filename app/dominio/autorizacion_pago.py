"""Lógica pura del módulo Paso 7: Autorización de pago.

Define la lista exacta de documentos del paquete de autorización (``FV_``, ``GF_`` y ``GC_``)
según la naturaleza del contrato, identifica qué archivo (y rango de páginas) cubre cada
espacio, realiza validaciones cruzadas entre documentos, redacta los dos bloques del correo
de solicitud y autorización, y completa las notas de almacén vacías sin sobrescribir lo
escrito por el supervisor.

No realiza entrada ni salida ni consulta el reloj del sistema: toda fecha actual llega por
parámetro ``hoy``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import Enum

from app.dominio.modelos import (
    Expediente,
    InformeSupervision,
    NotaEntradaExtraida,
    TipoDocumento,
)
from app.dominio.normalizacion import (
    clave_rotulo,
    formatear_pesos,
    solo_digitos,
)
from app.dominio.tramite_pago import (
    ConfiguracionAutorizacionPago,
    NaturalezaContratoPago,
    NotaEntradaAlmacen,
    TipoPago,
    TramitePago,
    total_pago_comunicacion,
)
from app.dominio.tramite_pago_catalogos import DATOS_CGAO_PREDETERMINADOS, MESES_ABREVIADOS

# --------------------------------------------------------------------------------------
# Enumeraciones y modelos inmutables
# --------------------------------------------------------------------------------------


class GrupoPaqueteAutorizacion(str, Enum):
    """Los tres archivos PDF unificados del paquete de autorización."""

    FV = "fv"
    GF = "gf"
    GC = "gc"


class SeveridadAlertaAutorizacion(str, Enum):
    """Importancia de la inconsistencia detectada antes de radicar la autorización."""

    ALTA = "alta"
    MEDIA = "media"
    INFO = "info"


@dataclass(frozen=True)
class DefinicionDocumentoAutorizacion:
    """Especificación fija de un documento dentro de ``FV_``, ``GF_`` o ``GC_``."""

    rol: str
    grupo: GrupoPaqueteAutorizacion
    orden: int
    titulo: str
    descripcion: str
    solo_bienes: bool = False
    opcional: bool = False
    borrador_codigo: str = ""
    es_firmable: bool = False


@dataclass(frozen=True)
class PaginaDocumentoDetectada:
    """Resumen textual liviano de una página de un PDF del repositorio."""

    archivo: str
    numero_pagina: int
    texto: str
    tipo_documento: TipoDocumento = TipoDocumento.DESCONOCIDO
    codigo_formato: str = ""


@dataclass(frozen=True)
class FuenteAsignadaAutorizacion:
    """Archivo y páginas (1-indexed, inclusivas) que cubren un rol del paquete."""

    archivo: str
    paginas: tuple[int, ...] = ()
    origen: str = "automatico"  # "automatico" | "manual"


@dataclass(frozen=True)
class EstadoDocumentoAutorizacion:
    """Estado de un espacio del paquete de autorización para un trámite dado."""

    definicion: DefinicionDocumentoAutorizacion
    aplica: bool
    cubierto: bool
    fuentes: tuple[FuenteAsignadaAutorizacion, ...] = ()
    aviso: str = ""


@dataclass(frozen=True)
class AlertaAutorizacionPago:
    """Inconsistencia o vigencia vencida encontrada en la revisión cruzada."""

    codigo: str
    severidad: SeveridadAlertaAutorizacion
    titulo: str
    detalle: str
    documentos: tuple[str, ...] = ()


@dataclass(frozen=True)
class BloqueCorreoAutorizacion:
    """Un bloque listo para copiar (solicitud del supervisor o autorización de Subdirección)."""

    para: str
    de: str
    asunto: str
    cuerpo: str


@dataclass(frozen=True)
class CorreosAutorizacionPago:
    """Los dos bloques del correo de autorización en formato SENA CGAO."""

    asunto_estandar: str
    solicitud_supervisor: BloqueCorreoAutorizacion
    autorizacion_subdireccion: BloqueCorreoAutorizacion


@dataclass(frozen=True)
class DiagnosticoAutorizacionPago:
    """Resultado completo de evaluar el Paso 7 para un trámite de pago."""

    items: tuple[EstadoDocumentoAutorizacion, ...]
    faltantes: tuple[EstadoDocumentoAutorizacion, ...]
    cubiertos: tuple[EstadoDocumentoAutorizacion, ...]
    alertas: tuple[AlertaAutorizacionPago, ...]
    correos: CorreosAutorizacionPago
    listos_total: int
    exigidos_total: int
    es_borrador: bool


# --------------------------------------------------------------------------------------
# Catálogo exacto de documentos en el orden de la referencia del CGAO
# --------------------------------------------------------------------------------------

CATALOGO_DOCUMENTOS_AUTORIZACION: tuple[DefinicionDocumentoAutorizacion, ...] = (
    DefinicionDocumentoAutorizacion(
        rol="factura_fv",
        grupo=GrupoPaqueteAutorizacion.FV,
        orden=1,
        titulo="Factura electrónica de venta",
        descripcion="Factura electrónica emitida por el contratista (DIAN).",
    ),
    DefinicionDocumentoAutorizacion(
        rol="rp_siif",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=1,
        titulo="Registro presupuestal (RP SIIF Nación)",
        descripcion="Comprobante del compromiso presupuestal expedido en SIIF Nación.",
    ),
    DefinicionDocumentoAutorizacion(
        rol="rut",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=2,
        titulo="RUT",
        descripcion="Registro Único Tributario del contratista (DIAN, máx. 180 días).",
    ),
    DefinicionDocumentoAutorizacion(
        rol="cert_seguridad_social",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=3,
        titulo="Certificación de seguridad social y parafiscales",
        descripcion="Carta firmada de paz y salvo de aportes (art. 50 Ley 789 de 2002, máx. 30 días).",
    ),
    DefinicionDocumentoAutorizacion(
        rol="planilla_pila",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=4,
        titulo="Planilla integrada de aportes (PILA)",
        descripcion="Soporte de pago de salud, pensión y ARL del periodo.",
    ),
    DefinicionDocumentoAutorizacion(
        rol="cert_bancaria",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=5,
        titulo="Certificación bancaria",
        descripcion="Constancia activa de la cuenta bancaria del contratista (máx. 30 días).",
    ),
    DefinicionDocumentoAutorizacion(
        rol="gil_f_010",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=6,
        titulo="Acta de recibo a satisfacción firmada (GIL-F-010)",
        descripcion="Sube el PDF firmado. Si aún no lo tienes, descarga el borrador editable.",
        solo_bienes=True,
        borrador_codigo="gil-f-010",
        es_firmable=True,
    ),
    DefinicionDocumentoAutorizacion(
        rol="grf_f_087",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=7,
        titulo="Relación de notas de entrada firmada (GRF-F-087)",
        descripcion="Sube el PDF firmado. Si aún no lo tienes, descarga el borrador editable.",
        solo_bienes=True,
        borrador_codigo="grf-f-087",
        es_firmable=True,
    ),
    DefinicionDocumentoAutorizacion(
        rol="factura_gf",
        grupo=GrupoPaqueteAutorizacion.GF,
        orden=8,
        titulo="Copia de la factura electrónica",
        descripcion="Se toma automáticamente de la misma factura cargada para el paquete FV.",
    ),
    DefinicionDocumentoAutorizacion(
        rol="gccon_f_031",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=1,
        titulo="Informe de supervisión firmado (GCCON-F-031)",
        descripcion="Sube el PDF firmado. Si aún no lo tienes, descarga el borrador editable.",
        borrador_codigo="gccon-f-031",
        es_firmable=True,
    ),
    DefinicionDocumentoAutorizacion(
        rol="ant_fiscal",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=2,
        titulo="Antecedentes fiscales (Contraloría — SIBOR)",
        descripcion="Certificado vigente de no estar reportado como responsable fiscal.",
    ),
    DefinicionDocumentoAutorizacion(
        rol="ant_disciplinario",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=3,
        titulo="Antecedentes disciplinarios (Procuraduría — SIRI)",
        descripcion="Certificado ordinario vigente sin sanciones ni inhabilidades.",
    ),
    DefinicionDocumentoAutorizacion(
        rol="ant_judicial",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=4,
        titulo="Antecedentes judiciales (Policía Nacional)",
        descripcion="Consulta en línea de antecedentes penales y requerimientos judiciales.",
    ),
    DefinicionDocumentoAutorizacion(
        rol="ant_delitos_sexuales",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=5,
        titulo="Inhabilidades por delitos sexuales (Ley 1918 de 2018)",
        descripcion="Consulta en línea de inhabilidades contra menores de 18 años.",
    ),
    DefinicionDocumentoAutorizacion(
        rol="ant_rnmc",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=6,
        titulo="Registro Nacional de Medidas Correctivas (RNMC)",
        descripcion="Opcional según el caso. Se incluye en GC si está cargado.",
        opcional=True,
    ),
    DefinicionDocumentoAutorizacion(
        rol="notas_almacen",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=7,
        titulo="Notas de entrada de almacén",
        descripcion="PDF con las notas ratificadas (Mov. 102, 202, 204 o 208).",
        solo_bienes=True,
    ),
    DefinicionDocumentoAutorizacion(
        rol="contrato_secop",
        grupo=GrupoPaqueteAutorizacion.GC,
        orden=8,
        titulo="Copia o exportación del contrato SECOP II",
        descripcion="Archivo PDF del contrato o su exportación desde SECOP II.",
    ),
)

_DEFINICION_POR_ROL: dict[str, DefinicionDocumentoAutorizacion] = {
    d.rol: d for d in CATALOGO_DOCUMENTOS_AUTORIZACION
}


def definicion_rol(rol: str) -> DefinicionDocumentoAutorizacion | None:
    """Devuelve la definición oficial de un rol o ``None`` si no existe."""
    return _DEFINICION_POR_ROL.get(rol)


# --------------------------------------------------------------------------------------
# Identificación de roles por página (soporta PDFs individuales y combinados)
# --------------------------------------------------------------------------------------

_REGLAS_PAGINA: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("gil_f_010", ("GIL-F-010", "GIL F 010", "ACTA DE RECIBO A SATISFACCION DE BIENES"), 1),
    ("grf_f_087", ("GRF-F-087", "GRF F 087", "RELACION DE NOTAS DE ENTRADA DE ALMACEN"), 1),
    ("gccon_f_031", ("GCCON-F-031", "GCCON F 031", "INFORME DE SUPERVISION"), 1),
    ("rp_siif", ("REGISTRO PRESUPUESTAL DEL COMPROMISO", "PLAN DE PAGOS", "COMPROMISO PRESUPUESTAL DE GASTO"), 1),
    ("rut", ("FORMULARIO DEL REGISTRO UNICO TRIBUTARIO", "REGISTRO UNICO TRIBUTARIO", "FORMULARIO 001"), 1),
    ("cert_seguridad_social", ("CERTIFICACION DE PAGOS A SEGURIDAD SOCIAL", "PAZ Y SALVO", "LEY 789 DE 2002"), 2),
    ("planilla_pila", ("PLANILLA INTEGRADA", "LIQUIDACION DETALLADA DE APORTES", "RESUMEN DE PAGO", "APORTES EN LINEA"), 1),
    ("cert_bancaria", ("CERTIFICADO BANCARIO", "CERTIFICACION BANCARIA", "CUENTA DE AHORROS", "CUENTA CORRIENTE"), 2),
    ("ant_fiscal", ("RESPONSABILIDAD FISCAL", "BOLETIN DE RESPONSABLES FISCALES", "SIBOR", "CONTRALORIA GENERAL"), 1),
    ("ant_disciplinario", ("PROCURADURIA GENERAL DE LA NACION", "SIRI", "CERTIFICADO ORDINARIO"), 1),
    ("ant_delitos_sexuales", ("DELITOS SEXUALES", "LEY 1918 DE 2018", "INHABILIDADES DE QUIENES HAYAN SIDO CONDENADOS"), 1),
    ("ant_rnmc", ("MEDIDAS CORRECTIVAS", "RNMC", "REGISTRO NACIONAL DE MEDIDAS CORRECTIVAS"), 1),
    ("ant_judicial", ("ANTECEDENTES PENALES Y REQUERIMIENTOS JUDICIALES", "POLICIA NACIONAL DE COLOMBIA", "ANTECEDENTES.POLICIA.GOV.CO"), 1),
    ("notas_almacen", ("NOTA DE ENTRADA CONSUMO", "NOTA DE ENTRADA BIENES NUEVOS", "DEVOLUTIVOS - NOTA DE ENTRADA", "DEVOLUTIVOS NOTA DE ENTRADA", "ALMACEN AREAS EXTERNAS"), 1),
    ("contrato_secop", ("ID DEL CONTRATO EN SECOP", "INFORMACION DEL PROVEEDOR CONTRATISTA", "APROBACION DEL CONTRATO", "DOCUMENTOS DEL PROVEEDOR", "INFORMACION PRESUPUESTAL", "MODIFICACIONES DEL CONTRATO"), 1),
    ("factura_fv", ("FACTURA ELECTRONICA DE VENTA", "CUFE", "VALOR EN LETRAS", "TOTAL ITEMS", "FACTURA-FV"), 1),
)


def identificar_roles_de_pagina(pagina: PaginaDocumentoDetectada) -> tuple[str, ...]:
    """Determina qué rol(es) del paquete de autorización representa una página."""
    clave_txt = clave_rotulo(pagina.texto)
    clave_nom = clave_rotulo(pagina.archivo.replace("_", " ").replace("-", " "))
    codigo = clave_rotulo(pagina.codigo_formato.replace("-", " ").replace("_", " "))

    if codigo == "GIL F 010" or "GIL F 010" in clave_nom:
        return ("gil_f_010",)
    if codigo == "GRF F 087" or "GRF F 087" in clave_nom:
        return ("grf_f_087",)
    if codigo == "GCCON F 031" or "GCCON F 031" in clave_nom:
        return ("gccon_f_031",)

    hallados: list[str] = []
    # Evita confundir la hoja de medidas correctivas o delitos sexuales con antecedentes judiciales.
    es_rnmc = "MEDIDAS CORRECTIVAS" in clave_txt or "RNMC" in clave_txt
    es_delitos = "DELITOS SEXUALES" in clave_txt or "LEY 1918" in clave_txt
    es_nota_almacen = any(
        m in clave_txt
        for m in (
            "NOTA DE ENTRADA CONSUMO",
            "NOTA DE ENTRADA BIENES NUEVOS",
            "DEVOLUTIVOS - NOTA DE ENTRADA",
            "DEVOLUTIVOS NOTA DE ENTRADA",
            "ALMACEN AREAS EXTERNAS",
        )
    )
    es_cert_ss = (
        "CERTIFICACION DE PAGOS A SEGURIDAD SOCIAL" in clave_txt
        or ("APORTES PARAFISCALES" in clave_txt and "LEY 789" in clave_txt)
    )

    if es_delitos:
        return ("ant_delitos_sexuales",)
    if es_rnmc:
        return ("ant_rnmc",)
    if es_nota_almacen:
        return ("notas_almacen",)
    if es_cert_ss:
        return ("cert_seguridad_social",)

    for rol, frases, minimo in _REGLAS_PAGINA:
        if rol == "ant_judicial" and (es_rnmc or es_delitos):
            continue
        if rol == "ant_fiscal" and "LISTA DE DOCUMENTOS" in clave_txt:
            continue
        if rol == "ant_disciplinario" and "LISTA DE DOCUMENTOS" in clave_txt:
            continue
        aciertos = sum(1 for frase in frases if clave_rotulo(frase) in clave_txt)
        if aciertos >= minimo:
            hallados.append(rol)
            break

    if not hallados:
        mapa_tipo = {
            TipoDocumento.FACTURA: "factura_fv",
            TipoDocumento.REGISTRO_PRESUPUESTAL: "rp_siif",
            TipoDocumento.RUT: "rut",
            TipoDocumento.CERTIFICACION_SEGURIDAD_SOCIAL: "cert_seguridad_social",
            TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL: "planilla_pila",
            TipoDocumento.CERTIFICACION_BANCARIA: "cert_bancaria",
            TipoDocumento.NOTA_ENTRADA_ALMACEN: "notas_almacen",
            TipoDocumento.CONTRATO: "contrato_secop",
        }
        rol_tipo = mapa_tipo.get(pagina.tipo_documento)
        if rol_tipo is not None:
            hallados.append(rol_tipo)
        elif "FACTURA" in clave_nom and "GRF" not in clave_nom:
            hallados.append("factura_fv")
        elif "DELITOS SEXUALES" in clave_nom:
            hallados.append("ant_delitos_sexuales")
        elif "CONTRALORIA" in clave_nom or "SIBOR" in clave_nom:
            hallados.append("ant_fiscal")
        elif "PROCURADURIA" in clave_nom or "SIRI" in clave_nom:
            hallados.append("ant_disciplinario")
        elif "JUDICIAL" in clave_nom or "POLICIA" in clave_nom:
            hallados.append("ant_judicial")
        elif "RNMC" in clave_nom or "MEDIDAS CORRECTIVAS" in clave_nom:
            hallados.append("ant_rnmc")
        elif "NOTA" in clave_nom and "ENTRADA" in clave_nom:
            hallados.append("notas_almacen")

    return tuple(hallados)


def _agrupar_por_archivo(
    paginas: list[tuple[str, int]],
) -> tuple[FuenteAsignadaAutorizacion, ...]:
    mapa: dict[str, list[int]] = {}
    for archivo, num in paginas:
        mapa.setdefault(archivo, []).append(num)
    return tuple(
        FuenteAsignadaAutorizacion(
            archivo=archivo,
            paginas=tuple(sorted(set(nums))),
            origen="automatico",
        )
        for archivo, nums in mapa.items()
    )


def mapear_documentos_autorizacion(
    paginas: tuple[PaginaDocumentoDetectada, ...],
    asignaciones_manuales: dict[str, str] | None = None,
) -> dict[str, tuple[FuenteAsignadaAutorizacion, ...]]:
    """Asocia cada rol a las fuentes del repositorio (archivos completos o rangos de páginas).

    Si el usuario subió un PDF dedicado para un rol en ``asignaciones_manuales``, ese archivo
    tiene prioridad sobre la detección automática. Si una factura se detecta en más de un
    archivo idéntico o en un paquete combinado, se prefiere el archivo independiente más corto
    para ``factura_fv`` y se reutiliza en ``factura_gf``.
    """
    manuales = asignaciones_manuales or {}
    archivos_conocidos = {p.archivo for p in paginas}
    paginas_por_archivo: dict[str, tuple[int, ...]] = {}
    for p in paginas:
        prev = paginas_por_archivo.get(p.archivo, ())
        paginas_por_archivo[p.archivo] = prev + (p.numero_pagina,)

    detectados: dict[str, list[tuple[str, int]]] = {}
    for pagina in paginas:
        for rol in identificar_roles_de_pagina(pagina):
            detectados.setdefault(rol, []).append((pagina.archivo, pagina.numero_pagina))

    resultado: dict[str, tuple[FuenteAsignadaAutorizacion, ...]] = {}
    for definicion in CATALOGO_DOCUMENTOS_AUTORIZACION:
        rol = definicion.rol
        if rol == "factura_gf":
            continue
        archivo_manual = (manuales.get(rol) or "").strip()
        if archivo_manual and archivo_manual in archivos_conocidos:
            resultado[rol] = (
                FuenteAsignadaAutorizacion(
                    archivo=archivo_manual,
                    paginas=tuple(sorted(set(paginas_por_archivo[archivo_manual]))),
                    origen="manual",
                ),
            )
            continue
        pares = detectados.get(rol, [])
        if not pares:
            resultado[rol] = ()
            continue
        agrupadas = _agrupar_por_archivo(pares)
        # Cuando un mismo documento está suelto y también dentro de un paquete combinado,
        # tomamos la versión más enfocada (menos páginas totales en el archivo fuente).
        if rol == "factura_fv" and len(agrupadas) > 1:
            mejor = min(
                agrupadas,
                key=lambda f: (len(paginas_por_archivo[f.archivo]), -len(f.paginas)),
            )
            agrupadas = (mejor,)
        resultado[rol] = agrupadas

    resultado["factura_gf"] = resultado.get("factura_fv", ())
    return resultado


# --------------------------------------------------------------------------------------
# Validaciones cruzadas sin bloquear
# --------------------------------------------------------------------------------------


def _solo_base_nit(valor: str) -> str:
    """Devuelve solo la base numérica antes del dígito de verificación si trae guión."""
    limpio = (valor or "").strip()
    if "-" in limpio:
        limpio = limpio.partition("-")[0]
    return solo_digitos(limpio)


def _es_anio_sospechoso(fecha: date | None, anio_referencia: int) -> bool:
    return fecha is not None and fecha.year > anio_referencia


def validar_cruzado_autorizacion(
    expediente: Expediente,
    informe: InformeSupervision,
    tramite: TramitePago,
    hoy: date,
) -> tuple[AlertaAutorizacionPago, ...]:
    """Verifica coherencia entre expediente, RP, factura, antecedentes, notas y vigencias."""
    alertas: list[AlertaAutorizacionPago] = []
    com = tramite.comunicacion_obligacion
    rel = tramite.relacion_almacen
    acta = tramite.acta_recibo
    rp = expediente.registro_presupuestal
    anio_ref = tramite.anio_cobro or hoy.year

    # 1. Número de RP en GRF-F-089 vs RP SIIF Nación del expediente
    rp_tramite = solo_digitos(com.numero_rp)
    rp_exp = solo_digitos(rp.numero) if rp else ""
    if rp_tramite and rp_exp and rp_tramite != rp_exp:
        alertas.append(
            AlertaAutorizacionPago(
                codigo="rp_no_coincide",
                severidad=SeveridadAlertaAutorizacion.ALTA,
                titulo="Número de RP distinto",
                detalle=(
                    f"El formato GRF-F-089 indica el RP {com.numero_rp}, pero el registro "
                    f"presupuestal del expediente es {rp.numero}."
                ),
                documentos=("GRF-F-089", "RP SIIF Nación"),
            )
        )

    # 2. NIT/Cédula del contratista en contrato, GRF-F-087, GRF-F-089 y RP
    base_esperada = _solo_base_nit(
        expediente.nit_adjudicatario
        or informe.documento_contratista.valor
        or com.nit_cedula
    )
    if base_esperada:
        for etiqueta, valor, doc in (
            ("GRF-F-089", com.nit_cedula, "GRF-F-089"),
            ("GRF-F-087", rel.nit_cedula, "GRF-F-087"),
            ("GIL-F-010", acta.nit_cedula, "GIL-F-010"),
            ("RP SIIF Nación", rp.nit_tercero if rp else "", "RP SIIF Nación"),
        ):
            base_val = _solo_base_nit(valor)
            if base_val and base_val != base_esperada:
                alertas.append(
                    AlertaAutorizacionPago(
                        codigo=f"nit_no_coincide_{etiqueta.lower().replace('-', '_')}",
                        severidad=SeveridadAlertaAutorizacion.ALTA,
                        titulo=f"NIT o cédula distinta en {etiqueta}",
                        detalle=(
                            f"El contratista registrado tiene documento {base_esperada}, "
                            f"pero {etiqueta} registra {base_val}."
                        ),
                        documentos=(doc, "Contrato / RUT"),
                    )
                )

        # 3. Cédula/NIT en cada certificado de antecedentes
        for ant in expediente.antecedentes:
            base_ant = _solo_base_nit(ant.documento_consultado)
            if base_ant and base_ant != base_esperada:
                alertas.append(
                    AlertaAutorizacionPago(
                        codigo=f"antecedente_documento_distinto_{ant.tipo}",
                        severidad=SeveridadAlertaAutorizacion.ALTA,
                        titulo=f"Cédula distinta en antecedente ({ant.entidad or ant.tipo})",
                        detalle=(
                            f"El certificado consultó el documento {base_ant}, pero el "
                            f"contratista del contrato es {base_esperada}."
                        ),
                        documentos=(ant.origen.documento if ant.origen else ant.tipo, "Contrato"),
                    )
                )
            elif not ant.sin_novedad:
                alertas.append(
                    AlertaAutorizacionPago(
                        codigo=f"antecedente_con_novedad_{ant.tipo}",
                        severidad=SeveridadAlertaAutorizacion.ALTA,
                        titulo=f"Antecedente con novedad ({ant.entidad or ant.tipo})",
                        detalle="El certificado reporta una anotación o inhabilidad vigente. Verifica antes de autorizar.",
                        documentos=(ant.origen.documento if ant.origen else ant.tipo,),
                    )
                )

    # 4. Valores: factura vs GRF-F-089 vs notas de entrada
    total_pago = total_pago_comunicacion(com)
    if tramite.naturaleza != NaturalezaContratoPago.SERVICIOS and rel.notas:
        suma_notas = sum((n.valor for n in rel.notas), Decimal("0"))
        if suma_notas > Decimal("0") and (suma_notas + rel.iva) != total_pago and total_pago > Decimal("0"):
            alertas.append(
                AlertaAutorizacionPago(
                    codigo="notas_no_cuadran_con_pago",
                    severidad=SeveridadAlertaAutorizacion.MEDIA,
                    titulo="Notas de almacén no cuadran con el valor del pago",
                    detalle=(
                        f"Las notas más IVA suman {formatear_pesos(suma_notas + rel.iva)}, "
                        f"mientras GRF-F-089 totaliza {formatear_pesos(total_pago)}."
                    ),
                    documentos=("GRF-F-087", "GRF-F-089"),
                )
            )

    # 5. Cuenta bancaria contra certificación y RP
    if rp and rp.numero_cuenta and com.numero_cuenta:
        if solo_digitos(rp.numero_cuenta) != solo_digitos(com.numero_cuenta):
            alertas.append(
                AlertaAutorizacionPago(
                    codigo="cuenta_distinta_rp",
                    severidad=SeveridadAlertaAutorizacion.ALTA,
                    titulo="Cuenta bancaria distinta a la del RP",
                    detalle=(
                        f"GRF-F-089 indica la cuenta {com.numero_cuenta}, pero el RP SIIF "
                        f"registra {rp.numero_cuenta}."
                    ),
                    documentos=("GRF-F-089", "RP SIIF Nación"),
                )
            )

    # 6. Vigencias vencidas
    reglas_vigencia = (
        ("vigencia_rut", "RUT", tramite.vigencias.fecha_rut, 180),
        ("vigencia_parafiscales", "Seguridad social / parafiscales", tramite.vigencias.fecha_parafiscales, 30),
        ("vigencia_bancaria", "Certificación bancaria", tramite.vigencias.fecha_certificacion_bancaria, 30),
    )
    for codigo, nombre, fecha_doc, max_dias in reglas_vigencia:
        if fecha_doc is not None:
            edad = (hoy - fecha_doc).days
            if edad > max_dias:
                alertas.append(
                    AlertaAutorizacionPago(
                        codigo=codigo,
                        severidad=SeveridadAlertaAutorizacion.MEDIA,
                        titulo=f"{nombre} vencido",
                        detalle=f"Tiene {edad} días desde {fecha_doc.isoformat()} (máximo recomendado: {max_dias} días).",
                        documentos=(nombre,),
                    )
                )

    # 7. Años sospechosos en fechas del trámite o del informe
    fechas_revisar = (
        ("acta_fecha", "Fecha del acta GIL-F-010", acta.fecha),
        ("relacion_fecha", "Fecha de relación GRF-F-087", rel.fecha_diligenciamiento),
        ("fecha_factura", "Fecha de factura", rel.fecha_factura),
    )
    for codigo, etiqueta, fecha_val in fechas_revisar:
        if _es_anio_sospechoso(fecha_val, anio_ref):
            alertas.append(
                AlertaAutorizacionPago(
                    codigo=f"anio_sospechoso_{codigo}",
                    severidad=SeveridadAlertaAutorizacion.MEDIA,
                    titulo=f"Año inusual en {etiqueta}",
                    detalle=(
                        f"Registra {fecha_val.isoformat()} cuando el trámite corresponde al año {anio_ref}. "
                        "Confirma que no sea un error de digitación."
                    ),
                    documentos=(etiqueta,),
                )
            )

    return tuple(alertas)


# --------------------------------------------------------------------------------------
# Completar notas de entrada de almacén sin sobrescribir lo ya escrito
# --------------------------------------------------------------------------------------


def completar_notas_desde_expediente(
    tramite: TramitePago,
    notas_extraidas: tuple[NotaEntradaExtraida, ...],
) -> tuple[TramitePago, int]:
    """Llena ``relacion_almacen.notas`` solo cuando está vacío. Retorna (tramite, cantidad)."""
    if tramite.relacion_almacen.notas or not notas_extraidas:
        return tramite, 0
    nuevas = tuple(
        NotaEntradaAlmacen(
            item=idx,
            regional_centro=DATOS_CGAO_PREDETERMINADOS["clave_pci_grf087"],
            codigo_movimiento=n.codigo_movimiento,
            numero_nota=n.numero_nota,
            fecha=n.fecha,
            valor=n.valor_total if n.valor_total is not None else Decimal("0"),
        )
        for idx, n in enumerate(notas_extraidas, start=1)
    )
    return (
        replace(
            tramite,
            relacion_almacen=replace(tramite.relacion_almacen, notas=nuevas),
        ),
        len(nuevas),
    )


# --------------------------------------------------------------------------------------
# Redacción de los dos bloques del correo de solicitud y autorización
# --------------------------------------------------------------------------------------


def construir_correos_autorizacion(
    tramite: TramitePago,
    config_autorizacion: ConfiguracionAutorizacionPago,
    hoy: date,
) -> CorreosAutorizacionPago:
    """Genera los dos bloques del correo según el modelo real del CGAO."""
    com = tramite.comunicacion_obligacion
    contrato = com.numero_contrato or tramite.relacion_almacen.numero_contrato
    factura = com.numero_factura or tramite.relacion_almacen.numero_factura
    total = total_pago_comunicacion(com)
    tipo_txt = "pago total." if tramite.tipo_pago == TipoPago.TOTAL else "pago parcial."
    codigo_asunto = (tramite.acta_recibo.codigo_centro_costo or "954610").strip()
    if codigo_asunto.endswith("10") and len(codigo_asunto) == 6:
        codigo_asunto = codigo_asunto[:4]
    fecha_asunto = f"{hoy.day:02d}{MESES_ABREVIADOS[hoy.month - 1]}{hoy.year}"
    asunto = f"{codigo_asunto}_PAGO_BIENES Y SERVICIOS_{fecha_asunto}"

    nombre_sub = (
        config_autorizacion.nombre_subdireccion.strip()
        or com.ordenador_gasto.strip()
        or "Subdirección de Centro"
    )
    correo_sub = config_autorizacion.correo_subdireccion.strip()
    nombre_rf = (
        config_autorizacion.nombre_recursos_financieros.strip()
        or "Grupo de Recursos Financieros"
    )
    correo_rf = config_autorizacion.correo_recursos_financieros.strip()
    de_sub = (
        f"{nombre_sub}, {com.cargo_ordenador or 'Subdirección de Centro'} CGAO"
        + (f", {correo_sub}" if correo_sub else "")
    )
    para_rf = f"{nombre_rf} {correo_rf}".strip()

    solicitud = BloqueCorreoAutorizacion(
        para=correo_sub or nombre_sub,
        de=tramite.acta_recibo.supervisor_correo or tramite.acta_recibo.supervisor_nombre,
        asunto=asunto,
        cuerpo=(
            f"Buenos días {nombre_sub},\n\n"
            "Respetuosamente me permito solicitar su colaboración para autorizar el radicado "
            "de la siguiente solicitud. Muchas gracias.\n\n"
            "Quedo atento."
        ),
    )

    autorizacion = BloqueCorreoAutorizacion(
        para=para_rf,
        de=de_sub,
        asunto=asunto,
        cuerpo=(
            "Buenos días,\n\n"
            f"Para: {para_rf}\n"
            f"De: {de_sub}\n\n"
            "Autorizo el pago a favor de:\n\n"
            f"Nombre: {com.proveedor or 'POR DILIGENCIAR'}\n"
            f"No de Contrato: {contrato or 'POR DILIGENCIAR'}\n"
            f"Valor del pago: {formatear_pesos(total)}\n"
            f"No. Factura: {factura or 'POR DILIGENCIAR'}\n"
            f"Descripción del pago: {tipo_txt}\n"
            f"Objeto Contractual: {com.objeto or 'POR DILIGENCIAR'}\n\n"
            "Muchas gracias."
        ),
    )

    return CorreosAutorizacionPago(
        asunto_estandar=asunto,
        solicitud_supervisor=solicitud,
        autorizacion_subdireccion=autorizacion,
    )


# --------------------------------------------------------------------------------------
# Evaluación integral del Paso 7
# --------------------------------------------------------------------------------------


def evaluar_autorizacion_pago(
    expediente: Expediente,
    informe: InformeSupervision,
    tramite: TramitePago,
    paginas: tuple[PaginaDocumentoDetectada, ...],
    config_autorizacion: ConfiguracionAutorizacionPago,
    hoy: date,
) -> DiagnosticoAutorizacionPago:
    """Evalúa qué documentos faltan, qué alertas hay y genera los correos de autorización."""
    mapa = mapear_documentos_autorizacion(paginas, tramite.asignaciones_autorizacion)
    es_servicios = tramite.naturaleza == NaturalezaContratoPago.SERVICIOS
    items: list[EstadoDocumentoAutorizacion] = []
    faltantes: list[EstadoDocumentoAutorizacion] = []
    cubiertos: list[EstadoDocumentoAutorizacion] = []
    exigidos = 0
    listos = 0

    for definicion in CATALOGO_DOCUMENTOS_AUTORIZACION:
        aplica = not (definicion.solo_bienes and es_servicios)
        fuentes = mapa.get(definicion.rol, ()) if aplica else ()
        cubierto = bool(fuentes)
        aviso = ""
        if aplica and not cubierto and definicion.es_firmable:
            aviso = "Sube el PDF firmado o descarga el borrador editable."
        estado = EstadoDocumentoAutorizacion(
            definicion=definicion,
            aplica=aplica,
            cubierto=cubierto,
            fuentes=fuentes,
            aviso=aviso,
        )
        items.append(estado)
        if not aplica:
            continue
        if not definicion.opcional:
            exigidos += 1
            if cubierto:
                listos += 1
                cubiertos.append(estado)
            else:
                faltantes.append(estado)
        elif cubierto:
            cubiertos.append(estado)

    alertas = validar_cruzado_autorizacion(expediente, informe, tramite, hoy)
    correos = construir_correos_autorizacion(tramite, config_autorizacion, hoy)
    es_borrador = bool(faltantes) or any(
        a.severidad == SeveridadAlertaAutorizacion.ALTA for a in alertas
    )

    return DiagnosticoAutorizacionPago(
        items=tuple(items),
        faltantes=tuple(faltantes),
        cubiertos=tuple(cubiertos),
        alertas=alertas,
        correos=correos,
        listos_total=listos,
        exigidos_total=exigidos,
        es_borrador=es_borrador,
    )
