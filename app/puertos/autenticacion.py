"""Puerto de autenticación, identidad y trazabilidad de accesos.

Define los modelos de usuario, rol, evento de auditoría y el contrato para
proveedores externos de identidad (Google OAuth 2.0 / OpenID Connect), sin
acoplar la aplicación a una librería o proveedor HTTP concreto.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

RolUsuario = Literal["supervisor", "coordinacion"]
OrigenUsuario = Literal["google", "local"]


class ErrorAutenticacion(RuntimeError):
    """Falló el flujo de autenticación o la verificación de identidad."""


@dataclass(frozen=True)
class IdentidadGoogle:
    """Identidad verificada devuelta por Google OAuth / OpenID Connect."""

    sub: str
    correo: str
    nombre: str
    correo_verificado: bool


@dataclass(frozen=True)
class Usuario:
    """Usuario autenticado dentro del sistema de supervisión."""

    identificador: str
    google_sub: str
    correo: str
    nombre: str
    rol: RolUsuario
    creado: datetime
    ultimo_acceso: datetime
    acepto_datos_en: datetime | None = None
    version_politica: str = ""
    origen: OrigenUsuario = "google"


@dataclass(frozen=True)
class EventoAuditoria:
    """Registro inalterable de acciones relevantes para control interno y habeas data."""

    identificador: str
    usuario_id: str
    accion: str
    recurso_tipo: str
    recurso_id: str
    propietario_id: str
    detalle: str
    creado: datetime


@runtime_checkable
class ProveedorOAuthGoogle(Protocol):
    """Contrato para autenticar usuarios mediante Google OAuth 2.0 + PKCE."""

    def construir_url_autorizacion(
        self,
        *,
        state: str,
        code_challenge: str,
        redirect_uri: str,
    ) -> str:
        """Genera la URL de redirección hacia Google."""
        ...

    def intercambiar_codigo(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> IdentidadGoogle:
        """Intercambia el código de autorización por una identidad verificada."""
        ...
