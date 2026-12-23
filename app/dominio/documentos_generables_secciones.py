"""Constructores por categoría del catálogo de documentos generables.

Módulo puro complementario de ``app.dominio.documentos_generables`` para mantener cada
archivo breve y con 100 % de cobertura de ramas en Tier 1 sin mocks.
"""

from __future__ import annotations

from app.dominio.autorizacion_pago import (
    DiagnosticoAutorizacionPago,
    GrupoPaqueteAutorizacion,
)
from app.dominio.completitud_pago import (
    pendientes_gil_f_010,
    pendientes_grf_f_087,
    pendientes_grf_f_089,
)
from app.dominio.documentos_generables import (
    METADATOS_CATEGORIAS,
    ORDEN_CATEGORIAS,
    AccionDocumentoGenerable,
    CatalogoDocumentosGenerables,
    CategoriaConConteo,
    CategoriaDocumentoGenerable,
    CorreoGenerable,
    DocumentoGenerable,
    EstadoDocumentoGenerable,
    FormatoDocumentoGenerable,
    ResumenPagoSelector,
)
from app.dominio.modelos import (
    BitacoraModificaciones,
    Expediente,
    InformeSupervision,
    VerificacionEntrega,
)
from app.dominio.tramite_pago import GestionPagosContrato, TramitePago

_C = CategoriaDocumentoGenerable
_F = FormatoDocumentoGenerable
_E = EstadoDocumentoGenerable
_A = AccionDocumentoGenerable


def _seleccionar_pago(tramites: tuple[TramitePago, ...], pago_id: str) -> TramitePago | None:
    if not tramites:
        return None
    if pago_id:
        for tramite in tramites:
            if tramite.identificador == pago_id:
                return tramite
    return tramites[-1]


def _estado_pendientes(cantidad: int) -> _E:
    return _E.LISTO if cantidad == 0 else _E.BORRADOR


def _motivo_pendientes(cantidad: int, singular: str, plural: str) -> str:
    if cantidad == 0:
        return "Sin campos pendientes detectados."
    return f"1 {singular}." if cantidad == 1 else f"{cantidad} {plural}."


def _docs_supervision(
    clave: str,
    expediente: Expediente,
    informe: InformeSupervision,
    gestion_pagos: GestionPagosContrato,
) -> list[DocumentoGenerable]:
    pend_inf = len(informe.pendientes())
    activa = informe.detalle_modificacion.activa
    docs = [
        DocumentoGenerable(
            "informe-gccon-f-031", "Informe de supervisión GCCON-F-031",
            "Informe mensual o final sobre la plantilla oficial del SENA.",
            _C.SUPERVISION, _F.DOCX, _estado_pendientes(pend_inf), _A.GENERAR_INFORME,
            _motivo_pendientes(pend_inf, "campo por diligenciar en el informe", "campos por diligenciar en el informe"),
            pend_inf, vista_completar="vista-informe", etiqueta_completar="Completar en Paso 4",
        ),
        DocumentoGenerable(
            "informe-adicion-gccon-f-031", "Informe de modificación GCCON-F-031",
            "Versión del formato GCCON-F-031 con la Sección 7 incorporada.",
            _C.SUPERVISION, _F.DOCX, _estado_pendientes(pend_inf) if activa else _E.NO_DISPONIBLE,
            _A.GENERAR_ADICION,
            _motivo_pendientes(pend_inf, "campo por diligenciar en el informe", "campos por diligenciar en el informe")
            if activa else "Activa la modificación contractual (Sección 7) para habilitar este informe.",
            pend_inf if activa else 0, vista_completar="vista-informe",
            etiqueta_completar="Ir a Sección 7", bloque_completar="bloque-modificacion",
        ),
        DocumentoGenerable(
            "anexo-analisis", "Anexo de análisis y bitácora",
            "Hallazgos, fundamento normativo, fuentes consultadas y cadena verificable.",
            _C.SUPERVISION, _F.DOCX, _E.LISTO, _A.GENERAR_ANEXO,
            "Listo para generar con el análisis actual del contrato.",
            vista_completar="vista-hallazgos", etiqueta_completar="Ver hallazgos en Paso 3",
        ),
        DocumentoGenerable(
            "items-contrato-xlsx", "Ítems del contrato",
            "Listado consolidado de bienes o servicios y sus valores unitarios.",
            _C.SUPERVISION, _F.XLSX, _E.LISTO if expediente.items else _E.BORRADOR, _A.DESCARGAR,
            f"{len(expediente.items)} ítems consolidados del contrato."
            if expediente.items else "Aún no se han extraído ítems; el libro se descargará vacío.",
            url=f"/api/analisis/{clave}/items.xlsx",
            vista_completar="vista-cargar", etiqueta_completar="Revisar soportes en Paso 1",
        ),
    ]
    for validacion in gestion_pagos.validaciones_prefactura:
        etiqueta = validacion.datos.numero_prefactura or validacion.identificador[:8]
        docs.append(
            DocumentoGenerable(
                f"prefactura-comparativo-{validacion.identificador}",
                f"Comparativo de prefactura {etiqueta}",
                "Cruce en Excel entre la prefactura del contratista, el contrato y lo recibido.",
                _C.SUPERVISION, _F.XLSX, _E.LISTO, _A.DESCARGAR,
                f"Validación registrada ({validacion.veredicto.value.replace('_', ' ')}).",
                url=f"/api/analisis/{clave}/prefacturas/{validacion.identificador}/comparativo.xlsx",
                vista_completar="vista-pago", etiqueta_completar="Ver en Paso 6",
            )
        )
    return docs


