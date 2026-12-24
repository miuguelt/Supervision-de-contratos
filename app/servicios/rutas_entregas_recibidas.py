"""Helpers compartidos y rutas FastAPI de recibidas de entrega (supervisor)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from app.dominio.entrega_elementos import (
    anular_recibida,
    asegurar_recibida_en_curso,
    finalizar_recibida,
    reabrir_recibida,
    recibida_en_curso,
    registrar_partida_recibida,
    registrar_verificacion_elemento,
)
from app.dominio.modelos import EstadoElementoEntrega
from app.dominio.normalizacion import a_decimal
from app.servicios.entrega import guardar_firma_data_url
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    persistir_con_version,
    verificar_version_esperada,
)


def aplicar_verificacion_datos(
    guardado: Any,
    elemento_id: str,
    datos: dict[str, Any],
    *,
    verificador: str,
    via_publica: bool,
) -> None:
    estado_bruto = datos.get("estado")
    estado_obj: EstadoElementoEntrega | None = None
    if estado_bruto not in (None, ""):
        try:
            estado_obj = EstadoElementoEntrega(str(estado_bruto).strip().lower())
        except ValueError as error:
            raise HTTPException(status_code=400, detail="El estado indicado no es válido.") from error
    cantidad_raw = datos.get("cantidad_recibida")
    cantidad_recibida: Decimal | None = None
    if cantidad_raw not in (None, ""):
        cantidad_recibida = a_decimal(cantidad_raw)
        if cantidad_recibida is None:
            raise HTTPException(status_code=400, detail="La cantidad recibida no es válida.")
    observacion = datos.get("observacion")
    obs_texto = str(observacion) if observacion is not None else None
    ahora = datetime.now(timezone.utc)
    try:
        guardado.verificacion_entrega = registrar_verificacion_elemento(
            guardado.verificacion_entrega, elemento_id,
            estado=estado_obj, cantidad_recibida=cantidad_recibida, observacion=obs_texto,
            verificador=verificador, ahora=ahora, via_publica=via_publica,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409 if "cerrada" in str(error) else 400, detail=str(error)) from error


def aplicar_partida_recibida(
    guardado: Any, datos: dict[str, Any], *, verificador: str, via_publica: bool
) -> None:
    elemento_id = str(datos.get("elemento_id") or "").strip()
    if not elemento_id:
        raise HTTPException(status_code=400, detail="Debes indicar el elemento a recibir.")
    cantidad_raw = datos.get("cantidad")
    cantidad = a_decimal(cantidad_raw) if cantidad_raw not in (None, "") else Decimal(0)
    if cantidad is None:
        raise HTTPException(status_code=400, detail="La cantidad ingresada no es válida.")
    observacion = datos.get("observacion")
    obs_texto = str(observacion) if observacion is not None else None
    ahora = datetime.now(timezone.utc)
    try:
        guardado.verificacion_entrega = registrar_partida_recibida(
            guardado.verificacion_entrega, elemento_id, cantidad=cantidad,
            observacion=obs_texto, verificador=verificador, via_publica=via_publica,
            permitir_excedente=bool(datos.get("permitir_excedente")),
            recibida_id=f"rec-{uuid.uuid4().hex[:8]}",
            recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
            ahora=ahora,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        mensaje = str(error)
        codigo = 409 if ("cerrada" in mensaje or "supera lo contratado" in mensaje) else 400
        raise HTTPException(status_code=codigo, detail=mensaje) from error


def aplicar_finalizacion_recibida(
    guardado: Any,
    datos: dict[str, Any],
    *,
    verificador_defecto: str,
    expedientes: Any,
    carpeta: str,
) -> None:
    actual = recibida_en_curso(guardado.verificacion_entrega)
    if actual is None:
        raise HTTPException(status_code=400, detail="No hay una recibida en curso para finalizar.")
    firma_recibe_archivo: str | None = None
    firma_entrega_archivo: str | None = None
    firma_recibe_url = str(datos.get("firma_recibe_data_url") or "").strip()
    firma_entrega_url = str(datos.get("firma_entrega_data_url") or "").strip()
    try:
        if firma_recibe_url:
            firma_recibe_archivo = guardar_firma_data_url(
                expedientes, carpeta, recibida_id=actual.identificador, rol="recibe", data_url=firma_recibe_url
            )
        if firma_entrega_url:
            firma_entrega_archivo = guardar_firma_data_url(
                expedientes, carpeta, recibida_id=actual.identificador, rol="entrega", data_url=firma_entrega_url
            )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    recibido_por = datos.get("recibido_por")
    entregado_por = datos.get("entregado_por")
    numero_remision = datos.get("numero_remision")
    observacion = datos.get("observacion")
    recibe_final = str(recibido_por) if recibido_por not in (None, "") else (actual.recibido_por or verificador_defecto)
    try:
        guardado.verificacion_entrega = finalizar_recibida(
            guardado.verificacion_entrega, actual.identificador,
            recibido_por=recibe_final,
            entregado_por=str(entregado_por) if entregado_por is not None else None,
            numero_remision=str(numero_remision) if numero_remision is not None else None,
            observacion=str(observacion) if observacion is not None else None,
            firma_recibe_archivo=firma_recibe_archivo,
            firma_entrega_archivo=firma_entrega_archivo,
            ahora=datetime.now(timezone.utc),
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        mensaje = str(error)
        raise HTTPException(status_code=409 if "cerrada" in mensaje else 400, detail=mensaje) from error


def crear_router_entregas_recibidas(
    *,
    candado_entregas: Any,
    buscar_analisis: Callable[[str], Any],
    obtener_expedientes: Callable[[], Any],
    carpeta_del_analisis: Callable[[Any], str],
    nombre_supervisor_defecto: Callable[[Any], str],
    persistir: Callable[[Any], str],
    serializar_entrega_privada: Callable[[Any, Request, str], dict[str, Any]],
) -> APIRouter:
    """Construye el router de recibidas de entrega para el supervisor."""
    router = APIRouter()

    @router.post("/api/analisis/{clave}/entrega/recibidas")
    async def asegurar_o_actualizar_recibida_supervisor(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        with candado_entregas:
            guardado = buscar_analisis(clave)
            recibido_por = str(datos.get("recibido_por") or "").strip() or nombre_supervisor_defecto(guardado)
            try:
                guardado.verificacion_entrega, _ = asegurar_recibida_en_curso(
                    guardado.verificacion_entrega,
                    recibida_id=f"rec-{uuid.uuid4().hex[:8]}",
                    recibido_por=recibido_por,
                    entregado_por=str(datos.get("entregado_por") or ""),
                    numero_remision=str(datos.get("numero_remision") or ""),
                    observacion=str(datos.get("observacion") or ""),
                    via_publica=False,
                    recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
                    ahora=datetime.now(timezone.utc),
                )
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            aviso = persistir(guardado)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.patch("/api/analisis/{clave}/entrega/recibidas/partida")
    async def registrar_partida_supervisor(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificador = str(datos.get("verificado_por") or "").strip() or nombre_supervisor_defecto(guardado)
            aplicar_partida_recibida(guardado, datos, verificador=verificador, via_publica=False)
            aviso = persistir(guardado)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.post("/api/analisis/{clave}/entrega/recibidas/finalizar")
    async def finalizar_recibida_supervisor(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            aplicar_finalizacion_recibida(
                guardado, datos, verificador_defecto=nombre_supervisor_defecto(guardado),
                expedientes=obtener_expedientes(), carpeta=carpeta_del_analisis(guardado),
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.post("/api/analisis/{clave}/entrega/recibidas/{recibida_id}/reabrir")
    def reabrir_recibida_supervisor(clave: str, recibida_id: str, peticion: Request) -> dict[str, Any]:
        with candado_entregas:
            guardado = buscar_analisis(clave)
            try:
                guardado.verificacion_entrega = reabrir_recibida(
                    guardado.verificacion_entrega, recibida_id, ahora=datetime.now(timezone.utc)
                )
            except KeyError as error:
                raise HTTPException(status_code=404, detail=str(error)) from error
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            aviso = persistir(guardado)
            return serializar_entrega_privada(guardado, peticion, aviso)

    @router.post("/api/analisis/{clave}/entrega/recibidas/{recibida_id}/anular")
    async def anular_recibida_supervisor(clave: str, recibida_id: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion, admite_vacio=True)
        version_esperada = extraer_version_esperada(datos)
        with candado_entregas:
            guardado = buscar_analisis(clave)
            verificar_version_esperada(guardado, version_esperada)
            try:
                guardado.verificacion_entrega = anular_recibida(
                    guardado.verificacion_entrega, recibida_id,
                    motivo=str(datos.get("motivo") or ""),
                    responsable=nombre_supervisor_defecto(guardado),
                    ahora=datetime.now(timezone.utc),
                )
            except KeyError as error:
                raise HTTPException(status_code=404, detail=str(error)) from error
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return serializar_entrega_privada(guardado, peticion, aviso)

    return router
