"""Servicios de E/S del módulo Paso 7: Autorización de pago.

Escanea los PDF del repositorio del contrato, enriquece el expediente/informe/pago
**solo en campos vacíos** al subir documentos faltantes, ensambla los tres PDF unificados
(``FV_``, ``GF_``, ``GC_``) en el orden exacto de la referencia y genera el paquete
completo ``.zip`` con ``GRF-F-089`` y el correo de solicitud y autorización.
"""

from __future__ import annotations

import io
import os
import tempfile
import zipfile
from dataclasses import replace
from datetime import date, datetime
from typing import Any, Sequence

import docx
from pypdf import PdfReader, PdfWriter

from app.adaptadores.clasificador import clasificar_por_nombre, codigo_formato
from app.dominio.autorizacion_pago import (
    CorreosAutorizacionPago,
    DiagnosticoAutorizacionPago,
    GrupoPaqueteAutorizacion,
    PaginaDocumentoDetectada,
    completar_notas_desde_expediente,
)
from app.dominio.completitud_pago import completar_vacios
from app.dominio.modelos import (
    Campo,
    DocumentoExpediente,
    Expediente,
    InformeSupervision,
    Origen,
    TipoDocumento,
)
from app.dominio.tramite_pago import (
    PerfilSupervisor,
    TramitePago,
    construir_nombres_paquetes_secop,
    precargar_tramite_pago,
    sincronizar_pagos_en_informe,
)
from app.puertos.extraccion import DocumentoLeido
from app.servicios.extraccion_campos import construir_expediente
from app.servicios.generador_formatos_pago import generar_grf_f_089
from app.servicios.ingesta import Expedientes, clasificar_documentos


_CACHE_PAGINAS_PDF: dict[tuple[str, int, int], tuple[tuple[str, str], ...]] = {}
_MAX_CACHE_ARCHIVOS_PDF = 256


def _leer_paginas_pdf_con_cache(ruta: str, nombre: str) -> tuple[tuple[str, str], ...]:
    """Lee ``(texto, codigo_formato)`` por página, cacheando por ruta, fecha y tamaño."""
    try:
        st = os.stat(ruta)
    except OSError:
        return ()
    clave = (ruta, st.st_mtime_ns, st.st_size)
    en_cache = _CACHE_PAGINAS_PDF.get(clave)
    if en_cache is not None:
        return en_cache
    try:
        lector = PdfReader(ruta)
    except Exception:
        return ()
    paginas: list[tuple[str, str]] = []
    for pagina in lector.pages:
        try:
            texto = pagina.extract_text() or ""
        except Exception:
            texto = ""
        codigo_pag = (
            codigo_formato(DocumentoLeido(nombre=nombre, paginas=(texto,))) or ""
            if texto
            else ""
        )
        paginas.append((texto, codigo_pag))
    resultado = tuple(paginas)
    if len(_CACHE_PAGINAS_PDF) >= _MAX_CACHE_ARCHIVOS_PDF:
        _CACHE_PAGINAS_PDF.pop(next(iter(_CACHE_PAGINAS_PDF)))
    _CACHE_PAGINAS_PDF[clave] = resultado
    return resultado


def escanear_paginas_expediente(
    expedientes: Expedientes,
    carpeta: str,
    tipos_por_nombre: dict[str, TipoDocumento] | None = None,
) -> tuple[PaginaDocumentoDetectada, ...]:
    """Lee el texto ligero de cada página PDF del repositorio para mapear roles."""
    if not carpeta:
        return ()
    try:
        rutas = expedientes.archivos(carpeta)
    except ValueError:
        return ()
    mapa_tipos = tipos_por_nombre or {}
    resultado: list[PaginaDocumentoDetectada] = []
    for ruta in rutas:
        nombre = os.path.basename(ruta)
        if not nombre.lower().endswith(".pdf"):
            continue
        tipo_doc = mapa_tipos.get(nombre) or clasificar_por_nombre(nombre) or TipoDocumento.DESCONOCIDO
        for idx, (texto, codigo_pag) in enumerate(
            _leer_paginas_pdf_con_cache(ruta, nombre), start=1
        ):
            resultado.append(
                PaginaDocumentoDetectada(
                    archivo=nombre,
                    numero_pagina=idx,
                    texto=texto,
                    tipo_documento=tipo_doc,
                    codigo_formato=codigo_pag,
                )
            )
    return tuple(resultado)