def _docs_modificacion(
    clave: str,
    informe: InformeSupervision,
    bitacora: BitacoraModificaciones,
    tiene_soportes_modificacion: bool,
    correo_tramite_modificacion: tuple[str, str] | None,
) -> list[DocumentoGenerable]:
    detalle = informe.detalle_modificacion
    hay_items = detalle.activa and bool(detalle.items)
    hay_soportes = tiene_soportes_modificacion or bool(bitacora.fuentes)
    asunto, cuerpo = correo_tramite_modificacion or ("", "")
    tiene_correo = bool(detalle.activa and (asunto.strip() or cuerpo.strip()))
    return [
        DocumentoGenerable(
            "modificacion-items-xlsx", "Excel de materiales de la modificación",
            "Tabla de ítems incluidos en la adición, compensación o modificación.",
            _C.MODIFICACION, _F.XLSX, _E.LISTO if hay_items else _E.NO_DISPONIBLE, _A.EXPORTAR_MOD_EXCEL,
            f"{len(detalle.items)} ítems cargados en la modificación."
            if hay_items else "Activa la modificación y agrega al menos un ítem en la Sección 7.",
            vista_completar="vista-informe", etiqueta_completar="Completar en Sección 7",
            bloque_completar="bloque-modificacion",
        ),
        DocumentoGenerable(
            "modificacion-soportes-zip", "Soportes de la modificación (.zip)",
            "Facturas, cotizaciones y anexos cargados en la Sección 7.",
            _C.MODIFICACION, _F.ZIP, _E.LISTO if hay_soportes else _E.NO_DISPONIBLE, _A.DESCARGAR,
            "Soportes de la modificación disponibles para descarga."
            if hay_soportes else "Aún no se han cargado soportes en la Sección 7.",
            url=f"/api/analisis/{clave}/modificacion/soportes.zip",
            vista_completar="vista-informe", etiqueta_completar="Cargar en Sección 7",
            bloque_completar="bloque-modificacion",
        ),
        DocumentoGenerable(
            "modificacion-correo-subdireccion", "Correo a Subdirección para modificación",
            "Borrador copiable con el fundamento normativo, petición y anexos exigidos.",
            _C.MODIFICACION, _F.CORREO, _E.LISTO if tiene_correo else _E.NO_DISPONIBLE, _A.COPIAR,
            "Borrador listo para copiar y revisar antes de enviar."
            if tiene_correo else "Activa la modificación contractual (Sección 7) para redactar el correo.",
            vista_completar="vista-informe", etiqueta_completar="Ir a Sección 7",
            bloque_completar="bloque-modificacion", correo_asunto=asunto, correo_cuerpo=cuerpo,
        ),
    ]


