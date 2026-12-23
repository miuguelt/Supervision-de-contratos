"""Panel «Completa lo que falta»: escribir una vez, confirmar lo propuesto y descargar.

Usa las rutas reales de pagos y no depende del expediente de muestra, así que corre en la CI.
"""

from __future__ import annotations

import pytest

from tests.tier4.test_pago_guardado_ui import MODULO, _abrir, _esperar, pagos  # noqa: F401

pytestmark = pytest.mark.tier4

PANEL = "#pago-faltantes"


def _dato(pagina, clave: str):
    return pagina.locator(f"{PANEL} [data-dato='{clave}']")


def _guardar(pagina) -> None:
    pagina.locator(f"{PANEL} [data-accion-pago='guardar']").click()
    pagina.wait_for_function("document.getElementById('aviso-pago').textContent.toLowerCase().includes('guardad')")


@pytest.fixture
def panel(pagina, pagos):  # noqa: F811
    _abrir(pagina, "grf-f-087")
    pagina.locator(PANEL).wait_for()
    pagina.set_default_timeout(8000)
    return pagos


def test_un_dato_escrito_en_el_panel_llega_a_todos_los_formatos(pagina, panel) -> None:
    assert "datos listos" in pagina.inner_text(PANEL)
    antes = pagina.locator(f"{PANEL} .pago-dato").count()
    _dato(pagina, "numero_factura").fill("FE-500")
    formulario = pagina.locator("[data-formato='relacion_almacen'][data-campo='numero_factura']")
    assert formulario.input_value() == "FE-500"  # Se refleja al instante, sin guardar.
    _guardar(pagina)
    guardado = panel.guardado()
    assert guardado["relacion_almacen"]["numero_factura"] == "FE-500"
    assert guardado["comunicacion_obligacion"]["numero_factura"] == "FE-500"
    pagina.wait_for_function(
        f"n => document.querySelectorAll('{PANEL} .pago-dato').length < n", arg=antes
    )
    assert _dato(pagina, "numero_factura").count() == 0


def test_confirmar_un_valor_propuesto_lo_deja_listo(pagina, panel) -> None:
    control = _dato(pagina, "valor_antes_iva")
    assert control.input_value() == "2000000"
    control.fill("1800000")
    pagina.get_by_role("button", name="Confirmar Valor del pago antes de IVA").click()
    _esperar(pagina, lambda: panel.guardado()["campos_por_confirmar"] == [], "No quedó confirmado.")
    assert panel.guardado()["acta_recibo"]["valor_total"] == "1800000"
    pagina.wait_for_function("!document.querySelector(\"#pago-faltantes [data-dato='valor_antes_iva']\")")


def test_los_campos_pendientes_se_senalan_en_el_formulario(pagina, panel) -> None:
    etiqueta = pagina.locator(
        "label.campo--falta:has([data-formato='relacion_almacen'][data-campo='numero_factura'])"
    )
    assert etiqueta.locator(".campo__estado").inner_text() == "Falta"
    completo = pagina.locator("label:has([data-formato='relacion_almacen'][data-campo='contratista'])")
    assert completo.locator(".campo__estado").count() == 0


def test_el_perfil_llena_los_datos_del_supervisor_del_pago_abierto(pagina, panel) -> None:
    pagina.locator(".pago-perfil-supervisor summary").click()
    for campo, valor in (("nombre", "Ana Pérez"), ("identificacion", "1098"), ("cargo", "Instructora"),
                         ("correo", "ana@sena.edu.co"), ("contacto", "310")):
        pagina.locator(f"[data-perfil-campo='{campo}']").fill(valor)
    pagina.locator("[data-accion-pago='guardar-perfil']").click()
    _esperar(
        pagina,
        lambda: panel.guardado()["acta_recibo"]["supervisor_contacto"] == "310",
        "El perfil no llegó al pago abierto.",
    )
    pagina.wait_for_function("!document.querySelector(\"#pago-faltantes [data-dato='supervisor_cargo']\")")
    assert panel.guardado()["relacion_almacen"]["supervisor_cedula"] == "1098"


def test_buscar_en_el_expediente_conserva_lo_escrito_sin_guardar(pagina, panel) -> None:
    _dato(pagina, "uso_presupuestal").fill("A-02-02")
    pagina.locator(f"{PANEL} [data-accion-pago='completar']").click()
    pagina.wait_for_function("document.getElementById('aviso-pago').textContent.includes('expediente')")
    assert panel.guardado()["comunicacion_obligacion"]["uso_presupuestal"] == "A-02-02"


