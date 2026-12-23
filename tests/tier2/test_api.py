"""Tier 2 — API de la aplicación.

Se levanta la aplicación con las fuentes externas deshabilitadas y con el almacén en una
carpeta temporal, para que las pruebas no salgan a la red ni toquen los expedientes reales.
"""

from __future__ import annotations

import importlib
import json
import os
import uuid
import time

import pytest
from fastapi.testclient import TestClient

from app.puertos.repositorio import RepositorioNoDisponible
from app.servicios.archivos_en_uso import eliminar_aunque_este_en_uso
from app.servicios.inventario_documentos import NOMBRE_INVENTARIO

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CARPETA_MUESTRA = os.path.join(RAIZ, "doc")

pytestmark = pytest.mark.tier2


@pytest.fixture(scope="module")
def cliente(tmp_path_factory):
    almacen = tmp_path_factory.mktemp("almacen")
    datos = tmp_path_factory.mktemp("datos")
    respaldos = tmp_path_factory.mktemp("respaldos")
    anteriores = {
        clave: os.environ.get(clave)
        for clave in (
            "SUPERVISION_ALMACEN",
            "SUPERVISION_SQLITE_RUTA",
            "SUPERVISION_RESPALDOS",
            "SUPERVISION_MOTOR_BD",
            "SUPERVISION_FUENTES_HABILITADAS",
            "SUPERVISION_IA_PROVEEDOR",
            "SUPERVISION_PG_PUERTO",
        )
    }
    os.environ["SUPERVISION_ALMACEN"] = str(almacen)
    os.environ["SUPERVISION_SQLITE_RUTA"] = str(datos / "supervision.db")
    os.environ["SUPERVISION_RESPALDOS"] = str(respaldos)
    os.environ["SUPERVISION_MOTOR_BD"] = "sqlite"
    os.environ["SUPERVISION_FUENTES_HABILITADAS"] = ""
    os.environ["SUPERVISION_IA_PROVEEDOR"] = "ninguno"
    os.environ["SUPERVISION_PG_PUERTO"] = "1"

    from app import config, main

    importlib.reload(config)
    importlib.reload(main)
    with TestClient(main.aplicacion) as cliente:
        yield cliente

    for clave, valor in anteriores.items():
        if valor is None:
            os.environ.pop(clave, None)
        else:
            os.environ[clave] = valor
    importlib.reload(config)
    importlib.reload(main)


def test_la_pagina_de_inicio_se_entrega(cliente) -> None:
    respuesta = cliente.get("/")
    assert respuesta.status_code == 200
    assert "Dashboard de contratos" in respuesta.text
    assert 'lang="es-CO"' in respuesta.text


def test_la_salud_informa_el_estado_real(cliente, monkeypatch) -> None:
    from app import config

    monkeypatch.setenv("GEMINI_API_KEY", "clave-no-debe-activar-ia-por-defecto")
    cfg = config.cargar()
    assert cfg.proveedor_ia == "ninguno"
    assert cfg.proveedor_vision == "ninguno"
    datos = cliente.get("/salud").json()

    assert datos["estado"] == "listo"
    assert datos["plantilla"] is True
    assert datos["persistencia"] == "sqlite"
    assert datos["aviso_persistencia"] == ""
    assert "respaldos" in datos
    assert datos["asistente"] == {"proveedor": "ninguno", "disponible": False}
    assert datos["vision_polizas"] == {"proveedor": "ninguno", "disponible": False}
    assert "opencv" in datos["lectura_poliza_local"]
    assert datos["reglas"] >= 38


def test_el_catalogo_expone_las_reglas_con_su_fundamento(cliente) -> None:
    datos = cliente.get("/api/catalogo").json()

    identificadores = [regla["identificador"] for regla in datos["reglas"]]
    assert "PR-04" in identificadores
    assert all(regla["fundamento"] for regla in datos["reglas"])
    assert "estudio_mercado" in datos["tipos_documento"]
    assert ".pdf" in datos["extensiones"]


def test_cargar_sin_archivos_es_un_error_de_peticion(cliente) -> None:
    respuesta = cliente.post("/api/expedientes", files=[])
    assert respuesta.status_code in (400, 422)


def test_cargar_un_archivo_vacio_se_rechaza(cliente) -> None:
    respuesta = cliente.post(
        "/api/expedientes", files=[("archivos", ("vacio.pdf", b"", "application/pdf"))]
    )
    assert respuesta.status_code == 400
    assert "vacíos" in respuesta.json()["detail"]


def test_cargar_un_archivo_con_formato_no_admitido_devuelve_mensaje_claro(cliente) -> None:
    respuesta = cliente.post(
        "/api/expedientes",
        files=[("archivos", ("programa.exe", b"MZ-binario", "application/octet-stream"))],
    )
    assert respuesta.status_code == 400
    assert "formato admitido" in respuesta.json()["detail"]


def test_analizar_un_expediente_inexistente_devuelve_404(cliente) -> None:
    respuesta = cliente.post("/api/expedientes/inexistente/analizar", json={})
    assert respuesta.status_code == 404


@pytest.fixture
def contrato_aparte(monkeypatch) -> None:
    """Oculta los contratos de otras pruebas del módulo, que la carga reutilizaría."""
    from app import main

    monkeypatch.setattr(main, "_contratos_que_pueden_recibir", lambda _propietario: [])


def test_obtener_un_analisis_inexistente_devuelve_404(cliente) -> None:
    assert cliente.get("/api/analisis/sin-clave").status_code == 404


@pytest.fixture(scope="module")
def analisis_del_ejemplo(cliente) -> dict:
    """Carga el expediente de ejemplo y lo analiza una vez para todo el módulo."""
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    carga = cliente.post("/api/expedientes/ejemplo")
    assert carga.status_code == 200, carga.text
    expediente = carga.json()["expediente"]
    analisis = cliente.post(f"/api/expedientes/{expediente}/analizar", json={})
    assert analisis.status_code == 200, analisis.text
    return analisis.json()


def test_el_ejemplo_se_carga_y_se_clasifica(analisis_del_ejemplo) -> None:
    documentos = analisis_del_ejemplo["expediente"]["documentos"]
    assert len(documentos) >= 21
    tipos = {d["nombre"]: d["tipo"] for d in documentos}
    assert tipos["CO1_PCCNTR_10147763_En ejecución.pdf"] == "contrato"
    assert tipos["COMPROMISO_389026.pdf"] == "registro_presupuestal"
    assert analisis_del_ejemplo["carpeta"]
    assert analisis_del_ejemplo["documentos_visuales"]


def test_el_analisis_devuelve_hallazgos_informe_y_conteos(analisis_del_ejemplo) -> None:
    assert analisis_del_ejemplo["expediente"]["numero_proceso"] == "MC-RS-CGAO-032-2026"
    assert analisis_del_ejemplo["expediente"]["valor_adjudicado"] == "10318193"
    reglas = {h["regla"] for h in analisis_del_ejemplo["hallazgos"]}
    assert {"PR-04", "LG-11"} <= reglas
    assert analisis_del_ejemplo["conteo_severidad"]["alta"] >= 2
    assert analisis_del_ejemplo["pendientes"]
    assert analisis_del_ejemplo["asistente_disponible"] is False


def test_el_historico_lista_el_analisis_guardado(cliente, analisis_del_ejemplo) -> None:
    datos = cliente.get("/api/analisis").json()
    claves = [fila["identificador"] for fila in datos["analisis"]]
    assert analisis_del_ejemplo["analisis"] in claves


def test_guardar_el_informe_editado_vuelve_a_aplicar_las_reglas(
    cliente, analisis_del_ejemplo
) -> None:
    clave = analisis_del_ejemplo["analisis"]
    informe = dict(analisis_del_ejemplo["informe"])
    informe["numero_contrato"] = {"valor": "CO1.PCCNTR.7891056 de 2026", "origen": None}
    informe["fecha_suscripcion"] = {"valor": "19/06/2026", "origen": None}
    informe["fecha_inicio"] = {"valor": "19/06/2026", "origen": None}
    informe["fecha_terminacion"] = {"valor": "01/01/2026", "origen": None}

    respuesta = cliente.put(f"/api/analisis/{clave}/informe", json={"informe": informe})

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert "LG-12" in {h["regla"] for h in datos["hallazgos"]}
    assert "CONTRATO NRO." not in datos["pendientes"]


def test_el_informe_editado_queda_guardado(cliente, analisis_del_ejemplo) -> None:
    clave = analisis_del_ejemplo["analisis"]
    datos = cliente.get(f"/api/analisis/{clave}").json()
    assert datos["informe"]["numero_contrato"]["valor"] == "CO1.PCCNTR.7891056 de 2026"


def test_guardar_un_informe_ilegible_es_un_error(cliente, analisis_del_ejemplo) -> None:
    clave = analisis_del_ejemplo["analisis"]
    respuesta = cliente.put(f"/api/analisis/{clave}/informe", json={"informe": "no es un objeto"})
    assert respuesta.status_code == 400


def test_descargar_el_informe_en_word(cliente, analisis_del_ejemplo) -> None:
    clave = analisis_del_ejemplo["analisis"]

    respuesta = cliente.post(f"/api/analisis/{clave}/informe.docx")

    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument"
    )
    assert respuesta.content[:2] == b"PK"  # un .docx es un archivo comprimido
    assert int(respuesta.headers["x-campos-pendientes"]) >= 0


def test_descargar_el_anexo_de_analisis(cliente, analisis_del_ejemplo) -> None:
    clave = analisis_del_ejemplo["analisis"]

    respuesta = cliente.post(f"/api/analisis/{clave}/analisis.docx")

    assert respuesta.status_code == 200
    assert respuesta.content[:2] == b"PK"
    # El encabezado llega con el nombre codificado en UTF-8, con los espacios como %20.
    assert "Anexo%20de%20analisis" in respuesta.headers["content-disposition"]


def test_el_anexo_de_un_analisis_inexistente_devuelve_404(cliente) -> None:
    assert cliente.post("/api/analisis/sin-clave/analisis.docx").status_code == 404


def test_la_tienda_virtual_se_habilita_por_configuracion() -> None:
    """La lista de fuentes de la configuración decide qué adaptadores se construyen."""
    import os

    from app import config

    anterior = os.environ.get("SUPERVISION_FUENTES_HABILITADAS")
    os.environ["SUPERVISION_FUENTES_HABILITADAS"] = "secop,tienda_virtual,ipc"
    try:
        configuracion = config.cargar()
        assert configuracion.fuentes_habilitadas == ("secop", "tienda_virtual", "ipc")
    finally:
        if anterior is None:
            os.environ.pop("SUPERVISION_FUENTES_HABILITADAS", None)
        else:
            os.environ["SUPERVISION_FUENTES_HABILITADAS"] = anterior


def test_la_configuracion_lee_los_umbrales_del_entorno() -> None:
    import os

    from app import config

    os.environ["SUPERVISION_MENOR_CUANTIA"] = "1.000.000.000"
    os.environ["SUPERVISION_MINIMO_COTIZACIONES"] = "no es un número"
    try:
        umbrales = config.cargar().umbrales()
        assert str(umbrales.menor_cuantia_entidad) == "1000000000"
        assert umbrales.minimo_cotizaciones == 3  # el valor inválido cae al predeterminado
    finally:
        os.environ.pop("SUPERVISION_MENOR_CUANTIA", None)
        os.environ.pop("SUPERVISION_MINIMO_COTIZACIONES", None)


