"""Rutas FastAPI para preflight SHA-256, colaboradores y bandeja de solicitudes de acceso."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from app.servicios.acceso_compartido import evaluar_preflight_archivos
from app.servicios.peticiones import leer_cuerpo_json


def crear_router_colaboracion(
    *,
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_usuario_actual: Callable[[], Any],
    buscar_analisis: Callable[[str], Any],
    verificar_propietario_o_coordinacion: Callable[[Any], None],
    registrar_auditoria: Callable[..., None],
) -> APIRouter:
    """Construye el router de contratos compartidos y solicitudes de acceso."""
    router = APIRouter()

    @router.post("/api/expedientes/preflight")
    async def preflight_expediente(peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        archivos = datos.get("archivos") or []
        if not isinstance(archivos, list):
            raise HTTPException(status_code=400, detail="La lista de archivos no es válida.")
        numero_proceso = str(datos.get("numero_proceso") or "").strip()
        usuario = obtener_usuario_actual()
        usuario_id = usuario.identificador if usuario is not None else ""
        es_coord = bool(usuario is not None and usuario.rol == "coordinacion")
        repositorio, _ = obtener_repositorio()
        return evaluar_preflight_archivos(
            repositorio=repositorio,
            archivos=archivos,
            numero_proceso=numero_proceso,
            usuario_id=usuario_id,
            registrar_auditoria=registrar_auditoria,
            es_coordinacion=es_coord,
        )

    @router.get("/api/solicitudes-acceso")
    def listar_solicitudes(solo_pendientes: bool = True) -> dict[str, Any]:
        usuario = obtener_usuario_actual()
        if usuario is None:
            return {"solicitudes": []}
        repositorio, _ = obtener_repositorio()
        if not hasattr(repositorio, "listar_solicitudes_acceso"):
            return {"solicitudes": []}
        filas = repositorio.listar_solicitudes_acceso(
            usuario.identificador,
            es_coordinacion=(usuario.rol == "coordinacion"),
            solo_pendientes=solo_pendientes,
        )
        return {
            "solicitudes": [
                {
                    "identificador": s.identificador,
                    "analisis_id": s.analisis_id,
                    "numero_proceso": s.numero_proceso,
                    "solicitante_id": s.solicitante_id,
                    "solicitante_correo": s.solicitante_correo,
                    "solicitante_nombre": s.solicitante_nombre,
                    "estado": s.estado,
                    "evidencia_resumen": s.evidencia_resumen,
                    "documentos_coincidentes": s.documentos_coincidentes,
                    "creado": s.creado.isoformat(),
                    "revisado_por": s.revisado_por,
                    "revisado_en": s.revisado_en.isoformat() if s.revisado_en else None,
                }
                for s in filas
            ]
        }

    @router.post("/api/solicitudes-acceso/{solicitud_id}/resolver")
    async def resolver_solicitud(solicitud_id: str, peticion: Request) -> dict[str, Any]:
        usuario = obtener_usuario_actual()
        if usuario is None:
            raise HTTPException(status_code=401, detail="Debes iniciar sesión para resolver solicitudes.")
        datos = await leer_cuerpo_json(peticion)
        estado = str(datos.get("estado") or "").strip().lower()
        if estado not in {"aprobada", "rechazada"}:
            raise HTTPException(status_code=400, detail="Estado no válido. Use 'aprobada' o 'rechazada'.")
        repositorio, _ = obtener_repositorio()
        solicitudes = repositorio.listar_solicitudes_acceso(
            usuario.identificador,
            es_coordinacion=(usuario.rol == "coordinacion"),
            solo_pendientes=True,
        )
        objetivo = next((s for s in solicitudes if s.identificador == solicitud_id), None)
        if objetivo is None:
            raise HTTPException(status_code=404, detail="No se encontró esa solicitud pendiente.")
        guardado = buscar_analisis(objetivo.analisis_id)
        verificar_propietario_o_coordinacion(guardado)
        resuelta = repositorio.resolver_solicitud_acceso(
            solicitud_id, estado, usuario.identificador
        )
        if resuelta is None:
            raise HTTPException(status_code=409, detail="La solicitud ya fue resuelta.")
        registrar_auditoria(
            usuario_id=usuario.identificador,
            accion=f"solicitud_acceso_{estado}",
            recurso_tipo="solicitud_acceso",
            recurso_id=solicitud_id,
            propietario_id=guardado.usuario_id,
            detalle=f"Solicitud de {resuelta.solicitante_id} {estado} para {guardado.numero_proceso or guardado.identificador}.",
        )
        return {
            "identificador": resuelta.identificador,
            "analisis_id": resuelta.analisis_id,
            "estado": resuelta.estado,
            "revisado_por": resuelta.revisado_por,
        }

    @router.get("/api/analisis/{clave}/colaboradores")
    def listar_colaboradores(clave: str) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        repositorio, _ = obtener_repositorio()
        colabs = (
            repositorio.listar_colaboradores(guardado.identificador)
            if hasattr(repositorio, "listar_colaboradores")
            else ()
        )
        return {
            "propietario_id": guardado.usuario_id,
            "colaboradores": [
                {
                    "usuario_id": c.usuario_id,
                    "correo": c.correo,
                    "nombre": c.nombre,
                    "rol": c.rol,
                    "origen_vinculo": c.origen_vinculo,
                    "creado": c.creado.isoformat(),
                }
                for c in colabs
            ],
        }

    @router.delete("/api/analisis/{clave}/colaboradores/{colaborador_id}")
    def retirar_colaborador(clave: str, colaborador_id: str) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        verificar_propietario_o_coordinacion(guardado)
        repositorio, _ = obtener_repositorio()
        retirado = (
            repositorio.retirar_colaborador(guardado.identificador, colaborador_id)
            if hasattr(repositorio, "retirar_colaborador")
            else False
        )
        if not retirado:
            raise HTTPException(status_code=404, detail="No se encontró ese colaborador en el contrato.")
        usuario = obtener_usuario_actual()
        registrar_auditoria(
            usuario_id=usuario.identificador if usuario else "sistema",
            accion="retirar_colaborador",
            recurso_tipo="analisis",
            recurso_id=guardado.identificador,
            propietario_id=guardado.usuario_id,
            detalle=f"Se retiró al colaborador {colaborador_id}.",
        )
        return {"eliminado": True, "usuario_id": colaborador_id}

    return router
