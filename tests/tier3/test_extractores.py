"""Tier 3 — adaptadores de extracción de documentos.

Se verifica la lectura real de los PDF del expediente y la degradación elegante: un archivo
dañado, un formato no admitido o un PDF escaneado sin capa de texto no rompen el programa,
devuelven el documento con el motivo escrito.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import subprocess

import pytest

from app.adaptadores.extractores import (
    ExtractorDocx,
    ExtractorImagen,
    ExtractorPdf,
    ExtractorXlsx,
    ExtractorXml,
    extractor_para,
    leer_documento,
    reconocer_imagenes_windows,
    renderizar_pagina_imagen,
)
from app.puertos.extraccion import DocumentoLeido, ExtractorDocumentos, Tabla

pytestmark = pytest.mark.tier3

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CARPETA_MUESTRA = os.path.join(RAIZ, "doc")
INFORME_REAL = os.path.join(
    RAIZ, "GCCON-F-031InformedesupervisionUnificadoBySyPDS (1).docx"
)


def ruta_muestra(nombre: str) -> str:
    ruta = os.path.join(CARPETA_MUESTRA, nombre)
    if not os.path.exists(ruta):
        pytest.skip(f"No está {nombre} en la carpeta de muestra.")
    return ruta


# --------------------------------------------------------------------------------------
# Contrato del puerto
# --------------------------------------------------------------------------------------


def test_los_cinco_extractores_cumplen_el_puerto() -> None:
    for extractor in (
        ExtractorPdf(),
        ExtractorDocx(),
        ExtractorXlsx(),
        ExtractorXml(),
        ExtractorImagen(),
    ):
        assert isinstance(extractor, ExtractorDocumentos)


def test_cada_extension_tiene_su_extractor() -> None:
    assert isinstance(extractor_para("a.pdf"), ExtractorPdf)
    assert isinstance(extractor_para("a.DOCX"), ExtractorDocx)
    assert isinstance(extractor_para("a.xlsx"), ExtractorXlsx)
    assert isinstance(extractor_para("factura.XML"), ExtractorXml)
    assert isinstance(extractor_para("pantallazo.PNG"), ExtractorImagen)
    assert extractor_para("a.zip") is None


def test_un_formato_no_admitido_lo_dice_sin_fallar() -> None:
    documento = leer_documento("archivo.zip")
    assert documento.error.startswith("Formato no admitido")
    assert documento.paginas == ()


# --------------------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------------------


def test_el_estudio_de_mercado_entrega_texto_y_tablas() -> None:
    documento = leer_documento(ruta_muestra("3.2 E.M MC RS CGAO 032 2026.pdf"))

    assert documento.error == ""
    assert documento.total_paginas == 6
    assert "ANÁLISIS ESTUDIO DE MERCADO" in documento.texto()
    assert documento.tablas
    # El rótulo de columnas no está en la primera fila: antes va el título del estudio.
    celdas = [celda for tabla in documento.tablas for fila in tabla.filas for celda in fila]
    assert "ITEM" in celdas
    assert any("Valor promedio" in celda for celda in celdas)


def test_se_pueden_pedir_solo_las_paginas_sin_tablas() -> None:
    documento = leer_documento(ruta_muestra("3.2 E.M MC RS CGAO 032 2026.pdf"), con_tablas=False)
    assert documento.paginas
    assert documento.tablas == ()


def test_la_pagina_de_un_fragmento_se_puede_ubicar() -> None:
    documento = leer_documento(ruta_muestra("10. CDP_8526.pdf"), con_tablas=False)
    assert documento.pagina_de("CERTIFICADO DE DISPONIBILIDAD PRESUPUESTAL") == 1
    assert documento.pagina_de("texto que no está") is None
    assert documento.pagina_de("   ") is None


def test_un_pdf_dañado_devuelve_el_motivo(tmp_path) -> None:
    ruta = tmp_path / "roto.pdf"
    ruta.write_bytes(b"no soy un PDF")

    documento = leer_documento(str(ruta))

    assert documento.error
    assert documento.paginas == ()


def test_un_pdf_sin_capa_de_texto_pide_reconocimiento_optico(tmp_path) -> None:
    """Un PDF válido pero escaneado no se adivina: se informa que falta el reconocimiento."""
    from pypdf import PdfWriter

    ruta = tmp_path / "escaneado.pdf"
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    with open(ruta, "wb") as archivo:
        escritor.write(archivo)

    documento = leer_documento(str(ruta))

    assert "reconocimiento óptico" in documento.error
    assert documento.paginas_sin_texto == (1,)
    png = renderizar_pagina_imagen(str(ruta), pagina=1)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ValueError, match="no existe"):
        renderizar_pagina_imagen(str(ruta), pagina=2)
    with pytest.raises(ValueError, match="mayor o igual a 1"):
        renderizar_pagina_imagen(str(ruta), pagina=0)
    with pytest.raises(FileNotFoundError):
        renderizar_pagina_imagen(str(tmp_path / "inexistente.pdf"), pagina=1)


def test_una_imagen_se_registra_y_renderiza_como_png(tmp_path) -> None:
    from PIL import Image

    ruta_img = tmp_path / "poliza.jpg"
    Image.new("RGB", (40, 20), color=(20, 80, 120)).save(ruta_img, format="JPEG")

    documento = leer_documento(str(ruta_img))
    assert documento.metadatos["es_imagen"] == "true"
    assert documento.paginas_sin_texto == (1,)

    png = renderizar_pagina_imagen(str(ruta_img), pagina=1)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ValueError, match="una sola página"):
        renderizar_pagina_imagen(str(ruta_img), pagina=2)

    ruta_txt = tmp_path / "nota.txt"
    ruta_txt.write_text("hola", encoding="utf-8")
    with pytest.raises(ValueError, match="PDF o imágenes"):
        renderizar_pagina_imagen(str(ruta_txt), pagina=1)


# --------------------------------------------------------------------------------------
# Word y Excel
# --------------------------------------------------------------------------------------


def test_el_informe_real_en_word_se_lee_con_sus_tablas() -> None:
    if not os.path.exists(INFORME_REAL):
        pytest.skip("No está el informe de referencia en Word.")

    documento = leer_documento(INFORME_REAL)

    assert documento.error == ""
    assert "INFORME DE SUPERVISIÓN" in documento.texto()
    assert len(documento.tablas) >= 8
    assert any("CONTRATANTE" in celda for tabla in documento.tablas for celda in tabla.filas[0])


def test_un_docx_dañado_devuelve_el_motivo(tmp_path) -> None:
    ruta = tmp_path / "roto.docx"
    ruta.write_bytes(b"no soy un docx")
    assert leer_documento(str(ruta)).error


def test_un_libro_de_calculo_se_lee_por_hojas(tmp_path) -> None:
    from openpyxl import Workbook

    ruta = tmp_path / "items.xlsx"
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Estudio"
    hoja.append(["ITEM", "DESCRIPCION", "VALOR"])
    hoja.append([1, "Balón de voleibol", 440000])
    libro.create_sheet("Vacía")
    libro.save(ruta)

    documento = leer_documento(str(ruta))

    assert documento.error == ""
    assert documento.total_paginas == 2
    assert "Balón de voleibol" in documento.texto()
    assert len(documento.tablas) == 1
    assert documento.tablas[0].filas[1] == ("1", "Balón de voleibol", "440000")


def test_un_libro_sin_tablas_pedidas_no_las_devuelve(tmp_path) -> None:
    from openpyxl import Workbook

    ruta = tmp_path / "items.xlsx"
    libro = Workbook()
    libro.active.append(["a", "b"])
    libro.save(ruta)

    assert leer_documento(str(ruta), con_tablas=False).tablas == ()


def test_un_xlsx_dañado_devuelve_el_motivo(tmp_path) -> None:
    ruta = tmp_path / "roto.xlsx"
    ruta.write_bytes(b"no soy un xlsx")
    assert leer_documento(str(ruta)).error


def test_un_docx_sin_tablas_pedidas_no_las_devuelve() -> None:
    if not os.path.exists(INFORME_REAL):
        pytest.skip("No está el informe de referencia en Word.")
    assert leer_documento(INFORME_REAL, con_tablas=False).tablas == ()


# --------------------------------------------------------------------------------------
# Estructuras del puerto
# --------------------------------------------------------------------------------------


def test_una_tabla_vacia_no_tiene_encabezado() -> None:
    assert Tabla(pagina=1, filas=()).encabezado() == ()


def test_un_documento_vacio_no_tiene_paginas() -> None:
    documento = DocumentoLeido(nombre="x.pdf")
    assert documento.total_paginas == 0
    assert documento.texto() == ""


def test_la_lectura_se_reutiliza_si_el_contenido_no_cambia(tmp_path, monkeypatch) -> None:
    from openpyxl import Workbook

    from app.adaptadores import extractores

    lecturas = []
    original = extractores.ExtractorXlsx.leer

    def contar(self, ruta, con_tablas=True):
        lecturas.append(ruta)
        return original(self, ruta, con_tablas)

    monkeypatch.setattr(extractores.ExtractorXlsx, "leer", contar)
    monkeypatch.setattr(extractores, "_MEMORIA_LECTURAS", {})

    primero = tmp_path / "a" / "items.xlsx"
    primero.parent.mkdir()
    libro = Workbook()
    libro.active.append(["Balón", 440000])
    libro.save(primero)
    copia = tmp_path / "b" / "items.xlsx"
    copia.parent.mkdir()
    copia.write_bytes(primero.read_bytes())

    uno = leer_documento(str(primero))
    dos = leer_documento(str(copia))

    assert len(lecturas) == 1  # la copia en otra carpeta no se vuelve a leer
    assert dos.ruta == str(copia)
    assert uno.texto() == dos.texto()

    libro.active.append(["Malla", 530000])
    libro.save(copia)
    leer_documento(str(copia))
    assert len(lecturas) == 2  # un cambio de contenido obliga a leer de nuevo


def test_la_memoria_de_lecturas_tiene_limite(tmp_path, monkeypatch) -> None:
    from app.adaptadores import extractores

    monkeypatch.setattr(extractores, "_MEMORIA_LECTURAS", {})
    monkeypatch.setattr(extractores, "_LIMITE_MEMORIA_LECTURAS", 2)
    for indice in range(3):
        ruta = tmp_path / f"roto{indice}.pdf"
        ruta.write_bytes(f"no soy un PDF {indice}".encode())
        leer_documento(str(ruta))
    assert len(extractores._MEMORIA_LECTURAS) == 2


# --------------------------------------------------------------------------------------
# XML (facturas electrónicas UBL DIAN)
# --------------------------------------------------------------------------------------

_FACTURA_UBL = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>FE-1042</cbc:ID>
  <cbc:UUID>cufe-1234567890abcdef</cbc:UUID>
  <cbc:IssueDate>2026-10-15</cbc:IssueDate>
  <cbc:IssueTime>14:30:00-05:00</cbc:IssueTime>
  <cbc:DocumentCurrencyCode>COP</cbc:DocumentCurrencyCode>
  <cac:OrderReference>
    <cbc:ID>CO1.PCCNTR.10147763</cbc:ID>
  </cac:OrderReference>
  <cac:AccountingSupplierParty>
    <cac:Party>
      <cac:PartyTaxScheme>
        <cbc:RegistrationName>GRAN COMERCIALIZADORA DE SANTANDER SAS</cbc:RegistrationName>
        <cbc:CompanyID schemeID="6">901498034</cbc:CompanyID>
      </cac:PartyTaxScheme>
    </cac:Party>
  </cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty>
    <cac:Party>
      <cac:PartyLegalEntity>
        <cbc:RegistrationName>SERVICIO NACIONAL DE APRENDIZAJE SENA</cbc:RegistrationName>
        <cbc:CompanyID schemeID="4">899999034</cbc:CompanyID>
      </cac:PartyLegalEntity>
    </cac:Party>
  </cac:AccountingCustomerParty>
  <cac:TaxTotal>
    <cbc:TaxAmount currencyID="COP">1647440.00</cbc:TaxAmount>
  </cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="COP">8670753.00</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="COP">8670753.00</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="COP">10318193.00</cbc:TaxInclusiveAmount>
    <cbc:PayableAmount currencyID="COP">10318193.00</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:InvoiceLine>
    <cbc:ID>1</cbc:ID>
    <cbc:InvoicedQuantity unitCode="EA">10</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="COP">4400000.00</cbc:LineExtensionAmount>
    <cac:Item>
      <cbc:Description>Balón de voleibol profesional</cbc:Description>
    </cac:Item>
    <cac:Price>
      <cbc:PriceAmount currencyID="COP">440000.00</cbc:PriceAmount>
    </cac:Price>
  </cac:InvoiceLine>
</Invoice>
"""


