"""Rutas FastAPI de autenticación local, desarrollo local y Google OAuth 2.0 + PKCE."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.adaptadores.autenticacion_google import generar_pkce
from app.adaptadores.contrasenas import (
    cifrar_contrasena,
    validar_politica_contrasena,
    verificar_contrasena,
)
from app.puertos.autenticacion import ErrorAutenticacion, RolUsuario
from app.puertos.repositorio import RepositorioNoDisponible


def crear_router_auth(
    *,
    obtener_usuario_actual: Callable[[], Any],
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_memoria: Callable[[], Any],
    obtener_configuracion: Callable[[], Any],
    obtener_gestor_sesiones: Callable[[], Any],
    obtener_proveedor_oauth: Callable[[], Any],
    es_peticion_loopback: Callable[[Request], bool],
    serializar_usuario: Callable[[Any], dict[str, Any]],
    emitir_cookie_sesion: Callable[[JSONResponse | RedirectResponse, Any], None],
    validar_correo_basico: Callable[[str], str],
    registrar_evento_auditoria: Callable[..., None],
    url_callback_google: Callable[[Request], str],
    perfiles_dev_local: tuple[dict[str, str], ...],
    cookie_sesion: str,
    cookie_oauth_estado: str,
) -> APIRouter:
    """Construye el router de autenticación preservando rutas, cookies y auditoría."""
    router = APIRouter()

    @router.get("/api/auth/estado")
    def estado_autenticacion(peticion: Request) -> dict[str, Any]:
        usuario = obtener_usuario_actual()
        cfg = obtener_configuracion()
        google_habilitado = bool(cfg.google_client_id and cfg.google_client_secret)
        dev_auth_activo = cfg.dev_auth and es_peticion_loopback(peticion)
        return {
            "auth_obligatoria": cfg.auth_obligatoria,
            "google_configurado": bool(cfg.google_client_id),
            "google_habilitado": google_habilitado,
            "registro_local_habilitado": True,
            "dev_auth_habilitado": dev_auth_activo,
            "perfiles_dev": (
                [
                    {"clave": p["clave"], "etiqueta": p["etiqueta"], "rol": p["rol"]}
                    for p in perfiles_dev_local
                ]
                if dev_auth_activo
                else []
            ),
            "version_politica": cfg.version_politica_datos,
            "autenticado": usuario is not None,
            "usuario": serializar_usuario(usuario) if usuario is not None else None,
        }

    @router.post("/api/auth/dev/ingresar")
    async def ingresar_perfil_dev_local(peticion: Request) -> JSONResponse:
        """Emite sesión real para perfiles locales de prueba bajo candado estricto."""
        cfg = obtener_configuracion()
        if not cfg.dev_auth or not es_peticion_loopback(peticion):
            raise HTTPException(status_code=404, detail="No encontrado.")
        cuerpo = await peticion.json()
        if not isinstance(cuerpo, dict):
            raise HTTPException(status_code=400, detail="Solicitud inválida.")
        clave_perfil = str(cuerpo.get("perfil") or "").strip().lower()
        perfil = next((p for p in perfiles_dev_local if p["clave"] == clave_perfil), None)
        if perfil is None:
            raise HTTPException(status_code=400, detail="Perfil de desarrollo no reconocido.")
        rol: RolUsuario = "coordinacion" if perfil["rol"] == "coordinacion" else "supervisor"
        ahora = datetime.now(timezone.utc)
        repositorio, _ = obtener_repositorio()
        memoria = obtener_memoria()
        try:
            usuario = repositorio.registrar_o_actualizar_usuario(
                google_sub=f"dev:{perfil['clave']}",
                correo=perfil["correo"],
                nombre=perfil["nombre"],
                rol_predeterminado=rol,
            )
            if usuario.acepto_datos_en is None:
                usuario = (
                    repositorio.registrar_aceptacion_datos(
                        usuario.identificador, cfg.version_politica_datos, ahora
                    )
                    or usuario
                )
        except RepositorioNoDisponible:
            usuario = memoria.registrar_o_actualizar_usuario(
                google_sub=f"dev:{perfil['clave']}",
                correo=perfil["correo"],
                nombre=perfil["nombre"],
                rol_predeterminado=rol,
            )
            if usuario.acepto_datos_en is None:
                usuario = (
                    memoria.registrar_aceptacion_datos(
                        usuario.identificador, cfg.version_politica_datos, ahora
                    )
                    or usuario
                )
        registrar_evento_auditoria(
            usuario_id=usuario.identificador,
            accion="inicio_sesion_dev",
            recurso_tipo="usuario",
            recurso_id=usuario.identificador,
            propietario_id=usuario.identificador,
            detalle=f"Inicio de sesión en modo desarrollo local ({perfil['clave']}, rol {usuario.rol}).",
        )
        respuesta = JSONResponse({"autenticado": True, "usuario": serializar_usuario(usuario)})
        emitir_cookie_sesion(respuesta, usuario)
        return respuesta

    @router.post("/api/auth/registro")
    async def registrar_usuario_local(peticion: Request) -> JSONResponse:
        cuerpo = await peticion.json()
        if not isinstance(cuerpo, dict):
            raise HTTPException(status_code=400, detail="Solicitud inválida.")
        nombre = str(cuerpo.get("nombre") or "").strip()
        if len(nombre) < 3:
            raise HTTPException(
                status_code=400, detail="Ingrese su nombre completo (mínimo 3 caracteres)."
            )
        correo = validar_correo_basico(str(cuerpo.get("correo") or ""))
        clave = str(cuerpo.get("clave") or "")
        error_clave = validar_politica_contrasena(clave)
        if error_clave:
            raise HTTPException(status_code=400, detail=error_clave)
        if cuerpo.get("acepta_politica") is not True:
            raise HTTPException(
                status_code=400,
                detail="Debe aceptar la política de tratamiento de datos personales (Ley 1581 de 2012).",
            )
        cfg = obtener_configuracion()
        clave_hash = cifrar_contrasena(clave)
        rol_asignado: RolUsuario = (
            "coordinacion" if correo in cfg.correos_coordinacion else "supervisor"
        )
        ahora = datetime.now(timezone.utc)
        repositorio, _ = obtener_repositorio()
        memoria = obtener_memoria()
        try:
            usuario = repositorio.crear_usuario_local(
                correo=correo, nombre=nombre, clave_hash=clave_hash, rol=rol_asignado,
                acepto_datos_en=ahora, version_politica=cfg.version_politica_datos,
            )
        except ValueError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err
        except RepositorioNoDisponible:
            try:
                usuario = memoria.crear_usuario_local(
                    correo=correo, nombre=nombre, clave_hash=clave_hash, rol=rol_asignado,
                    acepto_datos_en=ahora, version_politica=cfg.version_politica_datos,
                )
            except ValueError as err:
                raise HTTPException(status_code=409, detail=str(err)) from err
        registrar_evento_auditoria(
            usuario_id=usuario.identificador,
            accion="registro_local",
            recurso_tipo="usuario",
            recurso_id=usuario.identificador,
            propietario_id=usuario.identificador,
            detalle=f"Creación de cuenta local ({usuario.rol}) con aceptación Ley 1581.",
        )
        respuesta = JSONResponse(
            {"autenticado": True, "usuario": serializar_usuario(usuario)}, status_code=201
        )
        emitir_cookie_sesion(respuesta, usuario)
        return respuesta

    @router.post("/api/auth/ingresar")
    async def ingresar_usuario_local(peticion: Request) -> JSONResponse:
        cuerpo = await peticion.json()
        if not isinstance(cuerpo, dict):
            raise HTTPException(status_code=400, detail="Solicitud inválida.")
        correo = validar_correo_basico(str(cuerpo.get("correo") or ""))
        clave = str(cuerpo.get("clave") or "")
        if not clave:
            raise HTTPException(status_code=400, detail="Ingrese su contraseña.")
        cfg = obtener_configuracion()
        repositorio, _ = obtener_repositorio()
        memoria = obtener_memoria()
        try:
            usuario = repositorio.obtener_usuario_por_correo(correo)
            clave_hash = (
                repositorio.obtener_clave_hash_usuario(usuario.identificador)
                if usuario is not None else ""
            )
        except RepositorioNoDisponible:
            usuario = memoria.obtener_usuario_por_correo(correo)
            clave_hash = (
                memoria.obtener_clave_hash_usuario(usuario.identificador)
                if usuario is not None else ""
            )
        if usuario is None or not clave_hash or not verificar_contrasena(clave, clave_hash):
            raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")
        ahora = datetime.now(timezone.utc)
        try:
            actualizado = repositorio.registrar_ultimo_acceso(usuario.identificador, ahora) or usuario
            if actualizado.correo.lower() in cfg.correos_coordinacion and actualizado.rol != "coordinacion":
                actualizado = repositorio.actualizar_rol_usuario(actualizado.identificador, "coordinacion") or actualizado
        except RepositorioNoDisponible:
            actualizado = memoria.registrar_ultimo_acceso(usuario.identificador, ahora) or usuario
            if actualizado.correo.lower() in cfg.correos_coordinacion and actualizado.rol != "coordinacion":
                actualizado = memoria.actualizar_rol_usuario(actualizado.identificador, "coordinacion") or actualizado
        registrar_evento_auditoria(
            usuario_id=actualizado.identificador,
            accion="inicio_sesion_local",
            recurso_tipo="usuario",
            recurso_id=actualizado.identificador,
            propietario_id=actualizado.identificador,
            detalle=f"Inicio de sesión local ({actualizado.rol}).",
        )
        respuesta = JSONResponse({"autenticado": True, "usuario": serializar_usuario(actualizado)})
        emitir_cookie_sesion(respuesta, actualizado)
        return respuesta

    @router.get("/api/auth/google/iniciar")
    def iniciar_google_oauth(peticion: Request) -> RedirectResponse:
        verificador, desafio = generar_pkce()
        estado = uuid.uuid4().hex
        try:
            url = obtener_proveedor_oauth().construir_url_autorizacion(
                state=estado, code_challenge=desafio, redirect_uri=url_callback_google(peticion)
            )
        except ErrorAutenticacion as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        carga_estado = obtener_gestor_sesiones().firmar(
            {"estado": estado, "verificador": verificador}, ttl_segundos=600
        )
        respuesta = RedirectResponse(url=url, status_code=302)
        respuesta.set_cookie(
            key=cookie_oauth_estado, value=carga_estado, httponly=True, samesite="lax",
            secure=obtener_configuracion().cookie_segura, max_age=600, path="/",
        )
        return respuesta

    @router.get("/api/auth/google/callback", name="callback_google")
    def callback_google(
        peticion: Request, code: str = "", state: str = "", error: str = ""
    ) -> RedirectResponse:
        if error:
            codigo_error = "google_cancelado" if error == "access_denied" else "google_error"
            resp_err = RedirectResponse(url=f"/?auth_error={quote(codigo_error)}", status_code=302)
            resp_err.delete_cookie(cookie_oauth_estado, path="/")
            return resp_err
        datos_estado = obtener_gestor_sesiones().verificar(peticion.cookies.get(cookie_oauth_estado, ""))
        if not datos_estado or not state or datos_estado.get("estado") != state:
            raise HTTPException(status_code=400, detail="Estado OAuth inválido o vencido.")
        verificador = str(datos_estado.get("verificador") or "")
        if not code or not verificador:
            raise HTTPException(status_code=400, detail="Falta el código de autorización de Google.")
        try:
            identidad = obtener_proveedor_oauth().intercambiar_codigo(
                code=code, code_verifier=verificador, redirect_uri=url_callback_google(peticion)
            )
        except ErrorAutenticacion as err:
            raise HTTPException(status_code=401, detail=str(err)) from err
        cfg = obtener_configuracion()
        rol_asignado: RolUsuario = (
            "coordinacion" if identidad.correo.lower() in cfg.correos_coordinacion else "supervisor"
        )
        repositorio, _ = obtener_repositorio()
        memoria = obtener_memoria()
        try:
            previo = repositorio.obtener_usuario_por_correo(identidad.correo)
        except RepositorioNoDisponible:
            previo = memoria.obtener_usuario_por_correo(identidad.correo)
        fue_vinculacion = previo is not None and previo.google_sub.startswith("local:")
        try:
            try:
                usuario = repositorio.registrar_o_actualizar_usuario(
                    google_sub=identidad.sub, correo=identidad.correo,
                    nombre=identidad.nombre, rol_predeterminado=rol_asignado,
                )
            except RepositorioNoDisponible:
                usuario = memoria.registrar_o_actualizar_usuario(
                    google_sub=identidad.sub, correo=identidad.correo,
                    nombre=identidad.nombre, rol_predeterminado=rol_asignado,
                )
        except ValueError:
            resp_conf = RedirectResponse(url="/?auth_error=cuenta_conflicto", status_code=302)
            resp_conf.delete_cookie(cookie_oauth_estado, path="/")
            return resp_conf
        if fue_vinculacion:
            registrar_evento_auditoria(
                usuario_id=usuario.identificador, accion="vincular_google",
                recurso_tipo="usuario", recurso_id=usuario.identificador,
                propietario_id=usuario.identificador,
                detalle="Vinculación automática de cuenta local con Google por correo verificado.",
            )
        registrar_evento_auditoria(
            usuario_id=usuario.identificador, accion="inicio_sesion",
            recurso_tipo="usuario", recurso_id=usuario.identificador,
            propietario_id=usuario.identificador,
            detalle=f"Inicio de sesión con Google ({usuario.rol}).",
        )
        respuesta = RedirectResponse(url="/", status_code=302)
        respuesta.delete_cookie(cookie_oauth_estado, path="/")
        emitir_cookie_sesion(respuesta, usuario)
        return respuesta

    @router.post("/api/auth/aceptar-politica")
    def aceptar_politica_datos() -> dict[str, Any]:
        usuario = obtener_usuario_actual()
        if usuario is None:
            raise HTTPException(status_code=401, detail="Debe iniciar sesión para aceptar la política.")
        ahora = datetime.now(timezone.utc)
        cfg = obtener_configuracion()
        repositorio, _ = obtener_repositorio()
        try:
            actualizado = repositorio.registrar_aceptacion_datos(
                usuario.identificador, cfg.version_politica_datos, ahora
            )
        except RepositorioNoDisponible:
            actualizado = obtener_memoria().registrar_aceptacion_datos(
                usuario.identificador, cfg.version_politica_datos, ahora
            )
        if actualizado is None:
            raise HTTPException(status_code=404, detail="Usuario no encontrado.")
        registrar_evento_auditoria(
            usuario_id=usuario.identificador, accion="aceptar_politica_datos",
            recurso_tipo="politica_ley_1581", recurso_id=cfg.version_politica_datos,
            propietario_id=usuario.identificador,
            detalle="Aceptación expresa de tratamiento de datos personales (Ley 1581 de 2012).",
        )
        return {"aceptado": True, "usuario": serializar_usuario(actualizado)}

    @router.post("/api/auth/cerrar")
    def cerrar_sesion() -> JSONResponse:
        respuesta = JSONResponse({"cerrado": True})
        respuesta.delete_cookie(cookie_sesion, path="/")
        respuesta.delete_cookie(cookie_oauth_estado, path="/")
        return respuesta

    return router
