"""Puerto de extracción de documentos.

Separa la lectura física del archivo del resto del sistema. Los servicios trabajan contra
``DocumentoLeido``, así que un documento puede venir de un PDF con capa de texto, de un
reconocimiento óptico futuro o de un doble de prueba.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

Fila = tuple[str, ...]


@dataclass(frozen=True)
class Tabla:
    """Tabla hallada en un documento, con la página donde aparece."""

    pagina: int
    filas: tuple[Fila, ...]

    def encabezado(self) -> Fila:
        return self.filas[0] if self.filas else ()


@dataclass
class DocumentoLeido:
    """Contenido de un documento del expediente."""

    nombre: str
    paginas: tuple[str, ...] = ()
    tablas: tuple[Tabla, ...] = ()
    ruta: str = ""
    error: str = ""
    metadatos: dict[str, str] = field(default_factory=dict)

    @property
    def total_paginas(self) -> int:
        return len(self.paginas)

    @property
    def paginas_sin_texto(self) -> tuple[int, ...]:
        """Números de página (desde 1) que no tienen capa de texto legible."""
        if self.metadatos.get("es_imagen") == "true":
            return (1,)
        return tuple(
            numero
            for numero, texto in enumerate(self.paginas, start=1)
            if not (texto or "").strip()
        )

    def texto(self) -> str:
        """Texto completo del documento, con las páginas separadas por salto de línea."""
        return "\n".join(self.paginas)

    def pagina_de(self, fragmento: str) -> int | None:
        """Número de la primera página que contiene el fragmento."""
        objetivo = fragmento.strip()
        if not objetivo:
            return None
        for numero, texto in enumerate(self.paginas, start=1):
            if objetivo in texto:
                return numero
        return None


class ExtraccionNoDisponible(RuntimeError):
    """El documento no se pudo leer: formato no admitido, archivo dañado o sin texto."""


@runtime_checkable
class ExtractorDocumentos(Protocol):
    """Lee un archivo del expediente y devuelve su texto y sus tablas."""

    def admite(self, ruta: str) -> bool:
        """Indica si el adaptador puede leer ese archivo."""
        ...

    def leer(self, ruta: str, con_tablas: bool = True) -> DocumentoLeido:
        """Lee el archivo. Devuelve ``DocumentoLeido`` con ``error`` si no pudo leerlo.

        ``con_tablas`` permite omitir la detección de tablas, que es la parte costosa, en los
        documentos donde no hace falta.
        """
        ...