def test_xml_factura_ubl_extrae_metadatos_paginas_y_tabla(tmp_path) -> None:
    ruta = tmp_path / "FE-1042.xml"
    ruta.write_text(_FACTURA_UBL, encoding="utf-8")

    documento = leer_documento(str(ruta))

    assert documento.error == ""
    assert documento.metadatos["tipo_xml"] == "Invoice"
    assert documento.metadatos["numero_factura"] == "FE-1042"
    assert documento.metadatos["fecha_emision"] == "2026-10-15"
    assert documento.metadatos["cufe"] == "cufe-1234567890abcdef"
    assert documento.metadatos["emisor"] == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert documento.metadatos["nit_emisor"] == "901498034-6"
    assert documento.metadatos["adquirente"] == "SERVICIO NACIONAL DE APRENDIZAJE SENA"
    assert documento.metadatos["nit_adquirente"] == "899999034-4"
    assert documento.metadatos["valor_total"] == "10318193.00"
    assert documento.metadatos["valor_impuestos"] == "1647440.00"
    assert documento.metadatos["referencia_orden"] == "CO1.PCCNTR.10147763"
    assert "FE-1042" in documento.texto()
    assert "Balón de voleibol profesional" in documento.texto()
    assert len(documento.tablas) == 1
    assert documento.tablas[0].filas[1][1] == "Balón de voleibol profesional"

    sin_tablas = leer_documento(str(ruta), con_tablas=False)
    assert sin_tablas.tablas == ()


