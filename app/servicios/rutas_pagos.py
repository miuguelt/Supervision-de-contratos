"""Rutas FastAPI del Paso 6 (Trámite de pago), formatos originales e instructivos 2026."""

from __future__ import annotations

import io
import os
import tempfile
import uuid
import zipfile
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

from app.adaptadores.serializacion import a_dict, desde_dict
from app.dominio.completitud_pago import (
    actualizar_derivados,
    completar_vacios,
    conservar_por_confirmar,
    contexto_del_pago,
    evaluar_completitud,
    pendientes_gil_f_010,
    pendientes_grf_f_087,
    pendientes_grf_f_089,
)
from app.dominio.modelos import EstadoTramiteModificacion, TipoModificacion
from app.dominio.modificaciones import CATALOGO_MODIFICACIONES, analizar_viabilidad_modificacion
from app.dominio.tramite_pago import (
    CodigoHitoPago,
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    EstadoHitoPago,
    EstadoHitoRegistro,
    GestionPagosContrato,
    NaturalezaContratoPago,
    PerfilSupervisor,
    TipoPago,
    TramitePago,
    VerificacionVigenciaDocumento,
    calcular_saldo_acumulado_pagos,
    construir_correos_tramite_pago,
    construir_nombres_paquetes_secop,
    evaluar_plazo_siif,
    evaluar_requisitos_paquetes,
    inferir_naturaleza_contrato,
    precargar_tramite_pago,
    sincronizar_pagos_en_informe,
    total_pago_comunicacion,
    valor_vigente_contrato,
)
from app.dominio.tramite_pago_catalogos import (
    CAMPOS_COMPARTIDOS,
    DATOS_CGAO_PREDETERMINADOS,
    GUIA_REGISTRO_SIIF,
    GUIAS_HITOS_PAGO,
    TIPOS_ADQUISICION_GIL010,
    TIPOS_ENTREGA_GIL010,
    TIPOS_MOVIMIENTO_GRF087,
)
from app.servicios.descargas import disposicion, nombre_de_archivo
from app.servicios.generador_formatos_pago import (
    ensamblar_paquete_pdf,
    generar_gil_f_010,
    generar_grf_f_087,
    generar_grf_f_089,
)
from app.servicios.peticiones import leer_cuerpo_json
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    persistir_con_version,
    verificar_version_esperada,
)
from app.servicios.sincronia import CANDADO_ANALISIS

_INSTRUCTIVOS_PERMITIDOS: dict[str, tuple[str, str, str]] = {
    "registro-siif": (
        os.path.join("doc", "Formatos", "Instructivo Registro Supervisor SIIF Nacion.pdf"),
        "Instructivo_Registro_Supervisor_SIIF_Nacion.pdf",
        "Instructivo Registro Supervisor SIIF Nación",
    ),
    "tramite-pagos-2026": (
        os.path.join("doc", "Formatos", "Instructivo Tramite Pagos Bienes y Servicios - 2026.pdf"),
        "Instructivo_Tramite_Pagos_Bienes_y_Servicios_2026.pdf",
        "Instructivo Trámite de Pagos Bienes y Servicios 2026",
    ),
}



def instructivos_disponibles() -> list[dict[str, str]]:
    """Instructivos que hay en este servidor: los PDF no viajan en Git ni en la imagen."""
    return [
        {"slug": slug, "titulo": titulo}
        for slug, (ruta, _, titulo) in _INSTRUCTIVOS_PERMITIDOS.items()
        if os.path.isfile(ruta)
    ]


# Datos que «Aplicar fuentes» reescribe con la factura y las recibidas elegidas.
_CLAVES_DE_FUENTES = frozenset(
    {"valor_antes_iva", "valor_acta", "cantidad_consumo", "cantidad_devolutivos"}
)

_MEDIA_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_MEDIA_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _otros_pagos(guardado, pago_id: str) -> tuple[TramitePago, ...]:
    return tuple(t for t in guardado.gestion_pagos.tramites if t.identificador != pago_id)


