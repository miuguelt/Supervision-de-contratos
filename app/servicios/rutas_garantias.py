"""Rutas FastAPI de verificación de garantías (pólizas) y contraste con SECOP II."""

from __future__ import annotations

import asyncio
import os
import tempfile
from dataclasses import replace
from typing import Any, Callable

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from app.adaptadores.extractores import leer_documento
from app.adaptadores.serializacion import a_dict
from app.dominio.evidencias_obligaciones import enriquecer_obligaciones, fusionar_garantias
from app.dominio.reglas.catalogo import evaluar, resumen, resumen_por_perspectiva
from app.dominio.tramite_pago import valor_vigente_contrato
from app.dominio.verificacion_polizas import (
    CATALOGO_PORTALES_POLIZA,
    aplicar_verificacion_poliza,
    parsear_resultado_portal_poliza,
    preparar_verificacion_poliza,
    validar_extraccion_poliza,
)
from app.puertos.precios import FuenteNoDisponible
from app.puertos.repositorio import ConflictoVersion, RepositorioNoDisponible
from app.servicios.extraccion_campos import enriquecer_con_secop
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.rutas_analisis import extraer_version_esperada, verificar_version_esperada
from app.servicios.sincronia import CANDADO_ANALISIS


def crear_router_garantias(
    *,
    buscar_analisis: Callable[[str], Any],
    resolver_garantia_edicion: Callable[[Any, int, dict[str, Any]], tuple[Any, Any]],
    fuente_secop_abierto: Callable[[], Any],
    expediente_enriquecido_desde_informe: Callable[[Any, Any], Any],
    contexto_guardado: Callable[[Any, Any, Any], Any],
    obtener_repositorio: Callable[[], tuple[Any, str]],
    obtener_memoria: Callable[[], Any],
    sincronizar_respaldos: Callable[..., Any],
    calcular_cobertura: Callable[[Any, Any, Any], Any],
    archivos_poliza_del_analisis: Callable[[Any], list[Any]],
    extraer_candidata_poliza: Callable[..., tuple[Any, Any]],
    respuesta_garantia_actualizada: Callable[[Any, Any, int, Any], dict[str, Any]],
    nombre_seguro: Callable[[str], str],
) -> APIRouter:
    """Construye el router de garantías y contraste SECOP II."""
    router = APIRouter()

    @router.get("/api/garantias/portales")
    def portales_verificacion_garantias() -> dict[str, Any]:
        """Catálogo oficial de portales web para verificar pólizas de cumplimiento."""
        return {"portales": a_dict(CATALOGO_PORTALES_POLIZA)}

    @router.post("/api/analisis/{clave}/garantias/{indice}/preparar-verificacion")
    async def preparar_verificacion_garantia(
        clave: str, indice: int, peticion: Request
    ) -> dict[str, Any]:
        """Prepara la ficha de consulta web asistida para una póliza del informe."""
        guardado = buscar_analisis(clave)
        try:
            datos = await peticion.json()
        except Exception:
            datos = {}
        if not isinstance(datos, dict):
            datos = {}
        informe, garantia = resolver_garantia_edicion(guardado, indice, datos)
        numero_contrato = (
            informe.numero_contrato.valor.strip()
            or guardado.expediente.numero_contrato.strip()
        )
        ficha = preparar_verificacion_poliza(
            garantia,
            nit_contratista=guardado.expediente.nit_adjudicatario,
            numero_contrato=numero_contrato,
            datos_secop=guardado.expediente.datos_secop_abierto,
        )
        return {"ficha": a_dict(ficha)}

    @router.post("/api/analisis/{clave}/secop/contrastar")
    async def contrastar_secop_analisis(clave: str, peticion: Request) -> dict[str, Any]:
        """Vuelve a consultar SECOP II (datos.gov.co) y re-evalúa el análisis guardado."""
        datos_peticion = await leer_cuerpo_json(peticion, admite_vacio=True)
        version_esperada = extraer_version_esperada(datos_peticion)
        return await asyncio.to_thread(_contrastar_secop_analisis, clave, version_esperada)

    def _contrastar_secop_analisis(
        clave: str, version_esperada: int | None = None
    ) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        verificar_version_esperada(guardado, version_esperada)
        expediente = guardado.expediente
        fuente = fuente_secop_abierto()
        if fuente is None:
            raise HTTPException(
                status_code=503,
                detail="La consulta al SECOP II está deshabilitada en la configuración.",
            )
        id_contrato = (expediente.identificador_secop or "").strip()
        if not id_contrato.startswith("CO1.PCCNTR"):
            id_contrato = (
                expediente.numero_contrato.strip()
                if expediente.numero_contrato.strip().startswith("CO1.PCCNTR")
                else ""
            )
        numero_proceso = expediente.numero_proceso.strip()
        if not id_contrato and not numero_proceso:
            raise HTTPException(
                status_code=400,
                detail="El análisis no tiene identificador de contrato ni número de proceso.",
            )
        try:
            datos = fuente.consultar(
                id_contrato=id_contrato,
                numero_proceso=numero_proceso,
                nit_contratista=expediente.nit_adjudicatario,
            )
        except FuenteNoDisponible as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            expediente = enriquecer_con_secop(guardado.expediente, datos)
            informe = guardado.informe
            if datos.garantias:
                informe = replace(
                    informe, garantias=fusionar_garantias(informe.garantias, datos.garantias)
                )
            expediente_enriquecido = expediente_enriquecido_desde_informe(expediente, informe)
            informe = replace(
                informe,
                obligaciones=enriquecer_obligaciones(expediente_enriquecido, informe.obligaciones),
            )
            hallazgos = evaluar(contexto_guardado(guardado, expediente_enriquecido, informe))
            guardado.expediente = expediente_enriquecido
            guardado.informe = informe
            guardado.hallazgos = hallazgos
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
        from app.dominio.guias_hallazgos import cargar_gestion_desde_metadatos
        from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos

        gestion = cargar_gestion_desde_metadatos(guardado.metadatos)
        return {
            "analisis": guardado.identificador,
            "version": int(guardado.version or 1),
            "aviso_persistencia": aviso,
            "secop": a_dict(datos),
            "expediente": a_dict(expediente_enriquecido),
            "informe": a_dict(informe),
            "hallazgos": serializar_hallazgos(hallazgos, guardado.metadatos),
            **resumen_hallazgos(hallazgos, guardado.metadatos),
            "pendientes": list(informe.pendientes()),
            "cobertura": calcular_cobertura(expediente_enriquecido, informe, hallazgos, gestion=gestion),
        }

    @router.post("/api/analisis/{clave}/garantias/{indice}/aplicar-verificacion")
    async def aplicar_verificacion_garantia(
        clave: str, indice: int, peticion: Request
    ) -> dict[str, Any]:
        """Aplica el resultado verificado en el portal de la aseguradora y re-evalúa el informe."""
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            informe, garantia = resolver_garantia_edicion(guardado, indice, datos)
            texto_portal = str(datos.get("texto_portal") or "")
            try:
                resultado = parsear_resultado_portal_poliza(
                    texto_portal, aseguradora_referencia=garantia.aseguradora
                )
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            actualizada = aplicar_verificacion_poliza(garantia, resultado)
            return respuesta_garantia_actualizada(
                guardado, informe, indice, actualizada, version_esperada=version_esperada
            )

    @router.post("/api/analisis/{clave}/garantias/{indice}/releer-caratula")
    async def releer_caratula_garantia(
        clave: str, indice: int, peticion: Request
    ) -> dict[str, Any]:
        """Relee la carátula de póliza desde el expediente (OCR local y respaldo multimodal opcional)."""
        datos = await leer_cuerpo_json(peticion, admite_vacio=True)
        version_esperada = extraer_version_esperada(datos)
        # Leer la carátula tarda: en un hilo aparte no detiene las demás peticiones.
        return await asyncio.to_thread(
            _releer_caratula, clave, indice, datos, version_esperada
        )

    def _releer_caratula(
        clave: str,
        indice: int,
        datos: dict[str, Any],
        version_esperada: int | None = None,
    ) -> dict[str, Any]:
        guardado = buscar_analisis(clave)
        verificar_version_esperada(guardado, version_esperada)
        informe, garantia = resolver_garantia_edicion(guardado, indice, datos)
        usar_ia = bool(datos.get("usar_ia"))
        if not archivos_poliza_del_analisis(guardado):
            raise HTTPException(
                status_code=404,
                detail="No hay un archivo de póliza cargado en este expediente para releer.",
            )
        candidata, total_declarado = extraer_candidata_poliza(
            guardado, usar_ia=usar_ia, garantia_base=garantia
        )
        if candidata is None:
            raise HTTPException(
                status_code=422,
                detail="No fue posible extraer datos legibles de la carátula de la póliza.",
            )
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            informe, garantia = resolver_garantia_edicion(guardado, indice, datos)
            fusionada = fusionar_garantias((garantia,), (candidata,))[0]
            actualizada = validar_extraccion_poliza(
                fusionada,
                valor_contrato=valor_vigente_contrato(guardado.expediente, informe),
                garantias_exigidas=guardado.expediente.garantias_exigidas,
                total_declarado=total_declarado,
            )
            return respuesta_garantia_actualizada(
                guardado, informe, indice, actualizada, version_esperada=version_esperada
            )

    @router.post("/api/analisis/{clave}/garantias/{indice}/importar-verificacion")
    async def importar_verificacion_garantia(
        clave: str, indice: int, archivo: UploadFile = File(...)
    ) -> dict[str, Any]:
        """Importa un PDF o captura descargada del portal de la aseguradora y aplica la verificación."""
        guardado = buscar_analisis(clave)
        _, garantia = resolver_garantia_edicion(guardado, indice, {})
        nombre_limpio = nombre_seguro(archivo.filename or "verificacion.pdf")
        if not nombre_limpio.lower().endswith((".pdf", ".png", ".jpg", ".jpeg")):
            raise HTTPException(
                status_code=400,
                detail="Solo se admiten archivos PDF o imágenes PNG/JPG descargados del portal.",
            )
        contenido = await archivo.read()
        if not contenido:
            raise HTTPException(status_code=400, detail="El archivo de verificación está vacío.")
        return await asyncio.to_thread(
            _importar_verificacion, clave, indice, nombre_limpio, contenido, garantia
        )

    def _importar_verificacion(
        clave: str, indice: int, nombre_limpio: str, contenido: bytes, garantia: Any
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="cgao_verif_") as carpeta_tmp:
            ruta_tmp = os.path.join(carpeta_tmp, nombre_limpio)
            with open(ruta_tmp, "wb") as salida:
                salida.write(contenido)
            documento = leer_documento(
                ruta_tmp, con_tablas=True, usar_cache=False, alta_precision=True
            )
        if documento.error and not documento.texto().strip():
            raise HTTPException(status_code=422, detail=documento.error)
        filas_tablas = "\n".join(
            " | ".join(celda for celda in fila if celda)
            for tabla in documento.tablas
            for fila in tabla.filas
        )
        texto_portal = "\n".join(parte for parte in (documento.texto(), filas_tablas) if parte.strip())
        urls_qr = str(documento.metadatos.get("urls_qr") or "")
        url_qr = next(
            (linea.strip() for linea in urls_qr.splitlines() if linea.strip().lower().startswith(("http://", "https://"))),
            "",
        )
        try:
            resultado = parsear_resultado_portal_poliza(
                texto_portal,
                aseguradora_referencia=garantia.aseguradora,
                fuente=f"Soporte portal ({nombre_limpio})",
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if url_qr and not resultado.url_qr:
            resultado = replace(resultado, url_qr=url_qr)
        with CANDADO_ANALISIS:
            guardado = buscar_analisis(clave)
            informe, garantia = resolver_garantia_edicion(guardado, indice, {})
            actualizada = aplicar_verificacion_poliza(garantia, resultado)
            return respuesta_garantia_actualizada(guardado, informe, indice, actualizada)

    return router
