"""Rutas FastAPI para copias de seguridad y restauración de respaldos."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response

from app.servicios.descargas import disposicion
from app.servicios.sincronia import CANDADO_ANALISIS


def crear_router_respaldos(
    *,
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_respaldos: Callable[[], Any],
    obtener_expedientes: Callable[[], Any],
    obtener_configuracion: Callable[[], Any],
    buscar_analisis: Callable[[str], Any],
    sincronizar_respaldos: Callable[..., Any],
) -> APIRouter:
    """Construye el router de copias de seguridad conservando las rutas originales."""
    router = APIRouter()

    @router.get("/api/respaldos")
    def estado_respaldos() -> dict[str, Any]:
        """Devuelve el estado de la copia de seguridad automática y sus instantáneas."""
        return obtener_respaldos().estado()

    @router.post("/api/respaldos/crear")
    def crear_respaldo_ahora() -> dict[str, Any]:
        """Sincroniza de inmediato la copia viva y genera una nueva instantánea ``.zip``."""
        repositorio, _ = obtener_repositorio()
        configuracion = obtener_configuracion()
        try:
            return obtener_respaldos().sincronizar(
                repositorio,
                obtener_expedientes(),
                ruta_plantilla=configuracion.ruta_plantilla,
                ruta_ipc=configuracion.ruta_ipc,
                crear_instantanea_zip=True,
            )
        except Exception as error:
            raise HTTPException(
                status_code=500,
                detail="No se pudo crear la copia de seguridad. Revisa el espacio en disco y el registro del servidor.",
            ) from error

    @router.get("/api/respaldos/exportar")
    def exportar_respaldo_proyecto() -> Response:
        """Descarga un paquete ``.zip`` completo con la base SQLite, archivos, plantilla y SHA-256."""
        repositorio, _ = obtener_repositorio()
        configuracion = obtener_configuracion()
        datos = obtener_respaldos().exportar_zip_proyecto(
            repositorio,
            obtener_expedientes(),
            ruta_plantilla=configuracion.ruta_plantilla,
            ruta_ipc=configuracion.ruta_ipc,
        )
        sello = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        nombre = f"respaldo_supervision_cgao_{sello}.zip"
        return Response(
            content=datos,
            media_type="application/zip",
            headers={"Content-Disposition": disposicion(nombre)},
        )

    @router.get("/api/analisis/{clave}/respaldo.zip")
    def exportar_respaldo_contrato(clave: str) -> Response:
        """Descarga un paquete ``.zip`` autocontenido de un contrato puntual."""
        guardado = buscar_analisis(clave)
        carpeta = guardado.metadatos.get("carpeta", "")
        ruta_carpeta = obtener_expedientes().ruta(carpeta) if carpeta else ""
        datos = obtener_respaldos().exportar_zip_contrato(guardado, ruta_carpeta)
        nombre = f"respaldo_{guardado.numero_proceso or clave}.zip"
        return Response(
            content=datos,
            media_type="application/zip",
            headers={"Content-Disposition": disposicion(nombre)},
        )

    @router.post("/api/respaldos/restaurar")
    async def restaurar_desde_respaldo(archivo: UploadFile) -> dict[str, Any]:
        """Restaura un proyecto completo o un contrato puntual desde un paquete ``.zip``."""
        contenido = await archivo.read()
        if not contenido:
            raise HTTPException(status_code=400, detail="El archivo de respaldo está vacío.")
        repositorio, _ = obtener_repositorio()

        def restaurar() -> dict[str, Any]:
            with CANDADO_ANALISIS:
                return obtener_respaldos().restaurar_zip(
                    contenido, repositorio, obtener_expedientes()
                )

        try:
            resultado = await asyncio.to_thread(restaurar)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
        return {"restaurado": True, **resultado}

    return router