def test_xml_attached_document_extrae_invoice_embebido(tmp_path) -> None:
    attached = f"""<?xml version="1.0" encoding="UTF-8"?>
<AttachedDocument xmlns="urn:oasis:names:specification:ubl:schema:xsd:AttachedDocument-2"
                  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
                  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>AD-99</cbc:ID>
  <cac:Attachment>
    <cac:ExternalReference>
      <cbc:Description><![CDATA[<ApplicationResponse><cbc:ID>AR-1</cbc:ID></ApplicationResponse>]]></cbc:Description>
    </cac:ExternalReference>
  </cac:Attachment>
  <cac:ParentDocumentLineReference>
    <cac:DocumentReference>
      <cac:Attachment>
        <cac:ExternalReference>
          <cbc:Description><![CDATA[{_FACTURA_UBL}]]></cbc:Description>
        </cac:ExternalReference>
      </cac:Attachment>
    </cac:DocumentReference>
  </cac:ParentDocumentLineReference>
</AttachedDocument>"""
    ruta = tmp_path / "ad_FE1042.xml"
    ruta.write_text(attached, encoding="utf-8")

    documento = leer_documento(str(ruta))

    assert documento.error == ""
    assert documento.metadatos["tipo_xml"] == "AttachedDocument/Invoice"
    assert documento.metadatos["numero_factura"] == "FE-1042"
    assert documento.metadatos["cufe"] == "cufe-1234567890abcdef"
    assert documento.metadatos["valor_total"] == "10318193.00"


