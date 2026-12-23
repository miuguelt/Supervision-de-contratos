"""Catálogo puro de documentos generables del contrato activo.

Este módulo no hace entrada ni salida: recibe el estado del contrato ya leído y devuelve
un catálogo ordenado por categoría con el estado real de cada archivo (``listo``,
``borrador`` o ``no_disponible``), sus pendientes y la acción que corresponde en la
interfaz. Nunca inventa fechas, montos ni disponibilidad.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class CategoriaDocumentoGenerable(str, Enum):
    """Agrupaciones prácticas del ciclo contractual para la vista de documentación."""

    SUPERVISION = "supervision"
    MODIFICACION = "modificacion"
    ENTREGA = "entrega"
    PAGO = "pago"
    AUTORIZACION = "autorizacion"
    RESPALDO = "respaldo"


ORDEN_CATEGORIAS: tuple[CategoriaDocumentoGenerable, ...] = (
    CategoriaDocumentoGenerable.SUPERVISION,
    CategoriaDocumentoGenerable.MODIFICACION,
    CategoriaDocumentoGenerable.ENTREGA,
    CategoriaDocumentoGenerable.PAGO,
    CategoriaDocumentoGenerable.AUTORIZACION,
    CategoriaDocumentoGenerable.RESPALDO,
)

METADATOS_CATEGORIAS: dict[CategoriaDocumentoGenerable, tuple[str, str]] = {
    CategoriaDocumentoGenerable.SUPERVISION: (
        "Supervisión e informe",
        "Formatos principales de control mensual, análisis normativo e ítems del contrato.",
    ),
    CategoriaDocumentoGenerable.MODIFICACION: (
        "Modificación contractual (Sección 7)",
        "Materiales, soportes y borrador de correo para trámites de prórroga o adición.",
    ),
    CategoriaDocumentoGenerable.ENTREGA: (
        "Entrega y recepción física",
        "Acta de recepción, reporte imprimible, evidencias fotográficas y código QR.",
    ),
    CategoriaDocumentoGenerable.PAGO: (
        "Trámite de pago",
        "Formatos oficiales SENA sobre las plantillas originales y correos del trámite.",
    ),
    CategoriaDocumentoGenerable.AUTORIZACION: (
        "Autorización de pago",
        "Paquete radicable con los PDF unificados FV, GF y GC, GRF-F-089 y correo.",
    ),
    CategoriaDocumentoGenerable.RESPALDO: (
        "Respaldo del expediente",
        "Copia local verificable del contrato completo y sus documentos.",
    ),
}


class FormatoDocumentoGenerable(str, Enum):
    """Formato de salida o mecanismo de entrega del documento."""

    DOCX = "docx"
    XLSX = "xlsx"
    PDF = "pdf"
    ZIP = "zip"
    HTML = "html"
    SVG = "svg"
    CORREO = "correo"


class EstadoDocumentoGenerable(str, Enum):
    """Disponibilidad real del documento según el estado del contrato."""

    LISTO = "listo"
    BORRADOR = "borrador"
    NO_DISPONIBLE = "no_disponible"


class AccionDocumentoGenerable(str, Enum):
    """Cómo ejecuta la interfaz la acción principal del documento."""

    DESCARGAR = "descargar"
    ABRIR = "abrir"
    COPIAR = "copiar"
    GENERAR_INFORME = "generar_informe"
    GENERAR_ADICION = "generar_adicion"
    GENERAR_ANEXO = "generar_anexo"
    EXPORTAR_MOD_EXCEL = "exportar_mod_excel"


@dataclass(frozen=True)
class CorreoGenerable:
    """Borrador de correo listo para copiar al portapapeles."""

    codigo: str
    titulo: str
    descripcion: str
    asunto: str
    cuerpo: str


@dataclass(frozen=True)
class DocumentoGenerable:
    """Entrada individual del catálogo de documentación generable."""

    codigo: str
    titulo: str
    descripcion: str
    categoria: CategoriaDocumentoGenerable
    formato: FormatoDocumentoGenerable
    estado: EstadoDocumentoGenerable
    accion: AccionDocumentoGenerable
    motivo: str = ""
    pendientes: int = 0
    url: str = ""
    vista_completar: str = ""
    etiqueta_completar: str = ""
    bloque_completar: str = ""
    correo_asunto: str = ""
    correo_cuerpo: str = ""


@dataclass(frozen=True)
class ResumenPagoSelector:
    """Opción resumida para elegir el trámite de pago activo en la vista."""

    identificador: str
    numero_pago: int
    numero_factura: str
    etiqueta: str


@dataclass(frozen=True)
class CategoriaConConteo:
    """Resumen de una categoría para pintar cabeceras y filtros."""

    codigo: CategoriaDocumentoGenerable
    titulo: str
    descripcion: str
    total: int
    listos: int
    borradores: int
    no_disponibles: int


@dataclass(frozen=True)
class CatalogoDocumentosGenerables:
    """Respuesta completa y ordenada del catálogo de documentos generables."""

    contrato_id: str
    numero_proceso: str
    pago_seleccionado_id: str
    pagos: tuple[ResumenPagoSelector, ...]
    documentos: tuple[DocumentoGenerable, ...]
    categorias: tuple[CategoriaConConteo, ...]
    total: int
    listos: int
    borradores: int
    no_disponibles: int
