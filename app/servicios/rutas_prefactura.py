"""Rutas FastAPI para el reporte Excel de ítems del contrato y validación de prefacturas."""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Callable

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from app.adaptadores.serializacion import a_dict, desde_dict
from app.dominio.completitud_pago import actualizar_derivados
from app.dominio.reporte_items import consolidar_items_contrato
from app.dominio.tramite_pago import (
    PerfilSupervisor,
    precargar_tramite_pago,
    sincronizar_pagos_en_informe,
)
from app.dominio.validacion_prefactura import (
    DatosPrefactura,
    validar_prefactura,
)
from app.servicios.extraccion_prefactura import extraer_prefactura_pdf
from app.servicios.generador_excel_items import (
    generar_excel_items_contrato,
    generar_excel_validacion_prefactura,
)
from app.servicios.descargas import disposicion
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    persistir_con_version,
    verificar_version_esperada,
)
from app.servicios.rutas_pagos import _serializar_gestion
from app.servicios.sincronia import CANDADO_ANALISIS

_MEDIA_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _limpiar_campos_diligenciados(datos: DatosPrefactura) -> DatosPrefactura:
    """Quita de ``campos_sin_verificar`` los campos que el supervisor ya diligenció."""
    pendientes: list[str] = []
    for campo in datos.campos_sin_verificar:
        if campo == "numero_prefactura" and datos.numero_prefactura.strip():
            continue
        if campo == "nit_emisor" and datos.nit_emisor.strip():
            continue
        if campo == "nit_adquirente" and datos.nit_adquirente.strip():
            continue
        if campo == "referencia_contrato" and datos.referencia_contrato.strip():
            continue
        if campo == "total" and datos.total is not None:
            continue
        if campo == "items" and datos.items:
            continue
        pendientes.append(campo)
    return replace(datos, campos_sin_verificar=tuple(pendientes))


