"""Decide a qué contrato pertenecen los documentos que se acaban de recibir.

Un proceso tiene un solo contrato en el sistema. Cargar otra vez sus documentos continúa el
contrato guardado en lugar de abrir uno paralelo, que es como el mismo proceso terminaba
repetido en «Mis contratos» con adiciones y entregas distintas en cada copia.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class NivelCoincidencia(str, Enum):
    """Fuerza de la prueba documental para vincular a otro usuario con un contrato."""

    NINGUNA = "ninguna"
    DEBIL = "debil"
    FUERTE = "fuerte"


@dataclass(frozen=True)
class ContratoCandidato:
    """Contrato guardado y cuántos de los archivos recibidos ya contiene."""

    identificador: str
    numero_proceso: str
    coincidencias: int
    actualizado: datetime


@dataclass(frozen=True)
class CandidatoCompartido:
    """Contrato existente en el sistema evaluado para acceso colaborativo."""

    identificador: str
    numero_proceso: str
    coincidencias: int
    total_documentos_contrato: int
    actualizado: datetime


@dataclass(frozen=True)
class EvaluacionCompartido:
    """Resultado de evaluar si un segundo usuario acredita posesión del contrato."""

    analisis_id: str
    nivel: NivelCoincidencia
    motivo: str
    coincidencias: int
    total_contrato: int


@dataclass(frozen=True)
class CandidatoFusion:
    """Resumen de un contrato duplicado durante la migración a índice único global."""

    identificador: str
    campos_informe_llenos: int
    total_documentos: int
    tiene_trabajo_propio: bool
    actualizado: datetime
    tiene_edicion_guardada: bool = False


def proceso_comparable(numero_proceso: str) -> str:
    """Número de proceso sin espacios ni diferencias de mayúsculas, solo para comparar."""
    return "".join((numero_proceso or "").split()).upper()


def elegir_destino(
    candidatos: Iterable[ContratoCandidato], numero_proceso: str, total_archivos: int
) -> str:
    """Identificador del contrato que debe recibir los archivos, o vacío si es uno nuevo.

    Manda el número del proceso. Sin una coincidencia de número, decide el contenido: basta con
    que el contrato ya tenga la mitad de los archivos, salvo que se sepa que es de otro
    proceso; en ese caso debe tenerlos todos. Así, el RUT de un contratista con varios
    contratos no los mezcla.
    """
    proceso = proceso_comparable(numero_proceso)
    del_proceso: list[ContratoCandidato] = []
    por_contenido: list[ContratoCandidato] = []
    for candidato in candidatos:
        otro = proceso_comparable(candidato.numero_proceso)
        if proceso and otro == proceso:
            del_proceso.append(candidato)
            continue
        es_de_otro = bool(proceso and otro)
        necesarias = total_archivos * 2 if es_de_otro else total_archivos
        if candidato.coincidencias and candidato.coincidencias * 2 >= necesarias:
            por_contenido.append(candidato)
    elegibles = del_proceso or por_contenido
    if not elegibles:
        return ""
    return max(elegibles, key=lambda c: (c.coincidencias, c.actualizado)).identificador


def _clasificar_candidato(
    candidato: CandidatoCompartido, proceso: str
) -> tuple[NivelCoincidencia, str]:
    """Determina si la evidencia del candidato es fuerte, débil o nula."""
    otro = proceso_comparable(candidato.numero_proceso)
    total = candidato.total_documentos_contrato
    coinc = candidato.coincidencias

    if proceso and otro == proceso:
        if coinc >= 2:
            return (
                NivelCoincidencia.FUERTE,
                "Mismo número de proceso y al menos 2 documentos coincidentes por SHA-256.",
            )
        if total == 1 and coinc == 1:
            return (
                NivelCoincidencia.FUERTE,
                "Mismo número de proceso y coincidencia del único documento del contrato.",
            )
        return (
            NivelCoincidencia.DEBIL,
            "Coincide el número de proceso, pero faltan documentos coincidentes para vincular automáticamente.",
        )

    if proceso and otro:
        return NivelCoincidencia.NINGUNA, ""

    if total > 0 and coinc * 2 >= total and (coinc >= 2 or total == 1):
        return (
            NivelCoincidencia.FUERTE,
            "Coincide al menos el 50 % de los documentos del contrato por SHA-256.",
        )
    if coinc >= 1:
        return (
            NivelCoincidencia.DEBIL,
            "Coincide parte de los documentos, pero no alcanza la prueba mínima para vincular automáticamente.",
        )
    return NivelCoincidencia.NINGUNA, ""


def evaluar_acceso_compartido(
    candidatos: Iterable[CandidatoCompartido], numero_proceso: str
) -> EvaluacionCompartido:
    """Evalúa si un usuario puede vincularse automáticamente o debe solicitar acceso.

    Reglas (ADR-016):
    - Nunca vincula dos procesos distintos conocidos.
    - Vínculo automático (``FUERTE``): mismo proceso con >= 2 documentos coincidentes
      (o el único documento si solo hay uno), o >= 50 % de los archivos del contrato.
    - Solicitud (``DEBIL``): solo coincide el número de proceso o una fracción menor.
    """
    proceso = proceso_comparable(numero_proceso)
    peso = {NivelCoincidencia.FUERTE: 2, NivelCoincidencia.DEBIL: 1}
    mejor: tuple[tuple[int, int, datetime], EvaluacionCompartido] | None = None
    for candidato in candidatos:
        nivel, motivo = _clasificar_candidato(candidato, proceso)
        if nivel is NivelCoincidencia.NINGUNA:
            continue
        clave = (peso[nivel], candidato.coincidencias, candidato.actualizado)
        if mejor is None or clave > mejor[0]:
            mejor = (
                clave,
                EvaluacionCompartido(
                    analisis_id=candidato.identificador,
                    nivel=nivel,
                    motivo=motivo,
                    coincidencias=candidato.coincidencias,
                    total_contrato=candidato.total_documentos_contrato,
                ),
            )
    if mejor is None:
        return EvaluacionCompartido("", NivelCoincidencia.NINGUNA, "", 0, 0)
    return mejor[1]


def elegir_principal_fusion(candidatos: Sequence[CandidatoFusion]) -> str:
    """Elige el contrato principal al fusionar duplicados previos de un mismo proceso."""
    if not candidatos:
        return ""
    elegido = max(
        candidatos,
        key=lambda c: (
            c.tiene_edicion_guardada,
            c.tiene_trabajo_propio,
            c.campos_informe_llenos,
            c.total_documentos,
            c.actualizado,
            c.identificador,
        ),
    )
    return elegido.identificador
