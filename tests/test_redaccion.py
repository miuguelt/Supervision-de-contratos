"""Compuerta de redacción en español de Colombia.

Revisa el texto que lee una persona: la interfaz, el catálogo de reglas y los textos fijos
del informe. No certifica claridad —eso lo hace la revisión editorial— pero sí bloquea tres
defectos que se cuelan solos: palabras a las que se les cayó la tilde, extranjerismos que el
taller prohíbe y textos vacíos donde debería haber una frase.

La compuerta es de tolerancia cero: no tiene modo permisivo.
"""

from __future__ import annotations

import os
import re
from html.parser import HTMLParser

import pytest

from app.dominio import modelos
from app.dominio.reglas.catalogo import CATALOGO
from app.servicios import analisis, generador_informe

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGINA = os.path.join(RAIZ, "app", "web", "templates", "index.html")

# Palabras en las que la tilde no es opcional ni ambigua. Se dejan fuera las que existen con
# y sin tilde según la función («publica» y «pública», «esta» y «está»), porque marcarlas
# produciría falsos positivos.
TILDES_OBLIGATORIAS: dict[str, str] = {
    "accion": "acción",
    "adicion": "adición",
    "adjudicacion": "adjudicación",
    "ademas": "además",
    "analisis": "análisis",
    "aqui": "aquí",
    "articulo": "artículo",
    "asi": "así",
    "atipica": "atípica",
    "balon": "balón",
    "basica": "básica",
    "categoria": "categoría",
    "clasificacion": "clasificación",
    "codigo": "código",
    "comite": "comité",
    "contratacion": "contratación",
    "cotizacion": "cotización",
    "credito": "crédito",
    "despues": "después",
    "dia": "día",
    "dias": "días",
    "direccion": "dirección",
    "economico": "económico",
    "ejecucion": "ejecución",
    "esta": "",  # sin uso: se declara para dejar constancia de que se excluye a propósito
    "evaluacion": "evaluación",
    "garantia": "garantía",
    "garantias": "garantías",
    "gestion": "gestión",
    "informacion": "información",
    "juridica": "jurídica",
    "juridico": "jurídico",
    "maximo": "máximo",
    "metodo": "método",
    "minima": "mínima",
    "minimo": "mínimo",
    "numero": "número",
    "obligacion": "obligación",
    "pagina": "página",
    "paginas": "páginas",
    "parametro": "parámetro",
    "parrafo": "párrafo",
    "periodico": "periódico",
    "poliza": "póliza",
    "polizas": "pólizas",
    "prorroga": "prórroga",
    "proposito": "propósito",
    "region": "región",
    "sancion": "sanción",
    "segun": "según",
    "supervision": "supervisión",
    "tambien": "también",
    "tecnica": "técnica",
    "tecnico": "técnico",
    "telefono": "teléfono",
    "todavia": "todavía",
    "ultimo": "último",
    "verificacion": "verificación",
    "version": "versión",
}
# «esta» se excluye porque también es determinante; se retira del mapa de verificación.
TILDES_OBLIGATORIAS.pop("esta")

EXTRANJERISMOS = (
    "dossier",
    "deadline",
    "feedback",
    "workflow",
    "template",
    "review",
    "update",
    "deliverable",
    "stakeholder",
    "checklist",
    "link",
    "email",
)

_RE_PALABRA = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+")
# Lo que va entre comillas angulares es una cita literal del expediente —un nombre de
# archivo, un numeral, el texto de una norma— y se conserva tal como vino, según la regla de
# redacción. La compuerta revisa la prosa propia, no la cita.
_RE_CITA = re.compile(r"«[^»]*»")


class TextoVisible(HTMLParser):
    """Recoge el texto que la página muestra, sin el contenido de scripts ni estilos."""

    def __init__(self) -> None:
        super().__init__()
        self.piezas: list[str] = []
        self._omitir = False

    def handle_starttag(self, etiqueta: str, atributos) -> None:
        if etiqueta in {"script", "style"}:
            self._omitir = True
        for nombre, valor in atributos:
            if nombre in {"aria-label", "title", "placeholder", "alt"} and valor:
                self.piezas.append(valor)

    def handle_endtag(self, etiqueta: str) -> None:
        if etiqueta in {"script", "style"}:
            self._omitir = False

    def handle_data(self, datos: str) -> None:
        if not self._omitir and datos.strip():
            self.piezas.append(datos.strip())


