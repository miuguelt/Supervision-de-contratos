"""Tier 2 — Verificación fiel de formatos originales (.xlsx / .docx) y ensamblado PDF."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from decimal import Decimal

import docx
import openpyxl
import pytest
from lxml import etree
from pypdf import PdfReader, PdfWriter

from app.adaptadores.documento_xlsx import fecha_a_serial_excel
from app.dominio.modelos import Clasificacion
from app.dominio.tramite_pago import (
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    FilaPresupuestalRP,
    NotaEntradaAlmacen,
)
from app.servicios.generador_formatos_pago import (
    ensamblar_paquete_pdf,
    generar_gil_f_010,
    generar_grf_f_087,
    generar_grf_f_089,
)

pytestmark = pytest.mark.tier2


def _pdf_una_pagina() -> io.BytesIO:
    escritor = PdfWriter()
    escritor.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    escritor.write(buf)
    buf.seek(0)
    return buf


def test_gil_f_010_preserva_estructura_imagenes_extlst_y_formulas(tmp_path) -> None:
    salida = tmp_path / "gil_010_out.xlsx"
    datos = DatosActaRecibo(
        acta_numero="02",
        fecha=date(2026, 7, 20),
        ciudad_municipio="Vélez",
        codigo_regional="68",
        centro_costo="Centro de Gestión Agroempresarial del Oriente",
        codigo_centro_costo="954610",
        tipo_adquisicion="CONTRATO",
        tipo_entrega="UNICA ENTREGA",
        numero_acto_administrativo="CO1.PCCNTR.999",
        fecha_acto_administrativo=date(2026, 3, 1),
        rubro_presupuestal="A-02-02-01",
        proveedor="PROVEEDOR SAS",
        nit_cedula="900123456-7",
        valor_total=Decimal("1250000"),
        fecha_vencimiento=date(2026, 12, 15),
        objeto="Compra de señalización",
        cantidad_devolutivos=2,
        cantidad_consumo=15,
        observaciones_fichas="Ficha 2890123 — ADSO",
        supervisor_nombre="Ana Pérez",
        supervisor_identificacion="1098000111",
        supervisor_correo="aperez@sena.edu.co",
        supervisor_cargo="Instructor",
        supervisor_contacto="3001234567",
        clasificacion=Clasificacion.PUBLICA,
    )
    resultado = generar_gil_f_010(datos, str(salida))
    assert resultado.campos_pendientes == ()

    with zipfile.ZipFile(salida) as z:
        nombres = set(z.namelist())
        assert "xl/media/image1.png" in nombres
        assert "xl/drawings/drawing1.xml" in nombres
        assert "xl/printerSettings/printerSettings1.bin" in nombres
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        s1 = etree.fromstring(z.read("xl/worksheets/sheet1.xml"))
        assert s1.find("m:extLst", ns) is not None
        wb_xml = etree.fromstring(z.read("xl/workbook.xml"))
        assert wb_xml.find("m:calcPr", ns).get("fullCalcOnLoad") == "1"

    wb = openpyxl.load_workbook(salida, data_only=False)
    assert wb.sheetnames == ["Formato GIL-F-010", "Instrucciones", "DATOS"]
    ws = wb["Formato GIL-F-010"]
    assert ws["C9"].value == "X"
    assert ws["G11"].value == "02"
    assert ws["C13"].value == "68"
    assert "VLOOKUP(C13,DATOS!A3:B36,2,FALSE)" in str(ws["G13"].value)
    assert ws["C21"].value == 1250000
    assert ws["D30"].value == 2
    assert ws["H30"].value == 15
    assert ws["C33"].value == "Ficha 2890123 — ADSO"


def test_grf_f_087_preserva_dibujos_formulas_y_serial_fechas(tmp_path) -> None:
    salida = tmp_path / "grf_087_out.xlsx"
    datos = DatosRelacionAlmacen(
        fecha_diligenciamiento=date(2026, 7, 25),
        numero_contrato="CO1.PCCNTR.999",
        fecha_suscripcion=date(2026, 3, 1),
        contratista="PROVEEDOR SAS",
        nit_cedula="900123456-7",
        objeto="Compra de insumos",
        numero_factura="FE-100",
        fecha_factura=date(2026, 7, 20),
        iva=Decimal("190000"),
        notas=(
            NotaEntradaAlmacen(item=1, codigo_movimiento=102, numero_nota="451", fecha=date(2026, 7, 22), valor=Decimal("500000")),
            NotaEntradaAlmacen(item=2, codigo_movimiento=202, numero_nota="452", fecha=date(2026, 7, 23), valor=Decimal("500000")),
        ),
        supervisor_nombre="Ana Pérez",
        supervisor_cargo="Instructor",
        supervisor_cedula="1098000111",
        supervisor_correo="aperez@sena.edu.co",
    )
    resultado = generar_grf_f_087(datos, str(salida))
    assert resultado.campos_pendientes == ()

    with zipfile.ZipFile(salida) as z:
        nombres = set(z.namelist())
        assert "xl/drawings/drawing1.xml" in nombres
        assert "xl/drawings/drawing2.xml" in nombres
        assert "xl/media/image1.png" in nombres
        assert "xl/media/image2.png" in nombres
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        s2 = etree.fromstring(z.read("xl/worksheets/sheet2.xml"))
        assert s2.find("m:extLst", ns) is not None

    wb = openpyxl.load_workbook(salida, data_only=False)
    assert wb.sheetnames == ["Instrucciones", "FORMATO", "LISTADO PCI's"]
    ws = wb["FORMATO"]
    assert fecha_a_serial_excel(date(2026, 7, 25)) == 46228
    assert ws["I12"].value == datetime(2026, 7, 25, 0, 0)
    assert ws["D15"].value == "CO1.PCCNTR.999"
    assert "VLOOKUP" in str(ws["H16"].value)
    assert ws["E24"].value == 102
    assert isinstance(ws["E24"].value, int)
    assert "VLOOKUP" in str(ws["F24"].value)
    assert ws["E25"].value == 202
    assert ws["I57"].value == "=SUM(I24:I56)"
    assert ws["I58"].value == 190000
    assert ws["I59"].value == "=+I57+I58"


def test_grf_f_089_conserva_encabezado_y_clona_filas_rp(tmp_path) -> None:
    salida = tmp_path / "grf_089_out.docx"
    datos = DatosComunicacionObligacion(
        numero_contrato="CO1.PCCNTR.999",
        numero_factura="FE-100",
        objeto="Compra de señalización",
        proveedor="PROVEEDOR SAS",
        nit_cedula="900123456-7",
        valor_antes_iva=Decimal("1000000"),
        valor_iva=Decimal("190000"),
        valor_notas_credito=Decimal("90000"),
        valor_notas_debito=Decimal("0"),
        numero_rp="79020",
        anio_rp="2026",
        filas_rp=(
            FilaPresupuestalRP("954610", "C-1", "Propios", "27", "CSF", Decimal("600000")),
            FilaPresupuestalRP("954624", "C-2", "Nación", "10", "CSF", Decimal("500000")),
        ),
        uso_presupuestal="A-02-02-01",
        tipo_cuenta="ahorros",
        numero_cuenta="857033526",
        banco="BBVA",
    )
    resultado = generar_grf_f_089(datos, str(salida))
    assert resultado.campos_pendientes == ()

    doc = docx.Document(salida)
    texto = "\n".join(p.text for p in doc.paragraphs)
    assert "CO1.PCCNTR.999" in texto
    assert "PROVEEDOR SAS" in texto
    assert "1.100.000" in texto
    assert "79020 de 2026" in texto
    assert "BBVA" in texto
    assert "{{" not in texto

    # Tabla 0 institucional intacta
    assert "GESTIÓN DE RECURSOS FINANCIEROS" in doc.tables[0].rows[1].cells[0].text
    # Tabla 1: encabezado + 2 filas de RP + Total + fila vacía = 5 filas
    assert len(doc.tables[1].rows) == 5
    assert "954610" in doc.tables[1].rows[1].cells[0].text
    assert "954624" in doc.tables[1].rows[2].cells[0].text
    assert "1.100.000" in doc.tables[1].rows[3].cells[-1].text

    # Fidelidad tipográfica: rótulos en negrilla y valores en texto regular
    for prefijo in ("PARA:", "Objeto:", "USO PRESUPUESTAL:"):
        parrafo = next(p for p in doc.paragraphs if p.text.strip().startswith(prefijo))
        assert len(parrafo.runs) >= 2
        assert parrafo.runs[0].bold is True
        assert parrafo.runs[1].bold is False

    # Pie de página institucional intacto (GRF-F-089 V04 en cuadros de word/footer*.xml)
    with zipfile.ZipFile(salida) as z_doc:
        textos_pie = [
            "".join(
                t.text or ""
                for t in etree.fromstring(z_doc.read(nombre)).iter(
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
                )
            )
            for nombre in z_doc.namelist()
            if nombre.startswith("word/footer") and nombre.endswith(".xml")
        ]
    assert any("GRF-F-089" in t and "V04" in t for t in textos_pie)

    # Casilla de clasificación pública marcada con X
    from docx.oxml.ns import qn

    cajas = doc.element.findall(".//" + qn("w:txbxContent"))
    assert cajas
    textos_caja_publica = [t.text for t in cajas[0].findall(".//" + qn("w:t")) if t.text]
    assert "X" in textos_caja_publica


def test_ensamblar_paquete_pdf_une_paginas_en_orden(tmp_path) -> None:
    salida = tmp_path / "GF_900123_79020_JUL_2026.pdf"
    total = ensamblar_paquete_pdf([_pdf_una_pagina(), _pdf_una_pagina(), _pdf_una_pagina()], str(salida))
    assert total == 3
    lector = PdfReader(str(salida))
    assert len(lector.pages) == 3

    with pytest.raises(ValueError):
        ensamblar_paquete_pdf([], str(salida))
