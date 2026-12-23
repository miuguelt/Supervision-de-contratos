"""Tier 3 — Estilos del reporte imprimible de entrega.

El reporte se entrega autocontenido: se imprime, se guarda como PDF y se abre desde el enlace
público sin red. Por eso su CSS se incrusta en el render en lugar de enlazarse, y por eso hay
que cuidar que siga incrustándose, sin escapar y sin peticiones externas.
"""

from __future__ import annotations

import os
import re

import pytest
from jinja2 import StrictUndefined
from jinja2.exceptions import UndefinedError

from app.servicios import entrega as servicio_entrega

pytestmark = pytest.mark.tier3

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLANTILLA = os.path.join(RAIZ, "app", "web", "templates", "reporte_entrega.html")


def _plantilla() -> str:
    with open(PLANTILLA, encoding="utf-8") as archivo:
        return archivo.read()


def test_la_plantilla_ya_no_lleva_el_css_incrustado_a_mano() -> None:
    """Los estilos viven en un archivo editable, no en 486 líneas dentro del HTML."""
    contenido = _plantilla()
    assert "<style>{{ css_reporte }}</style>" in contenido
    assert ":root {" not in contenido
    assert "#1f6f8b" not in contenido


def test_el_css_del_reporte_existe_y_no_entra_en_la_hoja_de_la_aplicacion() -> None:
    """Sus clases (.hoja, .insignia) chocarían con las de la interfaz si entrara al barril."""
    assert os.path.isfile(servicio_entrega.RUTA_CSS_REPORTE)
    barril = os.path.join(RAIZ, "app", "web", "static", "css", "estilos.css")
    with open(barril, encoding="utf-8") as archivo:
        assert "reporte_entrega.css" not in archivo.read()


def _contexto_minimo() -> dict[str, object]:
    """Contexto completo más pequeño con el que la plantilla del reporte renderiza.

    El entorno del reporte usa ``StrictUndefined``: cualquier variable que falte revienta el
    render. Mantener el contexto en un solo sitio evita que esa compuerta se vuelva un
    inventario de parámetros repartido por las pruebas.
    """
    return {
        "css_reporte": servicio_entrega.css_reporte(),
        "titulo_pagina": "Reporte",
        "titulo_reporte": "Reporte",
        "subtitulo_reporte": "",
        "contrato": "C-1",
        "numero_proceso": "MC-1",
        "contratista": "X",
        "objeto": "Y",
        "resumen": {
            "total": 0,
            "recibidos": 0,
            "parciales": 0,
            "pendientes": 0,
            "porcentaje": 0,
        },
        "alcance": None,
        "seccion_alcance_numero": 1,
        "seccion_historial_numero": 2,
        "recibida_id": "",
        "recibida_actual": None,
        "recibidas_disponibles": (),
        "mostrar_historial": False,
        "historial_recibidas": (),
        "seccion_tabla_numero": 3,
        "seccion_fotos_numero": 4,
        "filas": (),
        "grupos_filas": (),
        "grupo": "agrupado",
        "grupo_filtrado": False,
        "total_grupo": 0,
        "mostrar_firmas": True,
        "bloques_excedentes": (),
        "indice_soportes": (),
        "codigos_en_excedentes": set(),
        "total_fotos_reporte": 0,
        "incluir_fotos": False,
        "columnas": "esencial",
        "mostrar_desglose": False,
        "url_base_reporte": "/r",
        "url_retorno": "/#/entrega",
        "generado_en_texto": "05/12/2026 08:00",
        "huella_recursos": "abc123",
        "commit": "desconocida",
        "url_firma_entrega": "",
        "url_firma_recibe": "",
        "nombre_firma_entrega": "",
        "nombre_firma_recibe": "",
        "nombre_supervisor": "Supervisor",
    }


def test_el_css_llega_al_render_sin_escapar_y_sin_pedir_nada_por_red() -> None:
    """Una cadena normal saldría con los `>` convertidos en entidades y rompería el diseño."""
    plantilla = servicio_entrega._ENTORNO_PLANTILLAS.get_template("reporte_entrega.html")
    pagina = plantilla.render(**_contexto_minimo())
    estilos = pagina.split("</style>")[0]
    assert "--acento: #1f6f8b" in estilos
    assert "&gt;" not in estilos and "&amp;" not in estilos
    assert "<link rel=\"stylesheet\"" not in pagina
    assert "/estaticos" not in pagina


def test_la_plantilla_del_reporte_falla_si_le_falta_una_variable() -> None:
    """Una variable olvidada salía vacía en silencio dentro de un acta que alguien firma."""
    assert servicio_entrega._ENTORNO_PLANTILLAS.undefined is StrictUndefined
    plantilla = servicio_entrega._ENTORNO_PLANTILLAS.get_template("reporte_entrega.html")
    contexto = _contexto_minimo()
    del contexto["contratista"]
    with pytest.raises(UndefinedError):
        plantilla.render(**contexto)


def test_el_css_se_relee_cuando_el_archivo_cambia(tmp_path, monkeypatch) -> None:
    """Se cachea para no abrir el archivo en cada reporte, pero sin congelar las ediciones."""
    hoja = tmp_path / "reporte_entrega.css"
    hoja.write_text(".hoja { color: #000; }", encoding="utf-8")
    monkeypatch.setattr(servicio_entrega, "RUTA_CSS_REPORTE", str(hoja))
    monkeypatch.setattr(servicio_entrega, "_css_reporte_cache", None)

    assert "#000" in servicio_entrega.css_reporte()
    assert servicio_entrega.css_reporte() is servicio_entrega.css_reporte()

    hoja.write_text(".hoja { color: #111; } .otra { display: block; }", encoding="utf-8")
    assert "#111" in servicio_entrega.css_reporte()