def textos_de_la_pagina() -> list[str]:
    with open(PAGINA, encoding="utf-8") as archivo:
        analizador = TextoVisible()
        analizador.feed(archivo.read())
    return analizador.piezas


def textos_del_catalogo() -> list[str]:
    piezas: list[str] = []
    for definicion in CATALOGO:
        piezas.append(definicion.titulo)
        piezas.append(definicion.fundamento)
    return piezas


def textos_de_las_fuentes() -> list[str]:
    from app.dominio.fuentes_documentales import CATALOGO_FUENTES

    piezas: list[str] = []
    for fuente in CATALOGO_FUENTES:
        piezas.extend([fuente.nombre, fuente.expide, fuente.donde])
    return piezas


def textos_del_tramite() -> list[str]:
    """El correo a la Subdirección y los pasos legales, para los seis tipos de modificación."""
    from datetime import date
    from decimal import Decimal

    from app.dominio.modificaciones import CATALOGO_MODIFICACIONES
    from app.dominio.tramite_modificacion import NOMBRE_RESPONSABLE, preparar_tramite

    expediente = modelos.Expediente(
        numero_contrato="CO1.PCCNTR.10147763",
        objeto="Compra de materiales de formación del área de deportes.",
        adjudicatario="GRAN COMERCIALIZADORA DE SANTANDER DEPORTES S.A.S.",
        valor_adjudicado=Decimal("10318193"),
        supervisor="Vladimir Velásquez Cañas",
        fecha_terminacion=date(2026, 12, 18),
    )
    piezas: list[str] = list(NOMBRE_RESPONSABLE.values())
    for definicion in CATALOGO_MODIFICACIONES.values():
        piezas.extend([definicion.asunto_correo, definicion.peticion_correo])
        piezas.extend(definicion.anexos_exigidos)
        detalle = modelos.DetalleJustificacionModificacion(
            activa=True,
            tipo=definicion.tipo,
            area_solicitante="el Grupo de Bienestar al Aprendiz",
            necesidad_tecnica="Se requieren cuatro balones adicionales para los juegos.",
            fuente_presupuestal="CDP 8526",
            dias_adicionales=15,
            nueva_fecha_terminacion=date(2027, 1, 2),
            fecha_suspension=date(2026, 12, 5),
            fecha_reinicio=date(2026, 12, 15),
            clausula_anterior="Sede Vélez",
            clausula_nueva="Sede Vélez y Subsede Barbosa",
            cesionario_nombre="DEPORTES DEL ORIENTE S.A.S.",
            cesionario_documento="900123456-7",
            items=(
                modelos.ItemModificacion(
                    numero=6,
                    descripcion="Balón de voleibol profesional tamaño oficial.",
                    unidad="UND",
                    cantidad_modificada=Decimal(4),
                    valor_unitario=Decimal("187000"),
                ),
            ),
        )
        tramite = preparar_tramite(
            expediente, modelos.InformeSupervision(), detalle, date(2026, 12, 4)
        )
        assert tramite is not None
        piezas.extend([tramite.correo.asunto, tramite.correo.saludo, tramite.correo.cierre])
        piezas.extend(tramite.correo.parrafos)
        piezas.extend(tramite.correo.anexos)
        for paso in tramite.pasos:
            piezas.extend([paso.accion, paso.fundamento, paso.oportunidad])
    return piezas


def textos_del_informe() -> list[str]:
    return [
        modelos.CERTIFICACION_PREDETERMINADA,
        modelos.MULTAS_PREDETERMINADO,
        *modelos.ANTECEDENTES_PREDETERMINADOS,
        *analisis.OBLIGACIONES_SIGA_PREDETERMINADAS,
        generador_informe.NOTA_SIGA,
        modelos.InformeSupervision().titulo,
        *modelos.InformeSupervision().campos_generales().keys(),
    ]


