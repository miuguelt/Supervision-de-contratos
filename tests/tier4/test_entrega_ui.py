"""Tier 4 — Interfaz del módulo 5. Entrega y vista pública móvil/escritorio."""

from __future__ import annotations

import io

import pytest
from PIL import Image

pytestmark = pytest.mark.tier4


def _crear_png_temporal(tmp_path, nombre: str = "evidencia.png") -> str:
    ruta = tmp_path / nombre
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (47, 107, 79)).save(buf, format="PNG")
    ruta.write_bytes(buf.getvalue())
    return str(ruta)


def test_entrega_supervisor_y_enlace_publico_en_interfaz(pagina, servidor, tmp_path) -> None:
    # 1. Analizar el ejemplo real para poblar los ítems del contrato
    pagina.click(".nav-vista[data-vista-destino='vista-cargar']")
    pagina.wait_for_selector("#vista-cargar:not([hidden])", timeout=10000)
    pagina.click("#boton-ejemplo")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=180000)
    pagina.click(".nav-vista[data-vista-destino='vista-analizar']")
    pagina.wait_for_selector("#vista-analizar:not([hidden])", timeout=10000)
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached", timeout=180000)

    # 2. Ir a 5. Entrega y verificar elementos precargados
    pagina.click(".nav-vista[data-vista-destino='vista-entrega']")
    pagina.wait_for_selector("#vista-entrega:not([hidden])", timeout=10000)
    pagina.wait_for_selector("#entrega-contenido:not([hidden])", timeout=10000)
    pagina.wait_for_selector("#entrega-lista .entrega-tarjeta", timeout=10000)

    # 3. Agregar un elemento manual (4 estados: vacío, válido)
    pagina.click("#entrega-btn-mostrar-nuevo")
    pagina.wait_for_selector("#entrega-form-nuevo:not([hidden])", timeout=5000)
    pagina.fill("#entrega-nuevo-descripcion", "Certificado de calibración en campo")
    pagina.fill("#entrega-nuevo-unidad", "DOC")
    pagina.fill("#entrega-nuevo-cantidad", "1")
    pagina.click("#entrega-btn-guardar-nuevo")
    pagina.wait_for_function(
        "() => document.querySelector('#entrega-lista')?.innerText.includes('Certificado de calibración en campo')"
    )

    # 4. Chulear primer elemento y subir foto desde supervisor
    primera_tarjeta = pagina.locator("#entrega-lista .entrega-tarjeta").first
    primera_tarjeta.locator(".entrega-chulo").click()
    pagina.wait_for_function(
        "() => document.querySelector('#entrega-lista .entrega-tarjeta .entrega-chulo')?.classList.contains('entrega-chulo--activo')"
    )
    ruta_foto = _crear_png_temporal(tmp_path, "foto_supervisor.png")
    primera_tarjeta.locator("input[type='file']").set_input_files(ruta_foto)
    pagina.wait_for_selector("#entrega-lista .entrega-miniatura img", timeout=15000)

    # 5. Activar enlace público
    pagina.click("#entrega-btn-toggle-enlace")
    pagina.wait_for_selector("#entrega-enlace-caja:not([hidden])", timeout=10000)
    url_publica = pagina.input_value("#entrega-enlace-url")
    assert "/verificar/" in url_publica

    # 6. Abrir el enlace público en vista móvil (390px) y desktop (1440px), sin desbordamiento
    contexto_pub = pagina.context.browser.new_context(viewport={"width": 390, "height": 844})
    try:
        pag_pub = contexto_pub.new_page()
        pag_pub.goto(url_publica, wait_until="networkidle")
        pag_pub.wait_for_selector("#pub-contenido:not([hidden])", timeout=10000)
        pag_pub.wait_for_selector("#pub-lista .entrega-tarjeta", timeout=10000)

        desborde_movil = pag_pub.evaluate(
            "() => document.documentElement.scrollWidth > window.innerWidth"
        )
        assert not desborde_movil

        # Intentar chulear sin nombre -> muestra aviso de validación
        segunda_pub = pag_pub.locator("#pub-lista .entrega-tarjeta").nth(1)
        segunda_pub.locator(".entrega-chulo").click()
        assert "nombre" in pag_pub.inner_text("#pub-aviso-general").lower()

        # Ingresar nombre, chulear segundo elemento y usar respaldo de input nativo (sin .pdf)
        pag_pub.fill("#pub-verificador-nombre", "Carlos Bodega")
        segunda_pub.locator(".entrega-chulo").click()
        pag_pub.wait_for_function(
            "() => document.querySelectorAll('#pub-lista .entrega-chulo--activo').length >= 2"
        )
        input_nativo = segunda_pub.locator("input.entrega-input-camara-nativa")
        assert input_nativo.get_attribute("accept") == "image/*"
        assert input_nativo.get_attribute("capture") == "environment"

        ruta_foto_pub = _crear_png_temporal(tmp_path, "foto_bodega.png")
        input_nativo.set_input_files(ruta_foto_pub)
        pag_pub.wait_for_selector(
            "#pub-lista .entrega-tarjeta:nth-child(2) .entrega-miniatura img",
            timeout=15000,
        )
    finally:
        contexto_pub.close()

    # 7. Refrescar en vista del supervisor y verificar QR + evidencia pública
    pagina.click(".nav-vista[data-vista-destino='vista-dashboard']")
    pagina.click(".nav-vista[data-vista-destino='vista-entrega']")
    pagina.wait_for_selector("#entrega-qr-caja:not([hidden])", timeout=10000)
    assert "/qr.svg" in (pagina.get_attribute("#entrega-qr-img", "src") or "")
    pagina.wait_for_function(
        "() => document.querySelector('#entrega-lista')?.innerText.includes('Carlos Bodega')"
    )
    desborde_desk = pagina.evaluate(
        "() => document.documentElement.scrollWidth > window.innerWidth"
    )
    assert not desborde_desk


