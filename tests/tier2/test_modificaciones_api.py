"""Tier 2 — flujo completo de modificaciones contractuales en API y generación Word."""

from __future__ import annotations

import importlib
import os
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.adaptadores.volcado_docx import volcar_documento

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CARPETA_MUESTRA = os.path.join(RAIZ, "doc")
# Reporte del SIIF posterior a la adición. Estas pruebas la tramitan, así que parten del
# expediente anterior: con él, el valor adicionado ya estaría comprometido.
RP_YA_ADICIONADO = "COMPROMISO_389026_1_.pdf"

pytestmark = pytest.mark.tier2


SOLICITUD_1_REAL = """ITEM,DESCRIPCION DEL ELEMENTO,UNIDAD DE,Cantidad,Valor Unitario,subtotal,
,,MEDIDA,,,,
3,"Jabalinas de atletismo para entrenamiento y aprendizaje, fabricadas en materiales ligeros como PVC o fibra de vidrio, con recubrimiento antideslizante en el mango y punta segura.",UND,1,304130,,304130
,"Diseñadas para iniciación de estudiantes en técnica de lanzamiento, con peso y longitud reducidos respecto a la jabalina reglamentaria: masculina 400–500 g y 1,80–2,00 mAptas para entrenamientos seguros, fáciles de transportar y almacenar, e incluyen garantía mínima de doce (12) meses.",,,,,
6,"Balón de voleibol profesional tamaño oficial.",UND,5,187000,,935000
7,"Balón de futbol sala diseñado para práctica y competencia de fútbol sala en escenarios cubiertos.",UND,2,197625,,395250
21,"Peto deportivo sin mangas, masculino, elaborado en tela Yepes.",unidad,9,22525,,202725
Total,,,,,,1837105
"""

SOLICITUD_2_REAL = """ITEM,DESCRIPCIÓN,,,,,UNIDAD DE MEDIDA,CANTIDAD ,Valor unitario,Sub total
6,"Balón de voleibol profesional tamaño oficial.",,,,,UND,4,187000,748000
8,"BALÓN DE FUTBOL SALA Thermotech.",,,,, UND,2,212500,425000
9,"Colchoneta Semi-Profesional.",,,,, UND,3,91375,274125
14,"Juego de Mesa Rummi.",,,,,Unidad,2,99875,199750
15,"Juego de Cartas Uno.",,,,,Unidad,5,9988,49940
16,"Rodilleras para Voleibol.",,,,,Unidad,7,58650,410550
18,"Camisa Tipo Polo.",,,,,unidad,17,34850,592450
19,"Uniforme deportivo para equipo de futbol masculino.",,,,,unidad,10,63325,633250
20,"Uniforme para arquero futbol masculino.",,,,,unidad,1,71825,71825
21,"Peto deportivo sin mangas, masculino.",,,,,unidad,10,22525,225250
22,"Peto deportivo sin mangas, femenino.",,,,,unidad,10,22525,225250
23,"Uniforme deportivo para equipo de voleibol femenino.",,,,,unidad,7,63325,443275
24,"Uniforme deportivo para equipo de voleibol Masculino.",,,,,unidad,7,63325,443275
25,"MALLA ALGODÓN PROFESIONAL TENIS DE MESA - 9819D.",,,,,unidad,2,42500,85000
,,,,,,,,Total,4826940
"""


@pytest.fixture(scope="module")
def cliente(tmp_path_factory):
    almacen = tmp_path_factory.mktemp("almacen_mod")
    datos = tmp_path_factory.mktemp("datos_mod")
    respaldos = tmp_path_factory.mktemp("respaldos_mod")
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
    os.environ["SUPERVISION_ALMACEN"] = str(almacen)
    os.environ["SUPERVISION_SQLITE_RUTA"] = str(datos / "supervision.db")
    os.environ["SUPERVISION_RESPALDOS"] = str(respaldos)
    os.environ["SUPERVISION_MOTOR_BD"] = "sqlite"
    os.environ["SUPERVISION_FUENTES_HABILITADAS"] = ""
    os.environ["SUPERVISION_IA_PROVEEDOR"] = "ninguno"
    os.environ["SUPERVISION_PG_PUERTO"] = "1"

    from app import config, main

    importlib.reload(config)
    importlib.reload(main)
    with TestClient(main.aplicacion) as test_client:
        yield test_client

    for clave, valor in anteriores.items():
        if valor is None:
            os.environ.pop(clave, None)
        else:
            os.environ[clave] = valor
    importlib.reload(config)
    importlib.reload(main)


def _ejemplo_analizado_aparte(cliente, rp_ya_adicionado: bool = False) -> dict:
    """Analiza el ejemplo en un contrato propio de la prueba.

    La aplicación reutiliza el contrato del mismo proceso, y aquí las pruebas comparten la base:
    sin ocultar los anteriores, una vería la modificación que dejó otra.
    """
    from app import main

    with pytest.MonkeyPatch.context() as parche:
        parche.setattr(main, "_contratos_que_pueden_recibir", lambda _propietario: [])
        carga = cliente.post("/api/expedientes/ejemplo").json()
        for ruta in main.expedientes.archivos(carga["expediente"]):
            if os.path.basename(ruta) == RP_YA_ADICIONADO and not rp_ya_adicionado:
                os.remove(ruta)
        analisis = cliente.post(f"/api/expedientes/{carga['expediente']}/analizar", json={})
    assert analisis.status_code == 200, analisis.text
    return analisis.json()


