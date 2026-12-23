"""Tier 4 — Interfaz del módulo 5. Entrega y vista pública móvil/escritorio."""

from __future__ import annotations

import io

import pytest
from PIL import Image
from pypdf import PdfReader

from tests.conftest import exigir_expediente_de_muestra

pytestmark = pytest.mark.tier4


def _crear_png_temporal(tmp_path, nombre: str = "evidencia.png") -> str:
    ruta = tmp_path / nombre
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (47, 107, 79)).save(buf, format="PNG")
    ruta.write_bytes(buf.getvalue())
    return str(ruta)


def test_entrega_supervisor_y_enlace_publico_en_interfaz(pagina, servidor, tmp_path) -> None:
    # 1. Analizar el ejemplo real para poblar los ítems del contrato
    exigir_expediente_de_muestra()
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

    # 8. Aplicar una adición y comprobar que la entrega y el reporte la consolidan
    fuente_qr = pagina.get_attribute("#entrega-qr-img", "src") or ""
    clave = fuente_qr.split("/api/analisis/")[1].split("/")[0]
    primer_item = pagina.evaluate(
        """async (clave) => {
            const r = await fetch(`/api/analisis/${clave}/entrega`);
            const d = await r.json();
            const e = (d.verificacion.elementos || []).find((x) => x.origen_item === 'contrato');
            return { descripcion: e.descripcion, numero: e.numero, unidad: e.unidad,
                     contratado: e.cantidad_contratada };
        }""",
        clave,
    )
    respuesta = pagina.evaluate(
        """async ([clave, item]) => {
            const r = await fetch(`/api/analisis/${clave}/modificacion/aplicar`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    detalle: {
                        activa: true,
                        tipo: 'adicion_valor',
                        estado_tramite: 'formalizada',
                        area_solicitante: 'Coordinación académica',
                        necesidad_tecnica: 'Ampliar la dotación del Centro.',
                        items: [{ numero: item.numero, descripcion: item.descripcion,
                                  unidad: item.unidad || 'UND', cantidad_modificada: '2',
                                  valor_unitario: '10000' }],
                    },
                    fecha_corte: '2026-12-05',
                }),
            });
            return r.status;
        }""",
        [clave, primer_item],
    )
    assert respuesta == 200

    pagina.click(".nav-vista[data-vista-destino='vista-dashboard']")
    pagina.click(".nav-vista[data-vista-destino='vista-entrega']")
    pagina.wait_for_function(
        "() => document.querySelector('#entrega-lista')?.innerText.includes('Con adición')"
    )
    tarjeta_adicion = pagina.locator("#entrega-lista .entrega-tarjeta", has_text="Con adición").first
    texto_tarjeta = tarjeta_adicion.inner_text()
    assert "Total a entregar" in texto_tarjeta
    assert "Contrato inicial" in texto_tarjeta
    assert "Contrato + adición" in texto_tarjeta

    # El filtro deja ver solo lo que entró por modificación.
    pagina.click("[data-entrega-filtro='con_adicion']")
    pagina.wait_for_function(
        "() => document.querySelectorAll('#entrega-lista .entrega-tarjeta').length === 1"
    )
    pagina.click("[data-entrega-filtro='todos']")

    contexto_rep = pagina.context.browser.new_context(viewport={"width": 1280, "height": 900})
    try:
        pag_rep = contexto_rep.new_page()
        pag_rep.goto(
            f"{servidor}/api/analisis/{clave}/entrega/reporte", wait_until="domcontentloaded"
        )
        cuerpo = pag_rep.inner_text("body")
        assert "Alcance contratado y sus adiciones" in cuerpo
        assert "Unidades agregadas por adiciones" in cuerpo
        assert "Total contratado" in cuerpo
        assert not pag_rep.evaluate(
            "() => document.documentElement.scrollWidth > window.innerWidth"
        )

        # El selector de alcance navegaba en `change`: con teclado, cada flecha disparaba una
        # recarga y era imposible recorrer la lista. Ahora navega el botón «Aplicar».
        url_antes = pag_rep.url
        pag_rep.focus("#selector-alcance")
        pag_rep.keyboard.press("ArrowDown")
        pag_rep.keyboard.press("ArrowDown")
        pag_rep.wait_for_timeout(250)
        assert pag_rep.url == url_antes

        # El botón «Volver» llamaba `window.close()` y además hacía `history.back()`.
        assert pag_rep.get_attribute("#enlace-volver-reporte", "href") == "/#/entrega"

        # Toda tabla del acta se anuncia con su rótulo y sus columnas.
        assert pag_rep.evaluate(
            """() => Array.from(document.querySelectorAll('.hoja table')).every(
                (t) => (t.querySelector('caption')?.textContent || '').trim().length > 10
                    && Array.from(t.querySelectorAll('thead th')).every(
                        (th) => th.getAttribute('scope') === 'col'
                    )
            )"""
        )

        # La vista por defecto agrupa en secciones y muestra la foto dentro de la fila.
        assert (
            pag_rep.evaluate(
                "() => document.querySelectorAll('.grupo-elementos').length"
            )
            >= 2
        )
        assert (
            pag_rep.evaluate(
                "() => document.querySelectorAll('.tabla-detalle .evidencia-miniatura img').length"
            )
            >= 2
        )

        # La tabla corrida (`grupo=todos`) conserva 7 columnas esenciales (9 con desglose)
        # incluyendo la columna Evidencia en la misma fila del ítem.
        lista_corrida = pag_rep.context.new_page()
        try:
            lista_corrida.goto(
                f"{servidor}/api/analisis/{clave}/entrega/reporte?grupo=todos",
                wait_until="domcontentloaded",
            )
            assert (
                lista_corrida.evaluate(
                    "() => document.querySelectorAll('.tabla-detalle thead th').length"
                )
                == 7
            )
        finally:
            lista_corrida.close()

        con_desglose = pag_rep.context.new_page()
        try:
            con_desglose.goto(
                f"{servidor}/api/analisis/{clave}/entrega/reporte?grupo=todos&columnas=completo",
                wait_until="domcontentloaded",
            )
            assert (
                con_desglose.evaluate(
                    "() => document.querySelectorAll('.tabla-detalle thead th').length"
                )
                == 9
            )
        finally:
            con_desglose.close()

        # El acta impresa reparte sus filas en más de una página y cada una repite el
        # encabezado de columnas. Se comprueba sobre el PDF real, no sobre el CSS.
        pdf = pag_rep.pdf(format="A4", print_background=False)
        lector = PdfReader(io.BytesIO(pdf))
        assert len(lector.pages) >= 2
        paginas_con_encabezado = sum(
            1 for hoja in lector.pages if "Pendiente" in (hoja.extract_text() or "")
        )
        assert paginas_con_encabezado >= 2, "el encabezado no se repitió al paginar"

        # El selector de grupo en el reporte filtra y oculta firmas en «por_entregar».
        solo_pend = pag_rep.context.new_page()
        try:
            solo_pend.goto(
                f"{servidor}/api/analisis/{clave}/entrega/reporte?grupo=por_entregar",
                wait_until="domcontentloaded",
            )
            assert solo_pend.locator(".firmas").count() == 0
            assert "Ítems en este grupo" in solo_pend.inner_text("body")
            assert not solo_pend.evaluate(
                "() => document.documentElement.scrollWidth > window.innerWidth"
            )
        finally:
            solo_pend.close()
    finally:
        contexto_rep.close()


