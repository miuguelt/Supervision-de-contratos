"""Tier 2 — extracción de ejecución, SECOP Abierto, ZIP/XML y generación completa."""

from __future__ import annotations

import importlib
import io
import os
import zipfile
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.adaptadores.clasificador import clasificar
from app.adaptadores.documento_docx import MARCA_PENDIENTE
from app.adaptadores.extractores import ExtractorXml, leer_documento
from app.adaptadores.volcado_docx import volcar_documento
from app.dominio.modelos import (
    CertificadoDisponibilidad,
    Clasificacion,
    DatosPublicosSecop,
    EstadoResaltado,
    FacturaExpediente,
    Garantia,
    GrupoObligacion,
    HitoCronograma,
    ModalidadSeleccion,
    ModificacionContrato,
    Obligacion,
    Origen,
    Proponente,
    RegistroPresupuestal,
    TipoDocumento,
)
from app.puertos.extraccion import DocumentoLeido, Tabla
from app.puertos.precios import FuenteNoDisponible
from app.servicios.analisis import ServicioAnalisis, precargar_informe
from app.servicios.extraccion_campos import (
    DocumentoClasificado,
    construir_expediente,
    enriquecer_con_secop,
)
from app.servicios.extraccion_ejecucion import (
    leer_acta_inicio,
    leer_acta_recibo,
    leer_antecedentes,
    leer_aprobacion_garantia,
    leer_factura,
    leer_informe_contratista,
    leer_modificacion_contrato,
    leer_planilla_seguridad_social,
    leer_poliza,
    leer_soporte_ejecucion,
)
from app.servicios.generador_informe import PLANTILLA_PREDETERMINADA, generar_informe

pytestmark = pytest.mark.tier2

XML_FACTURA_DIAN = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>FE-1025</cbc:ID>
  <cbc:UUID>abcdef1234567890abcdef1234567890abcdef12</cbc:UUID>
  <cbc:IssueDate>2026-12-05</cbc:IssueDate>
  <cbc:DocumentCurrencyCode>COP</cbc:DocumentCurrencyCode>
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
      <cac:PartyTaxScheme>
        <cbc:RegistrationName>SENA</cbc:RegistrationName>
        <cbc:CompanyID schemeID="1">899999034</cbc:CompanyID>
      </cac:PartyTaxScheme>
    </cac:Party>
  </cac:AccountingCustomerParty>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount>10318193.00</cbc:LineExtensionAmount>
    <cbc:PayableAmount>10318193.00</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:InvoiceLine>
    <cbc:ID>1</cbc:ID>
    <cbc:InvoicedQuantity>1</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount>10318193.00</cbc:LineExtensionAmount>
    <cac:Item><cbc:Description>Materiales deportivos</cbc:Description></cac:Item>
    <cac:Price><cbc:PriceAmount>10318193.00</cbc:PriceAmount></cac:Price>
  </cac:InvoiceLine>