def _fusionar_expediente_solo_vacios(base: Expediente, nuevo: Expediente) -> Expediente:
    """Complementa el expediente del contrato sin sobrescribir datos ya confirmados."""
    nombres_prev = {d.nombre.lower() for d in base.documentos}
    docs_extra = tuple(d for d in nuevo.documentos if d.nombre.lower() not in nombres_prev)

    facturas_prev = {
        (f.numero.strip().lower(), f.fecha) for f in base.facturas
    }
    facturas_extra = tuple(
        f for f in nuevo.facturas if (f.numero.strip().lower(), f.fecha) not in facturas_prev
    )

    aportes_prev = {(a.planilla.strip(), a.periodo.strip()) for a in base.aportes_seguridad_social}
    aportes_extra = tuple(
        a
        for a in nuevo.aportes_seguridad_social
        if (a.planilla.strip(), a.periodo.strip()) not in aportes_prev
    )

    ant_prev = {
        (a.tipo, a.documento_consultado.strip(), a.fecha) for a in base.antecedentes
    }
    ant_extra = tuple(
        a
        for a in nuevo.antecedentes
        if (a.tipo, a.documento_consultado.strip(), a.fecha) not in ant_prev
    )

    sop_prev = {
        (s.tipo_documento, s.numero.strip(), s.fecha, s.numero_cuenta.strip())
        for s in base.soportes_ejecucion
    }
    sop_extra = tuple(
        s
        for s in nuevo.soportes_ejecucion
        if (s.tipo_documento, s.numero.strip(), s.fecha, s.numero_cuenta.strip()) not in sop_prev
    )

    notas_prev = {
        (n.codigo_movimiento, n.numero_nota.strip()) for n in base.notas_entrada_almacen
    }
    notas_extra = tuple(
        n
        for n in nuevo.notas_entrada_almacen
        if (n.codigo_movimiento, n.numero_nota.strip()) not in notas_prev
    )

    rps_prev = {r.numero.strip() for r in base.registros_presupuestales if r.numero.strip()}
    rps_extra = tuple(
        r
        for r in nuevo.registros_presupuestales
        if r.numero.strip() and r.numero.strip() not in rps_prev
    )

    return replace(
        base,
        numero_proceso=base.numero_proceso or nuevo.numero_proceso,
        objeto=base.objeto or nuevo.objeto,
        numero_contrato=base.numero_contrato or nuevo.numero_contrato,
        adjudicatario=base.adjudicatario or nuevo.adjudicatario,
        nit_adjudicatario=base.nit_adjudicatario or nuevo.nit_adjudicatario,
        lugar_ejecucion=base.lugar_ejecucion or nuevo.lugar_ejecucion,
        valor_adjudicado=base.valor_adjudicado if base.valor_adjudicado is not None else nuevo.valor_adjudicado,
        fecha_suscripcion=base.fecha_suscripcion or nuevo.fecha_suscripcion,
        fecha_inicio=base.fecha_inicio or nuevo.fecha_inicio,
        fecha_terminacion=base.fecha_terminacion or nuevo.fecha_terminacion,
        supervisor=base.supervisor or nuevo.supervisor,
        cdp=base.cdp or nuevo.cdp,
        registro_presupuestal=base.registro_presupuestal or nuevo.registro_presupuestal,
        registros_presupuestales=base.registros_presupuestales + rps_extra,
        documentos=base.documentos + docs_extra,
        facturas=base.facturas + facturas_extra,
        aportes_seguridad_social=base.aportes_seguridad_social + aportes_extra,
        antecedentes=base.antecedentes + ant_extra,
        soportes_ejecucion=base.soportes_ejecucion + sop_extra,
        notas_entrada_almacen=base.notas_entrada_almacen + notas_extra,
    )


