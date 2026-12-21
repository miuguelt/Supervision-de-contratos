"""Puerto de persistencia del histórico de análisis.

Guarda el expediente, el informe y los hallazgos de cada análisis para poder comparar
precios de un mismo ítem entre procesos del Centro y retomar un informe a medio diligenciar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from app.dominio.modelos import (
    BitacoraModificaciones,
    Expediente,
    Hallazgo,
    InformeSupervision,
    VerificacionEntrega,
)
from app.dominio.tramite_pago import GestionPagosContrato, PerfilSupervisor
from app.puertos.autenticacion import EventoAuditoria, RolUsuario, Usuario


class RepositorioNoDisponible(RuntimeError):
    """La base de datos no está accesible o el esquema no está instalado."""


@dataclass
class AnalisisGuardado:
    """Un análisis completo tal como queda almacenado."""

    identificador: str
    numero_proceso: str
    objeto: str
    creado: datetime
    actualizado: datetime
    expediente: Expediente
    informe: InformeSupervision
    hallazgos: tuple[Hallazgo, ...] = ()
    sintesis: str = ""
    metadatos: dict[str, str] = field(default_factory=dict)
    # Memoria de la Sección 7: asientos, advertencias vigentes y archivos fuente. Va aparte
    # del informe porque el formato GCCON-F-031 no tiene ese campo y porque es un registro
    # del trámite, no una celda del documento.
    bitacora: BitacoraModificaciones = field(default_factory=BitacoraModificaciones)
    usuario_id: str = ""
    verificacion_entrega: VerificacionEntrega = field(default_factory=VerificacionEntrega)
    gestion_pagos: GestionPagosContrato = field(default_factory=GestionPagosContrato)


@dataclass(frozen=True)
class ResumenAnalisis:
    """Fila del listado del histórico y del área de contratos guardados."""

    identificador: str
    numero_proceso: str
    objeto: str
    actualizado: datetime
    hallazgos_altos: int
    valor_adjudicado: Decimal | None = None
    numero_contrato: str = ""
    contratista: str = ""
    total_documentos: int = 0
    documentos: tuple[dict[str, str], ...] = ()
    campos_pendientes: int = 0
    carpeta: str = ""
    estado: str = "analizado"
    usuario_id: str = ""


@dataclass(frozen=True)
class PrecioHistorico:
    """Precio de un ítem registrado en un análisis anterior del Centro."""

    numero_proceso: str
    descripcion: str
    unidad: str
    cantidad: Decimal
    valor: Decimal
    fecha: datetime


@runtime_checkable
class RepositorioAnalisis(Protocol):
    """Almacenamiento del histórico de análisis."""

    def preparar(self) -> None:
        """Crea el esquema si no existe. Es idempotente."""
        ...

    def guardar(self, analisis: AnalisisGuardado) -> str:
        """Guarda o actualiza un análisis y devuelve su identificador."""
        ...

    def obtener(self, identificador: str) -> AnalisisGuardado | None:
        """Recupera un análisis por su identificador."""
        ...

    def obtener_por_carpeta(self, carpeta: str) -> AnalisisGuardado | None:
        """Recupera un análisis por el nombre de su carpeta en almacén."""
        ...

    def obtener_por_token_entrega(self, token: str) -> AnalisisGuardado | None:
        """Recupera un análisis por el token del enlace público de verificación de entrega."""
        ...

    def listar(
        self, limite: int = 50, usuario_id: str | None = None
    ) -> tuple[ResumenAnalisis, ...]:
        """Lista los análisis más recientes; si ``usuario_id`` viene definido, filtra por dueño."""
        ...

    def eliminar(self, identificador: str) -> bool:
        """Borra un análisis. Devuelve ``False`` si no existía."""
        ...

    def precios_historicos(self, descripcion: str, limite: int = 20) -> tuple[PrecioHistorico, ...]:
        """Precios de ítems parecidos registrados en análisis anteriores."""
        ...

    def registrar_o_actualizar_usuario(
        self,
        *,
        google_sub: str,
        correo: str,
        nombre: str,
        rol_predeterminado: RolUsuario = "supervisor",
    ) -> Usuario:
        """Crea o actualiza un usuario autenticado por Google OAuth."""
        ...

    def obtener_usuario(self, usuario_id: str) -> Usuario | None:
        """Recupera un usuario por su identificador interno."""
        ...

    def crear_usuario_local(
        self,
        *,
        correo: str,
        nombre: str,
        clave_hash: str,
        rol: RolUsuario = "supervisor",
        acepto_datos_en: datetime | None = None,
        version_politica: str = "",
    ) -> Usuario:
        """Crea un usuario con contraseña local y correo único."""
        ...

    def obtener_usuario_por_correo(self, correo: str) -> Usuario | None:
        """Recupera un usuario buscando por correo electrónico normalizado."""
        ...

    def obtener_clave_hash_usuario(self, usuario_id: str) -> str:
        """Devuelve el hash de contraseña de un usuario local o cadena vacía."""
        ...

    def registrar_ultimo_acceso(self, usuario_id: str, fecha: datetime) -> Usuario | None:
        """Actualiza la marca temporal del último acceso del usuario."""
        ...

    def listar_usuarios(self, limite: int = 200) -> tuple[Usuario, ...]:
        """Lista los usuarios registrados ordenados por fecha de creación."""
        ...

    def actualizar_rol_usuario(self, usuario_id: str, rol: RolUsuario) -> Usuario | None:
        """Actualiza el rol de un usuario existente."""
        ...

    def registrar_aceptacion_datos(
        self,
        usuario_id: str,
        version_politica: str,
        fecha: datetime,
    ) -> Usuario | None:
        """Registra la aceptación de la política de tratamiento de datos (Ley 1581)."""
        ...

    def registrar_auditoria(self, evento: EventoAuditoria) -> None:
        """Guarda un asiento en el registro de auditoría."""
        ...

    def listar_auditoria(self, limite: int = 100) -> tuple[EventoAuditoria, ...]:
        """Lista los eventos recientes de auditoría en orden cronológico inverso."""
        ...

    def obtener_perfil_supervisor(self, usuario_id: str) -> PerfilSupervisor | None:
        """Devuelve el perfil reutilizable guardado por un usuario, si existe."""
        ...

    def guardar_perfil_supervisor(
        self, usuario_id: str, perfil: PerfilSupervisor
    ) -> PerfilSupervisor:
        """Persiste el perfil reutilizable del supervisor para precargar trámites de pago."""
        ...
