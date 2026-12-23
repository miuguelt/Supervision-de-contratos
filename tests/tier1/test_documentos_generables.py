"""Tier 1 — Catálogo puro de documentos generables (100 % funciones y ramas, sin mocks)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.dominio.autorizacion_pago import (
    BloqueCorreoAutorizacion,
    CATALOGO_DOCUMENTOS_AUTORIZACION,
    CorreosAutorizacionPago,
    DiagnosticoAutorizacionPago,
    EstadoDocumentoAutorizacion,
    GrupoPaqueteAutorizacion,
)
from app.dominio.documentos_generables import (
    CategoriaDocumentoGenerable,
    CorreoGenerable,
    EstadoDocumentoGenerable,
    FormatoDocumentoGenerable,
)
from app.dominio.documentos_generables_secciones import construir_catalogo_documentos
from app.dominio.modelos import (
    BitacoraModificaciones,
    Campo,
    DetalleJustificacionModificacion,
    ElementoEntrega,
    EvidenciaEntrega,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    ItemPrecio,
    VerificacionEntrega,
)
from app.dominio.modelos_prefactura import (
    DatosPrefactura,
    ResultadoValidacionPrefactura,
    VeredictoPrefactura,
)
from app.dominio.tramite_pago import (
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    GestionPagosContrato,
    NotaEntradaAlmacen,
    TramitePago,
)

pytestmark = pytest.mark.tier1


def _buscar(catalogo, codigo: str):
    for doc in catalogo.documentos:
        if doc.codigo == codigo:
            return doc
    raise AssertionError(f"No existe el documento {codigo}")


def test_contrato_vacio_reporta_estados_reales_sin_inventar() -> None:
    catalogo = construir_catalogo_documentos(
        contrato_id="c-1",
        numero_proceso="MC-001",
        expediente=Expediente(),
        informe=InformeSupervision(),
        bitacora=BitacoraModificaciones(),
        verificacion_entrega=VerificacionEntrega(),
        gestion_pagos=GestionPagosContrato(),
    )

    assert catalogo.contrato_id == "c-1"
    assert catalogo.pago_seleccionado_id == ""
    assert catalogo.pagos == ()
    assert catalogo.total == len(catalogo.documentos)
    assert catalogo.total == catalogo.listos + catalogo.borradores + catalogo.no_disponibles
    assert len(catalogo.categorias) == 6

    assert _buscar(catalogo, "informe-gccon-f-031").estado is EstadoDocumentoGenerable.BORRADOR
    assert _buscar(catalogo, "informe-adicion-gccon-f-031").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "anexo-analisis").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "items-contrato-xlsx").estado is EstadoDocumentoGenerable.BORRADOR
    assert _buscar(catalogo, "modificacion-items-xlsx").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "modificacion-soportes-zip").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "modificacion-correo-subdireccion").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "entrega-acta-docx").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "entrega-reporte-html").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "entrega-evidencias-zip").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "entrega-qr-svg").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "pago-gil-f-010").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "aut-paquete-zip").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "respaldo-contrato-zip").estado is EstadoDocumentoGenerable.BORRADOR


def test_contrato_completo_con_modificacion_entrega_pagos_y_autorizacion() -> None:
    hoy = date(2026, 12, 23)
    ahora = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)

    expediente = Expediente(
        items=(ItemPrecio(numero=1, descripcion="Pintura", unidad="GAL", cantidad=Decimal("2"), valor_adjudicado=Decimal("50000")),),
    )
    detalle = DetalleJustificacionModificacion(
        activa=True,
        items=(ItemModificacion(numero=1, descripcion="Pintura", unidad="GAL", cantidad_inicial=Decimal("2"), cantidad_modificada=Decimal("1"), valor_unitario=Decimal("50000")),),
    )
    informe = InformeSupervision(
        detalle_modificacion=detalle,
        numero_contrato=Campo("C-100"),
        fecha_suscripcion=Campo("2026-01-10"),
        objeto=Campo("Compra de materiales"),
        contratista=Campo("Proveedor SAS"),
        documento_contratista=Campo("900123456"),
        lugar_ejecucion=Campo("Vélez"),
        fecha_inicio=Campo("2026-01-15"),
        plazo_inicial=Campo("30 días"),
        valor_inicial=Campo("$ 100.000"),
        fecha_terminacion=Campo("2026-02-15"),
        valor_actual=Campo("$ 100.000"),
        forma_pago=Campo("Pago único"),
        numero_informe=Campo("1"),
        periodo_informe=Campo("Enero 2026"),
    )

    entrega_abierta = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e-1",
                numero=1,
                descripcion="Pintura",
                unidad="GAL",
                cantidad_contratada=Decimal("2"),
                evidencias=(EvidenciaEntrega(identificador="ev-1", archivo="foto.jpg", nombre_original="foto.jpg", tipo_mime="image/jpeg", subido_en=ahora),),
            ),
        ),
        token_publico="tok-123",
        enlace_publico_activo=True,
        cerrada=False,
    )

    pago1 = TramitePago(identificador="p-1", numero_pago=1)
    pago2 = TramitePago(
        identificador="p-2",
        numero_pago=2,
        acta_recibo=DatosActaRecibo(
            acta_numero="1",
            fecha=hoy,
            ciudad_municipio="Vélez",
            codigo_regional="68",
            centro_costo="CGAO",
            codigo_centro_costo="9548",
            tipo_adquisicion="Compra",
            tipo_entrega="Única",
            numero_acto_administrativo="C-100",
            fecha_acto_administrativo=hoy,
            rubro_presupuestal="A-02-02-01",
            proveedor="Proveedor SAS",
            nit_cedula="900123456",
            valor_total=Decimal("100000"),
            fecha_vencimiento=hoy,
            objeto="Compra",
            cantidad_devolutivos=Decimal("0"),
            cantidad_consumo=Decimal("2"),
            observaciones_fichas="Sin novedad",
            supervisor_nombre="Supervisor Demo",
            supervisor_identificacion="12345",
            supervisor_correo="sup@sena.edu.co",
            supervisor_cargo="Instructor",
            supervisor_contacto="3000000000",
        ),
        relacion_almacen=DatosRelacionAlmacen(
            fecha_diligenciamiento=hoy,
            numero_contrato="C-100",
            fecha_suscripcion=hoy,
            regional_centro_ejecucion="68-9548",
            contratista="Proveedor SAS",
            nit_cedula="900123456",
            objeto="Compra",
            numero_factura="FE-2",
            fecha_factura=hoy,
            ordenador_gasto="Director",
            cargo_ordenador="Subdirector",
            notas=(NotaEntradaAlmacen(item=1, regional_centro="68-9548", codigo_movimiento="102", numero_nota="NE-1", fecha=hoy, valor=Decimal("100000")),),
            supervisor_nombre="Supervisor Demo",
            supervisor_cargo="Instructor",
            supervisor_cedula="12345",
            supervisor_correo="sup@sena.edu.co",
        ),
        comunicacion_obligacion=DatosComunicacionObligacion(
            numero_contrato="C-100",
            objeto="Compra",
            proveedor="Proveedor SAS",
            nit_cedula="900123456",
            numero_rp="123",
            numero_factura="FE-2",
            valor_antes_iva=Decimal("100000"),
            valor_iva=Decimal("0"),
        ),
    )

    prefactura = ResultadoValidacionPrefactura(
        identificador="val-001",
        validado_en=ahora,
        veredicto=VeredictoPrefactura.CONFORME,
        datos=DatosPrefactura(numero_prefactura="PF-99"),
    )

    def_fv = next(d for d in CATALOGO_DOCUMENTOS_AUTORIZACION if d.grupo is GrupoPaqueteAutorizacion.FV)
    def_gf = next(d for d in CATALOGO_DOCUMENTOS_AUTORIZACION if d.grupo is GrupoPaqueteAutorizacion.GF)
    diagnostico = DiagnosticoAutorizacionPago(
        items=(
            EstadoDocumentoAutorizacion(definicion=def_fv, aplica=True, cubierto=True),
            EstadoDocumentoAutorizacion(definicion=def_gf, aplica=True, cubierto=True),
            EstadoDocumentoAutorizacion(definicion=def_gf, aplica=True, cubierto=False),
        ),
        faltantes=(EstadoDocumentoAutorizacion(definicion=def_gf, aplica=True, cubierto=False),),
        cubiertos=(
            EstadoDocumentoAutorizacion(definicion=def_fv, aplica=True, cubierto=True),
            EstadoDocumentoAutorizacion(definicion=def_gf, aplica=True, cubierto=True),
        ),
        alertas=(),
        correos=CorreosAutorizacionPago(
            asunto_estandar="Autorización de pago",
            solicitud_supervisor=BloqueCorreoAutorizacion(para="a@sena.edu.co", de="s@sena.edu.co", asunto="A", cuerpo="C"),
            autorizacion_subdireccion=BloqueCorreoAutorizacion(para="b@sena.edu.co", de="d@sena.edu.co", asunto="B", cuerpo="D"),
        ),
        listos_total=2,
        exigidos_total=3,
        es_borrador=True,
    )

    catalogo = construir_catalogo_documentos(
        contrato_id="c-2",
        numero_proceso="MC-002",
        expediente=expediente,
        informe=informe,
        bitacora=BitacoraModificaciones(),
        verificacion_entrega=entrega_abierta,
        gestion_pagos=GestionPagosContrato(
            tramites=(pago1, pago2),
            validaciones_prefactura=(prefactura,),
        ),
        pago_id="p-2",
        diagnostico_autorizacion=diagnostico,
        correo_tramite_modificacion=("Asunto mod", "Cuerpo mod"),
        correos_pago=(CorreoGenerable("almacen", "Correo a Almacén", "Desc", "Asunto", "Cuerpo"),),
        tiene_carpeta=True,
        tiene_soportes_modificacion=True,
    )

    assert catalogo.pago_seleccionado_id == "p-2"
    assert [p.identificador for p in catalogo.pagos] == ["p-1", "p-2"]
    assert catalogo.pagos[0].etiqueta == "Pago 1"
    assert catalogo.pagos[1].etiqueta == "Pago 2 · FE-2"
    assert _buscar(catalogo, "items-contrato-xlsx").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "prefactura-comparativo-val-001").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "modificacion-items-xlsx").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "modificacion-soportes-zip").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "modificacion-correo-subdireccion").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "modificacion-correo-subdireccion").formato is FormatoDocumentoGenerable.CORREO
    assert _buscar(catalogo, "entrega-acta-docx").estado is EstadoDocumentoGenerable.BORRADOR
    assert _buscar(catalogo, "entrega-reporte-html").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "entrega-evidencias-zip").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "entrega-qr-svg").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "pago-correo-almacen").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "aut-pdf-fv").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "aut-pdf-gf").estado is EstadoDocumentoGenerable.BORRADOR
    assert _buscar(catalogo, "aut-pdf-gc").estado is EstadoDocumentoGenerable.NO_DISPONIBLE
    assert _buscar(catalogo, "respaldo-contrato-zip").estado is EstadoDocumentoGenerable.LISTO
    cat_sup = next(c for c in catalogo.categorias if c.codigo is CategoriaDocumentoGenerable.SUPERVISION)
    assert cat_sup.total == 5


def test_entrega_cerrada_y_pago_id_inexistente_usa_el_ultimo_pago() -> None:
    def_fv = next(d for d in CATALOGO_DOCUMENTOS_AUTORIZACION if d.grupo is GrupoPaqueteAutorizacion.FV)
    diag_listo = DiagnosticoAutorizacionPago(
        items=(EstadoDocumentoAutorizacion(definicion=def_fv, aplica=True, cubierto=True),),
        faltantes=(),
        cubiertos=(EstadoDocumentoAutorizacion(definicion=def_fv, aplica=True, cubierto=True),),
        alertas=(),
        correos=CorreosAutorizacionPago(
            asunto_estandar="Autorización de pago",
            solicitud_supervisor=BloqueCorreoAutorizacion(para="a@sena.edu.co", de="s@sena.edu.co", asunto="A", cuerpo="C"),
            autorizacion_subdireccion=BloqueCorreoAutorizacion(para="b@sena.edu.co", de="d@sena.edu.co", asunto="B", cuerpo="D"),
        ),
        listos_total=1,
        exigidos_total=1,
        es_borrador=False,
    )
    catalogo = construir_catalogo_documentos(
        contrato_id="c-3",
        numero_proceso="MC-003",
        expediente=Expediente(),
        informe=InformeSupervision(),
        bitacora=BitacoraModificaciones(),
        verificacion_entrega=VerificacionEntrega(
            elementos=(ElementoEntrega(identificador="e-1", numero=1, descripcion="Item", unidad="UND", cantidad_contratada=Decimal("1")),),
            cerrada=True,
        ),
        gestion_pagos=GestionPagosContrato(
            tramites=(
                TramitePago(identificador="p-a", numero_pago=1),
                TramitePago(identificador="p-b", numero_pago=2),
            )
        ),
        pago_id="no-existe",
        diagnostico_autorizacion=diag_listo,
    )
    assert catalogo.pago_seleccionado_id == "p-b"
    assert _buscar(catalogo, "entrega-acta-docx").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "aut-paquete-zip").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "aut-correo-docx").estado is EstadoDocumentoGenerable.LISTO
    assert _buscar(catalogo, "aut-correo-txt").estado is EstadoDocumentoGenerable.LISTO
    # Singular en motivo de 1 campo pendiente
    informe_1_pend = InformeSupervision(
        numero_contrato=Campo("C-1"),
        fecha_suscripcion=Campo("2026-01-01"),
        objeto=Campo("Objeto"),
        contratista=Campo("Contratista"),
        documento_contratista=Campo("900"),
        lugar_ejecucion=Campo("Vélez"),
        fecha_inicio=Campo("2026-01-01"),
        plazo_inicial=Campo("1 mes"),
        valor_inicial=Campo("100"),
        fecha_terminacion=Campo("2026-02-01"),
        valor_actual=Campo("100"),
        forma_pago=Campo("Único"),
        numero_informe=Campo("1"),
        periodo_informe=Campo(""),
    )
    cat_1 = construir_catalogo_documentos(
        contrato_id="c-4",
        numero_proceso="MC-004",
        expediente=Expediente(),
        informe=informe_1_pend,
        bitacora=BitacoraModificaciones(),
        verificacion_entrega=VerificacionEntrega(),
        gestion_pagos=GestionPagosContrato(),
    )
    assert "1 campo" in _buscar(cat_1, "informe-gccon-f-031").motivo