def _resumen_tramite(guardado, tramite: TramitePago, hoy: date) -> dict[str, Any]:
    com = tramite.comunicacion_obligacion
    factura = com.numero_factura or tramite.relacion_almacen.numero_factura
    nit = com.nit_cedula or tramite.acta_recibo.nit_cedula
    nombres = construir_nombres_paquetes_secop(
        factura, nit, com.numero_rp, tramite.mes_cobro, tramite.anio_cobro
    )
    plazo_siif = evaluar_plazo_siif(
        tramite.fecha_recepcion_factura_siif, tramite.factura_aprobada_siif, hoy
    )
    requisitos = evaluar_requisitos_paquetes(tramite, hoy)
    valor_contrato = valor_vigente_contrato(guardado.expediente, guardado.informe)
    correos = construir_correos_tramite_pago(tramite, hoy, valor_contrato)
    completitud = evaluar_completitud(
        tramite,
        contexto_del_pago(
            guardado.expediente,
            guardado.informe,
            _otros_pagos(guardado, tramite.identificador),
        ),
    )
    por_confirmar = tramite.campos_por_confirmar
    return {
        "tramite": a_dict(tramite),
        "total_pago": str(total_pago_comunicacion(com)),
        "plazo_siif": a_dict(plazo_siif),
        "nombres_paquetes": a_dict(nombres),
        "requisitos_paquetes": a_dict(requisitos),
        "correos": a_dict(correos),
        "pendientes": {
            "gil_f_010": list(pendientes_gil_f_010(tramite.acta_recibo, por_confirmar)),
            "grf_f_087": list(pendientes_grf_f_087(tramite.relacion_almacen, por_confirmar)),
            "grf_f_089": list(
                pendientes_grf_f_089(tramite.comunicacion_obligacion, por_confirmar)
            ),
        },
        "completitud": a_dict(completitud),
    }


def _modificacion_pendiente_de_formalizar(guardado) -> dict[str, str] | None:
    """Informa al Paso 6 si hay una adición en solicitud previa que aún no suma al valor vigente."""
    detalle = getattr(guardado.informe, "detalle_modificacion", None)
    if (
        detalle is None
        or not detalle.activa
        or detalle.estado_tramite is not EstadoTramiteModificacion.SOLICITUD_PREVIA
        or detalle.tipo not in (TipoModificacion.ADICION_VALOR, TipoModificacion.ADICION_Y_PRORROGA)
    ):
        return None
    diagnostico = analizar_viabilidad_modificacion(guardado.expediente, guardado.informe, detalle)
    if diagnostico.valor_modificacion <= 0:
        return None
    return {
        "tipo": detalle.tipo.value,
        "nombre": CATALOGO_MODIFICACIONES[detalle.tipo].nombre,
        "valor": str(diagnostico.valor_modificacion),
    }


def _serializar_gestion(
    guardado,
    hoy: date,
    aviso: str = "",
    perfil_supervisor: PerfilSupervisor | None = None,
    informe_sincronizado: bool = False,
) -> dict[str, Any]:
    gestion = guardado.gestion_pagos
    naturaleza_sugerida = inferir_naturaleza_contrato(guardado.expediente, guardado.informe)
    saldo = calcular_saldo_acumulado_pagos(
        guardado.expediente, guardado.informe, gestion.tramites
    )
    mod_pendiente = _modificacion_pendiente_de_formalizar(guardado)
    facturas_exp = [
        {
            "numero": f.numero,
            "fecha": f.fecha.isoformat() if f.fecha else "",
            "valor": str(f.valor) if f.valor is not None else "",
            "subtotal": str(f.subtotal) if f.subtotal is not None else "",
            "iva": str(f.iva) if f.iva is not None else "",
        }
        for f in guardado.expediente.facturas
    ]
    recibidas_ent = [
        {
            "identificador": r.identificador,
            "numero": r.numero,
            "estado": r.estado.value,
            "numero_remision": r.numero_remision,
            "total_partidas": len(r.partidas),
        }
        for r in guardado.verificacion_entrega.recibidas
        if r.anulada_en is None
    ]
    detalle_mod = getattr(guardado.informe, "detalle_modificacion", None)
    hallazgos_altos = sum(
        1
        for h in (guardado.hallazgos or ())
        if getattr(getattr(h, "severidad", None), "value", getattr(h, "severidad", "")) == "alta"
    )
    estado_radicacion = {
        "garantias_registradas": len(getattr(guardado.informe, "garantias", ()) or ()),
        "pendientes_informe": len(guardado.informe.pendientes()) if guardado.informe else 0,
        "hallazgos_altos": hallazgos_altos,
        "elementos_entrega_total": len(getattr(guardado.verificacion_entrega, "elementos", ()) or ()),
        "recibidas_activas": len(recibidas_ent),
        "modificacion_activa": bool(detalle_mod is not None and detalle_mod.activa),
        "modificacion_formalizada": bool(
            detalle_mod is not None
            and detalle_mod.activa
            and detalle_mod.estado_tramite is EstadoTramiteModificacion.FORMALIZADA
        ),
    }
    respuesta = {
        "analisis_id": guardado.identificador,
        "version": int(guardado.version or 1),
        "naturaleza_sugerida": naturaleza_sugerida.value,
        "naturaleza_predeterminada": gestion.naturaleza_predeterminada.value,
        "siif_registrado_supervisor": gestion.siif_registrado_supervisor,
        "tramites": [_resumen_tramite(guardado, t, hoy) for t in gestion.tramites],
        "saldo_acumulado": a_dict(saldo),
        "modificacion_pendiente": mod_pendiente,
        "estado_radicacion": estado_radicacion,
        "validaciones_prefactura": [a_dict(v) for v in gestion.validaciones_prefactura],
        "facturas_expediente": facturas_exp,
        "recibidas_entrega": recibidas_ent,
        "perfil_supervisor": a_dict(perfil_supervisor or PerfilSupervisor()),
        "informe_sincronizado": informe_sincronizado,
        "catalogos": {
            "datos_cgao": DATOS_CGAO_PREDETERMINADOS,
            "tipos_adquisicion": list(TIPOS_ADQUISICION_GIL010),
            "tipos_entrega": list(TIPOS_ENTREGA_GIL010),
            "tipos_movimiento": {str(k): v for k, v in TIPOS_MOVIMIENTO_GRF087.items()},
            "campos_compartidos": [list(destinos) for destinos in CAMPOS_COMPARTIDOS],
            "guia_registro_siif": a_dict(GUIA_REGISTRO_SIIF),
            "guias_hitos": a_dict(GUIAS_HITOS_PAGO),
        },
        "instructivos": instructivos_disponibles(),
    }
    if aviso:
        respuesta["aviso"] = aviso
    return respuesta


