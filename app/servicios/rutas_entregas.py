"""Rutas FastAPI privadas de verificación de entrega (elementos, evidencias, QR, acta y reporte)."""

from __future__ import annotations

import os
import secrets
import uuid
from dataclasses import replace as dc_replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response

from app.dominio.entrega_elementos import (
    agregar_elemento_manual,
    agregar_evidencia_elemento,
    asegurar_recibida_en_curso,
    configurar_enlace_publico,
    editar_elemento_manual,
    eliminar_elemento_manual,
    eliminar_evidencia_elemento,
    recibida_en_curso,
)
from app.dominio.normalizacion import a_decimal
from app.servicios.entrega import (
    eliminar_archivo_evidencia,
    generar_acta_entrega_docx,
    generar_qr_svg,
    generar_reporte_html_entrega,
    generar_zip_evidencias,
    guardar_archivo_evidencia,
    ruta_archivo_evidencia,
)
from app.servicios.descargas import disposicion
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    persistir_con_version,
    verificar_version_esperada,
)
from app.servicios.rutas_entregas_recibidas import aplicar_verificacion_datos


def crear_router_entregas(
    *,
    candado_entregas: Any,
    buscar_analisis: Callable[[str], Any],
    asegurar_entrega_al_dia: Callable[[Any], tuple[Any, str]],
    sincronizar_entrega_de: Callable[[Any], Any],
    obtener_expedientes: Callable[[], Any],
    carpeta_del_analisis: Callable[[Any], str],
    nombre_supervisor_defecto: Callable[[Any], str],
    usuario_actual_id: Callable[[], str],
    registrar_evento_auditoria: Callable[..., None],
    persistir: Callable[[Any], str],
    serializar_entrega_privada: Callable[[Any, Request, str], dict[str, Any]],
    media_type_archivo: Callable[[str], str],
    cabeceras_archivo_original: dict[str, str],
    base_url_publica: Callable[[Request], str],
    ahora_utc: Callable[[], Any],
    version_de_recursos: Callable[[], str],
    obtener_configuracion: Callable[[], Any],
) -> APIRouter:
    """Construye el router privado de verificación de entregas."""
    router = APIRouter()

    @router.get("/api/analisis/{clave}/entrega")
    def obtener_entrega(clave: str, peticion: Request) -> dict[str, Any]:
        with candado_entregas:
            guardado = buscar_analisis(clave)
            guardado, aviso = asegurar_entrega_al_dia(guardado)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.post("/api/analisis/{clave}/entrega/sincronizar")
    async def sincronizar_entrega(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion, admite_vacio=True)
        version_esperada = extraer_version_esperada(datos)
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            guardado.verificacion_entrega = sincronizar_entrega_de(guardado)
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.post("/api/analisis/{clave}/entrega/elementos")
    async def crear_elemento_entrega(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        cantidad_raw = datos.get("cantidad_contratada")
        cantidad = a_decimal(cantidad_raw) if cantidad_raw not in (None, "") else Decimal(1)
        if cantidad is None:
            raise HTTPException(status_code=400, detail="La cantidad contratada no es válida.")
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            if guardado.verificacion_entrega.cerrada:
                raise HTTPException(status_code=409, detail="La verificación de entrega ya está cerrada y no admite nuevos elementos.")
            try:
                guardado.verificacion_entrega = agregar_elemento_manual(
                    guardado.verificacion_entrega,
                    identificador=f"m-{uuid.uuid4().hex[:8]}",
                    descripcion=str(datos.get("descripcion") or ""),
                    unidad=str(datos.get("unidad") or ""),
                    cantidad_contratada=cantidad,
                    ahora=datetime.now(timezone.utc),
                )
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.put("/api/analisis/{clave}/entrega/elementos/{elemento_id}")
    async def actualizar_elemento_entrega(clave: str, elemento_id: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        descripcion = str(datos.get("descripcion") or "")
        unidad = str(datos.get("unidad") or "")
        cantidad_raw = datos.get("cantidad_contratada")
        cantidad = a_decimal(cantidad_raw) if cantidad_raw not in (None, "") else Decimal(1)
        if cantidad is None:
            raise HTTPException(status_code=400, detail="La cantidad contratada no es válida.")
        clasif: str | None = None
        if "clasificacion_bien" in datos:
            clasif = str(datos.get("clasificacion_bien") or "consumo").strip().lower()
            if clasif not in ("consumo", "devolutivo"):
                raise HTTPException(status_code=400, detail="La clasificación del bien debe ser 'consumo' o 'devolutivo'.")
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            if guardado.verificacion_entrega.cerrada:
                raise HTTPException(status_code=409, detail="La verificación de entrega ya está cerrada.")
            ahora = datetime.now(timezone.utc)
            if clasif is not None and not descripcion.strip():
                actuales = list(guardado.verificacion_entrega.elementos)
                encontrado = False
                for idx, elem in enumerate(actuales):
                    if elem.identificador == elemento_id:
                        actuales[idx] = dc_replace(elem, clasificacion_bien=clasif)
                        encontrado = True
                        break
                if not encontrado:
                    raise HTTPException(status_code=404, detail="No existe el elemento indicado.")
                guardado.verificacion_entrega = dc_replace(
                    guardado.verificacion_entrega, elementos=tuple(actuales), actualizado_en=ahora
                )
            else:
                try:
                    guardado.verificacion_entrega = editar_elemento_manual(
                        guardado.verificacion_entrega, elemento_id,
                        descripcion=descripcion, unidad=unidad, cantidad_contratada=cantidad, ahora=ahora,
                    )
                except KeyError as error:
                    raise HTTPException(status_code=404, detail=str(error)) from error
                except ValueError as error:
                    raise HTTPException(status_code=400, detail=str(error)) from error
                if clasif is not None:
                    guardado.verificacion_entrega = dc_replace(
                        guardado.verificacion_entrega,
                        elementos=tuple(
                            dc_replace(e, clasificacion_bien=clasif) if e.identificador == elemento_id else e
                            for e in guardado.verificacion_entrega.elementos
                        ),
                    )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.delete("/api/analisis/{clave}/entrega/elementos/{elemento_id}")
    def borrar_elemento_entrega(
        clave: str, elemento_id: str, peticion: Request, version_esperada: int | None = None
    ) -> dict[str, Any]:
        ver = (
            extraer_version_esperada({"version_esperada": version_esperada})
            if version_esperada is not None
            else None
        )
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, ver)
            if guardado.verificacion_entrega.cerrada:
                raise HTTPException(status_code=409, detail="La verificación de entrega ya está cerrada.")
            try:
                nueva, retirado = eliminar_elemento_manual(
                    guardado.verificacion_entrega, elemento_id, ahora=datetime.now(timezone.utc)
                )
            except KeyError as error:
                raise HTTPException(status_code=404, detail=str(error)) from error
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            expedientes = obtener_expedientes()
            carpeta = guardado.metadatos.get("carpeta", "")
            if carpeta and expedientes.existe(carpeta):
                for ev in retirado.evidencias:
                    eliminar_archivo_evidencia(expedientes, carpeta, ev.archivo)
            guardado.verificacion_entrega = nueva
            aviso = persistir_con_version(persistir, guardado, ver)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.patch("/api/analisis/{clave}/entrega/elementos/{elemento_id}/verificar")
    async def verificar_elemento_supervisor(clave: str, elemento_id: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            verificador = str(datos.get("verificado_por") or "").strip() or nombre_supervisor_defecto(guardado)
            aplicar_verificacion_datos(guardado, elemento_id, datos, verificador=verificador, via_publica=False)
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.post("/api/analisis/{clave}/entrega/elementos/{elemento_id}/evidencias")
    async def subir_evidencias_supervisor(
        clave: str, elemento_id: str, peticion: Request,
        archivos: list[UploadFile] = File(...), nota: str = Form(""),
        subido_por: str = Form(""), recibida_id: str = Form(""), asociar_recibida: str = Form("1"),
    ) -> dict[str, Any]:
        if not archivos:
            raise HTTPException(status_code=400, detail="Selecciona al menos una foto o archivo.")
        leidos = [(a.filename or "evidencia.jpg", await a.read(), a.content_type or "") for a in archivos]
        with candado_entregas:
            guardado = buscar_analisis(clave)
            if guardado.verificacion_entrega.cerrada:
                raise HTTPException(status_code=409, detail="La verificación de entrega ya está cerrada y no admite más evidencias.")
            if not any(e.identificador == elemento_id for e in guardado.verificacion_entrega.elementos):
                raise HTTPException(status_code=404, detail="No existe el elemento indicado.")
            expedientes = obtener_expedientes()
            carpeta = carpeta_del_analisis(guardado)
            ahora = datetime.now(timezone.utc)
            autor = subido_por.strip() or nombre_supervisor_defecto(guardado)
            rec_objetivo = recibida_id.strip()
            if not rec_objetivo:
                activa = recibida_en_curso(guardado.verificacion_entrega)
                if activa is not None:
                    rec_objetivo = activa.identificador
                elif asociar_recibida.strip().lower() not in {"0", "false", "no"}:
                    try:
                        guardado.verificacion_entrega, activa = asegurar_recibida_en_curso(
                            guardado.verificacion_entrega,
                            recibida_id=f"rec-{uuid.uuid4().hex[:8]}", recibido_por=autor,
                            via_publica=False, recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}", ahora=ahora,
                        )
                        rec_objetivo = activa.identificador
                    except ValueError as error:
                        raise HTTPException(status_code=409, detail=str(error)) from error
            for nombre, contenido, mime in leidos:
                try:
                    evidencia = guardar_archivo_evidencia(
                        expedientes, carpeta, elemento_id=elemento_id, nombre_original=nombre,
                        contenido=contenido, tipo_mime=mime, ahora=ahora, verificador=autor,
                        via_publica=False, nota=nota, recibida_id=rec_objetivo,
                    )
                    guardado.verificacion_entrega = agregar_evidencia_elemento(
                        guardado.verificacion_entrega, elemento_id, evidencia, ahora=ahora
                    )
                except ValueError as error:
                    raise HTTPException(status_code=400, detail=str(error)) from error
            aviso = persistir(guardado)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.delete("/api/analisis/{clave}/entrega/elementos/{elemento_id}/evidencias/{evidencia_id}")
    def borrar_evidencia_supervisor(
        clave: str,
        elemento_id: str,
        evidencia_id: str,
        peticion: Request,
        version_esperada: int | None = None,
    ) -> dict[str, Any]:
        ver = (
            extraer_version_esperada({"version_esperada": version_esperada})
            if version_esperada is not None
            else None
        )
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, ver)
            try:
                nueva, eliminada = eliminar_evidencia_elemento(
                    guardado.verificacion_entrega, elemento_id, evidencia_id, ahora=datetime.now(timezone.utc)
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
            aviso = persistir_con_version(persistir, guardado, ver)
            registrar_evento_auditoria(
                usuario_id=usuario_actual_id(), accion="eliminar_evidencia_entrega",
                recurso_tipo="entrega", recurso_id=guardado.identificador, propietario_id=guardado.usuario_id,
                detalle=f"Evidencia {eliminada.archivo} eliminada del elemento {elemento_id}.",
            )
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.get("/api/analisis/{clave}/entrega/evidencias/{archivo}")
    async def obtener_archivo_evidencia_supervisor(clave: str, archivo: str, descargar: bool = False) -> FileResponse:
        guardado = buscar_analisis(clave)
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

    @router.post("/api/analisis/{clave}/entrega/enlace")
    async def gestionar_enlace_entrega(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        activo = datos.get("activo")
        regenerar = bool(datos.get("regenerar"))
        cerrada = datos.get("cerrada")
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            actual = guardado.verificacion_entrega
            token = secrets.token_urlsafe(24) if (regenerar or (activo is True and not actual.token_publico)) else actual.token_publico
            try:
                guardado.verificacion_entrega = configurar_enlace_publico(
                    actual, activo=bool(activo) if activo is not None else None, token=token,
                    cerrada=bool(cerrada) if cerrada is not None else None,
                    responsable=nombre_supervisor_defecto(guardado), ahora=datetime.now(timezone.utc),
                )
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            registrar_evento_auditoria(
                usuario_id=usuario_actual_id(), accion="configurar_enlace_entrega",
                recurso_tipo="entrega", recurso_id=guardado.identificador, propietario_id=guardado.usuario_id,
                detalle=f"activo={guardado.verificacion_entrega.enlace_publico_activo}, cerrada={guardado.verificacion_entrega.cerrada}, regenerar={regenerar}",
            )
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.get("/api/analisis/{clave}/entrega/qr.svg")
    def obtener_qr_entrega(clave: str, peticion: Request) -> Response:
        guardado = buscar_analisis(clave)
        token = guardado.verificacion_entrega.token_publico.strip()
        if not guardado.verificacion_entrega.enlace_publico_activo or not token:
            raise HTTPException(status_code=404, detail="Activa primero el enlace público para generar el código QR.")
        svg = generar_qr_svg(f"{base_url_publica(peticion)}/verificar/{token}")
        return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @router.get("/api/analisis/{clave}/entrega/evidencias.zip")
    def descargar_zip_entrega(clave: str) -> Response:
        guardado = buscar_analisis(clave)
        contenido = generar_zip_evidencias(guardado, obtener_expedientes(), carpeta_del_analisis(guardado))
        nombre_base = guardado.numero_proceso or guardado.identificador
        return Response(
            content=contenido, media_type="application/zip",
            headers={"Content-Disposition": disposicion(f"evidencias_{nombre_base}.zip")},
        )

    @router.get("/api/analisis/{clave}/entrega/acta.docx")
    def descargar_acta_entrega_docx(
        clave: str,
        recibida_id: str = "",
        incluir_fotos: bool = True,
        grupo: str = "agrupado",
    ) -> Response:
        guardado = buscar_analisis(clave)
        grupo_limpio = grupo.strip().lower()
        try:
            contenido = generar_acta_entrega_docx(
                guardado, obtener_expedientes(), carpeta_del_analisis(guardado),
                recibida_id=recibida_id.strip() or None, incluir_fotos=incluir_fotos,
                grupo=grupo_limpio or "agrupado", generado_en=ahora_utc(),
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        nombre_base = guardado.numero_proceso or guardado.identificador
        sufijo_rec = f"_{recibida_id.strip()}" if recibida_id.strip() else ""
        sufijo_grupo = (
            f"_{grupo_limpio}"
            if grupo_limpio in {"por_entregar", "entregados", "todos"}
            else ""
        )
        return Response(
            content=contenido,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": disposicion(f"acta_entrega_{nombre_base}{sufijo_rec}{sufijo_grupo}.docx")},
        )

    @router.get("/api/analisis/{clave}/entrega/reporte", response_class=HTMLResponse)
    def ver_reporte_entrega_supervisor(
        clave: str,
        recibida_id: str = "",
        incluir_fotos: bool = True,
        columnas: str = "esencial",
        grupo: str = "agrupado",
    ) -> HTMLResponse:
        with candado_entregas:
            guardado, _ = asegurar_entrega_al_dia(buscar_analisis(clave))
        try:
            pagina = generar_reporte_html_entrega(
                guardado, recibida_id=recibida_id.strip() or None,
                url_base_evidencias=f"/api/analisis/{quote(guardado.identificador)}/entrega/evidencias",
                url_base_reporte=f"/api/analisis/{quote(guardado.identificador)}/entrega/reporte",
                url_retorno="/#/entrega", incluir_fotos=incluir_fotos, columnas=columnas,
                grupo=grupo.strip().lower() or "agrupado",
                generado_en=ahora_utc(), huella_recursos=version_de_recursos(),
                commit=obtener_configuracion().commit or "desconocida",
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return HTMLResponse(pagina, headers={"Cache-Control": "no-cache"})

    return router
