"""Historial inmutable (append-only) del seguimiento de hallazgos y plantillas de nota.

Dominio puro sin entrada ni salida. Cada cambio de estado sobre un hallazgo agrega un
asiento nuevo encadenado por huella SHA-256 al asiento anterior, de modo que alterar o
borrar un registro histórico rompe la cadena y ``verificar_historial`` lo detecta.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Mapping, Sequence

from app.dominio.guias_hallazgos import (
    EstadoGestionHallazgo,
    RegistroGestionHallazgo,
)

PLANTILLAS_NOTA_HALLAZGO: tuple[str, ...] = (
    "En trámite ante la aseguradora; anexo modificatorio pendiente de radicación.",
    "Etapa precontractual: requisito todavía no exigible hasta el perfeccionamiento.",
    "Verificado manualmente en portal oficial sin novedades ni inhabilidades.",
    "Soporte definitivo cargado en el expediente y verificado contra el contrato.",
    "Aclarado por el supervisor con base en los estudios previos del proceso.",
)


@dataclass(frozen=True)
class AsientoGestionHallazgo:
    """Movimiento auditable registrado sobre la gestión de un hallazgo."""

    numero: int
    clave: str
    estado: EstadoGestionHallazgo
    nota: str
    actualizado_en: str
    actualizado_por: str
    huella_anterior: str
    huella: str


def texto_canonico_asiento(
    *,
    numero: int,
    clave: str,
    estado: EstadoGestionHallazgo,
    nota: str,
    actualizado_en: str,
    actualizado_por: str,
    huella_anterior: str,
) -> str:
    """Construye la representación canónica campo por campo (sin reflexión)."""
    return "\n".join(
        (
            f"numero={numero}",
            f"clave={clave}",
            f"estado={estado.value}",
            f"nota={nota}",
            f"actualizado_en={actualizado_en}",
            f"actualizado_por={actualizado_por}",
            f"huella_anterior={huella_anterior}",
        )
    )


def calcular_huella_asiento(
    *,
    numero: int,
    clave: str,
    estado: EstadoGestionHallazgo,
    nota: str,
    actualizado_en: str,
    actualizado_por: str,
    huella_anterior: str,
) -> str:
    """Calcula la huella SHA-256 de un asiento."""
    contenido = texto_canonico_asiento(
        numero=numero,
        clave=clave,
        estado=estado,
        nota=nota,
        actualizado_en=actualizado_en,
        actualizado_por=actualizado_por,
        huella_anterior=huella_anterior,
    )
    return hashlib.sha256(contenido.encode("utf-8")).hexdigest()


def registrar_asiento(
    historial: Sequence[AsientoGestionHallazgo],
    registro: RegistroGestionHallazgo,
) -> tuple[AsientoGestionHallazgo, ...]:
    """Agrega un asiento nuevo al final del historial sin modificar los previos."""
    numero = len(historial) + 1
    huella_anterior = historial[-1].huella if historial else ""
    huella = calcular_huella_asiento(
        numero=numero,
        clave=registro.clave,
        estado=registro.estado,
        nota=registro.nota,
        actualizado_en=registro.actualizado_en,
        actualizado_por=registro.actualizado_por,
        huella_anterior=huella_anterior,
    )
    asiento = AsientoGestionHallazgo(
        numero=numero,
        clave=registro.clave,
        estado=registro.estado,
        nota=registro.nota,
        actualizado_en=registro.actualizado_en,
        actualizado_por=registro.actualizado_por,
        huella_anterior=huella_anterior,
        huella=huella,
    )
    return (*historial, asiento)


def verificar_historial(
    historial: Sequence[AsientoGestionHallazgo],
) -> tuple[bool, str]:
    """Comprueba numeración consecutiva, enlace y huella SHA-256 de cada asiento."""
    huella_esperada_prev = ""
    for indice, asiento in enumerate(historial, start=1):
        if asiento.numero != indice:
            return False, f"Numeración alterada en el asiento {asiento.numero} (se esperaba {indice})."
        if asiento.huella_anterior != huella_esperada_prev:
            return False, f"Cadena rota en el asiento {indice}: la huella anterior no coincide."
        calculada = calcular_huella_asiento(
            numero=asiento.numero,
            clave=asiento.clave,
            estado=asiento.estado,
            nota=asiento.nota,
            actualizado_en=asiento.actualizado_en,
            actualizado_por=asiento.actualizado_por,
            huella_anterior=asiento.huella_anterior,
        )
        if asiento.huella != calculada:
            return False, f"Huella inválida en el asiento {indice}: el contenido fue alterado."
        huella_esperada_prev = asiento.huella
    return True, (
        "Sin asientos registrados."
        if not historial
        else f"Cadena íntegra ({len(historial)} {'asiento' if len(historial) == 1 else 'asientos'})."
    )


def asiento_a_dict(asiento: AsientoGestionHallazgo) -> dict[str, object]:
    """Serializa un asiento a un diccionario JSON-serializable."""
    return {
        "numero": asiento.numero,
        "clave": asiento.clave,
        "estado": asiento.estado.value,
        "nota": asiento.nota,
        "actualizado_en": asiento.actualizado_en,
        "actualizado_por": asiento.actualizado_por,
        "huella_anterior": asiento.huella_anterior,
        "huella": asiento.huella,
    }


def cargar_historial_desde_metadatos(
    metadatos: Mapping[str, object] | None,
) -> tuple[AsientoGestionHallazgo, ...]:
    """Lee el historial encadenado desde `metadatos` tolerando paquetes anteriores."""
    if not metadatos:
        return ()
    bruto = metadatos.get("historial_gestion_hallazgos")
    if not isinstance(bruto, list):
        return ()
    asientos: list[AsientoGestionHallazgo] = []
    for item in bruto:
        if not isinstance(item, Mapping):
            continue
        try:
            estado = EstadoGestionHallazgo(str(item.get("estado", "")))
            numero = int(item.get("numero", 0))
        except (TypeError, ValueError):
            continue
        asientos.append(
            AsientoGestionHallazgo(
                numero=numero,
                clave=str(item.get("clave", "")),
                estado=estado,
                nota=str(item.get("nota", "")),
                actualizado_en=str(item.get("actualizado_en", "")),
                actualizado_por=str(item.get("actualizado_por", "")),
                huella_anterior=str(item.get("huella_anterior", "")),
                huella=str(item.get("huella", "")),
            )
        )
    return tuple(asientos)


def guardar_historial_en_metadatos(
    historial: Sequence[AsientoGestionHallazgo],
) -> list[dict[str, object]]:
    """Convierte el historial a una lista JSON-serializable para `metadatos`."""
    return [asiento_a_dict(asiento) for asiento in historial]


__all__ = [
    "AsientoGestionHallazgo",
    "PLANTILLAS_NOTA_HALLAZGO",
    "asiento_a_dict",
    "calcular_huella_asiento",
    "cargar_historial_desde_metadatos",
    "guardar_historial_en_metadatos",
    "registrar_asiento",
    "texto_canonico_asiento",
    "verificar_historial",
]