def _buscar_tramite(guardado, pago_id: str) -> tuple[int, TramitePago]:
    for idx, tramite in enumerate(guardado.gestion_pagos.tramites):
        if tramite.identificador == pago_id:
            return idx, tramite
    raise HTTPException(status_code=404, detail="No se encontró el trámite de pago indicado.")


def _ajustar_hito_almacen(
    hitos: tuple[EstadoHitoRegistro, ...],
    naturaleza: NaturalezaContratoPago,
) -> tuple[EstadoHitoRegistro, ...]:
    if not hitos:
        estado_alm = (
            EstadoHitoPago.NO_APLICA
            if naturaleza == NaturalezaContratoPago.SERVICIOS
            else EstadoHitoPago.PENDIENTE
        )
        return tuple(
            EstadoHitoRegistro(
                codigo=h.value,
                estado=estado_alm if h == CodigoHitoPago.INGRESO_ALMACEN else EstadoHitoPago.PENDIENTE,
            )
            for h in CodigoHitoPago
        )
    resultado = []
    for reg in hitos:
        if reg.codigo == CodigoHitoPago.INGRESO_ALMACEN.value:
            if naturaleza == NaturalezaContratoPago.SERVICIOS and reg.estado == EstadoHitoPago.PENDIENTE:
                reg = replace(reg, estado=EstadoHitoPago.NO_APLICA)
            elif naturaleza != NaturalezaContratoPago.SERVICIOS and reg.estado == EstadoHitoPago.NO_APLICA:
                reg = replace(reg, estado=EstadoHitoPago.PENDIENTE)
        resultado.append(reg)
    return tuple(resultado)