def test_entrega_movil_camara_multifoto_parciales_firma_y_reporte(pagina, servidor, tmp_path) -> None:
    # 1. Analizar ejemplo y activar enlace público
    pagina.click(".nav-vista[data-vista-destino='vista-cargar']")
    pagina.wait_for_selector("#vista-cargar:not([hidden])", timeout=10000)
    pagina.click("#boton-ejemplo")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=180000)
    pagina.click(".nav-vista[data-vista-destino='vista-analizar']")
    pagina.wait_for_selector("#vista-analizar:not([hidden])", timeout=10000)
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached", timeout=180000)

    pagina.click(".nav-vista[data-vista-destino='vista-entrega']")
    pagina.wait_for_selector("#entrega-contenido:not([hidden])", timeout=10000)
    pagina.wait_for_selector("#entrega-lista .entrega-tarjeta", timeout=10000)
    pagina.click("#entrega-btn-toggle-enlace")
    pagina.wait_for_selector("#entrega-enlace-caja:not([hidden])", timeout=10000)
    url_publica = pagina.input_value("#entrega-enlace-url")

    # 2. Abrir en móvil 390x844 con getUserMedia conectado a un flujo de video real de canvas
    contexto_pub = pagina.context.browser.new_context(viewport={"width": 390, "height": 844})
    contexto_pub.add_init_script(
        """
        (() => {
          const crearFlujoPrueba = () => {
            const c = document.createElement('canvas');
            c.width = 640;
            c.height = 480;
            const ctx = c.getContext('2d');
            ctx.fillStyle = '#1f6f8b';
            ctx.fillRect(0, 0, 640, 480);
            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold 32px sans-serif';
            ctx.fillText('EVIDENCIA CAMARA MOVIL', 80, 240);
            return c.captureStream(10);
          };
          Object.defineProperty(navigator, 'mediaDevices', {
            configurable: true,
            value: {
              getUserMedia: async () => crearFlujoPrueba(),
            },
          });
        })();
        """
    )
    try:
        pag_pub = contexto_pub.new_page()
        pag_pub.goto(url_publica, wait_until="networkidle")
        pag_pub.wait_for_selector("#pub-contenido:not([hidden])", timeout=10000)
        pag_pub.fill("#pub-verificador-nombre", "Laura Almacén")

        primera = pag_pub.locator("#pub-lista .entrega-tarjeta").first
        # Abrir cámara en vivo, tomar 3 fotos seguidas, descartar 1 y guardar 2
        primera.get_by_role("button", name="Tomar fotos").click()
        pag_pub.wait_for_selector("#modal-camara-entrega:not([hidden])", timeout=5000)
        pag_pub.wait_for_function(
            "() => document.querySelector('#camara-video')?.srcObject != null",
            timeout=5000,
        )
        for _ in range(3):
            pag_pub.click("#camara-btn-disparar")
        pag_pub.wait_for_function(
            "() => document.querySelectorAll('#camara-tira .camara-tira__item').length === 3",
            timeout=5000,
        )
        pag_pub.locator("#camara-tira .entrega-miniatura__borrar").first.click()
        pag_pub.wait_for_function(
            "() => document.querySelectorAll('#camara-tira .camara-tira__item').length === 2",
            timeout=5000,
        )
        pag_pub.click("#camara-btn-guardar")
        pag_pub.wait_for_function(
            "() => document.querySelectorAll('#pub-lista .entrega-tarjeta:first-child .entrega-miniatura img').length === 2",
            timeout=15000,
        )

        # Registrar entrega parcial de 1 unidad en Recibida #1 (o mitad de lo contratado)
        # Se usa la segunda tarjeta si la primera tiene cantidad 1, o se busca una con cantidad >= 2
        tarjeta_parcial = pag_pub.locator("#pub-lista .entrega-tarjeta").first
        tarjeta_parcial.get_by_role("button", name="± Parcial").click()
        pag_pub.wait_for_selector(
            "#pub-lista .entrega-tarjeta:first-child .entrega-parcial-panel:not([hidden])",
            timeout=5000,
        )
        tarjeta_parcial.locator(".entrega-stepper input[type='number']").fill("1")
        pag_pub.once("dialog", lambda d: d.accept())
        tarjeta_parcial.get_by_role("button", name="Guardar cantidad en esta recibida").click()
        pag_pub.wait_for_function(
            "() => document.querySelector('#pub-lista .entrega-tarjeta:first-child')?.innerText.includes('En esta recibida: +1')",
            timeout=10000,
        )

        # Finalizar Recibida #1 con firma táctil trazada en el canvas
        pag_pub.click("#pub-btn-finalizar-recibida")
        pag_pub.wait_for_selector("#modal-finalizar-recibida:not([hidden])", timeout=5000)
        pag_pub.fill("#fin-numero-remision", "REM-2026-01")

        canvas_el = pag_pub.locator("#fin-canvas-recibe")
        canvas_el.scroll_into_view_if_needed()
        canvas_box = canvas_el.bounding_box()
        assert canvas_box is not None
        pag_pub.mouse.move(canvas_box["x"] + 30, canvas_box["y"] + 45)
        pag_pub.mouse.down()
        pag_pub.mouse.move(canvas_box["x"] + 120, canvas_box["y"] + 75, steps=5)
        pag_pub.mouse.up()

        pag_pub.click("#fin-btn-confirmar")
        pag_pub.wait_for_selector("#pub-panel-recibidas:not([hidden])", timeout=10000)
        assert "Recibida #1" in pag_pub.inner_text("#pub-recibidas-lista")

        # Abrir el reporte imprimible de Recibida #1 y verificar firma incrustada
        href_rep = pag_pub.locator("#pub-recibidas-lista a", has_text="Ver / Imprimir reporte").first.get_attribute("href")
        assert href_rep
        pag_rep = contexto_pub.new_page()
        pag_rep.goto(f"{servidor}{href_rep}", wait_until="networkidle")
        assert "Reporte de recibida #1" in pag_rep.content()
        assert pag_rep.locator(".firma-caja__imagen").count() >= 1
        pag_rep.close()

        # Volver a Elementos y registrar Recibida #2 (completar el resto del primer elemento)
        pag_pub.click("#pub-tab-elementos")
        pag_pub.wait_for_selector("#pub-panel-elementos:not([hidden])", timeout=5000)
        pag_pub.locator("#pub-lista .entrega-tarjeta").first.locator(".entrega-chulo").click()
        pag_pub.wait_for_function(
            "() => document.querySelector('#pub-lista .entrega-tarjeta:first-child .entrega-chulo')?.classList.contains('entrega-chulo--activo')",
            timeout=10000,
        )
        pag_pub.click("#pub-btn-finalizar-recibida")
        pag_pub.wait_for_selector("#modal-finalizar-recibida:not([hidden])", timeout=5000)
        pag_pub.click("#fin-btn-confirmar")
        pag_pub.wait_for_function(
            "() => document.querySelector('#pub-tab-recibidas')?.innerText.includes('(2)')",
            timeout=10000,
        )

        desborde_movil = pag_pub.evaluate(
            "() => document.documentElement.scrollWidth > window.innerWidth"
        )
        assert not desborde_movil
    finally:
        contexto_pub.close()