def test_xml_attached_document_sin_invoice_no_falla(tmp_path) -> None:
    attached = """<?xml version="1.0" encoding="UTF-8"?>
<AttachedDocument xmlns="urn:oasis:names:specification:ubl:schema:xsd:AttachedDocument-2"
                  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
                  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ParentDocumentID>FE-88</cbc:ParentDocumentID>
  <cbc:IssueDate>2026-10-20</cbc:IssueDate>
  <cac:SenderParty>
    <cac:PartyName><cbc:Name>PROVEEDOR SAS</cbc:Name></cac:PartyName>
  </cac:SenderParty>
  <cac:ReceiverParty>
    <cac:PartyName><cbc:Name>SENA</cbc:Name></cac:PartyName>
  </cac:ReceiverParty>
  <cac:Attachment><cac:ExternalReference><cbc:Description>sin xml</cbc:Description></cac:ExternalReference></cac:Attachment>
  <cac:Attachment><cac:ExternalReference><cbc:Description><![CDATA[<malo]]></cbc:Description></cac:ExternalReference></cac:Attachment>
</AttachedDocument>"""
    ruta = tmp_path / "ad_solo.xml"
    ruta.write_text(attached, encoding="utf-8")

    documento = leer_documento(str(ruta))

    assert documento.error == ""
    assert documento.metadatos["tipo_xml"] == "AttachedDocument"
    assert documento.metadatos["numero_factura"] == "FE-88"
    assert documento.metadatos["emisor"] == "PROVEEDOR SAS"
    assert documento.metadatos["adquirente"] == "SENA"


def test_xml_generico_extrae_texto_y_metadatos(tmp_path) -> None:
    ruta = tmp_path / "generico.xml"
    ruta.write_text("<reporte><estado>aprobado</estado></reporte>", encoding="utf-8")

    documento = leer_documento(str(ruta))

    assert documento.error == ""
    assert documento.metadatos["tipo_xml"] == "reporte"
    assert "estado: aprobado" in documento.texto()


def test_xml_malformado_vacio_entidad_o_inexistente_devuelve_error(tmp_path) -> None:
    malo = tmp_path / "malo.xml"
    malo.write_text("<Invoice><sin_cierre>", encoding="utf-8")
    assert "No se pudo interpretar el XML" in leer_documento(str(malo)).error

    vacio = tmp_path / "vacio.xml"
    vacio.write_text("   ", encoding="utf-8")
    assert "vacío" in leer_documento(str(vacio)).error

    entidad = tmp_path / "entidad.xml"
    entidad.write_text("<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>", encoding="utf-8")
    assert "entidades" in leer_documento(str(entidad)).error

    assert "No se pudo leer el XML" in ExtractorXml().leer(str(tmp_path / "no_existe.xml")).error