def test_una_menor_cuantia_ilegible_no_se_adivina() -> None:
    import os

    from app import config

    os.environ["SUPERVISION_MENOR_CUANTIA"] = "mil millones"
    try:
        assert config.cargar().umbrales().menor_cuantia_entidad is None
    finally:
        os.environ.pop("SUPERVISION_MENOR_CUANTIA", None)


def test_el_ejemplo_no_esta_disponible_fuera_del_proyecto(cliente, monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    assert cliente.post("/api/expedientes/ejemplo").status_code == 404


def test_eliminar_el_analisis_borra_tambien_los_documentos(cliente, contrato_aparte) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    carga = cliente.post("/api/expedientes/ejemplo").json()
    analisis = cliente.post(
        f"/api/expedientes/{carga['expediente']}/analizar", json={}
    ).json()

    respuesta = cliente.delete(f"/api/analisis/{analisis['analisis']}")

    assert respuesta.status_code == 200
    assert respuesta.json()["eliminado"] is True
    assert cliente.get(f"/api/analisis/{analisis['analisis']}").status_code == 404


# --------------------------------------------------------------------------------------
# Caminos de error y de configuración
# --------------------------------------------------------------------------------------


def test_cargar_un_documento_real_lo_clasifica(cliente, contrato_aparte) -> None:
    ruta = os.path.join(CARPETA_MUESTRA, "10. CDP_8526.pdf")
    if not os.path.exists(ruta):
        pytest.skip("No está el expediente de muestra.")
    with open(ruta, "rb") as archivo:
        respuesta = cliente.post(
            "/api/expedientes",
            files=[("archivos", ("10. CDP_8526.pdf", archivo.read(), "application/pdf"))],
        )

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["documentos"][0]["tipo"] == "cdp"
    assert datos["documentos"][0]["paginas"] == 2


def test_las_fuentes_de_precio_se_construyen_segun_la_configuracion(monkeypatch) -> None:
    """Se cambia la configuración en caliente: recargar el módulo borraría el histórico."""
    from dataclasses import replace

    from app import main

    monkeypatch.setattr(
        main,
        "CONFIGURACION",
        replace(main.CONFIGURACION, fuentes_habilitadas=("secop", "tienda_virtual")),
    )

    nombres = [getattr(fuente, "nombre", "") for fuente in main._fuentes_precio()]

    assert "SECOP II (datos abiertos)" in nombres
    assert "Tienda Virtual del Estado Colombiano" in nombres


def test_una_carpeta_de_ejemplo_vacia_devuelve_404(cliente, monkeypatch, tmp_path) -> None:
    (tmp_path / "doc").mkdir()
    monkeypatch.chdir(tmp_path)
    respuesta = cliente.post("/api/expedientes/ejemplo")
    assert respuesta.status_code == 404
    assert "vacía" in respuesta.json()["detail"]


class RepositorioCaido:
    """Doble que simula una base que deja de responder después de la comprobación."""

    def guardar(self, analisis):
        raise RepositorioNoDisponible("la base dejó de responder")

    def listar(self, limite: int = 50, usuario_id: str | None = None):
        raise RepositorioNoDisponible("la base dejó de responder")

    def obtener(self, identificador: str):
        raise RepositorioNoDisponible("la base dejó de responder")

    def eliminar(self, identificador: str) -> bool:
        return False


@pytest.fixture
def base_caida(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "_repositorio", lambda: (RepositorioCaido(), "aviso previo"))
    return main


def test_si_la_base_cae_al_listar_se_informa(cliente, base_caida) -> None:
    datos = cliente.get("/api/analisis").json()
    assert datos["analisis"] == []
    assert "dejó de responder" in datos["aviso_persistencia"]


def test_si_la_base_cae_al_analizar_se_guarda_en_memoria(cliente, base_caida) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está el expediente de muestra.")
    carga = cliente.post("/api/expedientes/ejemplo").json()

    respuesta = cliente.post(f"/api/expedientes/{carga['expediente']}/analizar", json={})

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert "dejó de responder" in datos["aviso_persistencia"]
    assert datos["analisis"]


def test_si_la_base_cae_al_guardar_el_informe_se_conserva_en_memoria(
    cliente, monkeypatch
) -> None:
    """La base cae entre el análisis y el guardado del informe editado."""
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está el expediente de muestra.")
    carga = cliente.post("/api/expedientes/ejemplo").json()
    analisis = cliente.post(f"/api/expedientes/{carga['expediente']}/analizar", json={}).json()

    from app import main

    monkeypatch.setattr(main, "_repositorio", lambda: (RepositorioCaido(), "aviso previo"))

    respuesta = cliente.put(
        f"/api/analisis/{analisis['analisis']}/informe", json={"informe": analisis["informe"]}
    )

    assert respuesta.status_code == 200
    assert "dejó de responder" in respuesta.json()["aviso_persistencia"]


def test_un_analisis_sin_carpeta_registrada_se_elimina_igual(cliente) -> None:
    """Un análisis recuperado de una versión anterior puede no tener carpeta asociada."""
    from app import main

    # Contrato propio: el ejemplo se reutiliza y borrarlo dejaría sin datos a las demás pruebas.
    _, clave = _expediente_con_un_xml(cliente, "sin-carpeta.xml")
    repositorio, _ = main._repositorio()
    guardado = repositorio.obtener(clave)
    assert guardado is not None
    guardado.metadatos.pop("carpeta", None)
    repositorio.guardar(guardado)

    respuesta = cliente.delete(f"/api/analisis/{clave}")

    assert respuesta.status_code == 200
    assert respuesta.json()["eliminado"] is True


# --------------------------------------------------------------------------------------
# Guía de documentos y ejemplos
# --------------------------------------------------------------------------------------


def test_el_catalogo_de_fuentes_dice_donde_conseguir_cada_documento(cliente) -> None:
    fuentes = cliente.get("/api/fuentes").json()["fuentes"]
    nombres = [fuente["nombre"] for fuente in fuentes]
    assert "Contrato firmado" in nombres
    assert all(fuente["donde"] and fuente["expide"] for fuente in fuentes)
    assert {fuente["etapa"] for fuente in fuentes} == {"precontractual", "contractual", "ejecucion"}


def test_el_analisis_del_ejemplo_explica_que_falta(cliente, analisis_del_ejemplo) -> None:
    cobertura = analisis_del_ejemplo["cobertura"]
    estado = {fuente["tipo"]: fuente["presente"] for fuente in cobertura["fuentes"]}

    assert estado["cdp"] is True
    assert estado["estudios_previos"] is True
    assert estado["contrato"] is True
    faltan = [fuente["nombre"] for fuente in cobertura["faltantes"]]
    assert "Contrato firmado" not in faltan
    # Aunque haya un PDF de póliza, si su carátula está en imagen el número queda pendiente.
    assert "Facturas electrónicas del periodo" in faltan
    por_campo = cobertura["fuente_por_campo"]
    assert "FECHA DE INICIO" not in por_campo  # lo trae el contrato celebrado
    assert (
        por_campo["PERIODO DEL INFORME"]["nombre"]
        == "Acta de recibo a satisfacción e informe del contratista"
    )


def test_los_documentos_y_paginas_en_imagen_se_pueden_visualizar(
    cliente, analisis_del_ejemplo
) -> None:
    carpeta = analisis_del_ejemplo["carpeta"]
    respuesta = cliente.get(f"/api/expedientes/{carpeta}/archivos/10. CDP_8526.pdf")
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"] == "application/pdf"

    imagen = cliente.get(f"/api/expedientes/{carpeta}/archivos/10. CDP_8526.pdf/pagina/1.png")
    assert imagen.status_code == 200
    assert imagen.headers["content-type"] == "image/png"
    assert imagen.content.startswith(b"\x89PNG\r\n\x1a\n")

    assert (
        cliente.get(
            f"/api/expedientes/{carpeta}/archivos/10. CDP_8526.pdf/pagina/99.png"
        ).status_code
        == 400
    )
    assert (
        cliente.get(f"/api/expedientes/{carpeta}/archivos/no-existe.pdf").status_code
        == 404
    )
    assert (
        cliente.get(
            "/api/expedientes/inexistente/archivos/10. CDP_8526.pdf/pagina/1.png"
        ).status_code
        == 404
    )

    if any(
        d["nombre"] == "CUM_100087722_0 VELEZ.pdf"
        for d in analisis_del_ejemplo["documentos_visuales"]
    ):
        poliza = next(
            d
            for d in analisis_del_ejemplo["documentos_visuales"]
            if d["nombre"] == "CUM_100087722_0 VELEZ.pdf"
        )
        assert poliza["paginas_sin_texto"] == [1, 2, 3, 14, 15]
        img_poliza = cliente.get(
            f"/api/expedientes/{carpeta}/archivos/CUM_100087722_0 VELEZ.pdf/pagina/1.png"
        )
        assert img_poliza.status_code == 200
        assert img_poliza.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_el_ejemplo_completo_no_tiene_pendientes(cliente) -> None:
    datos = cliente.get("/api/ejemplos/completo").json()
    assert datos["pendientes"] == []
    assert datos["resumen"]["contrato"] == "CO1.PCCNTR.0000001 de 2026"
    assert datos["resumen"]["polizas"] == 2


def test_el_ejemplo_completo_se_descarga_identico_al_word_de_referencia(
    cliente, informe_referencia, tmp_path
) -> None:
    from app.adaptadores.volcado_docx import volcar_documento

    respuesta = cliente.post("/api/ejemplos/completo/informe.docx")

    assert respuesta.status_code == 200
    destino = tmp_path / "completo.docx"
    destino.write_bytes(respuesta.content)
    assert volcar_documento(str(destino)) == informe_referencia


def test_sin_el_archivo_del_ejemplo_completo_responde_404(cliente, monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    assert cliente.get("/api/ejemplos/completo").status_code == 404


def test_un_ejemplo_completo_ilegible_responde_500(cliente, monkeypatch, tmp_path) -> None:
    (tmp_path / "ejemplos").mkdir()
    (tmp_path / "ejemplos" / "informe_completo.json").write_text('"no es un objeto"', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert cliente.get("/api/ejemplos/completo").status_code == 500


def test_la_pagina_obliga_a_revalidar_y_versiona_sus_recursos(cliente) -> None:
    from app import main

    huella = main.version_de_recursos()
    pagina = cliente.get("/")
    assert pagina.headers["cache-control"] == "no-cache"
    assert f"/estaticos-v/{huella}/js/aplicacion.js" in pagina.text
    assert f"/estaticos-v/{huella}/css/estilos.css" in pagina.text
    # La huella también viaja en el documento, para poder compararla con la de /salud.
    assert f'data-recursos="{huella}"' in pagina.text
    assert "{{" not in pagina.text

    # La ruta de siempre sigue sirviendo y sigue obligando a revalidar.
    script = cliente.get("/estaticos/js/aplicacion.js")
    assert script.headers["cache-control"] == "no-cache"
    assert "function conectarEventos()" in script.text


def test_los_modulos_importados_tambien_llegan_versionados(cliente) -> None:
    """Regresión del problema real: los módulos viajaban con una URL que nunca cambiaba.

    Las hojas y los módulos se importan con rutas relativas, así que al servir la entrada bajo
    la ruta con huella, cada ``@import`` y cada ``import`` hereda la versión.
    """
    from app import main

    huella = main.version_de_recursos()
    for recurso in (
        "css/estilos.css",
        "css/modulos/tokens.css",
        "css/modulos/entrega.css",
        "js/aplicacion.js",
        "js/modulos/entrega.js",
    ):
        respuesta = cliente.get(f"/estaticos-v/{huella}/{recurso}")
        assert respuesta.status_code == 200, recurso
        assert respuesta.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_una_huella_que_ya_no_esta_vigente_vuelve_a_revalidar(cliente) -> None:
    """Cubre la ventana del despliegue: una pestaña vieja no debe guardar copias perpetuas."""
    respuesta = cliente.get(f"/estaticos-v/{'0' * 12}/css/estilos.css")
    assert respuesta.status_code == 200
    assert respuesta.headers["cache-control"] == "no-cache"


def test_una_huella_mal_formada_o_una_ruta_que_sube_de_nivel_no_se_sirven(cliente) -> None:
    from app import main

    huella = main.version_de_recursos()
    assert cliente.get("/estaticos-v/no-hex/css/estilos.css").status_code == 404
    assert cliente.get(f"/estaticos-v/{huella}/../../main.py").status_code == 404
    assert cliente.get(f"/estaticos-v/{huella}/css/no-existe.css").status_code == 404


def test_las_plantillas_no_dejan_rutas_de_recursos_sin_versionar() -> None:
    """Guardia: un ``<link>`` o un ``<script src>`` nuevo sin versión rompe esta prueba.

    Antes el versionado era un reemplazo de texto que, al no encontrar el literal, no hacía
    nada y servía la página como si todo estuviera bien.
    """
    carpeta = os.path.join(RAIZ, "app", "web", "templates")
    for nombre in ("index.html", "verificar_entrega.html"):
        with open(os.path.join(carpeta, nombre), encoding="utf-8") as archivo:
            contenido = archivo.read()
        assert '"/estaticos/' not in contenido, nombre
        assert contenido.count("{{ base_estaticos }}") >= 2, nombre


def test_la_huella_mide_el_contenido_y_no_la_fecha_de_modificacion(tmp_path, monkeypatch) -> None:
    """Con una huella por fecha, cada despliegue obligaría a redescargar todos los recursos."""
    from app import main

    estaticos = tmp_path / "static" / "css"
    estaticos.mkdir(parents=True)
    hoja = estaticos / "estilos.css"
    hoja.write_text("body { color: #000; }", encoding="utf-8")
    monkeypatch.setattr(main, "RAIZ_WEB", str(tmp_path))

    primera = main._calcular_version_de_recursos()
    os.utime(hoja, (0, 0))
    assert main._calcular_version_de_recursos() == primera

    hoja.write_text("body { color: #111; }", encoding="utf-8")
    assert main._calcular_version_de_recursos() != primera


def test_la_salud_sella_la_version_que_esta_sirviendo(cliente, monkeypatch) -> None:
    """Sin este sello, «el navegador guardó una copia vieja» y «el despliegue no tomó» se ven igual."""
    from app import main

    datos = cliente.get("/salud").json()
    version = datos["version"]
    assert version["recursos"] == main.version_de_recursos()
    assert version["aplicacion"] == main.aplicacion.version
    assert version["commit"] == "desconocido"

    monkeypatch.setattr(main.CONFIGURACION, "commit", "a1b2c3d", raising=False)
    assert cliente.get("/salud").json()["version"]["commit"] == "a1b2c3d"


def test_la_salud_dice_si_el_precalentamiento_de_arranque_ya_termino(cliente) -> None:
    """Sin este dato, una espera agotada por el arranque parece un defecto de la interfaz."""
    estado = cliente.get("/salud").json()["precalentamiento"]

    assert set(estado) == {"ejemplo", "inventarios"}
    assert all(isinstance(valor, bool) for valor in estado.values())


def test_sin_carpeta_de_ejemplo_el_precalentamiento_queda_dado_por_terminado(
    tmp_path, monkeypatch
) -> None:
    """Quien espera el precalentamiento no debe esperar un trabajo que nunca va a ocurrir."""
    from app import main

    # Sin carpeta «doc» y sin contratos por precalentar no hay nada que leer.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.CONFIGURACION, "precalentar_contratos", 0, raising=False)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "ejemplo", False)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "inventarios", False)

    main.precalentar_ejemplo()

    assert main.estado_precalentamiento() == {"ejemplo": True, "inventarios": True}


def test_con_carpeta_de_ejemplo_el_precalentamiento_termina_en_su_hilo(
    tmp_path, monkeypatch
) -> None:
    """Regresión: el hilo no publicaba su avance y la espera no tenía cómo terminar."""
    from app import main

    (tmp_path / "doc").mkdir()
    monkeypatch.chdir(tmp_path)
    leidas: list[object] = []
    monkeypatch.setattr(main, "clasificar_documentos", lambda rutas: leidas.append(rutas))
    monkeypatch.setattr(main.CONFIGURACION, "precalentar_ejemplo", True)
    monkeypatch.setattr(main.CONFIGURACION, "precalentar_contratos", 0, raising=False)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "ejemplo", False)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "inventarios", False)

    main.precalentar_ejemplo()

    limite = time.time() + 30
    while time.time() < limite and not all(main.estado_precalentamiento().values()):
        time.sleep(0.05)
    assert main.estado_precalentamiento() == {"ejemplo": True, "inventarios": True}
    assert len(leidas) == 1


def test_con_la_lectura_del_ejemplo_apagada_no_se_lee_la_carpeta(
    tmp_path, monkeypatch
) -> None:
    """Regresión: cada cliente de prueba leía ``doc/`` y agotaba el plazo del push."""
    from app import config, main

    assert config.cargar().precalentar_ejemplo is False, "la suite debe apagarla"
    monkeypatch.delenv("SUPERVISION_PRECALENTAR_EJEMPLO")
    assert config.cargar().precalentar_ejemplo is True, "la aplicación la conserva encendida"

    (tmp_path / "doc").mkdir()
    monkeypatch.chdir(tmp_path)
    leidas: list[object] = []
    monkeypatch.setattr(main, "clasificar_documentos", lambda rutas: leidas.append(rutas))
    monkeypatch.setattr(main.CONFIGURACION, "precalentar_ejemplo", False)
    monkeypatch.setattr(main.CONFIGURACION, "precalentar_contratos", 0, raising=False)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "ejemplo", False)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "inventarios", False)

    main.precalentar_ejemplo()

    assert main.estado_precalentamiento() == {"ejemplo": True, "inventarios": True}
    assert leidas == []


