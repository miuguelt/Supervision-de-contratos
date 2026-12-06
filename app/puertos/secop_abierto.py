"""Puerto para consultar datos públicos del contrato y del proceso en SECOP II.

Define el contrato hacia los datos abiertos de ``datos.gov.co``. Si la fuente falla o no
responde, la implementación debe lanzar ``FuenteNoDisponible`` en lugar de inventar datos.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.dominio.modelos import DatosPublicosSecop


@runtime_checkable
class FuenteSecopAbierto(Protocol):
    """Consulta información pública de contratos, procesos y ejecución en SECOP II."""

    nombre: str

    def consultar(
        self,
        id_contrato: str = "",
        numero_proceso: str = "",
        nit_contratista: str = "",
    ) -> DatosPublicosSecop:
        """Consulta los conjuntos públicos del SECOP II para un contrato o proceso.

        ``nit_contratista`` permite además consultar el registro público del proveedor. Se
        declara aquí, y no solo en el adaptador, porque mientras el puerto lo omitía el
        servicio tenía que olfatear un atributo de infraestructura para saber si podía
        pasarlo.

        Lanza ``FuenteNoDisponible`` cuando la consulta principal falla por red o HTTP.
        """
        ...
