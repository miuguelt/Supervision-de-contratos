"""Pruebas de interfaz (Tier 4) para el panel de colaboradores y conflictos 409 (ADR-016)."""

from __future__ import annotations

import json

import pytest

from tests.tier4.test_interfaz import _cargar_como_contrato_nuevo, _ir_a_vista

pytestmark = pytest.mark.tier4


def _xml(ruta, texto: str) -> str:
    ruta.write_text(f"<Invoice><ID>{texto}</ID></Invoice>", encoding="utf-8")
    return str(ruta)


def _preparar_contrato_y_volver_al_dashboard(pagina, tmp_path) -> str:
    archivo = _xml(tmp_path / "factura.xml", "COLAB-01")
    _cargar_como_contrato_nuevo(pagina, archivo)
    pagina.wait_for_function(
        """async () => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const { estado } = await import(new URL('./modulos/estado.js', url).href);
            return Boolean(estado.analisis || estado.borradorId);
        }"""
    )
    clave = pagina.evaluate(
        """async () => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const { estado } = await import(new URL('./modulos/estado.js', url).href);
            return estado.analisis || estado.borradorId || '';
        }"""
    )
    _ir_a_vista(pagina, "vista-dashboard")
    pagina.wait_for_selector("#panel-colaboradores", state="visible")
    return clave


def _fijar_usuario(pagina, usuario: dict | None) -> None:
    pagina.evaluate(
        """async (u) => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const { estado } = await import(new URL('./modulos/estado.js', url).href);
            estado.usuario = u;
        }""",
        usuario,
    )


def _recargar_panel_colaboradores(pagina, clave: str) -> None:
    pagina.evaluate(
        """async (k) => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const { cargarColaboradoresContrato } = await import(new URL('./modulos/colaboracion.js', url).href);
            await cargarColaboradoresContrato(k);
        }""",
        clave,
    )


def test_panel_colaboradores_muestra_los_cuatro_estados_y_cumple_regla_74(pagina, tmp_path) -> None:
    clave = _preparar_contrato_y_volver_al_dashboard(pagina, tmp_path)
    ruta_colab = f"**/api/analisis/{clave}/colaboradores"

    # 1. Estado vacío
    pagina.route(
        ruta_colab,
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"propietario_id": "usr-prop", "colaboradores": [], "version": 3}),
        ),
    )
    _fijar_usuario(pagina, {"identificador": "usr-prop", "nombre": "Ana Pérez", "rol": "supervisor"})
    _recargar_panel_colaboradores(pagina, clave)
    assert pagina.get_attribute("#panel-colaboradores", "data-estado-colaboradores") == "vacio"
    assert pagina.is_visible("#colaboradores-vacio")
    assert "Ana Pérez (tú)" in pagina.inner_text("#colaboradores-propietario")
    assert pagina.inner_text("#insignia-colaboradores") == "Solo propietario"
    pagina.unroute(ruta_colab)

    # 2. Estado de error + recuperación con Reintentar
    intento = {"n": 0}

    def responder_error_luego_datos(route):
        intento["n"] += 1
        if intento["n"] == 1:
            route.fulfill(
                status=500,
                content_type="application/json",
                body=json.dumps({"detail": "Servicio temporalmente no disponible."}),
            )
            return
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "propietario_id": "usr-prop",
                    "version": 4,
                    "colaboradores": [
                        {
                            "usuario_id": "usr-colab",
                            "nombre": "Carlos Ruiz",
                            "correo": "carlos@sena.edu.co",
                            "rol": "supervisor",
                            "origen_vinculo": "auto_sha256",
                            "creado": "2026-12-24T10:00:00+00:00",
                        }
                    ],
                }
            ),
        )

    pagina.route(ruta_colab, responder_error_luego_datos)
    _recargar_panel_colaboradores(pagina, clave)
    assert pagina.get_attribute("#panel-colaboradores", "data-estado-colaboradores") == "error"
    assert pagina.is_visible("#colaboradores-error")
    assert "Servicio temporalmente no disponible." in pagina.inner_text("#colaboradores-error-texto")

    # 3. Estado con datos tras reintentar
    pagina.click("#boton-reintentar-colaboradores")
    pagina.wait_for_selector("#panel-colaboradores[data-estado-colaboradores='datos']")
    assert pagina.is_visible("#colaboradores-lista")
    assert pagina.inner_text("#insignia-colaboradores") == "1 colaborador"
    texto_lista = pagina.inner_text("#colaboradores-lista")
    assert "Carlos Ruiz" in texto_lista
    assert "Vínculo automático (SHA-256)" in texto_lista
    pagina.unroute(ruta_colab)

    # 4. Estado cargando verificado con fetch diferido controlado por la prueba
    estado_cargando = pagina.evaluate(
        """async (k) => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const { cargarColaboradoresContrato } = await import(new URL('./modulos/colaboracion.js', url).href);
            const originalFetch = window.fetch;
            let resolverFetch;
            window.fetch = (entrada, opciones) => {
                if (String(entrada).includes('/colaboradores')) {
                    return new Promise((resolve) => {
                        resolverFetch = () => resolve(new Response(JSON.stringify({
                            propietario_id: 'usr-prop',
                            colaboradores: [],
                        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
                    });
                }
                return originalFetch(entrada, opciones);
            };
            const promesa = cargarColaboradoresContrato(k);
            const estadoDurante = document.querySelector('#panel-colaboradores').dataset.estadoColaboradores;
            const cargandoVisible = !document.querySelector('#colaboradores-cargando').hidden;
            resolverFetch();
            await promesa;
            window.fetch = originalFetch;
            return { estadoDurante, cargandoVisible };
        }""",
        clave,
    )
    assert estado_cargando == {"estadoDurante": "cargando", "cargandoVisible": True}

    # Cumplimiento Regla 7.4 en el panel de colaboradores y sin desborde en móvil
    pagina.set_viewport_size({"width": 390, "height": 844})
    regla_74 = pagina.evaluate(
        """() => {
            const panel = document.querySelector('#panel-colaboradores');
            const encabezadosLargos = Array.from(panel.querySelectorAll('h1, h2, h3, h4, h5, h6'))
                .map((h) => (h.textContent || '').trim().split(/\\s+/).filter(Boolean).length)
                .filter((n) => n > 20);
            const sinContenedor = Array.from(panel.querySelectorAll('p.prosa'))
                .filter((p) => {
                    let nodo = p.parentElement;
                    while (nodo) {
                        if (getComputedStyle(nodo).containerType !== 'normal') return false;
                        nodo = nodo.parentElement;
                    }
                    return true;
                });
            return {
                encabezadosLargos,
                sinContenedor: sinContenedor.length,
                desborde: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            };
        }"""
    )
    assert regla_74["encabezadosLargos"] == []
    assert regla_74["sinContenedor"] == 0
    assert regla_74["desborde"] <= 1