def _docs_entrega(clave: str, verificacion: VerificacionEntrega) -> list[DocumentoGenerable]:
    total = len(verificacion.elementos)
    evidencias = sum(len(e.evidencias) for e in verificacion.elementos)
    qr = verificacion.enlace_publico_activo and bool(verificacion.token_publico)
    if total == 0:
        est_acta, mot_acta = _E.NO_DISPONIBLE, "Sincroniza o agrega elementos en Entrega (Paso 5) para generar el acta."
    elif verificacion.cerrada:
        est_acta, mot_acta = _E.LISTO, f"Recepción cerrada con {total} elementos registrados."
    else:
        est_acta, mot_acta = _E.BORRADOR, f"Recepción abierta ({total} elementos); se genera como borrador."
    return [
        DocumentoGenerable(
            "entrega-acta-docx", "Acta de entrega y recepción",
            "Documento Word con el detalle de los elementos recibidos y observaciones.",
            _C.ENTREGA, _F.DOCX, est_acta, _A.DESCARGAR, mot_acta,
            url=f"/api/analisis/{clave}/entrega/acta.docx",
            vista_completar="vista-entrega", etiqueta_completar="Completar en Paso 5",
        ),
        DocumentoGenerable(
            "entrega-reporte-html", "Reporte imprimible de entrega",
            "Vista lista para imprimir o guardar como PDF con evidencias fotográficas.",
            _C.ENTREGA, _F.HTML, _E.LISTO if total > 0 else _E.NO_DISPONIBLE, _A.ABRIR,
            f"{total} elementos disponibles en el reporte."
            if total > 0 else "Agrega o sincroniza elementos en Entrega (Paso 5).",
            url=f"/api/analisis/{clave}/entrega/reporte",
            vista_completar="vista-entrega", etiqueta_completar="Ir a Paso 5",
        ),
        DocumentoGenerable(
            "entrega-evidencias-zip", "Evidencias fotográficas (.zip)",
            "Archivo comprimido con las fotos y soportes adjuntos en la recepción.",
            _C.ENTREGA, _F.ZIP, _E.LISTO if evidencias > 0 else _E.NO_DISPONIBLE, _A.DESCARGAR,
            f"{evidencias} evidencias cargadas."
            if evidencias > 0 else "Aún no hay fotos ni soportes adjuntos en Entrega (Paso 5).",
            url=f"/api/analisis/{clave}/entrega/evidencias.zip",
            vista_completar="vista-entrega", etiqueta_completar="Adjuntar en Paso 5",
        ),
        DocumentoGenerable(
            "entrega-qr-svg", "Código QR de verificación en sitio",
            "Imagen vectorial del QR para abrir el enlace público desde el celular.",
            _C.ENTREGA, _F.SVG, _E.LISTO if qr else _E.NO_DISPONIBLE, _A.ABRIR,
            "Enlace público activo." if qr else "Activa el enlace público en Entrega (Paso 5) para habilitar el QR.",
            url=f"/api/analisis/{clave}/entrega/qr.svg",
            vista_completar="vista-entrega", etiqueta_completar="Activar en Paso 5",
        ),
    ]


def _docs_pago(
    clave: str, pago: TramitePago | None, correos_pago: tuple[CorreoGenerable, ...]
) -> list[DocumentoGenerable]:
    plantillas = (
        ("pago-gil-f-010", "GIL-F-010 — Acta de recibo de bienes", "Formato oficial en Excel con diseño, escudo y fórmulas originales.", _F.XLSX, "formato/gil-f-010"),
        ("pago-grf-f-087", "GRF-F-087 — Relación de entradas de almacén", "Formato oficial en Excel con las notas de almacén y fórmulas.", _F.XLSX, "formato/grf-f-087"),
        ("pago-grf-f-089", "GRF-F-089 — Comunicación de registro de obligación", "Formato oficial en Word con los datos del RP y valor a pagar.", _F.DOCX, "formato/grf-f-089"),
        ("pago-formatos-zip", "Formatos oficiales de pago (.zip)", "Paquete comprimido con GIL-F-010, GRF-F-087 y GRF-F-089 juntos.", _F.ZIP, "formatos.zip"),
    )
    if pago is None:
        return [
            DocumentoGenerable(
                c, t, d, _C.PAGO, f, _E.NO_DISPONIBLE, _A.DESCARGAR,
                "Crea un trámite de pago en el Paso 6 para habilitar este formato.",
                vista_completar="vista-pago", etiqueta_completar="Iniciar en Paso 6",
            )
            for c, t, d, f, _ in plantillas
        ]
    pc = pago.campos_por_confirmar
    p_gil = len(pendientes_gil_f_010(pago.acta_recibo, pc))
    p_87 = len(pendientes_grf_f_087(pago.relacion_almacen, pc))
    p_89 = len(pendientes_grf_f_089(pago.comunicacion_obligacion, pc))
    conteos = (p_gil, p_87, p_89, p_gil + p_87 + p_89)
    docs = [
        DocumentoGenerable(
            c, t, d, _C.PAGO, f, _estado_pendientes(p), _A.DESCARGAR,
            _motivo_pendientes(p, "campo pendiente", "campos pendientes"), p,
            url=f"/api/analisis/{clave}/pagos/{pago.identificador}/{ruta}",
            vista_completar="vista-pago", etiqueta_completar="Completar en Paso 6",
        )
        for (c, t, d, f, ruta), p in zip(plantillas, conteos)
    ]
    docs.extend(
        DocumentoGenerable(
            f"pago-correo-{cr.codigo}", cr.titulo, cr.descripcion,
            _C.PAGO, _F.CORREO, _E.LISTO, _A.COPIAR,
            "Borrador listo para copiar y ajustar antes de enviar.",
            vista_completar="vista-pago", etiqueta_completar="Ver en Paso 6",
            correo_asunto=cr.asunto, correo_cuerpo=cr.cuerpo,
        )
        for cr in correos_pago
    )
    return docs


