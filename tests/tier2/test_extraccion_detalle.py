"""Tier 2 — extracción con documentos incompletos o mal formados.

El expediente de muestra está bien armado, así que no ejercita los caminos en los que falta
un dato. Estas pruebas usan documentos construidos a mano para comprobar lo que importa de
verdad: que un campo ausente quede ausente, y no en un valor inventado.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.dominio.modelos import GrupoObligacion, ModalidadSeleccion, TipoDocumento
from app.puertos.extraccion import DocumentoLeido, Tabla
from app.servicios.extraccion_campos import (
    DocumentoClasificado,
    construir_expediente,
    leer_cdp,
    leer_cotizacion,
    leer_estudio_mercado,
    leer_estudios_previos,
    leer_exportacion_secop,
    leer_informe_evaluacion,
)

pytestmark = pytest.mark.tier2


def clasificado(
    tipo: TipoDocumento,
    paginas: tuple[str, ...] = ("",),
    tablas: tuple[Tabla, ...] = (),
    nombre: str = "documento.pdf",
) -> DocumentoClasificado:
    return DocumentoClasificado(
        DocumentoLeido(nombre=nombre, paginas=paginas, tablas=tablas), tipo
    )


# --------------------------------------------------------------------------------------
# Exportación del SECOP II
# --------------------------------------------------------------------------------------


def test_una_exportacion_vacia_no_produce_datos() -> None:
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",)))
    assert datos == {}


def test_la_duracion_en_meses_se_convierte_a_dias() -> None:
    tabla = Tabla(pagina=1, filas=(("Duración del contrato: 2 ( Meses )",),))
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",), (tabla,)))
    assert datos["plazo_dias"] == 60


def test_la_modalidad_se_reconoce_por_su_nombre() -> None:
    tabla = Tabla(pagina=1, filas=(("Modalidad: Licitación pública",),))
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",), (tabla,)))
    assert datos["modalidad"] is ModalidadSeleccion.LICITACION_PUBLICA


def test_la_adjudicacion_sin_fila_siguiente_no_inventa_adjudicatario() -> None:
    tabla = Tabla(pagina=1, filas=(("Adjudicatario", "Valor Adjudicado"),))
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",), (tabla,)))
    assert "adjudicatario" not in datos
    assert "valor_adjudicado" not in datos


def test_la_adjudicacion_sin_valor_en_pesos_toma_solo_el_nombre() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("Adjudicatario", "Valor Adjudicado"),
            ("COMERCIALIZADORA DE PRUEBA SAS", "pendiente"),
        ),
    )
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",), (tabla,)))
    assert datos["adjudicatario"] == "COMERCIALIZADORA DE PRUEBA SAS"
    assert "valor_adjudicado" not in datos


def test_las_ofertas_recibidas_se_cuentan_de_la_lista_de_proveedores() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("Posición", "Estado", "Proveedor"),
            ("1", "Pendiente", "UT UTPC"),
            ("2", "Pendiente", "OTRA SAS"),
            ("", "", "fila sin posición"),
        ),
    )
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",), (tabla,)))
    assert datos["ofertas_recibidas"] == 2


def test_un_amparo_del_cronograma_sin_fecha_no_entra() -> None:
    tabla = Tabla(pagina=1, filas=(("Presentación de Ofertas sin fecha publicada",),))
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",), (tabla,)))
    assert "cronograma" not in datos


def test_el_cronograma_toma_la_fecha_que_sigue_al_hito() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(("Presentación de Ofertas 29/09/2026 5:00:00 PM ((UTC-05:00) Bogotá)",),),
    )
    datos = leer_exportacion_secop(clasificado(TipoDocumento.EXPORTACION_SECOP, ("",), (tabla,)))
    assert datos["cronograma"][0].fecha == date(2026, 9, 29)


# --------------------------------------------------------------------------------------
# Estudio de mercado
# --------------------------------------------------------------------------------------


def test_un_estudio_sin_encabezado_no_devuelve_items() -> None:
    tabla = Tabla(pagina=1, filas=(("1", "Balón", "UND", "2", "100", "120", "110"),))
    assert leer_estudio_mercado(clasificado(TipoDocumento.ESTUDIO_MERCADO, ("",), (tabla,))) == ()


def test_una_fila_sin_descripcion_se_descarta() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("ITEM", "DESCRIPCION DEL ELEMENTO", "UNIDAD", "Cantidad", "Proveedor A", "Valor promedio"),
            ("1", "", "UND", "2", "100", "100"),
            ("2", "Balón de 65 cm", "UND", "2", "100", "100"),
        ),
    )
    items = leer_estudio_mercado(clasificado(TipoDocumento.ESTUDIO_MERCADO, ("",), (tabla,)))
    assert [item.numero for item in items] == [2]


def test_una_cotizacion_en_cero_no_se_registra() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("ITEM", "DESCRIPCION DEL ELEMENTO", "UNIDAD", "Cantidad", "Proveedor A", "Valor promedio"),
            ("1", "Balón de 65 cm", "UND", "2", "0", "0"),
        ),
    )
    items = leer_estudio_mercado(clasificado(TipoDocumento.ESTUDIO_MERCADO, ("",), (tabla,)))
    assert items[0].cotizaciones == ()


def test_una_fila_sin_cantidad_asume_una_unidad() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("ITEM", "DESCRIPCION DEL ELEMENTO", "UNIDAD", "Cantidad", "Proveedor A", "Valor promedio"),
            ("1", "Balón de 65 cm", "UND", "", "100.000", "100.000"),
        ),
    )
    items = leer_estudio_mercado(clasificado(TipoDocumento.ESTUDIO_MERCADO, ("",), (tabla,)))
    assert items[0].cantidad == Decimal(1)


# --------------------------------------------------------------------------------------
# Estudios previos
# --------------------------------------------------------------------------------------


def test_unos_estudios_previos_vacios_no_producen_datos() -> None:
    datos = leer_estudios_previos(clasificado(TipoDocumento.ESTUDIOS_PREVIOS, ("",)))
    assert datos == {}


def test_el_plazo_en_meses_de_los_estudios_previos() -> None:
    pagina = "El término de ejecución del negocio jurídico será de tres (3) meses calendario."
    datos = leer_estudios_previos(clasificado(TipoDocumento.ESTUDIOS_PREVIOS, (pagina,)))
    assert datos["plazo_dias"] == 90


def test_una_seccion_de_obligaciones_sin_numerales_se_toma_completa() -> None:
    pagina = (
        "2.8.3 OBLIGACIONES DE SEGURIDAD Y SALUD EN EL TRABAJO "
        "Relación del personal que ingresa a las instalaciones con su respectivo pago de "
        "seguridad social y certificados de afiliación. PLAZO DE EJECUCIÓN"
    )
    datos = leer_estudios_previos(clasificado(TipoDocumento.ESTUDIOS_PREVIOS, (pagina,)))
    obligaciones = datos["obligaciones"]
    assert len(obligaciones) == 1
    assert obligaciones[0].grupo is GrupoObligacion.SEGURIDAD_SALUD


def test_un_numeral_demasiado_corto_no_cuenta_como_obligacion() -> None:
    pagina = "2.8.1 OBLIGACIONES GENERALES DEL CONTRATISTA 1) Breve. PLAZO DE EJECUCIÓN"
    datos = leer_estudios_previos(clasificado(TipoDocumento.ESTUDIOS_PREVIOS, (pagina,)))
    assert "obligaciones" not in datos


# --------------------------------------------------------------------------------------
# Informe de evaluación
# --------------------------------------------------------------------------------------


def test_un_informe_sin_tabla_de_proponentes_no_los_inventa() -> None:
    datos = leer_informe_evaluacion(clasificado(TipoDocumento.INFORME_EVALUACION, ("",)))
    assert "proponentes" not in datos


def test_una_fila_con_el_rotulo_repetido_no_es_un_proponente() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("NOMBRE PROPONENTE", "CALIFICACIÓN"),
            ("NOMBRE PROPONENTE", "CUMPLE"),
            ("", "CUMPLE"),
            ("EMPRESA DE PRUEBA SAS", "CUMPLE"),
        ),
    )
    datos = leer_informe_evaluacion(
        clasificado(TipoDocumento.INFORME_EVALUACION, ("",), (tabla,))
    )
    assert [p.nombre for p in datos["proponentes"]] == ["EMPRESA DE PRUEBA SAS"]


def test_la_recomendacion_de_adjudicacion_se_lee_del_texto() -> None:
    pagina = (
        "El Comité Evaluador recomienda adjudicar el proceso de mínima cuantía "
        "a la proponente EMPRESA DE PRUEBA SAS identificado con NIT: 901498034-6"
    )
    datos = leer_informe_evaluacion(clasificado(TipoDocumento.INFORME_EVALUACION, (pagina,)))
    assert datos["adjudicatario"] == "EMPRESA DE PRUEBA SAS"
    assert datos["nit_adjudicatario"] == "901498034-6"


# --------------------------------------------------------------------------------------
# Certificado de disponibilidad presupuestal
# --------------------------------------------------------------------------------------


def test_un_certificado_ilegible_devuelve_nada() -> None:
    assert leer_cdp(clasificado(TipoDocumento.CDP, ("sin datos legibles",))) is None


def test_el_certificado_se_puede_leer_del_texto_corrido() -> None:
    pagina = (
        "CERTIFICADO DE DISPONIBILIDAD PRESUPUESTAL Número: 8526 "
        "Valor Inicial: 17.000.000,00 Saldo x Comprometer: 12.000.000,00 "
        "Unidad 36-02-00-068-954610"
    )
    certificado = leer_cdp(clasificado(TipoDocumento.CDP, (pagina,)))
    assert certificado is not None
    assert certificado.numero == "8526"
    assert certificado.valor_total == Decimal("17000000.00")
    assert certificado.saldo == Decimal("12000000.00")
    assert certificado.rubro == ""  # La unidad ejecutora no es un rubro.


# --------------------------------------------------------------------------------------
# Cotizaciones y armado del expediente
# --------------------------------------------------------------------------------------


def test_una_cotizacion_con_nit_lo_registra() -> None:
    datos = leer_cotizacion(
        clasificado(TipoDocumento.COTIZACION, ("Cliente: SENA Nit: 899.999.034-1",))
    )
    assert datos["nit"] == "899.999.034-1"


def test_una_cotizacion_sin_coincidencia_de_proveedor_deja_el_precio_sin_fecha() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("ITEM", "DESCRIPCION DEL ELEMENTO", "UNIDAD", "Cantidad", "Proveedor Alfa", "Valor promedio"),
            ("1", "Balón de 65 cm", "UND", "1", "100.000", "100.000"),
        ),
    )
    documentos = (
        clasificado(TipoDocumento.ESTUDIO_MERCADO, ("",), (tabla,), "mercado.pdf"),
        clasificado(
            TipoDocumento.COTIZACION,
            ("Bucaramanga Septiembre 02 de 2.026",),
            (),
            "COTIZACION BETA.pdf",
        ),
    )

    expediente, _ = construir_expediente(documentos)

    assert expediente.items[0].cotizaciones[0].fecha is None


def test_un_documento_de_tipo_desconocido_entra_al_expediente_sin_aportar_datos() -> None:
    expediente, extras = construir_expediente(
        (clasificado(TipoDocumento.DESCONOCIDO, ("texto cualquiera",), (), "raro.pdf"),)
    )
    assert expediente.documentos[0].tipo is TipoDocumento.DESCONOCIDO
    assert expediente.numero_proceso == ""
    assert extras["ofertas_recibidas"] == 0


def test_el_primer_documento_que_aporta_un_dato_es_el_que_manda() -> None:
    primero = clasificado(
        TipoDocumento.ESTUDIOS_PREVIOS,
        ("El proceso MC-RS-CGAO-032-2026 tiene un valor de ($12.139.050) M/CTE",),
        (),
        "estudios.pdf",
    )
    segundo = clasificado(
        TipoDocumento.INFORME_EVALUACION,
        ("PROCESO NRO. MC-RS-CGAO-099-2026",),
        (),
        "consolidado.pdf",
    )

    expediente, _ = construir_expediente((primero, segundo))

    assert expediente.numero_proceso == "MC-RS-CGAO-032-2026"
