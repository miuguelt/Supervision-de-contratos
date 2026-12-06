"""Adaptadores de las fuentes externas de precio y de índices.

Reglas de este módulo, sin excepción:

* si la fuente no responde, responde con error o devuelve algo que no se puede interpretar,
  se lanza ``FuenteNoDisponible``;
* nunca se devuelve un valor aproximado, estimado ni rellenado para que el análisis "tenga"
  una referencia. Un precio sin fuente es peor que ningún precio.
"""

from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote

import httpx

from app.adaptadores.cliente_datos_abiertos import ClienteDatosAbiertos
from app.dominio.modelos import PrecioReferencia
from app.dominio.normalizacion import a_decimal, colapsar_espacios, sin_tildes
from app.puertos.precios import (
    ALCANCE_ITEM,
    ALCANCE_PROCESO,
    ConsultaPrecio,
    FuenteNoDisponible,
)

PALABRAS_VACIAS = frozenset(
    {
        "de",
        "del",
        "la",
        "las",
        "el",
        "los",
        "y",
        "o",
        "en",
        "para",
        "con",
        "por",
        "un",
        "una",
        "al",
        "que",
        "se",
        "su",
        "sus",
        "tipo",
        "und",
        "unidad",
        "mas",
        "sin",
    }
)


def _comilla_soql(literal: str) -> str:
    """Escapa un literal para ponerlo entre comillas simples en una consulta SoQL.

    Hoy los literales salen de ``palabras_clave``, que solo deja pasar letras y dígitos, así
    que la inyección está cerrada por el filtro y no por diseño. Se escapa igual, porque la
    etapa siguiente consulta por documentos de identidad tomados del expediente y ahí el
    filtro de palabras ya no cubre nada.
    """
    return literal.replace("'", "''")


def palabras_clave(texto: str, maximo: int = 6) -> tuple[str, ...]:
    """Palabras significativas de una descripción, para buscar en fuentes externas."""
    limpio = sin_tildes(colapsar_espacios(texto)).lower()
    candidatas = [p for p in re.findall(r"[a-z0-9]{4,}", limpio) if p not in PALABRAS_VACIAS]
    vistas: list[str] = []
    for palabra in candidatas:
        if palabra not in vistas:
            vistas.append(palabra)
        if len(vistas) >= maximo:
            break
    return tuple(vistas)


# --------------------------------------------------------------------------------------
# SECOP II, datos abiertos
# --------------------------------------------------------------------------------------


@dataclass
class FuenteSecopDatosAbiertos:
    """Precios del mercado público tomados de los datos abiertos del SECOP II.

    Consulta la interfaz Socrata de ``datos.gov.co``. La API es pública y no exige clave; el
    token de aplicación solo sube el límite de consultas. Los datos son por proceso, no por
    ítem, así que sirven para contrastar el valor total de un proceso con procesos
    equivalentes, no para tasar un balón de voleibol.
    """

    dominio: str = "www.datos.gov.co"
    dataset_procesos: str = "p6dx-8zbt"
    token: str = ""
    tiempo_espera: float = 12.0
    nombre: str = "SECOP II (datos abiertos)"
    alcance: str = ALCANCE_PROCESO
    cliente: ClienteDatosAbiertos | None = None

    def _datos_abiertos(self) -> ClienteDatosAbiertos:
        if self.cliente is None:
            self.cliente = ClienteDatosAbiertos(
                dominio=self.dominio,
                token=self.token,
                tiempo_espera=self.tiempo_espera,
            )
        return self.cliente

    def buscar(self, consulta: ConsultaPrecio) -> tuple[PrecioReferencia, ...]:
        parametros: dict[str, str] = {
            "$limit": str(consulta.maximo_resultados),
            # ``:id`` identifica la fila y permite volver a pedirla: así la evidencia que
            # queda en el hallazgo apunta al proceso concreto y no al conjunto completo.
            "$select": (
                ":id,referencia_del_proceso,nombre_del_procedimiento,precio_base,"
                "fecha_de_publicacion_del"
            ),
            "$order": "fecha_de_publicacion_del DESC",
        }
        filtros: list[str] = ["precio_base IS NOT NULL"]
        if consulta.unspsc:
            codigo = re.sub(r"\D", "", consulta.unspsc)[:8]
            if codigo:
                prefijo = _comilla_soql(f"V1.{codigo[:4]}")
                filtros.append(
                    f"starts_with(codigo_principal_de_categoria, '{prefijo}')"
                )
        claves = palabras_clave(consulta.descripcion, maximo=3)
        if claves:
            condiciones = " OR ".join(
                "upper(nombre_del_procedimiento) like "
                f"upper('%{_comilla_soql(clave)}%')"
                for clave in claves
            )
            filtros.append(f"({condiciones})")
        parametros["$where"] = " AND ".join(filtros)

        filas = self._datos_abiertos().consultar(
            self.nombre, self.dataset_procesos, parametros
        ).filas

        referencias: list[PrecioReferencia] = []
        for fila in filas:
            valor = a_decimal(str(fila.get("precio_base", "")))
            if valor is None or valor <= 0:
                continue
            referencias.append(
                PrecioReferencia(
                    fuente=self.nombre,
                    descripcion=colapsar_espacios(str(fila.get("nombre_del_procedimiento", ""))),
                    valor=valor,
                    fecha=_fecha_socrata(fila.get("fecha_de_publicacion_del")),
                    enlace=self._enlace(fila.get(":id")),
                )
            )
        return tuple(referencias)

    def _enlace(self, fila_id: object) -> str:
        """Enlace a la fila citada; si el conjunto no la identifica, cita el conjunto."""
        base = f"https://{self.dominio}/resource/{self.dataset_procesos}.json"
        if not isinstance(fila_id, str) or not fila_id.strip():
            return base
        filtro = quote(f":id='{_comilla_soql(fila_id.strip())}'", safe="")
        return f"{base}?$where={filtro}"