</Invoice>
"""


def _clasificado(
    tipo: TipoDocumento,
    paginas: tuple[str, ...] = ("",),
    tablas: tuple[Tabla, ...] = (),
    nombre: str = "soporte.pdf",
    metadatos: dict[str, str] | None = None,
) -> DocumentoClasificado:
    return DocumentoClasificado(
        DocumentoLeido(
            nombre=nombre,
            paginas=paginas,
            tablas=tablas,
            metadatos=metadatos or {},
        ),
        tipo,
    )


@dataclass
class FakeFuenteSecopAbierto:
    """Doble tipado para probar integración sin salir a la red."""

    nombre: str = "SECOP II falso"
    respuesta: DatosPublicosSecop = field(
        default_factory=lambda: DatosPublicosSecop(consultado=True)
    )
    falla: bool = False
    consultas: list[tuple[str, str]] = field(default_factory=list)

    def consultar(
        self,
        id_contrato: str = "",
        numero_proceso: str = "",
        nit_contratista: str = "",
    ) -> DatosPublicosSecop:
        self.consultas.append((id_contrato, numero_proceso))
        if self.falla:
            raise FuenteNoDisponible("SECOP II sin respuesta")
        return self.respuesta


# --------------------------------------------------------------------------------------
# Extractores individuales de ejecución
# --------------------------------------------------------------------------------------


def test_leer_poliza_con_tabla_y_desde_texto() -> None:
    tabla = Tabla(
        pagina=1,
        filas=(
            ("Amparo", "Desde", "Hasta", "Valor asegurado"),
            ("Cumplimiento del contrato", "18/11/2026", "18/06/2027", "$1.031.819"),
            ("Calidad y correcto funcionamiento de los bienes", "18/11/2026", "18/06/2027", "$2.063.639"),
        ),
    )
    poliza = leer_poliza(
        _clasificado(
            TipoDocumento.POLIZA,
            (
                "SEGUROS MUNDIAL\nPóliza No. 45-44-101000123\nCertificado: 0\n"
                "Fecha de expedición: 18/11/2026",
            ),
            (tabla,),
            nombre="poliza.pdf",
        )
    )
    garantia = poliza["garantias_constituidas"][0]
    assert garantia.titulo == "GARANTÍA ÚNICA DE CUMPLIMIENTO"
    assert garantia.aseguradora == "SEGUROS MUNDIAL"
    assert garantia.numero_poliza == "45-44-101000123"
    assert garantia.certificado == "0"
    assert garantia.fecha_expedicion == date(2026, 11, 18)
    assert garantia.amparos[0].valor == Decimal("1031819")

    rce = leer_poliza(
        _clasificado(
            TipoDocumento.POLIZA,
            (
                "Aseguradora: SEGUROS DEL ESTADO\n"
                "Número de póliza: 18-40-101085052\n"
                "Responsabilidad civil extracontractual 19/06/2026 al 18/12/2026 $350.181.000",
            ),
        )
    )
    assert (
        rce["garantias_constituidas"][0].titulo
        == "GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"
    )
    assert leer_poliza(_clasificado(TipoDocumento.POLIZA, ("Página sin póliza",))) == {}


def test_leer_poliza_desde_texto_ocr_y_sin_inventar_ruido() -> None:
    ocr_claro = leer_poliza(
        _clasificado(
            TipoDocumento.POLIZA,
            (
                "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
                "No. PÓLIZA B-100087722\n"
                "CERTIFICADO 22340752\n"
                "FECHA DE EXPED'CIÓN 19/11/2026\n"
                "Cumplimiento 18/11/2026 al 18/06/2027 $1.031.819,30\n"
                "Calidad de los elementos 18/11/2026 al 18/06/2027 $2.063.638,60",
            ),
            nombre="poliza_ocr.pdf",
        )
    )
    g_clara = ocr_claro["garantias_constituidas"][0]
    assert g_clara.aseguradora == "COMPAÑÍA MUNDIAL DE SEGUROS"
    assert g_clara.numero_poliza == "B-100087722"
    assert g_clara.certificado == "22340752"
    assert g_clara.fecha_expedicion == date(2026, 11, 19)
    assert len(g_clara.amparos) == 2
    assert g_clara.amparos[0].valor == Decimal("1031819.30")
    assert g_clara.amparos[1].nombre == "Calidad de los elementos"
    assert g_clara.amparos[1].valor == Decimal("2063638.60")

    ocr_ruidoso = leer_poliza(
        _clasificado(
            TipoDocumento.POLIZA,
            (
                "Garantía única de cumplimiento en favor de Entidades estatales\n"
                "30/05/2025-1317-NT-P-05-NTPSUS2R00000060",
                "LA COMPAÑIA MUNDIAL DE SEGUROS S.A.\n"
                "Que la garantía contenida en la póliza B-1eee87722 expedida por la Compañía en 19/11/2026",
            ),
            nombre="poliza_ruido.pdf",
        )
    )
    g_ruido = ocr_ruidoso["garantias_constituidas"][0]
    assert g_ruido.aseguradora == "COMPAÑÍA MUNDIAL DE SEGUROS"
    assert g_ruido.numero_poliza == ""
    assert g_ruido.fecha_expedicion == date(2026, 11, 19)
    assert g_ruido.amparos == ()

    assert leer_poliza(_clasificado(TipoDocumento.POLIZA, ("Mundial de Seguros S.A.",))) == {}


def test_leer_poliza_real_cum_velez_con_ocr() -> None:
    ruta = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "doc",
        "CUM_100087722_0 VELEZ.pdf",
    )
    if not os.path.exists(ruta):
        pytest.skip("No está CUM_100087722_0 VELEZ.pdf en doc/.")

    documento = leer_documento(ruta, con_tablas=True, alta_precision=True)
    tipo, codigo = clasificar(documento)
    assert tipo is TipoDocumento.POLIZA

    resultado = leer_poliza(DocumentoClasificado(documento, tipo, codigo))
    garantia = resultado["garantias_constituidas"][0]
    assert garantia.titulo == "GARANTÍA ÚNICA DE CUMPLIMIENTO"
    assert garantia.aseguradora == "COMPAÑÍA MUNDIAL DE SEGUROS"
    assert garantia.fecha_expedicion == date(2026, 11, 19)
    assert garantia.numero_poliza == "B-100087722"
    assert garantia.anexo == "0"
    assert garantia.certificado == "22340752"
    assert len(garantia.amparos) == 2
    assert garantia.amparos[0].valor == Decimal("1031819.30")


def test_leer_aprobacion_garantia_completa_garantias_del_contrato() -> None:
    aprobacion = _clasificado(
        TipoDocumento.APROBACION_GARANTIA,
        (
            "SECOP II Detalle de garantía\nAseguradora: Seguros mundial\n"
            "Número de póliza: 45-44-101000123\nCertificado: 0\n"
            "Fecha de expedición: 18/11/2026\nFecha de aprobación: 20/11/2026",
        ),
        nombre="aprobacion_garantia.pdf",
    )
    datos_apr = leer_aprobacion_garantia(aprobacion)
    assert datos_apr["fecha_aprobacion_global"] == date(2026, 11, 20)

    contrato_tabla = Tabla(
        pagina=1,
        filas=(
            ("Id de la garantía", "Justificación", "Tipo de garantía", "Valor", "Emisor"),
            ("CO1.WRT.21179912", "Cumplimiento del contrato", "Seguro", "1.031.819 COP", "Seguros mundial"),
        ),
    )
    contrato = _clasificado(
        TipoDocumento.CONTRATO,
        ("CO1.PCCNTR.10147763 Cumplimiento del contrato 10,00 18/11/2026 8:00:00 AM 18/06/2027 6:00:00 PM",),
        (contrato_tabla,),
        nombre="contrato.pdf",
    )
    expediente, _ = construir_expediente((contrato, aprobacion))
    assert len(expediente.garantias_constituidas) == 1
    g = expediente.garantias_constituidas[0]
    assert g.numero_poliza == "45-44-101000123"
    assert g.fecha_aprobacion == date(2026, 11, 20)


def test_leer_factura_desde_xml_dian_y_pdf(tmp_path) -> None:
    ruta_xml = tmp_path / "factura.xml"
    ruta_xml.write_text(XML_FACTURA_DIAN, encoding="utf-8")
    doc_xml = ExtractorXml().leer(str(ruta_xml), con_tablas=True)
    tipo, _ = clasificar(doc_xml)
    assert tipo is TipoDocumento.FACTURA

    factura = leer_factura(DocumentoClasificado(doc_xml, tipo))
    assert factura is not None
    assert factura.numero == "FE-1025"
    assert factura.fecha == date(2026, 12, 5)
    assert factura.valor == Decimal("10318193.00")
    assert factura.nit_emisor == "901498034-6"
    assert factura.nit_adquirente == "899999034-1"
    assert factura.cufe.startswith("abcdef123456")

    attached = (
        '<AttachedDocument xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
        f"<cbc:Description><![CDATA[{XML_FACTURA_DIAN}]]></cbc:Description>"
        "</AttachedDocument>"
    )
    factura_attached = leer_factura(
        _clasificado(TipoDocumento.FACTURA, (attached,), nombre="attached.xml")
    )
    assert factura_attached is not None and factura_attached.numero == "FE-1025"

    factura_pdf = leer_factura(
        _clasificado(
            TipoDocumento.FACTURA,
            (
                "Factura Electrónica de Venta No. FE-200\n"
                "Fecha de emisión: 10/12/2026\n"
                "NIT del emisor: 901498034-6\n"
                "NIT del adquirente: 899999034-1\n"
                "Total a pagar: $5.000.000\n"
                "CUFE: 0123456789abcdef0123456789abcdef01234567",
            ),
            nombre="factura.pdf",
        )
    )
    assert factura_pdf is not None
    assert factura_pdf.numero == "FE-200"
    assert factura_pdf.valor == Decimal("5000000")
    assert leer_factura(_clasificado(TipoDocumento.FACTURA, ("sin datos",))) is None
    assert leer_factura(_clasificado(TipoDocumento.FACTURA, ("<Invoice><roto",))) is None


def test_leer_planilla_antecedentes_actas_y_modificaciones() -> None:
    aporte = leer_planilla_seguridad_social(
        _clasificado(
            TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
            (
                "Planilla Integrada PILA Número de planilla: 8642267119\n"
                "Periodo de cotización: 2026-11\nFecha de pago: 04/12/2026\n"
                "Aportes a Salud, Pensión y ARL",
            ),
            nombre="pila.pdf",
        )
    )
    assert aporte is not None
    assert aporte.planilla == "8642267119"
    assert aporte.periodo == "2026-11"
    assert aporte.fecha_pago == date(2026, 12, 4)
    assert leer_planilla_seguridad_social(
        _clasificado(TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL, ("texto vacío",))
    ) is None

    antecedentes = leer_antecedentes(
        _clasificado(
            TipoDocumento.ANTECEDENTES,
            (
                "Contraloría General de la República Boletín de Responsables Fiscales NIT 901498034-6 Fecha de consulta: 10/12/2026 NO SE ENCUENTRA REPORTADO",
                "Procuraduría General de la Nación SIRI NIT 901498034-6 Fecha de expedición: 10/12/2026 NO PRESENTA INHABILIDADES",
                "Policía Nacional Antecedentes Judiciales CC 1000000001 Fecha de consulta: 10/12/2026 NO TIENE ASUNTOS PENDIENTES",
                "Policía Nacional Registro Nacional de Medidas Correctivas RNMC CC 1000000001 Fecha de consulta: 10/12/2026 REGISTRA MEDIDAS CORRECTIVAS VIGENTES",
            ),
            nombre="antecedentes.pdf",
        )
    )
    por_tipo = {a.tipo: a for a in antecedentes}
    assert set(por_tipo) == {"fiscal", "disciplinario", "judicial", "medidas_correctivas"}
    assert por_tipo["fiscal"].sin_novedad is True
    assert por_tipo["medidas_correctivas"].sin_novedad is False

    inicio = leer_acta_inicio(
        _clasificado(
            TipoDocumento.ACTA_INICIO,
            ("Acta de inicio CO1.PCCNTR.10147763 Fecha de inicio real: 25/11/2026 Fecha de terminación: 18/12/2026",),
            nombre="acta_inicio.pdf",
        )
    )
    assert inicio["fecha_acta_inicio"] == date(2026, 11, 25)
    assert inicio["fecha_terminacion"] == date(2026, 12, 18)

    recibo = leer_acta_recibo(
        _clasificado(
            TipoDocumento.ACTA_RECIBO,
            (
                "Acta de recibo a satisfacción No. 01 Fecha: 15/12/2026 "
                "Desde el 25/11/2026 al 15/12/2026. Observaciones: Bienes entregados a satisfacción. Firma",
            ),
            nombre="acta_recibo.pdf",
        )
    )
    assert recibo is not None
    assert recibo.numero == "01"
    assert recibo.periodo_desde == date(2026, 11, 25)
    assert recibo.periodo_hasta == date(2026, 12, 15)
    assert "Bienes entregados" in recibo.observaciones

    informe_c = leer_informe_contratista(
        _clasificado(
            TipoDocumento.INFORME_CONTRATISTA,
            (
                "Informe No. 01 Fecha: 15/12/2026 Incluye registro fotográfico, "
                "elementos de protección personal EPP, sustancias químicas, incidentes y certificado ARL.",
            ),
            nombre="informe_contratista.pdf",
        )
    )
    assert informe_c is not None and len(informe_c.items_siga) >= 4

    bancaria = leer_soporte_ejecucion(
        _clasificado(
            TipoDocumento.CERTIFICACION_BANCARIA,
            ("Certificado No. 881 Fecha: 18/11/2026 Cuenta de ahorros Davivienda",),
            nombre="certificacion_bancaria.pdf",
        )
    )
    assert bancaria is not None and bancaria.numero == "881"

    licencia_sst = leer_soporte_ejecucion(
        _clasificado(
            TipoDocumento.SOPORTE_SST_AMBIENTAL,
            ("Resolución Licencia SST para investigación de accidentes de trabajo",),
            nombre="ResolucionLicencia.pdf",
        )
    )
    assert licencia_sst is not None
    assert licencia_sst.items_siga == ()

    mod = leer_modificacion_contrato(
        _clasificado(
            TipoDocumento.MODIFICACION_CONTRATO,
            (
                "Otrosí No. 1 Prórroga y Adición de 15 días por valor de $2.000.000 "
                "Nueva fecha de terminación: 02/01/2027 Justificación: Mayor cobertura deportiva. Cláusula",
            ),
            nombre="otrosi_1.pdf",
        )
    )
    assert mod is not None
    assert mod.numero == "1"
    assert mod.dias == 15
    assert mod.valor == Decimal("2000000")
    assert mod.nueva_fecha_terminacion == date(2027, 1, 2)
    assert leer_modificacion_contrato(
        _clasificado(TipoDocumento.MODIFICACION_CONTRATO, ("",))
    ) is None
    assert leer_modificacion_contrato(
        _clasificado(TipoDocumento.MODIFICACION_CONTRATO, ("Suspensión y reinicio del contrato",))
    ) is None
    assert leer_acta_recibo(_clasificado(TipoDocumento.ACTA_RECIBO, ("",))) is None

    inicio_suelto = leer_acta_inicio(
        _clasificado(TipoDocumento.ACTA_INICIO, ("Acta del 01/12/2026",))
    )
    assert inicio_suelto["fecha_acta_inicio"] == date(2026, 12, 1)

    ant_1 = _clasificado(
        TipoDocumento.ANTECEDENTES,
        ("", "Contraloría General de la República"),
        nombre="ant1.pdf",
    )
    ant_2 = _clasificado(
        TipoDocumento.ANTECEDENTES,
        ("Contraloría General de la República 10/12/2026 REGISTRA SANCIONES",),
        nombre="ant2.pdf",
    )
    exp_ant, _ = construir_expediente((ant_1, ant_2))
    assert len(exp_ant.antecedentes) == 1
    assert exp_ant.antecedentes[0].fecha == date(2026, 12, 10)
    assert exp_ant.antecedentes[0].sin_novedad is False

    exp_mod, extras_mod = construir_expediente(
        (
            _clasificado(
                TipoDocumento.CONTRATO,
                ("",),
                (
                    Tabla(
                        pagina=1,
                        filas=(
                            ("Número del contrato", "CO1.PCCNTR.10147763"),
                            ("Cuantía del contrato", "10.000.000 COP"),
                        ),
                    ),
                ),
            ),
            _clasificado(
                TipoDocumento.MODIFICACION_CONTRATO,
                (
                    "Otrosí No. 1 Prórroga y Adición de 10 días por valor de $1.000.000 "
                    "Nueva fecha de terminación: 28/12/2026 Justificación: Ampliación autorizada. Cláusula",
                ),
            ),
        )
    )
    inf_mod = precargar_informe(exp_mod, extras_mod)
    assert inf_mod.prorroga.valor == "1"
    assert inf_mod.adicion.valor == "1"
    assert inf_mod.valor_actual.valor == "$11.000.000"
    assert "Ampliación autorizada" in inf_mod.justificacion_modificacion


# --------------------------------------------------------------------------------------
# Deduplicación de contratos y SECOP Abierto sin pisar PDFs
# --------------------------------------------------------------------------------------


def test_deduplica_multiples_exportaciones_del_contrato_en_doc(expediente_muestra) -> None:
    expediente, _ = expediente_muestra
    contratos = [
        d for d in expediente.documentos if d.tipo is TipoDocumento.CONTRATO
    ]
    assert len(contratos) >= 3
    assert len(expediente.garantias_constituidas) == 1
    assert len(expediente.garantias_exigidas) == 2


def test_enriquecer_con_secop_no_pisa_pdfs_ni_pierde_digito_verificacion(
    expediente_muestra,
) -> None:
    expediente_orig, extras_orig = expediente_muestra
    expediente = replace(expediente_orig)
    extras = dict(extras_orig)
    nit_original = expediente.nit_adjudicatario
    assert nit_original == "901498034-6"

    secop = DatosPublicosSecop(
        id_contrato="CO1.PCCNTR.10147763",
        numero_proceso="MC-RS-CGAO-032-2026",
        estado_contrato="En ejecución",
        objeto="Objeto diferente desde datos abiertos",
        contratista="OTRO NOMBRE",
        documento_contratista="901498034",
        ofertas_recibidas=4,
        proponentes=(Proponente(nombre="GRAN COMERCIALIZADORA DE SANTANDER SAS"),),
        cronograma=(HitoCronograma(nombre="Presentación de Ofertas", fecha=date(2026, 11, 13)),),
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                aseguradora="Seguros mundial",
                numero_poliza="B-100087722",
                fecha_aprobacion=date(2026, 11, 20),
            ),
        ),
        facturas=(FacturaExpediente(numero="SECOP-1", fecha=date(2026, 12, 1), valor=Decimal("1000000")),),
        modificaciones=(ModificacionContrato(numero="1", tipo="prorroga", dias=5),),
        consultado=True,
    )

    enriquecer_con_secop(expediente, secop, extras)
    assert expediente.nit_adjudicatario == "901498034-6"
    assert expediente.objeto.startswith("Contratar la compra de materiales")
    assert expediente.adjudicatario == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert expediente.ofertas_recibidas == 4
    assert len(expediente.proponentes) == 1
    assert len(expediente.cronograma) == 1
    assert len(expediente.garantias_constituidas) == 1
    assert expediente.garantias_constituidas[0].numero_poliza == "B-100087722"
    assert expediente.garantias_constituidas[0].fecha_aprobacion == date(2026, 11, 20)


def test_enriquecer_con_secop_completa_expediente_vacio_y_respeta_no_consultado() -> None:
    vacio, _ = construir_expediente(())
    assert enriquecer_con_secop(vacio, None) is vacio

    sin_consulta = DatosPublicosSecop(id_contrato="CO1.PCCNTR.1", consultado=False)
    enriquecer_con_secop(vacio, sin_consulta)
    assert vacio.numero_contrato == ""

    completo_secop = DatosPublicosSecop(
        id_contrato="CO1.PCCNTR.9999",
        numero_proceso="MC-RS-CGAO-099-2026",
        estado_contrato="En ejecución",
        objeto="Contratar suministro de prueba",
        tipo_contrato="Suministro",
        modalidad="Mínima cuantía",
        fecha_firma=date(2026, 11, 1),
        fecha_inicio=date(2026, 11, 2),
        fecha_fin=date(2026, 12, 2),
        plazo_dias=30,
        valor_contrato=Decimal("5000000"),
        presupuesto_oficial=Decimal("5500000"),
        contratista="PROVEEDOR SAS",
        documento_contratista="900111222-3",
        supervisor="SUPERVISOR PRUEBA",
        lugar_ejecucion="Vélez, Santander",
        ofertas_recibidas=3,
        proponentes=(Proponente(nombre="PROVEEDOR SAS"),),
        cronograma=(HitoCronograma(nombre="Inicio", fecha=date(2026, 11, 2)),),
        facturas=(FacturaExpediente(numero="FE-1", fecha=date(2026, 11, 20), valor=Decimal("2500000")),),
        modificaciones=(ModificacionContrato(numero="1", tipo="adicion", valor=Decimal("500000")),),
        consultado=True,
    )
    extras: dict[str, object] = {"ofertas_recibidas": 0}
    enriquecer_con_secop(vacio, completo_secop, extras)
    assert vacio.numero_contrato == "CO1.PCCNTR.9999"
    assert vacio.numero_proceso == "MC-RS-CGAO-099-2026"
    assert vacio.modalidad is ModalidadSeleccion.MINIMA_CUANTIA
    assert vacio.valor_adjudicado == Decimal("5000000")
    assert vacio.presupuesto_oficial == Decimal("5500000")
    assert vacio.nit_adjudicatario == "900111222-3"
    assert vacio.plazo_dias == 30
    assert vacio.lugar_ejecucion == "Vélez, Santander"
    assert vacio.supervisor == "SUPERVISOR PRUEBA"
    assert vacio.fecha_suscripcion == date(2026, 11, 1)
    assert vacio.fecha_inicio == date(2026, 11, 2)
    assert vacio.fecha_terminacion == date(2026, 12, 2)
    assert extras["ofertas_recibidas"] == 3
    assert len(vacio.facturas) == 1
    assert len(vacio.modificaciones) == 1


def test_servicio_analisis_consulta_secop_abierto_y_registra_falla(
    documentos_muestra,
) -> None:
    secop_ok = FakeFuenteSecopAbierto(
        respuesta=DatosPublicosSecop(
            id_contrato="CO1.PCCNTR.10147763",
            numero_proceso="MC-RS-CGAO-032-2026",
            ofertas_recibidas=4,
            proponentes=(Proponente(nombre="GRAN COMERCIALIZADORA DE SANTANDER SAS"),),
            dias_adicionados=5,
            consultado=True,
        )
    )
    resultado_ok = ServicioAnalisis(fuente_secop_abierto=secop_ok).analizar(
        documentos_muestra, fecha_analisis=date(2026, 11, 25)
    )
    assert secop_ok.consultas == [("CO1.PCCNTR.10147763", "MC-RS-CGAO-032-2026")]
    assert resultado_ok.expediente.ofertas_recibidas == 4
    assert "LG-03" in {h.regla for h in resultado_ok.hallazgos}
    assert "5 días" in resultado_ok.informe.prorroga.valor

    secop_caido = FakeFuenteSecopAbierto(falla=True)
    resultado_caido = ServicioAnalisis(fuente_secop_abierto=secop_caido).analizar(
        documentos_muestra, fecha_analisis=date(2026, 11, 25)
    )
    assert "SECOP II sin respuesta" in resultado_caido.fuentes_sin_respuesta


# --------------------------------------------------------------------------------------
# Endpoints ZIP / agregar documentos / consultar SECOP
# --------------------------------------------------------------------------------------


@pytest.fixture
def cliente_ejecucion(tmp_path, monkeypatch):
    """Cliente de la API con almacén, base y respaldos propios.

    La base y los respaldos se apuntan a ``tmp_path`` a propósito: sin eso, el servidor de
    la prueba abre ``datos/supervision.db`` y ``respaldos/`` del equipo y escribe sobre los
    contratos reales del supervisor.
    """
    anteriores = {
        clave: os.environ.get(clave)
        for clave in (
            "SUPERVISION_ALMACEN",
            "SUPERVISION_SQLITE_RUTA",
            "SUPERVISION_RESPALDOS",
            "SUPERVISION_MOTOR_BD",
            "SUPERVISION_FUENTES_HABILITADAS",
            "SUPERVISION_IA_PROVEEDOR",
            "SUPERVISION_PG_PUERTO",
        )
    }
    monkeypatch.setenv("SUPERVISION_ALMACEN", str(tmp_path / "almacen"))
    monkeypatch.setenv("SUPERVISION_SQLITE_RUTA", str(tmp_path / "datos" / "supervision.db"))
    monkeypatch.setenv("SUPERVISION_RESPALDOS", str(tmp_path / "respaldos"))
    monkeypatch.setenv("SUPERVISION_MOTOR_BD", "sqlite")
    monkeypatch.setenv("SUPERVISION_FUENTES_HABILITADAS", "")
    monkeypatch.setenv("SUPERVISION_IA_PROVEEDOR", "ninguno")
    monkeypatch.setenv("SUPERVISION_PG_PUERTO", "1")
    from app import config, main

    importlib.reload(config)
    importlib.reload(main)
    try:
        with TestClient(main.aplicacion) as cliente:
            yield cliente, main
    finally:
        for clave, valor in anteriores.items():
            if valor is None:
                os.environ.pop(clave, None)
            else:
                os.environ[clave] = valor
        importlib.reload(config)
        importlib.reload(main)


def test_api_carga_zip_agrega_documentos_y_consulta_secop(
    cliente_ejecucion, monkeypatch
) -> None:
    cliente, main = cliente_ejecucion

    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w") as zf:
        zf.writestr("ejecucion/factura.xml", XML_FACTURA_DIAN)

    carga = cliente.post(
        "/api/expedientes",
        files=[("archivos", ("paquete.zip", bufer.getvalue(), "application/zip"))],
    )
    assert carga.status_code == 200
    datos_carga = carga.json()
    assert datos_carga["documentos"][0]["tipo"] == "factura"
    exp_id = datos_carga["expediente"]

    agregado = cliente.post(
        f"/api/expedientes/{exp_id}/documentos",
        files=[("archivos", ("factura_extra.xml", XML_FACTURA_DIAN.encode("utf-8") + b"<!-- otra -->", "application/xml"))],
    )
    assert agregado.status_code == 200
    assert agregado.json()["agregados"] == 1
    assert len(agregado.json()["documentos"]) == 2

    assert (
        cliente.post(
            "/api/expedientes/no-existe/documentos",
            files=[("archivos", ("a.xml", XML_FACTURA_DIAN.encode("utf-8"), "application/xml"))],
        ).status_code
        == 404
    )
    assert (
        cliente.post(
            f"/api/expedientes/{exp_id}/documentos",
            files=[("archivos", ("ignorado.txt", b"hola", "text/plain"))],
        ).status_code
        == 400
    )

    zip_malo = io.BytesIO()
    with zipfile.ZipFile(zip_malo, "w") as zf:
        zf.writestr("../../escape.xml", "<Invoice/>")
    assert (
        cliente.post(
            "/api/expedientes",
            files=[("archivos", ("malo.zip", zip_malo.getvalue(), "application/zip"))],
        ).status_code
        == 400
    )

    assert cliente.post("/api/secop/consultar", json={}).status_code == 400
    assert (
        cliente.post("/api/secop/consultar", json={"id_contrato": "CO1.PCCNTR.1"}).status_code
        == 503
    )

    monkeypatch.setattr(
        main,
        "_fuente_secop_abierto",
        lambda: FakeFuenteSecopAbierto(
            respuesta=DatosPublicosSecop(
                id_contrato="CO1.PCCNTR.10147763",
                estado_contrato="En ejecución",
                consultado=True,
            )
        ),
    )
    consulta_ok = cliente.post(
        "/api/secop/consultar", json={"id_contrato": "CO1.PCCNTR.10147763"}
    )
    assert consulta_ok.status_code == 200
    assert consulta_ok.json()["secop"]["estado_contrato"] == "En ejecución"

    monkeypatch.setattr(
        main, "_fuente_secop_abierto", lambda: FakeFuenteSecopAbierto(falla=True)
    )
    assert (
        cliente.post(
            "/api/secop/consultar", json={"id_contrato": "CO1.PCCNTR.10147763"}
        ).status_code
        == 502
    )


# --------------------------------------------------------------------------------------
# Generación completa del Word sin campos POR DILIGENCIAR
# --------------------------------------------------------------------------------------


def test_generacion_word_completa_con_cero_por_diligenciar(tmp_path) -> None:
    if not os.path.exists(PLANTILLA_PREDETERMINADA):
        pytest.skip("Falta la plantilla Word.")

    ruta_xml = tmp_path / "factura.xml"
    ruta_xml.write_text(XML_FACTURA_DIAN, encoding="utf-8")
    doc_xml = ExtractorXml().leer(str(ruta_xml), con_tablas=True)

    clasificados = (
        _clasificado(
            TipoDocumento.ESTUDIOS_PREVIOS,
            (
                "GCCON-F-046 V.06 MC-RS-CGAO-032-2026 ($12.139.050) "
                "El término de ejecución del negocio jurídico será de treinta (30) días. "
                "El lugar de ejecución del contrato será Vélez, Santander. "
                "El contrato se pagará de la siguiente forma: El SENA pagará al contratista mediante pago único previa entrega a satisfacción.\n"
                "REQUISITOS PARA EL PAGO\n"
                "2.8.1 OBLIGACIONES GENERALES DEL CONTRATISTA\n"
                "1. Constituir la póliza de garantía única de cumplimiento exigida.\n"
                "2. Acreditar el pago de aportes al sistema de seguridad social integral.\n"
                "3. Expedir la factura electrónica a nombre del SENA.\n"
                "4. Aportar certificación bancaria vigente para el pago.\n"
                "5. Entregar los bienes objeto del contrato conforme a las especificaciones.\n"
                "2.8.3 OBLIGACIONES DE SEGURIDAD Y SALUD EN EL TRABAJO\n"
                "6. Presentar los soportes de seguridad y salud en el trabajo, EPP y afiliación ARL.\n"
                "PLAZO DE EJECUCIÓN",
            ),
            nombre="3.E.P.pdf",
        ),
        _clasificado(
            TipoDocumento.CARTA_ACEPTACION,
            (
                "GCCON-F-083 V.01 Pública x Pública Clasificada Pública Reservada "
                "Representante legal del oferente GRAN COMERCIALIZADORA DE SANTANDER SAS "
                "NIT: 901498034-6 cuyo objeto es “Contratar la compra de materiales de formación del área de deportes.” "
                "El supervisor del contrato será el instructor MIGUEL ANGEL TEJEDOR MENDOZA",
            ),
            nombre="carta.pdf",
        ),
        _clasificado(
            TipoDocumento.CONTRATO,
            ("",),
            (
                Tabla(
                    pagina=1,
                    filas=(
                        ("Número del contrato", "CO1.PCCNTR.10147763"),
                        ("Aprobador – Entidad Estatal", "17/11/2026"),
                        ("Fecha de inicio de contrato", "25/11/2026"),
                        ("Fecha de terminación del contrato", "18/12/2026"),
                        ("Cuantía del contrato", "10.318.193 COP"),
                    ),
                ),
                Tabla(
                    pagina=2,
                    filas=(
                        ("Id de la garantía", "Justificación", "Tipo de garantía", "Valor", "Emisor"),
                        ("CO1.WRT.21179912", "Cumplimiento del contrato", "Seguro", "1.031.819 COP", "Seguros mundial"),
                    ),
                ),
            ),
            nombre="contrato.pdf",
        ),
        _clasificado(
            TipoDocumento.POLIZA,
            (
                "Seguros mundial Póliza No. 45-44-101000123 Certificado: 0 "
                "Fecha de expedición: 18/11/2026 Fecha de aprobación: 20/11/2026",
            ),
            (
                Tabla(
                    pagina=1,
                    filas=(
                        ("Amparo", "Desde", "Hasta", "Valor"),
                        ("Cumplimiento del contrato", "18/11/2026", "18/06/2027", "$1.031.819"),
                    ),
                ),
            ),
            nombre="poliza.pdf",
        ),
        DocumentoClasificado(doc_xml, TipoDocumento.FACTURA),
        _clasificado(
            TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
            ("Planilla No. 8642267119 Periodo: 2026-11 Fecha de pago: 04/12/2026 Salud Pensión ARL",),
            nombre="pila.pdf",
        ),
        _clasificado(
            TipoDocumento.ANTECEDENTES,
            (
                "Contraloría Boletín de Responsables Fiscales NIT 901498034-6 15/12/2026 NO SE ENCUENTRA REPORTADO",
                "Procuraduría SIRI NIT 901498034-6 15/12/2026 NO PRESENTA INHABILIDADES",
                "Policía Nacional Antecedentes Judiciales 15/12/2026 NO TIENE ASUNTOS PENDIENTES",
                "Policía Nacional Medidas Correctivas RNMC 15/12/2026 NO REGISTRA",
            ),
            nombre="antecedentes.pdf",
        ),
        _clasificado(
            TipoDocumento.CERTIFICACION_BANCARIA,
            ("Certificado No. 881 Fecha: 18/11/2026 Cuenta bancaria activa",),
            nombre="bancaria.pdf",
        ),
        _clasificado(
            TipoDocumento.SOPORTE_SST_AMBIENTAL,
            ("Soporte No. 12 Fecha: 15/12/2026 Entrega de EPP y certificado ARL",),
            nombre="sst.pdf",
        ),
        _clasificado(
            TipoDocumento.INFORME_CONTRATISTA,
            (
                "Informe No. 01 Fecha: 15/12/2026 Desde el 25/11/2026 al 15/12/2026 "
                "Registro fotográfico, EPP, ARL, incidentes. Observaciones: Ejecución conforme al objeto.",
            ),
            nombre="informe_contratista.pdf",
        ),
        _clasificado(
            TipoDocumento.ACTA_RECIBO,
            (
                "Acta No. 01 Fecha: 15/12/2026 Desde el 25/11/2026 al 15/12/2026 "
                "Observaciones: Se recibe a satisfacción el 100 % de los bienes. Constancia",
            ),
            nombre="acta_recibo.pdf",
        ),
    )

    resultado = ServicioAnalisis().analizar(clasificados, fecha_analisis=date(2026, 12, 16))
    informe = resultado.informe
    assert informe.pendientes() == ()
    assert len(informe.avance_financiero) == 1
    assert informe.avance_financiero[0].porcentaje == Decimal("100.00")
    assert len(informe.seguridad_social) == 1
    assert all(o.actividad and o.evidencia for o in informe.obligaciones)

    destino = str(tmp_path / "informe_completo_generado.docx")
    generado = generar_informe(informe, destino)
    volcado = volcar_documento(generado.ruta)

    assert generado.campos_pendientes == ()
    assert MARCA_PENDIENTE not in volcado


def test_extrae_redam_delitos_sexuales_designacion_y_liquidacion() -> None:
    doc_redam = _clasificado(
        TipoDocumento.ANTECEDENTES,
        (
            "CERTIFICADO REDAM — REGISTRO DE DEUDORES ALIMENTARIOS MOROSOS\n"
            "C.C. 901498034 Fecha de consulta: 25/11/2026 NO SE ENCUENTRA REPORTADO",
            "POLICIA NACIONAL - CONSULTA INHABILIDADES DELITOS SEXUALES LEY 1918 DE 2018\n"
            "Documento 901498034 Fecha de expedicion: 25/11/2026 NO REGISTRA",
        ),
        nombre="redam_y_delitos.pdf",
    )
    doc_desig = _clasificado(
        TipoDocumento.DESIGNACION_SUPERVISOR,
        ("CO1.PCCNTR.10147763 Supervisor designado: MIGUEL ANGEL TEJEDOR MENDOZA",),
        nombre="GCCON-F-032_designacion.pdf",
    )
    doc_liq = _clasificado(
        TipoDocumento.ACTA_LIQUIDACION,
        ("ACTA DE LIQUIDACION BILATERAL CO1.PCCNTR.10147763 Fecha de liquidacion: 28/12/2026",),
        nombre="acta_liquidacion.pdf",
    )

    expediente, _ = construir_expediente((doc_redam, doc_desig, doc_liq))
    tipos = {a.tipo for a in expediente.antecedentes}
    assert {"redam", "delitos_sexuales"} <= tipos
    assert expediente.supervisor == "MIGUEL ANGEL TEJEDOR MENDOZA"
    assert expediente.fecha_liquidacion == date(2026, 12, 28)


def test_extrae_pila_soi_y_fechas_reales_de_consulta_en_antecedentes() -> None:
    from app.servicios.analisis import _antecedentes_para_informe

    pila_soi = _clasificado(
        TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
        (
            "Resumen General de Pago\n"
            "DATOS GENERALES DE LA LIQUIDACION\n"
            "Periodo Clave Tipo Fecha Pago Pensión Salud Pago Planilla Planilla Limite Pago Banco Dias Mora Valor\n"
            "2026-11 2026-11 886171034 9514562449 I 2026/12/04 2026/12/03 BANCOLOMBIA 0 $508,300\n"
            "LIQUIDACION DETALLADA DE APORTES PENSION SALUD CCF RIESGOS PARAFISCALES\n"
            "Total Afiliados( 1) $1,750,905 $280,200 $1,750,905 $218,900 $0 $0 $1,750,905 $9,200 $0 $0\n",
        ),
        nombre="pila_soi.pdf",
    )
    aporte = leer_planilla_seguridad_social(pila_soi)
    assert aporte is not None
    assert aporte.periodo == "2026-11"
    assert aporte.planilla == "9514562449"
    assert aporte.fecha_pago == date(2026, 12, 3)
    assert aporte.conceptos == "SALUD, PENSIÓN, ARL"

    doc_ant = _clasificado(
        TipoDocumento.ANTECEDENTES,
        (
            "Bogotá DC, 13 de noviembre del 2026\n"
            "La PROCURADURIA GENERAL DE LA NACIÓN certifica SIRI\n"
            "Cédula de ciudadanía número 1098732015: NO REGISTRA SANCIONES NI INHABILIDADES VIGENTES",
            "LA CONTRALORÍA DELEGADA PARA RESPONSABILIDAD FISCAL\n"
            "Boletín de Responsables Fiscales 'SIBOR', hoy viernes 13 de noviembre de 2026, a las 09:35:29\n"
            "NO SE ENCUENTRA REPORTADO COMO RESPONSABLE FISCAL.\nNo. Identificación 1098732015",
            "Sistema Registro Nacional de Medidas Correctivas RNMC\n"
            "Que a la fecha, 13/11/2026 09:45:04 a. m. el ciudadano con Cédula de Ciudadanía Nº. 1098732015\n"
            "NO TIENE MEDIDAS CORRECTIVAS PENDIENTES POR CUMPLIR. Ley 1801 de 2016",
            "Consulta en línea de Antecedentes Penales y Requerimientos Judiciales\n"
            "Que siendo las 09:43:40 AM horas del 13/11/2026, Cédula de Ciudadanía Nº 1098732015\n"
            "NO TIENE ASUNTOS PENDIENTES CON LAS AUTORIDADES JUDICIALES.\n"
            "En cumplimiento de la Sentencia SU-458 del 21 de junio de 2012",
            "CONSULTA EN LÍNEA DE INHABILIDADES POR DELITOS SEXUALES Ley 1918 de 2018\n"
            "Que siendo las 09:25:35 horas del 10/11/2026, cédula de ciudadanía No. 1098732015,\n"
            "NO REGISTRA INHABILIDAD.\nConsulta Antecedentes Judiciales",
        ),
        nombre="certificados.pdf",
    )
    leidos = {a.tipo: a for a in leer_antecedentes(doc_ant)}
    assert set(leidos) == {
        "disciplinario",
        "fiscal",
        "medidas_correctivas",
        "judicial",
        "delitos_sexuales",
    }
    assert leidos["disciplinario"].fecha == date(2026, 11, 13)
    assert leidos["disciplinario"].documento_consultado == "1098732015"
    assert leidos["fiscal"].fecha == date(2026, 11, 13)
    assert leidos["medidas_correctivas"].fecha == date(2026, 11, 13)
    assert leidos["medidas_correctivas"].documento_consultado == "1098732015"
    assert leidos["judicial"].fecha == date(2026, 11, 13)
    assert leidos["delitos_sexuales"].documento_consultado == "1098732015"

    exp, _ = construir_expediente((pila_soi, doc_ant))
    lineas = _antecedentes_para_informe(exp)
    assert lineas == (
        "Certificación de antecedentes fiscales — fecha de consulta: 13/11/2026 (sin novedad)",
        "Certificación de antecedentes penales — fecha de consulta: 13/11/2026 (sin novedad)",
        "Certificación de antecedentes disciplinarios — fecha de consulta: 13/11/2026 (sin novedad)",
        "Certificación de registro nacional de medidas correctivas — fecha de consulta: 13/11/2026 (sin novedad)",
    )


def test_extrae_anexos_pila_y_antecedentes_de_pdf_informe_real() -> None:
    ruta = os.path.join("doc", "INFORME_ADICION_CONTRATO_DEPORTES.pdf")
    if not os.path.exists(ruta):
        pytest.skip("Falta doc/INFORME_ADICION_CONTRATO_DEPORTES.pdf en este entorno.")
    from app.adaptadores.clasificador import clasificar
    from app.adaptadores.extractores import leer_documento
    from app.servicios.analisis import _antecedentes_para_informe

    doc = leer_documento(ruta, con_tablas=True)
    tipo, codigo = clasificar(doc)
    assert tipo is TipoDocumento.DESCONOCIDO
    assert codigo == "GCCON-F-031"

    exp, _ = construir_expediente((DocumentoClasificado(doc, tipo, codigo),))
    assert len(exp.aportes_seguridad_social) == 1
    aporte = exp.aportes_seguridad_social[0]
    assert aporte.planilla == "9514562449"
    assert aporte.periodo == "2026-11"
    assert aporte.fecha_pago == date(2026, 12, 3)
    assert aporte.conceptos == "SALUD, PENSIÓN, ARL"

    lineas = _antecedentes_para_informe(exp)
    assert all("fecha de consulta: 13/11/2026 (sin novedad)" in linea for linea in lineas)


def test_leer_poliza_extrae_anexo_y_codigo_seguridad_de_caratula_e_imagen() -> None:
    caratula = _clasificado(
        TipoDocumento.POLIZA,
        (
            "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
            "Código de Seguridad: L2rE1qZPv01TIQHuUqUnfg==\n"
            "No. PÓLIZA B-100087722 No. ANEXO 0 No. CERTIFICADO 22340752\n"
            "FECHA DE EXPEDICIÓN 19/11/2026\n"
            "Cumplimiento del contrato 18/11/2026 18/06/2027 $1.031.819\n",
        ),
        nombre="caratula.jpg",
        metadatos={"es_imagen": "true"},
    )
    resultado = leer_poliza(caratula)
    garantia = resultado["garantias_constituidas"][0]
    assert garantia.aseguradora == "COMPAÑÍA MUNDIAL DE SEGUROS"
    assert garantia.numero_poliza == "B-100087722"
    assert garantia.anexo == "0"
    assert garantia.certificado == "22340752"
    assert garantia.codigo_seguridad == "L2rE1qZPv01TIQHuUqUnfg=="
    assert garantia.fecha_expedicion == date(2026, 11, 19)
    assert garantia.amparos[0].valor == Decimal("1031819")

    imagen_parcial = _clasificado(
        TipoDocumento.POLIZA,
        (
            "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
            "POLIZA DE SEGURO DE CUMPLIMIENTO\n"
            "Código de Seguridad: L2rE1qZPv01TIQHuUqUnfg==\n",
        ),
        nombre="recorte.png",
        metadatos={"es_imagen": "true"},
    )
    parcial = leer_poliza(imagen_parcial)["garantias_constituidas"][0]
    assert parcial.codigo_seguridad == "L2rE1qZPv01TIQHuUqUnfg=="
    assert parcial.numero_poliza == ""


def test_expediente_real_extrae_poliza_fusionada_con_validacion_aritmetica() -> None:
    ruta_contrato = os.path.join("doc", "CO1_PCCNTR_10147763 (4).pdf")
    ruta_poliza = os.path.join("doc", "CUM_100087722_0 VELEZ.pdf")
    if not (os.path.exists(ruta_contrato) and os.path.exists(ruta_poliza)):
        pytest.skip("Faltan los PDF reales en doc/ para la prueba de póliza.")

    clasificados = []
    for ruta in (ruta_contrato, ruta_poliza):
        documento = leer_documento(ruta, con_tablas=True, alta_precision=True)
        tipo, codigo = clasificar(documento)
        clasificados.append(DocumentoClasificado(documento, tipo, codigo))

    expediente, extras = construir_expediente(tuple(clasificados))

    assert len(expediente.garantias_constituidas) == 1
    garantia = expediente.garantias_constituidas[0]
    assert "MUNDIAL" in garantia.aseguradora.upper()
    assert garantia.numero_poliza == "B-100087722"
    assert garantia.anexo == "0"
    assert garantia.certificado == "22340752"
    assert garantia.fecha_expedicion == date(2026, 11, 19)
    assert garantia.fecha_aprobacion is None
    assert garantia.estado_secop_contrato == "Aprobada"
    assert garantia.codigo_seguridad != ""
    assert garantia.origen_extraccion == "ocr_local"
    assert len(garantia.amparos) == 2

    cumplimiento, calidad = garantia.amparos
    assert cumplimiento.valor == Decimal("1031819.30")
    assert cumplimiento.resaltado_valor is EstadoResaltado.NINGUNO
    assert cumplimiento.desde == date(2026, 11, 18)
    assert cumplimiento.hasta == date(2027, 6, 18)

    assert calidad.valor == Decimal("2063638.60")
    assert calidad.resaltado_valor is EstadoResaltado.NINGUNO
    assert calidad.desde == date(2026, 11, 18)
    assert calidad.hasta == date(2027, 6, 18)
    assert "Cruce aritmético verificado" in garantia.nota_validacion
    assert extras.get("total_asegurado_poliza") == Decimal("3095457.90")


def test_servicio_analisis_activa_respaldo_vision_cuando_ocr_deja_por_confirmar(
    tmp_path,
) -> None:
    from PIL import Image

    ruta_img = tmp_path / "poliza_caratula.png"
    Image.new("RGB", (120, 80), color=(255, 255, 255)).save(ruta_img, format="PNG")

    @dataclass
    class FakeLectorVision:
        nombre: str = "Visión Prueba"
        disponible: bool = True
        llamadas: list[tuple[int, str]] = field(default_factory=list)

        def leer_caratula(self, imagenes_png, nombre_archivo: str = "") -> dict[str, object]:
            self.llamadas.append((len(imagenes_png), nombre_archivo))
            return {
                "aseguradora": "Compañía Mundial de Seguros S.A.",
                "numero_poliza": "B-100087722",
                "anexo": "0",
                "certificado": "22340752",
                "codigo_seguridad": "L2rE1qZPv01TIQHuUqUnfg==",
                "fecha_expedicion": "2026-11-19",
                "total_asegurado": "3095457.90",
                "amparos": [
                    {
                        "nombre": "Cumplimiento",
                        "desde": "2026-11-18",
                        "hasta": "2027-06-18",
                        "valor": "1031819.30",
                    },
                    {
                        "nombre": "Calidad de los elementos",
                        "desde": "2026-11-18",
                        "hasta": "2027-06-18",
                        "valor": "2063638.60",
                    },
                ],
            }

    doc_contrato = DocumentoClasificado(
        DocumentoLeido(
            nombre="contrato.pdf",
            paginas=(
                "CO1.PCCNTR.10147763 Valor del contrato $10.318.193\n"
                "Cumplimiento del contrato 10,00 18/11/2026 8:00:00 AM 18/06/2027 6:00:00 PM\n"
                "Calidad y correcto funcionamiento de los bienes 20,00 18/11/2026 8:00:00 AM 18/06/2027 6:00:00 PM",
            ),
            tablas=(
                Tabla(
                    pagina=1,
                    filas=(
                        ("Justificación", "Emisor", "Estado"),
                        ("Cumplimiento - Cumplimiento del contrato", "Seguros mundial", "Aprobada"),
                    ),
                ),
            ),
        ),
        TipoDocumento.CONTRATO,
    )
    doc_poliza = DocumentoClasificado(
        DocumentoLeido(
            nombre="poliza_caratula.png",
            ruta=str(ruta_img),
            paginas=("COMPAÑÍA MUNDIAL DE SEGUROS\nPOLIZA DE SEGURO DE CUMPLIMIENTO",),
            metadatos={"es_imagen": "true", "ocr_aplicado": "true"},
        ),
        TipoDocumento.POLIZA,
    )

    lector = FakeLectorVision()
    servicio = ServicioAnalisis(lector_vision=lector)
    resultado = servicio.analizar((doc_contrato, doc_poliza), fecha_analisis=date(2026, 11, 25))

    assert len(lector.llamadas) == 1
    assert lector.llamadas[0] == (1, "poliza_caratula.png")
    garantia = resultado.expediente.garantias_constituidas[0]
    assert garantia.numero_poliza == "B-100087722"
    assert garantia.amparos[1].valor == Decimal("2063638.60")
    assert garantia.amparos[1].resaltado_valor is EstadoResaltado.NINGUNO
    assert "Cruce aritmético verificado" in garantia.nota_validacion
    assert any(c.fuente == "Visión Prueba" for c in resultado.consultas)


def test_lectura_poliza_sin_ia_con_pasada2_local_y_aseguradoras_colombia(
    tmp_path, monkeypatch
) -> None:
    from PIL import Image

    from app.adaptadores import extractores
    from app.adaptadores.lector_poliza_ia import LectorPolizaVisionInactivo
    from app.puertos.extraccion import DocumentoLeido, Tabla
    from app.servicios.analisis import ServicioAnalisis
    from app.servicios.extraccion_campos import DocumentoClasificado
    from app.servicios.extraccion_ejecucion import leer_poliza_desde_texto

    # 1. Aseguradoras colombianas comunes y formato tabular sin "$" ni "|".
    g_estado, _ = leer_poliza_desde_texto(
        "SEGUROS DEL ESTADO S.A.\n"
        "PÓLIZA NRO. 14-44-101012345  CERTIFICADO NRO. 889911  ANEXO NRO. 0\n"
        "Código de Verificación: EST-998877\n"
        "Fecha de expedición: 19/11/2026\n"
        "Cumplimiento del contrato 18/11/2026 18/06/2027 1.031.819,30\n"
    )
    assert g_estado is not None
    assert "ESTADO" in g_estado.aseguradora.upper()
    assert g_estado.numero_poliza == "14-44-101012345"
    assert g_estado.certificado == "889911"
    assert g_estado.anexo == "0"
    assert g_estado.codigo_seguridad == "EST-998877"
    assert g_estado.amparos[0].valor == Decimal("1031819.30")

    g_confianza, _ = leer_poliza_desde_texto(
        "COMPAÑÍA ASEGURADORA DE FIANZAS S.A. CONFIANZA\n"
        "NÚMERO DE PÓLIZA: 05-GU012345  ENDOSO No. 1\n"
        "CUD: CONF778899\n"
        "Fecha de emisión: 19/11/2026\n"
    )
    assert g_confianza is not None
    assert g_confianza.numero_poliza == "05-GU012345"
    assert g_confianza.anexo == "1"
    assert g_confianza.codigo_seguridad == "CONF778899"

    # 2. Pasada 2 local (OpenCV + Windows OCR + QR) completa póliza incompleta con IA apagada.
    ruta_img = tmp_path / "poliza_inclinada.png"
    Image.new("RGB", (200, 120), color=(255, 255, 255)).save(ruta_img, format="PNG")

    monkeypatch.setattr(
        extractores,
        "reforzar_lectura_poliza_local",
        lambda ruta, paginas=(1, 2): {
            "variantes": [
                (
                    "opencv_clahe_windows_ocr",
                    "COMPAÑÍA MUNDIAL DE SEGUROS\n"
                    "No. PÓLIZA B-100087722 No. ANEXO 0 No. CERTIFICADO 22340752\n"
                    "Código de Seguridad: L2rE1qZPvo1TIQuuqunfg\n"
                    "Fecha de expedición: 19/11/2026\n"
                    "Cumplimiento del contrato | 18/11/2026 | 18/06/2027 | 1.031.819,30\n"
                    "Calidad y correcto funcionamiento de los bienes | 18/11/2026 | 18/06/2027 | 2.063.638,60\n"
                    "TOTAL ASEGURADO $3.095.457,90\n",
                )
            ],
            "urls_qr": ("https://mundial.example/poliza/B-100087722",),
        },
    )

    doc_contrato = DocumentoClasificado(
        DocumentoLeido(
            nombre="contrato.pdf",
            paginas=(
                "CO1.PCCNTR.10147763 Valor del contrato $10.318.193\n"
                "Cumplimiento del contrato 10,00 18/11/2026 8:00:00 AM 18/06/2027 6:00:00 PM\n"
                "Calidad y correcto funcionamiento de los bienes 20,00 18/11/2026 8:00:00 AM 18/06/2027 6:00:00 PM",
            ),
            tablas=(
                Tabla(
                    pagina=1,
                    filas=(
                        ("Justificación", "Emisor", "Estado"),
                        ("Cumplimiento - Cumplimiento del contrato", "Seguros mundial", "Aprobada"),
                    ),
                ),
            ),
        ),
        TipoDocumento.CONTRATO,
    )
    doc_poliza = DocumentoClasificado(
        DocumentoLeido(
            nombre="poliza_inclinada.png",
            ruta=str(ruta_img),
            paginas=("COMPAÑÍA MUNDIAL DE SEGUROS\nPÓLIZA B-100087722",),
            metadatos={"es_imagen": "true", "ocr_aplicado": "true"},
        ),
        TipoDocumento.POLIZA,
    )

    servicio = ServicioAnalisis(lector_vision=LectorPolizaVisionInactivo())
    resultado = servicio.analizar((doc_contrato, doc_poliza), fecha_analisis=date(2026, 11, 25))

    garantia = resultado.expediente.garantias_constituidas[0]
    assert garantia.numero_poliza == "B-100087722"
    assert garantia.certificado == "22340752"
    assert garantia.url_qr == "https://mundial.example/poliza/B-100087722"
    assert garantia.origen_extraccion == "ocr_local"
    assert garantia.amparos[1].valor == Decimal("2063638.60")
    assert garantia.amparos[1].resaltado_valor is EstadoResaltado.NINGUNO


def test_leer_poliza_respalda_vigencia_general_y_expediente_real_con_pasada2() -> None:
    from app.adaptadores.lector_poliza_ia import LectorPolizaVisionInactivo
    from app.servicios.extraccion_ejecucion import leer_poliza_desde_texto
    from app.servicios.ingesta import clasificar_documentos

    g_respaldo, _ = leer_poliza_desde_texto(
        "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
        "No. PÓLIZA B-100087722 No. ANEXO 0 No. CERTIFICADO 22340752\n"
        "FECHA DE EXPEDICIÓN 19/11/2026\n"
        "VIGENCIA DESDE | VIGENCIA HASTA\n"
        "00:00 Horas Del | 18/11/2026 | 24:00 Horas Del | 18/06/2027\n"
        "TOMADOR GRAN COMERCIALIZADORA\n"
        "CUMPLIMTENTO | 18/11/2626 | 18/06/2027 | 1.031.819,30\n"
        "CALIDADDELOSELEMENTOS | 18/11/2e26 | 18/e6/2027 | 2.063.638,60\n"
    )
    assert g_respaldo is not None
    assert len(g_respaldo.amparos) == 2
    assert g_respaldo.amparos[0].desde == date(2026, 11, 18)
    assert g_respaldo.amparos[0].hasta == date(2027, 6, 18)
    assert g_respaldo.amparos[1].desde == date(2026, 11, 18)
    assert g_respaldo.amparos[1].hasta == date(2027, 6, 18)

    ruta_contrato = os.path.join("doc", "CO1_PCCNTR_10147763 (4).pdf")
    ruta_poliza = os.path.join("doc", "CUM_100087722_0 VELEZ.pdf")
    if not (os.path.exists(ruta_contrato) and os.path.exists(ruta_poliza)):
        pytest.skip("Faltan los PDF reales en doc/ para la prueba integral de póliza.")

    clasificados = clasificar_documentos((ruta_contrato, ruta_poliza))
    resultado = ServicioAnalisis(lector_vision=LectorPolizaVisionInactivo()).analizar(
        clasificados, fecha_analisis=date(2026, 11, 25)
    )
    garantia = resultado.informe.garantias[0]
    assert "MUNDIAL" in garantia.aseguradora.upper()
    assert garantia.numero_poliza == "B-100087722"
    assert garantia.anexo == "0"
    assert garantia.certificado == "22340752"
    assert garantia.codigo_seguridad == "L2rE1qZPvO1TIQHuUqUnfg="
    assert garantia.id_garantia_secop == "CO1.WRT.21179912"
    assert garantia.fecha_entrega_secop == date(2026, 11, 20)
    assert garantia.fecha_expedicion == date(2026, 11, 19)
    assert garantia.amparos[0].desde == date(2026, 11, 18)
    assert garantia.amparos[0].hasta == date(2027, 6, 18)
    assert garantia.amparos[0].valor == Decimal("1031819.30")
    assert garantia.amparos[1].valor == Decimal("2063638.60")


def test_leer_poliza_tolera_palabras_pegadas_de_rapidocr_en_anexo_1() -> None:
    from app.servicios.extraccion_ejecucion import leer_poliza_desde_texto

    garantia, total = leer_poliza_desde_texto(
        "COMPANIAMUNDIALDESEGUROSS.A.\n"
        "No.POLIZAB-100087722 | No.ANEXO | No.CERTIFICADO | 22345522\n"
        "TIPODEDOCUMENTO | FECHA DEEXPEDICION 16/12/2026 | SUC.EXPEDIDORA\n"
        "CUMPLIMIENTO | 00:00 Horas Del 18/11/2026 | 24:00 Horas Del 18/06/2027 | 1.547.710,00\n"
        "CALIDAD DE LOS ELEMENTOS | 00:00 Horas Del 18/11/2026 | 24:00 Horas Del 18/06/2027 | 3.095.420,00\n"
        "TOTAL ASEGURADO $ 4.643.130,00\n"
        "QuelagarantiadeCumplimientocontenidaenlapolizaB-100087722yendoso,1cuyoafianzadoes:GRAN\n"
    )
    assert garantia is not None
    assert garantia.numero_poliza == "B-100087722"
    assert garantia.anexo == "1"
    assert garantia.certificado == "22345522"
    assert garantia.fecha_expedicion == date(2026, 12, 16)
    assert garantia.amparos[0].valor == Decimal("1547710.00")
    assert garantia.amparos[1].valor == Decimal("3095420.00")
    assert total == Decimal("4643130.00")


def test_clasificar_documentos_reintenta_alta_precision_en_pdf_escaneado_desconocido(
    tmp_path, monkeypatch
) -> None:
    from app.servicios import ingesta

    ruta_pdf = tmp_path / "adjunto_generico.pdf"
    ruta_pdf.write_bytes(b"%PDF-1.4")

    llamadas: list[bool] = []

    def leer_falso(ruta: str, con_tablas: bool = True, alta_precision: bool = False):
        llamadas.append(alta_precision)
        if not alta_precision:
            return DocumentoLeido(
                nombre="adjunto_generico.pdf",
                ruta=ruta,
                paginas=("texto corrompido sin marcas",),
                metadatos={"paginas_en_imagen": "1"},
            )
        return DocumentoLeido(
            nombre="adjunto_generico.pdf",
            ruta=ruta,
            paginas=(
                "COMPAÑÍA MUNDIAL DE SEGUROS\n"
                "GARANTIA UNICA DE CUMPLIMIENTO\n"
                "POLIZA DE SEGURO DE CUMPLIMIENTO\n"
                "ASEGURADORA TOMADOR AMPARO VIGENCIA\n",
            ),
            metadatos={"paginas_en_imagen": "1", "ocr_aplicado": "true"},
        )

    monkeypatch.setattr(ingesta, "leer_documento", leer_falso)
    clasificados = ingesta.clasificar_documentos((str(ruta_pdf),))
    assert llamadas == [False, True]
    assert clasificados[0].tipo is TipoDocumento.POLIZA


def test_extraccion_subtotal_iva_factura_certificacion_bancaria_y_rut() -> None:
    from decimal import Decimal
    from app.adaptadores.clasificador import clasificar
    from app.servicios.extraccion_campos import DocumentoClasificado
    from app.servicios.extraccion_ejecucion import leer_certificacion_bancaria, leer_factura

    xml = """<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
        xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
        xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
        <cbc:ID>FE-901</cbc:ID>
        <cbc:IssueDate>2026-07-10</cbc:IssueDate>
        <cbc:UUID>abc123def456</cbc:UUID>
        <cac:TaxTotal><cbc:TaxAmount>190000.00</cbc:TaxAmount></cac:TaxTotal>
        <cac:LegalMonetaryTotal>
            <cbc:LineExtensionAmount>1000000.00</cbc:LineExtensionAmount>
            <cbc:PayableAmount>1190000.00</cbc:PayableAmount>
        </cac:LegalMonetaryTotal>
    </Invoice>"""
    doc_xml = DocumentoLeido(nombre="factura_fe901.xml", ruta="factura_fe901.xml", paginas=(xml,))
    tipo_xml, codigo_xml = clasificar(doc_xml)
    factura = leer_factura(DocumentoClasificado(documento=doc_xml, tipo=tipo_xml, codigo_formato=codigo_xml))
    assert factura is not None
    assert factura.subtotal == Decimal("1000000.00")
    assert factura.iva == Decimal("190000.00")
    assert factura.valor == Decimal("1190000.00")

    doc_banco = DocumentoLeido(
        nombre="certificacion_bancaria.pdf",
        ruta="certificacion_bancaria.pdf",
        paginas=(
            "BANCOLOMBIA S.A.\nCERTIFICACIÓN BANCARIA\n"
            "Fecha: 2026-07-05\n"
            "Tipo de cuenta: Cuenta de ahorros\n"
            "Número de cuenta: 345-678901-23\n",
        ),
    )
    tipo_b, codigo_b = clasificar(doc_banco)
    soporte_banco = leer_certificacion_bancaria(
        DocumentoClasificado(documento=doc_banco, tipo=tipo_b, codigo_formato=codigo_b)
    )
    assert soporte_banco is not None
    assert soporte_banco.banco == "Bancolombia"
    assert soporte_banco.tipo_cuenta == "ahorros"
    assert soporte_banco.numero_cuenta == "345-678901-23"

    doc_rut = DocumentoLeido(
        nombre="RUT_proveedor.pdf",
        ruta="RUT_proveedor.pdf",
        paginas=("REGISTRO UNICO TRIBUTARIO\nFORMULARIO 001\nDIAN\n",),
    )
    tipo_rut, _ = clasificar(doc_rut)
    assert tipo_rut is TipoDocumento.RUT