def test_flujo_completo_modificacion_ejemplo_real_y_word(cliente, tmp_path) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")

    cat = cliente.get("/api/catalogo").json()
    assert len(cat["modificaciones"]) == 6
    assert len(cat["reglas"]) == 52

    analisis = _ejemplo_analizado_aparte(cliente)
    clave = analisis["analisis"]
    semaforo_inicial = analisis["cobertura"]["plan_accion"]["semaforo_juridico"]
    assert len(semaforo_inicial) == 5

    # Verificar extracción de precios unitarios de oferta adjudicada y fuentes de CDP 8526
    assert analisis["expediente"]["cdp"]["afectaciones"]
    assert analisis["expediente"]["items"][2]["precio_unitario_adjudicado"] == "304130"

    # Parsear y consolidar ambas solicitudes reales
    res_parseo = cliente.post(
        "/api/modificaciones/parsear",
        json={
            "analisis_id": clave,
            "tipo": "adicion_valor",
            "solicitudes": [
                {"origen": "Bienestar al Aprendiz (Solicitud 1)", "texto": SOLICITUD_1_REAL},
                {"origen": "Formación Titulada (Solicitud 2)", "texto": SOLICITUD_2_REAL},
            ],
        },
    )
    assert res_parseo.status_code == 200
    parseo = res_parseo.json()
    diag = parseo["diagnostico"]
    assert Decimal(diag["valor_modificacion"]) == Decimal("6664045")
    assert diag["cumple_tope_50"] is False
    assert Decimal(diag["tope_50_valor"]) == Decimal("5159096.50")
    assert Decimal(diag["exceso_tope_50"]) == Decimal("1504948.50")
    assert diag["items_repetidos"] == [6, 21]
    assert Decimal(diag["saldo_cdp_total"]) == Decimal("6681807")
    assert diag["cumple_cdp"] is True

    # Sugerencia automática de ajuste al tope del 50 %
    detalle = {
        "activa": True,
        "tipo": "adicion_valor",
        "estado_tramite": "solicitud_previa",
        "area_solicitante": "Bienestar al Aprendiz y Coordinación Académica (Formación Titulada)",
        "necesidad_tecnica": "Ampliar dotación de implementos y uniformes deportivos para fichas y bienestar.",
        "fuente_presupuestal": "CDP 8526",
        "items": parseo["items"],
    }
    res_sug = cliente.post(f"/api/analisis/{clave}/modificacion/sugerir-tope", json={"detalle": detalle})
    assert res_sug.status_code == 200
    assert Decimal(res_sug.json()["valor_ajustado"]) <= Decimal("5159096.50")

    # Aplicar la modificación completa al informe en modo solicitud_previa + sin_ejecucion
    res_ap = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={
            "detalle": detalle,
            "modo_obligaciones": "sin_ejecucion",
            "fecha_corte": "2026-11-28",
        },
    )
    assert res_ap.status_code == 200
    datos_ap = res_ap.json()
    assert datos_ap["informe"]["adicion"]["valor"] == "N/A"
    assert datos_ap["informe"]["valor_actual"]["valor"] == "$10.318.193"
    assert "no autoriza la suscripción del otrosí" in datos_ap["informe"]["certificacion"]
    assert "autorizo la adición al contrato" not in datos_ap["informe"]["certificacion"]
    assert "FI-07" in {h["regla"] for h in datos_ap["hallazgos"]}
    assert any(c["campo"] == "TOPE 50 % (LEY 80 ART. 40)" for c in datos_ap["cambios"])

    # Descargar el Word generado y verificar la tabla de 4 columnas y textos exactos
    res_docx = cliente.post(f"/api/analisis/{clave}/informe.docx")
    assert res_docx.status_code == 200
    ruta_docx = tmp_path / "modificacion.docx"
    ruta_docx.write_bytes(res_docx.content)
    volcado = volcar_documento(str(ruta_docx))
    assert "ITEM | DESCRIPCIÓN DEL ELEMENTO | UNIDAD DE MEDIDA | CANT." in volcado
    assert "(17x4)" in volcado  # 1 encabezado + 16 ítems consolidados
    assert "Seis Millones Seiscientos Sesenta y Cuatro Mil Cuarenta y Cinco Pesos ($6.664.045.oo)" in volcado
    assert "Resolución 1-01399 de 2021" in volcado
    assert "no autoriza la suscripción del otrosí" in volcado
    assert "autorizo la adición al contrato" not in volcado
    assert "Esta actividad no se ha ejecutado" in volcado
    assert "ADVERTENCIA CRÍTICA DE CONTROL LEGAL" in volcado