def test_sin_ejemplo_pero_con_contratos_el_precalentamiento_sigue_en_su_hilo(
    tmp_path, monkeypatch
) -> None:
    """Sin carpeta «doc» todavía queda el inventario de los contratos recientes por dejar listo."""
    from app import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.CONFIGURACION, "precalentar_contratos", 3, raising=False)
    monkeypatch.setattr(main, "_precalentar_inventarios", lambda limite: 0)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "ejemplo", False)
    monkeypatch.setitem(main._PRECALENTAMIENTO, "inventarios", False)

    main.precalentar_ejemplo()

    # El ejemplo se da por listo de inmediato, porque no hay nada que leer.
    assert main.estado_precalentamiento()["ejemplo"] is True
    limite = time.time() + 30
    while time.time() < limite and not main.estado_precalentamiento()["inventarios"]:
        time.sleep(0.05)
    assert main.estado_precalentamiento() == {"ejemplo": True, "inventarios": True}


def test_el_token_del_enlace_publico_sale_escapado(cliente) -> None:
    """Regresión: el escape dejó de ser manual y lo hace el autoescape de la plantilla."""
    respuesta = cliente.get('/verificar/x"><b onerror=alert(1)')
    assert respuesta.status_code == 200
    assert '<b onerror=alert(1)' not in respuesta.text
    assert "&lt;b onerror=alert(1)" in respuesta.text


def test_la_huella_se_recalcula_una_sola_vez_en_produccion(monkeypatch) -> None:
    """En producción el proceso no tiene recarga y la imagen es de solo lectura."""
    from app import main

    llamadas = []
    monkeypatch.setattr(main, "_HUELLA_RECURSOS", "")
    monkeypatch.setattr(main, "_HUELLA_RECURSOS_SELLO", 0.0)
    monkeypatch.setattr(
        main, "_calcular_version_de_recursos", lambda: (llamadas.append(1), "abc123def456")[1]
    )
    monkeypatch.setattr(type(main.CONFIGURACION), "es_produccion", property(lambda self: True))

    assert main.version_de_recursos() == "abc123def456"
    assert main.version_de_recursos() == "abc123def456"
    assert len(llamadas) == 1


def test_el_analisis_trae_el_plan_de_accion(analisis_del_ejemplo) -> None:
    plan = analisis_del_ejemplo["cobertura"]["plan_accion"]
    assert plan["listo_para_firmar"] is False
    assert any(
        d["nombre"] == "Facturas electrónicas del periodo" for d in plan["documentos_faltantes"]
    )
    assert all(d["donde"] for d in plan["documentos_faltantes"])
    primeras = [r["severidad"] for r in plan["recomendaciones"][:2]]
    assert primeras == ["alta", "alta"]
    reglas = [r["regla"] for r in plan["recomendaciones"]]
    assert len(reglas) == len(set(reglas))  # una recomendación por regla


def test_descargar_informe_y_anexo_no_contamina_reanalisis(cliente, contrato_aparte) -> None:
    ruta_cdp = os.path.join(CARPETA_MUESTRA, "10. CDP_8526.pdf")
    if not os.path.exists(ruta_cdp):
        pytest.skip("No está el expediente de muestra.")
    from app import main

    with open(ruta_cdp, "rb") as archivo:
        carga = cliente.post(
            "/api/expedientes",
            files=[("archivos", ("10. CDP_8526.pdf", archivo.read(), "application/pdf"))],
        )
    assert carga.status_code == 200
    carpeta = carga.json()["expediente"]

    primer_analisis = cliente.post(f"/api/expedientes/{carpeta}/analizar", json={})
    assert primer_analisis.status_code == 200
    clave = primer_analisis.json()["analisis"]

    assert cliente.post(f"/api/analisis/{clave}/informe.docx").status_code == 200
    assert cliente.post(f"/api/analisis/{clave}/analisis.docx").status_code == 200

    carpeta_salidas = os.path.join(main.expedientes.ruta(carpeta), "salidas")
    assert os.path.isdir(carpeta_salidas)
    en_salidas = sorted(os.listdir(carpeta_salidas))
    assert len([n for n in en_salidas if n.lower().endswith(".docx")]) == 2
    # El inventario de documentos también se guarda en «salidas», y justamente por eso no
    # entra a la clasificación: lo que el expediente ofrece como fuentes sigue siendo un solo
    # archivo, y el reanálisis de abajo lo confirma.
    assert NOMBRE_INVENTARIO in en_salidas
    assert [os.path.basename(p) for p in main.expedientes.archivos(carpeta)] == ["10. CDP_8526.pdf"]

    segundo_analisis = cliente.post(f"/api/expedientes/{carpeta}/analizar", json={})
    assert segundo_analisis.status_code == 200
    nombres = [doc["nombre"] for doc in segundo_analisis.json()["expediente"]["documentos"]]
    assert nombres == ["10. CDP_8526.pdf"]