def _docs_autorizacion(
    clave: str, pago: TramitePago | None, diagnostico: DiagnosticoAutorizacionPago | None
) -> list[DocumentoGenerable]:
    if pago is None or diagnostico is None:
        return [
            DocumentoGenerable(
                "aut-paquete-zip", "Paquete completo de autorización (.zip)",
                "Reúne los PDF unificados FV, GF y GC, GRF-F-089 y el correo.",
                _C.AUTORIZACION, _F.ZIP, _E.NO_DISPONIBLE, _A.DESCARGAR,
                "Crea un trámite de pago en el Paso 6 para armar la autorización.",
                vista_completar="vista-autorizacion-pago", etiqueta_completar="Ir a Paso 7",
            )
        ]
    base = f"/api/analisis/{clave}/autorizacion-pago/{pago.identificador}"
    faltantes_total = len(diagnostico.faltantes)
    docs = [
        DocumentoGenerable(
            "aut-paquete-zip", "Paquete completo de autorización (.zip)",
            "Reúne los PDF unificados FV, GF y GC, GRF-F-089 y el correo.",
            _C.AUTORIZACION, _F.ZIP, _estado_pendientes(faltantes_total), _A.DESCARGAR,
            _motivo_pendientes(faltantes_total, "documento o dato faltante", "documentos o datos faltantes"),
            faltantes_total, url=f"{base}/paquete.zip",
            vista_completar="vista-autorizacion-pago", etiqueta_completar="Completar en Paso 7",
        )
    ]
    grupos = (
        (GrupoPaqueteAutorizacion.FV, "fv", "Paquete PDF FV — Factura y soportes"),
        (GrupoPaqueteAutorizacion.GF, "gf", "Paquete PDF GF — Gestión financiera"),
        (GrupoPaqueteAutorizacion.GC, "gc", "Paquete PDF GC — Gestión contractual"),
    )
    for grupo, pieza, titulo in grupos:
        falt_g = sum(1 for item in diagnostico.faltantes if item.definicion.grupo is grupo)
        cub_g = any(item.definicion.grupo is grupo for item in diagnostico.cubiertos)
        if not cub_g:
            est_g, mot_g = _E.NO_DISPONIBLE, f"Aún no hay soportes cargados para el paquete {pieza.upper()}."
        elif falt_g > 0:
            est_g, mot_g = _E.BORRADOR, _motivo_pendientes(falt_g, "soporte faltante", "soportes faltantes")
        else:
            est_g, mot_g = _E.LISTO, f"Paquete {pieza.upper()} completo según los soportes detectados."
        docs.append(
            DocumentoGenerable(
                f"aut-pdf-{pieza}", titulo,
                f"PDF unificado en el orden oficial del paquete {pieza.upper()}.",
                _C.AUTORIZACION, _F.PDF, est_g, _A.DESCARGAR, mot_g,
                falt_g if cub_g else 0, url=f"{base}/descargar/{pieza}",
                vista_completar="vista-autorizacion-pago", etiqueta_completar="Completar en Paso 7",
            )
        )
    p_89 = len(pendientes_grf_f_089(pago.comunicacion_obligacion, pago.campos_por_confirmar))
    mot_correo = "Listo para enviar con el paquete." if faltantes_total == 0 else "Incluye aviso de soportes faltantes."
    est_correo = _estado_pendientes(faltantes_total)
    docs.extend(
        [
            DocumentoGenerable(
                "aut-grf-f-089", "GRF-F-089 del paquete de autorización",
                "Comunicación de registro de obligación preparada para radicación.",
                _C.AUTORIZACION, _F.DOCX, _estado_pendientes(p_89), _A.DESCARGAR,
                _motivo_pendientes(p_89, "campo pendiente", "campos pendientes"), p_89,
                url=f"{base}/descargar/grf-f-089",
                vista_completar="vista-autorizacion-pago", etiqueta_completar="Completar en Paso 7",
            ),
            DocumentoGenerable(
                "aut-correo-docx", "Correo de autorización de pago (.docx)",
                "Correo redactado en Word para Subdirección y Recursos Financieros.",
                _C.AUTORIZACION, _F.DOCX, est_correo, _A.DESCARGAR, mot_correo,
                url=f"{base}/descargar/correo-docx",
                vista_completar="vista-autorizacion-pago", etiqueta_completar="Configurar en Paso 7",
            ),
            DocumentoGenerable(
                "aut-correo-txt", "Correo de autorización de pago (.txt)",
                "Versión en texto plano para pegar en el cliente de correo.",
                _C.AUTORIZACION, _F.CORREO, est_correo, _A.DESCARGAR, mot_correo,
                url=f"{base}/descargar/correo-txt",
                vista_completar="vista-autorizacion-pago", etiqueta_completar="Configurar en Paso 7",
            ),
        ]
    )
    return docs


