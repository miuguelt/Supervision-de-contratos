"""Catálogo de reglas de análisis.

Reúne las reglas de las cuatro perspectivas y las ejecuta sobre un contexto. La interfaz y
las pruebas recorren este catálogo, así que agregar una regla no obliga a tocar nada más.
"""

from __future__ import annotations

from app.dominio.modelos import Hallazgo, Perspectiva, Severidad
from app.dominio.reglas.base import ContextoAnalisis, DefinicionRegla
from app.dominio.reglas.financieras import REGLAS_FINANCIERAS
from app.dominio.reglas.ingenieria import REGLAS_INGENIERIA
from app.dominio.reglas.legal import REGLAS_LEGALES
from app.dominio.reglas.precios import REGLAS_PRECIOS

CATALOGO: tuple[DefinicionRegla, ...] = (
    *REGLAS_LEGALES,
    *REGLAS_INGENIERIA,
    *REGLAS_PRECIOS,
    *REGLAS_FINANCIERAS,
)

ORDEN_SEVERIDAD: dict[Severidad, int] = {
    Severidad.ALTA: 0,
    Severidad.MEDIA: 1,
    Severidad.INFORMATIVA: 2,
}


def reglas_por_perspectiva(perspectiva: Perspectiva) -> tuple[DefinicionRegla, ...]:
    """Reglas registradas para una perspectiva."""
    return tuple(r for r in CATALOGO if r.perspectiva is perspectiva)


def regla(identificador: str) -> DefinicionRegla:
    """Devuelve la definición de una regla por su identificador."""
    for definicion in CATALOGO:
        if definicion.identificador == identificador:
            return definicion
    raise KeyError(f"No existe la regla {identificador}")


def evaluar(contexto: ContextoAnalisis) -> tuple[Hallazgo, ...]:
    """Ejecuta todo el catálogo y devuelve los hallazgos ordenados por severidad.

    El orden es estable: primero las severidades altas y, dentro de cada severidad, el orden
    de declaración del catálogo. Así dos análisis del mismo expediente producen la misma
    lista, que es lo que permite compararlos entre periodos.
    """
    hallazgos: list[tuple[int, int, Hallazgo]] = []
    for posicion, definicion in enumerate(CATALOGO):
        for encontrado in definicion.evaluador(contexto):
            hallazgos.append((ORDEN_SEVERIDAD[encontrado.severidad], posicion, encontrado))
    hallazgos.sort(key=lambda fila: (fila[0], fila[1]))
    return tuple(fila[2] for fila in hallazgos)


def resumen(hallazgos: tuple[Hallazgo, ...]) -> dict[str, int]:
    """Cuenta los hallazgos por severidad, para el encabezado del tablero."""
    conteo = {severidad.value: 0 for severidad in Severidad}
    for encontrado in hallazgos:
        conteo[encontrado.severidad.value] += 1
    return conteo


def resumen_por_perspectiva(hallazgos: tuple[Hallazgo, ...]) -> dict[str, int]:
    """Cuenta los hallazgos por perspectiva."""
    conteo = {perspectiva.value: 0 for perspectiva in Perspectiva}
    for encontrado in hallazgos:
        conteo[encontrado.perspectiva.value] += 1
    return conteo