def test_guardar_informe_enriquece_obligaciones_y_respeta_edicion_manual(cliente, contrato_aparte) -> None:
    ruta_ep = os.path.join(CARPETA_MUESTRA, "3.E.P MC- RS -CGAO -032- 2026.pdf")
    ruta_cto = os.path.join(CARPETA_MUESTRA, "CO1_PCCNTR_10147763_En ejecución.pdf")
    if not (os.path.exists(ruta_ep) and os.path.exists(ruta_cto)):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    from copy import deepcopy

    from app import main

    with open(ruta_ep, "rb") as f_ep, open(ruta_cto, "rb") as f_cto:
        carga = cliente.post(
            "/api/expedientes",
            files=[
                ("archivos", ("3.E.P MC- RS -CGAO -032- 2026.pdf", f_ep.read(), "application/pdf")),
                ("archivos", ("CO1_PCCNTR_10147763_En ejecución.pdf", f_cto.read(), "application/pdf")),
            ],
        )
    assert carga.status_code == 200
    analisis = cliente.post(f"/api/expedientes/{carga.json()['expediente']}/analizar", json={})
    assert analisis.status_code == 200
    datos_iniciales = analisis.json()
    clave = datos_iniciales["analisis"]

    repositorio, _ = main._repositorio()
    guardado = repositorio.obtener(clave)
    assert guardado is not None
    facturas_originales = guardado.expediente.facturas
    aportes_originales = guardado.expediente.aportes_seguridad_social

    informe = deepcopy(datos_iniciales["informe"])
    obligaciones = informe["obligaciones"]
    assert len(obligaciones) >= 10

    # Deja una obligación editada a mano para comprobar que el cruce automático no la sobrescribe.
    idx_manual = next(
        i
        for i, ob in enumerate(obligaciones)
        if "garant" in ob["texto"].lower()
        or "póliza" in ob["texto"].lower()
        or "poliza" in ob["texto"].lower()
    )
    obligaciones[idx_manual]["actividad"] = "Editada a mano por el supervisor"
    obligaciones[idx_manual]["evidencia"] = "Soporte manual conservado"

    # Garantiza además filas vacías explícitas para póliza, factura y seguridad social.
    obligaciones.extend(
        [
            {
                "numero": 91,
                "grupo": "general",
                "texto": "Constituir la garantía única y pólizas exigidas en el contrato.",
                "actividad": "",
                "evidencia": "",
                "origen": None,
            },
            {
                "numero": 92,
                "grupo": "general",
                "texto": "Presentar factura electrónica correspondiente al pago del periodo.",
                "actividad": "",
                "evidencia": "",
                "origen": None,
            },
            {
                "numero": 93,
                "grupo": "general",
                "texto": "Acreditar el pago de aportes a seguridad social integral y parafiscales.",
                "actividad": "",
                "evidencia": "",
                "origen": None,
            },
        ]
    )

    informe["garantias"] = [
        {
            "titulo": "Cumplimiento",
            "aseguradora": "Seguros del Estado",
            "numero_poliza": "100087722-0",
            "certificado": "0",
            "fecha_expedicion": "2026-11-11",
            "fecha_aprobacion": None,
            "amparos": [],
        }
    ]
    informe["avance_financiero"] = [
        {
            "fecha": "2026-11-20",
            "numero_factura": "FE-1042",
            "valor_facturado": "10318193",
            "valor_ejecutado": "10318193",
            "saldo": "0",
            "porcentaje": "100",
        }
    ]
    informe["seguridad_social"] = [
        {
            "conceptos": "SALUD, PENSIÓN Y ARL",
            "periodo": "2026-11",
            "planilla": "99887766",
            "fecha_pago": "2026-11-15",
        }
    ]

    respuesta = cliente.put(f"/api/analisis/{clave}/informe", json={"informe": informe})
    assert respuesta.status_code == 200
    resultado = respuesta.json()
    assert "informe" in resultado

    devueltas = resultado["informe"]["obligaciones"]
    assert devueltas[idx_manual]["actividad"] == "Editada a mano por el supervisor"
    assert devueltas[idx_manual]["evidencia"] == "Soporte manual conservado"

    por_num = {ob["numero"]: ob for ob in devueltas if ob["numero"] in (91, 92, 93)}
    assert "100087722-0" in por_num[91]["evidencia"]
    assert por_num[91]["actividad"]
    assert "FE-1042" in por_num[92]["evidencia"]
    assert por_num[92]["actividad"]
    assert "99887766" in por_num[93]["evidencia"]
    assert por_num[93]["actividad"]

    # También auto-diligencia obligaciones vacías reales (#3, #6, #9 cuando correspondan).
    for ob in devueltas:
        texto_l = ob["texto"].lower()
        if "póliza" in texto_l or "poliza" in texto_l:
            assert ob["actividad"]
            assert ob["evidencia"]
        if "factura" in texto_l:
            assert ob["actividad"]
            assert ob["evidencia"]
        if "seguridad social" in texto_l and "integral" in texto_l:
            assert ob["actividad"]
            assert ob["evidencia"]

    # El expediente histórico original no se mutó al usar copia enriquecida.
    assert guardado.expediente.facturas == facturas_originales
    assert guardado.expediente.aportes_seguridad_social == aportes_originales


def test_borrador_completo_endpoint_y_precarga_automatica(cliente, contrato_aparte) -> None:
    ruta_ep = os.path.join(CARPETA_MUESTRA, "3.E.P MC- RS -CGAO -032- 2026.pdf")
    ruta_cto = os.path.join(CARPETA_MUESTRA, "CO1_PCCNTR_10147763_En ejecución.pdf")
    if not (os.path.exists(ruta_ep) and os.path.exists(ruta_cto)):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    with open(ruta_ep, "rb") as f_ep, open(ruta_cto, "rb") as f_cto:
        carga = cliente.post(
            "/api/expedientes",
            files=[
                ("archivos", ("3.E.P MC- RS -CGAO -032- 2026.pdf", f_ep.read(), "application/pdf")),
                ("archivos", ("CO1_PCCNTR_10147763_En ejecución.pdf", f_cto.read(), "application/pdf")),
            ],
        )
    assert carga.status_code == 200
    analisis = cliente.post(f"/api/expedientes/{carga.json()['expediente']}/analizar", json={})
    assert analisis.status_code == 200
    datos_iniciales = analisis.json()
    informe = datos_iniciales["informe"]
    assert informe["borrador_activo"] is True
    assert all(ob["actividad"].strip() and ob["evidencia"].strip() for ob in informe["obligaciones"])
    assert all("NO se exigirá" not in ob["texto"] for ob in informe["obligaciones"])
    resaltados = {ob["resaltado"] for ob in informe["obligaciones"]}
    assert "por_confirmar" in resaltados

    clave = datos_iniciales["analisis"]
    respuesta = cliente.post(f"/api/analisis/{clave}/borrador-completo")
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["informe"]["borrador_activo"] is True
    assert "eliminar_ejemplo" in datos["informe"]["resaltado_siga"]


def test_agregar_documentos_a_contrato_guardado_y_eliminar_archivo(cliente, contrato_aparte) -> None:
    ruta_cdp = os.path.join(CARPETA_MUESTRA, "10. CDP_8526.pdf")
    if not os.path.exists(ruta_cdp):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")

    with open(ruta_cdp, "rb") as archivo:
        bytes_cdp = archivo.read()

    carga = cliente.post(
        "/api/expedientes",
        files=[("archivos", ("10. CDP_8526.pdf", bytes_cdp, "application/pdf"))],
    )
    assert carga.status_code == 200
    exp_id = carga.json()["expediente"]

    analisis = cliente.post(f"/api/expedientes/{exp_id}/analizar", json={})
    assert analisis.status_code == 200
    clave = analisis.json()["analisis"]

    # Consultar detalle devuelve el inventario de documentos y la carpeta.
    detalle = cliente.get(f"/api/analisis/{clave}")
    assert detalle.status_code == 200
    assert len(detalle.json()["documentos"]) == 1
    assert detalle.json()["carpeta"] == exp_id

    # Agregar un archivo adicional al mismo contrato guardado y re-analizar.
    factura_xml = b"<Invoice><ID>FE-9001</ID></Invoice>"
    agregado = cliente.post(
        f"/api/analisis/{clave}/documentos?reanalizar=true",
        files=[("archivos", ("factura_fe9001.xml", factura_xml, "application/xml"))],
    )
    assert agregado.status_code == 200
    datos_agregado = agregado.json()
    assert datos_agregado["analisis"] == clave
    assert datos_agregado["agregados"] == 1
    assert len(datos_agregado["documentos"]) == 2

    # El listado enriquecido refleja los dos documentos del contrato.
    listado = cliente.get("/api/analisis").json()["analisis"]
    fila = next(item for item in listado if item["identificador"] == clave)
    assert fila["total_documentos"] == 2
    assert any(d["nombre"] == "factura_fe9001.xml" for d in fila["documentos"])

    # Archivo vacío se rechaza con 400.
    vacio = cliente.post(
        f"/api/analisis/{clave}/documentos",
        files=[("archivos", ("vacio.xml", b"", "application/xml"))],
    )
    assert vacio.status_code == 400

    # Eliminar archivo puntual del expediente.
    borrado = cliente.delete(f"/api/expedientes/{exp_id}/archivos/factura_fe9001.xml")
    assert borrado.status_code == 200
    assert borrado.json()["eliminado"] is True
    assert len(borrado.json()["documentos"]) == 1
    assert cliente.delete(f"/api/expedientes/{exp_id}/archivos/no_existe.pdf").status_code == 404


