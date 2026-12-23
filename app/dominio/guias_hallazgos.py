"""Tipos puros y gestión auditable de las guías de corrección de hallazgos.

Vive en el dominio sin entrada ni salida: describe dónde se corrige cada regla, qué
soporte o dato se necesita, los pasos numerados y el estado de seguimiento que registra el
supervisor (`pendiente`, `atendido` o `justificado` con nota obligatoria).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Sequence

from app.dominio.modelos import Hallazgo, Severidad
from app.dominio.normalizacion import clave_rotulo, colapsar_espacios

_RE_NO_ALFA = re.compile(r"[^A-Z0-9]+")


class TipoCorreccion(str, Enum):
    """Naturaleza de la acción que necesita el hallazgo."""

    EN_APP = "en_app"
    SUBIR_SOPORTE = "subir_soporte"
    TRAMITE_EXTERNO = "tramite_externo"


class EstadoGestionHallazgo(str, Enum):
    """Estado de atención registrado por el supervisor sobre un hallazgo."""

    PENDIENTE = "pendiente"
    ATENDIDO = "atendido"
    JUSTIFICADO = "justificado"


ETIQUETAS_TIPO_CORRECCION: dict[TipoCorreccion, str] = {
    TipoCorreccion.EN_APP: "En esta aplicación",
    TipoCorreccion.SUBIR_SOPORTE: "Subir soporte",
    TipoCorreccion.TRAMITE_EXTERNO: "Trámite externo",
}

ETIQUETAS_ESTADO_GESTION: dict[EstadoGestionHallazgo, str] = {
    EstadoGestionHallazgo.PENDIENTE: "Pendiente",
    EstadoGestionHallazgo.ATENDIDO: "Atendido",
    EstadoGestionHallazgo.JUSTIFICADO: "Justificado con nota",
}


@dataclass(frozen=True)
class DestinoHallazgo:
    """Punto exacto de la aplicación al que lleva un hallazgo para corregirse."""

    etiqueta: str
    vista: str
    bloque: str = ""
    selector: str = ""


@dataclass(frozen=True)
class EnlaceOficial:
    """Enlace externo a un portal público oficial para comprobación o trámite."""

    etiqueta: str
    url: str


@dataclass(frozen=True)
class GuiaCorreccionHallazgo:
    """Instrucción completa para ubicar, corregir y verificar un hallazgo."""

    tipo: TipoCorreccion
    donde: str
    destino: DestinoHallazgo
    que_necesitas: str
    pasos: tuple[str, ...]
    como_verificar: str
    acciones_secundarias: tuple[DestinoHallazgo, ...] = ()
    enlaces_oficiales: tuple[EnlaceOficial, ...] = ()


@dataclass(frozen=True)
class RegistroGestionHallazgo:
    """Estado de gestión guardado para una clave estable de hallazgo."""

    clave: str
    estado: EstadoGestionHallazgo
    nota: str = ""
    actualizado_en: str = ""
    actualizado_por: str = ""

    @property
    def esta_resuelto(self) -> bool:
        """Indica si el supervisor ya atendió o justificó el hallazgo."""
        return self.estado in (
            EstadoGestionHallazgo.ATENDIDO,
            EstadoGestionHallazgo.JUSTIFICADO,
        )


def clave_estable_hallazgo(hallazgo: Hallazgo) -> str:
    """Genera una clave determinista para conservar la gestión entre análisis.

    Combina el identificador de la regla con la descripción normalizada (sin tildes ni
    espacios repetidos), de modo que el seguimiento sobreviva a nuevas corridas sin
    necesitar identificadores autoincrementales.
    """
    descripcion = _RE_NO_ALFA.sub(" ", clave_rotulo(colapsar_espacios(hallazgo.descripcion))).strip()
    base = f"{hallazgo.regla.upper()}|{descripcion}"
    resumen_hash = hashlib.sha256(base.encode("utf-8")).hexdigest()[:12]
    return f"{hallazgo.regla.upper()}-{resumen_hash}"


def validar_registro_gestion(
    clave: str,
    estado: EstadoGestionHallazgo,
    nota: str,
    *,
    actualizado_en: str,
    actualizado_por: str = "",
) -> RegistroGestionHallazgo:
    """Valida las reglas de negocio al registrar el estado de un hallazgo."""
    clave_limpia = colapsar_espacios(clave)
    if not clave_limpia:
        raise ValueError("La clave del hallazgo no puede estar vacía.")
    nota_limpia = colapsar_espacios(nota)
    if estado is EstadoGestionHallazgo.JUSTIFICADO and len(nota_limpia) < 10:
        raise ValueError(
            "Para justificar un hallazgo debes escribir una nota motivada de al menos 10 caracteres."
        )
    return RegistroGestionHallazgo(
        clave=clave_limpia,
        estado=estado,
        nota=nota_limpia,
        actualizado_en=actualizado_en,
        actualizado_por=colapsar_espacios(actualizado_por),
    )


def esta_resuelto(
    hallazgo: Hallazgo,
    gestion: Mapping[str, RegistroGestionHallazgo] | None,
) -> bool:
    """Indica si el hallazgo tiene estado `atendido` o `justificado` en la gestión dada."""
    if not gestion:
        return False
    registro = gestion.get(clave_estable_hallazgo(hallazgo))
    return registro is not None and registro.esta_resuelto


def conteo_severidad_efectivo(
    hallazgos: Sequence[Hallazgo],
    gestion: Mapping[str, RegistroGestionHallazgo] | None = None,
) -> dict[str, int]:
    """Cuenta solo los hallazgos pendientes por severidad."""
    conteo = {severidad.value: 0 for severidad in Severidad}
    for item in hallazgos:
        if esta_resuelto(item, gestion):
            continue
        conteo[item.severidad.value] += 1
    return conteo


def guia_de_regla(regla: str) -> GuiaCorreccionHallazgo:
    """Devuelve la guía de corrección registrada para una regla del catálogo."""
    from app.dominio.guias_hallazgos_catalogo import GUIAS_HALLAZGOS, GUIA_GENERICA

    return GUIAS_HALLAZGOS.get(regla.strip().upper(), GUIA_GENERICA)


def guia_a_dict(guia: GuiaCorreccionHallazgo) -> dict[str, object]:
    """Convierte una guía pura a un diccionario estable para API e interfaz web."""
    return {
        "tipo": guia.tipo.value,
        "tipo_legible": ETIQUETAS_TIPO_CORRECCION[guia.tipo],
        "donde": guia.donde,
        "destino": _destino_a_dict(guia.destino),
        "que_necesitas": guia.que_necesitas,
        "pasos": list(guia.pasos),
        "como_verificar": guia.como_verificar,
        "acciones_secundarias": [_destino_a_dict(a) for a in guia.acciones_secundarias],
        "enlaces_oficiales": [
            {"etiqueta": enlace.etiqueta, "url": enlace.url}
            for enlace in guia.enlaces_oficiales
        ],
    }


def registro_gestion_a_dict(registro: RegistroGestionHallazgo | None) -> dict[str, object]:
    """Serializa el estado de gestión de un hallazgo (o el estado pendiente por defecto)."""
    if registro is None:
        return {
            "estado": EstadoGestionHallazgo.PENDIENTE.value,
            "estado_legible": ETIQUETAS_ESTADO_GESTION[EstadoGestionHallazgo.PENDIENTE],
            "nota": "",
            "actualizado_en": "",
            "actualizado_por": "",
            "resuelto": False,
        }
    return {
        "estado": registro.estado.value,
        "estado_legible": ETIQUETAS_ESTADO_GESTION[registro.estado],
        "nota": registro.nota,
        "actualizado_en": registro.actualizado_en,
        "actualizado_por": registro.actualizado_por,
        "resuelto": registro.esta_resuelto,
    }


def cargar_gestion_desde_metadatos(
    metadatos: Mapping[str, object] | None,
) -> dict[str, RegistroGestionHallazgo]:
    """Lee el mapa `gestion_hallazgos` desde metadatos persistidos sin fallar en datos previos."""
    if not metadatos:
        return {}
    bruto = metadatos.get("gestion_hallazgos")
    if not isinstance(bruto, Mapping):
        return {}
    resultado: dict[str, RegistroGestionHallazgo] = {}
    for clave, valor in bruto.items():
        if not isinstance(clave, str) or not isinstance(valor, Mapping):
            continue
        estado_raw = str(valor.get("estado", EstadoGestionHallazgo.PENDIENTE.value))
        try:
            estado = EstadoGestionHallazgo(estado_raw)
        except ValueError:
            continue
        resultado[clave] = RegistroGestionHallazgo(
            clave=clave,
            estado=estado,
            nota=str(valor.get("nota", "")),
            actualizado_en=str(valor.get("actualizado_en", "")),
            actualizado_por=str(valor.get("actualizado_por", "")),
        )
    return resultado


def guardar_gestion_en_metadatos(
    gestion: Mapping[str, RegistroGestionHallazgo],
) -> dict[str, dict[str, str]]:
    """Convierte los registros activos a un diccionario JSON-serializable."""
    return {
        clave: {
            "estado": reg.estado.value,
            "nota": reg.nota,
            "actualizado_en": reg.actualizado_en,
            "actualizado_por": reg.actualizado_por,
        }
        for clave, reg in gestion.items()
        if reg.estado is not EstadoGestionHallazgo.PENDIENTE or reg.nota
    }


def _destino_a_dict(destino: DestinoHallazgo) -> dict[str, str]:
    return {
        "etiqueta": destino.etiqueta,
        "vista": destino.vista,
        "bloque": destino.bloque,
        "selector": destino.selector,
    }


__all__ = [
    "DestinoHallazgo",
    "EnlaceOficial",
    "EstadoGestionHallazgo",
    "ETIQUETAS_ESTADO_GESTION",
    "ETIQUETAS_TIPO_CORRECCION",
    "GuiaCorreccionHallazgo",
    "RegistroGestionHallazgo",
    "TipoCorreccion",
    "cargar_gestion_desde_metadatos",
    "clave_estable_hallazgo",
    "conteo_severidad_efectivo",
    "esta_resuelto",
    "guardar_gestion_en_metadatos",
    "guia_a_dict",
    "guia_de_regla",
    "registro_gestion_a_dict",
    "validar_registro_gestion",
]
