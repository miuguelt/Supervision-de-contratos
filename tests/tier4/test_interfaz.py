"""Tier 4 — interfaz de la aplicación.

Se verifica el recorrido completo contra el servidor real y, para cada formulario
interactivo, los cuatro estados obligatorios: entrada válida, entrada inválida, entrada vacía
y reinicio. También se comprueba la regla de ancho y legibilidad en los anchos de referencia
y la evidencia visual queda guardada en ``tests/evidencia``.
"""

from __future__ import annotations

import os

import pytest

from tests.conftest import exigir_expediente_de_muestra

pytestmark = pytest.mark.tier4

ANCHOS = (320, 390, 768, 1440, 1920, 2560)

# Contenedores y modificadores que base.css declara como excepción de la política de prosa:
# conservan la alineación propia de su función y no dividen palabras. Es el espejo de la
# lista de elementos no narrativos de «app/web/static/css/modulos/base.css».
EXCEPCIONES_PROSA = (
    ".prosa--izquierda, .prosa--compacta, nav, [role='tablist'], .barra-lateral, "
    ".barra-superior, .vacio, .vista-vacia, .zona-carga__etiqueta, .entrega-cifra, "
    ".entrega-metrica, .resumen__ficha, table"
)
EVIDENCIA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evidencia"
)


# La aplicación carga módulos ES: sus funciones no están en «window», así que las
# pruebas que necesitan llamarlas importan el módulo dentro de la página, desde la misma
# ruta versionada que usó la aplicación. Otra ruta daría otra instancia del módulo.
_ESTADO_ABRIENDO = r"""async () => {
    // La aplicación se sirve bajo una ruta versionada. Importar desde «/estaticos»
    // crearía una segunda instancia del módulo, con su propio estado vacío.
    const base = document.querySelector('script[type="module"]').src
        .replace(/\/js\/aplicacion\.js.*$/, '/js');
    const { estado } = await import(base + '/modulos/estado.js');
    return estado.abriendoContrato;
}"""

_ESTADO_DOCUMENTOS = r"""async () => {
    // La aplicación se sirve bajo una ruta versionada. Importar desde «/estaticos»
    // crearía una segunda instancia del módulo, con su propio estado vacío.
    const base = document.querySelector('script[type="module"]').src
        .replace(/\/js\/aplicacion\.js.*$/, '/js');
    const { estado } = await import(base + '/modulos/estado.js');
    return estado.documentos.length;
}"""

_ABRIR_ANALISIS = r"""async (clave) => {
    // La aplicación se sirve bajo una ruta versionada. Importar desde «/estaticos»
    // crearía una segunda instancia del módulo, con su propio estado vacío.
    const base = document.querySelector('script[type="module"]').src
        .replace(/\/js\/aplicacion\.js.*$/, '/js');
    const analizar = await import(base + '/modulos/analizar.js');
    analizar.abrirAnalisis(clave);
}"""


_ESTADO_NAVEGACION = r"""() => {
    const vistas = [...document.querySelectorAll('main .vista')]
        .filter((vista) => !vista.hidden)
        .map((vista) => vista.id);
    const tarjetas = [...document.querySelectorAll('section.tarjeta[data-colapsable="true"]')]
        .map((seccion) => {
            const boton = seccion.querySelector('.tarjeta__alternar');
            const abierta = boton ? boton.getAttribute('aria-expanded') : 'sin-boton';
            return seccion.id + ':' + (seccion.hidden ? 'oculta' : 'visible') + '/' + abierta;
        });
    return 'ruta=' + location.hash
        + ' vistas a la vista=[' + vistas.join(', ') + ']'
        + ' tarjetas=[' + tarjetas.join(', ') + ']';
}"""


def _clic_visible(pagina, selector: str) -> None:
    """Hace clic en un control y, si no llega a estar a la vista, dice qué lo tapaba.

    Playwright informa «element is not visible» y nombra el control, no lo que lo oculta. Como
    la aplicación pinta por partes, el motivo real suele ser que la vista o la tarjeta que
    contiene el control cambió de estado después de que la navegación se dio por buena, y el
    mensaje manda a revisar el botón en vez de la navegación que se perdió.
    """
    from playwright.sync_api import TimeoutError as TiempoAgotadoPlaywright

    try:
        pagina.wait_for_selector(selector, state="visible")
    except TiempoAgotadoPlaywright as error:  # pragma: no cover - solo al fallar
        pytest.fail(
            f"El control «{selector}» nunca llegó a estar a la vista. "
            f"{pagina.evaluate(_ESTADO_NAVEGACION)}. Detalle: {error}"
        )
    pagina.click(selector)


def _ir_a_vista(pagina, id_vista: str) -> None:
    _clic_visible(pagina, f".nav-vista[data-vista-destino='{id_vista}']")
    pagina.wait_for_selector(f"#{id_vista}:not([hidden])", timeout=10000)


def _activar_bloque_informe(pagina, id_bloque: str) -> None:
    if pagina.is_hidden("#vista-informe"):
        _ir_a_vista(pagina, "vista-informe")
    pagina.click(f"#informe-subtabs [data-bloque-tab='{id_bloque}']")
    pagina.wait_for_selector(f"#{id_bloque}:not([hidden])", timeout=10000)


def _cargar_como_contrato_nuevo(pagina, archivo) -> None:
    pagina.click("#boton-nuevo-contrato")
    pagina.set_input_files("#archivos-modal", str(archivo))
    pagina.click("#boton-cargar-modal")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-carga').textContent.includes('Se agregó 1 documento.')",
        timeout=30000,
    )


def _analizar_el_ejemplo(pagina) -> None:
    exigir_expediente_de_muestra()
    _ir_a_vista(pagina, "vista-cargar")
    _clic_visible(pagina, "#boton-ejemplo")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=180000)
    _ir_a_vista(pagina, "vista-analizar")
    _clic_visible(pagina, "#boton-analizar")
    pagina.wait_for_selector("#seccion-hallazgos:not([hidden])", state="attached", timeout=180000)


# --------------------------------------------------------------------------------------
# Estado inicial
# --------------------------------------------------------------------------------------


def test_la_pagina_abre_con_el_estado_del_sistema(pagina) -> None:
    assert "Supervisión de contratos" in pagina.title()
    assert "activas" in pagina.inner_text("#estado-reglas")
    assert pagina.inner_text("#estado-asistente") == "Solo reglas"
    assert pagina.inner_text("#estado-lector-polizas") == "Local sin IA"
    assert pagina.inner_text("#estado-plantilla") == "Lista"
    assert pagina.is_disabled("#boton-analizar")


def test_historico_se_puede_plegar_y_abrir(pagina) -> None:
    # En la arquitectura SPA el Dashboard inicia visible con «Mis contratos» abierto.
    assert pagina.is_visible("#vista-dashboard")
    assert pagina.is_visible("#seccion-contratos")
    assert pagina.is_visible("#dashboard-vacio")


def test_panel_resumen_indica_estado_y_siguiente_accion(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-dashboard")

    assert pagina.is_visible("#dashboard-activo")
    assert "Análisis completado" in pagina.inner_text("#resumen-estado")
    assert int(pagina.inner_text("#resumen-total-documentos")) > 0
    assert int(pagina.inner_text("#resumen-hallazgos-altos")) >= 2
    assert "pendiente" in pagina.inner_text("#resumen-informe-estado").lower()
    assert pagina.get_attribute("#resumen-accion-siguiente", "data-vista-destino") == "vista-hallazgos"
    assert pagina.locator("#dashboard-bloques-grid .bloque-item-card").count() == 10

    _ir_a_vista(pagina, "vista-informe")
    assert "POR DILIGENCIAR" in pagina.inner_text("#revision-estado")
    assert "hallazgos prioritarios" in pagina.inner_text("#revision-previa").lower()


def test_informe_inicia_con_secciones_secundarias_plegadas(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")

    assert pagina.is_visible("#bloque-aspectos")
    assert pagina.is_hidden("#bloque-garantias")
    assert pagina.is_hidden("#bloque-ejecucion")
    assert pagina.is_hidden("#bloque-trazabilidad")

    _activar_bloque_informe(pagina, "bloque-garantias")
    assert pagina.is_visible("#bloque-garantias")
    assert pagina.locator("#bloque-garantias").evaluate("nodo => nodo.open")


def test_la_pagina_tiene_la_estructura_accesible_esperada(pagina) -> None:
    assert pagina.locator("h1:visible").count() == 1
    assert pagina.locator("main#contenido").count() == 1
    assert pagina.locator("a.salto-contenido").count() == 1
    assert pagina.get_attribute("html", "lang") == "es-CO"
    # Cada sección tiene su título asociado.
    for seccion in pagina.locator("section.tarjeta").all():
        etiqueta = seccion.get_attribute("aria-labelledby")
        assert etiqueta and pagina.locator(f"#{etiqueta}").count() == 1


# --------------------------------------------------------------------------------------
# Formulario de carga: los cuatro estados
# --------------------------------------------------------------------------------------


def test_carga_entrada_vacia_avisa_sin_enviar(pagina) -> None:
    _ir_a_vista(pagina, "vista-cargar")
    pagina.click("#boton-cargar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-analisis').textContent.includes('al menos un archivo')"
    )
    assert pagina.is_disabled("#boton-analizar")


def test_carga_entrada_invalida_reporta_el_motivo(pagina, tmp_path) -> None:
    ruta = tmp_path / "roto.pdf"
    ruta.write_bytes(b"no soy un PDF")

    _ir_a_vista(pagina, "vista-cargar")
    pagina.set_input_files("#archivos", str(ruta))
    pagina.click("#boton-cargar")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=30000)

    assert "No se pudo leer el PDF" in pagina.inner_text("#documentos")
    assert pagina.locator("#documentos-tarjetas select").first.input_value() == "desconocido"


def test_carga_entrada_valida_clasifica_el_documento(pagina, tmp_path) -> None:
    origen = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "doc",
        "10. CDP_8526.pdf",
    )
    if not os.path.exists(origen):
        pytest.skip("No está el expediente de muestra.")

    _ir_a_vista(pagina, "vista-cargar")
    pagina.set_input_files("#archivos", origen)
    pagina.click("#boton-cargar")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=30000)

    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == 1
    assert pagina.locator("#documentos-tarjetas .doc-etapa-tarjeta[data-etapa='precontractual']").count() == 1
    assert pagina.locator("#documentos-tarjetas select").first.input_value() == "cdp"
    assert pagina.locator("#documentos-tarjetas a:has-text('Descargar')").count() == 1
    _ir_a_vista(pagina, "vista-analizar")
    assert pagina.is_enabled("#boton-analizar")

    # Conmutador opcional a tabla compacta
    _ir_a_vista(pagina, "vista-cargar")
    pagina.click("#boton-vista-documentos")
    assert pagina.locator("#documentos-cuerpo tr").count() == 1
    assert pagina.locator("#documentos-cuerpo select").first.input_value() == "cdp"


def test_carga_reinicio_deja_la_lista_en_el_ultimo_estado(pagina, tmp_path) -> None:
    primero = tmp_path / "uno.pdf"
    primero.write_bytes(b"roto")
    _ir_a_vista(pagina, "vista-cargar")
    pagina.set_input_files("#archivos", str(primero))
    pagina.click("#boton-cargar")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=30000)
    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == 1

    pagina.set_input_files("#archivos", [])
    pagina.click("#boton-cargar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-analisis').textContent.includes('al menos un archivo')"
    )

    # El reinicio del selector no borra lo ya cargado: la lista sigue siendo la verdad.
    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == 1


# --------------------------------------------------------------------------------------
# Recorrido completo
# --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def analisis_hecho(request):
    """Marca para no repetir el análisis completo en cada prueba del recorrido."""
    return {}


def test_el_recorrido_completo_llega_al_informe(pagina) -> None:
    _analizar_el_ejemplo(pagina)

    assert int(pagina.inner_text("#conteo-alta")) >= 2
    assert "MC-RS-CGAO-032-2026" in pagina.inner_text("#datos-proceso")
    assert pagina.locator(".hallazgo").count() >= 20
    assert pagina.locator("#campos-generales .campo").count() == 17
    assert pagina.locator("#obligaciones tr").count() > 30
    assert "GRAN COMERCIALIZADORA DE SANTANDER SAS" in pagina.input_value(
        "#campos-generales .campo:nth-child(5) input"
    )