def _complementar_informe_solo_vacios(
    informe: InformeSupervision,
    expediente: Expediente,
) -> InformeSupervision:
    """Rellena únicamente los campos generales vacíos del informe GCCON-F-031."""

    def _si_vacio(actual: Campo, valor: str, doc: str = "") -> Campo:
        if actual.diligenciado or not valor.strip():
            return actual
        return Campo(valor.strip(), Origen(doc, 1) if doc else None)

    return replace(
        informe,
        numero_contrato=_si_vacio(informe.numero_contrato, expediente.numero_contrato),
        objeto=_si_vacio(informe.objeto, expediente.objeto),
        contratista=_si_vacio(informe.contratista, expediente.adjudicatario),
        documento_contratista=_si_vacio(
            informe.documento_contratista, expediente.nit_adjudicatario
        ),
        lugar_ejecucion=_si_vacio(informe.lugar_ejecucion, expediente.lugar_ejecucion),
    )


def enriquecer_desde_nuevos_archivos(
    guardado: Any,
    rutas_nuevas: Sequence[str],
    *,
    perfil_supervisor: PerfilSupervisor | None,
    hoy: date,
    ahora: datetime,
    pago_id: str = "",
) -> dict[str, int]:
    """Extrae información de archivos recién subidos y rellena solo campos vacíos."""
    if not rutas_nuevas:
        return {"documentos_procesados": 0, "notas_agregadas": 0}
    try:
        clasificados = clasificar_documentos(tuple(rutas_nuevas))
        extraido, _ = construir_expediente(clasificados)
    except Exception:
        # Si un PDF es escaneado o no admite extracción automática, sigue guardado en el
        # repositorio como documento del expediente para ensamblar el paquete PDF.
        docs_manuales = tuple(
            DocumentoExpediente(
                nombre=os.path.basename(r),
                tipo=clasificar_por_nombre(os.path.basename(r)) or TipoDocumento.DESCONOCIDO,
                ruta=r,
            )
            for r in rutas_nuevas
        )
        nombres_prev = {d.nombre.lower() for d in guardado.expediente.documentos}
        faltan = tuple(d for d in docs_manuales if d.nombre.lower() not in nombres_prev)
        guardado.expediente = replace(
            guardado.expediente, documentos=guardado.expediente.documentos + faltan
        )
        return {"documentos_procesados": len(faltan), "notas_agregadas": 0}

    guardado.expediente = _fusionar_expediente_solo_vacios(guardado.expediente, extraido)
    guardado.informe = _complementar_informe_solo_vacios(guardado.informe, guardado.expediente)

    notas_agregadas = 0
    if guardado.gestion_pagos.tramites:
        nuevos_tramites: list[TramitePago] = []
        for tramite in guardado.gestion_pagos.tramites:
            otros = tuple(
                t for t in guardado.gestion_pagos.tramites if t.identificador != tramite.identificador
            )
            base = precargar_tramite_pago(
                guardado.expediente,
                guardado.informe,
                guardado.verificacion_entrega,
                numero_pago=tramite.numero_pago,
                hoy=hoy,
                naturaleza=tramite.naturaleza,
                ahora=ahora,
                perfil_supervisor=perfil_supervisor,
                factura_numero=tramite.comunicacion_obligacion.numero_factura or None,
                recibidas_ids=tramite.recibidas_ids,
                otros_pagos=otros,
            )
            completado = completar_vacios(tramite, base)
            if (not pago_id or tramite.identificador == pago_id) and guardado.expediente.notas_entrada_almacen:
                completado, agregadas = completar_notas_desde_expediente(
                    completado, guardado.expediente.notas_entrada_almacen
                )
                notas_agregadas += agregadas
            nuevos_tramites.append(replace(completado, actualizado_en=ahora))
        guardado.gestion_pagos = replace(guardado.gestion_pagos, tramites=tuple(nuevos_tramites))
        guardado.informe = sincronizar_pagos_en_informe(
            guardado.informe, guardado.expediente, guardado.gestion_pagos.tramites
        )

    return {
        "documentos_procesados": len(rutas_nuevas),
        "notas_agregadas": notas_agregadas,
    }