def test_agregar_una_nota_propone_el_valor_por_cubrir(pagina, panel) -> None:
    agregar = pagina.locator("[data-accion-pago='agregar-nota']")
    agregar.click()
    valores = pagina.locator("[data-nota-campo='valor']")
    assert valores.first.input_value() == "2000000"
    valores.first.fill("1500000")
    agregar.click()
    assert valores.nth(1).input_value() == "500000"


def test_descargar_todo_avisa_y_permite_volver_a_completar(pagina, panel) -> None:
    descargar = pagina.locator("[data-accion-pago='descargar-todos']")
    descargar.click()
    dialogo = pagina.locator("#dialogo-confirmacion")
    dialogo.wait_for()
    assert "Número de la factura" in dialogo.inner_text()
    pagina.get_by_role("button", name="Completar ahora").click()
    pagina.wait_for_function("document.activeElement.closest('#pago-faltantes') !== null")
    assert panel.descargas == []

    descargar.click()
    with pagina.expect_download() as espera:
        pagina.get_by_role("button", name="Descargar borrador").click()
    assert espera.value.suggested_filename.endswith(".zip")

    # El diálogo es compartido: la siguiente eliminación recupera su texto y su color.
    pagina.evaluate("async () => {" + MODULO + "(await import(base + 'navegacion.js')).confirmarAccion({}); }")
    dialogo.wait_for()
    assert "boton--peligro" in pagina.locator("#confirmacion-aceptar").get_attribute("class")
    assert pagina.locator("#confirmacion-cancelar").inner_text() == "Cancelar"


@pytest.mark.parametrize("ancho", [320, 390, 1280])
def test_el_panel_cabe_en_el_ancho_disponible(pagina, panel, ancho) -> None:
    pagina.set_viewport_size({"width": ancho, "height": 800})
    medidas = pagina.evaluate(
        """() => {
          const panel = document.querySelector('#pago-faltantes');
          const borde = panel.getBoundingClientRect().right + 1;
          return {
            desborda: document.documentElement.scrollWidth > window.innerWidth,
            salidos: [...panel.querySelectorAll('*')].filter((n) => n.getBoundingClientRect().right > borde).length,
          };
        }"""
    )
    assert medidas == {"desborda": False, "salidos": 0}


def test_con_todo_completo_descarga_sin_avisos(pagina, panel) -> None:
    """Se diligencia desde la pantalla hasta que el panel dice que no falta nada."""
    textos = {
        "fecha_vencimiento": "2026-12-31", "numero_factura": "FE-9", "fecha_factura": "2026-07-10",
        "cantidad_consumo": "12", "cantidad_devolutivos": "0", "observaciones_fichas": "Ficha 289",
        "rubro": "C-1", "uso_presupuestal": "A-02", "banco": "BBVA", "numero_cuenta": "123",
        "supervisor_nombre": "Ana", "supervisor_identificacion": "1098", "supervisor_cargo": "Instructora",
        "supervisor_correo": "ana@sena.edu.co", "supervisor_contacto": "310", "ciudad": "Vélez, Santander",
    }
    for clave, valor in textos.items():
        _dato(pagina, clave).fill(valor)

    pagina.locator("[data-accion-pago='agregar-nota']").click()
    pagina.locator("[data-nota-campo='numero_nota']").fill("451")
    pagina.locator("[data-nota-campo='fecha']").fill("2026-07-12")
    _guardar(pagina)
    pagina.locator(f"{PANEL} [data-dato-ir='grf-f-089']").click()
    pagina.locator("[data-accion-pago='agregar-rp']").click()
    for campo, valor in (("dependencia", "954642"), ("posicion_gasto", "C-1"), ("fuente", "Propios"),
                         ("recurso", "20")):
        pagina.locator(f"[data-rp-campo='{campo}']").fill(valor)
    pagina.get_by_role("button", name="Confirmar Valor del pago antes de IVA").click()

    pagina.get_by_role("heading", name="Los formatos están completos").wait_for()
    assert pagina.locator(f"{PANEL} .pago-dato").count() == 0
    with pagina.expect_download() as espera:
        pagina.locator("[data-accion-pago='descargar-todos']").click()
    assert espera.value.suggested_filename.endswith(".zip")
    assert not pagina.locator("#dialogo-confirmacion").is_visible()
