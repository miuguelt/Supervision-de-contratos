"""Rutas FastAPI del Paso 7: Autorización de pago.

Permite consultar únicamente los documentos faltantes y alertas cruzadas, configurar los
correos de Subdirección y Grupo de Recursos Financieros, cargar documentos faltantes al
repositorio del contrato (sin duplicar por huella y rellenando solo campos vacíos) y
descargar el paquete completo ``.zip`` o cada archivo por separado.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response

from app.adaptadores.serializacion import a_dict
from app.dominio.autorizacion_pago import (
    GrupoPaqueteAutorizacion,
    definicion_rol,
    evaluar_autorizacion_pago,
)
from app.dominio.tramite_pago import (
    ConfiguracionAutorizacionPago,
    PerfilSupervisor,
    TramitePago,
    construir_nombres_paquetes_secop,
    precargar_tramite_pago,
    sincronizar_pagos_en_informe,
    total_pago_comunicacion,
)
from app.servicios.autorizacion_pago import (
    enriquecer_desde_nuevos_archivos,
    ensamblar_pdf_grupo,
    escanear_paginas_expediente,
    generar_correo_autorizacion_docx,
    generar_correo_autorizacion_txt,
    generar_paquete_autorizacion_zip,
)
from app.servicios.carga_documentos import respuesta_de_carga
from app.servicios.descargas import disposicion, nombre_de_archivo
from app.servicios.generador_formatos_pago import generar_grf_f_089
from app.servicios.ingesta import Expedientes
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    persistir_con_version,
    verificar_version_esperada,
)
from app.servicios.sincronia import CANDADO_ANALISIS


def _carpeta_de(guardado: Any) -> str:
    return (guardado.metadatos or {}).get("carpeta") or (guardado.metadatos or {}).get("expediente") or ""


def _tipos_por_nombre(guardado: Any) -> dict[str, Any]:
    return {d.nombre: d.tipo for d in guardado.expediente.documentos}


def _buscar_tramite_o_error(guardado: Any, pago_id: str) -> tuple[int, TramitePago]:
    tramites = guardado.gestion_pagos.tramites
    if not tramites:
        raise HTTPException(
            status_code=404,
            detail="Primero crea un trámite de pago en el Paso 6 para preparar su autorización.",
        )
    if not pago_id:
        return 0, tramites[0]
    for idx, tramite in enumerate(tramites):
        if tramite.identificador == pago_id:
            return idx, tramite
    raise HTTPException(status_code=404, detail="No se encontró el trámite de pago indicado.")


def _serializar_estado(
    guardado: Any,
    expedientes: Expedientes,
    tramite: TramitePago,
    hoy: date,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    carpeta = _carpeta_de(guardado)
    paginas = escanear_paginas_expediente(expedientes, carpeta, _tipos_por_nombre(guardado))
    config_aut = guardado.gestion_pagos.configuracion_autorizacion
    diagnostico = evaluar_autorizacion_pago(
        guardado.expediente,
        guardado.informe,
        tramite,
        paginas,
        config_aut,
        hoy,
    )
    com = tramite.comunicacion_obligacion
    nombres = construir_nombres_paquetes_secop(
        com.numero_factura or tramite.relacion_almacen.numero_factura,
        com.nit_cedula or tramite.acta_recibo.nit_cedula,
        com.numero_rp,
        tramite.mes_cobro,
        tramite.anio_cobro,
    )
    respuesta: dict[str, Any] = {
        "analisis_id": guardado.identificador,
        "version": int(guardado.version or 1),
        "pago_id": tramite.identificador,
        "numero_pago": tramite.numero_pago,
        "naturaleza": tramite.naturaleza.value,
        "total_pago": str(total_pago_comunicacion(com)),
        "tramites_resumen": [
            {
                "identificador": t.identificador,
                "numero_pago": t.numero_pago,
                "naturaleza": t.naturaleza.value,
                "numero_factura": t.comunicacion_obligacion.numero_factura
                or t.relacion_almacen.numero_factura,
                "total_pago": str(total_pago_comunicacion(t.comunicacion_obligacion)),
            }
            for t in guardado.gestion_pagos.tramites
        ],
        "configuracion_autorizacion": a_dict(config_aut),
        "nombres_paquetes": a_dict(nombres),
        "diagnostico": a_dict(diagnostico),
        "archivos_repositorio": [
            os.path.basename(r)
            for r in (expedientes.archivos(carpeta) if carpeta else ())
            if os.path.basename(r).lower().endswith(".pdf")
        ],
    }
    if extra:
        respuesta.update(extra)
    return respuesta


def crear_router_autorizacion_pago(
    buscar: Callable[[str], Any],
    persistir: Callable[[Any], str],
    obtener_expedientes: Callable[[], Expedientes],
    obtener_perfil: Callable[[], PerfilSupervisor | None] = lambda: None,
) -> APIRouter:
    """Construye el router del Paso 7 («Autorización de pago»)."""
    router = APIRouter()

    @router.get("/api/analisis/{clave}/autorizacion-pago")
    def obtener_estado_autorizacion(clave: str, pago_id: str = "") -> dict[str, Any]:
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            if not guardado.gestion_pagos.tramites:
                return {
                    "analisis_id": guardado.identificador,
                    "version": int(guardado.version or 1),
                    "pago_id": "",
                    "tramites_resumen": [],
                    "configuracion_autorizacion": a_dict(
                        guardado.gestion_pagos.configuracion_autorizacion
                    ),
                    "diagnostico": None,
                }
            _, tramite = _buscar_tramite_o_error(guardado, pago_id)
        return _serializar_estado(guardado, obtener_expedientes(), tramite, date.today())

    @router.post("/api/analisis/{clave}/autorizacion-pago/iniciar")
    async def iniciar_tramite_si_no_existe(clave: str, peticion: Request) -> dict[str, Any]:
        """Crea el Pago 1 desde el expediente cuando el usuario entra directo al Paso 7."""
        datos = await leer_cuerpo_json(peticion, admite_vacio=True)
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            gestion = guardado.gestion_pagos
            if gestion.tramites:
                tramite = gestion.tramites[0]
            else:
                verificar_version_esperada(guardado, version_esperada)
                ahora = datetime.now(timezone.utc)
                nuevo = precargar_tramite_pago(
                    guardado.expediente,
                    guardado.informe,
                    guardado.verificacion_entrega,
                    numero_pago=1,
                    hoy=date.today(),
                    ahora=ahora,
                    perfil_supervisor=obtener_perfil(),
                )
                nuevo = replace(nuevo, identificador=f"pago-1-{uuid.uuid4().hex[:6]}")
                guardado.gestion_pagos = replace(
                    gestion,
                    naturaleza_predeterminada=nuevo.naturaleza,
                    tramites=(nuevo,),
                )
                guardado.informe = sincronizar_pagos_en_informe(
                    guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
                )
                persistir_con_version(persistir, guardado, version_esperada)
                tramite = nuevo
        return _serializar_estado(guardado, obtener_expedientes(), tramite, date.today())

    @router.put("/api/analisis/{clave}/autorizacion-pago/configuracion")
    async def guardar_configuracion_autorizacion(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        pago_id = str(datos.get("pago_id") or "").strip()
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            nueva = ConfiguracionAutorizacionPago(
                nombre_subdireccion=str(datos.get("nombre_subdireccion") or "").strip(),
                correo_subdireccion=str(datos.get("correo_subdireccion") or "").strip(),
                nombre_recursos_financieros=str(
                    datos.get("nombre_recursos_financieros") or "Grupo de Recursos Financieros"
                ).strip(),
                correo_recursos_financieros=str(
                    datos.get("correo_recursos_financieros") or ""
                ).strip(),
            )
            guardado.gestion_pagos = replace(
                guardado.gestion_pagos, configuracion_autorizacion=nueva
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            if not guardado.gestion_pagos.tramites:
                return {
                    "analisis_id": guardado.identificador,
                    "version": int(guardado.version or 1),
                    "pago_id": "",
                    "tramites_resumen": [],
                    "configuracion_autorizacion": a_dict(nueva),
                    "diagnostico": None,
                    "aviso": aviso,
                }
            _, tramite = _buscar_tramite_o_error(guardado, pago_id)
            return _serializar_estado(
                guardado,
                obtener_expedientes(),
                tramite,
                date.today(),
                extra={"aviso": aviso},
            )

    @router.post("/api/analisis/{clave}/autorizacion-pago/{pago_id}/documentos")
    async def subir_documentos_autorizacion(
        clave: str,
        pago_id: str,
        archivos: list[UploadFile] = File(...),
        rol: str = "",
    ) -> dict[str, Any]:
        pares: list[tuple[str, bytes]] = []
        for archivo in archivos:
            contenido = await archivo.read()
            if contenido:
                pares.append((archivo.filename or "soporte.pdf", contenido))
        if not pares:
            raise HTTPException(status_code=400, detail="Selecciona al menos un archivo para cargar.")

        rol_limpio = rol.strip()
        if rol_limpio and definicion_rol(rol_limpio) is None:
            raise HTTPException(status_code=400, detail="Tipo de documento no reconocido.")

        expedientes = obtener_expedientes()
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            idx, tramite = _buscar_tramite_o_error(guardado, pago_id)
            carpeta = _carpeta_de(guardado)
            if not carpeta or not expedientes.existe(carpeta):
                carpeta = expedientes.crear()
                guardado.metadatos["carpeta"] = carpeta
            resultado = expedientes.agregar_archivos(carpeta, pares)
            resumen_enriq = {"documentos_procesados": 0, "notas_agregadas": 0}
            if resultado.guardados:
                resumen_enriq = enriquecer_desde_nuevos_archivos(
                    guardado,
                    resultado.guardados,
                    perfil_supervisor=obtener_perfil(),
                    hoy=date.today(),
                    ahora=datetime.now(timezone.utc),
                    pago_id=pago_id,
                )
            # Releer el trámite tras posible enriquecimiento de campos vacíos
            idx, tramite = _buscar_tramite_o_error(guardado, pago_id)
            if rol_limpio:
                nombre_asignado = ""
                if resultado.guardados:
                    nombre_asignado = os.path.basename(resultado.guardados[0])
                elif resultado.ya_cargados:
                    nombre_asignado = resultado.ya_cargados[0].existente
                if nombre_asignado:
                    nuevas_asig = dict(tramite.asignaciones_autorizacion)
                    nuevas_asig[rol_limpio] = nombre_asignado
                    tramite = replace(tramite, asignaciones_autorizacion=nuevas_asig)
                    lista = list(guardado.gestion_pagos.tramites)
                    lista[idx] = tramite
                    guardado.gestion_pagos = replace(guardado.gestion_pagos, tramites=tuple(lista))
            aviso = persistir(guardado)
            return _serializar_estado(
                guardado,
                expedientes,
                tramite,
                date.today(),
                extra={
                    **respuesta_de_carga(resultado),
                    **resumen_enriq,
                    "aviso": aviso,
                },
            )

    @router.get("/api/analisis/{clave}/autorizacion-pago/{pago_id}/paquete.zip")
    def descargar_paquete_zip(clave: str, pago_id: str) -> Response:
        expedientes = obtener_expedientes()
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            _, tramite = _buscar_tramite_o_error(guardado, pago_id)
            carpeta = _carpeta_de(guardado)
            paginas = escanear_paginas_expediente(
                expedientes, carpeta, _tipos_por_nombre(guardado)
            )
            diagnostico = evaluar_autorizacion_pago(
                guardado.expediente,
                guardado.informe,
                tramite,
                paginas,
                guardado.gestion_pagos.configuracion_autorizacion,
                date.today(),
            )
            base = nombre_de_archivo(guardado.numero_proceso or guardado.identificador)
            contenido, nombre_zip = generar_paquete_autorizacion_zip(
                expedientes, carpeta, tramite, diagnostico, base
            )
        return Response(
            content=contenido,
            media_type="application/zip",
            headers={
                "Content-Disposition": disposicion(nombre_zip),
                "X-Es-Borrador": "1" if diagnostico.es_borrador else "0",
                "X-Faltantes": str(len(diagnostico.faltantes)),
                "X-Alertas": str(len(diagnostico.alertas)),
            },
        )

    @router.get("/api/analisis/{clave}/autorizacion-pago/{pago_id}/descargar/{pieza}")
    def descargar_pieza_autorizacion(clave: str, pago_id: str, pieza: str) -> Response:
        pieza_norm = pieza.strip().lower()
        expedientes = obtener_expedientes()
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            _, tramite = _buscar_tramite_o_error(guardado, pago_id)
            carpeta = _carpeta_de(guardado)
            paginas = escanear_paginas_expediente(
                expedientes, carpeta, _tipos_por_nombre(guardado)
            )
            diagnostico = evaluar_autorizacion_pago(
                guardado.expediente,
                guardado.informe,
                tramite,
                paginas,
                guardado.gestion_pagos.configuracion_autorizacion,
                date.today(),
            )
            com = tramite.comunicacion_obligacion
            nombres = construir_nombres_paquetes_secop(
                com.numero_factura or tramite.relacion_almacen.numero_factura,
                com.nit_cedula or tramite.acta_recibo.nit_cedula,
                com.numero_rp,
                tramite.mes_cobro,
                tramite.anio_cobro,
            )
            base = nombre_de_archivo(guardado.numero_proceso or guardado.identificador)

            if pieza_norm in ("fv", "gf", "gc"):
                grupo = GrupoPaqueteAutorizacion(pieza_norm)
                pdf_bytes, total_pags = ensamblar_pdf_grupo(
                    expedientes, carpeta, diagnostico, grupo
                )
                if not pdf_bytes:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Aún no hay documentos cargados para armar el paquete {pieza_norm.upper()}.",
                    )
                nombre_out = {"fv": nombres.fv, "gf": nombres.gf, "gc": nombres.gc}[pieza_norm]
                return Response(
                    content=pdf_bytes,
                    media_type="application/pdf",
                    headers={
                        "Content-Disposition": disposicion(nombre_out),
                        "X-Total-Paginas": str(total_pags),
                    },
                )

            if pieza_norm == "grf-f-089":
                with tempfile.TemporaryDirectory() as tmp:
                    ruta = os.path.join(tmp, f"GRF-F-089_Pago_{tramite.numero_pago}_{base}.docx")
                    generar_grf_f_089(com, ruta, por_confirmar=tramite.campos_por_confirmar)
                    with open(ruta, "rb") as f:
                        contenido = f.read()
                return Response(
                    content=contenido,
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={
                        "Content-Disposition": disposicion(
                            f"GRF-F-089_Pago_{tramite.numero_pago}_{base}.docx"
                        )
                    },
                )

            if pieza_norm == "correo-docx":
                with tempfile.TemporaryDirectory() as tmp:
                    ruta = os.path.join(
                        tmp, f"Correo_Autorizacion_Pago_{tramite.numero_pago}_{base}.docx"
                    )
                    generar_correo_autorizacion_docx(diagnostico.correos, ruta)
                    with open(ruta, "rb") as f:
                        contenido = f.read()
                return Response(
                    content=contenido,
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={
                        "Content-Disposition": disposicion(
                            f"Correo_Autorizacion_Pago_{tramite.numero_pago}_{base}.docx"
                        )
                    },
                )

            if pieza_norm == "correo-txt":
                texto = generar_correo_autorizacion_txt(diagnostico.correos)
                return Response(
                    content=texto.encode("utf-8"),
                    media_type="text/plain; charset=utf-8",
                    headers={
                        "Content-Disposition": disposicion(
                            f"Correo_Autorizacion_Pago_{tramite.numero_pago}_{base}.txt"
                        )
                    },
                )

        raise HTTPException(status_code=404, detail="Pieza de descarga no reconocida.")

    return router
