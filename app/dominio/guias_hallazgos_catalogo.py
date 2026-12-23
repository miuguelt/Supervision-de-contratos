"""Catálogo unificado de guías de corrección para las 52 reglas del analizador."""

from __future__ import annotations

from app.dominio.guias_hallazgos import (
    DestinoHallazgo,
    GuiaCorreccionHallazgo,
    TipoCorreccion,
)
from app.dominio.guias_hallazgos_legal import GUIAS_LEGALES
from app.dominio.guias_hallazgos_tecnicas import (
    GUIAS_FINANCIERAS,
    GUIAS_INGENIERIA,
    GUIAS_PRECIOS,
)

GUIA_GENERICA = GuiaCorreccionHallazgo(
    tipo=TipoCorreccion.EN_APP,
    donde="4. Informe GCCON-F-031",
    destino=DestinoHallazgo(
        etiqueta="Ir al informe GCCON-F-031",
        vista="vista-informe",
        bloque="bloque-aspectos",
        selector="#campos-generales",
    ),
    que_necesitas="Documento o campo citado en la evidencia del hallazgo.",
    pasos=(
        "Lee la descripción y abre el documento citado en la evidencia.",
        "Corrige el dato correspondiente o carga el soporte faltante.",
        "Vuelve a analizar o deja una nota motivada si requiere aclaración.",
    ),
    como_verificar="El hallazgo desaparece al reevaluar o queda marcado como atendido/justificado.",
)

GUIAS_HALLAZGOS: dict[str, GuiaCorreccionHallazgo] = {
    **GUIAS_LEGALES,
    **GUIAS_INGENIERIA,
    **GUIAS_PRECIOS,
    **GUIAS_FINANCIERAS,
}

__all__ = ["GUIAS_HALLAZGOS", "GUIA_GENERICA"]
