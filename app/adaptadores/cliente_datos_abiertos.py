"""Cliente de los datos abiertos del Estado colombiano (Socrata).

Un solo ``httpx.Client`` para todas las consultas, porque abrir una conexión nueva por
conjunto cuesta caro: medido contra ``www.datos.gov.co``, las ocho consultas que hace un
análisis tardan unos 34 s con conexión nueva cada vez y unos 7 s reutilizándola. Con el
tiempo de espera en 12 s, esa diferencia convertía en «fuente no disponible» consultas que el
portal sí estaba respondiendo.

Cada consulta devuelve sus filas y un ``ConsultaExterna`` que dice de dónde salieron, cuándo
se pidieron y a qué fecha está cortado el conjunto. El corte viene en la cabecera
``X-SODA2-Truth-Last-Modified`` de la misma respuesta, así que fecharlo no cuesta una
petición extra.

La caché vive en memoria del proceso y se revalida con ``If-Modified-Since``, que el portal
responde con 304 y cero bytes. No se guarda en disco a propósito: una confirmación es una
afirmación sobre el momento en que se hizo, y una caché que sobreviviera al reinicio
permitiría que un informe firmado hoy citara como actual una consulta de la semana pasada.

``robots.txt`` del portal permite ``/resource`` y pide ``Crawl-delay: 1``, así que se respeta
una pausa mínima de un segundo entre peticiones.
"""

from __future__ import annotations

import json
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from app.dominio.modelos import (
    FRASE_MOTIVO_FALLO,
    ConsultaExterna,
    EstadoConsulta,
    MotivoFallo,
)
from app.puertos.precios import FuenteNoDisponible

AGENTE = "SupervisionContratosCGAO/0.1 (analizador de expedientes contractuales)"
TIEMPO_CONEXION = 5.0
ESPERAS_REINTENTO = (1.0, 2.0, 4.0)
CODIGOS_REINTENTABLES = frozenset({429, 500, 502, 503, 504})

MOTIVO_POR_CODIGO = {
    429: MotivoFallo.LIMITE_TASA,
    500: MotivoFallo.ERROR_SERVIDOR,
    502: MotivoFallo.ERROR_SERVIDOR,
    503: MotivoFallo.ERROR_SERVIDOR,
    504: MotivoFallo.ERROR_SERVIDOR,
}


class RespuestaDatosAbiertos:
    """Filas de una consulta junto con el sello que las fecha y las atribuye."""

    __slots__ = ("filas", "consulta")

    def __init__(self, filas: list[dict[str, Any]], consulta: ConsultaExterna) -> None:
        self.filas = filas
        self.consulta = consulta


class _Guardado:
    """Lo que la caché recuerda de una consulta anterior."""

    __slots__ = ("filas", "consulta", "ultima_modificacion", "vence")

    def __init__(
        self,
        filas: list[dict[str, Any]],
        consulta: ConsultaExterna,
        ultima_modificacion: str,
        vence: float,
    ) -> None:
        self.filas = filas
        self.consulta = consulta
        self.ultima_modificacion = ultima_modificacion
        self.vence = vence