def _aplicar_actualizacion(actual: TramitePago, datos: dict[str, Any], ahora: datetime) -> TramitePago:
    naturaleza = actual.naturaleza
    if "naturaleza" in datos:
        leida = desde_dict(NaturalezaContratoPago, datos["naturaleza"])
        if leida is None:
            raise HTTPException(status_code=400, detail="Naturaleza del contrato no válida.")
        naturaleza = leida

    try:
        anio_cobro = int(datos.get("anio_cobro") or actual.anio_cobro)
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=400, detail="El año de cobro debe ser un número.") from error

    tipo_pago = actual.tipo_pago
    if "tipo_pago" in datos:
        leido = desde_dict(TipoPago, datos["tipo_pago"])
        if leido is None:
            raise HTTPException(status_code=400, detail="Tipo de pago no válido.")
        tipo_pago = leido

    hitos = actual.hitos
    if "hitos" in datos and isinstance(datos["hitos"], list):
        hitos = tuple(
            h for h in (desde_dict(EstadoHitoRegistro, item) for item in datos["hitos"]) if h is not None
        )
    hitos = _ajustar_hito_almacen(hitos, naturaleza)

    fecha_siif = actual.fecha_recepcion_factura_siif
    if "fecha_recepcion_factura_siif" in datos:
        raw = datos["fecha_recepcion_factura_siif"]
        fecha_siif = desde_dict(date, raw) if raw else None

    checklist = actual.checklist_paquetes
    if "checklist_paquetes" in datos and isinstance(datos["checklist_paquetes"], list):
        checklist = tuple(str(x) for x in datos["checklist_paquetes"])

    vigencias = (
        desde_dict(VerificacionVigenciaDocumento, datos["vigencias"])
        if isinstance(datos.get("vigencias"), dict)
        else actual.vigencias
    ) or actual.vigencias
    acta = (
        desde_dict(DatosActaRecibo, datos["acta_recibo"])
        if isinstance(datos.get("acta_recibo"), dict)
        else actual.acta_recibo
    ) or actual.acta_recibo
    relacion = (
        desde_dict(DatosRelacionAlmacen, datos["relacion_almacen"])
        if isinstance(datos.get("relacion_almacen"), dict)
        else actual.relacion_almacen
    ) or actual.relacion_almacen
    comunicacion = (
        desde_dict(DatosComunicacionObligacion, datos["comunicacion_obligacion"])
        if isinstance(datos.get("comunicacion_obligacion"), dict)
        else actual.comunicacion_obligacion
    ) or actual.comunicacion_obligacion

    factura_sel = actual.factura_seleccionada
    if "factura_seleccionada" in datos:
        factura_sel = str(datos.get("factura_seleccionada") or "").strip()

    recibidas_sel = actual.recibidas_ids
    if "recibidas_ids" in datos and isinstance(datos["recibidas_ids"], list):
        recibidas_sel = tuple(str(x).strip() for x in datos["recibidas_ids"] if str(x).strip())

    nuevo = replace(
        actual,
        naturaleza=naturaleza,
        tipo_pago=tipo_pago,
        es_primer_desembolso=bool(datos.get("es_primer_desembolso", actual.es_primer_desembolso)),
        incluye_modificacion=bool(datos.get("incluye_modificacion", actual.incluye_modificacion)),
        es_persona_juridica=bool(datos.get("es_persona_juridica", actual.es_persona_juridica)),
        mes_cobro=str(datos.get("mes_cobro", actual.mes_cobro) or actual.mes_cobro).strip().upper()[:3],
        anio_cobro=anio_cobro,
        pci=str(datos.get("pci", actual.pci) or "").strip(),
        correo_almacen=str(datos.get("correo_almacen", actual.correo_almacen) or "").strip(),
        fecha_recepcion_factura_siif=fecha_siif,
        factura_aprobada_siif=bool(datos.get("factura_aprobada_siif", actual.factura_aprobada_siif)),
        hitos=hitos,
        checklist_paquetes=checklist,
        vigencias=vigencias,
        acta_recibo=acta,
        relacion_almacen=relacion,
        comunicacion_obligacion=comunicacion,
        actualizado_en=ahora,
        factura_seleccionada=factura_sel,
        recibidas_ids=recibidas_sel,
    )
    recibidos = datos.get("campos_por_confirmar")
    sin_confirmar = (
        tuple(str(clave) for clave in recibidos)
        if isinstance(recibidos, list)
        else actual.campos_por_confirmar
    )
    nuevo = replace(
        nuevo, campos_por_confirmar=conservar_por_confirmar(actual, nuevo, sin_confirmar)
    )
    return actualizar_derivados(actual, nuevo)


def _o_actual(propuesto: Any, actual: Any) -> Any:
    """Conserva el valor actual cuando la fuente no trae uno. El cero sí es un valor."""
    return actual if propuesto is None else propuesto


def _generar_formato(tramite: TramitePago, codigo: str, base: str, carpeta: str):
    """Genera un formato oficial en la carpeta y devuelve su nombre, resultado y tipo."""
    por_confirmar = tramite.campos_por_confirmar
    if codigo == "gil-f-010":
        # El número del acta es texto libre: se limpia y se acota para que sirva de nombre.
        acta = nombre_de_archivo(str(tramite.acta_recibo.acta_numero or tramite.numero_pago))[:60]
        nombre = f"GIL-F-010_Acta_{acta}_{base}.xlsx"
        ruta = os.path.join(carpeta, nombre)
        return nombre, generar_gil_f_010(tramite.acta_recibo, ruta, por_confirmar=por_confirmar), _MEDIA_XLSX
    if codigo == "grf-f-087":
        nombre = f"GRF-F-087_Pago_{tramite.numero_pago}_{base}.xlsx"
        ruta = os.path.join(carpeta, nombre)
        return nombre, generar_grf_f_087(tramite.relacion_almacen, ruta, por_confirmar=por_confirmar), _MEDIA_XLSX
    if codigo == "grf-f-089":
        nombre = f"GRF-F-089_Pago_{tramite.numero_pago}_{base}.docx"
        ruta = os.path.join(carpeta, nombre)
        return nombre, generar_grf_f_089(tramite.comunicacion_obligacion, ruta, por_confirmar=por_confirmar), _MEDIA_DOCX
    raise HTTPException(
        status_code=404,
        detail="Formato no reconocido. Use gil-f-010, grf-f-087 o grf-f-089.",
    )