def _resolver_ruta_archivo(expedientes: Expedientes, carpeta: str, nombre: str) -> str | None:
    try:
        for ruta in expedientes.archivos(carpeta):
            if os.path.basename(ruta) == nombre:
                return ruta
    except ValueError:
        return None
    return None


def ensamblar_pdf_grupo(
    expedientes: Expedientes,
    carpeta: str,
    diagnostico: DiagnosticoAutorizacionPago,
    grupo: GrupoPaqueteAutorizacion,
) -> tuple[bytes | None, int]:
    """Ensambla ``FV_``, ``GF_`` o ``GC_`` en el orden oficial desde los archivos del repositorio."""
    escritor = PdfWriter()
    paginas_agregadas = 0
    vistos: set[tuple[str, int]] = set()
    lectores: dict[str, PdfReader] = {}

    for item in diagnostico.items:
        if not item.aplica or item.definicion.grupo != grupo or not item.fuentes:
            continue
        for fuente in item.fuentes:
            ruta = _resolver_ruta_archivo(expedientes, carpeta, fuente.archivo)
            if not ruta:
                continue
            lector = lectores.get(ruta)
            if lector is None:
                try:
                    lector = PdfReader(ruta)
                except Exception:
                    continue
                lectores[ruta] = lector
            indices = fuente.paginas if fuente.paginas else tuple(range(1, len(lector.pages) + 1))
            for num_pag in indices:
                if num_pag < 1 or num_pag > len(lector.pages):
                    continue
                clave = (fuente.archivo, num_pag)
                if clave in vistos:
                    continue
                vistos.add(clave)
                escritor.add_page(lector.pages[num_pag - 1])
                paginas_agregadas += 1

    if paginas_agregadas == 0:
        return None, 0
    buffer = io.BytesIO()
    escritor.write(buffer)
    return buffer.getvalue(), paginas_agregadas


def generar_correo_autorizacion_txt(correos: CorreosAutorizacionPago) -> str:
    """Genera el texto plano UTF-8 con ambos bloques del correo listos para copiar."""
    return (
        f"ASUNTO:\n{correos.asunto_estandar}\n\n"
        "------------------------------------------------------------\n"
        "1. SOLICITUD DEL SUPERVISOR A SUBDIRECCIÓN\n"
        "------------------------------------------------------------\n"
        f"Para: {correos.solicitud_supervisor.para}\n"
        f"De: {correos.solicitud_supervisor.de}\n\n"
        f"{correos.solicitud_supervisor.cuerpo}\n\n"
        "------------------------------------------------------------\n"
        "2. AUTORIZACIÓN DE SUBDIRECCIÓN A RECURSOS FINANCIEROS\n"
        "------------------------------------------------------------\n"
        f"Para: {correos.autorizacion_subdireccion.para}\n"
        f"De: {correos.autorizacion_subdireccion.de}\n\n"
        f"{correos.autorizacion_subdireccion.cuerpo}\n"
    )


def generar_correo_autorizacion_docx(
    correos: CorreosAutorizacionPago,
    ruta_salida: str,
) -> None:
    """Genera el Word con el asunto y los dos bloques del correo de autorización."""
    documento = docx.Document()
    p_asunto = documento.add_paragraph()
    p_asunto.add_run("ASUNTO:").bold = True
    documento.add_paragraph(correos.asunto_estandar)

    documento.add_heading("1. Solicitud del supervisor a Subdirección", level=2)
    p_meta1 = documento.add_paragraph()
    p_meta1.add_run("Para: ").bold = True
    p_meta1.add_run(correos.solicitud_supervisor.para)
    for parrafo in correos.solicitud_supervisor.cuerpo.split("\n\n"):
        documento.add_paragraph(parrafo)

    documento.add_heading("2. Autorización de Subdirección a Recursos Financieros", level=2)
    for parrafo in correos.autorizacion_subdireccion.cuerpo.split("\n\n"):
        documento.add_paragraph(parrafo)

    os.makedirs(os.path.dirname(os.path.abspath(ruta_salida)), exist_ok=True)
    documento.save(ruta_salida)


