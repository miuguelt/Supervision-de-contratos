"""Decide a qué contrato pertenecen los documentos que se acaban de recibir.

Un proceso tiene un solo contrato en el sistema. Cargar otra vez sus documentos continúa el
contrato guardado en lugar de abrir uno paralelo, que es como el mismo proceso terminaba
repetido en «Mis contratos» con adiciones y entregas distintas en cada copia.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ContratoCandidato:
    """Contrato guardado y cuántos de los archivos recibidos ya contiene."""

    identificador: str
    numero_proceso: str
    coincidencias: int
    actualizado: datetime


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
