"""Rutas FastAPI de listado, consulta, documentos adicionales y guardado de análisis."""

from __future__ import annotations

import asyncio
import os
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request, UploadFile

from app.adaptadores.serializacion import a_dict, desde_dict
from app.dominio.bitacora_modificaciones import registrar
from app.dominio.entrega_elementos import conteo_elementos_con_adicion, resumen_entrega
from app.dominio.evidencias_obligaciones import enriquecer_obligaciones
from app.dominio.guias_hallazgos import (
    EstadoGestionHallazgo,
    cargar_gestion_desde_metadatos,
    clave_estable_hallazgo,
    guardar_gestion_en_metadatos,
    validar_registro_gestion,
)
from app.dominio.modificaciones import analizar_viabilidad_modificacion, aplicar_modificacion_a_informe
from app.dominio.modelos import AccionBitacora, EstadoResaltado, InformeSupervision, nombre_modalidad
from app.dominio.reglas.catalogo import evaluar
from app.puertos.repositorio import AnalisisGuardado, ConflictoVersion, RepositorioNoDisponible
from app.servicios.acceso_compartido import indexar_documentos_contrato
from app.servicios.carga_documentos import respuesta_de_carga
from app.servicios.ingesta import ResultadoCarga, clasificar_documentos
from app.servicios.inventario_documentos import eliminar_inventario, resumen_con_inventario
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos
from app.servicios.sincronia import CANDADO_ANALISIS


def _leer(ruta: str) -> bytes:
    with open(ruta, "rb") as archivo:
        return archivo.read()


def extraer_version_esperada(datos: Mapping[str, Any] | None) -> int | None:
    """Lee ``version_esperada`` opcional del cuerpo JSON; devuelve ``None`` si se omite."""
    if not isinstance(datos, Mapping):
        return None
    crudo = datos.get("version_esperada")
    if crudo is None:
        return None
    if isinstance(crudo, bool):
        raise HTTPException(
            status_code=400,
            detail="El campo version_esperada debe ser un número entero positivo.",
        )
    if isinstance(crudo, int):
        if crudo < 1:
            raise HTTPException(
                status_code=400,
                detail="El campo version_esperada debe ser un número entero positivo.",
            )
        return crudo
    texto = str(crudo).strip()
    if not texto:
        return None
    try:
        valor = int(texto)
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail="El campo version_esperada debe ser un número entero positivo.",
        ) from error
    if valor < 1:
        raise HTTPException(
            status_code=400,
            detail="El campo version_esperada debe ser un número entero positivo.",
        )
    return valor


def verificar_version_esperada(
    guardado: AnalisisGuardado, version_esperada: int | None
) -> None:
    """Comprueba la versión antes de mutar el análisis para no alterar el estado en conflicto."""
    if version_esperada is None:
        return
    version_actual = int(guardado.version or 1)
    if version_actual != version_esperada:
        error = ConflictoVersion(guardado.identificador, version_actual, version_esperada)
        raise HTTPException(status_code=409, detail=str(error)) from error


def persistir_con_version(
    persistir: Callable[..., str],
    guardado: AnalisisGuardado,
    version_esperada: int | None = None,
) -> str:
    """Invoca ``persistir`` enviando ``version_esperada`` solo cuando viene definida."""
    if version_esperada is None:
        return persistir(guardado)
    return persistir(guardado, version_esperada=version_esperada)