def crear_router_pagos(
    buscar: Callable[[str], Any],
    persistir: Callable[[Any], str],
    nombre_seguro: Callable[[str], str],
    obtener_perfil: Callable[[], PerfilSupervisor | None] = lambda: None,
    guardar_perfil: Callable[[PerfilSupervisor], PerfilSupervisor] = lambda p: p,
) -> APIRouter:
    """Construye el router de pagos inyectando las utilidades del servidor."""
    router = APIRouter()

    @router.get("/api/perfil-supervisor")
    def leer_perfil_supervisor() -> dict[str, Any]:
        perfil = obtener_perfil() or PerfilSupervisor()
        return a_dict(perfil)

    @router.put("/api/perfil-supervisor")
    async def actualizar_perfil_supervisor(peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        perfil = PerfilSupervisor(
            nombre=str(datos.get("nombre") or "").strip(),
            identificacion=str(datos.get("identificacion") or "").strip(),
            cargo=str(datos.get("cargo") or "").strip(),
            correo=str(datos.get("correo") or "").strip(),
            contacto=str(datos.get("contacto") or "").strip(),
        )
        guardado = guardar_perfil(perfil)
        return a_dict(guardado)

    @router.get("/api/analisis/{clave}/pagos")
    def obtener_pagos(clave: str) -> dict[str, Any]:
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            return _serializar_gestion(
                guardado, date.today(), perfil_supervisor=obtener_perfil()
            )

    @router.post("/api/analisis/{clave}/pagos")
    async def crear_pago(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion, admite_vacio=True)
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            gestion = guardado.gestion_pagos
            siguiente = max((t.numero_pago for t in gestion.tramites), default=0) + 1
            naturaleza = None
            if datos.get("naturaleza"):
                naturaleza = desde_dict(NaturalezaContratoPago, datos["naturaleza"])
            factura_numero = str(datos.get("factura_numero") or "").strip() or None
            recibidas_raw = datos.get("recibidas_ids")
            recibidas_ids = (
                tuple(str(x).strip() for x in recibidas_raw if str(x).strip())
                if isinstance(recibidas_raw, list)
                else ()
            )
            perfil = obtener_perfil()
            ahora = datetime.now(timezone.utc)
            nuevo = precargar_tramite_pago(
                guardado.expediente,
                guardado.informe,
                guardado.verificacion_entrega,
                numero_pago=siguiente,
                hoy=date.today(),
                naturaleza=naturaleza,
                ahora=ahora,
                perfil_supervisor=perfil,
                factura_numero=factura_numero,
                recibidas_ids=recibidas_ids,
                otros_pagos=gestion.tramites,
            )
            nuevo = replace(nuevo, identificador=f"pago-{siguiente}-{uuid.uuid4().hex[:6]}")
            guardado.gestion_pagos = replace(
                gestion,
                naturaleza_predeterminada=nuevo.naturaleza,
                tramites=gestion.tramites + (nuevo,),
            )
            guardado.informe = sincronizar_pagos_en_informe(
                guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            respuesta = _serializar_gestion(
                guardado,
                date.today(),
                aviso,
                perfil_supervisor=perfil,
                informe_sincronizado=True,
            )
            respuesta["tramite_creado_id"] = nuevo.identificador
            return respuesta

    @router.put("/api/analisis/{clave}/pagos/configuracion")
    async def actualizar_configuracion_pagos(clave: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            gestion = guardado.gestion_pagos
            nat = gestion.naturaleza_predeterminada
            if "naturaleza_predeterminada" in datos:
                leida = desde_dict(NaturalezaContratoPago, datos["naturaleza_predeterminada"])
                if leida is None:
                    raise HTTPException(status_code=400, detail="Naturaleza no válida.")
                nat = leida
            siif_ok = bool(
                datos.get("siif_registrado_supervisor", gestion.siif_registrado_supervisor)
            )
            guardado.gestion_pagos = replace(
                gestion,
                naturaleza_predeterminada=nat,
                siif_registrado_supervisor=siif_ok,
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return _serializar_gestion(
                guardado, date.today(), aviso, perfil_supervisor=obtener_perfil()
            )

    @router.post("/api/analisis/{clave}/pagos/{pago_id}/aplicar-fuentes")
    async def aplicar_fuentes_pago(clave: str, pago_id: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            idx, actual = _buscar_tramite(guardado, pago_id)
            factura_numero = str(datos.get("factura_numero") or "").strip() or None
            recibidas_raw = datos.get("recibidas_ids")
            recibidas_ids = (
                tuple(str(x).strip() for x in recibidas_raw if str(x).strip())
                if isinstance(recibidas_raw, list)
                else actual.recibidas_ids
            )
            perfil = obtener_perfil()
            ahora = datetime.now(timezone.utc)
            base = precargar_tramite_pago(
                guardado.expediente,
                guardado.informe,
                guardado.verificacion_entrega,
                numero_pago=actual.numero_pago,
                hoy=date.today(),
                naturaleza=actual.naturaleza,
                ahora=ahora,
                perfil_supervisor=perfil,
                factura_numero=factura_numero,
                recibidas_ids=recibidas_ids,
                otros_pagos=_otros_pagos(guardado, pago_id),
            )
            acta = replace(
                actual.acta_recibo,
                valor_total=_o_actual(base.acta_recibo.valor_total, actual.acta_recibo.valor_total),
                cantidad_consumo=_o_actual(
                    base.acta_recibo.cantidad_consumo, actual.acta_recibo.cantidad_consumo
                ),
                cantidad_devolutivos=_o_actual(
                    base.acta_recibo.cantidad_devolutivos, actual.acta_recibo.cantidad_devolutivos
                ),
                supervisor_nombre=base.acta_recibo.supervisor_nombre or actual.acta_recibo.supervisor_nombre,
                supervisor_identificacion=base.acta_recibo.supervisor_identificacion or actual.acta_recibo.supervisor_identificacion,
                supervisor_cargo=base.acta_recibo.supervisor_cargo or actual.acta_recibo.supervisor_cargo,
                supervisor_correo=base.acta_recibo.supervisor_correo or actual.acta_recibo.supervisor_correo,
                supervisor_contacto=base.acta_recibo.supervisor_contacto or actual.acta_recibo.supervisor_contacto,
            )
            relacion = replace(
                actual.relacion_almacen,
                numero_factura=base.relacion_almacen.numero_factura or actual.relacion_almacen.numero_factura,
                fecha_factura=base.relacion_almacen.fecha_factura or actual.relacion_almacen.fecha_factura,
                iva=base.relacion_almacen.iva,
                supervisor_nombre=base.relacion_almacen.supervisor_nombre or actual.relacion_almacen.supervisor_nombre,
                supervisor_cargo=base.relacion_almacen.supervisor_cargo or actual.relacion_almacen.supervisor_cargo,
                supervisor_cedula=base.relacion_almacen.supervisor_cedula or actual.relacion_almacen.supervisor_cedula,
                supervisor_correo=base.relacion_almacen.supervisor_correo or actual.relacion_almacen.supervisor_correo,
            )
            comunicacion = replace(
                actual.comunicacion_obligacion,
                numero_factura=base.comunicacion_obligacion.numero_factura or actual.comunicacion_obligacion.numero_factura,
                concepto_pago=base.comunicacion_obligacion.concepto_pago or actual.comunicacion_obligacion.concepto_pago,
                valor_antes_iva=_o_actual(
                    base.comunicacion_obligacion.valor_antes_iva,
                    actual.comunicacion_obligacion.valor_antes_iva,
                ),
                valor_iva=base.comunicacion_obligacion.valor_iva,
                banco=base.comunicacion_obligacion.banco or actual.comunicacion_obligacion.banco,
                tipo_cuenta=base.comunicacion_obligacion.tipo_cuenta or actual.comunicacion_obligacion.tipo_cuenta,
                numero_cuenta=base.comunicacion_obligacion.numero_cuenta or actual.comunicacion_obligacion.numero_cuenta,
            )
            vigencias = replace(
                actual.vigencias,
                fecha_rut=base.vigencias.fecha_rut or actual.vigencias.fecha_rut,
                fecha_parafiscales=base.vigencias.fecha_parafiscales or actual.vigencias.fecha_parafiscales,
                fecha_certificacion_bancaria=base.vigencias.fecha_certificacion_bancaria
                or actual.vigencias.fecha_certificacion_bancaria,
            )
            actualizado = replace(
                actual,
                factura_seleccionada=base.factura_seleccionada,
                recibidas_ids=recibidas_ids,
                acta_recibo=acta,
                relacion_almacen=relacion,
                comunicacion_obligacion=comunicacion,
                vigencias=vigencias,
                actualizado_en=ahora,
                campos_por_confirmar=tuple(
                    clave for clave in actual.campos_por_confirmar if clave not in _CLAVES_DE_FUENTES
                )
                + tuple(
                    clave for clave in base.campos_por_confirmar if clave in _CLAVES_DE_FUENTES
                ),
            )
            actualizado = actualizar_derivados(actual, actualizado)
            lista = list(guardado.gestion_pagos.tramites)
            lista[idx] = actualizado
            guardado.gestion_pagos = replace(guardado.gestion_pagos, tramites=tuple(lista))
            guardado.informe = sincronizar_pagos_en_informe(
                guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return _serializar_gestion(
                guardado,
                date.today(),
                aviso,
                perfil_supervisor=perfil,
                informe_sincronizado=True,
            )

    @router.post("/api/analisis/{clave}/pagos/{pago_id}/completar")
    async def completar_pago(clave: str, pago_id: str, peticion: Request) -> dict[str, Any]:
        """Vuelve a buscar en el expediente, la entrega, el perfil y el pago anterior."""
        datos = await leer_cuerpo_json(peticion, admite_vacio=True)
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            idx, actual = _buscar_tramite(guardado, pago_id)
            perfil = obtener_perfil()
            ahora = datetime.now(timezone.utc)
            base = precargar_tramite_pago(
                guardado.expediente,
                guardado.informe,
                guardado.verificacion_entrega,
                numero_pago=actual.numero_pago,
                hoy=date.today(),
                naturaleza=actual.naturaleza,
                ahora=ahora,
                perfil_supervisor=perfil,
                factura_numero=actual.comunicacion_obligacion.numero_factura,
                recibidas_ids=actual.recibidas_ids,
                otros_pagos=_otros_pagos(guardado, pago_id),
            )
            completado = completar_vacios(actual, base)
            lista = list(guardado.gestion_pagos.tramites)
            lista[idx] = replace(completado, actualizado_en=ahora)
            guardado.gestion_pagos = replace(guardado.gestion_pagos, tramites=tuple(lista))
            guardado.informe = sincronizar_pagos_en_informe(
                guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            respuesta = _serializar_gestion(
                guardado,
                date.today(),
                aviso,
                perfil_supervisor=perfil,
                informe_sincronizado=True,
            )
            antes = evaluar_completitud(actual)
            despues = evaluar_completitud(completado)
            respuesta["datos_completados"] = despues.datos_listos - antes.datos_listos
            return respuesta

    @router.put("/api/analisis/{clave}/pagos/{pago_id}")
    async def actualizar_pago(clave: str, pago_id: str, peticion: Request) -> dict[str, Any]:
        datos = await leer_cuerpo_json(peticion)
        version_esperada = extraer_version_esperada(datos)
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, version_esperada)
            idx, actual = _buscar_tramite(guardado, pago_id)
            actualizado = _aplicar_actualizacion(actual, datos, datetime.now(timezone.utc))
            lista = list(guardado.gestion_pagos.tramites)
            lista[idx] = actualizado
            guardado.gestion_pagos = replace(guardado.gestion_pagos, tramites=tuple(lista))
            guardado.informe = sincronizar_pagos_en_informe(
                guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
            )
            aviso = persistir_con_version(persistir, guardado, version_esperada)
            return _serializar_gestion(
                guardado,
                date.today(),
                aviso,
                perfil_supervisor=obtener_perfil(),
                informe_sincronizado=True,
            )

    @router.delete("/api/analisis/{clave}/pagos/{pago_id}")
    def eliminar_pago(
        clave: str, pago_id: str, version_esperada: int | None = None
    ) -> dict[str, Any]:
        ver = (
            extraer_version_esperada({"version_esperada": version_esperada})
            if version_esperada is not None
            else None
        )
        with CANDADO_ANALISIS:
            guardado = buscar(clave)
            verificar_version_esperada(guardado, ver)
            _buscar_tramite(guardado, pago_id)
            restantes = tuple(
                t for t in guardado.gestion_pagos.tramites if t.identificador != pago_id
            )
            guardado.gestion_pagos = replace(guardado.gestion_pagos, tramites=restantes)
            guardado.informe = sincronizar_pagos_en_informe(
                guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
            )
            aviso = persistir_con_version(persistir, guardado, ver)
            return _serializar_gestion(
                guardado,
                date.today(),
                aviso,
                perfil_supervisor=obtener_perfil(),
                informe_sincronizado=True,
            )

    @router.get("/api/analisis/{clave}/pagos/{pago_id}/formato/{codigo}")
    def descargar_formato_pago(clave: str, pago_id: str, codigo: str) -> Response:
        guardado = buscar(clave)
        _, tramite = _buscar_tramite(guardado, pago_id)
        base = nombre_de_archivo(guardado.numero_proceso or guardado.identificador)
        with tempfile.TemporaryDirectory() as tmp:
            nombre, resultado, media = _generar_formato(tramite, codigo.strip().lower(), base, tmp)
            with open(resultado.ruta, "rb") as archivo:
                contenido = archivo.read()
        return Response(
            content=contenido,
            media_type=media,
            headers={
                "Content-Disposition": disposicion(nombre),
                "X-Campos-Pendientes": str(len(resultado.campos_pendientes)),
            },
        )

    @router.get("/api/analisis/{clave}/pagos/{pago_id}/formatos.zip")
    def descargar_formatos_pago(clave: str, pago_id: str) -> Response:
        """Reúne los formatos que aplican al pago. Los de almacén no van en servicios."""
        guardado = buscar(clave)
        _, tramite = _buscar_tramite(guardado, pago_id)
        base = nombre_de_archivo(guardado.numero_proceso or guardado.identificador)
        codigos = ("gil-f-010", "grf-f-087", "grf-f-089")
        if tramite.naturaleza == NaturalezaContratoPago.SERVICIOS:
            codigos = ("grf-f-089",)
        salida = io.BytesIO()
        pendientes = 0
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(
            salida, "w", compression=zipfile.ZIP_DEFLATED
        ) as paquete:
            for codigo in codigos:
                nombre, resultado, _ = _generar_formato(tramite, codigo, base, tmp)
                paquete.write(resultado.ruta, nombre)
                pendientes += len(resultado.campos_pendientes)
        nombre_zip = f"Formatos_Pago_{tramite.numero_pago}_{base}.zip"
        return Response(
            content=salida.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": disposicion(nombre_zip),
                "X-Campos-Pendientes": str(pendientes),
            },
        )

    @router.post("/api/analisis/{clave}/pagos/{pago_id}/ensamblar-pdf/{tipo}")
    async def ensamblar_pdf_secop(
        clave: str,
        pago_id: str,
        tipo: str,
        archivos: list[UploadFile] = File(...),
    ) -> Response:
        tipo_norm = tipo.strip().lower()
        if tipo_norm not in ("fv", "gf", "gc"):
            raise HTTPException(status_code=404, detail="Tipo de paquete no válido (fv, gf o gc).")
        guardado = buscar(clave)
        _, tramite = _buscar_tramite(guardado, pago_id)
        com = tramite.comunicacion_obligacion
        factura = com.numero_factura or tramite.relacion_almacen.numero_factura
        nit = com.nit_cedula or tramite.acta_recibo.nit_cedula
        nombres = construir_nombres_paquetes_secop(
            factura, nit, com.numero_rp, tramite.mes_cobro, tramite.anio_cobro
        )
        nombre_salida = {"fv": nombres.fv, "gf": nombres.gf, "gc": nombres.gc}[tipo_norm]

        flujos: list[io.BytesIO] = []
        for archivo in archivos:
            datos = await archivo.read()
            if not datos:
                continue
            flujos.append(io.BytesIO(datos))
        if not flujos:
            raise HTTPException(status_code=400, detail="Debe adjuntar al menos un archivo PDF.")

        with tempfile.TemporaryDirectory() as tmp:
            ruta = os.path.join(tmp, "paquete.pdf")
            try:
                paginas = ensamblar_paquete_pdf(flujos, ruta)
            except Exception as error:
                raise HTTPException(
                    status_code=400,
                    detail=f"No se pudo ensamblar el paquete PDF: {error}",
                ) from error
            with open(ruta, "rb") as salida:
                contenido = salida.read()
        return Response(
            content=contenido,
            media_type="application/pdf",
            headers={
                "Content-Disposition": disposicion(nombre_salida),
                "X-Total-Paginas": str(paginas),
            },
        )

    @router.get("/api/instructivos/{slug}")
    def servir_instructivo(slug: str) -> FileResponse:
        entrada = _INSTRUCTIVOS_PERMITIDOS.get(slug.strip().lower())
        if entrada is None:
            raise HTTPException(status_code=404, detail="Instructivo no encontrado.")
        ruta, nombre, _ = entrada
        if not os.path.isfile(ruta):
            raise HTTPException(status_code=404, detail="El archivo del instructivo no está disponible.")
        return FileResponse(
            ruta,
            media_type="application/pdf",
            filename=nombre,
            headers={"Content-Disposition": disposicion(nombre, en_linea=True)},
        )

    return router