def test_retiro_colaborador_solo_autorizado_y_con_confirmacion(pagina, tmp_path) -> None:
    clave = _preparar_contrato_y_volver_al_dashboard(pagina, tmp_path)
    ruta_colab = f"**/api/analisis/{clave}/colaboradores"
    ruta_delete = f"**/api/analisis/{clave}/colaboradores/usr-colab"
    lista_actual = [
        {
            "usuario_id": "usr-colab",
            "nombre": "Luis Gómez",
            "correo": "luis@sena.edu.co",
            "rol": "supervisor",
            "origen_vinculo": "solicitud_aprobada",
            "creado": "2026-12-24T10:00:00+00:00",
        }
    ]
    borrados = {"count": 0}

    pagina.route(
        ruta_colab,
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"propietario_id": "usr-prop", "colaboradores": lista_actual}),
        ),
    )

    def manejar_delete(route):
        if route.request.method == "DELETE":
            borrados["count"] += 1
            lista_actual.clear()
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"eliminado": True, "usuario_id": "usr-colab"}),
            )
            return
        route.continue_()

    pagina.route(ruta_delete, manejar_delete)

    # Colaborador sin permiso: no ve botón Retirar
    _fijar_usuario(pagina, {"identificador": "usr-otro", "nombre": "Otro", "rol": "supervisor"})
    _recargar_panel_colaboradores(pagina, clave)
    assert pagina.locator("[data-retirar-colaborador='usr-colab']").count() == 0

    # Propietario: ve botón Retirar, cancelar no borra, confirmar sí borra
    _fijar_usuario(pagina, {"identificador": "usr-prop", "nombre": "Ana", "rol": "supervisor"})
    _recargar_panel_colaboradores(pagina, clave)
    btn_retirar = pagina.locator("[data-retirar-colaborador='usr-colab']")
    assert btn_retirar.is_visible()

    btn_retirar.click()
    pagina.wait_for_selector("#dialogo-confirmacion[open]")
    pagina.click("#confirmacion-cancelar")
    pagina.wait_for_selector("#dialogo-confirmacion:not([open])", state="attached")
    assert borrados["count"] == 0

    btn_retirar.click()
    pagina.wait_for_selector("#dialogo-confirmacion[open]")
    pagina.click("#confirmacion-aceptar")
    pagina.wait_for_selector("#panel-colaboradores[data-estado-colaboradores='vacio']")
    assert borrados["count"] == 1
    assert "Se retiró a Luis Gómez del contrato." in pagina.inner_text("#aviso-colaboradores")

    pagina.unroute(ruta_delete)
    pagina.unroute(ruta_colab)