def crear_router_analisis(
    *,
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_memoria: Callable[[], Any],
    obtener_expedientes: Callable[[], Any],
    obtener_usuario_actual: Callable[[], Any],
    obtener_servicio: Callable[[], Any],
    obtener_configuracion: Callable[[], Any],
    buscar_analisis: Callable[[str], Any],
    documentos_guardados: Callable[[Any, str], tuple[list[dict[str, Any]], list[dict[str, Any]], bool]],
    resumen_desde_lo_guardado: Callable[..., list[dict[str, Any]]],
    filtrar_visuales: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
    resumen_clasificados: Callable[[Any], list[dict[str, Any]]],
    documentos_visuales: Callable[[Any], list[dict[str, Any]]],
    carpetas_conocidas_repositorio: Callable[[Any, Any], set[str]],
    fuentes_de_documentos: Callable[..., Any],
    guardar_inventario: Callable[[str, Any], None],
    conservar_seccion_siete: Callable[[Any, Any], Any],
    consultas_a_texto: Callable[[Any], str],
    expediente_enriquecido_desde_informe: Callable[[Any, Any], Any],
    advertencias_de_la_modificacion: Callable[..., Any],
    contexto_guardado: Callable[..., Any],
    ahora_utc: Callable[[], Any],
    persistir: Callable[[Any], str],
    sincronizar_respaldos: Callable[..., Any],
    toca_instantanea_automatica: Callable[[], bool],
    calcular_cobertura: Callable[[Any, Any, Any], Any],
    fuentes_guardadas: Callable[[Any], Any],
    consultas_guardadas: Callable[[Any], Any],
    respuesta_bitacora: Callable[[Any], dict[str, Any]],
    clasificar_docs: Callable[..., Any] = clasificar_documentos,
) -> APIRouter:
    """Construye el router de histórico y edición de análisis."""
    router = APIRouter()

    def _conteo_adiciones_de(identificador: str) -> int:
        repositorio, _ = obtener_repositorio()
        try:
            guardado = repositorio.obtener(identificador)
        except Exception:
            guardado = None
        if guardado is None:
            return 0
        try:
            return conteo_elementos_con_adicion(guardado.expediente, guardado.informe, guardado.bitacora)
        except Exception:
            return 0

    @router.get("/api/analisis")
    def listar_analisis(limite: int = 500) -> dict[str, Any]:
        repositorio, aviso = obtener_repositorio()
        expedientes = obtener_expedientes()
        limite_seguro = max(1, min(int(limite), 2000))
        usuario = obtener_usuario_actual()
        filtro_usuario = usuario.identificador if usuario is not None and usuario.rol != "coordinacion" else None
        try:
            filas = repositorio.listar(limite=limite_seguro, usuario_id=filtro_usuario)
            total = (
                len(filas) if filtro_usuario is not None
                else (repositorio.contar() if hasattr(repositorio, "contar") else len(filas))
            )
        except RepositorioNoDisponible as error:
            return {
                "analisis": [], "total": 0, "tamano_total_bytes": 0,
                "carpetas_huerfanas": [], "aviso_persistencia": str(error),
            }
        repetidos = Counter(fila.numero_proceso or "" for fila in filas)
        procesos_ambiguos = {p for p, veces in repetidos.items() if p and veces > 1}
        analisis_dict: list[dict[str, Any]] = []
        tamano_contratos = 0
        for fila in filas:
            item = a_dict(fila)
            carpeta = fila.carpeta or ""
            if (fila.numero_proceso or "") in procesos_ambiguos:
                item["elementos_con_adicion"] = _conteo_adiciones_de(fila.identificador)
            disponible = bool(carpeta and expedientes.existe(carpeta))
            tamano = expedientes.tamano_carpeta(carpeta) if disponible else 0
            tamano_contratos += tamano
            item["carpeta_disponible"] = disponible
            item["tamano_bytes"] = tamano
            item["documentos_modificacion"] = (
                [{"nombre": os.path.basename(r)} for r in expedientes.fuentes_modificacion(carpeta)]
                if disponible else []
            )
            analisis_dict.append(item)
        huerfanas: list[dict[str, Any]] = []
        if filtro_usuario is None:
            conocidas = carpetas_conocidas_repositorio(repositorio, filas)
            huerfanas = list(expedientes.carpetas_huerfanas(conocidas))
        return {
            "analisis": analisis_dict, "total": total,
            "tamano_total_bytes": tamano_contratos + sum(int(h["bytes"]) for h in huerfanas),
            "carpetas_huerfanas": huerfanas, "aviso_persistencia": aviso,
        }

    @router.get("/api/analisis/{clave}")
    def obtener_analisis(clave: str) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        carpeta = guardado.metadatos.get("carpeta", "")
        documentos, visuales, pendiente = documentos_guardados(guardado, carpeta)
        return {
            "analisis": guardado.identificador, "carpeta": carpeta,
            "version": int(guardado.version or 1),
            "documentos": documentos, "documentos_visuales": visuales,
            "inventario_pendiente": pendiente, "expediente": a_dict(guardado.expediente),
            "modalidad_legible": nombre_modalidad(guardado.expediente.modalidad),
            "informe": a_dict(guardado.informe),
            "hallazgos": serializar_hallazgos(guardado.hallazgos, guardado.metadatos),
            "sintesis": guardado.sintesis,
            **resumen_hallazgos(guardado.hallazgos, guardado.metadatos),
            "pendientes": list(guardado.informe.pendientes()),
            "cobertura": calcular_cobertura(
                guardado.expediente, guardado.informe, guardado.hallazgos,
                gestion=cargar_gestion_desde_metadatos(guardado.metadatos),
            ),
            "fuentes_sin_respuesta": list(fuentes_guardadas(guardado)),
            "consultas": a_dict(consultas_guardadas(guardado)),
            "verificacion_entrega": a_dict(guardado.verificacion_entrega),
            "resumen_entrega": resumen_entrega(guardado.verificacion_entrega),
            **respuesta_bitacora(guardado),
        }

    @router.get("/api/analisis/{clave}/documentos")
    def documentos_del_analisis(clave: str) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        expedientes = obtener_expedientes()
        carpeta = guardado.metadatos.get("carpeta", "")
        if not carpeta or not expedientes.existe(carpeta):
            respaldo = resumen_desde_lo_guardado(guardado)
            return {"documentos": respaldo, "documentos_visuales": filtrar_visuales(respaldo), "inventario_pendiente": False}
        rutas = expedientes.archivos(carpeta)
        if not rutas:
            eliminar_inventario(expedientes.ruta(carpeta))
            respaldo = resumen_desde_lo_guardado(guardado)
            return {"documentos": respaldo, "documentos_visuales": filtrar_visuales(respaldo), "inventario_pendiente": False}
        documentos = resumen_con_inventario(
            expedientes.ruta(carpeta), rutas, lambda: resumen_clasificados(clasificar_docs(rutas))
        )
        return {"documentos": documentos, "documentos_visuales": filtrar_visuales(documentos), "inventario_pendiente": False}

    @router.post("/api/analisis/{clave}/documentos")
    async def agregar_documentos_contrato(
        clave: str, archivos: list[UploadFile], reanalizar: bool = True
    ) -> dict[str, Any]:
        buscar_analisis(clave)
        pares = [(archivo.filename or "documento", await archivo.read()) for archivo in archivos]
        if not any(contenido for _, contenido in pares):
            raise HTTPException(status_code=400, detail="Los archivos recibidos están vacíos.")
        # Leer y analizar los PDF tarda: en un hilo aparte no detiene las demás peticiones.
        return await asyncio.to_thread(_agregar_y_analizar, clave, pares, reanalizar)

    def _agregar_y_analizar(
        clave: str, pares: list[tuple[str, bytes]], reanalizar: bool
    ) -> dict[str, Any]:
        expedientes = obtener_expedientes()
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            carpeta = guardado.metadatos.get("carpeta", "")
            estrena_carpeta = not carpeta or not expedientes.existe(carpeta)
            if estrena_carpeta:
                carpeta = expedientes.crear()
                guardado.metadatos["carpeta"] = carpeta
            try:
                carga = expedientes.agregar_archivos(carpeta, pares)
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            if not carga.guardados and not carga.ya_cargados:
                raise HTTPException(status_code=400, detail="No se recibieron documentos admitidos o están vacíos.")
            if estrena_carpeta:
                persistir(guardado)
            if not carga.guardados:
                # Todo estaba ya: no hay nada que leer, analizar ni registrar en la bitácora.
                documentos, visuales, pendiente = documentos_guardados(guardado, carpeta)
                return {
                    "analisis": guardado.identificador, "carpeta": carpeta,
                    "documentos": documentos, "documentos_visuales": visuales,
                    "inventario_pendiente": pendiente, **respuesta_de_carga(carga),
                }
            fuentes = fuentes_de_documentos(
                [(os.path.basename(ruta), _leer(ruta)) for ruta in carga.guardados], ahora_utc()
            )
        rutas = expedientes.archivos(carpeta)
        clasificados = clasificar_docs(rutas)
        resultado = (
            obtener_servicio().analizar(clasificados, fecha_analisis=date.today()) if reanalizar else None
        )
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            carpeta = guardado.metadatos.get("carpeta", "") or carpeta
            return _registrar_documentos(guardado, carpeta, fuentes, carga, clasificados, resultado)

    def _registrar_documentos(
        guardado: AnalisisGuardado, carpeta: str, fuentes_documentos: Any,
        carga: ResultadoCarga, clasificados: Any, resultado: Any,
    ) -> dict[str, Any]:
        """Aplica los documentos nuevos al análisis recién leído. Se llama con el candado tomado."""
        expedientes = obtener_expedientes()
        ahora = ahora_utc()
        agregados = carga.guardados
        if resultado is None:
            guardado.bitacora = registrar(
                guardado.bitacora, AccionBitacora.DOCUMENTO_AGREGADO, ahora,
                resumen=f"Se agregaron {len(agregados)} " + ("documento" if len(agregados) == 1 else "documentos") + " al expediente, sin reanalizar.",
                advertencias=guardado.bitacora.advertencias, fuentes=fuentes_documentos,
            )
            aviso = persistir(guardado)
            repositorio_idx, _ = obtener_repositorio()
            indexar_documentos_contrato(
                repositorio_idx,
                guardado.identificador,
                expedientes.archivos(carpeta),
                clasificados=clasificados,
                subido_por=(
                    obtener_usuario_actual().identificador
                    if obtener_usuario_actual() is not None
                    else ""
                ),
            )
            guardar_inventario(carpeta, clasificados)
            return {
                "analisis": guardado.identificador, "carpeta": carpeta, **respuesta_de_carga(carga),
                "documentos": resumen_clasificados(clasificados), "aviso_persistencia": aviso,
                **respuesta_bitacora(guardado),
            }
        numero_proceso = resultado.expediente.numero_proceso or guardado.numero_proceso
        repositorio, aviso = obtener_repositorio()
        if numero_proceso:
            carpeta_nueva = expedientes.organizar_carpeta(carpeta, numero_proceso)
            if carpeta_nueva != carpeta and hasattr(repositorio, "actualizar_carpeta"):
                try:
                    repositorio.actualizar_carpeta(carpeta, carpeta_nueva)
                except RepositorioNoDisponible:
                    pass
            carpeta = carpeta_nueva
        actualizado = AnalisisGuardado(
            identificador=guardado.identificador, numero_proceso=numero_proceso,
            objeto=resultado.expediente.objeto or guardado.objeto,
            creado=guardado.creado, actualizado=datetime.now(timezone.utc),
            expediente=resultado.expediente,
            informe=conservar_seccion_siete(guardado.informe, resultado.informe),
            hallazgos=resultado.hallazgos, sintesis=resultado.sintesis,
            metadatos={
                **guardado.metadatos, "carpeta": carpeta, "estado": "analizado",
                "fuentes_sin_respuesta": "|".join(resultado.fuentes_sin_respuesta),
                "consultas": consultas_a_texto(resultado.consultas),
            },
            bitacora=guardado.bitacora, usuario_id=guardado.usuario_id,
            verificacion_entrega=guardado.verificacion_entrega,
            gestion_pagos=guardado.gestion_pagos,
        )
        detalle = actualizado.informe.detalle_modificacion
        advertencias = guardado.bitacora.advertencias
        cambios: tuple[Any, ...] = ()
        if detalle.activa:
            enriquecido = expediente_enriquecido_desde_informe(actualizado.expediente, actualizado.informe)
            diagnostico = analizar_viabilidad_modificacion(
                enriquecido, actualizado.informe, detalle,
                obtener_configuracion().umbrales().tope_adiciones_porcentaje,
            )
            advertencias = advertencias_de_la_modificacion(
                guardado, enriquecido, actualizado.informe, detalle, diagnostico, ahora
            )
            informe_con_seccion, cambios, _ = aplicar_modificacion_a_informe(
                enriquecido, actualizado.informe, detalle, date.today(), advertencias=advertencias
            )
            actualizado.informe = informe_con_seccion
            actualizado.hallazgos = evaluar(contexto_guardado(actualizado, enriquecido, informe_con_seccion))
        actualizado.bitacora = registrar(
            guardado.bitacora, AccionBitacora.DOCUMENTO_AGREGADO, ahora,
            resumen=f"Se agregaron {len(agregados)} " + ("documento" if len(agregados) == 1 else "documentos") + " al expediente y se reanalizó el contrato.",
            tipo=detalle.tipo, estado_tramite=detalle.estado_tramite, items=detalle.items,
            advertencias=advertencias, fuentes=fuentes_documentos,
            facturas=actualizado.expediente.facturas, cambios=cambios,
        )
        try:
            clave_final = repositorio.guardar(actualizado)
            indexar_documentos_contrato(
                repositorio,
                clave_final,
                expedientes.archivos(carpeta),
                clasificados=clasificados,
                subido_por=(
                    obtener_usuario_actual().identificador
                    if obtener_usuario_actual() is not None
                    else ""
                ),
            )
            sincronizar_respaldos(repositorio, crear_instantanea_zip=toca_instantanea_automatica())
        except RepositorioNoDisponible as error:
            clave_final = obtener_memoria().guardar(actualizado)
            aviso = str(error)
        guardar_inventario(carpeta, clasificados)
        return {
            "analisis": clave_final, "version": int(actualizado.version or 1), "carpeta": carpeta, **respuesta_de_carga(carga),
            "documentos": resumen_clasificados(clasificados),
            "documentos_visuales": documentos_visuales(clasificados),
            "aviso_persistencia": aviso, "asistente_disponible": resultado.asistente_disponible,
            "fuentes_sin_respuesta": list(resultado.fuentes_sin_respuesta),
            "consultas": a_dict(resultado.consultas),
            "referencias": {str(n): a_dict(v) for n, v in resultado.referencias.items()},
            "expediente": a_dict(actualizado.expediente),
            "modalidad_legible": nombre_modalidad(actualizado.expediente.modalidad),
            "informe": a_dict(actualizado.informe),
            "hallazgos": serializar_hallazgos(actualizado.hallazgos, actualizado.metadatos),
            "sintesis": actualizado.sintesis,
            **resumen_hallazgos(actualizado.hallazgos, actualizado.metadatos),
            "pendientes": list(actualizado.informe.pendientes()),
            "cobertura": calcular_cobertura(
                actualizado.expediente, actualizado.informe, actualizado.hallazgos,
                gestion=cargar_gestion_desde_metadatos(actualizado.metadatos),
            ),
            "cambios": a_dict(cambios), **respuesta_bitacora(actualizado),
        }

    @router.put("/api/analisis/{clave}/informe")
    async def guardar_informe(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        informe = desde_dict(InformeSupervision, datos.get("informe") or {})
        if informe is None:
            raise HTTPException(status_code=400, detail="El informe recibido no es interpretable.")
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            return _guardar_informe_recibido(
                buscar_analisis(clave), informe, version_esperada=version_esperada
            )

    def _guardar_informe_recibido(
        guardado: AnalisisGuardado,
        informe: InformeSupervision,
        *,
        version_esperada: int | None = None,
    ) -> dict[str, Any]:
        verificar_version_esperada(guardado, version_esperada)
        expediente_enriquecido = expediente_enriquecido_desde_informe(guardado.expediente, informe)
        previas = {(o.numero, o.texto): o for o in guardado.informe.obligaciones}
        obligaciones_normalizadas = []
        for ob in informe.obligaciones:
            previa = previas.get((ob.numero, ob.texto))
            if (
                previa is not None and ob.resaltado is not EstadoResaltado.NINGUNO
                and (ob.actividad != previa.actividad or ob.evidencia != previa.evidencia)
            ):
                obligaciones_normalizadas.append(replace(ob, resaltado=EstadoResaltado.NINGUNO))
            else:
                obligaciones_normalizadas.append(ob)
        informe.obligaciones = enriquecer_obligaciones(expediente_enriquecido, tuple(obligaciones_normalizadas))
        hallazgos = evaluar(contexto_guardado(guardado, expediente_enriquecido, informe))
        guardado.informe = informe
        guardado.hallazgos = hallazgos
        guardado.metadatos["estado"] = "informe_guardado"
        repositorio, aviso = obtener_repositorio()
        try:
            repositorio.guardar(guardado, version_esperada=version_esperada)
            sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
        except ConflictoVersion as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except RepositorioNoDisponible as error:
            try:
                obtener_memoria().guardar(guardado, version_esperada=version_esperada)
            except ConflictoVersion as conflicto:
                raise HTTPException(status_code=409, detail=str(conflicto)) from conflicto
            aviso = str(error)
        return {
            "analisis": guardado.identificador,
            "version": int(guardado.version or 1),
            "aviso_persistencia": aviso,
            "informe": a_dict(informe),
            "hallazgos": serializar_hallazgos(hallazgos, guardado.metadatos),
            **resumen_hallazgos(hallazgos, guardado.metadatos),
            "pendientes": list(informe.pendientes()),
            "cobertura": calcular_cobertura(
                expediente_enriquecido, informe, hallazgos,
                gestion=cargar_gestion_desde_metadatos(guardado.metadatos),
            ),
        }

    @router.put("/api/analisis/{clave}/hallazgos/{clave_hallazgo}/gestion")
    async def actualizar_gestion_hallazgo(
        clave: str, clave_hallazgo: str, peticion: Request
    ) -> dict[str, Any]:
        """Registra el estado de atención (`pendiente`, `atendido` o `justificado`) de un hallazgo."""
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        estado_raw = str(datos.get("estado") or "").strip().lower()
        try:
            estado_nuevo = EstadoGestionHallazgo(estado_raw)
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail="Estado no válido. Use 'pendiente', 'atendido' o 'justificado'.",
            ) from error
        nota = str(datos.get("nota") or "")
        usuario = obtener_usuario_actual()
        actor = getattr(usuario, "correo", "") or getattr(usuario, "nombre", "") or ""
        try:
            registro = validar_registro_gestion(
                clave_hallazgo,
                estado_nuevo,
                nota,
                actualizado_en=ahora_utc().isoformat(),
                actualizado_por=actor,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            claves_actuales = {clave_estable_hallazgo(h) for h in guardado.hallazgos}
            if registro.clave not in claves_actuales:
                raise HTTPException(status_code=404, detail="No se encontró ese hallazgo en el análisis actual.")
            gestion = cargar_gestion_desde_metadatos(guardado.metadatos)
            if estado_nuevo is EstadoGestionHallazgo.PENDIENTE and not registro.nota:
                gestion.pop(registro.clave, None)
            else:
                gestion[registro.clave] = registro
            guardado.metadatos["gestion_hallazgos"] = guardar_gestion_en_metadatos(gestion)
            from app.dominio.historial_hallazgos import (
                cargar_historial_desde_metadatos,
                guardar_historial_en_metadatos,
                registrar_asiento,
            )
            historial = cargar_historial_desde_metadatos(guardado.metadatos)
            guardado.metadatos["historial_gestion_hallazgos"] = guardar_historial_en_metadatos(
                registrar_asiento(historial, registro)
            )
            guardado.actualizado = datetime.now(timezone.utc)
            repositorio, aviso = obtener_repositorio()
            try:
                repositorio.guardar(guardado, version_esperada=version_esperada)
                sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
            except ConflictoVersion as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            except RepositorioNoDisponible as error:
                try:
                    obtener_memoria().guardar(guardado, version_esperada=version_esperada)
                except ConflictoVersion as conflicto:
                    raise HTTPException(status_code=409, detail=str(conflicto)) from conflicto
                aviso = str(error)
            return {
                "analisis": guardado.identificador,
                "version": int(guardado.version or 1),
                "aviso_persistencia": aviso,
                "clave_estable": registro.clave,
                "hallazgos": serializar_hallazgos(guardado.hallazgos, guardado.metadatos),
                **resumen_hallazgos(guardado.hallazgos, guardado.metadatos),
                "cobertura": calcular_cobertura(
                    guardado.expediente, guardado.informe, guardado.hallazgos,
                    gestion=gestion,
                ),
            }

    return router