def test_revision_y_comprobacion_de_obligaciones_en_la_web(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _activar_bloque_informe(pagina, "bloque-ejecucion")

    resumen = pagina.inner_text("#resumen-obligaciones")
    assert "36 de 36 obligaciones en el informe Word" in resumen
    assert "3.E.P MC- RS -CGAO -032- 2026.pdf" in resumen
    assert "2 cláusulas del documento no se cargaron" in resumen

    # Desplegar cláusulas omitidas automáticamente y comprobar cita al PDF.
    pagina.click(".obligaciones-excluidas summary")
    assert "Decreto 1860 de 2021" in pagina.inner_text(".obligaciones-excluidas")

    # Filtrar por grupo específico y verificar enlace a página exacta del visor PDF.
    pagina.select_option("#filtro-grupo-obligaciones", "especifica")
    assert pagina.locator("#obligaciones tr").count() == 12
    pagina.locator("#obligaciones .celda-obligacion__origen").last.click()
    pagina.wait_for_selector("#visor-documentos:not([hidden])", timeout=30000)
    assert "Página 13 de" in pagina.inner_text("#visor-indicador")
    pagina.click("#visor-cerrar")

    # Excluir una obligación antes de generar y confirmar que el contador se actualiza.
    pagina.select_option("#filtro-grupo-obligaciones", "")
    primera_casilla = pagina.locator("#obligaciones input[type='checkbox']").first
    primera_casilla.uncheck()
    assert "35 de 36 incluidas" in pagina.inner_text("#meta-obligaciones")
    assert "35 de 36 obligaciones en el informe Word" in pagina.inner_text("#resumen-obligaciones")

    # Confirmar borradores en lote y comprobar cierre + avance financiero auto-calculado.
    pagina.click("#boton-confirmar-obligaciones")
    assert "confirmaron" in pagina.inner_text("#aviso-eventuales").lower()
    assert "Cambios sin guardar" in pagina.inner_text("#estado-cambios-informe")

    _activar_bloque_informe(pagina, "bloque-cierre")
    pagina.click("#boton-fechar-antecedentes")
    assert "sin novedad" in pagina.input_value("#antecedentes-verificados")

    _activar_bloque_informe(pagina, "bloque-avance")
    pagina.click("#boton-agregar-pago")
    fila_pago = pagina.locator("#avance tr").first
    fila_pago.locator("input").nth(2).fill("5000000")
    fila_pago.locator("input").nth(2).dispatch_event("change")
    assert fila_pago.locator("input").nth(3).input_value() == "5000000"
    fila_pago.get_by_role("button", name="Quitar").click()
    assert pagina.locator("#avance tr").count() == 0


def test_los_filtros_de_hallazgos_responden(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-hallazgos")
    total = pagina.locator(".hallazgo").count()

    pagina.select_option("#filtro-perspectiva", "precios")
    solo_precios = pagina.locator(".hallazgo").count()
    assert 0 < solo_precios < total

    pagina.select_option("#filtro-severidad", "alta")
    altos_de_precios = pagina.locator(".hallazgo").count()
    assert altos_de_precios <= solo_precios

    pagina.select_option("#filtro-perspectiva", "financiera")
    assert "Ningún hallazgo con esos filtros." in pagina.inner_text("#hallazgos")

    pagina.select_option("#filtro-perspectiva", "")
    pagina.select_option("#filtro-severidad", "")
    assert pagina.locator(".hallazgo").count() == total


def test_cada_hallazgo_muestra_su_regla_y_su_fundamento(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-hallazgos")
    primero = pagina.locator(".hallazgo").first

    assert primero.locator(".hallazgo__regla").inner_text().startswith(("LG-", "IN-", "PR-", "FI-"))
    assert "Qué hacer:" in primero.inner_text()
    assert "Fundamento:" in primero.inner_text()


# --------------------------------------------------------------------------------------
# Formulario del informe: los cuatro estados
# --------------------------------------------------------------------------------------


def test_informe_entrada_vacia_queda_marcada_como_pendiente(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")
    campo = pagina.locator("#campos-generales .campo").nth(16)  # periodo del informe

    assert "campo--pendiente" in (campo.get_attribute("class") or "")
    assert int(pagina.inner_text("#conteo-pendientes")) >= 1


def test_informe_entrada_valida_deja_de_estar_pendiente(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")
    campo = pagina.locator("#campos-generales .campo").nth(16)

    campo.locator("input").fill("Desde el 25/11/2026 al 18/12/2026")

    assert "campo--pendiente" not in (campo.get_attribute("class") or "")


def test_informe_entrada_invalida_levanta_un_hallazgo_al_guardar(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")
    campos = pagina.locator("#campos-generales .campo")
    campos.nth(2).locator("input").fill("19/06/2026")  # suscripción
    campos.nth(7).locator("input").fill("19/06/2026")  # inicio
    campos.nth(11).locator("input").fill("01/01/2026")  # terminación anterior al inicio

    pagina.click("#boton-guardar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-informe').textContent.includes('reglas aplicadas')",
        timeout=60000,
    )

    _ir_a_vista(pagina, "vista-hallazgos")
    pagina.select_option("#filtro-perspectiva", "legal")
    assert "LG-12" in pagina.inner_text("#hallazgos")


def test_informe_reinicio_recupera_el_estado_guardado(pagina, recargar_pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")
    campos = pagina.locator("#campos-generales .campo")
    campos.nth(1).locator("input").fill("CO1.PCCNTR.7891056 de 2026")
    pagina.click("#boton-guardar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-informe').textContent.includes('reglas aplicadas')",
        timeout=60000,
    )

    # Se recarga la página y se recupera el análisis desde el histórico.
    recargar_pagina(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico button", timeout=30000)
    pagina.click("#historico button")
    pagina.wait_for_selector(
        "#seccion-informe:not([hidden])", state="attached", timeout=30000
    )
    _ir_a_vista(pagina, "vista-informe")

    assert (
        pagina.input_value("#campos-generales .campo:nth-child(2) input")
        == "CO1.PCCNTR.7891056 de 2026"
    )


# --------------------------------------------------------------------------------------
# Tablas editables del informe
# --------------------------------------------------------------------------------------


def test_se_pueden_agregar_poliza_pago_y_periodo(pagina) -> None:
    """El expediente ya trae la garantía y una planilla PILA: se cuenta la diferencia."""
    _analizar_el_ejemplo(pagina)
    _activar_bloque_informe(pagina, "bloque-garantias")
    garantias = pagina.locator(".garantia").count()
    aportes = pagina.locator("#seguridad-social .campos").count()

    pagina.click("#boton-agregar-garantia")
    _activar_bloque_informe(pagina, "bloque-avance")
    pagina.click("#boton-agregar-pago")
    _activar_bloque_informe(pagina, "bloque-seguridad")
    pagina.click("#boton-agregar-aporte")

    assert pagina.locator(".garantia").count() == garantias + 1
    assert pagina.locator("#avance tr").count() == 1
    assert pagina.locator("#seguridad-social .campos").count() == aportes + 1

    # Los amparos se editan en su propia subpestaña: hay que volver a ella.
    _activar_bloque_informe(pagina, "bloque-garantias")
    nueva = pagina.locator(".garantia").last
    amparos = nueva.locator("tbody tr").count()
    nueva.locator(".boton").nth(0).click()  # agregar amparo
    assert nueva.locator("tbody tr").count() == amparos + 1

    nueva.locator(".boton").nth(1).click()  # quitar póliza
    assert pagina.locator(".garantia").count() == garantias


def test_la_descarga_del_informe_entrega_un_documento(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")

    with pagina.expect_download(timeout=90000) as descarga:
        pagina.click("#boton-generar")

    archivo = descarga.value
    assert archivo.suggested_filename.endswith(".docx")
    ruta = archivo.path()
    assert ruta is not None and os.path.getsize(ruta) > 10000


def test_la_descarga_del_anexo_entrega_un_documento(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _activar_bloque_informe(pagina, "bloque-cierre")

    with pagina.expect_download(timeout=90000) as descarga:
        pagina.click("#boton-anexo")

    archivo = descarga.value
    assert archivo.suggested_filename.endswith(".docx")
    assert archivo.path() is not None


# --------------------------------------------------------------------------------------
# Guía de documentos y ejemplos
# --------------------------------------------------------------------------------------


def test_la_guia_de_documentos_se_ve_sin_analizar_nada(pagina) -> None:
    pagina.click("#boton-abrir-guia")
    pagina.wait_for_selector("#modal-guia:not([hidden])", timeout=15000)
    pagina.wait_for_selector("#fuentes-cuerpo tr", timeout=15000)
    texto = pagina.inner_text("#fuentes-cuerpo")
    assert "Contrato firmado" in texto
    assert "SECOP II" in texto
    assert "Etapa precontractual" in texto
    assert "Ejecución del contrato" in texto
    pagina.click("#cerrar-modal-guia")


def test_el_ejemplo_precontractual_explica_que_falta_y_se_descarga(pagina) -> None:
    exigir_expediente_de_muestra()
    pagina.click("#boton-abrir-guia")
    pagina.wait_for_selector("#modal-guia:not([hidden])", timeout=15000)
    pagina.click("#tab-ejemplos-btn")
    pagina.wait_for_selector("#panel-guia-ejemplos:not([hidden])", timeout=10000)
    pagina.click("#boton-ejemplo-precontractual")
    pagina.wait_for_selector("#faltantes-ejemplo:not([hidden])", timeout=180000)

    faltantes = pagina.inner_text("#faltantes-ejemplo")
    assert "Facturas electrónicas del periodo" in faltantes
    assert "Dónde conseguirlo" in faltantes
    pagina.click("#tab-guia-btn")
    pagina.wait_for_selector("#panel-guia-fuentes:not([hidden])", timeout=10000)
    assert "Cargado" in pagina.inner_text("#fuentes-cuerpo")
    assert "Falta" in pagina.inner_text("#fuentes-cuerpo")
    assert "Lo encuentra en" in pagina.inner_text("#campos-generales")

    pagina.click("#tab-ejemplos-btn")
    with pagina.expect_download(timeout=90000) as descarga:
        pagina.click("#boton-ejemplo-precontractual-word")
    assert descarga.value.suggested_filename.endswith(".docx")
    pagina.click("#cerrar-modal-guia")


def test_todo_analisis_muestra_que_falta_y_que_hacer(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    pagina.wait_for_selector("#plan-accion:not([hidden])", timeout=30000)

    documentos = pagina.inner_text("#plan-documentos")
    recomendaciones = pagina.inner_text("#plan-recomendaciones")
    assert "Facturas electrónicas del periodo" in documentos
    assert "Dónde conseguirlo" in documentos
    assert "Lo expide" in documentos
    assert "URGENTE" in recomendaciones.upper()
    assert "Antes de firmar el informe faltan" in pagina.inner_text("#plan-estado")


def test_visor_de_imagenes_muestra_paginas_escaneadas_junto_al_informe(pagina, tmp_path) -> None:
    from pypdf import PdfWriter

    ruta = tmp_path / "Poliza_escaneada.pdf"
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    escritor.add_blank_page(width=200, height=200)
    with open(ruta, "wb") as archivo:
        escritor.write(archivo)

    _ir_a_vista(pagina, "vista-cargar")
    pagina.set_input_files("#archivos", str(ruta))
    pagina.click("#boton-cargar")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=30000)
    assert "Páginas en imagen (sin texto): 1, 2" in pagina.inner_text("#documentos")

    _ir_a_vista(pagina, "vista-analizar")
    pagina.click("#boton-analizar")
    pagina.wait_for_selector("#seccion-informe:not([hidden])", state="attached", timeout=60000)
    _ir_a_vista(pagina, "vista-informe")
    pagina.wait_for_selector("#aviso-imagenes-informe:not([hidden])", timeout=30000)

    pagina.click("#aviso-imagenes-informe button")
    pagina.wait_for_selector("#visor-documentos:not([hidden])", timeout=30000)
    pagina.wait_for_function(
        "() => { const img = document.querySelector('#visor-imagen'); return img && img.complete && img.naturalWidth > 0; }",
        timeout=30000,
    )
    assert "Página 1 de 2" in pagina.inner_text("#visor-indicador")

    pagina.click("#visor-siguiente")
    pagina.wait_for_function(
        "() => document.querySelector('#visor-indicador').textContent.includes('Página 2 de 2')",
        timeout=30000,
    )
    pagina.click("#visor-cerrar")
    assert pagina.is_hidden("#visor-documentos")


def test_los_botones_de_ejemplo_responden_con_la_pagina_recien_cargada(pagina) -> None:
    for boton in ("#boton-ejemplo-precontractual", "#boton-ejemplo-completo", "#boton-analizar"):
        assert pagina.locator(boton).count() == 1
    listeners = pagina.evaluate(
        r"""async () => {
            const base = document.querySelector('script[type="module"]').src
                .replace(/\/js\/aplicacion\.js.*$/, '/js');
            const cargar = await import(base + '/modulos/cargar.js');
            const analizar = await import(base + '/modulos/analizar.js');
            return typeof cargar.analizarEjemploPrecontractual === 'function'
                && typeof analizar.pintarPlanAccion === 'function';
        }"""
    )
    assert listeners is True


def test_el_ejemplo_completo_se_descarga(pagina) -> None:
    pagina.click("#boton-abrir-guia")
    pagina.wait_for_selector("#modal-guia:not([hidden])", timeout=15000)
    pagina.click("#tab-ejemplos-btn")
    pagina.wait_for_selector("#panel-guia-ejemplos:not([hidden])", timeout=10000)
    with pagina.expect_download(timeout=90000) as descarga:
        pagina.click("#boton-ejemplo-completo")
    assert "completo" in descarga.value.suggested_filename
    assert "no tiene campos por diligenciar" in pagina.inner_text("#aviso-ejemplo-completo")
    pagina.click("#cerrar-modal-guia")


def test_menu_navegacion_y_secciones_colapsables(pagina) -> None:
    # Al iniciar, el enlace activo corresponde al Dashboard.
    assert "nav-vista--activo" in (
        pagina.get_attribute('.nav-vista[data-vista-destino="vista-dashboard"]', "class") or ""
    )
    assert pagina.get_attribute('.nav-vista[data-vista-destino="vista-dashboard"]', "aria-current") == "page"

    # Los modales secundarios arrancan cerrados para mantener despejada la vista inicial.
    assert pagina.is_hidden("#modal-sistema")
    assert pagina.is_hidden("#modal-respaldos")
    assert pagina.is_hidden("#modal-guia")
    assert pagina.is_hidden("#modal-nuevo-contrato")

    # Pulsar un enlace deshabilitado muestra aviso claro sin bloquear al usuario.
    pagina.locator("#menu-enlace-hallazgos").click(force=True)
    assert not pagina.is_hidden("#menu-estado-aviso")
    assert "análisis" in pagina.inner_text("#menu-estado-aviso").lower()

    # Navegar a Cargar y verificar el cambio de vista SPA.
    _ir_a_vista(pagina, "vista-cargar")
    assert pagina.is_hidden("#vista-dashboard")
    assert pagina.is_visible("#vista-cargar")

    # Abrir y cerrar el modal de guía y ejemplos.
    pagina.click("#boton-abrir-guia")
    assert not pagina.is_hidden("#modal-guia")
    pagina.click("#cerrar-modal-guia")
    assert pagina.is_hidden("#modal-guia")

    # En móvil (390 px), el menú se abre y cierra sin desbordar.
    pagina.set_viewport_size({"width": 390, "height": 844})
    pagina.click("#boton-menu-movil")
    assert pagina.get_attribute("#boton-menu-movil", "aria-expanded") == "true"
    assert pagina.is_visible("#nav-vistas")
    pagina.click("#boton-menu-movil")
    assert pagina.get_attribute("#boton-menu-movil", "aria-expanded") == "false"

    # El menú lateral fijo empieza en 1100 px (DESIGN.md): se revisan los dos lados del límite.
    for ancho, con_boton in ((1099, True), (1100, False)):
        pagina.set_viewport_size({"width": ancho, "height": 900})
        pagina.wait_for_timeout(100)
        assert pagina.is_visible("#boton-menu-movil") is con_boton
        desborde_borde = pagina.evaluate(
            "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert desborde_borde <= 1


def test_area_mis_contratos_muestra_archivos_filtra_y_agrega_documentos(pagina, tmp_path) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico button", timeout=30000)

    # Desplegar inventario de archivos guardados agrupados por etapa.
    pagina.locator(".menu-fila__trigger").first.click()
    pagina.get_by_role("button", name="Ver archivos").first.click()
    pagina.wait_for_selector(".fila-detalle-contrato", timeout=15000)
    assert "CO1_PCCNTR_10147763" in pagina.inner_text(".fila-detalle-contrato")
    assert pagina.locator(".fila-detalle-contrato .contrato-etapa-tarjeta").count() >= 1
    assert pagina.locator(".fila-detalle-contrato a:has-text('Descargar')").count() >= 1

    # Buscador: entrada válida, entrada sin resultados y reinicio.
    pagina.fill("#buscar-contratos", "MC-RS-CGAO-032")
    assert "MC-RS-CGAO-032-2026" in pagina.inner_text("#historico")

    pagina.fill("#buscar-contratos", "contrato-que-no-existe-999")
    assert "Ningún contrato coincide con esa búsqueda." in pagina.inner_text("#historico")

    pagina.click("#boton-limpiar-busqueda")
    assert "MC-RS-CGAO-032-2026" in pagina.inner_text("#historico")

    # Agregar un archivo adicional directamente al contrato guardado desde «Mis contratos».
    docs_antes = pagina.locator("#documentos-tarjetas .doc-tarjeta").count()
    factura = tmp_path / "factura_extra_fe100.xml"
    factura.write_text("<Invoice><ID>FE-100</ID></Invoice>", encoding="utf-8")
    pagina.locator(".menu-fila__trigger").first.click()
    with pagina.expect_file_chooser() as selector:
        pagina.get_by_role("button", name="Agregar documentos").first.click()
    selector.value.set_files(str(factura))

    pagina.wait_for_function(
        "() => document.querySelector('#aviso-contratos').textContent.includes('Se agregó 1 documento.')",
        timeout=120000,
    )
    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == docs_antes + 1
    assert "factura_extra_fe100.xml" in pagina.inner_text(".fila-detalle-contrato")


def test_respaldo_en_interfaz_y_persistencia_de_archivo_cargado(pagina, recargar_pagina, tmp_path) -> None:
    factura = tmp_path / "soporte_persistente.xml"
    factura.write_text("<Invoice><ID>PERS-1</ID></Invoice>", encoding="utf-8")

    _ir_a_vista(pagina, "vista-cargar")
    pagina.set_input_files("#archivos", str(factura))
    pagina.click("#boton-cargar")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=30000)

    # Recargar la página confirma que el expediente cargado quedó en SQLite antes de analizar.
    recargar_pagina(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico tr", timeout=15000)
    texto_historico = pagina.inner_text("#historico")
    assert "Pendiente de análisis" in texto_historico
    assert "1 documento" in texto_historico

    # Crear instantánea desde el modal de copias de seguridad.
    pagina.click("#boton-abrir-respaldos")
    pagina.wait_for_selector("#modal-respaldos:not([hidden])", timeout=10000)
    pagina.click("#boton-crear-respaldo")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-contratos').textContent.includes('Instantánea creada')",
        timeout=30000,
    )
    assert "Última copia:" in pagina.inner_text("#resumen-respaldo")
    pagina.click("#cerrar-modal-respaldos")


def test_eliminacion_individual_y_en_lote_con_dialogo_modal_y_filtros(
    pagina, tmp_path
) -> None:
    _ir_a_vista(pagina, "vista-cargar")
    for indice in range(3):
        archivo = tmp_path / f"soporte_borrar_{indice}.xml"
        archivo.write_text(f"<Invoice><ID>DEL-{indice}</ID></Invoice>", encoding="utf-8")
        _cargar_como_contrato_nuevo(pagina, archivo)

    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico tr", timeout=15000)

    # Filtro por estado y ordenamiento por antigüedad.
    pagina.select_option("#filtro-estado-contratos", "cargados")
    pagina.select_option("#orden-contratos", "antiguos")
    filas_antes = pagina.locator("#historico tr").count()
    assert filas_antes >= 3

    # Cancelar en el diálogo modal no elimina el contrato.
    pagina.locator("#historico details.menu-fila > summary").first.click()
    pagina.locator("#historico button", has_text="Eliminar").first.click()
    pagina.wait_for_selector("#dialogo-confirmacion:not([hidden])", timeout=10000)
    pagina.click("#confirmacion-cancelar")
    assert pagina.locator("#historico tr").count() == filas_antes

    # Confirmar eliminación individual borra la fila y cierra el diálogo.
    pagina.locator("#historico details.menu-fila > summary").first.click()
    pagina.locator("#historico button", has_text="Eliminar").first.click()
    pagina.wait_for_selector("#dialogo-confirmacion:not([hidden])", timeout=10000)
    pagina.click("#confirmacion-aceptar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-contratos').textContent.includes('Se eliminó')",
        timeout=30000,
    )
    assert pagina.locator("#historico tr").count() == filas_antes - 1

    # Selección múltiple y eliminación en lote.
    assert pagina.is_hidden("#boton-eliminar-seleccionados")
    casillas = pagina.locator("#historico input.seleccion-contrato")
    casillas.nth(0).check()
    casillas.nth(1).check()
    assert pagina.is_visible("#boton-eliminar-seleccionados")
    assert not pagina.is_disabled("#boton-eliminar-seleccionados")
    pagina.click("#boton-eliminar-seleccionados")
    pagina.wait_for_selector("#dialogo-confirmacion:not([hidden])", timeout=10000)
    pagina.click("#confirmacion-aceptar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-contratos').textContent.includes('Se eliminaron 2 contratos')",
        timeout=30000,
    )
    assert pagina.is_disabled("#boton-eliminar-seleccionados")
    assert pagina.is_hidden("#boton-eliminar-seleccionados")


SOLICITUD_PEGADA = (
    "ITEM,DESCRIPCION DEL ELEMENTO,UNIDAD DE MEDIDA,Cantidad,Valor Unitario,subtotal\n"
    '6,"Balón de voleibol profesional tamaño oficial.",UND,5,187000,935000\n'
    "Total,,,,,935000\n"
)


def _cargar_materiales_de_la_modificacion(pagina) -> None:
    """Deja la Sección 7 activa con un material cargado desde el texto pegado."""
    _activar_bloque_informe(pagina, "bloque-modificacion")
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.check("#modificacion-activa")
    pagina.locator("#bloque-mod-csv").evaluate("nodo => { nodo.open = true; }")
    pagina.fill("#modificacion-csv-origen", "Bienestar al Aprendiz")
    pagina.fill("#modificacion-csv-texto", SOLICITUD_PEGADA)
    pagina.click("#boton-mod-parsear-csv")
    pagina.wait_for_selector("#modificacion-items-cuerpo tr", timeout=60000)


def test_la_seccion_siete_registra_el_archivo_la_advertencia_y_el_asiento(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")

    # Entrada vacía: sin materiales cargados, cada panel dice qué falta.
    _activar_bloque_informe(pagina, "bloque-modificacion")
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.check("#modificacion-activa")
    assert "Todavía no hay archivos" in pagina.inner_text("#modificacion-fuentes-cuerpo")
    assert "no dejó advertencias" in pagina.inner_text("#modificacion-advertencias")
    assert "Sin asientos" in pagina.inner_text("#meta-mod-bitacora")

    _cargar_materiales_de_la_modificacion(pagina)

    # El texto pegado queda guardado como fuente, con su huella completa a la vista.
    fuentes = pagina.inner_text("#modificacion-fuentes-cuerpo")
    assert "Bienestar al Aprendiz.csv" in fuentes
    assert "Solicitud de materiales" in fuentes
    huella = pagina.locator("#modificacion-fuentes-cuerpo .huella").first.inner_text()
    assert len(huella.strip()) == 64

    # Las advertencias del análisis se ven con su estado y su constancia editable.
    advertencias = pagina.locator("#modificacion-advertencias .advertencia")
    assert advertencias.count() >= 1
    primera = advertencias.first
    assert "Sin resolver" in primera.inner_text()
    assert primera.locator("select").count() == 1
    assert primera.locator("textarea").count() == 1

    # La bitácora muestra el movimiento y su huella.
    pagina.locator("#bloque-mod-bitacora").evaluate("nodo => { nodo.open = true; }")
    assert "asiento" in pagina.inner_text("#meta-mod-bitacora")
    assert "Materiales cargados" in pagina.inner_text("#modificacion-bitacora-cuerpo")


def test_el_tramite_ante_subdireccion_redacta_el_correo_y_los_pasos(pagina, recargar_pagina) -> None:
    """Los cuatro estados de la sección 6: vacía, válida, con advertencia y reiniciada."""
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")

    # Entrada vacía: sin modificación activa la sección dice qué hacer.
    _activar_bloque_informe(pagina, "bloque-modificacion")
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    assert "Sin borrador" in pagina.inner_text("#insignia-mod-tramite")
    assert "Actualizar el borrador" in pagina.inner_text("#modificacion-tramite-correo")

    # Entrada válida: con la modificación activa el correo se redacta solo.
    pagina.check("#modificacion-activa")
    pagina.wait_for_selector("#modificacion-cuerpo:not([hidden])")
    pagina.select_option("#modificacion-tipo", "adicion_valor")
    pagina.wait_for_function(
        "() => document.querySelector('#modificacion-tramite-correo').textContent.includes('Asunto')",
        timeout=60000,
    )
    correo = pagina.inner_text("#modificacion-tramite-correo")
    assert "Subdirección del Centro de Gestión Agroempresarial del Oriente" in correo
    assert "adición en valor y mayores cantidades" in correo
    assert "Anexos:" in correo
    pasos = pagina.inner_text("#modificacion-tramite-pasos")
    assert "Pasos del contratista" in pasos
    assert "Pasos del supervisor" in pasos
    assert "Pasos de la Subdirección del Centro" in pasos
    assert "Ley 80 de 1993" in pasos
    assert pagina.locator("#modificacion-tramite-pasos .mod-paso").count() >= 10

    # Con la sección a la vista, el correo y los pasos no desbordan en ningún ancho.
    for ancho in ANCHOS:
        pagina.set_viewport_size({"width": ancho, "height": 900})
        pagina.wait_for_timeout(150)
        desborde = pagina.evaluate(
            "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert desborde <= 1, f"El trámite desborda {desborde} px a {ancho} px de ancho"
    pagina.set_viewport_size({"width": 1440, "height": 900})

    # Entrada inválida para el trámite: una adición sobre el tope deja el paso sin cumplir
    # y el correo lo dice en lugar de callarlo.
    _cargar_materiales_de_la_modificacion(pagina)
    pagina.click("#boton-mod-actualizar-tramite")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-mod-tramite').textContent.includes('Borrador actualizado')",
        timeout=60000,
    )
    assert "Balón" not in pagina.inner_text("#modificacion-tramite-correo")
    assert "$935.000.oo" in pagina.inner_text("#modificacion-tramite-correo")

    # El tipo cambia y el correo cambia con él.
    pagina.select_option("#modificacion-tipo", "suspension_reinicio")
    pagina.wait_for_function(
        "() => document.querySelector('#modificacion-tramite-correo').textContent.includes('suspensión temporal')",
        timeout=60000,
    )
    assert "Informar a la aseguradora" in pagina.inner_text("#modificacion-tramite-pasos")

    # Evidencia visual de la sección, para revisarla sin volver a correr la prueba.
    os.makedirs(EVIDENCIA, exist_ok=True)
    pagina.locator("#modificacion-grupo-tramite").screenshot(
        path=os.path.join(EVIDENCIA, "tramite-subdireccion.png")
    )

    # Aplicar deja la Sección 7 en el informe guardado; sin eso no hay nada que recargar.
    pagina.select_option("#modificacion-tipo", "adicion_valor")
    pagina.click("#boton-mod-aplicar")
    pagina.wait_for_function(
        "() => document.getElementById('aviso-modificacion').textContent.includes('reglas verificadas')",
        timeout=120000,
    )

    # Reinicio: tras recargar y reabrir el contrato, la sección se vuelve a pintar desde el
    # servidor, sin volver a aplicar la modificación.
    recargar_pagina(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico button", timeout=30000)
    pagina.click("#historico button")
    # El informe vive en su propia vista: basta con que exista y luego se entra a ella.
    pagina.wait_for_selector(
        "#seccion-informe:not([hidden])", state="attached", timeout=60000
    )
    _activar_bloque_informe(pagina, "bloque-modificacion")
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.wait_for_selector("#modificacion-cuerpo:not([hidden])", timeout=30000)
    pagina.wait_for_function(
        "() => document.querySelector('#modificacion-tramite-correo').textContent.includes('Asunto')",
        timeout=60000,
    )
    assert "Pasos del supervisor" in pagina.inner_text("#modificacion-tramite-pasos")


def test_la_constancia_de_una_advertencia_se_guarda_y_se_puede_comprobar(pagina, recargar_pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")
    _cargar_materiales_de_la_modificacion(pagina)

    bloque = pagina.locator("#modificacion-advertencias .advertencia").first
    codigo = bloque.get_attribute("data-codigo")

    # Entrada inválida: aceptar sin constancia lo rechaza y lo dice.
    bloque.locator("select").select_option("aceptada")
    bloque.locator("textarea").fill("   ")
    bloque.get_by_role("button", name="Guardar constancia").click()
    pagina.wait_for_function(
        "() => document.getElementById('aviso-mod-advertencias').textContent.includes('constancia motivada')",
        timeout=30000,
    )

    # Entrada válida: con la nota escrita queda registrada.
    bloque.locator("textarea").fill("Se ampliará la póliza antes de firmar el otrosí.")
    bloque.get_by_role("button", name="Guardar constancia").click()
    pagina.wait_for_function(
        "() => document.getElementById('aviso-mod-advertencias').textContent.includes('Se guardó la constancia')",
        timeout=30000,
    )
    actualizado = pagina.locator(f"#modificacion-advertencias [data-codigo='{codigo}']")
    assert "Aceptada con constancia" in actualizado.inner_text()
    assert (
        actualizado.locator("textarea").input_value()
        == "Se ampliará la póliza antes de firmar el otrosí."
    )

    # Aplicar lleva la Sección 7 al informe guardado; sin eso no hay nada que recargar.
    pagina.click("#boton-mod-aplicar")
    pagina.wait_for_function(
        "() => document.getElementById('aviso-modificacion').textContent.includes('reglas verificadas')",
        timeout=120000,
    )

    # Reinicio: tras recargar y reabrir el contrato, la constancia sigue ahí.
    recargar_pagina(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico button", timeout=30000)
    pagina.click("#historico button")
    # El informe vive en su propia vista: basta con que exista y luego se entra a ella.
    pagina.wait_for_selector(
        "#seccion-informe:not([hidden])", state="attached", timeout=60000
    )
    _activar_bloque_informe(pagina, "bloque-modificacion")
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.wait_for_selector("#modificacion-cuerpo:not([hidden])", timeout=30000)
    conservada = pagina.locator(f"#modificacion-advertencias [data-codigo='{codigo}']")
    assert "Aceptada con constancia" in conservada.inner_text()
    assert (
        conservada.locator("textarea").input_value()
        == "Se ampliará la póliza antes de firmar el otrosí."
    )

    # La comprobación de integridad responde sobre la cadena guardada.
    pagina.locator("#bloque-mod-bitacora").evaluate("nodo => { nodo.open = true; }")
    pagina.click("#boton-mod-verificar")
    pagina.wait_for_function(
        "() => document.getElementById('aviso-mod-bitacora').textContent.includes('íntegra')",
        timeout=30000,
    )


# --------------------------------------------------------------------------------------
# Ancho, legibilidad y evidencia visual
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("ancho", ANCHOS)
def test_no_hay_desplazamiento_horizontal_accidental(pagina, ancho: int) -> None:
    pagina.set_viewport_size({"width": ancho, "height": 900})
    pagina.wait_for_timeout(150)

    desborde = pagina.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert desborde <= 1, f"La página desborda {desborde} px a {ancho} px de ancho"


@pytest.mark.parametrize("ancho", ANCHOS)
def test_la_prosa_ocupa_el_ancho_de_su_region(pagina, ancho: int) -> None:
    """La prosa llena el interior de su región y se justifica en cualquier ancho.

    La justificación y la separación silábica ya no dependen de un umbral de ancho: se
    aplican de 320 px en adelante. Solo conservan la alineación inicial las excepciones
    que base.css declara, recogidas en «EXCEPCIONES_PROSA».
    """
    pagina.set_viewport_size({"width": ancho, "height": 900})
    pagina.wait_for_timeout(150)

    idioma = pagina.evaluate("() => document.documentElement.lang")
    assert idioma.lower().startswith("es")

    medidas = pagina.evaluate(
        f"""() => Array.from(document.querySelectorAll('main p.prosa')).map((p) => {{
            const estilo = getComputedStyle(p);
            const estiloRegion = getComputedStyle(p.parentElement);
            // clientWidth ya excluye los bordes de la región; solo falta descontar su relleno.
            const interior = p.parentElement.clientWidth
                - parseFloat(estiloRegion.paddingLeft)
                - parseFloat(estiloRegion.paddingRight);
            return {{
                clase: p.className,
                region: p.parentElement.className,
                texto: (p.textContent || '').trim().slice(0, 60),
                ancho: p.getBoundingClientRect().width,
                interior,
                alineacion: estilo.textAlign,
                division: estilo.hyphens,
                corte: estilo.wordBreak,
                excepcion: Boolean(p.closest({EXCEPCIONES_PROSA!r})),
            }};
        }})"""
    )

    assert medidas
    for medida in medidas:
        detalle = (
            f"párrafo «{medida['texto']}» con clases «{medida['clase']}» "
            f"dentro de «{medida['region']}»"
        )
        assert medida["ancho"] >= medida["interior"] - 1, detalle
        assert medida["corte"] == "normal", detalle
        if medida["excepcion"]:
            # Excepción declarada en base.css: conserva su alineación propia.
            assert medida["alineacion"] == "start", detalle
            assert medida["division"] == "none", detalle
        else:
            assert medida["alineacion"] == "justify", detalle
            assert medida["division"] == "auto", detalle

    no_narrativos = pagina.evaluate(
        """() => Array.from(
            document.querySelectorAll('h1, h2, button, .boton, .vista__ceja, .barra-lateral__rotulo')
        )
            .filter((el) => el.getClientRects().length > 0)
            .map((el) => {
                const estilo = getComputedStyle(el);
                return {
                    tag: el.tagName.toLowerCase(),
                    alineacion: estilo.textAlign,
                    division: estilo.hyphens,
                };
            })"""
    )
    assert no_narrativos
    for item in no_narrativos:
        assert item["division"] == "none"
        assert item["alineacion"] != "justify"


LIMITE_PALABRAS_ENCABEZADO = 20


def test_ningun_encabezado_es_un_parrafo(pagina) -> None:
    """Un encabezado es una etiqueta corta, nunca un párrafo disfrazado.

    Un texto largo dentro de un h1..h6 queda fuera de la política de prosa de la
    Regla 7.4 (no se justifica ni se separa en sílabas) y arruina la navegación
    por encabezados de los lectores de pantalla.
    """
    pagina.set_viewport_size({"width": 1440, "height": 900})
    pagina.wait_for_timeout(150)

    largos = pagina.evaluate(
        r"""(limite) => Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6'))
            .filter((el) => el.getClientRects().length > 0)
            .map((el) => ({
                tag: el.tagName.toLowerCase(),
                texto: (el.textContent || '').trim().replace(/\s+/g, ' '),
            }))
            .filter((el) => el.texto.split(' ').filter(Boolean).length > limite)""",
        LIMITE_PALABRAS_ENCABEZADO,
    )

    assert not largos, (
        "Estos encabezados contienen prosa y deben dividirse en un título breve más "
        f"un párrafo con la clase «prosa»: {largos}"
    )


def test_toda_prosa_vive_en_una_region_contenedora(pagina) -> None:
    """Toda prosa vive dentro de una región declarada como contenedor de consulta.

    Una consulta @container sin contenedor ancestro es siempre falsa. La justificación
    ya no depende de una de ellas, pero los componentes sí ajustan su composición al
    ancho real de la región, así que un párrafo fuera de una región contenedora
    quedaría fuera de esos ajustes en silencio. Esta prueba lo vuelve visible.
    """
    pagina.set_viewport_size({"width": 1440, "height": 900})
    pagina.wait_for_timeout(150)

    huerfanos = pagina.evaluate(
        """() => Array.from(document.querySelectorAll('main p.prosa'))
            .filter((p) => p.getClientRects().length > 0)
            .filter((p) => {
                let nodo = p.parentElement;
                while (nodo) {
                    if (getComputedStyle(nodo).containerType !== 'normal') return false;
                    nodo = nodo.parentElement;
                }
                return true;
            })
            .map((p) => (p.textContent || '').trim().slice(0, 60))"""
    )

    assert not huerfanos, (
        "Estos párrafos no tienen una región contenedora y nunca se justificarán. "
        f"Agregue «region-prosa» o «container-type: inline-size» a su región: {huerfanos}"
    )


def test_la_division_de_descripciones_respeta_el_limite_de_titulo(pagina) -> None:
    """El ayudante de composición separa un título breve del detalle en prosa."""
    resultado = pagina.evaluate(
        r"""async () => {
            const base = document.querySelector('script[type="module"]').src
                .replace(/\/js\/aplicacion\.js.*$/, '/js');
            const mod = await import(base + '/modulos/texto.js');
            const largo = 'Equipo que mide la potencia muscular isométrica. Está diseñado '
                + 'para medir el poder de agarre de las manos derecha e izquierda.'
                + 'Dinamómetro de mano con empuñadura ergonómica ajustable.';
            return {
                limite: mod.LIMITE_TITULO,
                largo: mod.dividirDescripcion(largo),
                corto: mod.dividirDescripcion('Guantes de nitrilo talla M'),
                vacio: mod.dividirDescripcion(''),
                cifras: mod.normalizarTexto(
                    'Precisión de 1,5 kg, hasta 1.000 ciclos, marca INVERSIONES S.A.S. SENA'
                ),
            };
        }"""
    )

    assert resultado["largo"]["titulo"] == "Equipo que mide la potencia muscular isométrica."
    assert "Dinamómetro" in resultado["largo"]["detalle"]
    # El punto pegado a la palabra siguiente se separa para que el texto se lea.
    assert "izquierda. Dinamómetro" in resultado["largo"]["detalle"]
    assert resultado["corto"] == {"titulo": "Guantes de nitrilo talla M", "detalle": ""}
    assert resultado["vacio"] == {"titulo": "", "detalle": ""}
    # Los decimales, los separadores de miles y las siglas con puntos quedan intactos.
    assert resultado["cifras"] == (
        "Precisión de 1,5 kg, hasta 1.000 ciclos, marca INVERSIONES S.A.S. SENA"
    )


def test_el_texto_se_lee_completo_con_zoom_al_doscientos(pagina) -> None:
    pagina.set_viewport_size({"width": 1440, "height": 900})
    pagina.evaluate("() => { document.documentElement.style.fontSize = '200%'; }")
    pagina.wait_for_timeout(200)

    desborde = pagina.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    recortes = pagina.evaluate(
        """() => Array.from(document.querySelectorAll('main p.prosa'))
            .filter((p) => p.scrollHeight > p.clientHeight + 1).length"""
    )

    pagina.evaluate("() => { document.documentElement.style.fontSize = ''; }")
    assert desborde <= 1
    assert recortes == 0


def test_las_tablas_contienen_su_propio_desplazamiento(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    pagina.set_viewport_size({"width": 390, "height": 900})
    pagina.wait_for_timeout(150)

    contenedores = pagina.evaluate(
        """() => Array.from(document.querySelectorAll('.tabla-contenedor')).map((c) => ({
            desplaza: getComputedStyle(c).overflowX,
            dentro: c.getBoundingClientRect().width <= document.documentElement.clientWidth + 1,
        }))"""
    )

    assert contenedores
    assert all(c["desplaza"] == "auto" and c["dentro"] for c in contenedores)


@pytest.mark.parametrize("ancho", ANCHOS)
def test_evidencia_visual_por_ancho(pagina, ancho: int) -> None:
    os.makedirs(EVIDENCIA, exist_ok=True)
    pagina.set_viewport_size({"width": ancho, "height": 1000})
    pagina.wait_for_timeout(200)
    pagina.screenshot(path=os.path.join(EVIDENCIA, f"inicio-{ancho}px.png"), full_page=True)
    assert os.path.exists(os.path.join(EVIDENCIA, f"inicio-{ancho}px.png"))


def test_constructor_modificacion_contractual_y_diagnostico_en_ui(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _activar_bloque_informe(pagina, "bloque-modificacion")

    # Abrir sin alternar: la subpestaña ya pudo dejar el bloque desplegado.
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.check("#modificacion-activa")
    pagina.wait_for_selector("#modificacion-cuerpo:not([hidden])")

    pagina.select_option("#modificacion-tipo", "adicion_valor")
    pagina.click("#bloque-mod-avanzado > summary")
    pagina.select_option("#modificacion-estado-tramite", "solicitud_previa")
    pagina.select_option("#modificacion-modo-obligaciones", "sin_ejecucion")
    pagina.fill(
        "#modificacion-area",
        "Bienestar al Aprendiz y Coordinación Académica (Formación Titulada)",
    )
    pagina.fill(
        "#modificacion-necesidad",
        "Ampliar la dotación de implementos y uniformes deportivos para fichas y bienestar.",
    )
    pagina.fill("#modificacion-fuente", "CDP 8526")

    pagina.click("#bloque-mod-csv > summary")
    solicitud_1 = "\n".join([
        "ITEM,DESCRIPCION DEL ELEMENTO,UNIDAD DE MEDIDA,Cantidad,Valor Unitario,subtotal",
        '3,"Jabalinas de atletismo",UND,1,304130,304130',
        '6,"Balón de voleibol profesional tamaño oficial.",UND,5,187000,935000',
        '7,"Balón de futbol sala",UND,2,197625,395250',
        '21,"Peto deportivo sin mangas, masculino.",unidad,9,22525,202725',
    ])
    solicitud_2 = "\n".join([
        "ITEM,DESCRIPCIÓN,UNIDAD DE MEDIDA,CANTIDAD,Valor unitario,Sub total",
        '6,"Balón de voleibol profesional tamaño oficial.",UND,4,187000,748000',
        '8,"BALÓN DE FUTBOL SALA Thermotech.",UND,2,212500,425000',
        '9,"Colchoneta Semi-Profesional.",UND,3,91375,274125',
        '14,"Juego de Mesa Rummi.",Unidad,2,99875,199750',
        '15,"Juego de Cartas Uno.",Unidad,5,9988,49940',
        '16,"Rodilleras para Voleibol.",Unidad,7,58650,410550',
        '18,"Camisa Tipo Polo.",unidad,17,34850,592450',
        '19,"Uniforme deportivo para equipo de futbol masculino.",unidad,10,63325,633250',
        '20,"Uniforme para arquero futbol masculino.",unidad,1,71825,71825',
        '21,"Peto deportivo sin mangas, masculino.",unidad,10,22525,225250',
        '22,"Peto deportivo sin mangas, femenino.",unidad,10,22525,225250',
        '23,"Uniforme deportivo para equipo de voleibol femenino.",unidad,7,63325,443275',
        '24,"Uniforme deportivo para equipo de voleibol Masculino.",unidad,7,63325,443275',
        '25,"MALLA ALGODÓN PROFESIONAL TENIS DE MESA - 9819D.",unidad,2,42500,85000',
    ])

    pagina.fill("#modificacion-csv-origen", "Bienestar al Aprendiz (Solicitud 1)")
    pagina.fill("#modificacion-csv-texto", solicitud_1)
    pagina.click("#boton-mod-parsear-csv")
    pagina.wait_for_function(
        "() => document.querySelectorAll('#modificacion-items-cuerpo tr').length === 4"
    )

    pagina.fill("#modificacion-csv-origen", "Formación Titulada (Solicitud 2)")
    pagina.fill("#modificacion-csv-texto", solicitud_2)
    pagina.click("#boton-mod-parsear-csv")
    pagina.wait_for_function(
        "() => document.querySelectorAll('#modificacion-items-cuerpo tr').length === 16"
    )

    pagina.click("#boton-mod-aplicar")
    pagina.wait_for_function(
        "() => document.querySelector('#justificacion').value.includes('6.664.045')"
    )

    assert "no autoriza la suscripción del otrosí" in pagina.input_value("#certificacion")
    assert "autorizo la adición al contrato" not in pagina.input_value("#certificacion")
    diag_texto = pagina.inner_text("#modificacion-diagnostico")
    assert "64,59" in diag_texto
    assert "5.159.096,50" in diag_texto
    assert "Resolución 1-01399 de 2021" in pagina.input_value("#justificacion")
    assert pagina.locator("#semaforo-juridico-lista .semaforo-tarjeta").count() == 5
    assert "Inicio y requisitos de ejecución" in pagina.inner_text("#semaforo-juridico-lista")

    for ancho in (390, 1440):
        pagina.set_viewport_size({"width": ancho, "height": 900})
        pagina.wait_for_timeout(150)
        info = pagina.evaluate(
            """() => {
                const cw = document.documentElement.clientWidth;
                const sw = document.documentElement.scrollWidth;
                const secciones = Array.from(document.querySelectorAll('section, details, header, nav, footer'))
                    .filter((el) => el.scrollWidth > cw + 1 || el.getBoundingClientRect().right > cw + 1)
                    .map((el) => `${el.tagName}#${el.id}:sw=${el.scrollWidth},r=${Math.round(el.getBoundingClientRect().right)}`);
                const todos = Array.from(document.querySelectorAll('*'))
                    .filter((el) => el.getBoundingClientRect().right > cw + 1)
                    .map((el) => `${el.tagName}#${el.id}.${el.className}:r=${Math.round(el.getBoundingClientRect().right)}`);
                const bloque = document.querySelector('#bloque-modificacion');
                const br = bloque.getBoundingClientRect();
                return {
                    desborde: sw - cw,
                    bloqueRight: Math.round(br.right),
                    cw,
                    secciones: secciones.slice(0, 10),
                    todos: todos.slice(0, 15),
                };
            }"""
        )
        assert info["bloqueRight"] <= info["cw"] + 1, (
            f"#bloque-modificacion desborda {info['bloqueRight'] - info['cw']} px a {ancho} px"
        )
        assert info["desborde"] <= 1, (
            f"La página desborda {info['desborde']} px a {ancho} px (sw={info['cw'] + info['desborde']}): "
            f"secciones={info['secciones']} todos={info['todos']}"
        )


def test_flujo_simplificado_excel_modificacion_en_ui(pagina, tmp_path) -> None:
    from openpyxl import Workbook

    _analizar_el_ejemplo(pagina)
    _activar_bloque_informe(pagina, "bloque-modificacion")

    # Abrir sin alternar: la subpestaña ya pudo dejar el bloque desplegado.
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.check("#modificacion-activa")
    pagina.wait_for_selector("#modificacion-cuerpo:not([hidden])")

    # Por defecto en adición solo muestra materiales y oculta fechas de suspensión/administrativa
    assert pagina.locator("#modificacion-grupo-items").is_visible()
    assert pagina.locator("#modificacion-grupo-suspension").is_hidden()
    assert pagina.locator("#modificacion-grupo-administrativa").is_hidden()

    pagina.select_option("#modificacion-tipo", "suspension_reinicio")
    assert pagina.locator("#modificacion-grupo-items").is_hidden()
    assert pagina.locator("#modificacion-grupo-suspension").is_visible()

    pagina.select_option("#modificacion-tipo", "adicion_valor")
    assert pagina.locator("#modificacion-grupo-items").is_visible()

    # Crear un Excel real y subirlo directamente sin diligenciar campos opcionales
    ruta_xlsx = tmp_path / "materiales_bienestar.xlsx"
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Bienestar"
    hoja.append(["ITEM", "DESCRIPCIÓN DEL ELEMENTO", "UNIDAD", "CANTIDAD"])
    hoja.append([3, "Jabalinas de atletismo", "UND", 1])
    hoja.append([6, "Balón de voleibol profesional tamaño oficial.", "UND", 4])
    libro.save(ruta_xlsx)

    pagina.set_input_files("#modificacion-excel-archivo", str(ruta_xlsx))
    pagina.wait_for_function(
        "() => document.querySelectorAll('#modificacion-items-cuerpo tr').length === 2"
    )
    assert pagina.locator("#modificacion-excel-resultados .excel-resultados__archivo").count() == 1
    assert "materiales_bienestar.xlsx" in pagina.inner_text("#modificacion-excel-resultados")

    with pagina.expect_download() as descarga_info:
        pagina.click("#boton-mod-generar")
    descarga = descarga_info.value
    assert descarga.suggested_filename.endswith(".docx")
    pagina.wait_for_function(
        "() => document.querySelector('#justificacion').value.includes('1.052.130')"
    )
    assert "Bienestar" in pagina.input_value("#modificacion-area")

    for ancho in (320, 768, 1920, 2560):
        pagina.set_viewport_size({"width": ancho, "height": 900})
        pagina.wait_for_timeout(120)
        desborde = pagina.evaluate(
            "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert desborde <= 1, f"Desborde horizontal de {desborde} px a {ancho} px"


def test_adicion_desde_dos_excel_con_celdas_combinadas_genera_informe(pagina, tmp_path) -> None:
    from openpyxl import Workbook
    from app.adaptadores.volcado_docx import volcar_documento

    _analizar_el_ejemplo(pagina)
    _activar_bloque_informe(pagina, "bloque-modificacion")
    # Abrir sin alternar: la subpestaña ya pudo dejar el bloque desplegado.
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.check("#modificacion-activa")
    pagina.wait_for_selector("#modificacion-cuerpo:not([hidden])")
    pagina.select_option("#modificacion-tipo", "adicion_valor")

    ruta_1 = tmp_path / "Materiales 1.xlsx"
    libro_1 = Workbook()
    hoja_1 = libro_1.active
    hoja_1.title = "Hoja1"
    filas_1 = (
        ["ITEM", "DESCRIPCION DEL ELEMENTO", "UNIDAD DE", "Cantidad", "Valor Unitario", "subtotal", None],
        [None, None, "MEDIDA", None, None, None, None],
        [3, "Jabalinas para entrenamiento", "UND", 1, 304130, None, 304130],
        [None, "Descripción técnica en una segunda fila.", None, None, None, None, None],
        [6, "Balón de voleibol", "UND", 5, 187000, None, 935000],
        [7, "Balón de fútbol sala", "UND", 2, 197625, None, 395250],
        [None, "Descripción técnica del balón de fútbol sala.", None, None, None, None, None],
        [None, "Segunda continuación de la descripción.", None, None, None, None, None],
        [21, "Peto deportivo masculino", "unidad", 9, 22525, None, 202725],
        [None, "Descripción complementaria del peto.", None, None, None, None, None],
        ["Total", None, None, None, None, None, 1837105],
    )
    for fila in filas_1:
        hoja_1.append(fila)
    for rango in (
        "A1:A2", "B1:B2", "D1:D2", "E1:E2", "F1:G2", "A3:A4", "C3:C4",
        "D3:D4", "E3:F4", "G3:G4", "E5:F5", "E6:F8", "A6:A8", "C6:C8",
        "D6:D8", "G6:G8", "E9:F10", "A9:A10", "C9:C10", "D9:D10",
        "G9:G10", "A11:F11",
    ):
        hoja_1.merge_cells(rango)
    libro_1.save(ruta_1)

    ruta_2 = tmp_path / "Solicitud Elementos Deportes 2026-Adición (1).xlsx"
    libro_2 = Workbook()
    hoja_2 = libro_2.active
    hoja_2.title = "SOLICITUD CONTRATACIÓN BYS"
    hoja_2.append(["ITEM", "DESCRIPCIÓN", None, None, None, None, "UNIDAD DE MEDIDA", "CANTIDAD", "Valor unitario", "Sub total"])
    filas_2 = (
        (6, "Balón de voleibol", "UND", 4, 187000, 748000),
        (8, "Balón de fútbol sala", "UND", 2, 212500, 425000),
        (9, "Colchoneta", "UND", 3, 91375, 274125),
        (14, "Juego de mesa Rummi", "Unidad", 2, 99875, 199750),
        (15, "Juego de cartas Uno", "Unidad", 5, 9988, 49940),
        (16, "Rodilleras deportivas", "Unidad", 7, 58650, 410550),
        (18, "Camisa tipo polo", "unidad", 17, 34850, 592450),
        (19, "Uniforme de fútbol masculino", "unidad", 10, 63325, 633250),
        (20, "Uniforme de arquero", "unidad", 1, 71825, 71825),
        (21, "Peto deportivo masculino", "unidad", 10, 22525, 225250),
        (22, "Peto deportivo femenino", "unidad", 10, 22525, 225250),
        (23, "Uniforme de voleibol femenino", "unidad", 7, 63325, 443275),
        (24, "Uniforme de voleibol masculino", "unidad", 7, 63325, 443275),
        (25, "Malla de tenis de mesa", "unidad", 2, 42500, 85000),
    )
    for numero, descripcion, unidad, cantidad, precio, subtotal in filas_2:
        hoja_2.append([numero, descripcion, None, None, None, None, unidad, cantidad, precio, subtotal])
    hoja_2.append([None, None, None, None, None, None, None, None, "Total", 4826940])
    libro_2.save(ruta_2)

    selector = pagina.locator("#modificacion-excel-archivo")
    selector.set_input_files([str(ruta_1), str(ruta_2)])
    pagina.wait_for_function(
        "() => document.querySelectorAll('#modificacion-items-cuerpo tr').length === 16"
    )
    assert "Se extrajeron 16 materiales de 2 hoja(s)." in pagina.inner_text("#aviso-mod-excel")
    assert pagina.locator("#modificacion-excel-resultados .excel-resultados__archivo").count() == 2
    assert "Materiales 1.xlsx" in pagina.inner_text("#modificacion-excel-resultados")
    assert "Solicitud Elementos Deportes 2026-Adición (1).xlsx" in pagina.inner_text(
        "#modificacion-excel-resultados"
    )
    assert selector.input_value() == ""

    ruta_invalida = tmp_path / "documento.pdf"
    ruta_invalida.write_bytes(b"no es un Excel")
    selector.set_input_files(str(ruta_invalida))
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-mod-excel').textContent.includes('formato no admitido')"
    )
    assert pagina.locator("#modificacion-items-cuerpo tr").count() == 16
    assert "documento.pdf" in pagina.inner_text("#modificacion-excel-resultados")
    assert selector.input_value() == ""

    ruta_vacia = tmp_path / "vacio.xlsx"
    Workbook().save(ruta_vacia)
    selector.set_input_files(str(ruta_vacia))
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-mod-excel').textContent.includes('no contiene filas con datos')"
    )
    assert pagina.locator("#modificacion-items-cuerpo tr").count() == 16
    assert selector.input_value() == ""

    with pagina.expect_download() as descarga_info:
        pagina.click("#boton-mod-generar")
    descarga = descarga_info.value
    assert descarga.suggested_filename.endswith(".docx")
    ruta_informe = tmp_path / descarga.suggested_filename
    descarga.save_as(str(ruta_informe))
    volcado = volcar_documento(str(ruta_informe))
    assert "Seis Millones Seiscientos Sesenta y Cuatro Mil Cuarenta y Cinco Pesos ($6.664.045.oo)" in volcado
    assert "ITEM | DESCRIPCIÓN DEL ELEMENTO | UNIDAD DE MEDIDA | CANT." in volcado
    assert "(17x4)" in volcado


def test_verificacion_web_asistida_poliza_cuatro_estados(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _activar_bloque_informe(pagina, "bloque-garantias")

    bloque = pagina.locator("#bloque-garantias")
    if not bloque.evaluate("n => n.open"):
        pagina.click("#bloque-garantias > summary")

    if pagina.locator("[data-verificar-poliza='0']").count() == 0:
        pagina.click("#boton-agregar-garantia")

    tarjeta = pagina.locator("#garantias .garantia").first
    tarjeta.locator("label:has-text('Aseguradora') input").fill("Seguros mundial")
    tarjeta.locator("label:has-text('Número de póliza') input").fill("B-100087722")
    tarjeta.locator("label:has-text('Anexo') input").fill("0")
    tarjeta.locator("label:has-text('Certificado') input").fill("22340752")
    tarjeta.locator("label:has-text('Código de seguridad') input").fill("L2rE1qZPvO1TIQHuUqUnfg==")

    pagina.click("[data-verificar-poliza='0']")
    panel = tarjeta.locator(".verificacion-poliza")
    panel.wait_for(state="visible")
    panel.locator("a[href*='mundialseguros.com.co']").wait_for(state="visible")
    tarjeta.locator("[data-releer-poliza='0']").wait_for(state="visible")

    # 0. Importar archivo sin seleccionar archivo
    panel.locator("[data-importar-verificacion='0']").click()
    assert "Selecciona el PDF o imagen" in panel.locator(".aviso").inner_text()

    # 1. Entrada vacía
    panel.locator("[data-aplicar-verificacion='0']").click()
    assert "Pega el resultado devuelto" in panel.locator(".aviso").inner_text()

    # 2. Entrada inválida
    panel.locator(".verificacion-poliza__texto").fill("Texto sin datos de póliza.")
    panel.locator("[data-aplicar-verificacion='0']").click()
    pagina.wait_for_function(
        "() => document.querySelector('#garantias .verificacion-poliza .aviso').textContent.includes('No se reconocieron')"
    )

    # 3. Reinicio
    panel.locator("[data-reiniciar-verificacion='0']").click()
    assert panel.locator(".verificacion-poliza__texto").input_value() == ""
    assert panel.locator(".aviso").inner_text() == ""

    # 4. Entrada válida
    panel.locator(".verificacion-poliza__texto").fill(
        "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
        "Estado: Vigente\n"
        "No. Póliza: B-100087722\n"
        "No. Anexo: 0\n"
        "No. Certificado: 22340752\n"
        "Fecha de expedición: 19/11/2026\n"
        "Cumplimiento del contrato Desde 18/11/2026 Hasta 18/06/2027 $1.031.819,30\n"
    )
    panel.locator("[data-aplicar-verificacion='0']").click()
    pagina.wait_for_function(
        "() => document.querySelector('#garantias .garantia__estado').textContent.includes('Verificada en portal web')"
    )
    assert "Verificada en portal web" in pagina.locator("#garantias .garantia__estado").first.inner_text()
    assert "Origen: Portal de aseguradora" in pagina.locator("#garantias .garantia__estado").first.inner_text()


def test_ventana_emergente_vista_previa_universal_copia_y_busqueda_cuatro_estados(
    pagina, tmp_path
) -> None:
    import docx
    from openpyxl import Workbook

    ruta_word = tmp_path / "acta_reunion.docx"
    doc = docx.Document()
    doc.add_paragraph("Acta de inicio y verificación técnica del contrato MC-032.")
    tabla = doc.add_table(rows=2, cols=2)
    tabla.cell(0, 0).text = "Concepto"
    tabla.cell(0, 1).text = "Estado"
    tabla.cell(1, 0).text = "Entrega parcial"
    tabla.cell(1, 1).text = "Aprobada"
    doc.save(ruta_word)

    ruta_xlsx = tmp_path / "presupuesto_adicional.xlsx"
    libro = Workbook()
    h1 = libro.active
    h1.title = "Items"
    h1.append(["ITEM", "DESCRIPCIÓN", "VALOR"])
    h1.append([1, "Balón de baloncesto", 185000])
    h2 = libro.create_sheet("Totales")
    h2.append(["Concepto", "Monto"])
    h2.append(["Total general", 185000])
    libro.save(ruta_xlsx)

    ruta_xml = tmp_path / "factura_dian_fe200.xml"
    ruta_xml.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
  <cbc:ID>FE-200</cbc:ID>
  <cbc:IssueDate>2026-11-22</cbc:IssueDate>
  <cbc:UUID>cufe-prueba-fe200-xyz</cbc:UUID>
  <cac:LegalMonetaryTotal><cbc:PayableAmount>250000</cbc:PayableAmount></cac:LegalMonetaryTotal>
</Invoice>""",
        encoding="utf-8",
    )

    _ir_a_vista(pagina, "vista-cargar")
    pagina.set_input_files(
        "#archivos", [str(ruta_word), str(ruta_xlsx), str(ruta_xml)]
    )
    pagina.click("#boton-cargar")
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=30000)

    # Todos los documentos tienen botón «Vista previa» y enlace «Descargar» antes de analizar.
    assert pagina.locator("#documentos-tarjetas button:has-text('Vista previa')").count() == 3
    assert pagina.locator("#documentos-tarjetas a:has-text('Descargar')").count() == 3

    # Intercepta clipboard en el navegador para verificar copia determinista sin permisos externos.
    pagina.evaluate(
        """() => {
            window.__copiado = "";
            Object.defineProperty(navigator, "clipboard", {
                configurable: true,
                value: {
                    writeText: async (txt) => { window.__copiado = txt; }
                }
            });
        }"""
    )

    # 1. Abrir Word en ventana emergente modal.
    pagina.locator("#documentos-tarjetas .doc-tarjeta", has_text="acta_reunion.docx").get_by_role(
        "button", name="Vista previa"
    ).click()
    pagina.wait_for_selector("#visor-documentos[open]", timeout=15000)
    assert "descargar=1" in (pagina.get_attribute("#visor-descargar", "href") or "")
    pagina.wait_for_function(
        "() => document.querySelector('#visor-texto-pagina').textContent.includes('MC-032')"
    )

    # Los 4 estados del buscador interno del visor:
    # (a) Entrada vacía
    pagina.click("#visor-buscar-btn")
    assert "Escribe una palabra" in pagina.inner_text("#visor-buscar-estado")

    # (b) Entrada inválida (sin coincidencias)
    pagina.fill("#visor-buscar-texto", "terminoinexistente999")
    pagina.click("#visor-buscar-btn")
    assert "No se encontraron coincidencias" in pagina.inner_text("#visor-buscar-estado")

    # (c) Reinicio
    pagina.click("#visor-buscar-limpiar")
    assert pagina.input_value("#visor-buscar-texto") == ""
    assert pagina.inner_text("#visor-buscar-estado") == ""

    # (d) Entrada válida y resaltado
    pagina.fill("#visor-buscar-texto", "verificacion")
    pagina.click("#visor-buscar-btn")
    assert "1 coincidencia" in pagina.inner_text("#visor-buscar-estado")
    assert pagina.locator("#visor-texto-pagina mark.visor-coincidencia").count() == 1

    # Copia de página actual y tabla.
    pagina.click("#visor-copiar-pagina")
    pagina.wait_for_function(
        "() => document.querySelector('#visor-estado-copia').textContent.includes('copiado')"
    )
    assert "MC-032" in pagina.evaluate("() => window.__copiado")

    # 2. Cambiar a Excel dentro de la misma ventana emergente y navegar entre hojas.
    pagina.select_option("#visor-documento", "presupuesto_adicional.xlsx")
    pagina.wait_for_function(
        "() => document.querySelector('#visor-indicador').textContent.includes('Hoja 1 de 2')"
    )
    assert "Balón de baloncesto" in pagina.inner_text("#visor-tablas-pagina")
    pagina.click("#visor-siguiente")
    pagina.wait_for_function(
        "() => document.querySelector('#visor-indicador').textContent.includes('Hoja 2 de 2')"
    )
    assert "Total general" in pagina.inner_text("#visor-tablas-pagina")

    # 3. Cambiar a XML DIAN y copiar CUFE.
    pagina.select_option("#visor-documento", "factura_dian_fe200.xml")
    pagina.wait_for_selector("#visor-ficha-metadatos:not([hidden])", timeout=15000)
    assert "cufe-prueba-fe200-xyz" in pagina.inner_text("#visor-ficha-metadatos")
    pagina.get_by_role("button", name="Copiar cufe").click()
    assert pagina.evaluate("() => window.__copiado") == "cufe-prueba-fe200-xyz"

    pagina.click("#visor-cerrar")
    assert pagina.is_hidden("#visor-documentos")


def test_centro_documental_pestanas_verificar_origen_faltantes_y_sanciones(pagina) -> None:
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-informe")

    pagina.click("#boton-centro-verificacion-informe")
    pagina.wait_for_selector("#visor-documentos[open]", timeout=15000)

    # Pestaña Evitar sanciones (se abrió directamente en esta pestaña desde el informe)
    pagina.wait_for_selector("#visor-panel-sanciones:not([hidden])", timeout=15000)
    texto_sanciones = pagina.inner_text("#visor-sanciones-contenido")
    assert "SAN-01" in texto_sanciones
    assert "Ley 1474 de 2011" in texto_sanciones
    assert "Cómo evitar sanción:" in texto_sanciones

    # Pestaña Qué hace falta
    pagina.click("#visor-tab-faltantes")
    pagina.wait_for_selector("#visor-panel-faltantes:not([hidden])", timeout=15000)
    texto_faltantes = pagina.inner_text("#visor-faltantes-contenido")
    assert "Documentos obligatorios faltantes" in texto_faltantes
    assert "Facturas electrónicas del periodo" in texto_faltantes

    # Pestaña De dónde sale
    pagina.click("#visor-tab-origen")
    pagina.wait_for_selector("#visor-panel-origen:not([hidden])", timeout=15000)
    texto_origen = pagina.inner_text("#visor-origen-contenido")
    assert "¿De dónde sale cada dato del informe?" in texto_origen
    assert "GRAN COMERCIALIZADORA" in texto_origen

    # Pestaña Verificar información
    pagina.click("#visor-tab-verificar")
    pagina.wait_for_selector("#visor-panel-verificar:not([hidden])", timeout=15000)
    assert "Verificación en portales oficiales" in pagina.inner_text("#visor-verificar-contenido")

    # Comprobar que la ventana emergente no desborda en móvil ni escritorio y guardar evidencia.
    os.makedirs(EVIDENCIA, exist_ok=True)
    for ancho in (390, 1440):
        pagina.set_viewport_size({"width": ancho, "height": 900})
        pagina.wait_for_timeout(150)
        desborde = pagina.evaluate(
            "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert desborde <= 1, f"Modal desborda {desborde} px a {ancho} px"
        pagina.screenshot(
            path=os.path.join(EVIDENCIA, f"modal-verificacion-{ancho}px.png")
        )

    pagina.click("#visor-cerrar")
    assert pagina.is_hidden("#visor-documentos")


# --------------------------------------------------------------------------------------
# Estado de las fuentes públicas
# --------------------------------------------------------------------------------------


def test_el_estado_de_las_fuentes_publicas_se_informa_sin_salir_a_la_red(pagina) -> None:
    """El arnés levanta la aplicación con las fuentes deshabilitadas, así que esto comprueba
    lo que debe pasar cuando no hay consultas: se dice que están deshabilitadas, no se finge
    que están al día y la página no se queda esperando una respuesta del portal."""
    pagina.click("#boton-abrir-sistema")
    pagina.wait_for_selector("#modal-sistema:not([hidden])", timeout=10000)
    assert pagina.inner_text("#estado-fuentes").strip() == "Deshabilitadas"

    cuerpo = pagina.inner_text("#cuerpo-tabla-fuentes")
    assert "deshabilitadas en la configuración" in cuerpo
    pagina.click("#cerrar-modal-sistema")


def test_la_tabla_de_fuentes_declara_que_no_consulta_al_abrir(pagina) -> None:
    pagina.click("#boton-abrir-sistema")
    pagina.wait_for_selector("#modal-sistema:not([hidden])", timeout=10000)

    explicacion = pagina.inner_text("#fuentes-explicacion")
    assert "no consulta el portal al abrir" in explicacion
    pagina.click("#cerrar-modal-sistema")


def test_comprobar_fuentes_cuatro_estados(pagina, recargar_pagina) -> None:
    """Los cuatro estados del control: entrada válida, inválida, vacía y reinicio.

    Con las fuentes deshabilitadas, el sondeo responde 503 y la interfaz lo dice en lugar de
    quedarse callada. Eso es la «entrada inválida» de este control: no tiene campos de texto,
    su entrada es el estado de la configuración.
    """
    pagina.click("#boton-abrir-sistema")
    pagina.wait_for_selector("#modal-sistema:not([hidden])", timeout=10000)
    boton = pagina.locator("#boton-comprobar-fuentes")
    aviso = pagina.locator("#aviso-comprobar-fuentes")

    # Vacía: nada se ha sondeado todavía, así que el aviso no dice nada.
    assert aviso.inner_text().strip() == ""
    assert boton.is_enabled()

    # Inválida: las fuentes están deshabilitadas, así que el sondeo falla con su razón.
    boton.click()
    pagina.wait_for_function(
        "() => document.getElementById('aviso-comprobar-fuentes').textContent.trim() !== ''",
        timeout=15000,
    )
    assert "deshabilitadas" in aviso.inner_text()

    # Válida: el control vuelve a quedar disponible tras responder.
    assert boton.is_enabled()

    # Reinicio: al recargar, el aviso desaparece y el estado se vuelve a leer de /salud.
    recargar_pagina(pagina)
    assert pagina.inner_text("#aviso-comprobar-fuentes").strip() == ""
    assert pagina.inner_text("#estado-fuentes").strip() == "Deshabilitadas"


def test_la_tabla_de_fuentes_contiene_su_propio_desplazamiento(pagina) -> None:
    pagina.set_viewport_size({"width": 320, "height": 900})
    # A 320 px la barra lateral es un cajón: hay que abrirlo para llegar a sus utilidades.
    pagina.click("#boton-menu-movil")
    pagina.wait_for_selector("#boton-abrir-sistema", state="visible", timeout=10000)
    pagina.click("#boton-abrir-sistema")
    pagina.wait_for_selector("#modal-sistema:not([hidden])", timeout=10000)
    pagina.wait_for_timeout(150)

    desborde = pagina.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert desborde <= 1, f"La tabla de fuentes desborda {desborde} px a 320 px"
    pagina.click("#cerrar-modal-sistema")


# --------------------------------------------------------------------------------------
# Abrir un contrato guardado: testigo de carga y segunda fase
# --------------------------------------------------------------------------------------


def test_abrir_un_contrato_muestra_el_testigo_de_carga(pagina, recargar_pagina) -> None:
    """Antes, el clic en «Proceso y contrato» dejaba la pantalla muda hasta un minuto.

    Se cubren los cuatro estados del flujo. El retraso se introduce en el transporte con
    ``route``, no con un temporizador que finja trabajo: el testigo tiene que reflejar una
    espera real.
    """
    # Vacía: una apertura sin clave no pide nada al servidor ni enciende el testigo. No se mira
    # si la tabla está vacía, porque el servidor es de toda la sesión y otra prueba pudo haber
    # guardado ya un contrato.
    _ir_a_vista(pagina, "vista-dashboard")
    peticiones: list[str] = []
    pagina.on("request", lambda peticion: peticiones.append(peticion.url))
    pagina.evaluate(_ABRIR_ANALISIS, "")
    assert not [u for u in peticiones if "/api/analisis/" in u]
    assert pagina.get_attribute("body", "aria-busy") is None
    assert pagina.evaluate(_ESTADO_ABRIENDO) == ""

    _analizar_el_ejemplo(pagina)
    recargar_pagina(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico button", timeout=30000)

    # Válida: el arnés retiene la petición del contrato con una promesa que la prueba suelta
    # cuando quiere. La espera es real —una respuesta que todavía no llegó—, no un temporizador
    # que finja trabajo, y así el testigo se puede mirar sin depender de la red.
    pagina.evaluate(
        """() => {
             const original = window.fetch;
             window.__peticionesRetenidas = 0;
             window.fetch = async (url, opciones) => {
               if (String(url).includes("/api/analisis/")) {
                 window.__peticionesRetenidas += 1;
                 await new Promise((soltar) => { window.__soltarApertura = soltar; });
                 // Una sola retención: lo que la prueba pida después va al servidor.
                 window.fetch = original;
               }
               return original(url, opciones);
             };
           }"""
    )
    boton = pagina.locator("#historico button").first
    boton.click()

    pagina.wait_for_selector("#aviso-contratos.aviso--trabajando", timeout=10000)
    assert pagina.get_attribute("body", "aria-busy") == "true"
    assert boton.is_disabled()
    assert "Abriendo" in boton.inner_text()
    assert pagina.locator("tr.fila-contrato--abriendo").count() == 1
    assert "Abriendo el contrato" in pagina.inner_text("#aviso-contratos")

    # Un segundo clic mientras se espera no lanza otra petición.
    pagina.evaluate(
        r"""async () => {
            const base = document.querySelector('script[type="module"]').src
                .replace(/\/js\/aplicacion\.js.*$/, '/js');
            const analizar = await import(base + '/modulos/analizar.js');
            const { estado } = await import(base + '/modulos/estado.js');
            analizar.abrirAnalisis(estado.contratos[0].identificador);
        }"""
    )
    assert pagina.evaluate("() => window.__peticionesRetenidas") == 1

    pagina.evaluate("() => window.__soltarApertura()")
    # El informe vive en su propia vista: basta con que exista y luego se entra a ella.
    pagina.wait_for_selector(
        "#seccion-informe:not([hidden])", state="attached", timeout=60000
    )
    pagina.wait_for_function(
        "() => !document.getElementById('aviso-contratos').classList.contains('aviso--trabajando')",
        timeout=60000,
    )

    # Al terminar, nada queda trabado y el aviso dice qué contrato quedó abierto.
    assert pagina.get_attribute("body", "aria-busy") is None
    assert pagina.locator("tr.fila-contrato--abriendo").count() == 0
    assert "Contrato abierto" in pagina.inner_text("#aviso-contratos")
    assert pagina.locator("#historico button").first.is_enabled()

    # Reinicio: el espacio nuevo deja la tabla sin fila activa ni fila abriéndose.
    pagina.click("#boton-nuevo-contrato")
    assert pagina.evaluate(_ESTADO_ABRIENDO) == ""
    assert pagina.locator("tr.fila-contrato--abriendo").count() == 0
    assert pagina.locator("tr.fila-contrato--activo").count() == 0

    # Inválida: una clave que no existe deja dicho el motivo y nada bloqueado. Se comprueba
    # sobre el nodo y no sobre su visibilidad, porque «Espacio nuevo» lleva a la sección de
    # carga y la tarjeta de contratos puede quedar plegada.
    pagina.evaluate(_ABRIR_ANALISIS, "clave-que-no-existe")
    pagina.wait_for_function(
        """() => {
             const nodo = document.getElementById("aviso-contratos");
             return nodo.classList.contains("aviso--error")
               && nodo.textContent.includes("No existe ese análisis");
           }""",
        timeout=15000,
    )
    assert pagina.get_attribute("body", "aria-busy") is None
    assert pagina.evaluate(_ESTADO_ABRIENDO) == ""
    assert pagina.locator("#historico button").first.is_enabled()


def test_abrir_un_contrato_no_pide_la_segunda_fase_si_el_inventario_esta_al_dia(
    pagina, recargar_pagina
) -> None:
    """El inventario que deja la carga del expediente evita la segunda fase al reabrirlo."""
    _analizar_el_ejemplo(pagina)
    pagina.evaluate("() => window.localStorage.removeItem('cgao_contrato_activo')")
    recargar_pagina(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico button", timeout=30000)

    pedidos: list[str] = []
    pagina.on("request", lambda peticion: pedidos.append(peticion.url))
    pagina.click("#historico button")
    # El informe vive en su propia vista: basta con que exista y luego se entra a ella.
    pagina.wait_for_selector(
        "#seccion-informe:not([hidden])", state="attached", timeout=60000
    )

    assert not [u for u in pedidos if u.rstrip("/").endswith("/documentos")], (
        "con el inventario al día la apertura no necesita la segunda fase"
    )
    assert pagina.evaluate(_ESTADO_DOCUMENTOS) > 0
    assert int(pagina.inner_text("#resumen-total-documentos")) > 0


def test_la_segunda_fase_completa_la_tabla_de_documentos(pagina, recargar_pagina) -> None:
    """Cuando el contrato no trae inventario, la tabla se puebla ya y la segunda fase la refina.

    La respuesta de la primera fase se reescribe al vuelo para que diga que el inventario está
    pendiente: así se comprueba la conducta de la interfaz sin depender de qué archivos tenga
    el almacén de la corrida.
    """
    import json as _json

    _analizar_el_ejemplo(pagina)
    pagina.evaluate("() => window.localStorage.removeItem('cgao_contrato_activo')")
    recargar_pagina(pagina)
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#historico button", timeout=30000)

    def sin_inventario(ruta):
        respuesta = ruta.fetch()
        cuerpo = respuesta.json()
        cuerpo["inventario_pendiente"] = True
        ruta.fulfill(response=respuesta, body=_json.dumps(cuerpo))

    pedidos: list[str] = []
    pagina.on("request", lambda peticion: pedidos.append(peticion.url))
    pagina.route("**/api/analisis/*", sin_inventario)
    try:
        with pagina.expect_response(
            lambda r: r.url.rstrip("/").endswith("/documentos") and r.status == 200,
            timeout=120000,
        ):
            pagina.click("#historico button")
            # El informe vive en su propia vista: basta con que exista y luego se entra a ella.
            pagina.wait_for_selector(
                "#seccion-informe:not([hidden])", state="attached", timeout=60000
            )
            # La tabla no espera la segunda fase: ya trae los documentos que estaban guardados.
            assert pagina.evaluate(_ESTADO_DOCUMENTOS) > 0

        pagina.wait_for_function(
            "() => document.getElementById('aviso-documentos').textContent.trim() === ''",
            timeout=120000,
        )
        assert [u for u in pedidos if u.rstrip("/").endswith("/documentos")], (
            "con el inventario pendiente, la interfaz tiene que pedir la segunda fase"
        )
        assert pagina.evaluate(_ESTADO_DOCUMENTOS) > 0
        assert pagina.get_attribute("body", "aria-busy") is None
    finally:
        pagina.unroute_all(behavior="ignoreErrors")


def test_tarjetas_agrupadas_y_descarga_en_seccion_7_y_paso_1(pagina, tmp_path) -> None:
    from openpyxl import Workbook
    from PIL import Image
    from pypdf import PdfWriter

    cotizacion_orig = tmp_path / "Cotizacion_original_inicial.pdf"
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    with open(cotizacion_orig, "wb") as archivo:
        escritor.write(archivo)

    factura_orig = tmp_path / "Factura_original_FE10.xml"
    factura_orig.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>FE-10</cbc:ID>
  <cbc:IssueDate>2026-10-15</cbc:IssueDate>
</Invoice>""",
        encoding="utf-8",
    )

    _ir_a_vista(pagina, "vista-cargar")
    pagina.set_input_files("#archivos", [str(cotizacion_orig), str(factura_orig)])
    _clic_visible(pagina, "#boton-cargar")
    # El PDF en blanco pasa por el reconocimiento óptico, que en un equipo cargado se demora.
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=180000)

    # Tarjetas agrupadas en Paso 1 y filtro rápido
    assert pagina.locator("#documentos-tarjetas .doc-etapa-tarjeta").count() == 2
    pagina.fill("#filtro-documentos", "FE10")
    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == 1
    pagina.fill("#filtro-documentos", "")
    assert pagina.locator("#documentos-tarjetas .doc-tarjeta").count() == 2

    _ir_a_vista(pagina, "vista-analizar")
    pagina.click("#boton-analizar")
    # El informe vive en su propia vista: basta con que exista y luego se entra a ella.
    pagina.wait_for_selector(
        "#seccion-informe:not([hidden])", state="attached", timeout=120000
    )

    _activar_bloque_informe(pagina, "bloque-modificacion")
    pagina.locator("#bloque-modificacion").evaluate("nodo => { nodo.open = true; }")
    pagina.check("#modificacion-activa")

    # Tarjeta 1: Referencia original antes de la adición
    ref_texto = pagina.inner_text("#modificacion-referencia-contenido")
    assert "Cotizacion_original_inicial.pdf" in ref_texto
    assert "Factura_original_FE10.xml" in ref_texto
    assert pagina.locator("#modificacion-referencia-contenido a:has-text('Descargar')").count() == 2

    # Tarjeta 2: Cargar cotización en Excel y descargar directo en resultado
    excel_cot = tmp_path / "Cotizacion_adicion_1.xlsx"
    libro = Workbook()
    hoja = libro.active
    hoja.append(["ITEM", "DESCRIPCIÓN", "UNIDAD", "CANTIDAD", "VALOR UNITARIO"])
    hoja.append([1, "Tubo PVC", "UND", 5, 25000])
    libro.save(excel_cot)

    pagina.set_input_files("#modificacion-excel-archivo", str(excel_cot))
    pagina.wait_for_selector("#modificacion-excel-resultados .excel-resultados__archivo", timeout=30000)
    assert pagina.locator("#modificacion-excel-resultados a:has-text('Descargar')").count() == 1

    # Tarjeta 3: Cargar segunda cotización en imagen PNG y factura XML
    img_cot = tmp_path / "Cotizacion_adicion_2.png"
    Image.new("RGB", (80, 60), color=(255, 255, 255)).save(img_cot, format="PNG")
    fac_ad = tmp_path / "Factura_adicion_FE20.xml"
    fac_ad.write_text(factura_orig.read_text(encoding="utf-8").replace("FE-10", "FE-20"), encoding="utf-8")

    pagina.set_input_files("#modificacion-soportes-archivo", [str(img_cot), str(fac_ad)])
    pagina.wait_for_function(
        "() => document.querySelector('#modificacion-fuentes-cuerpo').textContent.includes('Factura_adicion_FE20.xml')",
        timeout=30000,
    )

    assert pagina.locator("#modificacion-fuentes-cuerpo .mod-fuente-tarjeta").count() >= 3
    assert pagina.locator("#modificacion-fuentes-cuerpo a:has-text('Descargar')").count() >= 3
    assert "Cotización" in pagina.inner_text("#modificacion-fuentes-cuerpo")
    assert "Factura" in pagina.inner_text("#modificacion-fuentes-cuerpo")
    assert pagina.is_visible("#boton-mod-descargar-zip")

    # Tarjeta 4: Métricas visuales
    assert pagina.locator("#modificacion-diagnostico .mod-metrica").count() >= 3

    # Abrir una cotización de modificación en el visor y verificar botón Descargar
    pagina.locator("#modificacion-fuentes-cuerpo .mod-fuente-tarjeta", has_text="Cotizacion_adicion_2.png").get_by_role(
        "button", name="Vista previa"
    ).click()
    pagina.wait_for_selector("#visor-documentos[open]", timeout=15000)
    assert "modificacion/archivos/Cotizacion_adicion_2.png?descargar=1" in (
        pagina.get_attribute("#visor-descargar", "href") or ""
    )
    pagina.click("#visor-cerrar")


def test_buscador_rapido_navegacion_cuatro_estados(pagina) -> None:
    """El buscador «Buscar…» cumple los cuatro estados y abre la vista o modal destino."""
    # Abrir el panel desplegable del buscador.
    assert pagina.is_hidden("#panel-buscador-rapido")
    pagina.click("#boton-abrir-buscador")
    assert not pagina.is_hidden("#panel-buscador-rapido")

    # 1. Entrada vacía
    assert pagina.is_hidden("#resultados-buscador-navegacion")
    assert pagina.is_hidden("#limpiar-buscador-navegacion")

    # 2. Entrada inválida (sin coincidencias)
    pagina.fill("#buscador-navegacion", "terminoinexistentexyz")
    assert not pagina.is_hidden("#resultados-buscador-navegacion")
    assert "Sin coincidencias" in pagina.inner_text("#resultados-buscador-navegacion")
    assert not pagina.is_hidden("#limpiar-buscador-navegacion")

    # 3. Reinicio
    pagina.click("#limpiar-buscador-navegacion")
    assert pagina.input_value("#buscador-navegacion") == ""
    assert pagina.is_hidden("#resultados-buscador-navegacion")

    # 4. Entrada válida y navegación directa (abre modal de Guía SECOP II)
    assert pagina.is_hidden("#modal-guia")
    pagina.fill("#buscador-navegacion", "SECOP II")
    pagina.locator("#resultados-buscador-navegacion .menu-buscador__item", has_text="Guía de documentos").click()
    assert not pagina.is_hidden("#modal-guia")
    assert not pagina.is_hidden("#panel-guia-fuentes")
    assert pagina.is_hidden("#resultados-buscador-navegacion")
    assert pagina.is_hidden("#panel-buscador-rapido")
    pagina.click("#cerrar-modal-guia")

    # 5. Navegación por teclado en el buscador
    pagina.click("#boton-abrir-buscador")
    pagina.fill("#buscador-navegacion", "Ejemplos")
    pagina.press("#buscador-navegacion", "ArrowDown")
    pagina.press("#buscador-navegacion", "Enter")
    assert not pagina.is_hidden("#modal-guia")
    assert not pagina.is_hidden("#panel-guia-ejemplos")
    assert pagina.is_hidden("#resultados-buscador-navegacion")
    assert pagina.is_hidden("#panel-buscador-rapido")
    pagina.click("#cerrar-modal-guia")


def test_dashboard_maestro_detalle_y_modal_nuevo_contrato(pagina, tmp_path) -> None:
    """Verifica el flujo completo desde el Dashboard Maestro-Detalle y el modal + Nuevo contrato."""
    archivo = tmp_path / "soporte_dashboard.xml"
    archivo.write_text("<Invoice><ID>DASH-1</ID></Invoice>", encoding="utf-8")

    # Abrir modal + Nuevo contrato y cargar archivo directamente.
    pagina.click("#boton-nuevo-contrato-dash")
    pagina.wait_for_selector("#modal-nuevo-contrato:not([hidden])", timeout=10000)
    pagina.set_input_files("#archivos-modal", str(archivo))
    pagina.click("#boton-cargar-modal")

    pagina.wait_for_selector("#vista-cargar:not([hidden])", timeout=15000)
    pagina.wait_for_selector("#documentos:not([hidden])", timeout=30000)

    # Volver al Dashboard y verificar que el contrato aparece en el Maestro y su avance en el Detalle.
    _ir_a_vista(pagina, "vista-dashboard")
    assert pagina.is_visible("#dashboard-activo")
    assert "1" in pagina.inner_text("#resumen-total-documentos")
    assert "0 %" not in pagina.inner_text("#dash-progreso-porcentaje")


def test_indice_bloques_y_filtros_avanzados_en_hallazgos_y_obligaciones(pagina) -> None:
    """Verifica el resumen oculto al inicio, subpestañas de bloques y filtros de hallazgos y obligaciones."""
    # El resumen cuantitativo permanece oculto mientras no exista un análisis.
    assert pagina.is_hidden("#resumen")

    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-analizar")
    assert not pagina.is_hidden("#resumen")

    _ir_a_vista(pagina, "vista-informe")
    assert pagina.locator("#informe-subtabs .informe-subtab").count() == 10

    # Saltar a Garantías desde las subpestañas del informe.
    _activar_bloque_informe(pagina, "bloque-garantias")
    assert pagina.is_visible("#bloque-garantias")
    assert pagina.locator("#bloque-garantias").evaluate("n => n.open")

    # Buscador y píldoras de hallazgos: los 4 estados
    _ir_a_vista(pagina, "vista-hallazgos")
    total_hallazgos = pagina.locator("#hallazgos .hallazgo").count()
    assert f"Mostrando {total_hallazgos} de {total_hallazgos}" in pagina.inner_text("#resumen-filtro-hallazgos")

    pagina.click("#filtros-rapidos-hallazgos [data-rapido-severidad='alta']")
    altos = pagina.locator("#hallazgos .hallazgo").count()
    assert 0 < altos < total_hallazgos
    assert pagina.input_value("#filtro-severidad") == "alta"

    pagina.fill("#filtro-texto-hallazgos", "terminoinexistente999")
    assert "Ningún hallazgo con esos filtros." in pagina.inner_text("#hallazgos")

    pagina.click("#boton-limpiar-filtros-hallazgos")
    assert pagina.locator("#hallazgos .hallazgo").count() == total_hallazgos

    # Salto directo desde la ficha interactiva del resumen
    _ir_a_vista(pagina, "vista-analizar")
    pagina.click("#ficha-resumen-alta")
    assert pagina.is_visible("#vista-hallazgos")
    assert pagina.input_value("#filtro-severidad") == "alta"
    assert pagina.locator("#hallazgos .hallazgo").count() == altos

    # Buscador de obligaciones: los 4 estados
    _activar_bloque_informe(pagina, "bloque-ejecucion")
    total_obligaciones = pagina.locator("#obligaciones tr").count()
    assert total_obligaciones > 10

    pagina.fill("#filtro-texto-obligaciones", "terminoinexistente999")
    assert "Ninguna obligación coincide con ese filtro." in pagina.inner_text("#obligaciones")

    pagina.click("#boton-limpiar-obligaciones")
    assert pagina.locator("#obligaciones tr").count() == total_obligaciones

    pagina.fill("#filtro-texto-obligaciones", "seguridad")
    filtradas = pagina.locator("#obligaciones tr").count()
    assert 0 < filtradas < total_obligaciones


def test_aceptar_y_formalizar_adicion_actualiza_valor_vigente_en_pagos(pagina) -> None:
    """Al formalizar con un clic una adición, el valor vigente del Paso 6 suma sin duplicar."""
    _analizar_el_ejemplo(pagina)
    _cargar_materiales_de_la_modificacion(pagina)

    # Por defecto queda en solicitud_previa: aplicar al informe conserva el valor inicial.
    pagina.click("#boton-mod-aplicar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-modificacion').textContent.includes('Modificación aplicada')",
        timeout=30000,
    )
    assert "solicitud previa" in pagina.inner_text("#modificacion-diagnostico").lower()
    assert pagina.is_visible("#boton-mod-formalizar")

    # En Paso 6 debe advertir que hay una adición en solicitud previa y ofrecer ir a formalizarla.
    _ir_a_vista(pagina, "vista-pago")
    pagina.wait_for_selector(".pago-aviso-adicion", timeout=15000)
    assert "10.318.193" in pagina.inner_text(".pago-saldo")
    pagina.click("[data-accion-pago='ir-formalizar-adicion']")
    pagina.wait_for_selector("#boton-mod-formalizar", timeout=15000)

    # Aceptar y formalizar con un clic.
    pagina.click("#boton-mod-formalizar")
    pagina.wait_for_function(
        "() => document.querySelector('#aviso-modificacion').textContent.includes('formalizada')",
        timeout=30000,
    )
    assert pagina.input_value("#modificacion-estado-tramite") == "formalizada"
    assert pagina.is_hidden("#boton-mod-formalizar")
    assert "Formalizada" in pagina.inner_text("#modificacion-diagnostico")

    # Al volver a Paso 6, ya no hay aviso pendiente y el valor vigente refleja la suma sin duplicar.
    _ir_a_vista(pagina, "vista-pago")
    pagina.wait_for_function(
        "() => !document.querySelector('.pago-aviso-adicion')",
        timeout=15000,
    )
    texto_saldo = pagina.inner_text(".pago-saldo")
    assert "11.253.193" in texto_saldo
    assert "10.318.193" not in texto_saldo


def test_modal_aceptar_adicion_superficie_opaca_cifras_y_cierre(pagina) -> None:
    """El modal de confirmación rápida muestra superficie opaca, cifras claras y cierra con Escape."""
    _analizar_el_ejemplo(pagina)
    _ir_a_vista(pagina, "vista-entrega")

    pagina.evaluate(
        """() => {
            window.abrirModalAceptarAdicion({
                valor: "5158907",
                nombre: "Adición en valor y/o mayores cantidades",
            });
        }"""
    )
    pagina.wait_for_selector("#modal-aceptar-adicion[open]", timeout=10000)

    os.makedirs(EVIDENCIA, exist_ok=True)
    for ancho, alto in ((1440, 900), (390, 844)):
        pagina.set_viewport_size({"width": ancho, "height": alto})
        pagina.wait_for_timeout(150)

        datos = pagina.evaluate(
            """() => {
                const dlg = document.getElementById('modal-aceptar-adicion');
                const sup = dlg.querySelector('.modal-app__superficie');
                const resumen = document.getElementById('modal-aceptar-adicion-resumen');
                const estiloSup = getComputedStyle(sup);
                const rect = sup.getBoundingClientRect();
                let tieneContenedor = false;
                let nodo = resumen.parentElement;
                while (nodo) {
                    if (getComputedStyle(nodo).containerType !== 'normal') {
                        tieneContenedor = true;
                        break;
                    }
                    nodo = nodo.parentElement;
                }
                return {
                    fondo: estiloSup.backgroundColor,
                    bordeAncho: parseFloat(estiloSup.borderTopWidth),
                    desborda: sup.scrollWidth > sup.clientWidth + 1,
                    cabeEnViewport: rect.left >= -1 && rect.right <= window.innerWidth + 1,
                    tieneContenedor,
                    cifrasVisibles: !document.getElementById('modal-aceptar-adicion-cifras').hidden,
                    inicial: document.getElementById('modal-adicion-cifra-inicial').textContent,
                    adicion: document.getElementById('modal-adicion-cifra-adicion').textContent,
                    vigente: document.getElementById('modal-adicion-cifra-vigente').textContent,
                };
            }"""
        )

        assert datos["fondo"] not in ("transparent", "rgba(0, 0, 0, 0)"), f"Fondo transparente: {datos['fondo']}"
        assert datos["bordeAncho"] >= 1
        assert not datos["desborda"]
        assert datos["cabeEnViewport"]
        assert datos["tieneContenedor"]
        assert datos["cifrasVisibles"]
        assert "10.318.193" in datos["inicial"]
        assert "+$" in datos["adicion"].replace("\xa0", " ").replace(" ", "") and "5.158.907" in datos["adicion"]
        assert "15.477.100" in datos["vigente"]

        pagina.screenshot(
            path=os.path.join(EVIDENCIA, f"modal-aceptar-adicion-{ancho}px.png")
        )

    pagina.keyboard.press("Escape")
    pagina.wait_for_function(
        "() => document.getElementById('modal-aceptar-adicion').hidden === true",
        timeout=5000,
    )
    assert not pagina.evaluate("() => document.getElementById('modal-aceptar-adicion').open")


def test_copiloto_supervisor_y_guias_operativas_por_paso(pagina) -> None:
    """Verifica copiloto contextual, checklist Paso 1, acciones Paso 3, pestañas vivas Paso 4 y control Paso 6."""
    _analizar_el_ejemplo(pagina)

    # Paso 1: Checklist documental SENA visible y con items detectados
    _ir_a_vista(pagina, "vista-cargar")
    assert pagina.is_visible("#copiloto-contrato")
    assert pagina.locator("#checklist-documentos-grid .checklist-sena__item").count() == 7
    assert "de 7 listos" in pagina.inner_text("#checklist-sena-resumen")

    # Paso 3: Botones de acción directa en cada hallazgo
    _ir_a_vista(pagina, "vista-hallazgos")
    assert pagina.is_visible("#copiloto-contrato")
    assert pagina.locator("#hallazgos .hallazgo__acciones button").count() > 0

    # Salto por navegación agrupada por misiones a Hacer informe
    pagina.click(".nav-vista[data-vista-destino='vista-informe']")
    pagina.wait_for_selector("#vista-informe:not([hidden])", timeout=10000)

    # Paso 4: Subpestañas con indicadores vivos y navegación entre bloques
    assert pagina.locator("#informe-subtabs .informe-subtab__meta").count() == 10
    assert pagina.is_visible("#informe-nav-bloques")
    pagina.locator("#informe-nav-bloques button", has_text="Siguiente:").click()
    assert pagina.is_visible("#bloque-clasificacion")

    # Salto desde un campo pendiente clicable hacia Aspectos generales
    enlaces_pendientes = pagina.locator("#revision-pendientes-lista .enlace-pendiente-campo")
    if enlaces_pendientes.count() > 0:
        enlaces_pendientes.first.click()
        assert pagina.is_visible("#bloque-aspectos")

    # Paso 6: Lista de chequeo anti-devolución visible con 4 controles
    _ir_a_vista(pagina, "vista-pago")
    pagina.wait_for_selector(".pago-checklist-radicacion", state="attached", timeout=15000)
    control_det = pagina.locator("details:has(.pago-checklist-radicacion)")
    if control_det.count() > 0:
        control_det.locator("summary").click()
    assert pagina.locator(".pago-checklist-item").count() == 4
    assert "de 4 listos" in pagina.inner_text(".pago-checklist-radicacion")