def _texto_resumen_paquete(diagnostico: DiagnosticoAutorizacionPago) -> str:
    lineas = [
        "ESTADO DEL PAQUETE DE AUTORIZACIÓN DE PAGO",
        "============================================",
        f"Documentos exigidos listos: {diagnostico.listos_total} de {diagnostico.exigidos_total}",
        f"Estado: {'BORRADOR (requiere revisión o soportes faltantes)' if diagnostico.es_borrador else 'COMPLETO Y SIN ALERTAS CRÍTICAS'}",
        "",
    ]
    if diagnostico.faltantes:
        lineas.append("DOCUMENTOS FALTANTES:")
        for item in diagnostico.faltantes:
            lineas.append(f"- [{item.definicion.grupo.value.upper()}] {item.definicion.titulo}")
        lineas.append("")
    if diagnostico.alertas:
        lineas.append("ALERTAS DE REVISIÓN CRUZADA:")
        for alerta in diagnostico.alertas:
            lineas.append(f"- [{alerta.severidad.value.upper()}] {alerta.titulo}: {alerta.detalle}")
        lineas.append("")
    return "\n".join(lineas)


def generar_paquete_autorizacion_zip(
    expedientes: Expedientes,
    carpeta: str,
    tramite: TramitePago,
    diagnostico: DiagnosticoAutorizacionPago,
    nombre_proceso: str,
) -> tuple[bytes, str]:
    """Empaqueta ``FV_``, ``GF_``, ``GC_``, ``GRF-F-089``, correo (.docx/.txt) y estado."""
    com = tramite.comunicacion_obligacion
    nombres = construir_nombres_paquetes_secop(
        com.numero_factura or tramite.relacion_almacen.numero_factura,
        com.nit_cedula or tramite.acta_recibo.nit_cedula,
        com.numero_rp,
        tramite.mes_cobro,
        tramite.anio_cobro,
    )
    etiqueta_estado = "BORRADOR_" if diagnostico.es_borrador else ""
    nombre_zip = f"Autorizacion_Pago_{tramite.numero_pago}_{etiqueta_estado}{nombre_proceso}.zip"
    salida = io.BytesIO()

    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(
        salida, "w", compression=zipfile.ZIP_DEFLATED
    ) as zf:
        for grupo, nombre_pdf in (
            (GrupoPaqueteAutorizacion.FV, nombres.fv),
            (GrupoPaqueteAutorizacion.GF, nombres.gf),
            (GrupoPaqueteAutorizacion.GC, nombres.gc),
        ):
            pdf_bytes, _ = ensamblar_pdf_grupo(expedientes, carpeta, diagnostico, grupo)
            if pdf_bytes:
                zf.writestr(nombre_pdf, pdf_bytes)

        ruta_grf089 = os.path.join(tmp, f"GRF-F-089_Pago_{tramite.numero_pago}_{nombre_proceso}.docx")
        generar_grf_f_089(com, ruta_grf089, por_confirmar=tramite.campos_por_confirmar)
        zf.write(ruta_grf089, os.path.basename(ruta_grf089))

        ruta_correo_docx = os.path.join(
            tmp, f"Correo_Autorizacion_Pago_{tramite.numero_pago}_{nombre_proceso}.docx"
        )
        generar_correo_autorizacion_docx(diagnostico.correos, ruta_correo_docx)
        zf.write(ruta_correo_docx, os.path.basename(ruta_correo_docx))

        zf.writestr(
            f"Correo_Autorizacion_Pago_{tramite.numero_pago}_{nombre_proceso}.txt",
            generar_correo_autorizacion_txt(diagnostico.correos).encode("utf-8"),
        )
        zf.writestr(
            "LEAME_Estado_Paquete.txt",
            _texto_resumen_paquete(diagnostico).encode("utf-8"),
        )

    return salida.getvalue(), nombre_zip
