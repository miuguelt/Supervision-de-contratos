"""Serialización enriquecida de hallazgos con guías de corrección y gestión auditable."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from app.adaptadores.serializacion import a_dict
from app.dominio.guias_hallazgos import (
    cargar_gestion_desde_metadatos,
    clave_estable_hallazgo,
    conteo_severidad_efectivo,
    guia_a_dict,
    guia_de_regla,
    registro_gestion_a_dict,
)
from app.dominio.historial_hallazgos import (
    PLANTILLAS_NOTA_HALLAZGO,
    asiento_a_dict,
    cargar_historial_desde_metadatos,
    verificar_historial,
)
from app.dominio.modelos import Hallazgo
from app.dominio.reglas.catalogo import resumen, resumen_por_perspectiva


def serializar_hallazgos(
    hallazgos: Sequence[Hallazgo],
    metadatos: Mapping[str, object] | None = None,
) -> list[dict[str, Any]]:
    """Convierte hallazgos del dominio en diccionarios enriquecidos para la interfaz.

    Conserva intacto el modelo ``Hallazgo`` guardado en base de datos y respaldos: los
    campos ``clave_estable``, ``guia``, ``gestion`` e ``historial`` se calculan al responder.
    """
    gestion = cargar_gestion_desde_metadatos(metadatos)
    historial = cargar_historial_desde_metadatos(metadatos)
    por_clave: dict[str, list[dict[str, Any]]] = {}
    for asiento in historial:
        por_clave.setdefault(asiento.clave, []).append(asiento_a_dict(asiento))
    salida: list[dict[str, Any]] = []
    for item in hallazgos:
        base = a_dict(item)
        clave = clave_estable_hallazgo(item)
        registro = gestion.get(clave)
        base["clave_estable"] = clave
        base["guia"] = guia_a_dict(guia_de_regla(item.regla))
        base["gestion"] = registro_gestion_a_dict(registro)
        base["historial"] = por_clave.get(clave, [])
        salida.append(base)
    return salida


def resumen_hallazgos(
    hallazgos: Sequence[Hallazgo],
    metadatos: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    """Devuelve conteos brutos y efectivos, integridad del historial y plantillas de nota."""
    gestion = cargar_gestion_desde_metadatos(metadatos)
    historial = cargar_historial_desde_metadatos(metadatos)
    valida, detalle = verificar_historial(historial)
    efectivos = conteo_severidad_efectivo(hallazgos, gestion)
    resueltos = sum(1 for item in hallazgos if (reg := gestion.get(clave_estable_hallazgo(item))) and reg.esta_resuelto)
    return {
        "conteo_severidad": resumen(tuple(hallazgos)),
        "conteo_efectivo": efectivos,
        "conteo_resueltos": resueltos,
        "conteo_perspectiva": resumen_por_perspectiva(tuple(hallazgos)),
        "integridad_historial": {
            "valida": valida,
            "detalle": detalle,
            "total_asientos": len(historial),
        },
        "plantillas_nota": list(PLANTILLAS_NOTA_HALLAZGO),
    }


__all__ = ["resumen_hallazgos", "serializar_hallazgos"]