def test_extraer_excel_exportar_y_aplicar_solo_con_materiales(cliente, tmp_path) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")

    import io
    from openpyxl import Workbook, load_workbook

    analisis = _ejemplo_analizado_aparte(cliente)
    clave = analisis["analisis"]

    # Construir un libro Excel real multi-hoja con membrete, celdas combinadas y valores faltantes
    libro = Workbook()
    h1 = libro.active
    h1.title = "Bienestar"
    h1.append(["SOLICITUD DE MATERIALES BIENESTAR", "", "", "", ""])
    h1.merge_cells("A1:E1")
    h1.append(["ITEM", "DESCRIPCIÓN DEL ELEMENTO", "UNIDAD", "CANTIDAD", "VALOR UNITARIO"])
    h1.append([3, "Jabalinas de atletismo", "UND", 1, 304130])
    h1.append([6, "Balón de voleibol profesional tamaño oficial.", "UND", 2, None])

    h2 = libro.create_sheet("Formación")
    h2.append(["No.", "Material", "U.M.", "Cant.", "Precio Unitario"])
    h2.append([6, "Balón de voleibol profesional tamaño oficial.", "UND", 3, 187000])
    h2.append([7, "Balón de futbol sala", "UND", 2, 197625])

    buf = io.BytesIO()
    libro.save(buf)
    buf.seek(0)

    res_excel = cliente.post(
        "/api/modificaciones/extraer-excel",
        data={"analisis_id": clave, "tipo": "adicion_valor"},
        files=[
            (
                "archivos",
                (
                    "solicitud_areas.xlsx",
                    buf.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            )
        ],
    )
    assert res_excel.status_code == 200
    datos_excel = res_excel.json()
    assert len(datos_excel["hojas_procesadas"]) == 2
    assert datos_excel["archivos_procesados"] == [
        {
            "nombre": "solicitud_areas.xlsx",
            "hojas": [
                {"nombre": "solicitud_areas — Bienestar", "materiales": 2},
                {"nombre": "solicitud_areas — Formación", "materiales": 2},
            ],
            "materiales": 4,
            "advertencias": [],
        }
    ]
    por_num = {item["numero"]: item for item in datos_excel["items"]}
    assert Decimal(por_num[6]["cantidad_modificada"]) == Decimal("5")
    assert Decimal(por_num[6]["valor_unitario"]) == Decimal("187000")
    assert Decimal(datos_excel["diagnostico"]["valor_modificacion"]) == Decimal("1634380")
    assert datos_excel["diagnostico"]["cumple_tope_50"] is True

    # Exportar la tabla consolidada a Excel
    res_exp = cliente.post(
        "/api/modificaciones/exportar-excel",
        json={"items": datos_excel["items"]},
    )
    assert res_exp.status_code == 200
    libro_exp = load_workbook(io.BytesIO(res_exp.content))
    hoja_exp = libro_exp.active
    assert hoja_exp.cell(row=1, column=1).value == "ITEM"
    assert hoja_exp.cell(row=hoja_exp.max_row, column=2).value == "TOTAL"

    # Aplicar enviando ÚNICAMENTE los materiales (sin área ni necesidad ni fuente)
    res_ap = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={
            "detalle": {
                "activa": True,
                "tipo": "adicion_valor",
                "items": datos_excel["items"],
            },
            "fecha_corte": "2026-11-29",
        },
    )
    assert res_ap.status_code == 200
    datos_ap = res_ap.json()
    detalle_guardado = datos_ap["informe"]["detalle_modificacion"]
    assert "Bienestar" in detalle_guardado["area_solicitante"]
    assert "Formación" in detalle_guardado["area_solicitante"]
    assert detalle_guardado["fuente_presupuestal"] == "CDP 8526"
    assert "1.634.380" in datos_ap["informe"]["justificacion_modificacion"]

    res_docx = cliente.post(f"/api/analisis/{clave}/informe.docx")
    assert res_docx.status_code == 200
    ruta_docx = tmp_path / "modificacion_minima.docx"
    ruta_docx.write_bytes(res_docx.content)
    volcado = volcar_documento(str(ruta_docx))
    assert "ITEM | DESCRIPCIÓN DEL ELEMENTO | UNIDAD DE MEDIDA | CANT." in volcado
    assert "Un Millón Seiscientos Treinta y Cuatro Mil Trescientos Ochenta Pesos ($1.634.380.oo)" in volcado


