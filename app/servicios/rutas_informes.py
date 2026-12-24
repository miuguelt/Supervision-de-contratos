"""Rutas FastAPI de generación de informes Word, anexos y depuración de análisis."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from app.adaptadores.serializacion import a_dict
from app.dominio.borrador_informe import completar_borrador
from app.dominio.evidencias_obligaciones import enriquecer_obligaciones
from app.dominio.modelos import TipoDocumento
from app.dominio.normalizacion import a_fecha
from app.dominio.reglas.catalogo import evaluar, resumen, resumen_por_perspectiva
from app.dominio.tramite_modificacion import preparar_tramite
from app.puertos.repositorio import RepositorioNoDisponible
from app.servicios.analisis import _antecedentes_para_informe
from app.servicios.anexo_analisis import generar_anexo
from app.servicios.extraccion_campos import _deduplicar_antecedentes, _deduplicar_aportes, _extraer_anexos_en_desconocido
from app.servicios.extraccion_ejecucion import (
    es_pagina_antecedente,
    es_pagina_pila,
    leer_antecedentes,
    leer_planilla_seguridad_social,
)
from app.servicios.generador_informe import generar_informe
from app.servicios.ingesta import clasificar_documentos
from app.servicios.sincronia import CANDADO_ANALISIS


def crear_router_informes(
    *,
    buscar_analisis: Callable[[str], Any],
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_memoria: Callable[[], Any],
    obtener_expedientes: Callable[[], Any],
    obtener_configuracion: Callable[[], Any],
    sincronizar_polizas_si_faltantes: Callable[[Any, Any], tuple[Any, Any, bool]],
    expediente_enriquecido_desde_informe: Callable[[Any, Any], Any],
    contexto_guardado: Callable[..., Any],
    persistir: Callable[[Any], str],
    sincronizar_respaldos: Callable[..., Any],
    calcular_cobertura: Callable[[Any, Any, Any], Any],
    fuentes_guardadas: Callable[[Any], Any],
    consultas_guardadas: Callable[[Any], Any],
    carpetas_conocidas_repositorio: Callable[[Any, Any], set[str]],
    verificar_propietario_o_coordinacion: Callable[[Any], None] | None = None,
) -> APIRouter:
    """Construye el router de exportación de informes Word y limpieza de análisis."""
    router = APIRouter()

    def _releer_con_poliza(clave: str, leido: Any, expediente_leido: Any, informe_leido: Any) -> Any:
        """Vuelve a leer el análisis y le aplica las pólizas releídas fuera del candado.

        Si alguien cambió las garantías mientras se leía la carátula, valen las suyas.
        """
        guardado = buscar_analisis(clave)
        if a_dict(guardado.informe.garantias) == a_dict(leido):
            guardado.expediente = replace(
                guardado.expediente,
                garantias_constituidas=expediente_leido.garantias_constituidas,
            )
            guardado.informe = replace(guardado.informe, garantias=informe_leido.garantias)
        return guardado

    def _eliminar_individual(clave: str, repositorio: Any) -> bool:
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            if verificar_propietario_o_coordinacion is not None:
                verificar_propietario_o_coordinacion(guardado)
            expedientes = obtener_expedientes()
            carpeta = guardado.metadatos.get("carpeta", "")
            if carpeta and expedientes.existe(carpeta):
                try:
                    expedientes.eliminar(carpeta)
                except OSError as error:
                    raise HTTPException(
                        status_code=409,
                        detail="No se pudo eliminar la carpeta del contrato porque algún archivo está abierto en otro programa. Ciérralo e intenta de nuevo.",
                    ) from error
            return repositorio.eliminar(clave) or obtener_memoria().eliminar(clave)

    def _sincronizar_seguridad_y_antecedentes(guardado: Any) -> tuple[Any, Any, bool]:
        """Relee planillas PILA y certificados si el informe no los tiene diligenciados."""
        exp = guardado.expediente
        inf = guardado.informe
        falta_ss = not inf.seguridad_social
        falta_ant = not any(a_fecha(linea) is not None for linea in inf.antecedentes_verificados)
        if not falta_ss and not falta_ant:
            return exp, inf, False

        aportes = list(exp.aportes_seguridad_social)
        antecedentes = list(exp.antecedentes)
        releido_disco = False
        carpeta = guardado.metadatos.get("carpeta", "")
        necesita_disco = (falta_ss and not aportes) or (
            falta_ant and not any(c.fecha is not None for c in antecedentes)
        )
        if necesita_disco and carpeta:
            expedientes = obtener_expedientes()
            if expedientes.existe(carpeta):
                rutas = expedientes.archivos(carpeta)
                if rutas:
                    clasificados = clasificar_documentos(rutas)
                    for doc_cls in clasificados:
                        if falta_ss and doc_cls.tipo is TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL:
                            aporte = leer_planilla_seguridad_social(doc_cls)
                            if aporte is not None:
                                aportes.append(aporte)
                                releido_disco = True
                        elif falta_ant and doc_cls.tipo is TipoDocumento.ANTECEDENTES:
                            leidos = leer_antecedentes(doc_cls)
                            if leidos:
                                antecedentes.extend(leidos)
                                releido_disco = True
                        elif doc_cls.tipo is TipoDocumento.DESCONOCIDO:
                            anexos_pila, anexos_ant = _extraer_anexos_en_desconocido(
                                doc_cls.documento,
                                es_pagina_pila=es_pagina_pila,
                                es_pagina_antecedente=es_pagina_antecedente,
                                leer_pila=leer_planilla_seguridad_social,
                                leer_ant=leer_antecedentes,
                            )
                            if falta_ss and anexos_pila:
                                aportes.extend(anexos_pila)
                                releido_disco = True
                            if falta_ant and anexos_ant:
                                antecedentes.extend(anexos_ant)
                                releido_disco = True

        aportes_dedup = _deduplicar_aportes(aportes)
        antecedentes_dedup = _deduplicar_antecedentes(antecedentes)
        nuevo_exp = exp
        nuevo_inf = inf
        cambio = False
        if falta_ss and aportes_dedup:
            nuevo_exp = replace(nuevo_exp, aportes_seguridad_social=aportes_dedup)
            nuevo_inf = replace(nuevo_inf, seguridad_social=aportes_dedup)
            cambio = True
        if falta_ant and any(c.fecha is not None for c in antecedentes_dedup):
            nuevo_exp = replace(nuevo_exp, antecedentes=antecedentes_dedup)
            nuevo_inf = replace(
                nuevo_inf,
                antecedentes_verificados=_antecedentes_para_informe(nuevo_exp),
            )
            cambio = True
        return nuevo_exp, nuevo_inf, cambio or releido_disco

    @router.post("/api/analisis/{clave}/borrador-completo")
    def regenerar_borrador_completo(clave: str) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        leido = guardado.informe.garantias
        expediente_poliza, informe_poliza, _ = sincronizar_polizas_si_faltantes(guardado, guardado.informe)
        exp_ss, inf_ss, cambio_ss = _sincronizar_seguridad_y_antecedentes(guardado)
        with CANDADO_ANALISIS:
            guardado = _releer_con_poliza(clave, leido, expediente_poliza, informe_poliza)
            expediente_base, informe_base = guardado.expediente, guardado.informe
            if cambio_ss:
                if not informe_base.seguridad_social and inf_ss.seguridad_social:
                    expediente_base = replace(
                        expediente_base,
                        aportes_seguridad_social=exp_ss.aportes_seguridad_social,
                    )
                    informe_base = replace(informe_base, seguridad_social=inf_ss.seguridad_social)
                if (
                    not any(a_fecha(linea) is not None for linea in informe_base.antecedentes_verificados)
                    and any(a_fecha(linea) is not None for linea in inf_ss.antecedentes_verificados)
                ):
                    expediente_base = replace(expediente_base, antecedentes=exp_ss.antecedentes)
                    informe_base = replace(
                        informe_base,
                        antecedentes_verificados=inf_ss.antecedentes_verificados,
                    )
            expediente_enriquecido = expediente_enriquecido_desde_informe(expediente_base, informe_base)
            enriquecido = informe_base
            enriquecido.obligaciones = enriquecer_obligaciones(expediente_enriquecido, enriquecido.obligaciones)
            informe = completar_borrador(expediente_enriquecido, enriquecido, date.today(), regenerar_borradores=True)
            hallazgos = evaluar(contexto_guardado(guardado, expediente_enriquecido, informe))
            guardado.expediente = expediente_enriquecido
            guardado.informe = informe
            guardado.hallazgos = hallazgos
            guardado.metadatos["estado"] = "informe_guardado"
            repositorio, aviso = obtener_repositorio()
            try:
                repositorio.guardar(guardado)
                sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
            except RepositorioNoDisponible as error:
                obtener_memoria().guardar(guardado)
                aviso = str(error)
        from app.dominio.guias_hallazgos import cargar_gestion_desde_metadatos
        from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos

        gestion = cargar_gestion_desde_metadatos(guardado.metadatos)
        return {
            "analisis": guardado.identificador, "aviso_persistencia": aviso,
            "informe": a_dict(informe),
            "hallazgos": serializar_hallazgos(hallazgos, guardado.metadatos),
            **resumen_hallazgos(hallazgos, guardado.metadatos),
            "pendientes": list(informe.pendientes()),
            "cobertura": calcular_cobertura(expediente_enriquecido, informe, hallazgos, gestion=gestion),
        }

    @router.post("/api/analisis/{clave}/informe.docx")
    def descargar_informe(clave: str, tipo: str | None = None) -> FileResponse:
        if tipo is not None and tipo not in ("final", "adicion"):
            raise HTTPException(
                status_code=400,
                detail="Tipo de informe no reconocido. Use 'final' o 'adicion'.",
            )
        guardado = buscar_analisis(clave)
        leido = guardado.informe.garantias
        expediente_poliza, informe_poliza, poliza_actualizada = sincronizar_polizas_si_faltantes(
            guardado, guardado.informe
        )
        exp_ss, inf_ss, ss_actualizada = _sincronizar_seguridad_y_antecedentes(guardado)
        if poliza_actualizada or ss_actualizada:
            with CANDADO_ANALISIS:
                guardado = _releer_con_poliza(clave, leido, expediente_poliza, informe_poliza)
                expediente_base, informe_sincronizado = guardado.expediente, guardado.informe
                if ss_actualizada:
                    if not informe_sincronizado.seguridad_social and inf_ss.seguridad_social:
                        expediente_base = replace(
                            expediente_base,
                            aportes_seguridad_social=exp_ss.aportes_seguridad_social,
                        )
                        informe_sincronizado = replace(
                            informe_sincronizado, seguridad_social=inf_ss.seguridad_social
                        )
                    if (
                        not any(
                            a_fecha(linea) is not None
                            for linea in informe_sincronizado.antecedentes_verificados
                        )
                        and any(
                            a_fecha(linea) is not None
                            for linea in inf_ss.antecedentes_verificados
                        )
                    ):
                        expediente_base = replace(expediente_base, antecedentes=exp_ss.antecedentes)
                        informe_sincronizado = replace(
                            informe_sincronizado,
                            antecedentes_verificados=inf_ss.antecedentes_verificados,
                        )
                expediente_enriquecido = expediente_enriquecido_desde_informe(expediente_base, informe_sincronizado)
                obligaciones_act = enriquecer_obligaciones(expediente_enriquecido, informe_sincronizado.obligaciones)
                informe_final = replace(informe_sincronizado, obligaciones=obligaciones_act)
                guardado.expediente = expediente_enriquecido
                guardado.informe = informe_final
                guardado.hallazgos = evaluar(contexto_guardado(guardado, expediente_enriquecido, informe_final))
                persistir(guardado)
        base = (guardado.numero_proceso or clave).replace("/", "-")
        if tipo == "final":
            nombre = f"Informe final GCCON-F-031 {base}.docx"
            modo_seccion_7 = "final"
        elif tipo == "adicion":
            nombre = f"Informe de adicion GCCON-F-031 {base}.docx"
            modo_seccion_7 = "completa"
        else:
            nombre = f"Informe de supervision {base}.docx"
            modo_seccion_7 = "completa"
        carpeta = guardado.metadatos.get("carpeta") or clave
        destino = obtener_expedientes().ruta_salida(carpeta, nombre)
        resultado = generar_informe(
            guardado.informe, destino,
            ruta_plantilla=obtener_configuracion().ruta_plantilla,
            advertencias=guardado.bitacora.advertencias,
            modo_seccion_7=modo_seccion_7,
        )
        repositorio, _ = obtener_repositorio()
        sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
        return FileResponse(
            resultado.ruta,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=nombre,
            headers={"X-Campos-Pendientes": str(len(resultado.campos_pendientes))},
        )

    @router.post("/api/analisis/{clave}/analisis.docx")
    def descargar_anexo(clave: str) -> FileResponse:
        guardado = buscar_analisis(clave)
        nombre = f"Anexo de analisis {guardado.numero_proceso or clave}.docx".replace("/", "-")
        carpeta = guardado.metadatos.get("carpeta") or clave
        destino = obtener_expedientes().ruta_salida(carpeta, nombre)
        from app.dominio.guias_hallazgos import cargar_gestion_desde_metadatos
        from app.dominio.historial_hallazgos import cargar_historial_desde_metadatos

        ruta = generar_anexo(
            guardado.expediente, guardado.hallazgos, destino,
            sintesis=guardado.sintesis,
            fuentes_sin_respuesta=fuentes_guardadas(guardado),
            consultas=consultas_guardadas(guardado),
            bitacora=guardado.bitacora,
            tramite=preparar_tramite(
                expediente_enriquecido_desde_informe(guardado.expediente, guardado.informe),
                guardado.informe, guardado.informe.detalle_modificacion,
                date.today(), advertencias=guardado.bitacora.advertencias,
            ),
            gestion_hallazgos=cargar_gestion_desde_metadatos(guardado.metadatos),
            historial_hallazgos=cargar_historial_desde_metadatos(guardado.metadatos),
        )
        repositorio, _ = obtener_repositorio()
        sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
        return FileResponse(
            ruta,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=nombre,
        )

    @router.post("/api/analisis/eliminar-lote")
    def eliminar_analisis_en_lote(cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
        datos = cuerpo or {}
        claves_crudas = datos.get("claves")
        if not isinstance(claves_crudas, list) or not claves_crudas:
            raise HTTPException(status_code=400, detail="Debes indicar al menos un contrato para eliminar.")
        claves: list[str] = []
        vistas: set[str] = set()
        for valor in claves_crudas:
            clave = str(valor or "").strip()
            if clave and clave not in vistas:
                vistas.add(clave)
                claves.append(clave)
        if not claves:
            raise HTTPException(status_code=400, detail="Debes indicar al menos un identificador válido para eliminar.")
        if len(claves) > 200:
            raise HTTPException(status_code=400, detail="Solo se pueden eliminar hasta 200 contratos por lote.")
        repositorio, _ = obtener_repositorio()
        eliminados: list[str] = []
        no_encontrados: list[str] = []
        errores: list[dict[str, str]] = []
        for clave in claves:
            try:
                if _eliminar_individual(clave, repositorio):
                    eliminados.append(clave)
                else:
                    no_encontrados.append(clave)
            except HTTPException as error:
                if error.status_code == 404:
                    no_encontrados.append(clave)
                else:
                    errores.append({"clave": clave, "detalle": str(error.detail)})
        if eliminados:
            sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
        return {
            "eliminados": eliminados, "total_eliminados": len(eliminados),
            "no_encontrados": no_encontrados, "errores": errores,
        }

    @router.post("/api/almacen/limpiar-huerfanas")
    def limpiar_carpetas_huerfanas() -> dict[str, Any]:
        repositorio, _ = obtener_repositorio()
        expedientes = obtener_expedientes()
        with CANDADO_ANALISIS:
            try:
                filas = repositorio.listar(limite=0)
            except RepositorioNoDisponible:
                filas = ()
            conocidas = carpetas_conocidas_repositorio(repositorio, filas)
            huerfanas = expedientes.carpetas_huerfanas(conocidas)
            eliminadas: list[str] = []
            bytes_liberados = 0
            errores: list[dict[str, str]] = []
            for item in huerfanas:
                nombre = str(item["carpeta"])
                try:
                    if expedientes.eliminar(nombre):
                        eliminadas.append(nombre)
                        bytes_liberados += int(item["bytes"])
                except OSError as error:
                    errores.append({"carpeta": nombre, "detalle": str(error)})
        if eliminadas:
            sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
        return {
            "eliminadas": eliminadas, "total_eliminadas": len(eliminadas),
            "bytes_liberados": bytes_liberados, "errores": errores,
        }

    @router.delete("/api/analisis/{clave}")
    def eliminar_analisis(clave: str) -> JSONResponse:
        repositorio, _ = obtener_repositorio()
        borrado = _eliminar_individual(clave, repositorio)
        sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
        return JSONResponse({"eliminado": borrado})

    return router