def construir_catalogo_documentos(
    *,
    contrato_id: str,
    numero_proceso: str,
    expediente: Expediente,
    informe: InformeSupervision,
    bitacora: BitacoraModificaciones,
    verificacion_entrega: VerificacionEntrega,
    gestion_pagos: GestionPagosContrato,
    pago_id: str = "",
    diagnostico_autorizacion: DiagnosticoAutorizacionPago | None = None,
    correo_tramite_modificacion: tuple[str, str] | None = None,
    correos_pago: tuple[CorreoGenerable, ...] = (),
    tiene_carpeta: bool = False,
    tiene_soportes_modificacion: bool = False,
) -> CatalogoDocumentosGenerables:
    """Construye el catálogo completo ordenado por categoría y con conteos reales."""
    pago = _seleccionar_pago(gestion_pagos.tramites, pago_id)
    pagos_selector = tuple(
        ResumenPagoSelector(
            identificador=t.identificador,
            numero_pago=t.numero_pago,
            numero_factura=t.comunicacion_obligacion.numero_factura or t.relacion_almacen.numero_factura,
            etiqueta=(
                f"Pago {t.numero_pago} · {fac}"
                if (fac := t.comunicacion_obligacion.numero_factura or t.relacion_almacen.numero_factura)
                else f"Pago {t.numero_pago}"
            ),
        )
        for t in gestion_pagos.tramites
    )
    documentos: list[DocumentoGenerable] = []
    documentos.extend(_docs_supervision(contrato_id, expediente, informe, gestion_pagos))
    documentos.extend(
        _docs_modificacion(contrato_id, informe, bitacora, tiene_soportes_modificacion, correo_tramite_modificacion)
    )
    documentos.extend(_docs_entrega(contrato_id, verificacion_entrega))
    documentos.extend(_docs_pago(contrato_id, pago, correos_pago))
    documentos.extend(_docs_autorizacion(contrato_id, pago, diagnostico_autorizacion))
    documentos.append(
        DocumentoGenerable(
            "respaldo-contrato-zip", "Respaldo del contrato (.zip)",
            "Copia comprimida del análisis, bitácora y archivos locales del expediente.",
            _C.RESPALDO, _F.ZIP, _E.LISTO if tiene_carpeta else _E.BORRADOR, _A.DESCARGAR,
            "Incluye metadatos y archivos guardados en disco."
            if tiene_carpeta else "Solo incluye los datos del análisis; no hay carpeta en disco.",
            url=f"/api/analisis/{contrato_id}/respaldo.zip",
        )
    )
    categorias = tuple(
        CategoriaConConteo(
            codigo=cat,
            titulo=METADATOS_CATEGORIAS[cat][0],
            descripcion=METADATOS_CATEGORIAS[cat][1],
            total=len(g := [d for d in documentos if d.categoria is cat]),
            listos=sum(1 for d in g if d.estado is _E.LISTO),
            borradores=sum(1 for d in g if d.estado is _E.BORRADOR),
            no_disponibles=sum(1 for d in g if d.estado is _E.NO_DISPONIBLE),
        )
        for cat in ORDEN_CATEGORIAS
    )
    return CatalogoDocumentosGenerables(
        contrato_id=contrato_id,
        numero_proceso=numero_proceso,
        pago_seleccionado_id=pago.identificador if pago is not None else "",
        pagos=pagos_selector,
        documentos=tuple(documentos),
        categorias=categorias,
        total=len(documentos),
        listos=sum(1 for d in documentos if d.estado is _E.LISTO),
        borradores=sum(1 for d in documentos if d.estado is _E.BORRADOR),
        no_disponibles=sum(1 for d in documentos if d.estado is _E.NO_DISPONIBLE),
    )
