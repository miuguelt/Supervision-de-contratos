"""Rutas FastAPI de auditoría y administración de usuarios (rol coordinación)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from app.adaptadores.contrasenas import cifrar_contrasena, validar_politica_contrasena
from app.adaptadores.serializacion import a_dict
from app.puertos.autenticacion import RolUsuario
from app.puertos.repositorio import RepositorioNoDisponible


def crear_router_usuarios(
    *,
    exigir_coordinacion: Callable[[], Any],
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_memoria: Callable[[], Any],
    serializar_usuario: Callable[[Any], dict[str, Any]],
    validar_correo_basico: Callable[[str], str],
    registrar_evento_auditoria: Callable[..., None],
) -> APIRouter:
    """Construye el router de auditoría y gestión de usuarios."""
    router = APIRouter()

    @router.get("/api/auditoria")
    def consultar_auditoria(limite: int = 100) -> dict[str, Any]:
        exigir_coordinacion()
        repositorio, _ = obtener_repositorio()
        limite_seguro = max(1, min(int(limite), 500))
        try:
            eventos = repositorio.listar_auditoria(limite=limite_seguro)
        except RepositorioNoDisponible:
            eventos = obtener_memoria().listar_auditoria(limite=limite_seguro)
        return {"eventos": [a_dict(e) for e in eventos]}

    @router.get("/api/usuarios")
    def listar_usuarios_sistema(limite: int = 200) -> dict[str, Any]:
        exigir_coordinacion()
        repositorio, _ = obtener_repositorio()
        limite_seguro = max(1, min(int(limite), 500))
        try:
            usuarios = repositorio.listar_usuarios(limite=limite_seguro)
        except RepositorioNoDisponible:
            usuarios = obtener_memoria().listar_usuarios(limite=limite_seguro)
        return {"usuarios": [serializar_usuario(u) for u in usuarios]}

    @router.post("/api/usuarios")
    async def crear_usuario_coordinacion(peticion: Request) -> JSONResponse:
        actor = exigir_coordinacion()
        cuerpo = await peticion.json()
        if not isinstance(cuerpo, dict):
            raise HTTPException(status_code=400, detail="Solicitud inválida.")
        nombre = str(cuerpo.get("nombre") or "").strip()
        if len(nombre) < 3:
            raise HTTPException(
                status_code=400,
                detail="Ingrese el nombre completo del usuario (mínimo 3 caracteres).",
            )
        correo = validar_correo_basico(str(cuerpo.get("correo") or ""))
        clave = str(cuerpo.get("clave") or "")
        error_clave = validar_politica_contrasena(clave)
        if error_clave:
            raise HTTPException(status_code=400, detail=error_clave)
        rol_raw = str(cuerpo.get("rol") or "supervisor").strip().lower()
        if rol_raw not in {"supervisor", "coordinacion"}:
            raise HTTPException(
                status_code=400, detail="Rol no válido. Use supervisor o coordinacion."
            )
        rol: RolUsuario = "coordinacion" if rol_raw == "coordinacion" else "supervisor"
        clave_hash = cifrar_contrasena(clave)
        repositorio, _ = obtener_repositorio()
        memoria = obtener_memoria()
        try:
            nuevo = repositorio.crear_usuario_local(
                correo=correo, nombre=nombre, clave_hash=clave_hash,
                rol=rol, acepto_datos_en=None, version_politica="",
            )
        except ValueError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err
        except RepositorioNoDisponible:
            try:
                nuevo = memoria.crear_usuario_local(
                    correo=correo, nombre=nombre, clave_hash=clave_hash,
                    rol=rol, acepto_datos_en=None, version_politica="",
                )
            except ValueError as err:
                raise HTTPException(status_code=409, detail=str(err)) from err
        registrar_evento_auditoria(
            usuario_id=actor.identificador if actor is not None else "local",
            accion="crear_usuario", recurso_tipo="usuario",
            recurso_id=nuevo.identificador, propietario_id=nuevo.identificador,
            detalle=f"Usuario local creado por coordinación ({nuevo.correo}, rol {nuevo.rol}).",
        )
        return JSONResponse({"usuario": serializar_usuario(nuevo)}, status_code=201)

    @router.patch("/api/usuarios/{usuario_id}/rol")
    async def actualizar_rol_usuario_coordinacion(
        usuario_id: str, peticion: Request
    ) -> dict[str, Any]:
        actor = exigir_coordinacion()
        cuerpo = await peticion.json()
        if not isinstance(cuerpo, dict):
            raise HTTPException(status_code=400, detail="Solicitud inválida.")
        rol_raw = str(cuerpo.get("rol") or "").strip().lower()
        if rol_raw not in {"supervisor", "coordinacion"}:
            raise HTTPException(
                status_code=400, detail="Rol no válido. Use supervisor o coordinacion."
            )
        rol: RolUsuario = "coordinacion" if rol_raw == "coordinacion" else "supervisor"
        repositorio, _ = obtener_repositorio()
        try:
            actualizado = repositorio.actualizar_rol_usuario(usuario_id, rol)
        except RepositorioNoDisponible:
            actualizado = obtener_memoria().actualizar_rol_usuario(usuario_id, rol)
        if actualizado is None:
            raise HTTPException(status_code=404, detail="Usuario no encontrado.")
        registrar_evento_auditoria(
            usuario_id=actor.identificador if actor is not None else "local",
            accion="cambiar_rol_usuario", recurso_tipo="usuario",
            recurso_id=actualizado.identificador, propietario_id=actualizado.identificador,
            detalle=f"Cambio de rol a {actualizado.rol} para {actualizado.correo}.",
        )
        return {"usuario": serializar_usuario(actualizado)}

    return router
