"""Rutas FastAPI de modificación contractual (parseo, Excel, tope 50 %, aplicar y trámite)."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import date
from typing import Any, Callable

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from app.adaptadores.extractores import (
    extraer_hojas_excel_solicitud,
    generar_excel_items_modificacion,
)
from app.adaptadores.serializacion import a_dict, desde_dict
from app.dominio.bitacora_modificaciones import (
    acumular_modificacion_en_expediente,
    buscar_advertencia,
    marcar_advertencia,
    registrar,
)
from app.dominio.modificaciones import (
    CATALOGO_MODIFICACIONES,
    analizar_viabilidad_modificacion,
    aplicar_modificacion_a_informe,
    completar_detalle_minimo,
    parsear_solicitud_filas,
    parsear_solicitud_items_csv,
    sugerir_ajuste_tope_50,
)
from app.dominio.modelos import AccionBitacora, DetalleJustificacionModificacion, EstadoAdvertencia
from app.dominio.normalizacion import a_fecha
from app.dominio.reglas.catalogo import evaluar, resumen, resumen_por_perspectiva
from app.dominio.tramite_modificacion import preparar_tramite
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    persistir_con_version,
    verificar_version_esperada,
)


def crear_router_modificaciones(
    *,
    buscar_analisis: Callable[[str], Any],
    obtener_configuracion: Callable[[], Any],
    diagnostico_items_modificacion: Callable[..., tuple[dict[str, Any], Any]],
    registrar_items_cargados: Callable[..., dict[str, Any]],
    expediente_enriquecido_desde_informe: Callable[[Any, Any], Any],
    advertencias_de_la_modificacion: Callable[..., Any],
    contexto_guardado: Callable[..., Any],
    ahora_utc: Callable[[], Any],
    candado_entregas: Any,
    sincronizar_entrega_de: Callable[[Any], Any],
    persistir: Callable[[Any], str],
    calcular_cobertura: Callable[[Any, Any, Any], Any],
    respuesta_bitacora: Callable[[Any], dict[str, Any]],
) -> APIRouter:
    """Construye el router de operaciones de modificación contractual."""
    router = APIRouter()

    @router.post("/api/modificaciones/parsear")
    async def parsear_solicitudes_modificacion(peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        solicitudes_crudas = datos.get("solicitudes") or []
        if not solicitudes_crudas and datos.get("texto"):
            solicitudes_crudas = [{"origen": datos.get("origen") or "Solicitud", "texto": datos["texto"]}]
        if not isinstance(solicitudes_crudas, list) or not solicitudes_crudas:
            raise HTTPException(status_code=400, detail="Envía al menos una solicitud tabular para interpretar.")
        parseadas: list[tuple[str, tuple]] = []
        advertencias_parseo: list[str] = []
        avisos: list[tuple[str, str]] = []
        archivos: list[tuple[str, bytes, int]] = []
        for entrada in solicitudes_crudas:
            if not isinstance(entrada, dict):
                continue
            origen = str(entrada.get("origen") or "Solicitud").strip() or "Solicitud"
            texto = str(entrada.get("texto") or "")
            resultado = parsear_solicitud_items_csv(texto, origen=origen)
            for adv in resultado.advertencias:
                advertencias_parseo.append(f"{origen}: {adv}")
                avisos.append((origen, adv))
            if resultado.items:
                parseadas.append((origen, resultado.items))
            if texto.strip():
                archivos.append((f"{origen}.csv", texto.encode("utf-8"), len(resultado.items)))
        tipo = str(datos.get("tipo") or "adicion_valor")
        clave = str(datos.get("analisis_id") or "").strip()
        resumen_mod, consolidados = diagnostico_items_modificacion(tuple(parseadas), tipo, clave)
        memoria = registrar_items_cargados(clave, consolidados, tipo, archivos, avisos) if clave else {}
        return {**resumen_mod, **memoria, "advertencias_parseo": advertencias_parseo}

    @router.post("/api/modificaciones/extraer-excel")
    async def extraer_excel_modificacion(
        archivos: list[UploadFile],
        analisis_id: str = Form(""),
        tipo: str = Form("adicion_valor"),
    ) -> dict[str, Any]:
        if not archivos:
            raise HTTPException(status_code=400, detail="Adjunta al menos un archivo Excel (.xlsx) o CSV para extraer.")
        parseadas: list[tuple[str, tuple]] = []
        advertencias_parseo: list[str] = []
        hojas_procesadas: list[str] = []
        archivos_procesados: list[dict[str, Any]] = []
        avisos: list[tuple[str, str]] = []
        contenidos: list[tuple[str, bytes, int]] = []
        for archivo in archivos:
            nombre = archivo.filename or "solicitud.xlsx"
            resumen_archivo: dict[str, Any] = {"nombre": nombre, "hojas": [], "materiales": 0, "advertencias": []}
            contenido = await archivo.read()
            if not contenido:
                adv = f"{nombre}: el archivo está vacío."
                advertencias_parseo.append(adv)
                resumen_archivo["advertencias"].append(adv)
                archivos_procesados.append(resumen_archivo)
                continue
            ext = os.path.splitext(nombre)[1].lower()
            if ext in (".xlsx", ".xlsm", ".xls"):
                hojas, errores_excel = extraer_hojas_excel_solicitud(contenido, nombre)
                advertencias_parseo.extend(errores_excel)
                resumen_archivo["advertencias"].extend(errores_excel)
                avisos.extend((nombre, error) for error in errores_excel)
                for origen_hoja, filas in hojas:
                    resultado = parsear_solicitud_filas(filas, origen=origen_hoja)
                    if resultado.items:
                        parseadas.append((origen_hoja, resultado.items))
                        hojas_procesadas.append(origen_hoja)
                        resumen_archivo["hojas"].append({"nombre": origen_hoja, "materiales": len(resultado.items)})
                        resumen_archivo["materiales"] += len(resultado.items)
                    else:
                        for adv in resultado.advertencias:
                            msg = f"{origen_hoja}: {adv}"
                            advertencias_parseo.append(msg)
                            resumen_archivo["advertencias"].append(msg)
                            avisos.append((origen_hoja, adv))
            elif ext in (".csv", ".tsv", ".txt"):
                try:
                    texto = contenido.decode("utf-8-sig")
                except UnicodeDecodeError:
                    texto = contenido.decode("latin-1", errors="replace")
                origen_csv = os.path.splitext(os.path.basename(nombre))[0] or "Solicitud"
                resultado = parsear_solicitud_items_csv(texto, origen=origen_csv)
                if resultado.items:
                    parseadas.append((origen_csv, resultado.items))
                    hojas_procesadas.append(origen_csv)
                    resumen_archivo["hojas"].append({"nombre": origen_csv, "materiales": len(resultado.items)})
                    resumen_archivo["materiales"] += len(resultado.items)
                else:
                    for adv in resultado.advertencias:
                        msg = f"{origen_csv}: {adv}"
                        advertencias_parseo.append(msg)
                        resumen_archivo["advertencias"].append(msg)
                        avisos.append((origen_csv, adv))
            else:
                msg = f"{nombre}: formato no admitido. Usa .xlsx, .xlsm, .csv, .tsv o .txt."
                advertencias_parseo.append(msg)
                resumen_archivo["advertencias"].append(msg)
                avisos.append((nombre, msg))
            archivos_procesados.append(resumen_archivo)
            contenidos.append((nombre, contenido, int(resumen_archivo["materiales"])))
        clave = analisis_id.strip()
        resumen_mod, consolidados = diagnostico_items_modificacion(tuple(parseadas), tipo, clave)
        memoria = registrar_items_cargados(clave, consolidados, tipo, contenidos, avisos) if clave else {}
        return {
            **resumen_mod, **memoria, "hojas_procesadas": hojas_procesadas,
            "advertencias_parseo": advertencias_parseo, "archivos_procesados": archivos_procesados,
        }

    @router.post("/api/modificaciones/exportar-excel")
    async def exportar_excel_modificacion(peticion: Request) -> Response:
        datos = await leer_cuerpo_json(peticion)
        detalle = desde_dict(DetalleJustificacionModificacion, {"items": datos.get("items") or []})
        if detalle is None or not detalle.items:
            raise HTTPException(status_code=400, detail="No hay materiales para exportar a Excel.")
        contenido = generar_excel_items_modificacion(detalle.items)
        return Response(
            content=contenido,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="Materiales_modificacion.xlsx"'},
        )

    @router.post("/api/analisis/{clave}/modificacion/sugerir-tope")
    async def sugerir_ajuste_tope_modificacion(clave: str, peticion: Request) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        datos = await leer_cuerpo_json(peticion)
        detalle = desde_dict(DetalleJustificacionModificacion, datos.get("detalle") or {})
        if detalle is None:
            raise HTTPException(status_code=400, detail="El detalle de modificación no es interpretable.")
        tope_pct = obtener_configuracion().umbrales().tope_adiciones_porcentaje
        diag_inicial = analizar_viabilidad_modificacion(guardado.expediente, guardado.informe, detalle, tope_pct)
        tope = diag_inicial.tope_50_valor
        if tope is None:
            raise HTTPException(status_code=400, detail="No se conoce el valor inicial del contrato para calcular el tope del 50 %.")
        disponible = max(tope - diag_inicial.adiciones_previas, tope * 0)
        ajustados, total = sugerir_ajuste_tope_50(detalle.items, disponible)
        diag_final = analizar_viabilidad_modificacion(
            guardado.expediente, guardado.informe, replace(detalle, items=ajustados), tope_pct
        )
        return {"items": a_dict(ajustados), "valor_ajustado": str(total), "diagnostico": a_dict(diag_final)}

    @router.post("/api/analisis/{clave}/modificacion/aplicar")
    async def aplicar_modificacion(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        detalle = desde_dict(DetalleJustificacionModificacion, datos.get("detalle") or {})
        if detalle is None:
            raise HTTPException(status_code=400, detail="El detalle de modificación no es interpretable.")
        modo_obligaciones = str(datos.get("modo_obligaciones") or "conservar").strip()
        fecha_corte = a_fecha(datos.get("fecha_corte")) or date.today()
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            expediente_enriquecido = expediente_enriquecido_desde_informe(guardado.expediente, guardado.informe)
            detalle_completo = completar_detalle_minimo(expediente_enriquecido, guardado.informe, detalle)
            ahora = ahora_utc()
            tope_pct = obtener_configuracion().umbrales().tope_adiciones_porcentaje
            diagnostico_previo = analizar_viabilidad_modificacion(
                expediente_enriquecido, guardado.informe, detalle_completo, tope_pct
            )
            advertencias = advertencias_de_la_modificacion(
                guardado, expediente_enriquecido, guardado.informe, detalle_completo, diagnostico_previo, ahora
            )
            actualizado, cambios, diagnostico = aplicar_modificacion_a_informe(
                expediente_enriquecido, guardado.informe, detalle_completo, fecha_corte,
                modo_obligaciones=modo_obligaciones, advertencias=advertencias,
            )
            hallazgos = evaluar(contexto_guardado(guardado, expediente_enriquecido, actualizado, fecha_analisis=fecha_corte))
            guardado.informe = actualizado
            guardado.hallazgos = hallazgos
            guardado.metadatos["estado"] = "informe_guardado"
            guardado.expediente = acumular_modificacion_en_expediente(
                guardado.expediente, detalle_completo, diagnostico
            )
            guardado.bitacora = registrar(
                guardado.bitacora, AccionBitacora.MODIFICACION_APLICADA, ahora,
                resumen=f"{CATALOGO_MODIFICACIONES[detalle_completo.tipo].nombre} aplicada al informe con {len(detalle_completo.items)} ítems.",
                tipo=detalle_completo.tipo, estado_tramite=detalle_completo.estado_tramite,
                valor_modificacion=diagnostico.valor_modificacion, items=detalle_completo.items,
                advertencias=advertencias, cambios=cambios,
            )
            if not guardado.verificacion_entrega.cerrada:
                guardado.verificacion_entrega = sincronizar_entrega_de(guardado)
            aviso = persistir_con_version(persistir, guardado, version_esperada)
        tramite = preparar_tramite(
            expediente_enriquecido, actualizado, detalle_completo, fecha_corte, diagnostico, advertencias
        )
        from app.dominio.guias_hallazgos import cargar_gestion_desde_metadatos
        from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos

        gestion = cargar_gestion_desde_metadatos(guardado.metadatos)
        return {
            "analisis": guardado.identificador,
            "version": int(guardado.version or 1),
            "aviso_persistencia": aviso,
            "informe": a_dict(actualizado),
            "hallazgos": serializar_hallazgos(hallazgos, guardado.metadatos),
            **resumen_hallazgos(hallazgos, guardado.metadatos),
            "pendientes": list(actualizado.pendientes()),
            "cobertura": calcular_cobertura(expediente_enriquecido, actualizado, hallazgos, gestion=gestion),
            "cambios": a_dict(cambios), "diagnostico": a_dict(diagnostico), "tramite": a_dict(tramite),
            **respuesta_bitacora(guardado),
        }

    @router.post("/api/analisis/{clave}/modificacion/tramite")
    async def preparar_tramite_modificacion(clave: str, peticion: Request) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        datos = await leer_cuerpo_json(peticion, admite_vacio=True)
        crudo = datos.get("detalle")
        detalle = desde_dict(DetalleJustificacionModificacion, crudo) if crudo else guardado.informe.detalle_modificacion
        if detalle is None:
            raise HTTPException(status_code=400, detail="El detalle de modificación no es interpretable.")
        fecha_corte = a_fecha(datos.get("fecha_corte")) or date.today()
        expediente_enriquecido = expediente_enriquecido_desde_informe(guardado.expediente, guardado.informe)
        detalle_completo = completar_detalle_minimo(expediente_enriquecido, guardado.informe, detalle)
        diagnostico = analizar_viabilidad_modificacion(
            expediente_enriquecido, guardado.informe, detalle_completo,
            obtener_configuracion().umbrales().tope_adiciones_porcentaje,
        )
        tramite = preparar_tramite(
            expediente_enriquecido, guardado.informe, detalle_completo,
            fecha_corte, diagnostico, guardado.bitacora.advertencias,
        )
        return {"analisis": guardado.identificador, "diagnostico": a_dict(diagnostico), "tramite": a_dict(tramite)}

    @router.post("/api/analisis/{clave}/modificacion/advertencias/{codigo}")
    async def marcar_advertencia_modificacion(clave: str, codigo: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        crudo = str(datos.get("estado") or "").strip()
        try:
            estado = EstadoAdvertencia(crudo)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="El estado de la advertencia debe ser vigente, atendida o aceptada."
            ) from None
        nota = str(datos.get("nota") or "")
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            if buscar_advertencia(guardado.bitacora, codigo) is None:
                raise HTTPException(
                    status_code=404, detail=f"La bitácora de esta modificación no tiene la advertencia {codigo}."
                )
            if estado is EstadoAdvertencia.ACEPTADA and not nota.strip():
                raise HTTPException(
                    status_code=400,
                    detail="Para aceptar una advertencia escribe la constancia motivada: el informe la cita tal como quede aquí.",
                )
            guardado.bitacora = marcar_advertencia(guardado.bitacora, codigo, estado, nota, ahora_utc())
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return {
                "analisis": guardado.identificador,
                "version": int(guardado.version or 1),
                "aviso_persistencia": aviso,
                **respuesta_bitacora(guardado),
            }

    @router.get("/api/analisis/{clave}/modificacion/bitacora")
    def obtener_bitacora_modificacion(clave: str) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        return {"analisis": guardado.identificador, **respuesta_bitacora(guardado)}

    return router