# --------------------------------------------------------------------------------------
# OCR desacoplado con dobles tipados y degradación elegante
# --------------------------------------------------------------------------------------


@dataclass
class FakeMotorOcr:
    """Doble tipado de OCR que devuelve respuestas predefinidas por llamada."""

    respuestas: tuple[str, ...]
    llamadas: list[int] = field(default_factory=list)

    def reconocer(self, imagenes_png) -> tuple[str, ...]:
        self.llamadas.append(len(imagenes_png))
        return self.respuestas


@dataclass
class FakeMotorOcrFallido:
    """Doble tipado que simula una falla interna del motor OCR."""

    def reconocer(self, imagenes_png) -> tuple[str, ...]:
        raise RuntimeError("Motor OCR no disponible")


def test_pdf_mixto_aplica_ocr_solo_a_paginas_sin_texto_y_limpia_error(tmp_path) -> None:
    from pypdf import PdfReader, PdfWriter

    ruta = tmp_path / "mixto.pdf"
    lector_base = PdfReader(ruta_muestra("10. CDP_8526.pdf"))
    escritor = PdfWriter()
    escritor.add_page(lector_base.pages[0])
    escritor.add_blank_page(width=200, height=200)
    with open(ruta, "wb") as archivo:
        escritor.write(archivo)

    motor = FakeMotorOcr(respuestas=("PÓLIZA B-100087722",))
    documento = ExtractorPdf(motor_ocr=motor).leer(str(ruta), con_tablas=False)

    assert motor.llamadas == [1]
    assert documento.error == ""
    assert documento.metadatos["paginas_en_imagen"] == "2"
    assert documento.metadatos["paginas_sin_texto"] == "2"
    assert documento.metadatos["paginas_ocr"] == "2"
    assert documento.metadatos["ocr_aplicado"] == "true"
    assert "sin_capa_texto" not in documento.metadatos
    assert "CERTIFICADO DE DISPONIBILIDAD PRESUPUESTAL" in documento.paginas[0]
    assert documento.paginas[1] == "PÓLIZA B-100087722"
    assert documento.paginas_sin_texto == ()


def test_pdf_escaneado_degrada_con_elegancia_si_ocr_falla(tmp_path) -> None:
    from pypdf import PdfWriter

    ruta = tmp_path / "solo_imagen.pdf"
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    with open(ruta, "wb") as archivo:
        escritor.write(archivo)

    documento = ExtractorPdf(motor_ocr=FakeMotorOcrFallido()).leer(str(ruta), con_tablas=False)

    assert documento.metadatos["paginas_en_imagen"] == "1"
    assert documento.metadatos["sin_capa_texto"] == "true"
    assert "reconocimiento óptico" in documento.error
    assert documento.paginas_sin_texto == (1,)


def test_imagen_usa_ocr_y_degrada_cuando_no_extrae_texto(tmp_path) -> None:
    from PIL import Image

    ruta_img = tmp_path / "soporte.png"
    Image.new("RGB", (60, 30), color=(240, 240, 240)).save(ruta_img, format="PNG")

    legible = ExtractorImagen(motor_ocr=FakeMotorOcr(("Certificado 22340752",))).leer(str(ruta_img))
    assert legible.error == ""
    assert legible.paginas == ("Certificado 22340752",)
    assert legible.metadatos["es_imagen"] == "true"
    assert legible.metadatos["paginas_en_imagen"] == "1"
    assert legible.metadatos["paginas_ocr"] == "1"
    assert legible.metadatos["ocr_aplicado"] == "true"

    fallido = ExtractorImagen(motor_ocr=FakeMotorOcrFallido()).leer(str(ruta_img))
    assert fallido.metadatos["es_imagen"] == "true"
    assert fallido.metadatos["sin_capa_texto"] == "true"
    assert fallido.paginas == ("",)
    assert "Archivo de imagen sin capa de texto" in fallido.error