class ClienteDatosAbiertos:
    """Transporte compartido hacia los conjuntos públicos de Socrata."""

    def __init__(
        self,
        *,
        dominio: str = "www.datos.gov.co",
        token: str = "",
        tiempo_espera: float = 12.0,
        reintentos: int = 2,
        ttl_cache: float = 21600.0,
        maximo_cache: int = 256,
        dias_rezago: int = 15,
        pausa_minima: float = 1.0,
        transporte: httpx.BaseTransport | None = None,
        reloj: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
        momento_actual: Callable[[], datetime] | None = None,
    ) -> None:
        self.dominio = dominio
        self.token = token
        self.tiempo_espera = tiempo_espera
        self.reintentos = reintentos
        self.ttl_cache = ttl_cache
        self.maximo_cache = maximo_cache
        self.dias_rezago = dias_rezago
        self.pausa_minima = pausa_minima
        self._reloj = reloj
        self._dormir = dormir
        self._momento_actual = momento_actual or datetime.now
        self._cache: OrderedDict[tuple[str, str], _Guardado] = OrderedDict()
        self._ultimas: dict[str, ConsultaExterna] = {}
        self._ultima_peticion: float | None = None
        self._cliente = httpx.Client(
            transport=transporte,
            timeout=httpx.Timeout(tiempo_espera, connect=TIEMPO_CONEXION),
            headers=self._encabezados(),
        )

    # ------------------------------------------------------------------ utilidades

    def _encabezados(self) -> dict[str, str]:
        encabezados = {"Accept": "application/json", "User-Agent": AGENTE}
        if self.token:
            encabezados["X-App-Token"] = self.token
        return encabezados

    def _url(self, dataset: str) -> str:
        return f"https://{self.dominio}/resource/{dataset}.json"

    def cerrar(self) -> None:
        """Cierra la conexión compartida. Lo llama el ciclo de vida de la aplicación."""
        self._cliente.close()

    def ultimas(self) -> tuple[ConsultaExterna, ...]:
        """Último resultado observado por conjunto, para informar sin salir a la red."""
        return tuple(self._ultimas.values())

    # ------------------------------------------------------------------ consulta

    def consultar(
        self, fuente: str, dataset: str, parametros: dict[str, str]
    ) -> RespuestaDatosAbiertos:
        """Consulta un conjunto y devuelve sus filas con el sello de la consulta.

        Lanza ``FuenteNoDisponible`` cuando no hay un dato utilizable, con el motivo y el
        código para que la API responda el estado que corresponde.
        """
        criterio = urlencode(sorted(parametros.items()))
        clave = (dataset, criterio)
        guardado = self._vigente(clave)
        if guardado is not None:
            return self._desde_cache(guardado)

        return self._pedir(fuente, dataset, parametros, clave, criterio)

    def _vigente(self, clave: tuple[str, str]) -> _Guardado | None:
        guardado = self._cache.get(clave)
        if guardado is None:
            return None
        if self._reloj() >= guardado.vence:
            return None
        self._cache.move_to_end(clave)
        return guardado

    def _desde_cache(self, guardado: _Guardado) -> RespuestaDatosAbiertos:
        sello = replace(guardado.consulta, desde_cache=True)
        self._ultimas[sello.dataset] = sello
        return RespuestaDatosAbiertos(list(guardado.filas), sello)

    # ------------------------------------------------------------------ red

    def _pedir(
        self,
        fuente: str,
        dataset: str,
        parametros: dict[str, str],
        clave: tuple[str, str],
        criterio: str,
    ) -> RespuestaDatosAbiertos:
        caducado = self._cache.get(clave)
        condicional = caducado.ultima_modificacion if caducado is not None else ""
        url = self._url(dataset)
        intento = 0
        codigo: int | None = None
        motivo = MotivoFallo.DESCONOCIDO
        espera_pedida: float | None = None

        while True:
            intento += 1
            self._esperar_turno()
            try:
                respuesta = self._enviar(url, parametros, condicional)
            except httpx.TimeoutException:
                codigo, motivo, espera_pedida = None, MotivoFallo.TIEMPO_ESPERA, None
            except httpx.TransportError:
                codigo, motivo, espera_pedida = None, MotivoFallo.SIN_CONEXION, None
            else:
                if respuesta.status_code == 304 and caducado is not None:
                    return self._revalidado(caducado, clave, intento)
                if respuesta.status_code == 200:
                    return self._interpretar(
                        respuesta, fuente, dataset, url, criterio, clave, intento
                    )
                codigo = respuesta.status_code
                motivo = MOTIVO_POR_CODIGO.get(codigo, MotivoFallo.PETICION_RECHAZADA)
                if codigo not in CODIGOS_REINTENTABLES:
                    raise self._caida(
                        fuente, dataset, url, criterio, intento, codigo, motivo
                    )
                espera_pedida = _segundos_de_retry_after(respuesta)

            if intento > self.reintentos:
                raise self._caida(fuente, dataset, url, criterio, intento, codigo, motivo)
            self._dormir(_espera_del_reintento(intento, espera_pedida))

    def _enviar(
        self, url: str, parametros: dict[str, str], condicional: str
    ) -> httpx.Response:
        encabezados = {"If-Modified-Since": condicional} if condicional else None
        return self._cliente.get(url, params=parametros, headers=encabezados)

    def _esperar_turno(self) -> None:
        if self._ultima_peticion is None:
            self._ultima_peticion = self._reloj()
            return
        transcurrido = self._reloj() - self._ultima_peticion
        if transcurrido < self.pausa_minima:
            self._dormir(self.pausa_minima - transcurrido)
        self._ultima_peticion = self._reloj()

    # ------------------------------------------------------------------ resultados

    def _revalidado(
        self, caducado: _Guardado, clave: tuple[str, str], intento: int
    ) -> RespuestaDatosAbiertos:
        caducado.vence = self._reloj() + self.ttl_cache
        self._cache.move_to_end(clave)
        sello = replace(caducado.consulta, desde_cache=True, intentos=intento)
        self._ultimas[sello.dataset] = sello
        return RespuestaDatosAbiertos(list(caducado.filas), sello)

    def _interpretar(
        self,
        respuesta: httpx.Response,
        fuente: str,
        dataset: str,
        url: str,
        criterio: str,
        clave: tuple[str, str],
        intento: int,
    ) -> RespuestaDatosAbiertos:
        filas = _filas_de(respuesta)
        if filas is None:
            raise self._caida(
                fuente,
                dataset,
                url,
                criterio,
                intento,
                200,
                MotivoFallo.RESPUESTA_ILEGIBLE,
            )

        corte = _fecha_de_cabecera(respuesta, "X-SODA2-Truth-Last-Modified")
        sello = ConsultaExterna(
            fuente=fuente,
            dataset=dataset,
            url=_url_con_criterio(url, criterio),
            criterio=criterio,
            momento=self._momento_actual(),
            estado=self._estado(filas, corte),
            motivo=MotivoFallo.NINGUNO,
            filas=len(filas),
            verdad_del_conjunto=corte,
            campos=_campos_de(respuesta),
            intentos=intento,
        )
        self._guardar(clave, filas, sello, respuesta.headers.get("Last-Modified", ""))
        self._ultimas[dataset] = sello
        return RespuestaDatosAbiertos(filas, sello)

    def _estado(
        self, filas: list[dict[str, Any]], corte: datetime | None
    ) -> EstadoConsulta:
        if not filas:
            return EstadoConsulta.SIN_COINCIDENCIA
        if corte is None:
            return EstadoConsulta.CONFIRMADO
        rezago = (self._momento_actual().date() - corte.date()).days
        if rezago > self.dias_rezago:
            return EstadoConsulta.REZAGADO
        return EstadoConsulta.CONFIRMADO

    def _guardar(
        self,
        clave: tuple[str, str],
        filas: list[dict[str, Any]],
        sello: ConsultaExterna,
        ultima_modificacion: str,
    ) -> None:
        if self.ttl_cache <= 0:
            return
        self._cache[clave] = _Guardado(
            filas=list(filas),
            consulta=sello,
            ultima_modificacion=ultima_modificacion,
            vence=self._reloj() + self.ttl_cache,
        )
        self._cache.move_to_end(clave)
        while len(self._cache) > self.maximo_cache:
            self._cache.popitem(last=False)

    def _caida(
        self,
        fuente: str,
        dataset: str,
        url: str,
        criterio: str,
        intento: int,
        codigo: int | None,
        motivo: MotivoFallo,
    ) -> FuenteNoDisponible:
        sello = ConsultaExterna(
            fuente=fuente,
            dataset=dataset,
            url=_url_con_criterio(url, criterio),
            criterio=criterio,
            momento=self._momento_actual(),
            estado=EstadoConsulta.SIN_RESPUESTA,
            codigo_http=codigo,
            motivo=motivo,
            intentos=intento,
        )
        self._ultimas[dataset] = sello
        return FuenteNoDisponible(
            f"{fuente} ({dataset}): {FRASE_MOTIVO_FALLO[motivo]}",
            codigo_http=codigo,
            motivo=motivo,
            consulta=sello,
        )