def test_api_verificacion_web_asistida_de_garantias(cliente, analisis_del_ejemplo) -> None:
    portales = cliente.get("/api/garantias/portales")
    assert portales.status_code == 200
    assert any(
        "mundialseguros.com.co" in p["url_consulta"] for p in portales.json()["portales"]
    )

    clave = analisis_del_ejemplo["analisis"]
    prep = cliente.post(
        f"/api/analisis/{clave}/garantias/0/preparar-verificacion",
        json={
            "garantia": {
                "titulo": "GARANTÍA ÚNICA DE CUMPLIMIENTO",
                "aseguradora": "Seguros mundial",
                "numero_poliza": "B-100087722",
                "anexo": "0",
                "certificado": "22340752",
                "codigo_seguridad": "L2rE1qZPvO1TIQHuUqUnfg==",
            }
        },
    )
    assert prep.status_code == 200
    ficha = prep.json()["ficha"]
    assert ficha["url_consulta"] == "https://productos.mundialseguros.com.co"
    assert ficha["requiere_captcha"] is True
    assert "L2rE1qZPv01TIQHuUqUnfg==" in ficha["variantes_codigo_seguridad"]

    vacio = cliente.post(
        f"/api/analisis/{clave}/garantias/0/aplicar-verificacion",
        json={"texto_portal": ""},
    )
    assert vacio.status_code == 400

    aplicada = cliente.post(
        f"/api/analisis/{clave}/garantias/0/aplicar-verificacion",
        json={
            "garantia": {
                "titulo": "GARANTÍA ÚNICA DE CUMPLIMIENTO",
                "aseguradora": "Seguros mundial",
                "numero_poliza": "",
                "anexo": "0",
                "certificado": "",
                "codigo_seguridad": "L2rE1qZPv01TIQHuUqUnfg==",
                "amparos": [
                    {
                        "nombre": "Cumplimiento del contrato",
                        "desde": "2026-11-18",
                        "hasta": "2027-06-18",
                        "valor": "1031819",
                        "resaltado_valor": "por_confirmar",
                    },
                    {
                        "nombre": "Calidad y correcto funcionamiento de los bienes",
                        "desde": "2026-11-18",
                        "hasta": "2027-06-18",
                        "valor": "2063639",
                        "resaltado_valor": "por_confirmar",
                    },
                ],
            },
            "texto_portal": (
                "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
                "Estado: Vigente\n"
                "No. Póliza: B-100087722\n"
                "No. Anexo: 0\n"
                "No. Certificado: 22340752\n"
                "Fecha de expedición: 19/11/2026\n"
                "Cumplimiento del contrato Desde 18/11/2026 Hasta 18/06/2027 $1.031.819,30\n"
                "Calidad y correcto funcionamiento de los bienes Desde 18/11/2026 Hasta 18/06/2027 $2.063.638,60\n"
            ),
        },
    )
    assert aplicada.status_code == 200
    garantia = aplicada.json()["garantia"]
    assert garantia["numero_poliza"] == "B-100087722"
    assert garantia["certificado"] == "22340752"
    assert garantia["estado_verificacion_web"] == "verificada_portal"
    assert garantia["amparos"][0]["resaltado_valor"] == "ninguno"

    docx_resp = cliente.post(f"/api/analisis/{clave}/informe.docx")
    assert docx_resp.status_code == 200

    inexistente = cliente.post(
        f"/api/analisis/{clave}/garantias/99/preparar-verificacion",
        json={},
    )
    assert inexistente.status_code == 404


