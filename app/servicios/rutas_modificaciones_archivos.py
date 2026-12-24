"""Rutas FastAPI para soportes, archivos, vista previa y paquete ZIP de modificaciones."""

from __future__ import annotations

import asyncio
import io
import os
import zipfile
from dataclasses import replace
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from app.adaptadores.extractores import renderizar_pagina_imagen
from app.adaptadores.serializacion import a_dict
from app.dominio.bitacora_modificaciones import (
    registrar,
    retirar_facturas_de_soporte,
    retirar_fuentes_por_archivo,
)
from app.dominio.modificaciones import analizar_viabilidad_modificacion
from app.dominio.modelos import (
    AccionBitacora,
    DetalleJustificacionModificacion,
    FacturaExpediente,
    FuenteModificacion,
    TipoFuenteModificacion,
)
from app.dominio.reglas.catalogo import evaluar, resumen, resumen_por_perspectiva
from app.servicios.ingesta import clasificar_documentos, nombre_carpeta_proyecto
from app.servicios.descargas import disposicion
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    persistir_con_version,
    verificar_version_esperada,
)
from app.servicios.sincronia import CANDADO_ANALISIS
from app.servicios.vista_previa import generar_vista_previa


def crear_router_modificaciones_archivos(
    *,
    buscar_analisis: Callable[[str], Any],
    obtener_configuracion: Callable[[], Any],
    obtener_expedientes: Callable[[], Any],
    carpeta_del_analisis: Callable[[Any], str],
    guardar_soporte_modificacion: Callable[..., Any],
    clasificar_soporte_modificacion: Callable[[Any, Any], tuple[Any, Any]],
    fusionar_facturas: Callable[[Any, Any], Any],
    expediente_enriquecido_desde_informe: Callable[[Any, Any], Any],
    advertencias_de_la_modificacion: Callable[..., Any],
    contexto_guardado: Callable[..., Any],
    ahora_utc: Callable[[], Any],
    persistir: Callable[[Any], str],
    respuesta_bitacora: Callable[[Any], dict[str, Any]],
    resolver_archivo_modificacion: Callable[[Any, str], str],
    media_type_archivo: Callable[[str], str],
    cabeceras_archivo_original: dict[str, str],
    tipo_para_vista_previa: Callable[..., tuple[Any, Any]],
    permisos_lectura_pesada: Any,
) -> APIRouter:
    """Construye el router de archivos y soportes de modificación contractual."""
    router = APIRouter()

    def _aplicar_retiro(
        guardado: Any,
        nombres_eliminados: tuple[str, ...],
        resumen_asiento: str,
        *,
        limpiar_todas: bool = False,
        reiniciar_detalle: bool = False,
        version_esperada: int | None = None,
    ) -> dict[str, Any]:
        verificar_version_esperada(guardado, version_esperada)
        ahora = ahora_utc()
        if reiniciar_detalle:
            guardado.informe = replace(
                guardado.informe, detalle_modificacion=DetalleJustificacionModificacion()
            )
        facturas_restantes = retirar_facturas_de_soporte(guardado.expediente.facturas, nombres_eliminados)
        guardado.expediente = replace(guardado.expediente, facturas=facturas_restantes)
        fuentes_restantes = (
            tuple(f for f in guardado.bitacora.fuentes if f.tipo is TipoFuenteModificacion.DOCUMENTO)
            if limpiar_todas
            else retirar_fuentes_por_archivo(guardado.bitacora.fuentes, nombres_eliminados)
        )
        expediente_enriquecido = expediente_enriquecido_desde_informe(guardado.expediente, guardado.informe)
        detalle = guardado.informe.detalle_modificacion
        diagnostico = analizar_viabilidad_modificacion(
            expediente_enriquecido, guardado.informe, detalle,
            obtener_configuracion().umbrales().tope_adiciones_porcentaje,
        )
        advertencias = advertencias_de_la_modificacion(
            guardado, expediente_enriquecido, guardado.informe, detalle, diagnostico, ahora
        )
        hallazgos = evaluar(contexto_guardado(guardado, expediente_enriquecido, guardado.informe))
        guardado.hallazgos = hallazgos
        guardado.bitacora = registrar(
            guardado.bitacora, AccionBitacora.SOPORTE_ELIMINADO, ahora,
            resumen=resumen_asiento, tipo=detalle.tipo, estado_tramite=detalle.estado_tramite,
            advertencias=advertencias, fuentes_vigentes=fuentes_restantes,
        )
        aviso = persistir_con_version(persistir, guardado, version_esperada)
        expedientes = obtener_expedientes()
        carpeta = carpeta_del_analisis(guardado)
        docs_mod = (
            [{"nombre": os.path.basename(ruta)} for ruta in expedientes.fuentes_modificacion(carpeta)]
            if carpeta and expedientes.existe(carpeta)
            else []
        )
        from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos

        return {
            "analisis": guardado.identificador,
            "version": int(guardado.version or 1),
            "aviso_persistencia": aviso,
            "facturas": a_dict(guardado.expediente.facturas),
            "hallazgos": serializar_hallazgos(hallazgos, guardado.metadatos),
            **resumen_hallazgos(hallazgos, guardado.metadatos),
            "diagnostico": a_dict(diagnostico),
            "detalle_modificacion": a_dict(guardado.informe.detalle_modificacion),
            "documentos_modificacion": docs_mod, **respuesta_bitacora(guardado),
        }

    @router.post("/api/analisis/{clave}/modificacion/soportes")
    async def agregar_soportes_modificacion(clave: str, archivos: list[UploadFile]) -> dict[str, Any]:
        buscar_analisis(clave)
        if not archivos:
            raise HTTPException(status_code=400, detail="Adjunta al menos una factura o soporte de la modificación.")
        leidos = [(archivo.filename or "soporte", await archivo.read()) for archivo in archivos]
        # Clasificar los PDF tarda: en un hilo aparte no detiene las demás peticiones.
        return await asyncio.to_thread(_agregar_soportes, clave, leidos)

    def _agregar_soportes(clave: str, leidos: list[tuple[str, bytes]]) -> dict[str, Any]:
        ahora = ahora_utc()
        fuentes: list[FuenteModificacion] = []
        rutas: list[str] = []
        rechazados: list[str] = []
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            carpeta_previa = guardado.metadatos.get("carpeta", "")
            carpeta = carpeta_del_analisis(guardado)
            raiz = obtener_expedientes().ruta(carpeta)
            for nombre, contenido in leidos:
                if not contenido:
                    rechazados.append(f"{nombre}: el archivo está vacío.")
                    continue
                fuente = guardar_soporte_modificacion(guardado, nombre, contenido, TipoFuenteModificacion.SOPORTE, ahora)
                if not fuente.ruta_relativa:
                    rechazados.append(f"{nombre}: formato no admitido. Usa .pdf, .xml, .xlsx, .csv, .txt, .png o .jpg.")
                    continue
                fuentes.append(fuente)
                rutas.append(os.path.join(raiz, fuente.ruta_relativa))
            if fuentes and carpeta != carpeta_previa:
                persistir(guardado)
        if not fuentes:
            raise HTTPException(status_code=400, detail=" ".join(rechazados) or "No se recibió ningún soporte legible.")
        clasificados = clasificar_documentos(tuple(rutas))
        facturas_nuevas: list[FacturaExpediente] = []
        fuentes_finales: list[FuenteModificacion] = []
        for fuente, clasificado in zip(fuentes, clasificados):
            fuente_clasificada, factura = clasificar_soporte_modificacion(fuente, clasificado)
            fuentes_finales.append(fuente_clasificada)
            if factura is not None:
                facturas_nuevas.append(factura)
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            guardado.expediente = replace(
                guardado.expediente, facturas=fusionar_facturas(guardado.expediente.facturas, facturas_nuevas)
            )
            expediente_enriquecido = expediente_enriquecido_desde_informe(guardado.expediente, guardado.informe)
            detalle = guardado.informe.detalle_modificacion
            diagnostico = analizar_viabilidad_modificacion(
                expediente_enriquecido, guardado.informe, detalle,
                obtener_configuracion().umbrales().tope_adiciones_porcentaje,
            )
            advertencias = advertencias_de_la_modificacion(
                guardado, expediente_enriquecido, guardado.informe, detalle, diagnostico, ahora
            )
            hallazgos = evaluar(contexto_guardado(guardado, expediente_enriquecido, guardado.informe))
            guardado.hallazgos = hallazgos
            guardado.bitacora = registrar(
                guardado.bitacora, AccionBitacora.SOPORTE_AGREGADO, ahora,
                resumen=(
                    f"Se registraron {len(fuentes_finales)} "
                    + ("soporte" if len(fuentes_finales) == 1 else "soportes")
                    + f" y {len(facturas_nuevas)} "
                    + ("factura" if len(facturas_nuevas) == 1 else "facturas")
                    + " de la modificación."
                ),
                tipo=detalle.tipo, estado_tramite=detalle.estado_tramite,
                advertencias=advertencias, fuentes=tuple(fuentes_finales), facturas=tuple(facturas_nuevas),
            )
            aviso = persistir(guardado)
        from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos

        return {
            "analisis": guardado.identificador,
            "version": int(guardado.version or 1),
            "aviso_persistencia": aviso, "rechazados": rechazados,
            "facturas": a_dict(guardado.expediente.facturas),
            "hallazgos": serializar_hallazgos(hallazgos, guardado.metadatos),
            **resumen_hallazgos(hallazgos, guardado.metadatos),
            "diagnostico": a_dict(diagnostico), **respuesta_bitacora(guardado),
        }

    @router.get("/api/analisis/{clave}/modificacion/archivos/{nombre}")
    async def descargar_archivo_modificacion(clave: str, nombre: str, descargar: bool = False) -> FileResponse:
        guardado = buscar_analisis(clave)
        ruta = resolver_archivo_modificacion(guardado, nombre)
        return FileResponse(
            ruta, media_type=media_type_archivo(ruta), filename=os.path.basename(ruta),
            content_disposition_type="attachment" if descargar else "inline",
            headers=cabeceras_archivo_original,
        )

    @router.get("/api/analisis/{clave}/modificacion/archivos/{nombre}/pagina/{pagina}.png")
    def renderizar_archivo_modificacion(clave: str, nombre: str, pagina: int) -> Response:
        guardado = buscar_analisis(clave)
        ruta = resolver_archivo_modificacion(guardado, nombre)
        try:
            contenido = renderizar_pagina_imagen(ruta, pagina=pagina)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return Response(content=contenido, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})

    @router.get("/api/analisis/{clave}/modificacion/archivos/{nombre}/vista-previa")
    def vista_previa_archivo_modificacion(clave: str, nombre: str, tipo: str = "") -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        ruta = resolver_archivo_modificacion(guardado, nombre)
        ext = os.path.splitext(ruta)[1].lower()
        tipo_resuelto, codigo_formato = tipo_para_vista_previa(
            ruta, tipo, clasificar_sin_tipo=ext not in {".csv", ".tsv", ".txt", ".xls"}
        )
        try:
            with permisos_lectura_pesada:
                return generar_vista_previa(ruta, tipo_documento=tipo_resuelto, codigo_formato=codigo_formato)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.get("/api/analisis/{clave}/modificacion/soportes.zip")
    def descargar_paquete_soportes_modificacion(clave: str) -> Response:
        guardado = buscar_analisis(clave)
        carpeta = guardado.metadatos.get("carpeta", "")
        expedientes = obtener_expedientes()
        if not carpeta or not expedientes.existe(carpeta):
            raise HTTPException(status_code=404, detail="Todavía no hay archivos o soportes guardados en esta modificación.")
        rutas = list(expedientes.fuentes_modificacion(carpeta))
        vistas = {os.path.abspath(r) for r in rutas}
        for fuente in guardado.bitacora.fuentes:
            if fuente.tipo is TipoFuenteModificacion.DOCUMENTO or not fuente.ruta_relativa:
                continue
            resuelta = expedientes.resolver_fuente_modificacion(carpeta, fuente.ruta_relativa)
            if resuelta and os.path.abspath(resuelta) not in vistas:
                vistas.add(os.path.abspath(resuelta))
                rutas.append(resuelta)
        if not rutas:
            raise HTTPException(status_code=404, detail="Todavía no hay archivos o soportes guardados en esta modificación.")
        buffer = io.BytesIO()
        nombres_zip: set[str] = set()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as paquete:
            for ruta in rutas:
                base = os.path.basename(ruta)
                nombre_zip = base
                contador = 2
                while nombre_zip.lower() in nombres_zip:
                    raiz_n, ext_n = os.path.splitext(base)
                    nombre_zip = f"{raiz_n}_{contador}{ext_n}"
                    contador += 1
                nombres_zip.add(nombre_zip.lower())
                paquete.write(ruta, arcname=nombre_zip)
        proceso = nombre_carpeta_proyecto(guardado.expediente.numero_proceso or guardado.identificador)
        nombre_descarga = f"Soportes_modificacion_{proceso or guardado.identificador}.zip"
        return Response(
            content=buffer.getvalue(), media_type="application/zip",
            headers={"Content-Disposition": disposicion(nombre_descarga)},
        )

    @router.delete("/api/analisis/{clave}/modificacion/archivos/{nombre}")
    def eliminar_archivo_modificacion(
        clave: str, nombre: str, version_esperada: str | None = None
    ) -> dict[str, Any]:
        ver = (
            extraer_version_esperada({"version_esperada": version_esperada})
            if version_esperada is not None
            else None
        )
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, ver)
            expedientes = obtener_expedientes()
            carpeta = carpeta_del_analisis(guardado)
            eliminado_disco = expedientes.eliminar_fuente_modificacion(carpeta, nombre) if carpeta and expedientes.existe(carpeta) else ""
            fuentes_previas = guardado.bitacora.fuentes
            objetivos = tuple(n for n in (eliminado_disco, nombre) if n)
            hubo_en_bitacora = len(retirar_fuentes_por_archivo(fuentes_previas, objetivos)) < len(fuentes_previas)
            if not eliminado_disco and not hubo_en_bitacora:
                raise HTTPException(status_code=404, detail="No se encontró ese archivo en la modificación.")
            archivo_reportado = eliminado_disco or nombre
            respuesta = _aplicar_retiro(
                guardado,
                objetivos,
                f"Se eliminó el soporte «{archivo_reportado}» de la modificación.",
                version_esperada=ver,
            )
            return {**respuesta, "eliminado": True, "archivo": archivo_reportado}

    @router.delete("/api/analisis/{clave}/modificacion/soportes")
    def limpiar_soportes_modificacion(
        clave: str, reiniciar_detalle: bool = False, version_esperada: str | None = None
    ) -> dict[str, Any]:
        ver = (
            extraer_version_esperada({"version_esperada": version_esperada})
            if version_esperada is not None
            else None
        )
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, ver)
            expedientes = obtener_expedientes()
            carpeta = carpeta_del_analisis(guardado)
            eliminados_disco = expedientes.limpiar_fuentes_modificacion(carpeta) if carpeta and expedientes.existe(carpeta) else ()
            nombres_bitacora = tuple(
                os.path.basename(f.ruta_relativa or f.nombre)
                for f in guardado.bitacora.fuentes
                if f.tipo is not TipoFuenteModificacion.DOCUMENTO and (f.ruta_relativa or f.nombre)
            )
            todos_objetivos = tuple(dict.fromkeys((*eliminados_disco, *nombres_bitacora)))
            resumen_accion = (
                "Se limpiaron los soportes y se reinició el borrador de la modificación."
                if reiniciar_detalle
                else f"Se eliminaron {len(todos_objetivos)} soportes de la modificación."
            )
            respuesta = _aplicar_retiro(
                guardado,
                todos_objetivos,
                resumen_accion,
                limpiar_todas=True,
                reiniciar_detalle=reiniciar_detalle,
                version_esperada=ver,
            )
            return {**respuesta, "eliminados": list(todos_objetivos), "reiniciado": reiniciar_detalle}

    return router