def _fecha_socrata(valor: object) -> date | None:
    if not isinstance(valor, str) or not valor:
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).date()
    except ValueError:
        return None


# --------------------------------------------------------------------------------------
# Tienda Virtual del Estado Colombiano
# --------------------------------------------------------------------------------------


@dataclass
class FuenteTiendaVirtual:
    """Precios de catálogo de los acuerdos marco de Colombia Compra Eficiente.

    La Tienda Virtual no publica una interfaz de datos estable, así que esta implementación
    es de mejor esfuerzo: si el punto de consulta cambia o responde algo que no es un catálogo
    interpretable, declara la fuente no disponible y el análisis lo reporta como no
    verificado. No se raspa la interfaz gráfica ni se simulan precios.
    """

    url_busqueda: str = "https://colombiacompra.gov.co/tienda-virtual-del-estado-colombiano/api/buscar"
    tiempo_espera: float = 12.0
    nombre: str = "Tienda Virtual del Estado Colombiano"
    alcance: str = ALCANCE_ITEM

    def buscar(self, consulta: ConsultaPrecio) -> tuple[PrecioReferencia, ...]:
        claves = palabras_clave(consulta.descripcion, maximo=4)
        if not claves:
            raise FuenteNoDisponible(f"{self.nombre}: la descripción no tiene términos buscables")
        try:
            respuesta = httpx.get(
                self.url_busqueda,
                params={"q": " ".join(claves), "limite": consulta.maximo_resultados},
                headers={"Accept": "application/json"},
                timeout=self.tiempo_espera,
            )
            respuesta.raise_for_status()
            datos = respuesta.json()
        except Exception as error:
            raise FuenteNoDisponible(f"{self.nombre}: {error}") from error

        articulos = datos.get("articulos") if isinstance(datos, dict) else datos
        if not isinstance(articulos, list):
            raise FuenteNoDisponible(f"{self.nombre}: respuesta sin catálogo interpretable")

        referencias: list[PrecioReferencia] = []
        for articulo in articulos:
            if not isinstance(articulo, dict):
                continue
            valor = a_decimal(str(articulo.get("precio", articulo.get("valor", ""))))
            if valor is None or valor <= 0:
                continue
            referencias.append(
                PrecioReferencia(
                    fuente=self.nombre,
                    descripcion=colapsar_espacios(str(articulo.get("nombre", ""))),
                    valor=valor,
                    unidad=str(articulo.get("unidad", "")),
                    enlace=str(articulo.get("enlace", "")) or None,
                )
            )
        if not referencias:
            raise FuenteNoDisponible(f"{self.nombre}: sin resultados con precio")
        return tuple(referencias)


# --------------------------------------------------------------------------------------
# Índice de precios al consumidor
# --------------------------------------------------------------------------------------


@dataclass
class FuenteIpcArchivo:
    """Serie del índice de precios al consumidor leída de un archivo local.

    El archivo es un CSV de dos columnas, ``periodo`` en formato ``aaaa-mm`` e ``indice``. Se
    descarga del DANE y se guarda en ``datos/ipc_dane.csv``. Mientras no exista, la fuente se
    declara no disponible: la aplicación no inventa una serie de inflación.
    """

    ruta: str = os.path.join("datos", "ipc_dane.csv")
    nombre: str = "IPC del DANE (archivo local)"

    def serie(self, desde: str, hasta: str) -> dict[str, Decimal]:
        if not os.path.exists(self.ruta):
            raise FuenteNoDisponible(
                f"{self.nombre}: no existe {self.ruta}. Descargue la serie del DANE y guárdela "
                "con las columnas periodo e indice."
            )
        try:
            with open(self.ruta, encoding="utf-8-sig", newline="") as archivo:
                filas = list(csv.DictReader(archivo))
        except OSError as error:
            raise FuenteNoDisponible(f"{self.nombre}: {error}") from error

        serie: dict[str, Decimal] = {}
        for fila in filas:
            periodo = colapsar_espacios(str(fila.get("periodo", "")))
            indice = a_decimal(str(fila.get("indice", "")))
            if not re.fullmatch(r"\d{4}-\d{2}", periodo) or indice is None:
                continue
            if desde <= periodo <= hasta:
                serie[periodo] = indice
        if not serie:
            raise FuenteNoDisponible(
                f"{self.nombre}: la serie no cubre el periodo {desde} a {hasta}"
            )
        return serie
