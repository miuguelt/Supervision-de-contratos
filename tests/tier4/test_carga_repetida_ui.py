"""La pantalla de carga reconoce lo repetido y sigue sobre el mismo contrato."""

from __future__ import annotations

import io

import pytest

from tests.tier4.test_interfaz import _cargar_como_contrato_nuevo, _ir_a_vista

pytestmark = pytest.mark.tier4

PROCESO = "MC-RS-CGAO-500-2026"


def _xml(ruta, texto: str) -> str:
    ruta.write_text(f"<Invoice><ID>{texto}</ID></Invoice>", encoding="utf-8")
    return str(ruta)


def _carta(ruta, nota: str = "") -> str:
    from docx import Document

    documento = Document()
    documento.add_paragraph("CARTA DE ACEPTACIÓN DE OFERTA")
    documento.add_paragraph(f"Proceso No. {PROCESO}")
    documento.add_paragraph(nota)
    salida = io.BytesIO()
    documento.save(salida)
    ruta.write_bytes(salida.getvalue())
    return str(ruta)


def _esperar_aviso(pagina, texto: str) -> str:
    pagina.wait_for_function(
        "t => document.querySelector('#aviso-carga').textContent.includes(t)", arg=texto
    )
    return pagina.inner_text("#aviso-carga")


def _contratos(pagina) -> list[dict]:
    return pagina.evaluate("() => fetch('/api/analisis').then(r => r.json()).then(d => d.analisis)")


def test_el_paso_uno_sigue_en_el_contrato_abierto_y_avisa_lo_repetido(pagina, tmp_path) -> None:
    _ir_a_vista(pagina, "vista-cargar")
    assert pagina.inner_text("#boton-cargar") == "Cargar documentos"
    primero = _xml(tmp_path / "a.xml", "A")
    pagina.set_input_files("#archivos", primero)
    pagina.click("#boton-cargar")
    _esperar_aviso(pagina, "Se agregó 1 documento.")
    assert pagina.inner_text("#boton-cargar") == "Agregar a este contrato"
    assert "se agregarán al contrato" in pagina.inner_text("#destino-carga")

    # Un tipo corregido a mano sobrevive a la carga siguiente.
    pagina.select_option("#documentos-tarjetas select", "acta_inicio")
    pagina.set_input_files("#archivos", [primero, _xml(tmp_path / "b.xml", "B")])
    pagina.click("#boton-cargar")
    aviso = _esperar_aviso(pagina, "«a.xml» ya está cargado en este contrato.")
    assert "Se agregó 1 documento." in aviso
    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == 2
    tarjeta = pagina.locator(".doc-tarjeta", has_text="a.xml")
    assert tarjeta.locator("select").input_value() == "acta_inicio"

    pagina.set_input_files("#archivos", primero)
    pagina.click("#boton-cargar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-carga').textContent.trim() === '«a.xml» ya está cargado en este contrato.'"
    )
    assert pagina.is_enabled("#boton-cargar")
    assert len(_contratos(pagina)) == 1

    pagina.set_viewport_size({"width": 390, "height": 844})
    assert pagina.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    ) <= 1


def test_nuevo_contrato_con_un_proceso_guardado_abre_el_existente(pagina, tmp_path) -> None:
    _cargar_como_contrato_nuevo(pagina, _carta(tmp_path / "Carta de aceptación.docx"))
    _ir_a_vista(pagina, "vista-analizar")
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached")

    # Con el contrato analizado, el Paso 1 lo nombra.
    _ir_a_vista(pagina, "vista-cargar")
    pagina.wait_for_function(
        "p => document.querySelector('#destino-carga').textContent.includes(p)", arg=PROCESO
    )

    _cargar_como_contrato_nuevo(pagina, _carta(tmp_path / "Carta de aceptación 2.docx", "Copia firmada"))
    assert "sin crear otro" in _esperar_aviso(pagina, "ya estaba en el sistema")
    assert pagina.is_visible("#vista-cargar")
    contratos = _contratos(pagina)
    assert [c["numero_proceso"] for c in contratos] == [PROCESO]
    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == 2


def test_cancelar_el_contrato_nuevo_no_carga_nada(pagina, tmp_path) -> None:
    _cargar_como_contrato_nuevo(pagina, _xml(tmp_path / "a.xml", "A"))
    _ir_a_vista(pagina, "vista-analizar")
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached")
    pagina.evaluate(
        """async () => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const modulo = await import(new URL('./modulos/informe.js', url).href);
            modulo.marcarCambiosSinGuardar(true);
        }"""
    )
    pagina.click("#boton-nuevo-contrato")
    pagina.set_input_files("#archivos-modal", _xml(tmp_path / "b.xml", "B"))
    pagina.click("#boton-cargar-modal")
    pagina.wait_for_selector("#dialogo-confirmacion[open]")
    pagina.click("#confirmacion-cancelar")
    pagina.wait_for_timeout(500)
    contratos = _contratos(pagina)
    assert len(contratos) == 1
    assert contratos[0]["total_documentos"] == 1
