"""Tier 4 — Interfaz del Paso 6 (Trámite de pago) y guías inmersas."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.tier4


def test_paso_6_tramite_pago_y_guias_inmersas(pagina, servidor) -> None:
    # 1. Cargar y analizar el ejemplo real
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

    # 3. Iniciar primer trámite de pago y validar asistente SIIF, saldo y perfil
    pagina.click("[data-accion-pago='nuevo']")
    pagina.wait_for_selector(".pago-cabecera", timeout=10000)
    assert "Asistente de primera vez" in pagina.inner_text("#vista-pago")
    assert "Saldo restante" in pagina.inner_text("#vista-pago")
    assert "Mi perfil de supervisor" in pagina.inner_text("#vista-pago")
    assert "#$" in pagina.inner_text("#vista-pago")

    # 4. Cambiar entre hitos (Almacén, Paquetes SECOP, GRF-F-089, Subdirector)
    pagina.click("[data-hito-codigo='ingreso_almacen']")
    pagina.wait_for_selector("[data-descarga-formato='gil-f-010']", timeout=10000)
    pagina.click("[data-hito-codigo='paquetes_secop']")
    pagina.wait_for_selector("[data-descarga-formato='grf-f-087']", timeout=10000)
    pagina.click("[data-hito-codigo='comunicacion_obligacion']")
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