# --------------------------------------------------------------------------------------
# Lectura de la respuesta
# --------------------------------------------------------------------------------------


def _filas_de(respuesta: httpx.Response) -> list[dict[str, Any]] | None:
    try:
        cuerpo = respuesta.json()
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(cuerpo, list):
        return None
    return [fila for fila in cuerpo if isinstance(fila, dict)]


def _campos_de(respuesta: httpx.Response) -> tuple[str, ...]:
    crudo = respuesta.headers.get("X-SODA2-Fields", "")
    if not crudo:
        return ()
    try:
        nombres = json.loads(crudo)
    except (json.JSONDecodeError, ValueError):
        return ()
    if not isinstance(nombres, list):
        return ()
    return tuple(str(nombre) for nombre in nombres)


def _fecha_de_cabecera(respuesta: httpx.Response, nombre: str) -> datetime | None:
    crudo = respuesta.headers.get(nombre, "") or respuesta.headers.get("Last-Modified", "")
    if not crudo:
        return None
    try:
        fecha = parsedate_to_datetime(crudo)
    except (TypeError, ValueError):
        return None
    if fecha.tzinfo is None:
        return fecha
    return fecha.astimezone().replace(tzinfo=None)


def _espera_del_reintento(intento: int, espera_pedida: float | None) -> float:
    """Cuánto esperar antes de volver a preguntar, respetando lo que pida el portal."""
    if espera_pedida is not None:
        return espera_pedida
    indice = min(intento - 1, len(ESPERAS_REINTENTO) - 1)
    return ESPERAS_REINTENTO[indice]


def _segundos_de_retry_after(respuesta: httpx.Response) -> float | None:
    crudo = respuesta.headers.get("Retry-After", "")
    if not crudo:
        return None
    try:
        return float(crudo)
    except ValueError:
        return None


def _url_con_criterio(url: str, criterio: str) -> str:
    if not criterio:
        return url
    return f"{url}?{criterio}"

