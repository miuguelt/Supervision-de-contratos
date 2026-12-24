"""Rutas FastAPI de carga, consulta SECOP, archivos, vista previa y análisis de expedientes."""

from __future__ import annotations

import asyncio
import os
from datetime import date, datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from app.adaptadores.extractores import renderizar_pagina_imagen
from app.adaptadores.serializacion import a_dict
from app.dominio.modelos import BitacoraModificaciones, VerificacionEntrega, nombre_modalidad
from app.dominio.tramite_pago import GestionPagosContrato
from app.puertos.precios import FuenteNoDisponible
from app.puertos.repositorio import AnalisisGuardado, RepositorioNoDisponible
from app.servicios.acceso_compartido import indexar_documentos_contrato
from app.servicios.carga_documentos import buscar_destino
from app.servicios.ingesta import clasificar_documentos, rutas_admitidas
from app.servicios.sincronia import CANDADO_ANALISIS
from app.servicios.vista_previa import generar_vista_previa


def crear_router_expedientes(
    *,
    obtener_expedientes: Callable[[], Any],
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_memoria: Callable[[], Any],
    obtener_servicio: Callable[[], Any],
    verificar_expediente: Callable[[str], None],
    verificar_acceso_analisis: Callable[[Any], None],
    procesar_carga_expediente: Callable[..., dict[str, Any]],
    procesar_documentos_adicionales: Callable[..., dict[str, Any]],
    fuente_secop_abierto: Callable[[], Any],
    resumen_clasificados: Callable[[Any], list[dict[str, Any]]],
    documentos_visuales: Callable[[Any], list[dict[str, Any]]],
    guardar_inventario: Callable[[str, Any], None],
    registrar_borrador_expediente: Callable[..., str],
    resolver_archivo_expediente: Callable[[str, str], str],
    media_type_archivo: Callable[[str], str],
    cabeceras_archivo_original: dict[str, str],
    tipo_para_vista_previa: Callable[..., tuple[str, str | None]],
    permisos_lectura_pesada: Any,
    conservar_seccion_siete: Callable[[Any, Any], Any],
    consultas_a_texto: Callable[[Any], str],
    sincronizar_respaldos: Callable[..., Any],
    toca_instantanea_automatica: Callable[[], bool],
    usuario_actual_id: Callable[[], str],
    aviso_proceso_duplicado: Callable[[str, str], Any],
    contratos_que_pueden_recibir: Callable[[], list[Any]],
    documentos_guardados: Callable[[Any, str], tuple[list[dict[str, Any]], list[dict[str, Any]], bool]],
    integrar_borrador: Callable[..., tuple[str, str, dict[str, str]] | None],
    calcular_cobertura: Callable[[Any, Any, Any], Any],
    respuesta_bitacora: Callable[[Any], dict[str, Any]],
) -> APIRouter:
    """Construye el router de expedientes y ejecución del análisis."""
    router = APIRouter()

    def _contrato_con_el_ejemplo(rutas_origen: tuple[str, ...]) -> Any:
        """Contrato propio que ya tiene todos los documentos del ejemplo, si existe."""
        filas = [
            fila for fila in contratos_que_pueden_recibir()
            if fila.carpeta and obtener_expedientes().existe(fila.carpeta)
        ]
        clave, completo = buscar_destino(obtener_expedientes(), filas, rutas_origen)
        return obtener_repositorio()[0].obtener(clave) if completo else None

    async def _leer_archivos(archivos: list[UploadFile]) -> list[tuple[str, bytes]]:
        pares = [(archivo.filename or "documento", await archivo.read()) for archivo in archivos]
        if not any(contenido for _, contenido in pares):
            raise HTTPException(status_code=400, detail="Los archivos recibidos están vacíos.")
        return pares

    @router.post("/api/expedientes")
    async def cargar_expediente(archivos: list[UploadFile]) -> dict[str, Any]:
        pares = await _leer_archivos(archivos)
        return await asyncio.to_thread(procesar_carga_expediente, pares)

    @router.post("/api/expedientes/{identificador}/documentos")
    async def agregar_documentos_expediente(identificador: str, archivos: list[UploadFile]) -> dict[str, Any]:
        verificar_expediente(identificador)
        if not obtener_expedientes().existe(identificador):
            raise HTTPException(status_code=404, detail="No existe ese expediente.")
        pares = await _leer_archivos(archivos)
        return await asyncio.to_thread(procesar_documentos_adicionales, identificador, pares)

    @router.post("/api/secop/consultar")
    def consultar_secop(cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
        datos_peticion = cuerpo or {}
        id_contrato = str(datos_peticion.get("id_contrato") or "").strip()
        numero_proceso = str(datos_peticion.get("numero_proceso") or "").strip()
        if not id_contrato and not numero_proceso:
            raise HTTPException(status_code=400, detail="Indica el identificador del contrato o el número del proceso.")
        fuente = fuente_secop_abierto()
        if fuente is None:
            raise HTTPException(status_code=503, detail="La consulta al SECOP II está deshabilitada en la configuración.")
        try:
            argumentos: dict[str, str] = {"id_contrato": id_contrato, "numero_proceso": numero_proceso}
            nit_peticion = str(datos_peticion.get("nit_contratista") or "").strip()
            if nit_peticion:
                argumentos["nit_contratista"] = nit_peticion
            resultado = fuente.consultar(**argumentos)
        except FuenteNoDisponible as error:
            raise HTTPException(status_code=502, detail=str(error)) from error
        return {"secop": a_dict(resultado)}

    @router.post("/api/expedientes/ejemplo")
    def cargar_ejemplo() -> dict[str, Any]:
        origen = os.path.abspath("doc")
        if not os.path.isdir(origen):
            raise HTTPException(status_code=404, detail="No se encontró la carpeta de ejemplo «doc».")
        rutas_origen = rutas_admitidas(origen)
        if not rutas_origen:
            raise HTTPException(status_code=404, detail="La carpeta de ejemplo está vacía.")
        expedientes = obtener_expedientes()
        existente = _contrato_con_el_ejemplo(rutas_origen)
        if existente is not None:
            carpeta_existente = expedientes.resolver_identificador(existente.metadatos["carpeta"])
            documentos, _, pendiente = documentos_guardados(existente, carpeta_existente)
            return {
                "expediente": carpeta_existente, "analisis": existente.identificador,
                "documentos": documentos, "inventario_pendiente": pendiente, "reutilizado": True,
            }
        identificador = expedientes.crear()
        guardados = expedientes.copiar_carpeta(identificador, origen)
        if not guardados:
            expedientes.eliminar(identificador)
            raise HTTPException(status_code=404, detail="La carpeta de ejemplo está vacía.")
        clasificados = clasificar_documentos(guardados)
        guardar_inventario(identificador, clasificados)
        borrador_id = registrar_borrador_expediente(
            identificador, clasificados=clasificados, metadatos_extra={"origen": "ejemplo"}
        )
        return {"expediente": identificador, "analisis": borrador_id, "documentos": resumen_clasificados(clasificados), "reutilizado": False}

    @router.get("/api/expedientes/{identificador}/archivos/{nombre}")
    async def descargar_archivo_expediente(identificador: str, nombre: str, descargar: bool = False) -> FileResponse:
        ruta = resolver_archivo_expediente(identificador, nombre)
        return FileResponse(
            ruta, media_type=media_type_archivo(ruta), filename=os.path.basename(ruta),
            content_disposition_type="attachment" if descargar else "inline", headers=cabeceras_archivo_original,
        )

    @router.get("/api/expedientes/{identificador}/archivos/{nombre}/pagina/{pagina}.png")
    def renderizar_archivo_expediente(identificador: str, nombre: str, pagina: int) -> Response:
        ruta = resolver_archivo_expediente(identificador, nombre)
        try:
            contenido = renderizar_pagina_imagen(ruta, pagina=pagina)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return Response(content=contenido, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})

    @router.get("/api/expedientes/{identificador}/archivos/{nombre}/vista-previa")
    def vista_previa_archivo_expediente(identificador: str, nombre: str, tipo: str = "") -> dict[str, Any]:
        ruta = resolver_archivo_expediente(identificador, nombre)
        tipo_resuelto, codigo_formato = tipo_para_vista_previa(ruta, tipo)
        try:
            with permisos_lectura_pesada:
                return generar_vista_previa(ruta, tipo_documento=tipo_resuelto, codigo_formato=codigo_formato)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.delete("/api/expedientes/{identificador}/archivos/{nombre}")
    def eliminar_archivo_expediente(identificador: str, nombre: str) -> dict[str, Any]:
        verificar_expediente(identificador)
        expedientes = obtener_expedientes()
        if not expedientes.existe(identificador):
            raise HTTPException(status_code=404, detail="No existe ese expediente.")
        if not expedientes.eliminar_archivo(identificador, nombre):
            raise HTTPException(status_code=404, detail="No se encontró ese archivo en el expediente.")
        carpeta_real = expedientes.resolver_identificador(identificador)
        rutas = expedientes.archivos(carpeta_real)
        clasificados = clasificar_documentos(rutas) if rutas else ()
        guardar_inventario(carpeta_real, clasificados)
        registrar_borrador_expediente(carpeta_real, clasificados=clasificados)
        return {"expediente": carpeta_real, "eliminado": True, "documentos": resumen_clasificados(clasificados)}

    def _verificar_dueno(analisis_id: str) -> None:
        """El identificador llega en el cuerpo: puede ser de un contrato que no es suyo."""
        repositorio, _ = obtener_repositorio()
        try:
            destino = repositorio.obtener(analisis_id)
        except RepositorioNoDisponible:
            destino = None
        destino = destino or obtener_memoria().obtener(analisis_id)
        if destino is not None:
            verificar_acceso_analisis(destino)

    @router.post("/api/expedientes/{identificador}/analizar")
    def analizar(identificador: str, cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
        verificar_expediente(identificador)
        expedientes = obtener_expedientes()
        carpeta_actual = expedientes.resolver_identificador(identificador)
        rutas = expedientes.archivos(carpeta_actual)
        if not rutas:
            raise HTTPException(status_code=404, detail="El expediente no tiene documentos.")
        datos_cuerpo = cuerpo or {}
        tipos = datos_cuerpo.get("tipos") or {}
        analisis_id = str(datos_cuerpo.get("analisis_id") or "").strip()
        repositorio, aviso = obtener_repositorio()
        if not analisis_id and hasattr(repositorio, "obtener_por_carpeta"):
            try:
                registrado = repositorio.obtener_por_carpeta(carpeta_actual)
            except RepositorioNoDisponible:
                registrado = None
            analisis_id = registrado.identificador if registrado is not None else ""
        if analisis_id:
            _verificar_dueno(analisis_id)
        clasificados = clasificar_documentos(rutas, tipos)
        resultado = obtener_servicio().analizar(clasificados, fecha_analisis=date.today())
        mensaje = ""
        integrado = integrar_borrador(analisis_id, carpeta_actual, resultado.expediente.numero_proceso, tipos)
        if integrado is not None:
            analisis_id, carpeta_actual, tipos = integrado
            clasificados = clasificar_documentos(expedientes.archivos(carpeta_actual), tipos)
            resultado = obtener_servicio().analizar(clasificados, fecha_analisis=date.today())
            mensaje = (
                f"El proceso {resultado.expediente.numero_proceso} ya estaba en «Mis contratos». "
                "Los documentos se agregaron a ese contrato, sin crear otro."
            )
        memoria = obtener_memoria()
        with CANDADO_ANALISIS:
            previo: AnalisisGuardado | None = None
            if analisis_id:
                try:
                    previo = repositorio.obtener(analisis_id)
                except RepositorioNoDisponible:
                    previo = None
            if previo is None and analisis_id:
                previo = memoria.obtener(analisis_id)
            # Otra petición pudo renombrar la carpeta mientras se analizaba.
            carpeta_actual = expedientes.resolver_identificador(carpeta_actual)
            carpeta_final = carpeta_actual
            if resultado.expediente.numero_proceso:
                carpeta_final = expedientes.organizar_carpeta(carpeta_actual, resultado.expediente.numero_proceso)
                if carpeta_final != carpeta_actual and hasattr(repositorio, "actualizar_carpeta"):
                    try:
                        repositorio.actualizar_carpeta(carpeta_actual, carpeta_final)
                    except RepositorioNoDisponible:
                        pass
            informe_final = resultado.informe
            bitacora_previa = BitacoraModificaciones()
            entrega_previa = VerificacionEntrega()
            pagos_previos = GestionPagosContrato()
            if previo is not None:
                entrega_previa = previo.verificacion_entrega
                pagos_previos = previo.gestion_pagos
                informe_final = conservar_seccion_siete(previo.informe, resultado.informe)
                bitacora_previa = previo.bitacora
            guardado = AnalisisGuardado(
                identificador=analisis_id, numero_proceso=resultado.expediente.numero_proceso,
                objeto=resultado.expediente.objeto, creado=datetime.now(timezone.utc),
                actualizado=datetime.now(timezone.utc), expediente=resultado.expediente,
                informe=informe_final, hallazgos=resultado.hallazgos, sintesis=resultado.sintesis,
                metadatos={
                    "carpeta": carpeta_final, "estado": "analizado",
                    "fuentes_sin_respuesta": "|".join(resultado.fuentes_sin_respuesta),
                    "consultas": consultas_a_texto(resultado.consultas),
                },
                bitacora=bitacora_previa,
                verificacion_entrega=entrega_previa,
                gestion_pagos=pagos_previos,
                usuario_id=previo.usuario_id if previo is not None and previo.usuario_id else usuario_actual_id(),
            )
            try:
                clave = repositorio.guardar(guardado)
                indexar_documentos_contrato(
                    repositorio,
                    clave,
                    expedientes.archivos(carpeta_final),
                    clasificados=clasificados,
                    subido_por=usuario_actual_id(),
                )
                sincronizar_respaldos(repositorio, crear_instantanea_zip=toca_instantanea_automatica())
            except RepositorioNoDisponible as error:
                clave = memoria.guardar(guardado)
                aviso = str(error)
        from app.dominio.guias_hallazgos import cargar_gestion_desde_metadatos
        from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos

        gestion = cargar_gestion_desde_metadatos(guardado.metadatos)
        return {
            "analisis": clave, "carpeta": carpeta_final,
            "version": int(guardado.version or 1),
            "documentos": resumen_clasificados(clasificados),
            "documentos_visuales": documentos_visuales(clasificados),
            "aviso_persistencia": aviso,
            "mensaje": mensaje,
            "aviso_proceso_duplicado": aviso_proceso_duplicado(clave, resultado.expediente.numero_proceso),
            "asistente_disponible": resultado.asistente_disponible,
            "fuentes_sin_respuesta": list(resultado.fuentes_sin_respuesta),
            "consultas": a_dict(resultado.consultas),
            "referencias": {str(n): a_dict(v) for n, v in resultado.referencias.items()},
            "expediente": a_dict(resultado.expediente),
            "modalidad_legible": nombre_modalidad(resultado.expediente.modalidad),
            "informe": a_dict(guardado.informe),
            "hallazgos": serializar_hallazgos(resultado.hallazgos, guardado.metadatos),
            "sintesis": resultado.sintesis,
            **resumen_hallazgos(resultado.hallazgos, guardado.metadatos),
            "pendientes": list(guardado.informe.pendientes()),
            "cobertura": calcular_cobertura(resultado.expediente, guardado.informe, resultado.hallazgos, gestion=gestion),
            **respuesta_bitacora(guardado),
        }

    return router