def test_entrega_movil_camara_multifoto_parciales_firma_y_reporte(pagina, servidor, tmp_path) -> None:
    # 1. Analizar ejemplo y activar enlace público
    exigir_expediente_de_muestra()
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


def test_entrega_movil_responsividad_tira_previa_galeria_y_respaldo_camara(
    pagina, servidor, tmp_path
) -> None:
    # 1. Analizar ejemplo y activar enlace público
    exigir_expediente_de_muestra()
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

    # Verificar vista del supervisor en celular (390px) y tableta (768px) sin desbordamiento
    for ancho, alto in ((390, 844), (768, 1024), (1440, 900)):
        pagina.set_viewport_size({"width": ancho, "height": alto})
        assert not pagina.evaluate(
            "() => document.documentElement.scrollWidth > window.innerWidth"
        )

    pagina.click("#entrega-btn-toggle-enlace")
    pagina.wait_for_selector("#entrega-enlace-caja:not([hidden])", timeout=10000)
    url_publica = pagina.input_value("#entrega-enlace-url")

    # 2. Caso con permiso de cámara bloqueado (NotAllowedError) -> muestra guía y respaldo funcional
    contexto_negado = pagina.context.browser.new_context(viewport={"width": 320, "height": 568})
    contexto_negado.add_init_script(
        """
        (() => {
          Object.defineProperty(navigator, 'mediaDevices', {
            configurable: true,
            value: {
              getUserMedia: async () => {
                const err = new Error('Permiso denegado');
                err.name = 'NotAllowedError';
                throw err;
              },
            },
          });
        })();
        """
    )
    try:
        pag_neg = contexto_negado.new_page()
        pag_neg.goto(url_publica, wait_until="networkidle")
        pag_neg.wait_for_selector("#pub-contenido:not([hidden])", timeout=10000)
        assert not pag_neg.evaluate(
            "() => document.documentElement.scrollWidth > window.innerWidth"
        )

        # Confirmar nombre con botón "Listo"
        pag_neg.fill("#pub-verificador-nombre", "Sofía Campo")
        pag_neg.click("#pub-btn-confirmar-nombre")
        pag_neg.wait_for_selector("#pub-ident-resumen:not([hidden])", timeout=5000)

        # Abrir modal de cámara -> detecta NotAllowedError y muestra botón Reintentar + cámara nativa
        primera_neg = pag_neg.locator("#pub-lista .entrega-tarjeta").first
        primera_neg.get_by_role("button", name="Tomar fotos").click()
        pag_neg.wait_for_selector("#modal-camara-entrega:not([hidden])", timeout=5000)
        pag_neg.wait_for_selector("#camara-btn-reintentar:not([hidden])", timeout=5000)
        assert "bloqueó" in pag_neg.inner_text("#camara-estado").lower()

        # Subir 2 fotos por el respaldo nativo (de una en una, como en cámara móvil) -> se previsualizan primero en la tira antes de guardar
        foto1 = _crear_png_temporal(tmp_path, "nativa_1.png")
        foto2 = _crear_png_temporal(tmp_path, "nativa_2.png")
        pag_neg.locator("#camara-input-nativa").set_input_files(foto1)
        pag_neg.wait_for_function(
            "() => document.querySelectorAll('#camara-tira .camara-tira__item').length === 1",
            timeout=5000,
        )
        pag_neg.locator("#camara-input-nativa").set_input_files(foto2)
        pag_neg.wait_for_function(
            "() => document.querySelectorAll('#camara-tira .camara-tira__item').length === 2",
            timeout=5000,
        )

        # Ampliar una miniatura de la tira antes de subir y verificar visor previo
        pag_neg.locator("#camara-tira .camara-tira__vista").first.click()
        pag_neg.wait_for_selector("#modal-visor-captura:not([hidden])", timeout=5000)
        assert "1 de 2" in pag_neg.inner_text("#modal-visor-captura-contador")
        pag_neg.click("#modal-visor-captura-sig")
        assert "2 de 2" in pag_neg.inner_text("#modal-visor-captura-contador")
        pag_neg.click("#modal-visor-captura-cerrar")

        # Guardar fotos y verificar en la pestaña "Fotos (2)" + visor carrusel
        pag_neg.click("#camara-btn-guardar")
        pag_neg.wait_for_function(
            "() => document.querySelectorAll('#pub-lista .entrega-tarjeta:first-child .entrega-miniatura img').length === 2",
            timeout=15000,
        )

        # Verificar a 390x844 que la barra inferior, tarjetas y touch targets cumplan altura >= 42px
        pag_neg.set_viewport_size({"width": 390, "height": 844})
        assert not pag_neg.evaluate(
            "() => document.documentElement.scrollWidth > window.innerWidth"
        )
        alturas_ok = pag_neg.evaluate(
            """
            () => {
              const btns = Array.from(document.querySelectorAll('#pub-lista .entrega-tarjeta:first-child .entrega-acciones-movil button'));
              return btns.length >= 3 && btns.every((b) => b.getBoundingClientRect().height >= 42);
            }
            """
        )
        assert alturas_ok

        pag_neg.click("#pub-tab-fotos")
        pag_neg.wait_for_selector("#pub-panel-fotos:not([hidden])", timeout=5000)
        pag_neg.locator("#pub-fotos-lista .entrega-miniatura__btn").first.click()
        pag_neg.wait_for_selector("#pub-modal-foto:not([hidden])", timeout=5000)
        assert "1 de 2" in pag_neg.inner_text("#pub-modal-foto-contador")
        pag_neg.click("#pub-modal-foto-sig")
        assert "2 de 2" in pag_neg.inner_text("#pub-modal-foto-contador")
        pag_neg.click("#pub-cerrar-modal-foto")
    finally:
        contexto_negado.close()

    # 3. Verificar en 390x844 con cámara activa que visor, tira y botón Guardar quepan en viewport
    contexto_cam = pagina.context.browser.new_context(viewport={"width": 390, "height": 844})
    contexto_cam.add_init_script(
        """
        (() => {
          const crearFlujo = () => {
            const c = document.createElement('canvas');
            c.width = 640;
            c.height = 480;
            const ctx = c.getContext('2d');
            ctx.fillStyle = '#2f6b4f';
            ctx.fillRect(0, 0, 640, 480);
            return c.captureStream(10);
          };
          Object.defineProperty(navigator, 'mediaDevices', {
            configurable: true,
            value: { getUserMedia: async () => crearFlujo() },
          });
        })();
        """
    )
    try:
        pag_cam = contexto_cam.new_page()
        pag_cam.goto(url_publica, wait_until="networkidle")
        pag_cam.wait_for_selector("#pub-contenido:not([hidden])", timeout=10000)
        pag_cam.fill("#pub-verificador-nombre", "Carlos Verificador")
        pag_cam.locator("#pub-lista .entrega-tarjeta").first.locator(".entrega-btn-camara").click()
        pag_cam.wait_for_selector("#modal-camara-entrega:not([hidden])", timeout=5000)
        pag_cam.wait_for_function(
            "() => document.querySelector('#camara-video')?.srcObject != null",
            timeout=5000,
        )
        pag_cam.click("#camara-btn-disparar")
        pag_cam.wait_for_selector("#camara-tira .camara-tira__item", timeout=5000)

        pie_visible = pag_cam.evaluate(
            """
            () => {
              const tira = document.querySelector('#camara-tira')?.getBoundingClientRect();
              const guardar = document.querySelector('#camara-btn-guardar')?.getBoundingClientRect();
              if (!tira || !guardar) return false;
              return tira.bottom <= window.innerHeight + 2 && guardar.bottom <= window.innerHeight + 2;
            }
            """
        )
        assert pie_visible
    finally:
        contexto_cam.close()