def test_reconocer_imagenes_windows_degrada_en_entornos_no_disponibles(monkeypatch) -> None:
    from app.adaptadores import extractores

    assert reconocer_imagenes_windows(()) == ()

    monkeypatch.setattr(extractores.os, "name", "posix")
    assert reconocer_imagenes_windows((b"png1", b"png2")) == ("", "")

    monkeypatch.setattr(extractores.os, "name", "nt")
    monkeypatch.setattr(extractores.shutil, "which", lambda _: None)
    assert reconocer_imagenes_windows((b"png1",)) == ("",)

    monkeypatch.setattr(extractores.shutil, "which", lambda _: "powershell.exe")

    def _subproc_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="powershell.exe", timeout=1)

    monkeypatch.setattr(extractores.subprocess, "run", _subproc_timeout)
    assert reconocer_imagenes_windows((b"png1",)) == ("",)

    @dataclass
    class FakeCompletedProcess:
        returncode: int
        stdout: str

    monkeypatch.setattr(
        extractores.subprocess,
        "run",
        lambda *a, **k: FakeCompletedProcess(returncode=0, stdout="no es json"),
    )
    assert reconocer_imagenes_windows((b"png1",)) == ("",)

    monkeypatch.setattr(
        extractores.subprocess,
        "run",
        lambda *a, **k: FakeCompletedProcess(returncode=0, stdout='"texto unico"'),
    )
    assert reconocer_imagenes_windows((b"png1",)) == ("texto unico",)

    monkeypatch.setattr(
        extractores.subprocess,
        "run",
        lambda *a, **k: FakeCompletedProcess(returncode=0, stdout='["uno"]'),
    )
    assert reconocer_imagenes_windows((b"png1", b"png2")) == ("uno", "")


def test_ocr_real_sobre_poliza_cum_velez() -> None:
    ruta = ruta_muestra("CUM_100087722_0 VELEZ.pdf")
    documento = leer_documento(ruta, con_tablas=False)

    assert documento.error == ""
    assert documento.metadatos.get("paginas_en_imagen") == "1,2,3,14,15"
    assert documento.metadatos.get("paginas_sin_texto") == "1,2,3,14,15"
    assert documento.metadatos.get("paginas_ocr") == "1,2,3,14,15"
    assert documento.metadatos.get("ocr_aplicado") == "true"
    assert documento.paginas_sin_texto == ()
    for pagina in (1, 2, 3, 14, 15):
        assert documento.paginas[pagina - 1].strip() != ""
    assert "MUNDIAL" in documento.paginas[1].upper() or "MUNDIAL" in documento.paginas[14].upper()


def test_pdf_sin_renderizado_degrada_sin_llamar_ocr(tmp_path, monkeypatch) -> None:
    from pypdf import PdfWriter

    from app.adaptadores import extractores

    ruta = tmp_path / "sin_render.pdf"
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    with open(ruta, "wb") as archivo:
        escritor.write(archivo)

    monkeypatch.setattr(extractores, "_renderizar_paginas_pdf_png", lambda *a, **k: ())
    motor = FakeMotorOcr(("no debe usarse",))
    documento = ExtractorPdf(motor_ocr=motor).leer(str(ruta), con_tablas=False)

    assert motor.llamadas == []
    assert documento.metadatos["sin_capa_texto"] == "true"
    assert "reconocimiento óptico" in documento.error


def test_renderizado_pdfium_es_seguro_en_concurrencia() -> None:
    from concurrent.futures import ThreadPoolExecutor

    ruta = ruta_muestra("10. CDP_8526.pdf")
    with ThreadPoolExecutor(max_workers=4) as pool:
        imagenes = list(pool.map(lambda _: renderizar_pagina_imagen(ruta, pagina=1), range(8)))

    assert len(imagenes) == 8
    assert all(img.startswith(b"\x89PNG\r\n\x1a\n") for img in imagenes)


def test_extractor_imagen_amplia_imagenes_pequenas_para_ocr(tmp_path) -> None:
    import io
    from PIL import Image

    ruta = tmp_path / "caratula_pequena.jpg"
    Image.new("RGB", (600, 300), color=(245, 245, 245)).save(ruta, format="JPEG")

    class MotorCaptura:
        def __init__(self) -> None:
            self.recibidas: list[bytes] = []

        def reconocer(self, imagenes_png):
            self.recibidas.extend(imagenes_png)
            return ("COMPAÑÍA MUNDIAL DE SEGUROS\nNo. PÓLIZA B-100087722",)

    motor = MotorCaptura()
    documento = ExtractorImagen(motor_ocr=motor).leer(str(ruta))

    assert documento.error == ""
    assert documento.metadatos["ocr_aplicado"] == "true"
    assert len(motor.recibidas) == 1
    with Image.open(io.BytesIO(motor.recibidas[0])) as enviada:
        assert enviada.width >= 1800


