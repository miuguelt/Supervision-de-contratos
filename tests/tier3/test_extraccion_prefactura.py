"""Tier 3 — Extracción determinista de prefacturas desde DocumentoLeido."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.puertos.extraccion import DocumentoLeido, Tabla
from app.servicios.extraccion_prefactura import extraer_prefactura_desde_documento

pytestmark = pytest.mark.tier3


def test_extraer_prefactura_con_tabla_estructurada() -> None:
    doc = DocumentoLeido(
        nombre="prefactura_proveedor.pdf",
        paginas=(
            "PREFACTURA No. PF-2026-045\n"
            "Fecha de emisión: 2026-08-15\n"
            "Proveedor: Comercializadora Oriente SAS\n"
            "NIT Emisor: 900.123.456-7\n"
            "Cliente: SENA NIT 899999034-1\n"
            "Contrato: CO1.PCCNTR.7788\n"
            "Subtotal: $ 250.000\n"
            "IVA (19%): $ 47.500\n"
            "Total a pagar: $ 297.500\n",
        ),
        tablas=(
            Tabla(
                pagina=1,
                filas=(
                    ("Ítem", "Descripción", "Unidad", "Cantidad", "Precio Unitario", "Total"),
                    ("1", "Resma papel carta", "UND", "10", "$ 20.000", "$ 200.000"),
                    ("2", "Carpeta legajadora", "UND", "10", "$ 5.000", "$ 50.000"),
                    ("", "Subtotal", "", "", "", "$ 250.000"),
                ),
            ),
        ),
    )

    datos = extraer_prefactura_desde_documento(doc)

    assert datos.numero_prefactura == "PF-2026-045"
    assert datos.fecha == date(2026, 8, 15)
    assert datos.nit_emisor == "900.123.456-7"
    assert datos.nit_adquirente == "899999034-1"
    assert datos.referencia_contrato == "CO1.PCCNTR.7788"
    assert datos.subtotal == Decimal("250000")
    assert datos.iva == Decimal("47500")
    assert datos.total == Decimal("297500")
    assert len(datos.items) == 2
    assert datos.items[0].cantidad == Decimal("10")
    assert datos.items[0].precio_unitario == Decimal("20000")
    assert datos.campos_sin_verificar == ()
    assert datos.origen_lectura == "pdf_tablas"


def test_extraer_prefactura_desde_texto_plano_y_documento_incompleto() -> None:
    doc_texto = DocumentoLeido(
        nombre="prefactura_texto.pdf",
        paginas=(
            "Factura No. FE-100\n"
            "NIT: 901222333-4\n"
            "Proceso MC-RS-CGAO-032-2026\n"
            "1 Resma papel oficio 5 22000 110000\n"
            "Total a pagar: 110000\n",
        ),
    )
    datos = extraer_prefactura_desde_documento(doc_texto)
    assert datos.numero_prefactura == "FE-100"
    assert datos.referencia_contrato == "MC-RS-CGAO-032-2026"
    assert len(datos.items) == 1
    assert datos.items[0].descripcion == "Resma papel oficio"
    assert datos.origen_lectura == "pdf_texto"
    assert "nit_adquirente" in datos.campos_sin_verificar

    doc_vacio = DocumentoLeido(nombre="borrosa.pdf", paginas=("",))
    incompleto = extraer_prefactura_desde_documento(doc_vacio)
    assert set(incompleto.campos_sin_verificar) == {
        "numero_prefactura",
        "nit_emisor",
        "nit_adquirente",
        "referencia_contrato",
        "total",
        "items",
    }
