"""Tier 4 — Interfaz del Paso 6 (Trámite de pago) y guías inmersas."""

from __future__ import annotations

import docx
import openpyxl
import pytest

from tests.conftest import exigir_expediente_de_muestra

pytestmark = pytest.mark.tier4


def test_paso_6_tramite_pago_y_guias_inmersas(pagina, servidor, tmp_path) -> None:
    # 1. Cargar y analizar el ejemplo real
    exigir_expediente_de_muestra()
    pagina.click(".nav-vista[data-vista-destino='vista-cargar']")
    pagina.wait_for_selector("#vista-cargar:not([hidden])", timeout=10000)
    pagina.click("#boton-ejemplo")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=180000)
    pagina.click(".nav-vista[data-vista-destino='vista-analizar']")
    pagina.wait_for_selector("#vista-analizar:not([hidden])", timeout=10000)
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached", timeout=180000)

    # 2. Navegar al Paso 6 — Trámite de pago
    pagina.click(".nav-vista[data-vista-destino='vista-pago']")
    pagina.wait_for_selector("#vista-pago:not([hidden])", timeout=10000)
    pagina.wait_for_selector("[data-accion-pago='nuevo']", timeout=10000)

    # 3. Iniciar primer trámite de pago y validar panel consolidado de formatos oficiales
    pagina.click("[data-accion-pago='nuevo']")
    pagina.wait_for_selector(".pago-cabecera", timeout=10000)
    pagina.wait_for_selector("#pago-formatos-oficiales", timeout=10000)
    for codigo in ("gil-f-010", "grf-f-087", "grf-f-089"):
        assert pagina.locator(f"[data-ir-formato='{codigo}']").is_visible()
        assert pagina.locator(f"[data-descarga-directa='{codigo}']").is_visible()
    assert "Asistente de primera vez" in pagina.inner_text("#vista-pago")
    assert "Saldo restante" in pagina.inner_text("#vista-pago")
    assert "Mi perfil de supervisor" in pagina.inner_text("#vista-pago")
    assert "#$" in pagina.inner_text("#vista-pago")

    # 3b. Ir directo a GRF-F-087 desde el panel superior y validar el bloque destino
    pagina.click("[data-ir-formato='grf-f-087']")
    pagina.wait_for_selector("#bloque-grf-f-087", timeout=10000)

    # 3c. Buscar GRF-F-089 en el buscador rápido y verificar que aparece en resultados
    pagina.click("#boton-abrir-buscador")
    pagina.fill("#buscador-navegacion", "GRF-F-089")
    pagina.wait_for_selector("#resultados-buscador-navegacion:not([hidden])", timeout=10000)
    assert "GRF-F-089" in pagina.inner_text("#resultados-buscador-navegacion")
    pagina.click("#limpiar-buscador-navegacion")

    # 3d. Editar el número de factura en el Paso 1 y verificar sincronización automática en GRF-F-087
    factura_prueba = "FE-PRUEBA-777"
    pagina.click("[data-hito-codigo='facturacion_proveedor']")
    campo_factura_hito1 = pagina.locator("[data-formato='comunicacion_obligacion'][data-campo='numero_factura']")
    campo_factura_hito1.wait_for(state="visible", timeout=10000)
    campo_factura_hito1.fill(factura_prueba)
    pagina.click("[data-ir-formato='grf-f-087']")
    pagina.wait_for_selector("#bloque-grf-f-087", timeout=10000)
    assert pagina.locator("[data-formato='relacion_almacen'][data-campo='numero_factura']").input_value() == factura_prueba
    assert pagina.locator("[data-formato='relacion_almacen'][data-campo='objeto']").is_visible()

    # 3e. Descargar los tres formatos reales desde el panel superior y validar su contenido
    for codigo, ext in (("gil-f-010", ".xlsx"), ("grf-f-087", ".xlsx"), ("grf-f-089", ".docx")):
        with pagina.expect_download(timeout=30000) as espera:
            pagina.click(f"[data-descarga-directa='{codigo}']")
            # Faltan datos: la aplicación los enumera y permite bajar el borrador.
            pagina.wait_for_selector("#dialogo-confirmacion[open]")
            assert pagina.locator("#confirmacion-detalles li").count() > 0
            pagina.click("#confirmacion-aceptar")
        descarga = espera.value
        assert descarga.suggested_filename.lower().endswith(ext)
        destino = tmp_path / descarga.suggested_filename
        descarga.save_as(str(destino))
        assert destino.stat().st_size > 1000
        if codigo == "gil-f-010":
            wb_gil = openpyxl.load_workbook(destino, data_only=False)
            assert wb_gil.sheetnames == ["Formato GIL-F-010", "Instrucciones", "DATOS"]
            assert "VLOOKUP" in str(wb_gil["Formato GIL-F-010"]["G13"].value)
        elif codigo == "grf-f-087":
            wb_grf = openpyxl.load_workbook(destino, data_only=False)
            assert wb_grf.sheetnames == ["Instrucciones", "FORMATO", "LISTADO PCI's"]
            ws_grf = wb_grf["FORMATO"]
            assert ws_grf["D19"].value == factura_prueba
            assert ws_grf["I57"].value == "=SUM(I24:I56)"
            assert ws_grf["I59"].value == "=+I57+I58"
        elif codigo == "grf-f-089":
            doc_grf = docx.Document(destino)
            texto_grf = "\n".join(p.text for p in doc_grf.paragraphs)
            assert factura_prueba in texto_grf
            assert "GESTIÓN DE RECURSOS FINANCIEROS" in doc_grf.tables[0].rows[1].cells[0].text
            assert "{{" not in texto_grf

    # 4. Cambiar entre hitos (Almacén, Paquetes SECOP, GRF-F-089, Subdirector)
    pagina.click("[data-hito-codigo='ingreso_almacen']")
    pagina.wait_for_selector("#bloque-gil-f-010", timeout=10000)
    pagina.wait_for_selector("[data-descarga-formato='gil-f-010']", timeout=10000)
    pagina.click("[data-hito-codigo='paquetes_secop']")
    pagina.wait_for_selector("#bloque-grf-f-087", timeout=10000)
    pagina.wait_for_selector("[data-descarga-formato='grf-f-087']", timeout=10000)
    pagina.click("[data-hito-codigo='comunicacion_obligacion']")
    pagina.wait_for_selector("#bloque-grf-f-089", timeout=10000)
    pagina.wait_for_selector("[data-descarga-formato='grf-f-089']", timeout=10000)
    pagina.click("[data-hito-codigo='solicitud_subdireccion']")
    pagina.wait_for_selector("#correo-cuerpo-subdirector", timeout=10000)

    # 5. Validar Regla 7.4 en la nueva vista (ningún encabezado > 20 palabras)
    exceso = pagina.evaluate("""() => {
      const malos = [];
      for (const h of document.querySelectorAll('#vista-pago h1, #vista-pago h2, #vista-pago h3, #vista-pago h4')) {
        const palabras = (h.innerText || '').trim().split(/\\s+/).filter(Boolean);
        if (palabras.length > 20) malos.push(h.innerText);
      }
      return malos;
    }""")
    assert exceso == []

    # 6. Recargar en el Paso 6 trae de nuevo el contrato y sus pagos, en vez de dejarlo en blanco
    pagina.reload(wait_until="domcontentloaded")
    pagina.wait_for_selector("#vista-pago:not([hidden]) #pago-faltantes", timeout=30000)
    assert "datos listos" in pagina.inner_text("#pago-faltantes")