def test_reconstruccion_rapidocr_motor_compuesto_y_decodificador_qr(tmp_path) -> None:
    import io

    from PIL import Image

    from app.adaptadores.extractores import (
        MotorOcrCompuesto,
        _reconstruir_lineas_rapidocr,
        decodificar_qr_imagenes,
    )

    # 1. Reconstrucción de renglones y separación de columnas con `` | ``.
    cajas = [
        ([[10, 10], [80, 10], [80, 25], [10, 25]], "No. PÓLIZA", 0.95),
        ([[140, 11], [240, 11], [240, 26], [140, 26]], "B-100087722", 0.97),
        ([[10, 50], [110, 50], [110, 65], [10, 65]], "CUMPLIMIENTO", 0.94),
        ([[115, 50], [180, 50], [180, 65], [115, 65]], "CONTRATO", 0.92),
        ([[300, 50], [410, 50], [410, 65], [300, 65]], "1.031.819,30", 0.96),
    ]
    texto = _reconstruir_lineas_rapidocr(cajas)
    assert texto.splitlines() == [
        "No. PÓLIZA | B-100087722",
        "CUMPLIMIENTO CONTRATO | 1.031.819,30",
    ]
    assert _reconstruir_lineas_rapidocr([]) == ""

    # 2. MotorOcrCompuesto usa secundario solo para páginas vacías.
    primario = FakeMotorOcr(respuestas=("Página 1 OK", ""))
    primario.nombre_motor = "rapidocr"  # type: ignore[attr-defined]
    secundario = FakeMotorOcr(respuestas=("Página 2 rescatada",))
    secundario.nombre_motor = "windows_ocr"  # type: ignore[attr-defined]
    compuesto = MotorOcrCompuesto(motores=(primario, secundario))

    salida = compuesto.reconocer((b"png1", b"png2"))
    assert salida == ("Página 1 OK", "Página 2 rescatada")
    assert primario.llamadas == [2]
    assert secundario.llamadas == [1]
    assert compuesto.ultimo_motor_usado == "rapidocr+windows_ocr"
    assert compuesto.reconocer(()) == ()

    # 3. Decodificación QR degrada con seguridad ante vacíos o imágenes sin QR.
    assert decodificar_qr_imagenes(()) == ()
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), color=(255, 255, 255)).save(buf, format="PNG")
    assert decodificar_qr_imagenes((buf.getvalue(), b"no-es-imagen")) == ()

    # 4. leer_documento(usar_cache=False) y alta_precision=True fuerzan lectura nueva.
    ruta_xml = tmp_path / "f.xml"
    ruta_xml.write_text("<reporte><estado>uno</estado></reporte>", encoding="utf-8")
    primera = leer_documento(str(ruta_xml), usar_cache=True)
    segunda = leer_documento(str(ruta_xml), usar_cache=False)
    assert primera.texto() == segunda.texto()

    from pypdf import PdfWriter

    ruta_pdf_vacio = tmp_path / "vacio.pdf"
    escritor = PdfWriter()
    escritor.add_blank_page(width=120, height=120)
    with open(ruta_pdf_vacio, "wb") as archivo:
        escritor.write(archivo)
    doc_alta = leer_documento(str(ruta_pdf_vacio), con_tablas=False, alta_precision=True)
    assert "reconocimiento óptico" in doc_alta.error