def crear_router_prefactura(
    *,
    buscar: Callable[[str], Any],
    persistir: Callable[[Any], str],
    nombre_seguro: Callable[[str], str],
    obtener_perfil: Callable[[], PerfilSupervisor | None] = lambda: None,
) -> APIRouter:
    """Crea el router del reporte Excel de ítems y validación de prefacturas PDF."""
    router = APIRouter()

    @router.get("/api/analisis/{clave}/items.xlsx")
    def descargar_items_excel(clave: str) -> Response:
        guardado = buscar(clave)
        resumen = consolidar_items_contrato(
            guardado.expediente, guardado.informe, guardado.bitacora
        )
        contenido = generar_excel_items_contrato(resumen)
        etiqueta = resumen.numero_contrato or guardado.numero_proceso or clave
        nombre_archivo = f"Items_contrato_{etiqueta}.xlsx"
        return Response(
            content=contenido,
            media_type=_MEDIA_XLSX,
            headers={
                "Content-Disposition": disposicion(nombre_archivo),
                "X-Total-Items": str(len(resumen.filas)),
                "X-Items-Sin-Precio": str(resumen.items_sin_precio),
            },
        )

    @router.post("/api/analisis/{clave}/prefacturas/validar")
    async def validar_prefactura_subida(
        clave: str,
        archivo: UploadFile = File(...),
        pago_id: str = Form(""),
        recibida_id: str = Form(""),
    ) -> dict[str, Any]:
        nombre_original = (archivo.filename or "prefactura.pdf").strip()
        if not nombre_original.lower().endswith(".pdf"):
            raise HTTPException(
                status_code=400,
                detail="Debes adjuntar un archivo en formato PDF (.pdf).",
            )
        contenido = await archivo.read()
        if not contenido:
            raise HTTPException(
                status_code=400,
                detail="El archivo PDF de la prefactura está vacío.",
            )

        with tempfile.TemporaryDirectory() as tmp:
            ruta_pdf = os.path.join(tmp, nombre_seguro(nombre_original) or "prefactura.pdf")
            if not ruta_pdf.lower().endswith(".pdf"):
                ruta_pdf = f"{ruta_pdf}.pdf"
            with open(ruta_pdf, "wb") as salida:
                salida.write(contenido)
            try:
                datos = extraer_prefactura_pdf(ruta_pdf, nombre_archivo=nombre_original)
            except ValueError as error:
                raise HTTPException(
                    status_code=400,
                    detail=f"No se pudo leer el PDF de la prefactura: {error}",
                ) from error

        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            validacion_id = f"pf-{uuid.uuid4().hex[:8]}"
            resultado = validar_prefactura(
                identificador=validacion_id,
                datos=datos,
                expediente=guardado.expediente,
                informe=guardado.informe,
                bitacora=guardado.bitacora,
                gestion_pagos=guardado.gestion_pagos,
                verificacion_entrega=guardado.verificacion_entrega,
                ahora=datetime.now(timezone.utc),
                pago_id=pago_id.strip(),
                recibida_id=recibida_id.strip(),
            )
            nuevas = (resultado, *guardado.gestion_pagos.validaciones_prefactura)
            guardado.gestion_pagos = replace(
                guardado.gestion_pagos, validaciones_prefactura=nuevas
            )
            aviso = persistir(guardado)
        return {
            "version": int(guardado.version or 1),
            "validacion": a_dict(resultado),
            "validaciones_prefactura": [a_dict(v) for v in nuevas],
            "aviso": aviso,
        }

    @router.put("/api/analisis/{clave}/prefacturas/{validacion_id}")
    def actualizar_y_revalidar_prefactura(
        clave: str,
        validacion_id: str,
        cuerpo: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = cuerpo or {}
        version_esperada = extraer_version_esperada(payload)
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            previas = guardado.gestion_pagos.validaciones_prefactura
            indice = next(
                (i for i, v in enumerate(previas) if v.identificador == validacion_id),
                -1,
            )
            if indice < 0:
                raise HTTPException(
                    status_code=404,
                    detail="No se encontró la validación de prefactura indicada.",
                )
            previa = previas[indice]
            if isinstance(payload.get("datos"), dict):
                datos_nuevos = desde_dict(DatosPrefactura, payload["datos"])
                if datos_nuevos is None:
                    raise HTTPException(
                        status_code=400,
                        detail="Los datos corregidos de la prefactura no son válidos.",
                    )
                datos_nuevos = replace(
                    _limpiar_campos_diligenciados(datos_nuevos),
                    archivo=datos_nuevos.archivo or previa.datos.archivo,
                    origen_lectura="revision_manual",
                )
            else:
                datos_nuevos = previa.datos

            pago_id = str(payload.get("pago_id", previa.pago_id) or "").strip()
            recibida_id = str(payload.get("recibida_id", previa.recibida_id) or "").strip()
            resultado = validar_prefactura(
                identificador=previa.identificador,
                datos=datos_nuevos,
                expediente=guardado.expediente,
                informe=guardado.informe,
                bitacora=guardado.bitacora,
                gestion_pagos=guardado.gestion_pagos,
                verificacion_entrega=guardado.verificacion_entrega,
                ahora=datetime.now(timezone.utc),
                pago_id=pago_id,
                recibida_id=recibida_id,
            )
            lista = list(previas)
            lista[indice] = resultado
            nuevas = tuple(lista)
            guardado.gestion_pagos = replace(
                guardado.gestion_pagos, validaciones_prefactura=nuevas
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
        return {
            "version": int(guardado.version or 1),
            "validacion": a_dict(resultado),
            "validaciones_prefactura": [a_dict(v) for v in nuevas],
            "aviso": aviso,
        }

    @router.delete("/api/analisis/{clave}/prefacturas/{validacion_id}")
    def eliminar_validacion_prefactura(
        clave: str, validacion_id: str, version_esperada: str | None = None
    ) -> dict[str, Any]:
        ver = (
            extraer_version_esperada({"version_esperada": version_esperada})
            if version_esperada is not None
            else None
        )
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, ver)
            previas = guardado.gestion_pagos.validaciones_prefactura
            nuevas = tuple(v for v in previas if v.identificador != validacion_id)
            if len(nuevas) == len(previas):
                raise HTTPException(
                    status_code=404,
                    detail="No se encontró la validación de prefactura indicada.",
                )
            guardado.gestion_pagos = replace(
                guardado.gestion_pagos, validaciones_prefactura=nuevas
            )
            aviso = persistir_con_version(persistir, guardado, ver)
        return {
            "version": int(guardado.version or 1),
            "eliminada": validacion_id,
            "validaciones_prefactura": [a_dict(v) for v in nuevas],
            "aviso": aviso,
        }

    @router.get("/api/analisis/{clave}/prefacturas/{validacion_id}/comparativo.xlsx")
    def descargar_comparativo_prefactura(clave: str, validacion_id: str) -> Response:
        guardado = buscar(clave)
        resultado = next(
            (
                v
                for v in guardado.gestion_pagos.validaciones_prefactura
                if v.identificador == validacion_id
            ),
            None,
        )
        if resultado is None:
            raise HTTPException(
                status_code=404,
                detail="No se encontró la validación de prefactura indicada.",
            )
        contenido = generar_excel_validacion_prefactura(resultado, guardado.expediente)
        etiqueta = resultado.datos.numero_prefactura or validacion_id
        nombre_archivo = f"Comparativo_prefactura_{etiqueta}.xlsx"
        return Response(
            content=contenido,
            media_type=_MEDIA_XLSX,
            headers={"Content-Disposition": disposicion(nombre_archivo)},
        )

    @router.post("/api/analisis/{clave}/prefacturas/{validacion_id}/aplicar-a-pago")
    def aplicar_prefactura_a_pago(
        clave: str,
        validacion_id: str,
        cuerpo: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = cuerpo or {}
        version_esperada = extraer_version_esperada(payload)
        pago_id_solicitado = str(payload.get("pago_id") or "").strip()
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            resultado = next(
                (
                    v
                    for v in guardado.gestion_pagos.validaciones_prefactura
                    if v.identificador == validacion_id
                ),
                None,
            )
            if resultado is None:
                raise HTTPException(
                    status_code=404,
                    detail="No se encontró la validación de prefactura indicada.",
                )
            datos_pf = resultado.datos
            gestion = guardado.gestion_pagos
            ahora = datetime.now(timezone.utc)
            hoy = date.today()
            tramites = list(gestion.tramites)
            idx_destino = -1
            if pago_id_solicitado:
                idx_destino = next(
                    (i for i, t in enumerate(tramites) if t.identificador == pago_id_solicitado),
                    -1,
                )
            elif tramites:
                idx_destino = 0

            if idx_destino < 0:
                siguiente = max((t.numero_pago for t in tramites), default=0) + 1
                destino = precargar_tramite_pago(
                    guardado.expediente,
                    guardado.informe,
                    guardado.verificacion_entrega,
                    numero_pago=siguiente,
                    hoy=hoy,
                    ahora=ahora,
                    perfil_supervisor=obtener_perfil(),
                    otros_pagos=gestion.tramites,
                )
                destino = replace(destino, identificador=f"pago-{siguiente}-{uuid.uuid4().hex[:6]}")
                tramites.append(destino)
                idx_destino = len(tramites) - 1

            actual = tramites[idx_destino]
            numero_factura = (datos_pf.numero_prefactura or "").strip()
            valor_antes_iva = (
                datos_pf.subtotal
                if datos_pf.subtotal is not None
                else actual.comunicacion_obligacion.valor_antes_iva
            )
            valor_iva = (
                datos_pf.iva
                if datos_pf.iva is not None
                else actual.comunicacion_obligacion.valor_iva
            )
            valor_total = (
                datos_pf.total
                if datos_pf.total is not None
                else (valor_antes_iva + valor_iva if valor_antes_iva is not None else actual.acta_recibo.valor_total)
            )
            com = replace(
                actual.comunicacion_obligacion,
                numero_factura=numero_factura or actual.comunicacion_obligacion.numero_factura,
                valor_antes_iva=valor_antes_iva if valor_antes_iva is not None else Decimal("0"),
                valor_iva=valor_iva if valor_iva is not None else Decimal("0"),
            )
            rel = replace(
                actual.relacion_almacen,
                numero_factura=numero_factura or actual.relacion_almacen.numero_factura,
                fecha_factura=datos_pf.fecha or actual.relacion_almacen.fecha_factura,
                iva=valor_iva if valor_iva is not None else actual.relacion_almacen.iva,
            )
            acta = replace(
                actual.acta_recibo,
                valor_total=valor_total if valor_total is not None else actual.acta_recibo.valor_total,
            )
            actualizado = replace(
                actual,
                factura_seleccionada=numero_factura or actual.factura_seleccionada,
                comunicacion_obligacion=com,
                relacion_almacen=rel,
                acta_recibo=acta,
                actualizado_en=ahora,
                # La prefactura respalda el valor: deja de ser una propuesta del sistema.
                campos_por_confirmar=tuple(
                    clave
                    for clave in actual.campos_por_confirmar
                    if clave not in ("valor_antes_iva", "valor_acta")
                    or datos_pf.subtotal is None
                ),
            )
            actualizado = actualizar_derivados(actual, actualizado)
            tramites[idx_destino] = actualizado
            guardado.gestion_pagos = replace(gestion, tramites=tuple(tramites))
            guardado.informe = sincronizar_pagos_en_informe(
                guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            respuesta = _serializar_gestion(
                guardado,
                hoy,
                aviso,
                perfil_supervisor=obtener_perfil(),
                informe_sincronizado=True,
            )
            respuesta["tramite_aplicado_id"] = actualizado.identificador
            return respuesta

    return router
