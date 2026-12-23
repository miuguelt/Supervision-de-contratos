"""Guardado, descarga y acceso directo del trámite de pago ante respuestas lentas o fallidas.

El navegador habla con las rutas reales de pagos; solo se controla cuándo llega cada
respuesta. No depende del expediente de muestra, así que también corre en la CI.
"""

from __future__ import annotations

import pytest

from tests.tier2.test_pagos_api import _cliente_pagos

pytestmark = pytest.mark.tier4

FACTURA = "[data-formato='comunicacion_obligacion'][data-campo='numero_factura']"


class ServidorDePagos:
    """Reenvía las peticiones a la aplicación real y puede retenerlas o hacerlas fallar."""

    def __init__(self, pagina) -> None:
        self.cliente, _repo, self.clave = _cliente_pagos()
        creado = self.cliente.post(f"/api/analisis/{self.clave}/pagos", json={"naturaleza": "bienes"})
        self.pago_id = creado.json()["tramite_creado_id"]
        self.retener: set[str] = set()
        self.falla_al_guardar = False
        self.retenidas: list = []
        self.descargas: list[str] = []
        pagina.route(f"**/api/analisis/{self.clave}/pagos**", self._atender)
        pagina.route(f"**/api/analisis/{self.clave}/pagos/**", self._atender)
        pagina.route("**/api/perfil-supervisor", self._atender)

    def _atender(self, ruta) -> None:
        metodo = ruta.request.method
        if "/formato/" in ruta.request.url or ruta.request.url.endswith("/formatos.zip"):
            self.descargas.append(ruta.request.url)
        if metodo == "PUT" and self.falla_al_guardar:
            ruta.fulfill(status=500, body="{}")
            return
        camino = "/api/" + ruta.request.url.split("/api/", 1)[1]
        r = self.cliente.request(metodo, camino, content=ruta.request.post_data_buffer)
        respuesta = {"status": r.status_code, "body": r.content, "headers": dict(r.headers)}
        if metodo in self.retener:
            self.retenidas.append((ruta, respuesta))
            return
        ruta.fulfill(**respuesta)

    def soltar(self) -> None:
        self.retener.clear()
        while self.retenidas:
            ruta, respuesta = self.retenidas.pop(0)
            ruta.fulfill(**respuesta)

    def guardado(self) -> dict:
        datos = self.cliente.get(f"/api/analisis/{self.clave}/pagos").json()
        return next(t["tramite"] for t in datos["tramites"] if t["tramite"]["identificador"] == self.pago_id)


# La página sirve los módulos en una ruta con versión: hay que usar la misma para compartir estado.
MODULO = """const base = document.querySelector("script[src$='/js/aplicacion.js']").src.replace('aplicacion.js', 'modulos/');"""


def _esperar(pagina, condicion, mensaje: str) -> None:
    for _ in range(100):
        if condicion():
            return
        pagina.wait_for_timeout(50)
    pytest.fail(mensaje)


@pytest.fixture
def pagos(pagina):
    servidor = ServidorDePagos(pagina)
    pagina.evaluate(
        "async (clave) => {" + MODULO + """
          const { estado } = await import(base + 'estado.js');
          estado.analisis = { identificador: clave, informe: {} };
        }""",
        servidor.clave,
    )
    return servidor


def _abrir(pagina, codigo: str) -> None:
    pagina.evaluate(
        "async (codigo) => {" + MODULO + """
          const nav = await import(base + 'navegacion.js');
          const pago = await import(base + 'pago.js');
          nav.mostrarVista('vista-pago');
          pago.abrirFormatoPago(codigo);
        }""",
        codigo,
    )


def test_lo_escrito_mientras_se_guarda_no_se_pierde(pagina, pagos) -> None:
    _abrir(pagina, "grf-f-089")
    pagina.locator(FACTURA).first.wait_for()
    pagos.retener = {"PUT"}
    pagina.locator(FACTURA).first.fill("FE-1")
    pagina.locator("[data-accion-pago='guardar']").first.click()
    _esperar(pagina, lambda: pagos.retenidas, "El guardado no salió.")
    pagina.locator(FACTURA).first.fill("FE-2")
    pagos.soltar()
    _esperar(
        pagina,
        lambda: pagos.guardado()["comunicacion_obligacion"]["numero_factura"] == "FE-2",
        "El último valor escrito no llegó al servidor.",
    )
    pagina.wait_for_timeout(200)
    assert pagina.locator(FACTURA).first.input_value() == "FE-2"


def test_si_el_guardado_falla_no_se_descarga_un_formato_viejo(pagina, pagos) -> None:
    _abrir(pagina, "grf-f-089")
    pagina.locator(FACTURA).first.wait_for()
    pagos.falla_al_guardar = True
    pagina.locator(FACTURA).first.fill("FE-NUEVA")
    pagina.locator("[data-descarga-directa='grf-f-089']").click()
    pagina.wait_for_function("document.getElementById('aviso-pago').textContent.includes('No se descargó')")
    assert pagos.descargas == []
    assert pagina.locator(FACTURA).first.input_value() == "FE-NUEVA"

    pagos.falla_al_guardar = False
    with pagina.expect_download() as espera:
        pagina.locator("[data-descarga-directa='grf-f-089']").click()
        pagina.locator("#confirmacion-aceptar").click()
    assert espera.value.url.endswith("/formato/grf-f-089")
    assert pagos.guardado()["comunicacion_obligacion"]["numero_factura"] == "FE-NUEVA"


def test_el_acceso_directo_llega_al_formato_aunque_los_pagos_tarden(pagina, pagos) -> None:
    pagos.retener = {"GET"}
    pagina.set_viewport_size({"width": 1280, "height": 500})
    _abrir(pagina, "grf-f-089")
    _esperar(pagina, lambda: pagos.retenidas, "La carga de pagos no salió.")
    pagina.wait_for_timeout(100)
    pagos.soltar()
    pagina.locator("#bloque-grf-f-089").wait_for()
    pagina.wait_for_function(
        """() => { const r = document.querySelector('#bloque-grf-f-089').getBoundingClientRect();
                   return r.top > -5 && r.top < 250; }""",
        timeout=5000,
    )
