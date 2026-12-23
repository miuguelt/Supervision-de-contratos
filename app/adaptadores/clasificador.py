"""Clasificación de los documentos del expediente.

El Centro nombra los archivos con abreviaturas estables (``E.P``, ``E.M``, ``A.S``, ``M.R``,
``I.P``) y el SENA identifica sus formatos con un código ``GCCON-F-0xx``. La clasificación usa
las tres señales en este orden: código de formato, nombre del archivo y contenido. Devuelve
``DESCONOCIDO`` cuando ninguna señal alcanza, para que el supervisor lo corrija a mano en
lugar de recibir una clasificación inventada.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.dominio.modelos import TipoDocumento
from app.dominio.normalizacion import clave_rotulo
from app.puertos.extraccion import DocumentoLeido

_RE_CODIGO_FORMATO = re.compile(r"GCCON-[A-Z]-\d{3}")

# Códigos de formato del proceso de gestión contractual del SENA.
CODIGOS_FORMATO: dict[str, TipoDocumento] = {
    "GCCON-F-021": TipoDocumento.CONTRATO,
    "GCCON-F-023": TipoDocumento.INVITACION_PUBLICA,
    "GCCON-F-032": TipoDocumento.DESIGNACION_SUPERVISOR,
    "GCCON-F-038": TipoDocumento.INFORME_EVALUACION,
    "GCCON-F-039": TipoDocumento.INFORME_EVALUACION,
    "GCCON-F-046": TipoDocumento.ESTUDIOS_PREVIOS,
    "GCCON-F-083": TipoDocumento.CARTA_ACEPTACION,
}

# Formatos propios del informe de supervisión que no tienen tipo documental fuente
# dedicado; excluirlos evita que caigan por arrastre en otros tipos al citar normas o códigos.
_CODIGOS_SIN_TIPO: frozenset[str] = frozenset({"GCCON-F-031"})
_MARCAS_TITULO_SIN_TIPO: tuple[str, ...] = ("INFORME DE SUPERVISION",)
_MARCAS_NOMBRE_SIN_TIPO: tuple[str, ...] = (
    "GCCON F 031",
    "INFORME DE SUPERVISION",
)

# Patrones del nombre del archivo, evaluados en orden: el primero que coincide gana.
PATRONES_NOMBRE: tuple[tuple[str, TipoDocumento], ...] = (
    (r"SOLICITUD\s+DE\s+ESTUDIO\s+DE\s+MERCADO", TipoDocumento.SOLICITUD_ESTUDIO_MERCADO),
    (r"CONSTANCIA\s+DE\s+PUBLICACION", TipoDocumento.CONSTANCIA_PUBLICACION),
    (r"SOLICITUD\s+DE\s+CONTRATACION", TipoDocumento.SOLICITUD_CONTRATACION),
    (r"COMITE\s+EVALUADOR", TipoDocumento.COMITE_EVALUADOR),
    (r"COMITE\s+ESTRUCTURADOR|DESIGNACION\s+DEL\s+COMITE", TipoDocumento.COMITE_ESTRUCTURADOR),
    # El SIIF Nación descarga el registro presupuestal como COMPROMISO_<número>.pdf.
    (r"\bCOMPROMISO\b|REGISTRO\s+PRESUPUESTAL", TipoDocumento.REGISTRO_PRESUPUESTAL),
    (r"CARTA\s+DE\s+ACEPTACION", TipoDocumento.CARTA_ACEPTACION),
    (r"COTIZACION", TipoDocumento.COTIZACION),
    (r"CONSOLIDADO|RECOMENDACION\s+DE\s+ADJUDICACION|INFORME\s+DE\s+EVALUACION", TipoDocumento.INFORME_EVALUACION),
    (r"\bCDP\b|DISPONIBILIDAD\s+PRESUPUESTAL", TipoDocumento.CDP),
    (r"\bPAA\b|PLAN\s+ANUAL\s+DE\s+ADQUISICIONES", TipoDocumento.CERTIFICADO_PAA),
    (r"INEXISTENCIA", TipoDocumento.CERTIFICADO_INEXISTENCIA),
    (r"\bE\s*\.?\s*P\b|ESTUDIOS?\s+PREVIOS?", TipoDocumento.ESTUDIOS_PREVIOS),
    (r"\bE\s*\.?\s*M\b|ESTUDIO\s+DE\s+MERCADO", TipoDocumento.ESTUDIO_MERCADO),
    (r"\bA\s*\.?\s*S\b|ANALISIS\s+DEL?\s+SECTOR", TipoDocumento.ANALISIS_SECTOR),
    (r"\bM\s*\.?\s*R\b|MATRIZ\s+DE\s+RIESGOS?", TipoDocumento.MATRIZ_RIESGOS),
    (r"\bI\s*\.?\s*P\b|INVITACION\s+PUBLICA", TipoDocumento.INVITACION_PUBLICA),
    (
        r"APROBACION\s+(?:DE\s+)?(?:LA\s+)?GARANTIA|APROBACION\s+(?:DE\s+)?POLIZA",
        TipoDocumento.APROBACION_GARANTIA,
    ),
    (r"\bPOLIZA\b|GARANTIA\s+UNICA|\bCUM\s+\d{5,}|\bPOL\s*\d{2}\s*\d{2}\s*\d{5,}|\bPOL\s+\d{5,}", TipoDocumento.POLIZA),
    (r"\bFACTURA|FACTURA\s+ELECTRONICA|\bCUFE\b", TipoDocumento.FACTURA),
    (
        r"CERTIFICACION\s+(?:DE\s+)?(?:PAGO|APORTES|SEGURIDAD\s+SOCIAL|PARAFISCALES)|PAZ\s+Y\s+SALVO\s+.*PARAFISCAL",
        TipoDocumento.CERTIFICACION_SEGURIDAD_SOCIAL,
    ),
    (
        r"NOTA\s+(?:DE\s+)?ENTRADA|DEVOLUTIVOS\s+NOTA\s+ENTRADA|ENTRADA\s+ALMACEN",
        TipoDocumento.NOTA_ENTRADA_ALMACEN,
    ),
    (
        r"PLANILLA|\bPILA\b|\bSOI\b|MIPLANILLA|ASOPAGOS|SEGURIDAD\s+SOCIAL|APORTES\s+PARAFISCALES|RESUMEN\s+GENERAL\s+DE\s+PAGO",
        TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
    ),
    (
        r"ACTA\s+(?:DE\s+)?RECIBO|RECIBO\s+A\s+SATISFACCION|ACTA\s+DE\s+ENTREGA",
        TipoDocumento.ACTA_RECIBO,
    ),
    (
        r"INFORME\s+(?:DEL?\s+)?CONTRATISTA|INFORME\s+DE\s+ACTIVIDADES",
        TipoDocumento.INFORME_CONTRATISTA,
    ),
    (r"ACTA\s+(?:DE\s+)?INICIO", TipoDocumento.ACTA_INICIO),
    (
        r"ACTA\s+(?:DE\s+)?LIQUIDACION|LIQUIDACION\s+(?:DEL?\s+|BILATERAL|UNILATERAL)?\s*CONTRATO",
        TipoDocumento.ACTA_LIQUIDACION,
    ),
    (
        r"DESIGNACION\s*(?:DE|DEL)?\s*SUPERVISOR|DESIGNACIONDELSUPERVISOR",
        TipoDocumento.DESIGNACION_SUPERVISOR,
    ),
    (
        r"ANTECEDENTES|PROCURADURIA|CONTRALORIA|MEDIDAS\s+CORRECTIVAS|DELITOS\s+SEXUALES|\bREDAM\b|JUDICIALES|PENALES|\bRNMC\b|\bSIBOR\b|POLICIA",
        TipoDocumento.ANTECEDENTES,
    ),
    (
        r"CERTIFICACION\s+BANCARIA|CERTIFICADO\s+BANCARIO|CUENTA\s+BANCARIA",
        TipoDocumento.CERTIFICACION_BANCARIA,
    ),
    (
        r"\bRUT\b|REGISTRO\s+UNICO\s+TRIBUTARIO",
        TipoDocumento.RUT,
    ),
    (
        r"\bSST\b|SEGURIDAD\s+Y\s+SALUD|SEGURIDAD\s+VIAL|\bPESV\b|SOPORTE\s+AMBIENTAL|"
        r"NORMATIVIDAD\s+AMBIENTAL|POSCONSUMO|RESOLUCION\s*LICENCIA|LICENCIA.*SST",
        TipoDocumento.SOPORTE_SST_AMBIENTAL,
    ),
    (
        r"MODIFICACION\s+(?:DEL?\s+|AL\s+)?CONTRATO|OTROSI|PRORROGA|ADICION\s+(?:DEL?\s+|AL\s+)?CONTRATO",
        TipoDocumento.MODIFICACION_CONTRATO,
    ),
    # Nombre con que el SECOP II descarga el contrato: CO1_PCCNTR_<id>_<estado>.pdf
    (r"\bCO1\s*PCCNTR\b", TipoDocumento.CONTRATO),
    (r"CONTRATO", TipoDocumento.CONTRATO),
)

# Marcas de contenido, con el número mínimo de coincidencias para aceptar el tipo.
@dataclass(frozen=True)
class MarcaContenido:
    """Conjunto de frases que identifican un tipo de documento por su contenido."""

    tipo: TipoDocumento
    frases: tuple[str, ...]
    minimo: int = 2


MARCAS_CONTENIDO: tuple[MarcaContenido, ...] = (
    MarcaContenido(
        TipoDocumento.CARTA_ACEPTACION,
        (
            "CARTA DE ACEPTACION DE LA OFERTA",
            "ACEPTACION EXPRESA E INCONDICIONAL",
            "CONFORMAN EL CONTRATO",
        ),
    ),
    MarcaContenido(
        TipoDocumento.REGISTRO_PRESUPUESTAL,
        (
            "REGISTRO PRESUPUESTAL DEL COMPROMISO",
            "SALDO X OBLIGAR",
            "VALOR TOTAL OPERACIONES",
            "DOCUMENTO SOPORTE",
        ),
    ),
    MarcaContenido(
        TipoDocumento.CERTIFICADO_REPOSITORIO,
        (
            "REPOSITORIO DE DATOS DE LA CONTRATACION",
            "HA SIDO GUARDADO CORRECTAMENTE",
            "FECHA DE REGISTRO BLACKBOX",
        ),
    ),
    MarcaContenido(
        TipoDocumento.EXPORTACION_SECOP,
        (
            "INFORMACION DEL PROCEDIMIENTO",
            "NUMERO DEL PROCESO",
            "JUSTIFICACION DE LA MODALIDAD DE",
            "CRONOGRAMA",
            "LISTA DE RESPUESTA DE PROVEEDORES",
        ),
        minimo=3,
    ),
    MarcaContenido(
        TipoDocumento.CONTRATO,
        (
            "IDENTIFICACION DEL CONTRATO",
            "ID DEL CONTRATO EN SECOP",
            "ESTADO DE CONTRATO",
            "APROBACION DEL CONTRATO",
            "GARANTIAS DEL PROVEEDOR",
        ),
        minimo=3,
    ),
    MarcaContenido(
        TipoDocumento.ESTUDIOS_PREVIOS,
        ("ESTUDIOS PREVIOS DE NECESIDAD", "DESCRIPCION DE LA NECESIDAD", "OBLIGACIONES DE LAS PARTES"),
    ),
    MarcaContenido(
        TipoDocumento.ESTUDIO_MERCADO,
        ("ANALISIS ESTUDIO DE MERCADO", "DESCRIPCION DEL ELEMENTO", "VALOR PROMEDIO"),
    ),
    MarcaContenido(
        TipoDocumento.ANALISIS_SECTOR,
        ("ANALISIS DEL SECTOR", "ESTUDIO DEL SECTOR", "ANALISIS DE LA DEMANDA", "ANALISIS DE LA OFERTA"),
    ),
    MarcaContenido(
        TipoDocumento.MATRIZ_RIESGOS,
        ("MATRIZ DE RIESGOS", "PROBABILIDAD", "IMPACTO", "VALORACION DEL RIESGO", "TRATAMIENTO"),
        minimo=3,
    ),
    MarcaContenido(
        TipoDocumento.INVITACION_PUBLICA,
        ("INVITACION PUBLICA", "REQUISITOS HABILITANTES", "PROCESO DE MINIMA CUANTIA"),
    ),
    MarcaContenido(
        TipoDocumento.CDP,
        ("CERTIFICADO DE DISPONIBILIDAD PRESUPUESTAL", "VALOR CDP", "RUBRO", "APROPIACION"),
    ),
    MarcaContenido(
        TipoDocumento.COTIZACION,
        ("COTIZACION", "VALOR UNITARIO", "SUBTOTAL", "VALIDEZ DE LA OFERTA"),
    ),
    MarcaContenido(
        TipoDocumento.INFORME_EVALUACION,
        ("INFORME DE EVALUACION", "RECOMENDACION AL ORDENADOR DEL GASTO", "PROPONENTE", "CUMPLE"),
        minimo=3,
    ),
    MarcaContenido(
        TipoDocumento.APROBACION_GARANTIA,
        (
            "APROBACION DE GARANTIA",
            "APROBACION DE LA GARANTIA",
            "APROBACION DE POLIZA",
            "GARANTIA APROBADA",
            "FECHA DE APROBACION",
            "CUMPLE CON LOS AMPAROS",
        ),
    ),
    MarcaContenido(
        TipoDocumento.POLIZA,
        (
            "GARANTIA UNICA DE CUMPLIMIENTO",
            "POLIZA DE SEGURO",
            "POLIZA DE SEGURO DE CUMPLIMIENTO",
            "COMPAÑIA MUNDIAL DE SEGUROS",
            "SEGUROS DEL ESTADO",
            "ASEGURADORA",
            "ASEGURADO",
            "AMPARO",
            "VIGENCIA",
            "VIGENCIA DESDE",
            "TOMADOR",
            "BENEFICIARIO",
            "CODIGO DE SEGURIDAD",
            "GARANTIZAR EL PAGO DE LOS PERJUICIOS",
            "PERJUICIOS DERIVADOS",
        ),
        minimo=3,
    ),
    MarcaContenido(
        TipoDocumento.POLIZA,
        (
            "ASEGURADO",
            "GARANTIZAR EL PAGO DE LOS PERJUICIOS",
            "POLIZA DE SEGURO DE CUMPLIMIENTO",
        ),
        minimo=2,
    ),
    MarcaContenido(
        TipoDocumento.FACTURA,
        (
            "FACTURA ELECTRONICA",
            "FACTURA DE VENTA",
            "CUFE",
            "NIT EMISOR",
            "VALOR TOTAL",
            "RESOLUCION DE FACTURACION",
        ),
    ),
    MarcaContenido(
        TipoDocumento.DESIGNACION_SUPERVISOR,
        (
            "DESIGNACION DE SUPERVISOR",
            "DESIGNACION DEL SUPERVISOR",
            "APOYO A LA SUPERVISION",
            "FORMATO DE DESIGNACION DE SUPERVISOR",
            "SUPERVISION",
            "INCOMPATIBILIDAD",
        ),
        minimo=1,
    ),
    MarcaContenido(
        TipoDocumento.NOTA_ENTRADA_ALMACEN,
        (
            "NOTA DE ENTRADA CONSUMO",
            "NOTA DE ENTRADA BIENES NUEVOS",
            "DEVOLUTIVOS - NOTA DE ENTRADA",
            "DEVOLUTIVOS NOTA DE ENTRADA",
            "NOTA DE ENTRADA",
            "TRANSACION NO",
            "TRANSACCION NO",
            "ALMACEN AREAS EXTERNAS",
            "ALMACEN DEVOLUTIVOS",
            "ALMACEN DE CONSUMO",
        ),
        minimo=2,
    ),
    MarcaContenido(
        TipoDocumento.CERTIFICACION_SEGURIDAD_SOCIAL,
        (
            "CERTIFICACION DE PAGOS A SEGURIDAD SOCIAL",
            "APORTES PARAFISCALES",
            "PAZ Y SALVO",
            "LEY 789 DE 2002",
            "ULTIMOS SEIS (6) MESES",
        ),
        minimo=3,
    ),
    MarcaContenido(
        TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
        (
            "PLANILLA INTEGRADA DE LIQUIDACION DE APORTES",
            "RESUMEN GENERAL DE PAGO",
            "LIQUIDACION DETALLADA DE APORTES",
            "DATOS GENERALES DE LA LIQUIDACION",
            "DATOS GENERALES DEL APORTANTE",
            "SEGURIDAD SOCIAL",
            "NUMERO DE PLANILLA",
            "PLANILLA",
            "SALUD",
            "PENSION",
            "ARL",
            "RIESGOS",
            "PARAFISCALES",
        ),
        minimo=3,
    ),
    MarcaContenido(
        TipoDocumento.ACTA_RECIBO,
        (
            "ACTA DE RECIBO A SATISFACCION",
            "RECIBO A SATISFACCION",
            "BIENES Y SERVICIOS RECIBIDOS",
            "A ENTERA SATISFACCION",
        ),
    ),
    MarcaContenido(
        TipoDocumento.INFORME_CONTRATISTA,
        (
            "INFORME DE ACTIVIDADES",
            "INFORME DEL CONTRATISTA",
            "PERIODO REPORTADO",
            "EJECUCION DE ACTIVIDADES",
        ),
    ),
    MarcaContenido(
        TipoDocumento.ACTA_INICIO,
        (
            "ACTA DE INICIO",
            "FECHA DE INICIO DE EJECUCION",
            "INICIO DE EJECUCION DEL CONTRATO",
        ),
    ),
    MarcaContenido(
        TipoDocumento.ANTECEDENTES,
        (
            "CERTIFICADO DE ANTECEDENTES",
            "PROCURADURIA GENERAL DE LA NACION",
            "SISTEMA DE INFORMACION DE REGISTRO DE SANCIONES",
            "CONTRALORIA GENERAL DE LA REPUBLICA",
            "CONTRALORIA DELEGADA",
            "BOLETIN DE RESPONSABLES FISCALES",
            "NO SE ENCUENTRA REPORTADO",
            "RESPONSABLE FISCAL",
            "MEDIDAS CORRECTIVAS",
            "REGISTRO NACIONAL DE MEDIDAS CORRECTIVAS",
            "RNMC",
            "LEY 1801 DE 2016",
            "ANTECEDENTES FISCALES",
            "ANTECEDENTES DISCIPLINARIOS",
            "ANTECEDENTES JUDICIALES",
            "ANTECEDENTES PENALES",
            "REQUERIMIENTOS JUDICIALES",
            "NO TIENE ASUNTOS PENDIENTES",
            "DELITOS SEXUALES",
            "LEY 1918 DE 2018",
            "NO REGISTRA INHABILIDAD",
            "NO REGISTRA SANCIONES",
        ),
    ),
    MarcaContenido(
        TipoDocumento.CERTIFICACION_BANCARIA,
        (
            "CERTIFICACION BANCARIA",
            "CUENTA DE AHORROS",
            "CUENTA CORRIENTE",
            "BANCO DAVIVIENDA",
            "BANCOLOMBIA",
            "BANCO DE BOGOTA",
            "BANCO AGRARIO",
            "TITULAR DE LA CUENTA",
            "NUMERO DE CUENTA",
        ),
    ),
    MarcaContenido(
        TipoDocumento.RUT,
        (
            "REGISTRO UNICO TRIBUTARIO",
            "FORMULARIO 001",
            "NUMERO DE IDENTIFICACION TRIBUTARIA",
            "DIRECCION DE IMPUESTOS Y ADUANAS NACIONALES",
        ),
    ),
    MarcaContenido(
        TipoDocumento.SOPORTE_SST_AMBIENTAL,
        (
            "SEGURIDAD Y SALUD EN EL TRABAJO",
            "SISTEMA DE GESTION",
            "PLAN ESTRATEGICO DE SEGURIDAD VIAL",
            "NORMATIVIDAD AMBIENTAL",
            "POSCONSUMO",
            "MANEJO AMBIENTAL",
            "ELEMENTOS DE PROTECCION PERSONAL",
        ),
    ),
    MarcaContenido(
        TipoDocumento.MODIFICACION_CONTRATO,
        (
            "OTROSI",
            "MODIFICACION AL CONTRATO",
            "PRORROGA DEL CONTRATO",
            "ADICION AL CONTRATO",
            "SUSPENSION DEL CONTRATO",
        ),
    ),
    MarcaContenido(
        TipoDocumento.ACTA_LIQUIDACION,
        (
            "ACTA DE LIQUIDACION",
            "LIQUIDACION BILATERAL",
            "LIQUIDACION UNILATERAL",
            "PAZ Y SALVO",
            "BALANCE FINANCIERO FINAL",
        ),
    ),
    MarcaContenido(
        TipoDocumento.CERTIFICADO_PAA,
        ("PLAN ANUAL DE ADQUISICIONES", "CERTIFICA"),
    ),
    MarcaContenido(
        TipoDocumento.CERTIFICADO_INEXISTENCIA,
        ("INEXISTENCIA DE PERSONAL", "NO EXISTE PERSONAL DE PLANTA"),
        minimo=1,
    ),
)


def codigo_formato(documento: DocumentoLeido) -> str | None:
    """Código de formato del SENA que aparece en el documento, si hay alguno."""
    encontrados = _RE_CODIGO_FORMATO.findall(documento.texto()[:20000])
    if not encontrados:
        return None
    # El primero es el del documento principal; los anexos aparecen después.
    return encontrados[0]


def _nombre_sin_tipo(nombre: str) -> bool:
    """Indica si el nombre corresponde a un formato sin tipo documental fuente."""
    clave = clave_rotulo(nombre.replace("_", " ").replace("-", " "))
    return any(marca in clave for marca in _MARCAS_NOMBRE_SIN_TIPO)


def _es_formato_sin_tipo(
    documento: DocumentoLeido, codigo: str | None = None
) -> bool:
    """Detecta formatos de supervisión o designación para no clasificarlos por error."""
    detectado = codigo if codigo is not None else codigo_formato(documento)
    if detectado in _CODIGOS_SIN_TIPO:
        return True
    if _nombre_sin_tipo(documento.nombre):
        return True
    encabezado = clave_rotulo(documento.texto()[:2000])
    return any(marca in encabezado for marca in _MARCAS_TITULO_SIN_TIPO)


def clasificar_por_nombre(nombre: str) -> TipoDocumento | None:
    """Clasifica usando el nombre del archivo."""
    if _nombre_sin_tipo(nombre):
        return None
    clave = clave_rotulo(nombre.replace("_", " ").replace("-", " "))
    for patron, tipo in PATRONES_NOMBRE:
        if re.search(patron, clave):
            return tipo
    return None


def clasificar_por_contenido(documento: DocumentoLeido) -> TipoDocumento | None:
    """Clasifica usando las frases características del contenido."""
    if _es_formato_sin_tipo(documento):
        return None
    clave = clave_rotulo(documento.texto()[:40000])
    mejor: tuple[int, TipoDocumento] | None = None
    for marca in MARCAS_CONTENIDO:
        aciertos = sum(1 for frase in marca.frases if frase in clave)
        if aciertos >= marca.minimo and (mejor is None or aciertos > mejor[0]):
            mejor = (aciertos, marca.tipo)
    return None if mejor is None else mejor[1]


def clasificar(documento: DocumentoLeido) -> tuple[TipoDocumento, str | None]:
    """Clasifica un documento y devuelve su tipo junto con el código de formato detectado.

    El orden de las señales no es arbitrario. El código de formato es el más fiable porque lo
    imprime el propio sistema de calidad del SENA. El nombre del archivo viene después porque
    el Centro lo usa de forma consistente. El contenido queda al final porque los documentos
    del SECOP II se citan unos a otros y una frase puede aparecer en el documento equivocado.
    """
    codigo = codigo_formato(documento)
    if _es_formato_sin_tipo(documento, codigo):
        return TipoDocumento.DESCONOCIDO, codigo

    if codigo is not None and codigo in CODIGOS_FORMATO:
        return CODIGOS_FORMATO[codigo], codigo

    por_nombre = clasificar_por_nombre(documento.nombre)
    if por_nombre is not None:
        return por_nombre, codigo

    por_contenido = clasificar_por_contenido(documento)
    if por_contenido is not None:
        return por_contenido, codigo

    return TipoDocumento.DESCONOCIDO, codigo


# Documentos en los que vale la pena pagar el costo de reconstruir las tablas.
TIPOS_CON_TABLAS: frozenset[TipoDocumento] = frozenset(
    {
        TipoDocumento.ESTUDIO_MERCADO,
        TipoDocumento.COTIZACION,
        TipoDocumento.EXPORTACION_SECOP,
        TipoDocumento.INFORME_EVALUACION,
        TipoDocumento.MATRIZ_RIESGOS,
        TipoDocumento.CDP,
        TipoDocumento.CONTRATO,
        TipoDocumento.POLIZA,
        TipoDocumento.APROBACION_GARANTIA,
        TipoDocumento.FACTURA,
        TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
        TipoDocumento.ACTA_RECIBO,
        TipoDocumento.MODIFICACION_CONTRATO,
        TipoDocumento.DESCONOCIDO,
    }
)


def requiere_tablas(tipo: TipoDocumento) -> bool:
    """Indica si para ese tipo de documento hace falta reconstruir las tablas."""
    return tipo in TIPOS_CON_TABLAS
