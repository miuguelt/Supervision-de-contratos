"""Tier 4 — Interfaz del Paso 7 (Autorización de pago), estados y Regla 7.4."""

from __future__ import annotations

import pytest

from tests.conftest import exigir_expediente_de_muestra

pytestmark = pytest.mark.tier4


def test_paso_7_autorizacion_pago_flujo_y_regla_7_4(pagina, servidor) -> None:
    exigir_expediente_de_muestra()
    respuestas_error: list[str] = []
    pagina.on(
        "response",
        lambda r: respuestas_error.append(f"{r.status} {r.url}")
        if "/autorizacion-pago" in r.url and r.status >= 400
        else None,
    )
    pagina.click(".nav-vista[data-vista-destino='vista-cargar']")
    pagina.wait_for_selector("#vista-cargar:not([hidden])", timeout=10000)
    pagina.click("#boton-ejemplo")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=180000)
    pagina.click(".nav-vista[data-vista-destino='vista-analizar']")
    pagina.wait_for_selector("#vista-analizar:not([hidden])", timeout=10000)
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached", timeout=180000)

    # Ir al Paso 7 desde la barra lateral
    pagina.click(".nav-vista[data-vista-destino='vista-autorizacion-pago']")
    pagina.wait_for_selector("#vista-autorizacion-pago:not([hidden])", timeout=10000)
    pagina.wait_for_selector("[data-aut-accion='iniciar-pago']", timeout=10000)

    # Iniciar el Pago 1 directo desde el Paso 7
    pagina.click("[data-aut-accion='iniciar-pago']")
    pagina.wait_for_selector(".aut-pago-kpis", timeout=60000)
    assert respuestas_error == []
    texto = pagina.inner_text("#vista-autorizacion-pago")
    assert "Autorización de pago" in texto
    assert "Solo falta subir" in texto
    assert "Correo de solicitud y autorización" in texto
    assert "Descargar paquete completo" in texto

    # Regla 7.4: ningún encabezado es un párrafo y la prosa vive en región contenedora
    violaciones = pagina.evaluate(
        """() => {
            const vista = document.getElementById('vista-autorizacion-pago');
            const enc = [...vista.querySelectorAll('h1,h2,h3,h4,h5,h6')]
              .filter(h => (h.textContent || '').trim().length > 140).length;
            const prosaFuera = [...vista.querySelectorAll('p.prosa')]
              .filter(p => !p.closest('.region-prosa')).length;
            return { enc, prosaFuera };
        }"""
    )
    assert violaciones == {"enc": 0, "prosaFuera": 0}