def test_extraer_tres_excel_muestra_resultado_y_error_por_archivo(cliente) -> None:
    import io
    from openpyxl import Workbook

    def libro(nombre_hoja: str, numero: int, cantidad: int, valor: int) -> tuple[str, bytes, str]:
        archivo = Workbook()
        hoja = archivo.active
        hoja.title = nombre_hoja
        hoja.append(["ITEM", "DESCRIPCIÓN", "UNIDAD", "CANTIDAD", "VALOR UNITARIO"])
        hoja.append([numero, f"Elemento {numero}", "UND", cantidad, valor])
        buffer = io.BytesIO()
        archivo.save(buffer)
        return (
            f"solicitud_{numero}.xlsx",
            buffer.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    archivos = [
        libro("Área A", 3, 1, 100),
        libro("Área B", 3, 2, 100),
        libro("Área C", 7, 1, 250),
        ("soporte.pdf", b"no es Excel", "application/pdf"),
        ("vacio.xlsx", b"", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ]

    respuesta = cliente.post(
        "/api/modificaciones/extraer-excel",
        data={"tipo": "adicion_valor"},
        files=[("archivos", archivo) for archivo in archivos],
    )

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert [archivo["nombre"] for archivo in datos["archivos_procesados"]] == [
        "solicitud_3.xlsx",
        "solicitud_3.xlsx",
        "solicitud_7.xlsx",
        "soporte.pdf",
        "vacio.xlsx",
    ]
    assert [archivo["materiales"] for archivo in datos["archivos_procesados"]] == [1, 1, 1, 0, 0]
    assert datos["archivos_procesados"][0]["hojas"] == [
        {"nombre": "solicitud_3 — Área A", "materiales": 1}
    ]
    assert "soporte.pdf: formato no admitido" in " ".join(
        datos["archivos_procesados"][3]["advertencias"]
    )
    assert "vacio.xlsx: el archivo está vacío" in " ".join(
        datos["archivos_procesados"][4]["advertencias"]
    )
    assert Decimal(datos["diagnostico"]["valor_modificacion"]) == Decimal("550")


# --------------------------------------------------------------------------------------
# Memoria verificable de la Sección 7
# --------------------------------------------------------------------------------------

XML_FACTURA_SOBRE_EL_VALOR = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>FE-9001</cbc:ID>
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
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount>99000000.00</cbc:LineExtensionAmount>
    <cbc:PayableAmount>99000000.00</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
</Invoice>
"""

DETALLE_UN_ITEM = {
    "activa": True,
    "tipo": "adicion_valor",
    "estado_tramite": "solicitud_previa",
    "area_solicitante": "Bienestar al Aprendiz",
    "necesidad_tecnica": "Completar la dotación de implementos deportivos del semestre.",
    "fuente_presupuestal": "CDP 8526",
    "items": [
        {
            "numero": 6,
            "descripcion": "Balón de voleibol profesional tamaño oficial.",
            "unidad": "UND",
            "cantidad_modificada": "5",
            "valor_unitario": "187000",
            "origen_solicitud": "Bienestar al Aprendiz (5)",
        }
    ],
}


@pytest.fixture(scope="module")
def contrato_con_modificacion(cliente):
    """Contrato de muestra con una adición ya cargada y aplicada a su informe."""
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    analisis = _ejemplo_analizado_aparte(cliente)
    clave = analisis["analisis"]

    parseo = cliente.post(
        "/api/modificaciones/parsear",
        json={
            "analisis_id": clave,
            "tipo": "adicion_valor",
            "solicitudes": [
                {"origen": "Bienestar al Aprendiz", "texto": SOLICITUD_1_REAL}
            ],
        },
    ).json()
    assert parseo["bitacora"]["asientos"], "la carga de materiales debe dejar asiento"

    aplicado = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={"detalle": DETALLE_UN_ITEM, "fecha_corte": "2026-11-28"},
    )
    assert aplicado.status_code == 200
    return clave, aplicado.json()


def _pagos_y_entrega(cliente, clave: str) -> tuple:
    pagos = cliente.get(f"/api/analisis/{clave}/pagos").json()["tramites"]
    entrega = cliente.get(f"/api/analisis/{clave}/entrega").json()
    return [p["tramite"] for p in pagos], entrega["verificacion"]


def _registrar_pago_y_entrega(cliente, clave: str) -> tuple:
    assert cliente.post(f"/api/analisis/{clave}/pagos", json={}).status_code == 200
    previo = _pagos_y_entrega(cliente, clave)
    assert previo[0], "el contrato debe tener al menos un pago antes de volver a analizarlo"
    return previo


def test_la_carga_de_materiales_guarda_su_archivo_con_huella_y_advertencias(
    cliente, contrato_con_modificacion
) -> None:
    clave, _ = contrato_con_modificacion
    bitacora = cliente.get(f"/api/analisis/{clave}/modificacion/bitacora").json()

    acciones = [a["accion"] for a in bitacora["bitacora"]["asientos"]]
    assert "items_cargados" in acciones
    assert "modificacion_aplicada" in acciones

    fuentes = bitacora["bitacora"]["fuentes"]
    assert fuentes, "el texto pegado también debe quedar guardado"
    primera = fuentes[0]
    assert primera["tipo"] == "solicitud"
    assert len(primera["sha256"]) == 64
    assert primera["items_aportados"] > 0
    assert primera["ruta_relativa"].startswith("modificacion")

    codigos = {a["codigo"] for a in bitacora["advertencias"]}
    assert "GARANTIA-AMPLIAR" in codigos
    assert bitacora["integridad"]["problemas"] == []
    assert "está íntegra" in bitacora["integridad"]["resumen"]


def test_la_seccion_siete_sobrevive_a_la_carga_de_una_factura(
    cliente, contrato_con_modificacion, tmp_path
) -> None:
    clave, aplicado = contrato_con_modificacion
    items_antes = len(aplicado["informe"]["detalle_modificacion"]["items"])
    assert items_antes == 1
    previo = _registrar_pago_y_entrega(cliente, clave)

    ruta_factura = tmp_path / "Factura electronica FE-9001.xml"
    ruta_factura.write_text(XML_FACTURA_SOBRE_EL_VALOR, encoding="utf-8")
    with open(ruta_factura, "rb") as archivo:
        respuesta = cliente.post(
            f"/api/analisis/{clave}/documentos?reanalizar=true",
            files={"archivos": ("Factura electronica FE-9001.xml", archivo, "text/xml")},
        )
    assert respuesta.status_code == 200
    datos = respuesta.json()

    detalle = datos["informe"]["detalle_modificacion"]
    assert detalle["activa"] is True
    assert len(detalle["items"]) == items_antes
    assert detalle["area_solicitante"] == "Bienestar al Aprendiz"
    assert "ITEM" not in datos["informe"]["justificacion_modificacion"]
    assert "Balón de voleibol" in datos["informe"]["justificacion_modificacion"]

    asientos = datos["bitacora"]["asientos"]
    assert asientos[-1]["accion"] == "documento_agregado"
    assert any(
        f["nombre"].startswith("Factura electronica")
        for f in asientos[-1]["fuentes"]
    )
    assert datos["integridad"]["problemas"] == []

    # Al reabrir el contrato guardado sigue estando todo.
    guardado = cliente.get(f"/api/analisis/{clave}").json()
    assert guardado["informe"]["detalle_modificacion"]["activa"] is True
    assert len(guardado["informe"]["detalle_modificacion"]["items"]) == items_antes
    assert _pagos_y_entrega(cliente, clave) == previo
    assert guardado["bitacora"]["asientos"][-1]["accion"] == "documento_agregado"


def test_la_factura_sobre_el_valor_vigente_cambia_la_certificacion_y_el_word(
    cliente, contrato_con_modificacion, tmp_path
) -> None:
    clave, _ = contrato_con_modificacion
    ruta_factura = tmp_path / "Factura FE-9001 soporte.xml"
    ruta_factura.write_text(XML_FACTURA_SOBRE_EL_VALOR, encoding="utf-8")
    with open(ruta_factura, "rb") as archivo:
        respuesta = cliente.post(
            f"/api/analisis/{clave}/modificacion/soportes",
            files={"archivos": ("Factura FE-9001 soporte.xml", archivo, "text/xml")},
        )
    assert respuesta.status_code == 200
    datos = respuesta.json()

    assert any(f["numero"] == "FE-9001" for f in datos["facturas"])
    assert datos["bitacora"]["asientos"][-1]["accion"] == "soporte_agregado"
    assert any(
        f["tipo"] == "factura" for f in datos["bitacora"]["asientos"][-1]["fuentes"]
    )
    codigos = {a["codigo"] for a in datos["advertencias"]}
    assert "FACTURA-EXCEDE-VALOR" in codigos

    # Volver a aplicar lleva la advertencia al informe y a la certificación.
    aplicado = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={"detalle": DETALLE_UN_ITEM, "fecha_corte": "2026-11-28"},
    ).json()
    assert "no autoriza la suscripción del otrosí" in aplicado["informe"]["certificacion"]
    assert "advertencias sin resolver" in aplicado["informe"]["certificacion"]

    res_docx = cliente.post(f"/api/analisis/{clave}/informe.docx")
    assert res_docx.status_code == 200
    ruta_docx = tmp_path / "con_advertencias.docx"
    ruta_docx.write_bytes(res_docx.content)
    volcado = volcar_documento(str(ruta_docx))
    assert "ADVERTENCIA CRÍTICA DE CONTROL LEGAL" in volcado
    assert "supera el valor vigente del contrato" in volcado


def test_la_constancia_del_supervisor_sobrevive_y_vuelve_a_autorizar(
    cliente, contrato_con_modificacion, tmp_path
) -> None:
    clave, _ = contrato_con_modificacion
    nota = "La diferencia corresponde a una factura de otro contrato, ya devuelta."
    marcado = cliente.post(
        f"/api/analisis/{clave}/modificacion/advertencias/FACTURA-EXCEDE-VALOR",
        json={"estado": "aceptada", "nota": nota},
    )
    assert marcado.status_code == 200
    datos = marcado.json()
    marcada = next(
        a for a in datos["advertencias"] if a["codigo"] == "FACTURA-EXCEDE-VALOR"
    )
    assert marcada["estado"] == "aceptada"
    assert marcada["nota_supervisor"] == nota
    assert datos["bitacora"]["asientos"][-1]["accion"] == "advertencia_resuelta"
    assert datos["integridad"]["problemas"] == []

    # Una derivación nueva no borra lo que el supervisor dejó escrito.
    aplicado = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={"detalle": DETALLE_UN_ITEM, "fecha_corte": "2026-11-28"},
    ).json()
    conservada = next(
        a for a in aplicado["advertencias"] if a["codigo"] == "FACTURA-EXCEDE-VALOR"
    )
    assert conservada["estado"] == "aceptada"
    assert conservada["nota_supervisor"] == nota
    assert "autorizo la adición al contrato" in aplicado["informe"]["certificacion"]
    assert "Se deja constancia motivada sobre" in aplicado["informe"]["certificacion"]

    res_docx = cliente.post(f"/api/analisis/{clave}/informe.docx")
    ruta_docx = tmp_path / "con_constancia.docx"
    ruta_docx.write_bytes(res_docx.content)
    volcado = volcar_documento(str(ruta_docx))
    assert "CONSTANCIA DEL SUPERVISOR" in volcado
    assert "ya devuelta" in volcado


def test_el_anexo_imprime_la_bitacora_con_sus_huellas(
    cliente, contrato_con_modificacion, tmp_path
) -> None:
    clave, _ = contrato_con_modificacion
    bitacora = cliente.get(f"/api/analisis/{clave}/modificacion/bitacora").json()
    primera_huella = bitacora["bitacora"]["asientos"][0]["huella"]

    res_anexo = cliente.post(f"/api/analisis/{clave}/analisis.docx")
    assert res_anexo.status_code == 200
    ruta = tmp_path / "anexo_bitacora.docx"
    ruta.write_bytes(res_anexo.content)
    volcado = volcar_documento(str(ruta))
    assert "Bitácora de la modificación contractual" in volcado
    assert "Advertencias registradas" in volcado
    assert "Archivos que sustentan la modificación" in volcado
    assert primera_huella in volcado
    assert "está íntegra" in volcado


def test_aplicar_la_modificacion_devuelve_el_correo_y_los_pasos_del_tramite(
    contrato_con_modificacion,
) -> None:
    _, aplicado = contrato_con_modificacion
    tramite = aplicado["tramite"]

    assert tramite["correo"]["destinatario"].startswith("Subdirección del Centro")
    assert "adición en valor y mayores cantidades" in tramite["correo"]["asunto"]
    assert "CDP 8526" in " ".join(tramite["correo"]["parrafos"])
    assert "Para:" in tramite["correo"]["texto_plano"]
    responsables = {paso["responsable"] for paso in tramite["pasos"]}
    assert responsables == {"contratista", "supervisor", "subdireccion"}
    assert any(
        "tres días hábiles" in paso["oportunidad"] for paso in tramite["pasos"]
    )


def test_el_tramite_se_puede_consultar_sin_tocar_el_informe(
    cliente, contrato_con_modificacion
) -> None:
    clave, aplicado = contrato_con_modificacion
    antes = cliente.get(f"/api/analisis/{clave}").json()["informe"]

    respuesta = cliente.post(
        f"/api/analisis/{clave}/modificacion/tramite",
        json={"detalle": DETALLE_UN_ITEM, "fecha_corte": "2026-11-28"},
    )

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["tramite"]["correo"]["asunto"] == aplicado["tramite"]["correo"]["asunto"]
    assert cliente.get(f"/api/analisis/{clave}").json()["informe"] == antes


def test_el_tramite_sin_detalle_en_el_cuerpo_usa_la_seccion_siete_guardada(
    cliente, contrato_con_modificacion
) -> None:
    clave, _ = contrato_con_modificacion

    respuesta = cliente.post(f"/api/analisis/{clave}/modificacion/tramite", json={})

    assert respuesta.status_code == 200
    tramite = respuesta.json()["tramite"]
    assert tramite is not None
    assert tramite["correo"]["asunto"]


def test_el_tramite_de_una_prorroga_cambia_el_correo_y_los_pasos(
    cliente, contrato_con_modificacion
) -> None:
    clave, _ = contrato_con_modificacion

    respuesta = cliente.post(
        f"/api/analisis/{clave}/modificacion/tramite",
        json={
            "detalle": {
                "activa": True,
                "tipo": "prorroga_plazo",
                "estado_tramite": "solicitud_previa",
                "area_solicitante": "Bienestar al Aprendiz",
                "necesidad_tecnica": "El proveedor reporta demora del importador.",
                "dias_adicionales": 15,
                "nueva_fecha_terminacion": "2027-01-02",
            },
            "fecha_corte": "2026-11-28",
        },
    )

    assert respuesta.status_code == 200
    tramite = respuesta.json()["tramite"]
    assert "prórroga del plazo de ejecución" in tramite["correo"]["asunto"]
    acciones = [paso["accion"] for paso in tramite["pasos"]]
    assert any("vigencia de todos los amparos" in accion for accion in acciones)
    assert not any("cincuenta por ciento" in accion for accion in acciones)


def test_sin_modificacion_activa_el_tramite_viene_vacio(
    cliente, contrato_con_modificacion
) -> None:
    clave, _ = contrato_con_modificacion

    respuesta = cliente.post(
        f"/api/analisis/{clave}/modificacion/tramite",
        json={"detalle": {"activa": False, "tipo": "ninguna"}},
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["tramite"] is None


def test_el_catalogo_expone_el_asunto_y_los_anexos_de_cada_tipo(cliente) -> None:
    modificaciones = cliente.get("/api/catalogo").json()["modificaciones"]

    assert len(modificaciones) == 6
    for definicion in modificaciones:
        assert definicion["asunto_correo"]
        assert definicion["peticion_correo"]
        assert definicion["anexos_exigidos"]


def test_el_anexo_imprime_el_correo_y_los_pasos_del_tramite(
    cliente, contrato_con_modificacion, tmp_path
) -> None:
    clave, _ = contrato_con_modificacion

    res_anexo = cliente.post(f"/api/analisis/{clave}/analisis.docx")
    assert res_anexo.status_code == 200
    ruta = tmp_path / "anexo_tramite.docx"
    ruta.write_bytes(res_anexo.content)
    volcado = volcar_documento(str(ruta))

    assert "Trámite de la modificación contractual" in volcado
    assert "Correo para la Subdirección del Centro" in volcado
    assert "Pasos a cargo de: Contratista" in volcado
    assert "Pasos a cargo de: Supervisor" in volcado
    assert "Pasos a cargo de: Subdirección del Centro" in volcado
    assert "sin verificar" in volcado


def test_el_estado_de_una_advertencia_se_valida_antes_de_guardarlo(
    cliente, contrato_con_modificacion
) -> None:
    clave, _ = contrato_con_modificacion
    assert (
        cliente.post(
            f"/api/analisis/{clave}/modificacion/advertencias/GARANTIA-AMPLIAR",
            json={"estado": "resuelta_total", "nota": ""},
        ).status_code
        == 400
    )
    sin_nota = cliente.post(
        f"/api/analisis/{clave}/modificacion/advertencias/GARANTIA-AMPLIAR",
        json={"estado": "aceptada", "nota": "   "},
    )
    assert sin_nota.status_code == 400
    assert "constancia motivada" in sin_nota.json()["detail"]
    desconocida = cliente.post(
        f"/api/analisis/{clave}/modificacion/advertencias/NO-EXISTE",
        json={"estado": "atendida", "nota": ""},
    )
    assert desconocida.status_code == 404


def test_un_soporte_de_formato_no_admitido_se_informa_sin_guardarlo(
    cliente, contrato_con_modificacion, tmp_path
) -> None:
    clave, _ = contrato_con_modificacion
    ruta = tmp_path / "nota.rtf"
    ruta.write_text("Nota del supervisor.", encoding="utf-8")
    with open(ruta, "rb") as archivo:
        respuesta = cliente.post(
            f"/api/analisis/{clave}/modificacion/soportes",
            files={"archivos": ("nota.rtf", archivo, "application/rtf")},
        )
    assert respuesta.status_code == 400
    assert "formato no admitido" in respuesta.json()["detail"]

    sin_archivos = cliente.post(
        f"/api/analisis/{clave}/modificacion/soportes",
        files={"archivos": ("vacio.pdf", b"", "application/pdf")},
    )
    assert sin_archivos.status_code == 400
    assert "vacío" in sin_archivos.json()["detail"]


def test_la_modificacion_formalizada_queda_contando_para_la_siguiente(cliente) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    analisis = _ejemplo_analizado_aparte(cliente)
    clave = analisis["analisis"]

    formalizada = dict(DETALLE_UN_ITEM, estado_tramite="formalizada")
    primera = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={"detalle": formalizada, "fecha_corte": "2026-11-28"},
    ).json()
    assert Decimal(primera["diagnostico"]["adiciones_previas"]) == Decimal("0")
    assert primera["informe"]["adicion"]["valor"] == "1"

    guardado = cliente.get(f"/api/analisis/{clave}").json()
    registradas = guardado["expediente"]["modificaciones"]
    assert len(registradas) == 1
    assert Decimal(registradas[0]["valor"]) == Decimal("935000")

    # Reaplicar la misma no la cuenta como previa de sí misma ni la registra otra vez.
    repetida = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={"detalle": formalizada, "fecha_corte": "2026-11-28"},
    ).json()
    assert Decimal(repetida["diagnostico"]["adiciones_previas"]) == Decimal("0")
    assert len(cliente.get(f"/api/analisis/{clave}").json()["expediente"]["modificaciones"]) == 1

    # Una solicitud nueva sí parte de lo ya adicionado, que es lo que consume el tope.
    siguiente = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={"detalle": DETALLE_UN_ITEM, "fecha_corte": "2026-11-28"},
    ).json()
    assert Decimal(siguiente["diagnostico"]["adiciones_previas"]) == Decimal("935000")
    assert len(cliente.get(f"/api/analisis/{clave}").json()["expediente"]["modificaciones"]) == 1


def test_volver_a_analizar_el_expediente_no_borra_la_memoria(cliente) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    analisis = _ejemplo_analizado_aparte(cliente)
    expediente = analisis["carpeta"]
    clave = analisis["analisis"]

    cliente.post(
        "/api/modificaciones/parsear",
        json={
            "analisis_id": clave,
            "tipo": "adicion_valor",
            "solicitudes": [
                {"origen": "Bienestar al Aprendiz", "texto": SOLICITUD_1_REAL}
            ],
        },
    )
    aplicado = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={"detalle": DETALLE_UN_ITEM, "fecha_corte": "2026-11-28"},
    ).json()
    asientos_antes = len(aplicado["bitacora"]["asientos"])
    assert asientos_antes >= 2
    previo = _registrar_pago_y_entrega(cliente, clave)

    # Analizar otra vez el mismo expediente: el informe se reconstruye, la Sección 7 no.
    reanalisis = cliente.post(
        f"/api/expedientes/{expediente}/analizar", json={"analisis_id": clave}
    ).json()
    detalle = reanalisis["informe"]["detalle_modificacion"]
    assert detalle["activa"] is True
    assert len(detalle["items"]) == 1
    assert detalle["area_solicitante"] == "Bienestar al Aprendiz"
    assert "Balón de voleibol" in reanalisis["informe"]["justificacion_modificacion"]
    assert len(reanalisis["bitacora"]["asientos"]) == asientos_antes
    # Tampoco se pierden los trámites de pago ni lo recibido en la entrega.
    assert _pagos_y_entrega(cliente, clave) == previo
    assert reanalisis["integridad"]["problemas"] == []


def test_descarga_originales_cotizaciones_y_soportes_modificacion(cliente) -> None:
    import io
    import zipfile

    from openpyxl import Workbook
    from PIL import Image
    from pypdf import PdfWriter

    # 1. Expediente con cotización original, factura original y estudio previo
    pdf_buf = io.BytesIO()
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    escritor.write(pdf_buf)
    pdf_bytes = pdf_buf.getvalue()

    xml_original = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Invoice xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
        "<cbc:ID>FAC-ORIG-1</cbc:ID>"
        "<cbc:IssueDate>2026-10-01</cbc:IssueDate>"
        "</Invoice>"
    ).encode("utf-8")

    carga = cliente.post(
        "/api/expedientes",
        files=[
            ("archivos", ("Cotizacion_original_1.pdf", pdf_bytes, "application/pdf")),
            ("archivos", ("Factura_original_FE1.xml", xml_original, "application/xml")),
        ],
    )
    assert carga.status_code == 200
    exp_id = carga.json()["expediente"]

    # Descarga directa vs inline de archivos originales del expediente
    inline_orig = cliente.get(
        f"/api/expedientes/{exp_id}/archivos/Factura_original_FE1.xml"
    )
    assert inline_orig.status_code == 200
    assert "inline" in inline_orig.headers["content-disposition"]

    desc_orig = cliente.get(
        f"/api/expedientes/{exp_id}/archivos/Factura_original_FE1.xml?descargar=1"
    )
    assert desc_orig.status_code == 200
    assert "attachment" in desc_orig.headers["content-disposition"]
    assert desc_orig.content == xml_original

    analisis = cliente.post(f"/api/expedientes/{exp_id}/analizar", json={}).json()
    clave = analisis["analisis"]

    # Sin soportes aún, el .zip responde 404 claro
    sin_zip = cliente.get(f"/api/analisis/{clave}/modificacion/soportes.zip")
    assert sin_zip.status_code == 404

    # 2. Subir cotización 1 en Excel para la adición
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Cotizacion 1"
    hoja.append(["ITEM", "DESCRIPCIÓN", "UNIDAD", "CANTIDAD", "VALOR UNITARIO"])
    hoja.append([1, "Cemento gris x 50 kg", "BOLSA", 10, 32000])
    excel_buf = io.BytesIO()
    libro.save(excel_buf)
    excel_bytes = excel_buf.getvalue()

    res_excel = cliente.post(
        "/api/modificaciones/extraer-excel",
        data={"analisis_id": clave, "tipo": "adicion_valor"},
        files=[
            (
                "archivos",
                (
                    "Cotizacion_1_ferreteria.xlsx",
                    excel_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            )
        ],
    )
    assert res_excel.status_code == 200
    datos_excel = res_excel.json()
    assert datos_excel["archivos_guardados"] == ["Cotizacion_1_ferreteria.xlsx"]
    assert datos_excel["bitacora"]["fuentes"][-1]["tipo"] == "cotizacion"

    # 3. Subir cotización 2 en imagen PNG y factura de la adición
    img_buf = io.BytesIO()
    Image.new("RGB", (120, 80), color=(240, 240, 240)).save(img_buf, format="PNG")
    png_bytes = img_buf.getvalue()

    xml_adicion = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Invoice xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
        "<cbc:ID>FAC-ADIC-99</cbc:ID>"
        "<cbc:IssueDate>2026-11-15</cbc:IssueDate>"
        "</Invoice>"
    ).encode("utf-8")

    res_sop = cliente.post(
        f"/api/analisis/{clave}/modificacion/soportes",
        files=[
            ("archivos", ("Cotizacion_2_pintura.png", png_bytes, "image/png")),
            ("archivos", ("Factura_adicion_FE99.xml", xml_adicion, "application/xml")),
        ],
    )
    assert res_sop.status_code == 200
    fuentes_sop = res_sop.json()["bitacora"]["fuentes"]
    tipos_por_nombre = {f["nombre"]: f["tipo"] for f in fuentes_sop}
    assert tipos_por_nombre["Cotizacion_1_ferreteria.xlsx"] == "cotizacion"
    assert tipos_por_nombre["Cotizacion_2_pintura.png"] == "cotizacion"
    assert tipos_por_nombre["Factura_adicion_FE99.xml"] == "factura"

    # 4. Descargar cada archivo de la modificación y abrir vista previa / imagen
    desc_excel = cliente.get(
        f"/api/analisis/{clave}/modificacion/archivos/Cotizacion_1_ferreteria.xlsx?descargar=1"
    )
    assert desc_excel.status_code == 200
    assert "attachment" in desc_excel.headers["content-disposition"]
    assert desc_excel.content == excel_bytes

    desc_png = cliente.get(
        f"/api/analisis/{clave}/modificacion/archivos/Cotizacion_2_pintura.png?descargar=1"
    )
    assert desc_png.status_code == 200
    assert desc_png.content == png_bytes

    vista_excel = cliente.get(
        f"/api/analisis/{clave}/modificacion/archivos/Cotizacion_1_ferreteria.xlsx/vista-previa"
    )
    assert vista_excel.status_code == 200
    assert vista_excel.json()["modo"] == "hojas_calculo"

    vista_png = cliente.get(
        f"/api/analisis/{clave}/modificacion/archivos/Cotizacion_2_pintura.png/vista-previa"
    )
    assert vista_png.status_code == 200
    assert vista_png.json()["visualizable"] is True

    pag_png = cliente.get(
        f"/api/analisis/{clave}/modificacion/archivos/Cotizacion_2_pintura.png/pagina/1.png"
    )
    assert pag_png.status_code == 200
    assert pag_png.headers["content-type"] == "image/png"

    # 5. Descargar el paquete .zip de soportes de la modificación
    paquete_zip = cliente.get(f"/api/analisis/{clave}/modificacion/soportes.zip")
    assert paquete_zip.status_code == 200
    assert paquete_zip.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(paquete_zip.content), "r") as zf:
        nombres = set(zf.namelist())
        assert {
            "Cotizacion_1_ferreteria.xlsx",
            "Cotizacion_2_pintura.png",
            "Factura_adicion_FE99.xml",
        }.issubset(nombres)

    # 6. El listado general incluye documentos_modificacion y bloquea rutas inválidas
    listado = cliente.get("/api/analisis").json()["analisis"]
    fila = next(item for item in listado if item["identificador"] == clave)
    nombres_mod = {d["nombre"] for d in fila["documentos_modificacion"]}
    assert "Cotizacion_1_ferreteria.xlsx" in nombres_mod
    assert "Cotizacion_2_pintura.png" in nombres_mod

    traversal = cliente.get(
        f"/api/analisis/{clave}/modificacion/archivos/..%2Fmain.py"
    )
    assert traversal.status_code == 404

    # 7. Eliminar un soporte individual retira el archivo, su factura y deja asiento en bitácora
    del_uno = cliente.delete(
        f"/api/analisis/{clave}/modificacion/archivos/Factura_adicion_FE99.xml"
    )
    assert del_uno.status_code == 200
    datos_del = del_uno.json()
    assert datos_del["eliminado"] is True
    assert datos_del["integridad"]["problemas"] == []
    assert not any(
        f.get("nombre") == "Factura_adicion_FE99.xml"
        for f in datos_del["bitacora"]["fuentes"]
    )
    assert cliente.get(
        f"/api/analisis/{clave}/modificacion/archivos/Factura_adicion_FE99.xml"
    ).status_code == 404

    # Intentar borrar un archivo inexistente devuelve 404
    assert (
        cliente.delete(
            f"/api/analisis/{clave}/modificacion/archivos/no_existe.pdf"
        ).status_code
        == 404
    )

    # 8. Limpiar todos los soportes y reiniciar el borrador de la modificación
    del_todo = cliente.delete(
        f"/api/analisis/{clave}/modificacion/soportes?reiniciar_detalle=true"
    )
    assert del_todo.status_code == 200
    datos_limpio = del_todo.json()
    assert datos_limpio["reiniciado"] is True
    assert datos_limpio["integridad"]["problemas"] == []
    assert datos_limpio["documentos_modificacion"] == []
    assert datos_limpio["detalle_modificacion"]["activa"] is False
    assert datos_limpio["detalle_modificacion"]["items"] == []


def test_la_adicion_que_el_rp_real_ya_incluye_no_queda_sin_respaldo(cliente) -> None:
    if not os.path.exists(os.path.join(CARPETA_MUESTRA, RP_YA_ADICIONADO)):
        pytest.skip("No está el reporte del SIIF posterior a la adición.")
    analisis = _ejemplo_analizado_aparte(cliente, rp_ya_adicionado=True)
    aplicado = cliente.post(
        f"/api/analisis/{analisis['analisis']}/modificacion/aplicar",
        json={
            "detalle": {
                "activa": True,
                "tipo": "adicion_valor",
                "estado_tramite": "solicitud_previa",
                "area_solicitante": "Bienestar al Aprendiz",
                "necesidad_tecnica": "Ampliar la dotación de formación.",
                "valor_modificacion": "5158907",
            },
            "fecha_corte": "2026-12-15",
        },
    )
    assert aplicado.status_code == 200, aplicado.text
    datos = aplicado.json()
    assert Decimal(datos["diagnostico"]["saldo_cdp_total"]) == Decimal("1522900")
    assert datos["diagnostico"]["adicion_ya_comprometida"] is True
    assert datos["diagnostico"]["cumple_cdp"] is True
    assert "CDP-SALDO" not in {a["codigo"] for a in datos["advertencias"]}