def test_los_tokens_del_reporte_siguen_siendo_los_mismos_de_antes() -> None:
    """Trinquete de la paleta: los colores del acta impresa no cambian sin querer.

    `--borde` y `--pendiente-fondo` se alinearon con `modulos/tokens.css`; los ocho valores
    son ya los canónicos de «Brisa nórdica». Cambiar uno exige mover esta prueba y la
    sección «Reporte imprimible de entrega» de `DESIGN.md` en el mismo cambio.
    """
    with open(servicio_entrega.RUTA_CSS_REPORTE, encoding="utf-8") as archivo:
        css = archivo.read()
    esperados = {
        "--fondo": "#f4f7f9",
        "--superficie": "#ffffff",
        "--borde": "#d3dee5",
        "--tinta": "#1f2a33",
        "--acento": "#1f6f8b",
        "--recibido": "#2f6b4f",
        "--parcial": "#8a5a12",
        "--pendiente-fondo": "#fff8d6",
    }
    for nombre, valor in esperados.items():
        assert re.search(rf"{nombre}:\s*{valor}\b", css), nombre


def _css() -> str:
    with open(servicio_entrega.RUTA_CSS_REPORTE, encoding="utf-8") as archivo:
        return archivo.read()


def _bloque_impresion() -> str:
    """Devuelve solo el contenido de ``@media print``.

    Varias reglas de paginación son legítimas en papel y dañinas en pantalla, así que no
    basta con encontrarlas en el archivo: tienen que estar dentro del bloque de impresión.
    """
    css = _css()
    inicio = css.index("@media print {")
    return css[inicio:]


def test_el_reporte_fija_los_margenes_del_papel_en_su_propia_hoja() -> None:
    """Sin `@page`, cada equipo imprimía el acta con los márgenes que tuviera configurados."""
    regla = re.search(r"@page\s*\{([^}]*)\}", _css())
    assert regla is not None
    assert "margin:" in regla.group(1)
    # `size: auto` es deliberado: fijar A4 inhabilita el selector de papel de Chrome y
    # rompería un flujo institucional en carta.
    assert "size: auto" in regla.group(1)


def test_la_tabla_repite_su_encabezado_en_cada_pagina_impresa() -> None:
    """El detalle de elementos se leía sin encabezado de columnas a partir de la hoja 2."""
    assert re.search(r"thead\s*\{\s*display:\s*table-header-group", _bloque_impresion())


def test_ninguna_fila_de_la_tabla_se_parte_entre_dos_paginas() -> None:
    """Una fila partida deja la cantidad en una hoja y el estado en la siguiente."""
    assert re.search(r"tbody tr\s*\{[^}]*break-inside:\s*avoid", _bloque_impresion())


def test_los_titulos_no_quedan_separados_de_su_tabla() -> None:
    """Un título al pie de la página y su tabla en la siguiente se leen como dos cosas."""
    assert re.search(r"break-after:\s*avoid", _bloque_impresion())


def test_el_anexo_fotografico_empieza_en_una_pagina_nueva() -> None:
    """Es el bloque más alto del acta: partirlo deja medias fotografías."""
    assert re.search(r"\.reporte-fotos\s*\{[^}]*break-before:\s*page", _bloque_impresion())


def test_la_tabla_de_detalle_reparte_sus_columnas_por_ancho_declarado_al_imprimir() -> None:
    """Con `table-layout: fixed` el reparto deja de depender del contenido de cada celda."""
    assert re.search(r"\.tabla-detalle\s*\{[^}]*table-layout:\s*fixed", _bloque_impresion())


def test_las_insignias_se_distinguen_cuando_el_navegador_no_imprime_fondos() -> None:
    """Chrome imprime sin gráficos de fondo por omisión: las tres salían del mismo gris."""
    css = _css()
    assert re.search(r"\.insignia\s*\{[^}]*border:\s*1px solid currentColor", css)
    assert ".insignia__marca" in css
    # Los fondos se van a blanco en papel en lugar de forzarse: el acta sale igual esté o no
    # marcada la casilla de gráficos de fondo, y no gasta tóner en rellenos.
    assert not re.search(r"^\s*-?(webkit-)?print-color-adjust\s*:", css, re.M)


def test_la_evidencia_fotografica_se_muestra_completa_y_no_recortada() -> None:
    """`cover` borraba del borde los seriales y las placas que la evidencia debía probar."""
    bloque = re.search(r"\.tarjeta-foto img\s*\{([^}]*)\}", _css())
    assert bloque is not None
    assert "object-fit: contain" in bloque.group(1)
    assert "object-fit: cover" not in _css()


def test_la_envoltura_de_tablas_se_llama_como_en_el_resto_de_la_aplicacion() -> None:
    """`DESIGN.md` nombra `.tabla-contenedor`; el reporte tenía su propio nombre."""
    assert ".tabla-contenedor" in _css()
    assert ".tabla-envoltura" not in _css()
    with open(os.path.join(RAIZ, "app", "web", "templates", "reporte_entrega.html"), encoding="utf-8") as archivo:
        assert "tabla-envoltura" not in archivo.read()


def test_el_sistema_de_diseno_documenta_el_trato_del_reporte_en_papel() -> None:
    """La divergencia de tokens era silenciosa: el CSS la admitía y `DESIGN.md` la ignoraba."""
    with open(os.path.join(RAIZ, "DESIGN.md"), encoding="utf-8") as archivo:
        diseno = archivo.read()
    assert "Reporte imprimible de entrega" in diseno
    assert "#fff8d6" in diseno
    assert "print-color-adjust" in diseno