def test_vista_previa_universal_y_riesgos_sancion_en_api(
    cliente, analisis_del_ejemplo
) -> None:
    import io
    from urllib.parse import quote
    import docx
    from openpyxl import Workbook

    # 1. El análisis incluye riesgos de prevención de sanciones en el plan de acción.
    plan = analisis_del_ejemplo["cobertura"]["plan_accion"]
    assert "riesgos_sancion" in plan
    assert len(plan["riesgos_sancion"]) == 6
    assert any(r["identificador"] == "SAN-01" for r in plan["riesgos_sancion"])

    # 2. Vista previa de un PDF real del ejemplo.
    carpeta = analisis_del_ejemplo["carpeta"]
    nombre_pdf = next(
        d["nombre"] for d in analisis_del_ejemplo["documentos"] if d["nombre"].endswith(".pdf")
    )
    vista_pdf = cliente.get(
        f"/api/expedientes/{carpeta}/archivos/{quote(nombre_pdf)}/vista-previa"
    )
    assert vista_pdf.status_code == 200
    datos_pdf = vista_pdf.json()
    assert datos_pdf["modo"] == "visual_y_texto"
    assert datos_pdf["visualizable"] is True
    assert datos_pdf["total_paginas"] >= 1
    assert datos_pdf["paginas"][0]["texto"]

    # 3. Cargar .docx, .xlsx y .xml y verificar sus vistas previas.
    doc_word = docx.Document()
    doc_word.add_paragraph("Informe de actividades del contratista")
    buf_word = io.BytesIO()
    doc_word.save(buf_word)

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Cotizacion"
    hoja.append(["Ítem", "Valor"])
    hoja.append([1, 50000])
    buf_xlsx = io.BytesIO()
    libro.save(buf_xlsx)

    xml_bytes = b"<Invoice><ID>FE-777</ID><UUID>cufe-777</UUID></Invoice>"

    carga = cliente.post(
        "/api/expedientes",
        files=[
            (
                "archivos",
                (
                    "informe_actividades.docx",
                    buf_word.getvalue(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            ),
            (
                "archivos",
                (
                    "cuadro_precios.xlsx",
                    buf_xlsx.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            ),
            ("archivos", ("factura_fe777.xml", xml_bytes, "application/xml")),
        ],
    )
    assert carga.status_code == 200
    exp_id = carga.json()["expediente"]
    assert all(d["previsualizable"] is True for d in carga.json()["documentos"])

    vista_word = cliente.get(
        f"/api/expedientes/{exp_id}/archivos/informe_actividades.docx/vista-previa"
    )
    assert vista_word.status_code == 200
    assert vista_word.json()["modo"] == "documento_word"
    assert "Informe de actividades" in vista_word.json()["paginas"][0]["texto"]

    vista_xlsx = cliente.get(
        f"/api/expedientes/{exp_id}/archivos/cuadro_precios.xlsx/vista-previa"
    )
    assert vista_xlsx.status_code == 200
    assert vista_xlsx.json()["modo"] == "hojas_calculo"
    assert vista_xlsx.json()["paginas"][0]["titulo"] == "Cotizacion"

    vista_xml = cliente.get(
        f"/api/expedientes/{exp_id}/archivos/factura_fe777.xml/vista-previa"
    )
    assert vista_xml.status_code == 200
    assert vista_xml.json()["modo"] == "xml_dian"
    assert vista_xml.json()["metadatos"]["numero_factura"] == "FE-777"

    inexistente_archivo = cliente.get(
        f"/api/expedientes/{exp_id}/archivos/no_existe.pdf/vista-previa"
    )
    assert inexistente_archivo.status_code == 404


class FakeFuenteSecopContraste:
    """Doble tipado del puerto ``FuenteSecopAbierto`` para el contraste bajo demanda."""

    dataset_proveedores = "qmzu-gj57"

    def __init__(self, falla: bool = False) -> None:
        self.falla = falla
        self.llamadas: list[dict[str, str]] = []

    def consultar(
        self, id_contrato: str = "", numero_proceso: str = "", nit_contratista: str = ""
    ):
        from app.dominio.modelos import DatosPublicosSecop, Garantia, ProveedorSecop
        from app.puertos.precios import FuenteNoDisponible

        self.llamadas.append(
            {"id": id_contrato, "proceso": numero_proceso, "nit": nit_contratista}
        )
        if self.falla:
            raise FuenteNoDisponible("SECOP II no responde")
        return DatosPublicosSecop(
            consultado=True,
            id_contrato=id_contrato or "CO1.PCCNTR.10147763",
            numero_proceso=numero_proceso,
            garantias_rechazadas=(
                Garantia(
                    titulo="Cumplimiento",
                    numero_poliza="B-999",
                    estado_verificacion_web="rechazada_secop",
                ),
            ),
            proveedor_publico=ProveedorSecop(
                nit="901498034",
                nombre="GRAN COMERCIALIZADORA DE SANTANDER SAS",
                activo=False,
                direccion="CALLE 10 # 20 - 45",
                telefono="3164203401",
            ),
        )


def test_api_contraste_secop_bajo_demanda(cliente, analisis_del_ejemplo, monkeypatch) -> None:
    from app import main

    clave = analisis_del_ejemplo["analisis"]
    fake = FakeFuenteSecopContraste()
    monkeypatch.setattr(main, "_fuente_secop_abierto", lambda: fake)

    respuesta = cliente.post(f"/api/analisis/{clave}/secop/contrastar")
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["secop"]["proveedor_publico"]["activo"] is False
    assert cuerpo["secop"]["garantias_rechazadas"][0]["numero_poliza"] == "B-999"
    assert cuerpo["expediente"]["datos_secop_abierto"]["proveedor_publico"]["nit"] == "901498034"
    assert fake.llamadas and fake.llamadas[0]["nit"]
    reglas = {h["regla"] for h in cuerpo["hallazgos"]}
    assert "LG-06" in reglas or "LG-11" in reglas

    prep = cliente.post(f"/api/analisis/{clave}/garantias/0/preparar-verificacion", json={})
    assert prep.status_code == 200
    assert prep.json()["ficha"]["contraste_secop"]

    monkeypatch.setattr(main, "_fuente_secop_abierto", lambda: FakeFuenteSecopContraste(True))
    assert cliente.post(f"/api/analisis/{clave}/secop/contrastar").status_code == 502
    monkeypatch.setattr(main, "_fuente_secop_abierto", lambda: None)
    assert cliente.post(f"/api/analisis/{clave}/secop/contrastar").status_code == 503
    assert cliente.post("/api/analisis/no-existe/secop/contrastar").status_code == 404


def test_persistencia_entre_reinicios_y_respaldos_api(tmp_path) -> None:
    almacen = tmp_path / "almacen"
    datos_dir = tmp_path / "datos"
    respaldos_dir = tmp_path / "respaldos"
    # El entorno se guarda y se restaura a mano, no con «monkeypatch»: este caso recarga
    # «app.main» dentro de su «finally», y monkeypatch deshace las variables después del
    # cuerpo de la prueba. Con monkeypatch, esa última recarga volvía a leer las rutas
    # temporales de este caso y dejaba «main.expedientes» y la base SQLite apuntando a ellas
    # para el resto del módulo, que comparte un cliente de alcance de módulo. Las demás
    # pruebas escribían entonces sus inventarios en un almacén ajeno que acumulaba carpetas,
    # y el resultado de «_precalentar_inventarios», que tiene límite, pasaba a depender del
    # orden de ejecución.
    propias = {
        "SUPERVISION_ALMACEN": str(almacen),
        "SUPERVISION_SQLITE_RUTA": str(datos_dir / "supervision.db"),
        "SUPERVISION_RESPALDOS": str(respaldos_dir),
        "SUPERVISION_MOTOR_BD": "sqlite",
        "SUPERVISION_FUENTES_HABILITADAS": "",
        "SUPERVISION_IA_PROVEEDOR": "ninguno",
    }
    anteriores = {clave: os.environ.get(clave) for clave in propias}
    os.environ.update(propias)

    # Simula una carpeta previa en almacen/ antes de encender la app.
    carpeta_previa = almacen / "carpeta_previa"
    carpeta_previa.mkdir(parents=True)
    (carpeta_previa / "factura_previa.xml").write_bytes(b"<Invoice><ID>1</ID></Invoice>")

    from app import config, main

    importlib.reload(config)
    importlib.reload(main)

    try:
        with TestClient(main.aplicacion) as c1:
            # 1. La carpeta previa fue auto-descubierta al arrancar.
            listado_inicial = c1.get("/api/analisis").json()["analisis"]
            assert any(item["carpeta"] == "carpeta_previa" for item in listado_inicial)

            # 2. Subir un archivo nuevo crea registro inmediato antes de analizar.
            subida = c1.post(
                "/api/expedientes",
                files=[("archivos", ("soporte_nuevo.xml", b"<Invoice><ID>2</ID></Invoice>", "application/xml"))],
            )
            assert subida.status_code == 200
            exp_id = subida.json()["expediente"]
            borrador_id = subida.json()["analisis"]

            # 3. Crea instantánea y exporta respaldo del proyecto y del contrato.
            inst = c1.post("/api/respaldos/crear")
            assert inst.status_code == 200
            assert inst.json()["disponible"] is True
            assert len(inst.json()["instantaneas"]) >= 1

            zip_proyecto = c1.get("/api/respaldos/exportar")
            assert zip_proyecto.status_code == 200
            assert zip_proyecto.content[:2] == b"PK"

            zip_contrato = c1.get(f"/api/analisis/{borrador_id}/respaldo.zip")
            assert zip_contrato.status_code == 200
            assert zip_contrato.content[:2] == b"PK"

        # Apagar y volver a encender la aplicación (recarga completa).
        importlib.reload(config)
        importlib.reload(main)
        with TestClient(main.aplicacion) as c2:
            listado_tras_reinicio = c2.get("/api/analisis").json()["analisis"]
            encontrado = next(
                (item for item in listado_tras_reinicio if item["identificador"] == borrador_id),
                None,
            )
            assert encontrado is not None
            assert encontrado["estado"] == "cargado"
            assert encontrado["carpeta"] == exp_id

            # Eliminar y restaurar desde el respaldo ZIP del proyecto.
            assert c2.delete(f"/api/analisis/{borrador_id}").status_code == 200
            restaurado = c2.post(
                "/api/respaldos/restaurar",
                files=[("archivo", ("respaldo.zip", zip_proyecto.content, "application/zip"))],
            )
            assert restaurado.status_code == 200
            assert restaurado.json()["restaurado"] is True
            assert restaurado.json()["tipo"] == "proyecto"
            assert c2.get(f"/api/analisis/{borrador_id}").status_code == 200

            # Respaldo vacío o inválido devuelve 400.
            invalido = c2.post(
                "/api/respaldos/restaurar",
                files=[("archivo", ("vacio.zip", b"", "application/zip"))],
            )
            assert invalido.status_code == 400
    finally:
        for clave, valor in anteriores.items():
            if valor is None:
                os.environ.pop(clave, None)
            else:
                os.environ[clave] = valor
        importlib.reload(config)
        importlib.reload(main)


# --------------------------------------------------------------------------------------
# La constancia de las fuentes sobrevive al guardado
# --------------------------------------------------------------------------------------


def _analisis_propio(main_mod, metadatos: dict[str, str]):
    """Análisis mínimo guardado por la prueba, para no depender del ejemplo compartido."""
    from datetime import datetime, timezone

    from app.dominio.modelos import Expediente, InformeSupervision
    from app.puertos.repositorio import AnalisisGuardado

    guardado = AnalisisGuardado(
        identificador="",
        numero_proceso="MC-PRUEBA-001",
        objeto="Compra de materiales de formación",
        creado=datetime.now(timezone.utc),
        actualizado=datetime.now(timezone.utc),
        expediente=Expediente(numero_proceso="MC-PRUEBA-001"),
        informe=InformeSupervision(),
        metadatos=dict(metadatos),
    )
    repositorio, _ = main_mod._repositorio()
    return repositorio.guardar(guardado)


def test_al_guardar_el_informe_no_desaparece_la_constancia_de_fuentes(cliente) -> None:
    """Antes, al guardar el informe las reglas se re-evaluaban con un contexto vacío: PR-10
    desaparecía de los hallazgos mientras los metadatos seguían diciendo que una fuente no
    había respondido. El análisis se contradecía consigo mismo."""
    from app import main

    clave = _analisis_propio(
        main,
        {
            "estado": "analizado",
            "fuentes_sin_respuesta": "Tienda Virtual del Estado: sin respuesta",
        },
    )
    informe = cliente.get(f"/api/analisis/{clave}").json()["informe"]

    respuesta = cliente.put(f"/api/analisis/{clave}/informe", json={"informe": informe})

    assert respuesta.status_code == 200
    reglas = {hallazgo["regla"] for hallazgo in respuesta.json()["hallazgos"]}
    assert "PR-10" in reglas, "la constancia de la fuente caída no puede perderse al guardar"


def test_el_registro_de_consultas_se_relee_del_analisis_guardado(cliente) -> None:
    from app import main
    from app.adaptadores.serializacion import a_dict
    from app.dominio.modelos import ConsultaExterna, EstadoConsulta, MotivoFallo

    consultas = (
        ConsultaExterna(
            fuente="SECOP II (datos abiertos)",
            dataset="gjp9-cutm",
            estado=EstadoConsulta.SIN_RESPUESTA,
            codigo_http=503,
            motivo=MotivoFallo.ERROR_SERVIDOR,
        ),
    )
    clave = _analisis_propio(
        main,
        {"estado": "analizado", "consultas": json.dumps(a_dict(consultas))},
    )

    releidas = main._consultas_guardadas(main._buscar(clave))

    assert len(releidas) == 1
    assert releidas[0].dataset == "gjp9-cutm"
    assert releidas[0].estado is EstadoConsulta.SIN_RESPUESTA
    assert releidas[0].codigo_http == 503


def test_un_analisis_guardado_sin_registro_sigue_abriendose(cliente) -> None:
    """Compatibilidad: los análisis guardados antes de este cambio no traen la clave."""
    from app import main

    clave = _analisis_propio(main, {"estado": "analizado"})

    assert main._consultas_guardadas(main._buscar(clave)) == ()
    assert cliente.get(f"/api/analisis/{clave}").status_code == 200


def test_un_registro_ilegible_no_tumba_el_analisis(cliente) -> None:
    from app import main

    for crudo in ("no es json", '{"no":"es una lista"}', ""):
        clave = _analisis_propio(main, {"estado": "analizado", "consultas": crudo})
        assert main._consultas_guardadas(main._buscar(clave)) == ()
        assert cliente.get(f"/api/analisis/{clave}").status_code == 200


def test_el_analisis_devuelve_el_registro_de_consultas(analisis_del_ejemplo) -> None:
    consultas = analisis_del_ejemplo["consultas"]

    assert consultas, "la respuesta debe decir qué fuentes se consultaron"
    assert all(consulta["fuente"] for consulta in consultas)
    assert "referencias" in analisis_del_ejemplo


# --------------------------------------------------------------------------------------
# Apertura de un contrato guardado: inventario y dos fases
# --------------------------------------------------------------------------------------


def _contar_clasificaciones(main_mod, monkeypatch) -> dict[str, int]:
    """Cuenta cuántas veces la API clasifica el expediente durante la prueba."""
    veces = {"n": 0}
    original = main_mod.clasificar_documentos

    def contado(*args, **kwargs):
        veces["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(main_mod, "clasificar_documentos", contado)
    return veces


def _expediente_con_un_xml(cliente, nombre: str = "factura.xml"):
    """Carga un XML diminuto y devuelve (carpeta, clave del análisis).

    Se usa XML y no PDF a propósito: su lectura no pasa por el reconocimiento óptico, así que
    la prueba mide la reutilización del inventario y no la velocidad de un motor de OCR.
    """
    # Contenido propio en cada llamada: uno repetido abriría el contrato de la prueba anterior.
    contenido = f"<Invoice><ID>FE-{uuid.uuid4().hex}</ID></Invoice>".encode()
    carga = cliente.post(
        "/api/expedientes",
        files=[("archivos", (nombre, contenido, "application/xml"))],
    )
    assert carga.status_code == 200, carga.text
    return carga.json()["expediente"], carga.json()["analisis"]


def test_abrir_un_contrato_no_clasifica_y_dice_si_falta_el_inventario(
    cliente, monkeypatch
) -> None:
    from app import main

    carpeta, clave = _expediente_con_un_xml(cliente, "sin-inventario.xml")
    eliminar_aunque_este_en_uso(
        os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    )
    veces = _contar_clasificaciones(main, monkeypatch)

    respuesta = cliente.get(f"/api/analisis/{clave}")

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert veces["n"] == 0, "abrir un contrato no debe clasificar: por eso tardaba un minuto"
    assert datos["inventario_pendiente"] is True
    # Aun sin inventario, la primera fase ya trae los documentos que estaban guardados.
    assert [d["nombre"] for d in datos["documentos"]] == ["sin-inventario.xml"]


def test_abrir_un_contrato_sirve_el_inventario_que_dejo_la_carga(cliente, monkeypatch) -> None:
    from app import main

    _, clave = _expediente_con_un_xml(cliente, "con-inventario.xml")
    veces = _contar_clasificaciones(main, monkeypatch)

    datos = cliente.get(f"/api/analisis/{clave}").json()

    assert veces["n"] == 0
    assert datos["inventario_pendiente"] is False
    assert [d["nombre"] for d in datos["documentos"]] == ["con-inventario.xml"]


def test_la_segunda_fase_construye_el_inventario_una_sola_vez(cliente, monkeypatch) -> None:
    from app import main

    carpeta, clave = _expediente_con_un_xml(cliente, "segunda-fase.xml")
    ruta = os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    eliminar_aunque_este_en_uso(ruta)
    veces = _contar_clasificaciones(main, monkeypatch)

    primera = cliente.get(f"/api/analisis/{clave}/documentos")
    assert primera.status_code == 200
    assert veces["n"] == 1
    assert os.path.isfile(ruta)

    segunda = cliente.get(f"/api/analisis/{clave}/documentos")

    assert segunda.status_code == 200
    assert veces["n"] == 1, "con el inventario escrito, la segunda fase no vuelve a clasificar"
    assert segunda.json() == primera.json()
    assert primera.json()["inventario_pendiente"] is False


def test_la_segunda_fase_de_un_analisis_inexistente_devuelve_404(cliente) -> None:
    assert cliente.get("/api/analisis/no-existe/documentos").status_code == 404


def test_la_segunda_fase_sin_carpeta_responde_con_lo_guardado(cliente) -> None:
    from app import main

    clave = _analisis_propio(main, {"estado": "analizado"})

    respuesta = cliente.get(f"/api/analisis/{clave}/documentos")

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "documentos": [],
        "documentos_visuales": [],
        "inventario_pendiente": False,
    }


def test_agregar_un_documento_al_contrato_renueva_el_inventario(cliente) -> None:
    from app import main

    carpeta, clave = _expediente_con_un_xml(cliente, "primero.xml")
    assert cliente.post(f"/api/expedientes/{carpeta}/analizar", json={}).status_code == 200

    agregado = cliente.post(
        f"/api/analisis/{clave}/documentos?reanalizar=false",
        files=[("archivos", ("segundo.xml", b"<Invoice><ID>FE-2</ID></Invoice>", "application/xml"))],
    )
    assert agregado.status_code == 200, agregado.text

    datos = cliente.get(f"/api/analisis/{clave}").json()

    assert datos["inventario_pendiente"] is False
    assert sorted(d["nombre"] for d in datos["documentos"]) == ["primero.xml", "segundo.xml"]


def test_la_vista_previa_no_escribe_inventario(cliente) -> None:
    from app import main

    carpeta, _ = _expediente_con_un_xml(cliente, "solo-vista.xml")
    ruta = os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    eliminar_aunque_este_en_uso(ruta)

    vista = cliente.get(
        f"/api/expedientes/{carpeta}/archivos/solo-vista.xml/vista-previa?tipo=poliza"
    )

    assert vista.status_code == 200
    assert not os.path.isfile(ruta), (
        "la vista previa recibe el tipo que eligió el supervisor: ese resumen no describe el "
        "expediente y no puede quedar guardado como si fuera la clasificación automática"
    )


def test_eliminar_el_ultimo_archivo_borra_el_inventario(cliente) -> None:
    from app import main

    carpeta, _ = _expediente_con_un_xml(cliente, "ultimo.xml")
    ruta = os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    assert os.path.isfile(ruta)

    borrado = cliente.delete(f"/api/expedientes/{carpeta}/archivos/ultimo.xml")

    assert borrado.status_code == 200
    assert not os.path.isfile(ruta)


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows bloquea el borrado de un archivo abierto.")
def test_el_inventario_se_borra_y_reescribe_aunque_el_respaldo_lo_tenga_abierto(tmp_path) -> None:
    """Regresión: si el respaldo lo estaba copiando, el inventario viejo quedaba en disco."""
    import threading

    from app.servicios import archivos_en_uso
    from app.servicios import inventario_documentos as inventario

    ruta = inventario.ruta_inventario(str(tmp_path))
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    nuevo = tmp_path / "nuevo.json"

    def con_el_archivo_abierto(accion):
        with open(ruta, "w", encoding="utf-8") as archivo:
            archivo.write("{}")
        abierto = open(ruta, encoding="utf-8")
        threading.Timer(0.2, abierto.close).start()
        return accion()

    nuevo.write_text("nuevo", encoding="utf-8")
    con_el_archivo_abierto(
        lambda: archivos_en_uso.insistir_si_esta_en_uso(lambda: os.replace(nuevo, ruta))
    )
    with open(ruta, encoding="utf-8") as archivo:
        assert archivo.read() == "nuevo"
    assert con_el_archivo_abierto(lambda: inventario.eliminar_inventario(str(tmp_path))) is True
    assert not os.path.exists(ruta)


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows bloquea el borrado de un archivo abierto.")
@pytest.mark.parametrize("borrado", ["documento", "soporte", "soportes", "evidencia"])
def test_un_archivo_se_borra_aunque_el_respaldo_lo_tenga_abierto(tmp_path, borrado) -> None:
    """Regresión: borrar un archivo mientras el respaldo lo copiaba respondía 500."""
    import threading

    from app.servicios.entrega import eliminar_archivo_evidencia, ruta_archivo_evidencia
    from app.servicios.ingesta import CARPETA_FUENTES, Expedientes

    expedientes = Expedientes(str(tmp_path))
    carpeta = expedientes.ruta("contrato")
    ruta, borrar = {
        "documento": (
            os.path.join(carpeta, CARPETA_FUENTES, "acta.xml"),
            lambda: expedientes.eliminar_archivo("contrato", "acta.xml"),
        ),
        "soporte": (
            os.path.join(expedientes._ruta_modificacion("contrato"), "acta.xml"),
            lambda: expedientes.eliminar_fuente_modificacion("contrato", "acta.xml"),
        ),
        "soportes": (
            os.path.join(expedientes._ruta_modificacion("contrato"), "acta.xml"),
            lambda: expedientes.limpiar_fuentes_modificacion("contrato"),
        ),
        "evidencia": (
            ruta_archivo_evidencia(expedientes, "contrato", "acta.xml"),
            lambda: eliminar_archivo_evidencia(expedientes, "contrato", "acta.xml"),
        ),
    }[borrado]
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as archivo:
        archivo.write("<acta/>")

    abierto = open(ruta, encoding="utf-8")
    cierre = threading.Timer(0.2, abierto.close)
    cierre.start()
    try:
        borrar()
    finally:
        cierre.join()
    assert not os.path.exists(ruta)


def test_un_inventario_retenido_del_todo_no_tumba_la_peticion(tmp_path, monkeypatch) -> None:
    from app.servicios import archivos_en_uso
    from app.servicios import inventario_documentos as inventario

    intentos: list[str] = []

    def negar(ruta) -> None:
        intentos.append(ruta)
        raise PermissionError("en uso")

    monkeypatch.setattr(archivos_en_uso, "PAUSA_ARCHIVO_EN_USO_SEG", 0)
    monkeypatch.setattr(archivos_en_uso.os, "remove", negar)

    assert inventario.eliminar_inventario(str(tmp_path)) is False
    assert len(intentos) == archivos_en_uso.INTENTOS_ARCHIVO_EN_USO


def test_el_precalentamiento_construye_los_inventarios_que_faltan(cliente) -> None:
    from app import main

    carpeta, _ = _expediente_con_un_xml(cliente, "precalentado.xml")
    ruta = os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    eliminar_aunque_este_en_uso(ruta)

    assert main._precalentar_inventarios(5) >= 1
    assert os.path.isfile(ruta)
    # Lo que ya está al día no se vuelve a construir.
    assert main._precalentar_inventarios(5) == 0


def test_el_precalentamiento_apagado_no_hace_nada(cliente) -> None:
    from app import main

    carpeta, _ = _expediente_con_un_xml(cliente, "sin-precalentar.xml")
    ruta = os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    eliminar_aunque_este_en_uso(ruta)

    assert main._precalentar_inventarios(0) == 0
    assert not os.path.isfile(ruta)


def test_el_precalentamiento_salta_las_carpetas_que_ya_no_estan(cliente, monkeypatch) -> None:
    from app import main

    assert cliente.post("/api/expedientes/ejemplo").status_code in (200, 404)

    def sin_carpeta(_identificador: str) -> bool:
        return False

    monkeypatch.setattr(main.expedientes, "existe", sin_carpeta)

    assert main._precalentar_inventarios(5) == 0


def test_si_la_base_cae_el_precalentamiento_no_falla(cliente, monkeypatch) -> None:
    from app import main
    from app.puertos.repositorio import RepositorioNoDisponible as NoDisponible

    class BaseCaida:
        def listar(self, limite: int = 50):
            raise NoDisponible("la base no responde")

    monkeypatch.setattr(main, "_repositorio", lambda: (BaseCaida(), "base caída"))

    assert main._precalentar_inventarios(3) == 0


def test_un_contrato_sin_lista_guardada_nombra_los_archivos_de_la_carpeta(cliente) -> None:
    """Algunos contratos guardados no conservan la lista de sus documentos.

    Antes, al abrirlos la tabla salía vacía hasta que terminara la segunda fase. Los nombres
    de los archivos son un hecho comprobable con un ``listdir``, así que se muestran de una
    vez; el tipo queda en «desconocido» porque eso sí exige leerlos.
    """
    from app import main

    carpeta, _ = _expediente_con_un_xml(cliente, "huerfano.xml")
    eliminar_aunque_este_en_uso(
        os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    )
    clave = _analisis_propio(main, {"estado": "analizado", "carpeta": carpeta})

    datos = cliente.get(f"/api/analisis/{clave}").json()

    assert datos["inventario_pendiente"] is True
    assert [d["nombre"] for d in datos["documentos"]] == ["huerfano.xml"]
    assert datos["documentos"][0]["tipo"] == "desconocido"
    assert datos["documentos"][0]["paginas"] == 0


def test_la_segunda_fase_reemplaza_los_tipos_desconocidos(cliente) -> None:
    from app import main

    carpeta, _ = _expediente_con_un_xml(cliente, "porclasificar.xml")
    eliminar_aunque_este_en_uso(
        os.path.join(main.expedientes.ruta(carpeta), "salidas", NOMBRE_INVENTARIO)
    )
    clave = _analisis_propio(main, {"estado": "analizado", "carpeta": carpeta})
    assert cliente.get(f"/api/analisis/{clave}").json()["documentos"][0]["tipo"] == "desconocido"

    segunda = cliente.get(f"/api/analisis/{clave}/documentos").json()

    assert [d["nombre"] for d in segunda["documentos"]] == ["porclasificar.xml"]
    assert segunda["documentos"][0]["paginas"] >= 1
    # Y la siguiente apertura ya no declara nada pendiente.
    assert cliente.get(f"/api/analisis/{clave}").json()["inventario_pendiente"] is False


def test_listado_supera_cincuenta_y_gestion_lote_huerfanas_y_conflicto(
    cliente, monkeypatch
) -> None:
    from app import main

    # Limpia previos de este módulo para medir exactamente los nuevos registros.
    previos = cliente.get("/api/analisis?limite=500").json()["analisis"]
    if previos:
        cliente.post(
            "/api/analisis/eliminar-lote",
            json={"claves": [fila["identificador"] for fila in previos]},
        )

    # Crea más de 50 registros (mezcla con carpeta y sin carpeta).
    from datetime import datetime, timezone
    from app.dominio.modelos import Expediente, InformeSupervision
    from app.puertos.repositorio import AnalisisGuardado

    repositorio, _ = main._repositorio()
    claves_sin_carpeta: list[str] = []
    ahora = datetime.now(timezone.utc)
    for indice in range(53):
        clave = repositorio.guardar(
            AnalisisGuardado(
                identificador="",
                numero_proceso="",
                objeto="Expediente cargado (pendiente de análisis)",
                creado=ahora,
                actualizado=ahora,
                expediente=Expediente(),
                informe=InformeSupervision(),
                metadatos={"estado": "cargado", "carpeta": f"faltante_{indice}"},
            )
        )
        claves_sin_carpeta.append(clave)
    carpeta_real, clave_real = _expediente_con_un_xml(cliente, "contrato-vigente.xml")

    listado = cliente.get("/api/analisis").json()
    assert listado["total"] == 54
    assert len(listado["analisis"]) == 54
    por_id = {fila["identificador"]: fila for fila in listado["analisis"]}
    assert por_id[clave_real]["carpeta_disponible"] is True
    assert por_id[clave_real]["tamano_bytes"] > 0
    assert por_id[claves_sin_carpeta[0]]["carpeta_disponible"] is False

    # Conflicto 409 cuando Windows mantiene un archivo abierto en la carpeta del contrato.
    def falla_permiso(_identificador: str) -> bool:
        raise PermissionError("archivo en uso")

    monkeypatch.setattr(main.expedientes, "eliminar", falla_permiso)
    conflicto = cliente.delete(f"/api/analisis/{clave_real}")
    assert conflicto.status_code == 409
    assert "abierto en otro programa" in conflicto.json()["detail"]
    # El registro sigue vivo en SQLite tras el 409.
    assert cliente.get(f"/api/analisis/{clave_real}").status_code == 200
    monkeypatch.undo()

    # Eliminación en lote: mezcla existentes + clave inexistente.
    assert cliente.post("/api/analisis/eliminar-lote", json={"claves": []}).status_code == 400
    lote = cliente.post(
        "/api/analisis/eliminar-lote",
        json={"claves": [*claves_sin_carpeta[:3], "clave-inexistente"]},
    )
    assert lote.status_code == 200
    datos_lote = lote.json()
    assert datos_lote["total_eliminados"] == 3
    assert datos_lote["no_encontrados"] == ["clave-inexistente"]
    assert cliente.get("/api/analisis").json()["total"] == 51

    # Carpeta huérfana detectada y depurada por endpoint dedicado.
    carpeta_huerfana = main.expedientes.crear()
    main.expedientes.guardar_carga(carpeta_huerfana, "residual.xml", b"<Invoice><ID>H1</ID></Invoice>")
    antes_limpiar = cliente.get("/api/analisis").json()
    assert any(h["carpeta"] == carpeta_huerfana for h in antes_limpiar["carpetas_huerfanas"])

    limpieza = cliente.post("/api/almacen/limpiar-huerfanas")
    assert limpieza.status_code == 200
    assert carpeta_huerfana in limpieza.json()["eliminadas"]
    assert not main.expedientes.existe(carpeta_huerfana)

    # Limpieza de los restantes sin carpeta para dejar el módulo limpio.
    cliente.post("/api/analisis/eliminar-lote", json={"claves": claves_sin_carpeta[3:]})
    assert os.path.isdir(main.expedientes.ruta(carpeta_real))


def test_cargar_ejemplo_reutiliza_borrador_intacto_sin_duplicar(cliente) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")

    primero = cliente.post("/api/expedientes/ejemplo").json()
    segundo = cliente.post("/api/expedientes/ejemplo").json()

    assert segundo["reutilizado"] is True
    assert segundo["expediente"] == primero["expediente"]
    assert segundo["analisis"] == primero["analisis"]


def test_api_releer_caratula_e_importar_verificacion(cliente, tmp_path, monkeypatch) -> None:
    from PIL import Image

    from app import main
    from app.adaptadores import extractores

    # Crear expediente mínimo con una imagen de póliza y analizarlo.
    ruta_img = tmp_path / "poliza_caratula.png"
    Image.new("RGB", (120, 80), color=(255, 255, 255)).save(ruta_img, format="PNG")
    carpeta = main.expedientes.crear()
    main.expedientes.guardar_carga(carpeta, "poliza_caratula.png", ruta_img.read_bytes())

    class MotorPolizaFalso:
        nombre_motor = "falso"

        def reconocer(self, imagenes_png):
            return (
                "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
                "No. PÓLIZA B-100087722 No. ANEXO 0 No. CERTIFICADO 22340752\n"
                "Código de Seguridad: L2rE1qZPv01TIQHuUqUnfg==\n"
                "FECHA DE EXPEDICIÓN 19/11/2026\n"
                "CUMPLIMIENTO | 18/11/2026 | 18/06/2027 | 1.031.819,30 | 22.500,00\n",
            )

    monkeypatch.setattr(
        extractores,
        "EXTRACTORES",
        (extractores.ExtractorPdf(), extractores.ExtractorImagen(motor_ocr=MotorPolizaFalso())),
    )
    monkeypatch.setattr(extractores, "_MEMORIA_LECTURAS", {})

    analisis = cliente.post(f"/api/expedientes/{carpeta}/analizar")
    assert analisis.status_code == 200
    clave = analisis.json()["analisis"]

    # 1. Releer carátula con usar_ia=True sin credencial configurada -> 503.
    monkeypatch.delenv("SUPERVISION_VISION_CLAVE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.lector_poliza_ia.leer_credencial", lambda *a, **k: "")

    sin_ia = cliente.post(
        f"/api/analisis/{clave}/garantias/0/releer-caratula",
        json={"usar_ia": True},
    )
    assert sin_ia.status_code == 503

    # 2. Releer carátula offline -> 200 y conserva/actualiza datos de póliza.
    relectura = cliente.post(
        f"/api/analisis/{clave}/garantias/0/releer-caratula",
        json={"usar_ia": False},
    )
    assert relectura.status_code == 200
    assert relectura.json()["garantia"]["numero_poliza"] == "B-100087722"
    assert relectura.json()["garantia"]["certificado"] == "22340752"

    # 3. Importar verificación: rechaza extensión no admitida o archivo vacío -> 400.
    ext_mala = cliente.post(
        f"/api/analisis/{clave}/garantias/0/importar-verificacion",
        files={"archivo": ("nota.txt", b"hola", "text/plain")},
    )
    assert ext_mala.status_code == 400

    vacio = cliente.post(
        f"/api/analisis/{clave}/garantias/0/importar-verificacion",
        files={"archivo": ("verificacion.png", b"", "image/png")},
    )
    assert vacio.status_code == 400

    # 4. Importar captura válida -> 200 y marca verificada_portal.
    class MotorSoportePortal:
        nombre_motor = "falso"

        def reconocer(self, imagenes_png):
            return (
                "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
                "Estado de la póliza: Vigente\n"
                "No. Póliza: B-100087722\n"
                "No. Anexo: 0\n"
                "No. Certificado: 22340752\n"
                "Fecha de expedición: 19/11/2026\n"
                "Cumplimiento del contrato Desde 18/11/2026 Hasta 18/06/2027 $1.031.819,30\n",
            )

    monkeypatch.setattr(
        extractores,
        "EXTRACTORES",
        (extractores.ExtractorPdf(), extractores.ExtractorImagen(motor_ocr=MotorSoportePortal())),
    )
    importada = cliente.post(
        f"/api/analisis/{clave}/garantias/0/importar-verificacion",
        files={"archivo": ("soporte_mundial.png", ruta_img.read_bytes(), "image/png")},
    )
    assert importada.status_code == 200
    garantia_final = importada.json()["garantia"]
    assert garantia_final["estado_verificacion_web"] == "verificada_portal"
    assert garantia_final["origen_extraccion"] == "portal_web"
    assert garantia_final["amparos"][0]["resaltado_valor"] == "ninguno"

    # 5. Releer carátula en análisis sin archivo de póliza -> 404.
    carpeta_sin_poliza = main.expedientes.crear()
    main.expedientes.guardar_carga(
        carpeta_sin_poliza,
        "factura.xml",
        b"<Invoice><ID>FE-1</ID><IssueDate>2026-11-20</IssueDate></Invoice>",
    )
    analisis_sin = cliente.post(f"/api/expedientes/{carpeta_sin_poliza}/analizar").json()
    sin_archivo = cliente.post(
        f"/api/analisis/{analisis_sin['analisis']}/garantias/0/releer-caratula",
        json={"garantia": {"titulo": "GARANTÍA ÚNICA"}},
    )
    assert sin_archivo.status_code == 404


def test_api_borrador_completo_y_docx_releen_poliza_pendiente(
    cliente, tmp_path, monkeypatch
) -> None:
    from dataclasses import replace

    from docx import Document
    from PIL import Image

    from app import main
    from app.adaptadores import extractores
    from app.dominio.modelos import EstadoResaltado

    ruta_img = tmp_path / "poliza_caratula.png"
    Image.new("RGB", (120, 80), color=(255, 255, 255)).save(ruta_img, format="PNG")
    carpeta = main.expedientes.crear()
    main.expedientes.guardar_carga(carpeta, "poliza_caratula.png", ruta_img.read_bytes())

    class MotorPolizaFalso:
        nombre_motor = "falso"

        def reconocer(self, imagenes_png):
            return (
                "COMPAÑÍA MUNDIAL DE SEGUROS S.A.\n"
                "No. PÓLIZA B-100087722 No. ANEXO 0 No. CERTIFICADO 22340752\n"
                "Código de Seguridad: 2rE1qZPvo1TIQuuqunfg\n"
                "FECHA DE EXPEDICIÓN 19/11/2026\n"
                "CUMPLIMIENTO | 18/11/2026 | 18/06/2027 | 1.031.819,30 | 22.500,00\n"
                "CALIDAD | 18/11/2026 | 18/06/2027 | 2.063.638,60 | 45.000,00\n",
            )

    monkeypatch.setattr(
        extractores,
        "EXTRACTORES",
        (extractores.ExtractorPdf(), extractores.ExtractorImagen(motor_ocr=MotorPolizaFalso())),
    )
    monkeypatch.setattr(extractores, "_MEMORIA_LECTURAS", {})

    analisis = cliente.post(f"/api/expedientes/{carpeta}/analizar")
    assert analisis.status_code == 200
    clave = analisis.json()["analisis"]

    # Simular un análisis guardado antes de la corrección: póliza sin número ni origen OCR.
    guardado = main._buscar(clave)
    garantia_antigua = replace(
        guardado.informe.garantias[0],
        numero_poliza="",
        certificado="",
        anexo="",
        origen_extraccion="",
        amparos=tuple(
            replace(a, resaltado_valor=EstadoResaltado.POR_CONFIRMAR)
            for a in guardado.informe.garantias[0].amparos
        ),
    )
    guardado.informe = replace(guardado.informe, garantias=(garantia_antigua,))
    guardado.expediente = replace(
        guardado.expediente, garantias_constituidas=(garantia_antigua,)
    )
    main._persistir(guardado)

    # 1. Regenerar borrador completo debe releer la póliza automáticamente.
    borrador = cliente.post(f"/api/analisis/{clave}/borrador-completo")
    assert borrador.status_code == 200
    garantia_borrador = borrador.json()["informe"]["garantias"][0]
    assert garantia_borrador["numero_poliza"] == "B-100087722"
    assert garantia_borrador["certificado"] == "22340752"
    assert garantia_borrador["origen_extraccion"] == "ocr_local"

    # 2. Restablecer a estado antiguo y descargar .docx: también sincroniza antes de exportar.
    guardado_reset = main._buscar(clave)
    guardado_reset.informe = replace(guardado_reset.informe, garantias=(garantia_antigua,))
    guardado_reset.expediente = replace(
        guardado_reset.expediente, garantias_constituidas=(garantia_antigua,)
    )
    main._persistir(guardado_reset)

    docx_resp = cliente.post(f"/api/analisis/{clave}/informe.docx")
    assert docx_resp.status_code == 200
    ruta_docx = tmp_path / "salida.docx"
    ruta_docx.write_bytes(docx_resp.content)
    doc = Document(str(ruta_docx))
    texto_tablas = "\n".join(
        celda.text for tabla in doc.tables for fila in tabla.rows for celda in fila.cells
    )
    assert "B-100087722" in texto_tablas
    assert "22340752" in texto_tablas

    # 3. Garantía ocr_local con código truncado activa relectura y mejora de código.
    garantia_truncada = replace(
        guardado.informe.garantias[0],
        origen_extraccion="ocr_local",
        codigo_seguridad="2rE1qZPvo1TIQuuqunfg",
    )
    assert main._garantia_requiere_relectura(garantia_truncada) is True
    assert main._garantia_requiere_relectura(
        replace(garantia_truncada, codigo_seguridad="L2rE1qZPvO1TIQHuUqUnfg=")
    ) is False


def test_una_marca_de_preparado_vieja_no_deja_sqlite_sin_tablas(cliente) -> None:
    """La marca guarda la instancia preparada, no un ``True`` suelto.

    Al recargar ``app.main`` (lo hacen varias pruebas) nace un ``_SQLITE`` nuevo con otra
    ruta. Si un hilo de ``precalentar_ejemplo`` alcanzaba a leer la marca anterior, el
    arranque daba por preparada una base sin tablas y ``listar`` reventaba con
    ``no such table: analisis``. Comparar identidades lo impide.
    """
    from app import main
    anterior = main._sqlite_preparado
    try:
        main._sqlite_preparado = object()  # marca de otra instancia, como tras recargar
        repositorio, aviso = main._asegurar_sqlite()
        assert aviso == ""
        assert repositorio is main._SQLITE
        assert main._sqlite_preparado is main._SQLITE
        repositorio.listar(limite=1)  # no debe lanzar: las tablas existen
    finally:
        main._sqlite_preparado = anterior