def test_version_contrato_y_aviso_409_en_espanol(pagina) -> None:
    resultado = pagina.evaluate(
        """async () => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const { estado } = await import(new URL('./modulos/estado.js', url).href);
            const {
                conVersionEsperada,
                esConflictoVersion,
                mensajeErrorHttp,
                pedirConVersion,
                sincronizarVersionContrato,
            } = await import(new URL('./modulos/api.js', url).href);

            sincronizarVersionContrato({ version: 7 });
            const versionSinc = estado.versionContrato;
            const cuerpo = conVersionEsperada({ dato: 'x' });
            const esConflicto = esConflictoVersion(409, 'La versión del contrato cambió.');
            const noConflictoExcedente = esConflictoVersion(409, 'La cantidad supera lo contratado.');
            const msg409 = mensajeErrorHttp(409, 'Conflicto de versión.');

            const originalFetch = window.fetch;
            window.fetch = async () => new Response(
                JSON.stringify({ detail: 'Versión desactualizada.' }),
                { status: 409, headers: { 'Content-Type': 'application/json' } }
            );
            let errorCapturado = null;
            try {
                await pedirConVersion('/api/ficticio', { method: 'PUT' });
            } catch (err) {
                errorCapturado = {
                    status: err.status,
                    esConflictoVersion: err.esConflictoVersion,
                    message: err.message,
                };
            } finally {
                window.fetch = originalFetch;
            }
            return { versionSinc, cuerpo, esConflicto, noConflictoExcedente, msg409, errorCapturado };
        }"""
    )
    assert resultado["versionSinc"] == 7
    assert resultado["cuerpo"] == {"dato": "x", "version_esperada": 7}
    assert resultado["esConflicto"] is True
    assert resultado["noConflictoExcedente"] is False
    assert "Recarga el contrato" in resultado["msg409"]
    assert resultado["errorCapturado"]["status"] == 409
    assert resultado["errorCapturado"]["esConflictoVersion"] is True
    assert "Recarga el contrato" in resultado["errorCapturado"]["message"]


def test_aprobar_solicitud_recarga_colaboradores_una_sola_vez(pagina, tmp_path) -> None:
    clave = _preparar_contrato_y_volver_al_dashboard(pagina, tmp_path)
    ruta_colab = f"**/api/analisis/{clave}/colaboradores"
    ruta_solicitudes = "**/api/solicitudes-acceso"
    ruta_resolver = "**/api/solicitudes-acceso/sol-01/resolver"
    peticiones_colab = {"n": 0}
    solicitudes = [
        {
            "identificador": "sol-01",
            "analisis_id": clave,
            "numero_proceso": "PROC-001",
            "solicitante_id": "usr-sol",
            "solicitante_nombre": "Elena Torres",
            "evidencia_resumen": "Mismo expediente.",
        }
    ]

    def responder_colab(route):
        peticiones_colab["n"] += 1
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"propietario_id": "usr-prop", "colaboradores": []}),
        )

    def responder_resolver(route):
        solicitudes.clear()
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"estado": "aprobada"}),
        )

    pagina.route(ruta_colab, responder_colab)
    pagina.route(
        ruta_solicitudes,
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"solicitudes": solicitudes}),
        ),
    )
    pagina.route(ruta_resolver, responder_resolver)

    _fijar_usuario(pagina, {"identificador": "usr-prop", "nombre": "Ana", "rol": "supervisor"})
    pagina.evaluate(
        """async () => {
            const url = [...document.scripts].map((s) => s.src).find((s) => s.includes('aplicacion.js'));
            const { cargarSolicitudesAcceso } = await import(new URL('./modulos/colaboracion.js', url).href);
            await cargarSolicitudesAcceso();
        }"""
    )
    pagina.wait_for_selector("#bandeja-solicitudes-acceso:not([hidden])")
    peticiones_colab["n"] = 0

    with pagina.expect_response(lambda r: f"/api/analisis/{clave}/colaboradores" in r.url):
        pagina.click("#lista-solicitudes-acceso button:has-text('Aprobar')")
    pagina.wait_for_selector("#bandeja-solicitudes-acceso[hidden]", state="attached")
    pagina.wait_for_load_state("networkidle")

    assert peticiones_colab["n"] == 1
    assert "Solicitud aprobada" in pagina.inner_text("#aviso-contratos")

    pagina.unroute(ruta_resolver)
    pagina.unroute(ruta_solicitudes)
    pagina.unroute(ruta_colab)
