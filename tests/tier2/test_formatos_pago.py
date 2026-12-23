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
    assert ws["H10"].value == "02"
    assert ws["C13"].value == "68"
    assert "VLOOKUP(C13,DATOS!A3:B36,2,FALSE)" in str(ws["G13"].value)
    assert ws["C21"].value == 1250000
    assert ws["C30"].value == 2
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


# --------------------------------------------------------------------------------------
# Datos pendientes o por confirmar: el borrador los señala en su casilla
# --------------------------------------------------------------------------------------


def _hoja(ruta, nombre: str):
    return openpyxl.load_workbook(ruta, data_only=False)[nombre]


def test_gil_f_010_vacio_marca_las_casillas_y_no_rompe_la_formula(tmp_path) -> None:
    salida = tmp_path / "vacio.xlsx"
    datos = DatosActaRecibo(
        acta_numero="", codigo_regional="", rubro_presupuestal="36-02-00-068-954610",
        clasificacion=Clasificacion.NO_MARCADA,
    )
    assert "Rubro presupuestal" in generar_gil_f_010(datos, str(salida)).campos_pendientes
    ws = _hoja(salida, "Formato GIL-F-010")
    for celda in ("H10", "C12", "H12", "H17", "C18", "C19", "C21", "C22", "C30", "H30", "C33", "C41", "H43"):
        assert ws[celda].value == "POR DILIGENCIAR", celda
    assert ws["C13"].value is None
    assert "VLOOKUP" in str(ws["G13"].value)


def test_gil_f_010_no_certifica_una_cantidad_propuesta(tmp_path) -> None:
    salida = tmp_path / "propuesto.xlsx"
    datos = DatosActaRecibo(cantidad_consumo=25, cantidad_devolutivos=0)
    pendientes = generar_gil_f_010(
        datos, str(salida), por_confirmar=("cantidad_consumo",)
    ).campos_pendientes
    assert "Cantidad de bienes de consumo (por confirmar)" in pendientes
    ws = _hoja(salida, "Formato GIL-F-010")
    assert ws["H30"].value == "POR CONFIRMAR (25)"
    assert ws["C30"].value == 0


def test_grf_f_087_vacio_marca_las_casillas_y_conserva_las_formulas(tmp_path) -> None:
    salida = tmp_path / "vacio.xlsx"
    generar_grf_f_087(DatosRelacionAlmacen(regional_centro_ejecucion=""), str(salida))
    ws = _hoja(salida, "FORMATO")
    for celda in ("I12", "D15", "H15", "D17", "D19", "H19", "G24", "D62", "D64"):
        assert ws[celda].value == "POR DILIGENCIAR", celda
    assert ws["D16"].value is None
    assert ws["I59"].value == "=+I57+I58"

    notas = (NotaEntradaAlmacen(item=0, numero_nota="", valor=Decimal("5")),) * 34
    generar_grf_f_087(DatosRelacionAlmacen(notas=notas), str(salida))
    ws = _hoja(salida, "FORMATO")
    assert (ws["B25"].value, ws["G25"].value, ws["H25"].value) == (2, "POR DILIGENCIAR", "POR DILIGENCIAR")
    assert ws["I56"].value == 5
    assert ws["I57"].value == "=SUM(I24:I56)"  # La nota 34 no invade el total.


def _columnas_marcadas(ruta, dibujo_xml: str) -> list[int]:
    ns = {
        "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }
    with zipfile.ZipFile(ruta) as z:
        dibujo = etree.fromstring(z.read(dibujo_xml))
    marcadas = []
    for ancla in dibujo:
        if [t.text for t in ancla.iterfind(".//a:t", ns)] != ["X"]:
            continue
        # El tramo de texto va antes de a:endParaRPr; al revés, Excel repara el archivo.
        hijos = [etree.QName(n).localname for n in ancla.find(".//a:p", ns)]
        assert hijos.index("r") < hijos.index("endParaRPr") if "endParaRPr" in hijos else True
        marcadas.append(int(ancla.findtext("xdr:from/xdr:col", namespaces=ns)))
    return marcadas


@pytest.mark.parametrize(
    ("clasificacion", "columna_gil010", "columna_grf087"),
    [
        (Clasificacion.NO_MARCADA, [], []),
        (Clasificacion.PUBLICA, [1], [2]),
        (Clasificacion.PUBLICA_CLASIFICADA, [4], [5]),
        (Clasificacion.PUBLICA_RESERVADA, [7], [8]),
    ],
)
def test_los_excel_marcan_la_clasificacion_en_su_cuadro(
    tmp_path, clasificacion, columna_gil010, columna_grf087
) -> None:
    acta, relacion = tmp_path / "010.xlsx", tmp_path / "087.xlsx"
    generar_gil_f_010(DatosActaRecibo(clasificacion=clasificacion), str(acta))
    generar_grf_f_087(DatosRelacionAlmacen(clasificacion=clasificacion), str(relacion))
    assert _columnas_marcadas(acta, "xl/drawings/drawing1.xml") == columna_gil010
    assert _columnas_marcadas(relacion, "xl/drawings/drawing2.xml") == columna_grf087


def test_los_textos_largos_caben_en_los_excel_impresos(tmp_path) -> None:
    acta, relacion = tmp_path / "010.xlsx", tmp_path / "087.xlsx"
    largo = "Contratar la compra de materiales de formación. " * 8
    generar_gil_f_010(
        DatosActaRecibo(acta_numero="7", rubro_presupuestal=largo, objeto=largo), str(acta)
    )
    generar_grf_f_087(
        DatosRelacionAlmacen(objeto=largo, cargo_ordenador=largo[:90], observaciones="Breve."),
        str(relacion),
    )
    hoja = _hoja(acta, "Formato GIL-F-010")
    original = _hoja("plantillas/GIL-F-010-acta-recibo-bienes.xlsx", "Formato GIL-F-010")
    assert "C18:J18" in {str(r) for r in hoja.merged_cells.ranges}
    for fila in (18, 23):
        assert hoja[f"C{fila}"].alignment.wrap_text
        assert hoja[f"C{fila}"].font.name == original[f"C{fila}"].font.name
        assert hoja.row_dimensions[fila].height >= 4 * 13
    assert hoja.row_dimensions[33].height == original.row_dimensions[33].height
    # El renglón del acta trae letra blanca: el número quedaba escrito pero no se veía.
    assert original["H10"].font.color.theme == 0
    assert hoja["H10"].font.color.theme == 1

    hoja = _hoja(relacion, "FORMATO")
    original = _hoja("plantillas/GRF-F-087-relacion-entradas-almacen.xlsx", "FORMATO")
    assert hoja.row_dimensions[18].height >= 4 * 14.5
    assert hoja.row_dimensions[20].height > original.row_dimensions[20].height
    assert hoja.row_dimensions[59].height == original.row_dimensions[59].height


def test_grf_f_089_senala_la_fila_sin_valor_ni_rubro(tmp_path) -> None:
    salida = tmp_path / "fila.docx"
    fila = FilaPresupuestalRP("954642", "36-02-00-068-954610", "Propios", "20", "CSF", Decimal("0"))
    generar_grf_f_089(DatosComunicacionObligacion(filas_rp=(fila,)), str(salida))
    celdas = [c.text for c in docx.Document(salida).tables[1].rows[1].cells]
    assert celdas[0] == "954642"
    assert celdas.count("POR DILIGENCIAR") >= 2
    assert "36-02-00-068-954610" not in celdas
