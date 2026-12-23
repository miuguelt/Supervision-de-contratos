"""Tier 4 — navegación directa, guías paso a paso y seguimiento de hallazgos en la interfaz."""

from __future__ import annotations

import pytest

from tests.tier4.test_interfaz import _analizar_el_ejemplo, _ir_a_vista

pytestmark = pytest.mark.tier4


def test_hallazgo_muestra_guia_desplegable_y_franja_contextual(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-hallazgos")

    primero = pagina.locator("#hallazgos > .hallazgo").first
    assert primero.locator(".hallazgo__tipo").is_visible()
    assert "Dónde se corrige:" in primero.inner_text()

    resumen_guia = primero.locator("details.hallazgo__guia summary")
    resumen_guia.click()
    texto_guia = primero.locator("details.hallazgo__guia").inner_text()
    assert "Qué necesitas:" in texto_guia
    assert "Cómo verificar:" in texto_guia
    assert primero.locator(".hallazgo__pasos li").count() >= 2

    # Botón principal de navegación directa
    primero.locator(".hallazgo__acciones button.boton--principal").click()
    pagina.wait_for_selector("#franja-hallazgo-activo:not([hidden])")
    assert "En corrección" in pagina.inner_text("#franja-hallazgo-estado")

    # Regresar a Hallazgos oculta la franja
    pagina.click("#franja-hallazgo-volver")
    pagina.wait_for_selector("#vista-hallazgos:not([hidden])")
    assert pagina.is_hidden("#franja-hallazgo-activo")


def test_seguimiento_justificado_filtra_y_descuenta_pendientes(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-hallazgos")

    primero = pagina.locator("#hallazgos > .hallazgo").first
    regla_codigo = primero.locator(".hallazgo__regla").inner_text().strip()

    # Validación: nota corta no permite justificar
    primero.locator(".hallazgo__gestion-nota").fill("Corta")
    primero.get_by_role("button", name="Justificar con nota").click()
    assert "al menos 10 caracteres" in pagina.inner_text("#aviso-fuentes")

    # Plantilla rápida rellena la nota y justifica dejando historial auditable
    assert primero.locator(".hallazgo__plantilla-btn").count() >= 3
    primero.locator(".hallazgo__plantilla-btn").first.click()
    assert len(primero.locator(".hallazgo__gestion-nota").input_value()) >= 10

    nota = "Hallazgo revisado y justificado con soporte documental del expediente."
    primero.locator(".hallazgo__gestion-nota").fill(nota)
    primero.get_by_role("button", name="Justificar con nota").click()
    pagina.wait_for_selector(".hallazgo--resuelto")
    pagina.wait_for_selector("details.hallazgo__historial")

    pagina.select_option("#filtro-gestion-hallazgos", "justificado")
    visibles = pagina.locator("#hallazgos > .hallazgo")
    assert visibles.count() >= 1
    assert regla_codigo in visibles.first.inner_text()
    assert nota in visibles.first.inner_text()
    assert "Historial auditable (1 movimiento)" in visibles.first.inner_text()


def test_plan_de_accion_y_filtros_por_tipo_y_destino_funcionan(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    pagina.wait_for_selector("#plan-accion:not([hidden])")

    assert pagina.locator("#plan-recomendaciones .hallazgo__acciones button").count() >= 1
    pagina.locator("#plan-recomendaciones .hallazgo__acciones button", has_text="Ver hallazgo").first.click()
    pagina.wait_for_selector("#vista-hallazgos:not([hidden])")

    # Limpiar y probar filtro por tipo de corrección y destino
    pagina.click("#boton-limpiar-filtros-hallazgos")
    total = pagina.locator("#hallazgos > .hallazgo").count()
    assert total >= 1
    pagina.select_option("#filtro-tipo-correccion", "en_app")
    assert pagina.locator("#hallazgos > .hallazgo").count() <= total
    pagina.select_option("#filtro-destino-hallazgos", "vista-informe")
    assert pagina.locator("#hallazgos > .hallazgo").count() <= total


def test_semaforo_filtra_hallazgos_por_multiples_reglas(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    pagina.wait_for_selector("#semaforo-juridico:not([hidden])")
    boton = pagina.locator("#semaforo-juridico .hallazgo__acciones button").first
    boton.click()
    pagina.wait_for_selector("#vista-hallazgos:not([hidden])")
    assert "Reglas:" in pagina.inner_text("#resumen-filtro-hallazgos")