def test_la_descripcion_de_cada_elemento_es_prosa_y_no_encabezado(pagina, servidor) -> None:
    """La descripción extensa de un elemento es prosa, no un encabezado.

    El párrafo queda justificado con separación silábica en cualquier ancho, y su
    región ocupa el interior completo de la tarjeta: en celular la insignia de estado
    sube a su propio renglón en lugar de robarle la columna al texto. La banda de
    cifras baja a dos columnas en tarjetas angostas. En ningún caso el encabezado
    puede contener el párrafo completo.
    """
    exigir_expediente_de_muestra()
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

    lectura = r"""() => {
        const encabezados = Array.from(document.querySelectorAll('#pub-lista h3')).map((h) =>
            (h.textContent || '').trim().split(/\s+/).filter(Boolean).length
        );
        const parrafos = Array.from(
            document.querySelectorAll('#pub-lista p.entrega-tarjeta__descripcion')
        ).map((p) => {
            const estilo = getComputedStyle(p);
            const tarjeta = p.closest('.entrega-tarjeta');
            const estiloTarjeta = getComputedStyle(tarjeta);
            // clientWidth ya excluye los bordes; solo falta descontar el relleno.
            const interiorTarjeta = tarjeta.clientWidth
                - parseFloat(estiloTarjeta.paddingLeft)
                - parseFloat(estiloTarjeta.paddingRight);
            return {
                clase: p.className,
                alineacion: estilo.textAlign,
                division: estilo.hyphens,
                anchoRegion: p.closest('.entrega-tarjeta__info').clientWidth,
                interiorTarjeta,
            };
        });
        const cifras = Array.from(
            document.querySelectorAll('#pub-lista .entrega-metricas-grid')
        ).map((g) => getComputedStyle(g).gridTemplateColumns
            .trim()
            .split(/\s+/)
            .filter((v) => parseFloat(v) > 0).length);
        return { encabezados, parrafos, cifras };
    }"""

    for ancho, columnas_cifras in ((1280, 3), (390, 2)):
        contexto = pagina.context.browser.new_context(viewport={"width": ancho, "height": 900})
        try:
            pag = contexto.new_page()
            pag.goto(url_publica, wait_until="domcontentloaded")
            pag.wait_for_selector("#pub-lista .entrega-tarjeta", timeout=10000)
            pag.wait_for_timeout(150)
            datos = pag.evaluate(lectura)

            assert datos["encabezados"], "La vista pública no mostró elementos."
            for palabras in datos["encabezados"]:
                assert palabras <= 20, (
                    f"Un encabezado de la vista pública tiene {palabras} palabras: "
                    "la descripción larga debe ir en un párrafo con la clase «prosa»."
                )

            assert datos["parrafos"], "Ningún elemento expuso su descripción como prosa."
            for parrafo in datos["parrafos"]:
                assert "prosa" in parrafo["clase"]
                assert parrafo["alineacion"] == "justify"
                assert parrafo["division"] == "auto"
                if parrafo["interiorTarjeta"] <= 480:
                    # Tarjeta angosta: las insignias se apilan y el texto toma todo el ancho.
                    assert parrafo["anchoRegion"] >= parrafo["interiorTarjeta"] - 1, (
                        f"A {ancho} px la descripción solo dispone de "
                        f"{parrafo['anchoRegion']} px dentro de una tarjeta de "
                        f"{parrafo['interiorTarjeta']} px de interior: la insignia de "
                        "estado le está robando la columna."
                    )

            assert datos["cifras"], "Ningún elemento mostró su banda de cifras."
            for columnas in datos["cifras"]:
                assert columnas == columnas_cifras, (
                    f"A {ancho} px la banda de cifras tiene {columnas} columnas y se "
                    f"esperaban {columnas_cifras}."
                )
        finally:
            contexto.close()
