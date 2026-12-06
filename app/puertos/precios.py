"""Puertos de las fuentes externas de precio y de índices.

Las implementaciones salen a la red. El contrato que ven los servicios es este: devuelven
precios o declaran que no están disponibles. Ninguna implementación puede devolver un valor
inventado cuando la fuente falla; para eso existe ``FuenteNoDisponible``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, runtime_checkable

from app.dominio.modelos import ConsultaExterna, MotivoFallo, PrecioReferencia


class FuenteNoDisponible(RuntimeError):
    """La fuente externa no respondió, respondió con error o no se pudo interpretar.

    El mensaje sigue siendo el primer argumento posicional, así que ``str(error)`` y todo
    ``raise FuenteNoDisponible("texto")`` que ya existía se comportan igual. El motivo y el
    código llegan por nombre y sirven para que la API responda el estado que corresponde en
    lugar de un 502 para todo, y para que el sello de la consulta quede completo.
    """

    def __init__(
        self,
        mensaje: str,
        *,
        codigo_http: int | None = None,
        motivo: MotivoFallo = MotivoFallo.DESCONOCIDO,
        consulta: ConsultaExterna | None = None,
    ) -> None:
        super().__init__(mensaje)
        self.codigo_http = codigo_http
        self.motivo = motivo
        self.consulta = consulta


@dataclass(frozen=True)
class ConsultaPrecio:
    """Lo que se busca en una fuente de referencia."""

    descripcion: str
    unspsc: str | None = None
    unidad: str = ""
    maximo_resultados: int = 20


ALCANCE_PROCESO = "proceso"
ALCANCE_ITEM = "item"


@runtime_checkable
class FuentePrecios(Protocol):
    """Fuente que devuelve precios de referencia.

    ``alcance`` dice a qué se parece lo que la fuente devuelve. Los datos abiertos del SECOP II
    publican el valor de cada proceso, no el de cada artículo, así que comparar un balón
    contra ellos no significa nada; esa fuente tiene alcance de proceso. Un catálogo de
    artículos tiene alcance de ítem.
    """

    nombre: str
    alcance: str

    def buscar(self, consulta: ConsultaPrecio) -> tuple[PrecioReferencia, ...]:
        """Devuelve precios de referencia. Lanza ``FuenteNoDisponible`` si no puede."""
        ...


@runtime_checkable
class FuenteIndices(Protocol):
    """Fuente de la serie del índice de precios al consumidor."""

    nombre: str

    def serie(self, desde: str, hasta: str) -> dict[str, Decimal]:
        """Serie mensual del índice, con claves ``aaaa-mm``.

        Lanza ``FuenteNoDisponible`` cuando la serie no se puede obtener.
        """
        ...
