"""Ruta FastAPI del centro de documentos generables del contrato activo."""

from __future__ import annotations

from datetime import date
from typing import Any, Callable

from fastapi import APIRouter

from app.adaptadores.serializacion import a_dict
from app.dominio.autorizacion_pago import evaluar_autorizacion_pago
from app.dominio.documentos_generables import CorreoGenerable
from app.dominio.documentos_generables_secciones import (
    _seleccionar_pago,
    construir_catalogo_documentos,
)
from app.dominio.modificaciones import (
    analizar_viabilidad_modificacion,
    completar_detalle_minimo,
)
from app.dominio.tramite_modificacion import preparar_tramite
from app.dominio.tramite_pago import construir_correos_tramite_pago, valor_vigente_contrato
from app.servicios.autorizacion_pago import escanear_paginas_expediente


def _correo_modificacion_para(
    guardado: Any,
    obtener_configuracion: Callable[[], Any],
    expediente_enriquecido_desde_informe: Callable[[Any, Any], Any],
    hoy: date,
) -> tuple[str, str] | None:
    detalle = guardado.informe.detalle_modificacion
    if not detalle.activa:
        return None
    exp_enr = expediente_enriquecido_desde_informe(guardado.expediente, guardado.informe)
    detalle_comp = completar_detalle_minimo(exp_enr, guardado.informe, detalle)
    diagnostico = analizar_viabilidad_modificacion(
        exp_enr,
        guardado.informe,
        detalle_comp,
        obtener_configuracion().umbrales().tope_adiciones_porcentaje,
    )
    tramite = preparar_tramite(
        exp_enr, guardado.informe, detalle_comp, hoy, diagnostico, guardado.bitacora.advertencias
    )
    if tramite is None:
        return None
    return tramite.correo.asunto, tramite.correo.texto_plano


def _correos_pago_para(guardado: Any, pago: Any, hoy: date) -> tuple[CorreoGenerable, ...]:
    if pago is None:
        return ()
    valor = valor_vigente_contrato(guardado.expediente, guardado.informe)
    correos = construir_correos_tramite_pago(pago, hoy, valor)
    lista = [
        CorreoGenerable(
            "proveedor-siif",
            "Correo al proveedor (validación SIIF)",
            "Instrucciones para confirmar o radicar la factura electrónica en SIIF Nación.",
            correos.proveedor_siif.asunto,
            correos.proveedor_siif.cuerpo,
        ),
        CorreoGenerable(
            "almacen",
            "Correo a Almacén",
            "Solicitud de ingreso y notas de entrada de almacén.",
            correos.almacen.asunto,
            correos.almacen.cuerpo,
        ),
        CorreoGenerable(
            "subdirector",
            "Correo a Subdirección (solicitud de pago)",
            "Remisión formal de los formatos oficiales y solicitud de autorización.",
            correos.subdirector.asunto,
            correos.subdirector.cuerpo,
        ),
    ]
    if correos.proveedor_secop is not None:
        lista.append(
            CorreoGenerable(
                "proveedor-secop",
                "Correo al proveedor (paquete SECOP II)",
                "Aviso sobre la publicación de paquetes y soportes en el SECOP II.",
                correos.proveedor_secop.asunto,
                correos.proveedor_secop.cuerpo,
            )
        )
    return tuple(lista)


def crear_router_documentos_generables(
    *,
    buscar: Callable[[str], Any],
    obtener_expedientes: Callable[[], Any],
    obtener_configuracion: Callable[[], Any],
    expediente_enriquecido_desde_informe: Callable[[Any, Any], Any],
) -> APIRouter:
    """Crea el router de solo lectura para listar toda la documentación generable."""
    router = APIRouter()

    @router.get("/api/analisis/{clave}/documentos-generables")
    def listar_documentos_generables(clave: str, pago_id: str = "") -> dict[str, Any]:
        guardado = buscar(clave)
        hoy = date.today()
        expedientes = obtener_expedientes()
        carpeta = (guardado.metadatos or {}).get("carpeta") or ""
        tiene_carpeta = bool(carpeta and expedientes.existe(carpeta))
        tiene_soportes_mod = bool(
            tiene_carpeta and expedientes.fuentes_modificacion(carpeta)
        )

        pago = _seleccionar_pago(guardado.gestion_pagos.tramites, pago_id)
        diagnostico_aut = None
        if pago is not None:
            tipos = {d.nombre: d.tipo for d in guardado.expediente.documentos}
            paginas = (
                escanear_paginas_expediente(expedientes, carpeta, tipos)
                if tiene_carpeta
                else ()
            )
            diagnostico_aut = evaluar_autorizacion_pago(
                guardado.expediente,
                guardado.informe,
                pago,
                paginas,
                guardado.gestion_pagos.configuracion_autorizacion,
                hoy,
            )

        catalogo = construir_catalogo_documentos(
            contrato_id=guardado.identificador,
            numero_proceso=guardado.numero_proceso,
            expediente=guardado.expediente,
            informe=guardado.informe,
            bitacora=guardado.bitacora,
            verificacion_entrega=guardado.verificacion_entrega,
            gestion_pagos=guardado.gestion_pagos,
            pago_id=pago_id,
            diagnostico_autorizacion=diagnostico_aut,
            correo_tramite_modificacion=_correo_modificacion_para(
                guardado, obtener_configuracion, expediente_enriquecido_desde_informe, hoy
            ),
            correos_pago=_correos_pago_para(guardado, pago, hoy),
            tiene_carpeta=tiene_carpeta,
            tiene_soportes_modificacion=tiene_soportes_mod,
        )
        return a_dict(catalogo)

    return router
