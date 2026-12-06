"""Tier 3 — servicio de vista previa estructurada para todos los formatos."""

from __future__ import annotations

import io
from pathlib import Path

import docx
import pytest
from openpyxl import Workbook
from pypdf import PdfWriter

from app.servicios.vista_previa import generar_vista_previa

pytestmark = pytest.mark.tier3


def test_vista_previa_word_extrae_parrafos_y_tablas(tmp_path: Path) -> None:
    ruta = tmp_path / "acta_inicio.docx"
    archivo = docx.Document()
    archivo.add_paragraph("ACTA DE INICIO DEL CONTRATO CO1.PCCNTR.10147763")
    tabla = archivo.add_table(rows=2, cols=2)
    tabla.cell(0, 0).text = "Campo"
    tabla.cell(0, 1).text = "Valor"
    tabla.cell(1, 0).text = "Fecha"
    tabla.cell(1, 1).text = "19/11/2026"
    archivo.save(ruta)

    vista = generar_vista_previa(str(ruta), tipo_documento="acta_inicio")
    assert vista["modo"] == "documento_word"
    assert vista["visualizable"] is False
    assert vista["total_paginas"] == 1
    assert "CO1.PCCNTR.10147763" in vista["paginas"][0]["texto"]
    assert vista["paginas"][0]["tablas"][0]["filas"][1] == ["Fecha", "19/11/2026"]
    assert vista["fuente"]["nombre"] == "Acta de inicio"


def test_vista_previa_excel_conserva_nombres_de_hoja_y_limita_filas(tmp_path: Path) -> None:
    ruta = tmp_path / "solicitud_materiales.xlsx"
    libro = Workbook()
    hoja1 = libro.active
    hoja1.title = "Deportes"
    hoja1.append(["ITEM", "DESCRIPCIÓN", "CANTIDAD"])
    for idx in range(1, 305):
        hoja1.append([idx, f"Elemento {idx}", 2])
    hoja2 = libro.create_sheet("Resumen")
    hoja2.append(["Total ítems", 304])
    libro.save(ruta)

    vista = generar_vista_previa(str(ruta))
    assert vista["modo"] == "hojas_calculo"
    assert vista["total_paginas"] == 2
    assert vista["paginas"][0]["titulo"] == "Deportes"
    assert vista["paginas"][1]["titulo"] == "Resumen"
    tabla_1 = vista["paginas"][0]["tablas"][0]
    assert tabla_1["truncada"] is True
    assert tabla_1["total_filas"] == 305
    assert len(tabla_1["filas"]) == 300


def test_vista_previa_xml_dian_expone_metadatos_items_y_xml_crudo(tmp_path: Path) -> None:
    ruta = tmp_path / "factura_dian.xml"
    ruta.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
  <cbc:ID>FE-901</cbc:ID>
  <cbc:IssueDate>2026-11-20</cbc:IssueDate>
  <cbc:UUID>cufe-abc-123456</cbc:UUID>
  <cbc:DocumentCurrencyCode>COP</cbc:DocumentCurrencyCode>
  <cac:AccountingSupplierParty>
    <cac:Party>
      <cac:PartyTaxScheme>
        <cbc:RegistrationName>PROVEEDOR S.A.S.</cbc:RegistrationName>
        <cbc:CompanyID schemeID="3">900123456</cbc:CompanyID>
      </cac:PartyTaxScheme>
    </cac:Party>
  </cac:AccountingSupplierParty>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount>100000</cbc:LineExtensionAmount>
    <cbc:PayableAmount>119000</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:InvoiceLine>
    <cbc:ID>1</cbc:ID>
    <cbc:InvoicedQuantity>2</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount>100000</cbc:LineExtensionAmount>
    <cac:Item><cbc:Description>Balón oficial</cbc:Description></cac:Item>
    <cac:Price><cbc:PriceAmount>50000</cbc:PriceAmount></cac:Price>
  </cac:InvoiceLine>
</Invoice>""",
        encoding="utf-8",
    )

    vista = generar_vista_previa(str(ruta), tipo_documento="factura")
    assert vista["modo"] == "xml_dian"
    assert vista["metadatos"]["numero_factura"] == "FE-901"
    assert vista["metadatos"]["cufe"] == "cufe-abc-123456"
    assert "PROVEEDOR S.A.S." in vista["paginas"][0]["texto"]
    assert "<cbc:ID>FE-901</cbc:ID>" in vista["xml_fuente"]
    assert vista["paginas"][0]["tablas"][0]["filas"][1][1] == "Balón oficial"


def test_vista_previa_pdf_e_inexistente_manejan_errores(tmp_path: Path) -> None:
    ruta_roto = tmp_path / "dañado.pdf"
    ruta_roto.write_bytes(b"no-es-pdf")
    vista_roto = generar_vista_previa(str(ruta_roto))
    assert vista_roto["modo"] == "visual_y_texto"
    assert "No se pudo leer el PDF" in vista_roto["error"]

    ruta_vacio = tmp_path / "blanco.pdf"
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    with open(ruta_vacio, "wb") as archivo:
        escritor.write(archivo)
    vista_blanco = generar_vista_previa(str(ruta_vacio))
    assert vista_blanco["total_paginas"] == 1
    assert vista_blanco["paginas"][0]["es_imagen"] is True

    with pytest.raises(FileNotFoundError):
        generar_vista_previa(str(tmp_path / "inexistente.pdf"))


def test_vista_previa_csv_y_texto_plano(tmp_path: Path) -> None:
    ruta_csv = tmp_path / "solicitud.csv"
    ruta_csv.write_text(
        "ITEM;DESCRIPCIÓN;CANTIDAD\n1;Pintura blanca;4\n2;Brocha 3 pulgadas;6\n",
        encoding="utf-8",
    )
    vista_csv = generar_vista_previa(str(ruta_csv))
    assert vista_csv["modo"] == "texto_plano"
    assert vista_csv["error"] is None
    assert vista_csv["total_paginas"] == 1
    assert vista_csv["paginas"][0]["tablas"][0]["filas"][1] == [
        "1",
        "Pintura blanca",
        "4",
    ]

    ruta_txt = tmp_path / "notas.txt"
    ruta_txt.write_text("Justificación de prueba\nLínea 2", encoding="utf-8")
    vista_txt = generar_vista_previa(str(ruta_txt))
    assert vista_txt["modo"] == "texto_plano"
    assert "Justificación de prueba" in vista_txt["paginas"][0]["texto"]
