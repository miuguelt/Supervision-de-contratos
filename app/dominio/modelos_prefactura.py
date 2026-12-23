"""Modelos inmutables del dominio para la validación de prefacturas."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from app.dominio.modelos import Certeza, Severidad

NIT_SENA_BASE = "899999034"
TOLERANCIA_REDONDEO = Decimal("1")
CENTAVO = Decimal("0.01")


class VeredictoPrefactura(str, Enum):
    """Resultado global de revisar una prefactura frente al contrato."""

    CONFORME = "conforme"
    CON_OBSERVACIONES = "con_observaciones"
    NO_CONFORME = "no_conforme"


class EstadoCruceItem(str, Enum):
    """Estado de comparación individual de un ítem de la prefactura."""

    CONFORME = "conforme"
    PRECIO_DISTINTO = "precio_distinto"
    CANTIDAD_EXCEDIDA = "cantidad_excedida"
    EXCEDE_RECIBIDO = "excede_recibido"
    ERROR_ARITMETICO = "error_aritmetico"
    NO_ENCONTRADO = "no_encontrado"
    SIN_VERIFICAR = "sin_verificar"


@dataclass(frozen=True)
class ItemPrefactura:
    """Línea leída de la prefactura (o ajustada manualmente por el supervisor)."""

    numero: int
    descripcion: str
    unidad: str = ""
    cantidad: Decimal | None = None
    precio_unitario: Decimal | None = None
    total_linea: Decimal | None = None
    sin_verificar: bool = False
    nota_extraccion: str = ""
    porcentaje_iva: Decimal | None = None
    valor_iva: Decimal | None = None


@dataclass(frozen=True)
class DatosPrefactura:
    """Datos estructurados extraídos de un PDF de prefactura."""

    archivo: str = ""
    numero_prefactura: str = ""
    fecha: date | None = None
    nit_emisor: str = ""
    nombre_emisor: str = ""
    nit_adquirente: str = ""
    referencia_contrato: str = ""
    subtotal: Decimal | None = None
    iva: Decimal | None = None
    total: Decimal | None = None
    items: tuple[ItemPrefactura, ...] = ()
    campos_sin_verificar: tuple[str, ...] = ()
    origen_lectura: str = "pdf_texto"
    cadena_observaciones_siif: str = ""
    correo_adquirente: str = ""
    direccion_adquirente: str = ""
    medio_pago: str = ""


@dataclass(frozen=True)
class HallazgoPrefactura:
    """Novedad detectada al contrastar la prefactura contra el contrato."""

    codigo: str
    categoria: str
    severidad: Severidad
    certeza: Certeza
    titulo: str
    detalle: str


@dataclass(frozen=True)
class ComparacionItemPrefactura:
    """Resultado de cruzar un ítem de la prefactura contra el contrato y la entrega."""

    numero_prefactura: int
    descripcion_prefactura: str
    numero_contrato: int | None
    descripcion_contrato: str
    estado: EstadoCruceItem
    cantidad_prefactura: Decimal | None
    cantidad_contrato: Decimal | None
    cantidad_recibida: Decimal | None
    precio_prefactura: Decimal | None
    precio_contrato: Decimal | None
    total_prefactura: Decimal | None
    total_calculado: Decimal | None
    diferencia_valor: Decimal | None
    detalle: str


@dataclass(frozen=True)
class ResultadoValidacionPrefactura:
    """Informe completo y persistible de una validación de prefactura."""

    identificador: str
    validado_en: datetime
    pago_id: str = ""
    recibida_id: str = ""
    veredicto: VeredictoPrefactura = VeredictoPrefactura.CON_OBSERVACIONES
    datos: DatosPrefactura = field(default_factory=DatosPrefactura)
    hallazgos: tuple[HallazgoPrefactura, ...] = ()
    comparaciones: tuple[ComparacionItemPrefactura, ...] = ()
    total_prefactura: Decimal | None = None
    total_calculado_items: Decimal | None = None
    saldo_disponible: Decimal | None = None
    observaciones_contratista: str = ""
