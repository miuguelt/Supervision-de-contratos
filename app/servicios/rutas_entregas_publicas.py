"""Rutas FastAPI públicas para verificación móvil de entregas mediante token."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from app.dominio.entrega_elementos import (
    agregar_evidencia_elemento,
    asegurar_recibida_en_curso,
    eliminar_evidencia_elemento,
    recibida_en_curso,
)
from app.dominio.normalizacion import colapsar_espacios
from app.servicios.entrega import (
    eliminar_archivo_evidencia,
    generar_reporte_html_entrega,
    guardar_archivo_evidencia,
    ruta_archivo_evidencia,
)
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.rutas_entregas_recibidas import (
    aplicar_finalizacion_recibida,
    aplicar_partida_recibida,
    aplicar_verificacion_datos,
)


def crear_router_entregas_publicas(
    *,
    candado_entregas: Any,
    buscar_por_token_entrega: Callable[[str], Any],
    asegurar_entrega_al_dia: Callable[[Any], tuple[Any, str]],
    obtener_expedientes: Callable[[], Any],
    carpeta_del_analisis: Callable[[Any], str],
    persistir: Callable[[Any], str],
    serializar_entrega_publica: Callable[[Any], dict[str, Any]],
    renderizar_pagina: Callable[..., HTMLResponse],
    media_type_archivo: Callable[[str], str],
    cabeceras_archivo_original: dict[str, str],
    ahora_utc: Callable[[], Any],
    version_de_recursos: Callable[[], str],
    obtener_configuracion: Callable[[], Any],
) -> APIRouter:
    """Construye el router público de verificación de entregas."""
    router = APIRouter()

    @router.get("/verificar/{token}", response_class=HTMLResponse)
    def pagina_verificacion_publica(token: str) -> HTMLResponse:
        return renderizar_pagina("verificar_entrega.html", token_entrega=token)

    @router.get("/verificar/{token}/reporte", response_class=HTMLResponse)
    def ver_reporte_entrega_publico(
        token: str,
        recibida_id: str = "",
        incluir_fotos: bool = True,
        columnas: str = "esencial",
        grupo: str = "agrupado",
    ) -> HTMLResponse:
        with candado_entregas:
            guardado, _ = asegurar_entrega_al_dia(buscar_por_token_entrega(token))
        limpio = token.strip()
        try:
            pagina = generar_reporte_html_entrega(
                guardado, recibida_id=recibida_id.strip() or None,
                url_base_evidencias=f"/api/publico/entregas/{quote(limpio)}/evidencias",
                url_base_reporte=f"/verificar/{quote(limpio)}/reporte",
                url_retorno=f"/verificar/{quote(limpio)}", incluir_fotos=incluir_fotos,
                columnas=columnas, grupo=grupo.strip().lower() or "agrupado",
                generado_en=ahora_utc(), huella_recursos=version_de_recursos(),
                commit=obtener_configuracion().commit or "desconocida",
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return HTMLResponse(pagina, headers={"Cache-Control": "no-cache"})

    @router.get("/api/publico/entregas/{token}")
    def obtener_entrega_publica(token: str) -> dict[str, Any]:
        with candado_entregas:
            guardado = buscar_por_token_entrega(token)
            guardado, _ = asegurar_entrega_al_dia(guardado)
            return serializar_entrega_publica(guardado)

    @router.post("/api/publico/entregas/{token}/recibidas")
    async def asegurar_o_actualizar_recibida_publica(token: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        recibido_por = colapsar_espacios(str(datos.get("recibido_por") or ""))
        if not recibido_por:
            raise HTTPException(status_code=400, detail="Escribe tu nombre antes de iniciar o actualizar la recibida.")
        with candado_entregas:
            guardado = buscar_por_token_entrega(token)
            try:
                guardado.verificacion_entrega, _ = asegurar_recibida_en_curso(
                    guardado.verificacion_entrega,
                    recibida_id=f"rec-{uuid.uuid4().hex[:8]}", recibido_por=recibido_por,
                    entregado_por=str(datos.get("entregado_por") or ""),
                    numero_remision=str(datos.get("numero_remision") or ""),
                    observacion=str(datos.get("observacion") or ""),
                    via_publica=True, recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
                    ahora=datetime.now(timezone.utc),
                )
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            persistir(guardado)
            return serializar_entrega_publica(guardado)

    @router.patch("/api/publico/entregas/{token}/recibidas/partida")
    async def registrar_partida_publica(token: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        verificador = colapsar_espacios(str(datos.get("verificado_por") or ""))
        if not verificador:
            raise HTTPException(status_code=400, detail="Escribe tu nombre antes de registrar la entrega.")
        with candado_entregas:
            guardado = buscar_por_token_entrega(token)
            aplicar_partida_recibida(guardado, datos, verificador=verificador, via_publica=True)
            persistir(guardado)
            return serializar_entrega_publica(guardado)

    @router.post("/api/publico/entregas/{token}/recibidas/finalizar")
    async def finalizar_recibida_publica(token: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        recibido_por = colapsar_espacios(str(datos.get("recibido_por") or ""))
        if not recibido_por:
            raise HTTPException(status_code=400, detail="Escribe el nombre de quien recibe antes de finalizar.")
        with candado_entregas:
            guardado = buscar_por_token_entrega(token)
            aplicar_finalizacion_recibida(
                guardado, datos, verificador_defecto=recibido_por,
                expedientes=obtener_expedientes(), carpeta=carpeta_del_analisis(guardado),
            )
            persistir(guardado)
            return serializar_entrega_publica(guardado)

    @router.patch("/api/publico/entregas/{token}/elementos/{elemento_id}/verificar")
    async def verificar_elemento_publico(token: str, elemento_id: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        verificador = colapsar_espacios(str(datos.get("verificado_por") or ""))
        if not verificador:
            raise HTTPException(status_code=400, detail="Escribe tu nombre antes de registrar la verificación.")
        with candado_entregas:
            guardado = buscar_por_token_entrega(token)
            aplicar_verificacion_datos(guardado, elemento_id, datos, verificador=verificador, via_publica=True)
            persistir(guardado)
            return serializar_entrega_publica(guardado)

    @router.post("/api/publico/entregas/{token}/elementos/{elemento_id}/evidencias")
    async def subir_evidencia_publica(
        token: str, elemento_id: str,
        archivos: list[UploadFile] = File(...), nota: str = Form(""), subido_por: str = Form(""),
    ) -> dict[str, Any]:
        autor = colapsar_espacios(subido_por)
        if not autor:
            raise HTTPException(status_code=400, detail="Escribe tu nombre antes de subir una evidencia.")
        if not archivos:
            raise HTTPException(status_code=400, detail="Selecciona al menos una foto o archivo.")
        leidos = [(a.filename or "evidencia.jpg", await a.read(), a.content_type or "") for a in archivos]
        with candado_entregas:
            guardado = buscar_por_token_entrega(token)
            if guardado.verificacion_entrega.cerrada:
                raise HTTPException(status_code=409, detail="La verificación de entrega ya fue cerrada por el supervisor.")
            if not any(e.identificador == elemento_id for e in guardado.verificacion_entrega.elementos):
                raise HTTPException(status_code=404, detail="No existe el elemento indicado.")
            expedientes = obtener_expedientes()
            carpeta = carpeta_del_analisis(guardado)
            ahora = datetime.now(timezone.utc)
            try:
                guardado.verificacion_entrega, activa = asegurar_recibida_en_curso(
                    guardado.verificacion_entrega,
                    recibida_id=f"rec-{uuid.uuid4().hex[:8]}", recibido_por=autor,
                    via_publica=True, recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}", ahora=ahora,
                )
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            for nombre, contenido, mime in leidos:
                try:
                    evidencia = guardar_archivo_evidencia(
                        expedientes, carpeta, elemento_id=elemento_id, nombre_original=nombre,
                        contenido=contenido, tipo_mime=mime, ahora=ahora, verificador=autor,
                        via_publica=True, nota=nota, recibida_id=activa.identificador,
                    )
                    guardado.verificacion_entrega = agregar_evidencia_elemento(
                        guardado.verificacion_entrega, elemento_id, evidencia, ahora=ahora
                    )
                except ValueError as error:
                    raise HTTPException(status_code=400, detail=str(error)) from error
            persistir(guardado)
            return serializar_entrega_publica(guardado)

    @router.delete("/api/publico/entregas/{token}/elementos/{elemento_id}/evidencias/{evidencia_id}")
    def borrar_evidencia_publica(token: str, elemento_id: str, evidencia_id: str) -> dict[str, Any]:
        with candado_entregas:
            guardado = buscar_por_token_entrega(token)
            activa = recibida_en_curso(guardado.verificacion_entrega)
            if activa is None:
                raise HTTPException(status_code=409, detail="Solo se pueden eliminar fotos de una recibida que aún está en curso.")
            try:
                nueva, eliminada = eliminar_evidencia_elemento(
                    guardado.verificacion_entrega, elemento_id, evidencia_id,
                    solo_recibida_id=activa.identificador, ahora=datetime.now(timezone.utc),
                )
            except KeyError as error:
                raise HTTPException(status_code=404, detail=str(error)) from error
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            expedientes = obtener_expedientes()
            carpeta = guardado.metadatos.get("carpeta", "")
            if carpeta and expedientes.existe(carpeta):
                eliminar_archivo_evidencia(expedientes, carpeta, eliminada.archivo)
            guardado.verificacion_entrega = nueva
            persistir(guardado)
            return serializar_entrega_publica(guardado)

    @router.get("/api/publico/entregas/{token}/evidencias/{archivo}")
    async def obtener_archivo_evidencia_publica(token: str, archivo: str, descargar: bool = False) -> FileResponse:
        guardado = buscar_por_token_entrega(token)
        permitidos = {
            ev.archivo for elem in guardado.verificacion_entrega.elementos for ev in elem.evidencias
        }
        for rec in guardado.verificacion_entrega.recibidas:
            if rec.firma_recibe_archivo:
                permitidos.add(rec.firma_recibe_archivo)
            if rec.firma_entrega_archivo:
                permitidos.add(rec.firma_entrega_archivo)
        if archivo not in permitidos:
            raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
        expedientes = obtener_expedientes()
        carpeta = guardado.metadatos.get("carpeta", "")
        if not carpeta or not expedientes.existe(carpeta):
            raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
        try:
            ruta = ruta_archivo_evidencia(expedientes, carpeta, archivo)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if not os.path.isfile(ruta):
            raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
        return FileResponse(
            ruta, media_type=media_type_archivo(ruta), filename=os.path.basename(ruta),
            content_disposition_type="attachment" if descargar else "inline",
            headers=cabeceras_archivo_original,
        )

    return router