def textos_de_las_reglas_sobre_el_expediente(documentos_muestra) -> list[str]:
    """Descripciones y recomendaciones reales, generadas sobre el expediente de muestra."""
    from datetime import date

    from app.servicios.analisis import ServicioAnalisis

    resultado = ServicioAnalisis().analizar(documentos_muestra, fecha_analisis=date(2026, 11, 25))
    piezas: list[str] = []
    for hallazgo in resultado.hallazgos:
        piezas.extend([hallazgo.titulo, hallazgo.descripcion, hallazgo.recomendacion])
    return piezas


def tildes_faltantes(textos: list[str]) -> list[str]:
    faltas: list[str] = []
    for texto in textos:
        propio = _RE_CITA.sub(" ", texto)
        for palabra in _RE_PALABRA.findall(propio):
            correcta = TILDES_OBLIGATORIAS.get(palabra.lower())
            if correcta:
                faltas.append(f"«{palabra}» debería ser «{correcta}» en: {texto[:120]}")
    return faltas


def extranjerismos(textos: list[str]) -> list[str]:
    encontrados: list[str] = []
    for texto in textos:
        minusculas = texto.lower()
        for termino in EXTRANJERISMOS:
            if re.search(rf"\b{termino}\b", minusculas):
                encontrados.append(f"«{termino}» en: {texto[:120]}")
    return encontrados


# --------------------------------------------------------------------------------------
# Compuerta
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("nombre", "obtener"),
    [
        ("la interfaz", textos_de_la_pagina),
        ("el catálogo de reglas", textos_del_catalogo),
        ("los textos fijos del informe", textos_del_informe),
        ("la guía de documentos", textos_de_las_fuentes),
        ("el trámite de la modificación", textos_del_tramite),
    ],
)
def test_el_texto_lleva_sus_tildes(nombre: str, obtener) -> None:
    faltas = tildes_faltantes(obtener())
    assert not faltas, f"Faltan tildes en {nombre}:\n" + "\n".join(faltas)


@pytest.mark.parametrize(
    ("nombre", "obtener"),
    [
        ("la interfaz", textos_de_la_pagina),
        ("el catálogo de reglas", textos_del_catalogo),
        ("los textos fijos del informe", textos_del_informe),
        ("la guía de documentos", textos_de_las_fuentes),
        ("el trámite de la modificación", textos_del_tramite),
    ],
)
def test_el_texto_no_usa_extranjerismos(nombre: str, obtener) -> None:
    encontrados = extranjerismos(obtener())
    assert not encontrados, f"Extranjerismos en {nombre}:\n" + "\n".join(encontrados)


def test_el_termino_dossier_esta_proscrito() -> None:
    """La regla del taller exige «Portafolio de Evidencias» y prohíbe el extranjerismo."""
    for raiz, _, archivos in os.walk(os.path.join(RAIZ, "app")):
        for nombre in archivos:
            if not nombre.endswith((".py", ".html", ".css", ".js")):
                continue
            ruta = os.path.join(raiz, nombre)
            with open(ruta, encoding="utf-8") as archivo:
                assert "dossier" not in archivo.read().lower(), f"«dossier» en {ruta}"


def test_cada_regla_explica_que_hacer_y_en_que_se_funda() -> None:
    for definicion in CATALOGO:
        assert len(definicion.titulo) > 10, definicion.identificador
        assert len(definicion.fundamento) > 40, definicion.identificador
        assert definicion.fundamento.rstrip().endswith("."), definicion.identificador


def test_los_hallazgos_reales_estan_bien_redactados(documentos_muestra) -> None:
    textos = textos_de_las_reglas_sobre_el_expediente(documentos_muestra)

    assert textos
    assert not tildes_faltantes(textos)
    assert not extranjerismos(textos)
    for texto in textos:
        assert texto.strip(), "Un hallazgo salió con un campo vacío."
    descripciones = [t for t in textos if len(t) > 60]
    for descripcion in descripciones:
        assert descripcion.rstrip().endswith((".", ":")), descripcion[:90]