def test_preprocesamiento_opencv_qr_multiescala_y_refuerzo_local(tmp_path, monkeypatch) -> None:
    import cv2
    import numpy as np
    from PIL import Image

    from app.adaptadores import extractores

    # 1. Preprocesamiento OpenCV corrige inclinación sintética y entrega PNG válido.
    lienzo = np.full((320, 640), 255, dtype=np.uint8)
    for y in range(60, 260, 26):
        cv2.line(lienzo, (90, y), (550, y), 0, 3)
    matriz = cv2.getRotationMatrix2D((320, 160), 4.0, 1.0)
    rotada = cv2.warpAffine(lienzo, matriz, (640, 320), borderValue=255)
    ok, buf_rot = cv2.imencode(".png", rotada)
    assert ok

    salida_clahe = extractores.preprocesar_imagen_poliza_cv2(buf_rot.tobytes(), modo="clahe")
    salida_adapt = extractores.preprocesar_imagen_poliza_cv2(buf_rot.tobytes(), modo="adaptativo")
    assert salida_clahe.startswith(b"\x89PNG")
    assert salida_adapt.startswith(b"\x89PNG")
    assert extractores.preprocesar_imagen_poliza_cv2(b"") == b""
    assert extractores.preprocesar_imagen_poliza_cv2(b"no-png") == b"no-png"

    # 2. QR multiescala degrada en vacío y detecta URL en pasada por cuadrantes cuando falla la directa.
    assert extractores.decodificar_qr_multiescala(()) == ()
    intentos: list[int] = []

    def qr_en_cuadrantes(imgs):
        intentos.append(len(imgs))
        if len(intentos) == 1:
            return ()
        return ("https://portal.aseguradora.example/verificar/B-100087722",)

    monkeypatch.setattr(extractores, "decodificar_qr_imagenes", qr_en_cuadrantes)
    encontrados = extractores.decodificar_qr_multiescala((buf_rot.tobytes(),))
    assert encontrados == ("https://portal.aseguradora.example/verificar/B-100087722",)
    assert len(intentos) == 2

    # 3. reforzar_lectura_poliza_local ejecuta pasada 2 local sin errores sobre imagen PNG.
    ruta_img = tmp_path / "caratula_prueba.png"
    Image.new("RGB", (240, 160), color=(255, 255, 255)).save(ruta_img, format="PNG")
    res = extractores.reforzar_lectura_poliza_local(str(ruta_img))
    assert "variantes" in res and "urls_qr" in res
    assert extractores.reforzar_lectura_poliza_local(str(tmp_path / "no_existe.pdf")) == {
        "variantes": [],
        "urls_qr": (),
    }

    # 4. MotorOcrCompuesto predeterminado prioriza RapidOCR y recorte ROI en carátula.
    predeterminado = extractores.MotorOcrCompuesto()
    assert predeterminado._motores[0].nombre_motor == "rapidocr"
    assert predeterminado._motores[1].nombre_motor == "windows_ocr"
    recortes = extractores._recortar_regiones_poliza_cv2(ruta_img.read_bytes())
    assert len(recortes) == 3
    assert extractores._recortar_regiones_poliza_cv2(b"") == ()


def test_una_lectura_con_tablas_sirve_para_la_siguiente_sin_tablas(tmp_path) -> None:
    """Leer el mismo archivo dos veces por una bandera distinta costaba otra extracción completa.

    La vista previa pide las tablas y la clasificación no, así que el mismo documento se abría
    dos veces en una sola petición. Ahora la segunda lectura reutiliza la primera y se queda
    sin tablas, que es lo que pidió.
    """
    ruta = tmp_path / "factura.xml"
    ruta.write_text(
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<Invoice><ID>FE-77</ID></Invoice>",
        encoding="utf-8",
    )
    lecturas: list[bool] = []
    extractor_real = ExtractorXml()

    class ExtractorQueCuenta:
        extensiones = (".xml",)

        def admite(self, ruta_archivo: str) -> bool:
            return extractor_real.admite(ruta_archivo)

        def leer(self, ruta_archivo: str, con_tablas: bool = True) -> DocumentoLeido:
            lecturas.append(con_tablas)
            return extractor_real.leer(ruta_archivo, con_tablas=con_tablas)

    import app.adaptadores.extractores as modulo

    originales = modulo.EXTRACTORES
    modulo.EXTRACTORES = (ExtractorQueCuenta(),)
    modulo._MEMORIA_LECTURAS.clear()
    try:
        con_tablas = leer_documento(str(ruta), con_tablas=True)
        sin_tablas = leer_documento(str(ruta), con_tablas=False)
    finally:
        modulo.EXTRACTORES = originales

    assert lecturas == [True], "la segunda lectura no debe volver a abrir el archivo"
    assert sin_tablas.texto() == con_tablas.texto()
    assert sin_tablas.tablas == ()


def test_la_huella_es_el_contenido_y_no_la_fecha(tmp_path) -> None:
    """Dos archivos del mismo tamaño escritos en el mismo instante no comparten huella.

    Windows actualiza la fecha de modificación con granularidad de milisegundos, así que
    reemplazar un archivo por otro igual de grande puede dejar el mismo tamaño y la misma
    fecha. La huella se calcula sobre el contenido para que ese caso no devuelva el documento
    anterior.
    """
    from app.adaptadores.extractores import huella_contenido

    ruta = tmp_path / "soporte.xml"
    ruta.write_bytes(b"<Invoice><ID>FE-78</ID></Invoice>")
    antes = huella_contenido(str(ruta))
    estado_antes = os.stat(str(ruta))

    ruta.write_bytes(b"<Invoice><ID>FE-79</ID></Invoice>")
    os.utime(str(ruta), ns=(estado_antes.st_atime_ns, estado_antes.st_mtime_ns))
    estado_despues = os.stat(str(ruta))

    assert estado_despues.st_size == estado_antes.st_size
    assert estado_despues.st_mtime_ns == estado_antes.st_mtime_ns
    assert huella_contenido(str(ruta)) != antes
    assert huella_contenido(str(tmp_path / "no-existe.xml")) is None
