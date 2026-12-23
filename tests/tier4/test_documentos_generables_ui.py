"""Tier 4 — Vista SPA de «Documentos generables» (estado vacío, categorías, filtros y navegación)."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.tier4


def test_vista_documentos_generables_estado_vacio(pagina, servidor) -> None:
    pagina.click("#acceso-sidebar-documentos")
    pagina.wait_for_selector("#vista-documentos:not([hidden])", timeout=10000)
    assert "Documentos generables" in pagina.inner_text("#vista-documentos")
    assert pagina.locator("#documentos-generables-vacio").is_visible()
    assert pagina.locator("#documentos-generables-contenido").is_hidden()


def test_vista_documentos_generables_con_contrato_y_filtros(pagina, servidor) -> None:
    pagina.click(".nav-vista[data-vista-destino='vista-cargar']")
    pagina.wait_for_selector("#vista-cargar:not([hidden])", timeout=10000)
    pagina.click("#boton-ejemplo")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=180000)
    pagina.click(".nav-vista[data-vista-destino='vista-analizar']")
    pagina.wait_for_selector("#vista-analizar:not([hidden])", timeout=10000)
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached", timeout=180000)

    pagina.click("#acceso-sidebar-documentos")
    pagina.wait_for_selector("#documentos-generables-contenido:not([hidden])", timeout=15000)
    assert pagina.locator(".docs-categoria").count() == 6

    pagina.fill("#docs-filtro-texto", "GCCON-F-031")
    assert pagina.locator(".doc-card").count() >= 1
    assert "GCCON-F-031" in pagina.inner_text("#documentos-generables-grupos")

    pagina.click("#docs-btn-limpiar-filtros")
    pagina.select_option("#docs-filtro-formato", "zip")
    assert all(
        c.get_attribute("data-doc-formato") == "zip"
        for c in pagina.locator(".doc-card").all()
    )

    pagina.click("#docs-btn-limpiar-filtros")
    pagina.select_option("#docs-filtro-estado", "no_disponible")
    assert pagina.locator(".doc-card").count() >= 1
    assert all(
        c.get_attribute("data-doc-estado") == "no_disponible"
        for c in pagina.locator(".doc-card").all()
    )
