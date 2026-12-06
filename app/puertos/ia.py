"""Puerto del asistente de análisis.

El catálogo de reglas cubre lo calculable. El asistente agrega lectura de riesgos que no
están en el catálogo y redacta la síntesis del informe de análisis. Es opcional: sin clave
configurada, la aplicación trabaja solo con reglas y lo dice en la interfaz.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from app.dominio.modelos import Hallazgo


class AsistenteNoDisponible(RuntimeError):
    """No hay proveedor configurado, falta la credencial o el servicio no respondió."""


@dataclass(frozen=True)
class SolicitudAnalisis:
    """Resumen del expediente que se entrega al asistente.

    Se envía texto ya recortado por los servicios, nunca el expediente completo: el
    asistente complementa el catálogo, no lo reemplaza.
    """

    objeto: str
    modalidad: str
    resumen_expediente: str
    hallazgos_previos: tuple[str, ...] = ()
    perspectivas: tuple[str, ...] = ("legal", "ingenieria", "precios", "financiera")


@runtime_checkable
class AsistenteAnalisis(Protocol):
    """Asistente que lee el expediente y propone hallazgos adicionales."""

    nombre: str

    @property
    def disponible(self) -> bool:
        """Indica si hay credencial y proveedor configurados."""
        ...

    def analizar(self, solicitud: SolicitudAnalisis) -> tuple[Hallazgo, ...]:
        """Devuelve hallazgos adicionales. Lanza ``AsistenteNoDisponible`` si no puede."""
        ...

    def sintetizar(self, solicitud: SolicitudAnalisis) -> str:
        """Redacta el párrafo de síntesis del informe de análisis."""
        ...


@runtime_checkable
class LectorPolizaVision(Protocol):
    """Puerto opcional para extraer datos estructurados desde imágenes de carátula de póliza."""

    nombre: str

    @property
    def disponible(self) -> bool:
        """Indica si hay credencial configurada para consultar el modelo multimodal."""
        ...

    def leer_caratula(
        self, imagenes_png: Sequence[bytes], nombre_archivo: str = ""
    ) -> dict[str, Any]:
        """Extrae campos estructurados de una póliza. Lanza ``AsistenteNoDisponible`` si falla."""
        ...
