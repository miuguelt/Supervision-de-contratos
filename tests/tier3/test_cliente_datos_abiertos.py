"""Tier 3 — cliente de los datos abiertos: sello, caché, reintentos y cortesía.

Se prueba con un transporte simulado de ``httpx``, que es un doble real del transporte y no
un remplazo de la lógica. Lo que se vigila aquí es lo que el proyecto no tenía y lo llevaba a
dar por caída una fuente que sí respondía: conexión reutilizada, un tiempo de espera que
separa conexión de lectura, reintentos solo donde tienen sentido, revalidación por fecha en
lugar de descargar de nuevo, y un sello por consulta que diga de cuándo son los datos.
"""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest

from app.adaptadores.cliente_datos_abiertos import ClienteDatosAbiertos
from app.dominio.modelos import EstadoConsulta, MotivoFallo
from app.puertos.precios import FuenteNoDisponible

pytestmark = pytest.mark.tier3


FUENTE = "SECOP II (datos abiertos)"
DATASET = "jbjy-vk9h"
CAMPOS = '["id_contrato","valor_del_contrato"]'
FILA = {"id_contrato": "CO1.PCCNTR.10147763", "valor_del_contrato": "19500000"}

FRESCO = "Mon, 30 Nov 2026 05:30:00 GMT"
VIEJO = "Tue, 27 Oct 2026 09:13:58 GMT"


class RelojFalso:
    """Reloj monótono que solo avanza cuando la prueba lo dice."""

    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


class Registro:
    """Recoge las peticiones que llegaron al transporte y las esperas que se pidieron."""

    def __init__(self) -> None:
        self.peticiones: list[httpx.Request] = []
        self.esperas: list[float] = []


def _cliente(
    respuestas,
    registro: Registro,
    reloj: RelojFalso | None = None,
    **opciones,
) -> ClienteDatosAbiertos:
    """Cliente con transporte simulado; ``respuestas`` es una lista o un invocable."""
    reloj = reloj or RelojFalso()
    pendientes = list(respuestas) if isinstance(respuestas, list) else None

    def atender(peticion: httpx.Request) -> httpx.Response:
        registro.peticiones.append(peticion)
        if pendientes is not None:
            siguiente = pendientes.pop(0)
        else:
            siguiente = respuestas(peticion)
        if isinstance(siguiente, Exception):
            raise siguiente
        return siguiente

    def dormir(segundos: float) -> None:
        registro.esperas.append(segundos)
        reloj.avanzar(segundos)

    opciones.setdefault("momento_actual", lambda: datetime(2026, 11, 30, 14, 12))
    return ClienteDatosAbiertos(
        transporte=httpx.MockTransport(atender),
        reloj=reloj,
        dormir=dormir,
        **opciones,
    )


def _ok(filas, **cabeceras) -> httpx.Response:
    base = {
        "X-SODA2-Truth-Last-Modified": FRESCO,
        "X-SODA2-Fields": CAMPOS,
        "Last-Modified": FRESCO,
    }
    base.update(cabeceras)
    return httpx.Response(200, json=filas, headers=base)


# --------------------------------------------------------------------------------------
# El sello de la consulta
# --------------------------------------------------------------------------------------


def test_una_consulta_con_datos_queda_sellada_con_fuente_conjunto_url_y_corte() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA])], registro)

    respuesta = cliente.consultar(FUENTE, DATASET, {"id_contrato": "CO1.PCCNTR.10147763"})

    assert respuesta.filas == [FILA]
    sello = respuesta.consulta
    assert sello.fuente == FUENTE
    assert sello.dataset == DATASET
    assert sello.estado is EstadoConsulta.CONFIRMADO
    assert sello.filas == 1
    assert sello.momento == datetime(2026, 11, 30, 14, 12)
    assert sello.url.startswith("https://www.datos.gov.co/resource/jbjy-vk9h.json")
    assert "id_contrato=CO1.PCCNTR.10147763" in sello.criterio
    assert sello.verdad_del_conjunto is not None
    assert sello.campos == ("id_contrato", "valor_del_contrato")
    assert sello.intentos == 1
    assert sello.desde_cache is False
    cliente.cerrar()


def test_una_respuesta_sin_filas_queda_sin_coincidencia_y_no_lanza() -> None:
    registro = Registro()
    cliente = _cliente([_ok([])], registro)

    respuesta = cliente.consultar(FUENTE, DATASET, {"id_contrato": "CO1.PCCNTR.0"})

    assert respuesta.filas == []
    assert respuesta.consulta.estado is EstadoConsulta.SIN_COINCIDENCIA
    assert respuesta.consulta.filas == 0
    cliente.cerrar()


def test_un_conjunto_mas_viejo_que_el_umbral_queda_rezagado() -> None:
    registro = Registro()
    cliente = _cliente(
        [_ok([FILA], **{"X-SODA2-Truth-Last-Modified": VIEJO, "Last-Modified": VIEJO})],
        registro,
        dias_rezago=15,
    )

    respuesta = cliente.consultar(FUENTE, "gjp9-cutm", {})

    assert respuesta.consulta.estado is EstadoConsulta.REZAGADO
    assert respuesta.consulta.rezago_dias(datetime(2026, 11, 30).date()) == 34
    cliente.cerrar()


def test_sin_cabecera_de_corte_la_consulta_confirma_sin_inventar_frescura() -> None:
    registro = Registro()
    cliente = _cliente([httpx.Response(200, json=[FILA])], registro)

    respuesta = cliente.consultar(FUENTE, DATASET, {})

    assert respuesta.consulta.estado is EstadoConsulta.CONFIRMADO
    assert respuesta.consulta.verdad_del_conjunto is None
    assert respuesta.consulta.campos == ()
    cliente.cerrar()


def test_una_fecha_de_corte_ilegible_se_descarta_en_vez_de_romper_la_consulta() -> None:
    registro = Registro()
    cliente = _cliente(
        [
            _ok(
                [FILA],
                **{
                    "X-SODA2-Truth-Last-Modified": "el martes pasado",
                    "Last-Modified": "el martes pasado",
                },
            )
        ],
        registro,
    )

    respuesta = cliente.consultar(FUENTE, DATASET, {})

    assert respuesta.consulta.estado is EstadoConsulta.CONFIRMADO
    assert respuesta.consulta.verdad_del_conjunto is None
    cliente.cerrar()


def test_una_fecha_de_corte_sin_zona_horaria_se_toma_tal_como_viene() -> None:
    registro = Registro()
    cliente = _cliente(
        [
            _ok(
                [FILA],
                **{
                    "X-SODA2-Truth-Last-Modified": "Mon, 30 Nov 2026 05:30:00",
                    "Last-Modified": "Mon, 30 Nov 2026 05:30:00",
                },
            )
        ],
        registro,
    )

    respuesta = cliente.consultar(FUENTE, DATASET, {})

    assert respuesta.consulta.verdad_del_conjunto == datetime(2026, 11, 30, 5, 30)
    cliente.cerrar()


def test_una_lista_con_elementos_que_no_son_filas_se_descarta_sin_romper() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA, "basura", 7])], registro)

    respuesta = cliente.consultar(FUENTE, DATASET, {})

    assert respuesta.filas == [FILA]
    cliente.cerrar()


def test_una_cabecera_de_campos_ilegible_no_inventa_campos() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA], **{"X-SODA2-Fields": "no es json"})], registro)

    respuesta = cliente.consultar(FUENTE, DATASET, {})

    assert respuesta.consulta.campos == ()
    cliente.cerrar()


def test_una_cabecera_de_campos_que_no_es_lista_no_inventa_campos() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA], **{"X-SODA2-Fields": '{"a":1}'})], registro)

    respuesta = cliente.consultar(FUENTE, DATASET, {})

    assert respuesta.consulta.campos == ()
    cliente.cerrar()


def test_un_304_sin_nada_guardado_no_se_toma_por_dato() -> None:
    """No debería ocurrir, pero si el portal responde 304 sin que hubiéramos guardado nada,
    no hay filas que devolver: se informa como fuente sin respuesta."""
    registro = Registro()
    cliente = _cliente([httpx.Response(304)], registro, reintentos=0)

    with pytest.raises(FuenteNoDisponible) as capturado:
        cliente.consultar(FUENTE, DATASET, {})

    assert capturado.value.codigo_http == 304
    cliente.cerrar()


# --------------------------------------------------------------------------------------
# Encabezados y tiempo de espera
# --------------------------------------------------------------------------------------


def test_el_token_viaja_solo_cuando_esta_configurado() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA])], registro, token="abc123")
    cliente.consultar(FUENTE, DATASET, {})
    assert registro.peticiones[0].headers["X-App-Token"] == "abc123"
    cliente.cerrar()

    otro = Registro()
    sin_token = _cliente([_ok([FILA])], otro)
    sin_token.consultar(FUENTE, DATASET, {})
    assert "X-App-Token" not in otro.peticiones[0].headers
    sin_token.cerrar()


def test_el_cliente_se_identifica_ante_el_portal_publico() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA])], registro)
    cliente.consultar(FUENTE, DATASET, {})

    agente = registro.peticiones[0].headers["User-Agent"]
    assert "SupervisionContratos" in agente
    cliente.cerrar()


def test_el_tiempo_de_espera_separa_conexion_de_lectura_y_llega_al_transporte() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA])], registro, tiempo_espera=8.0)
    cliente.consultar(FUENTE, DATASET, {})

    espera = registro.peticiones[0].extensions["timeout"]
    assert espera["read"] == 8.0
    assert espera["connect"] == 5.0
    cliente.cerrar()


# --------------------------------------------------------------------------------------
# Caché con revalidación por fecha
# --------------------------------------------------------------------------------------


def test_dentro_de_la_vigencia_la_segunda_consulta_no_sale_a_la_red() -> None:
    registro = Registro()
    reloj = RelojFalso()
    cliente = _cliente([_ok([FILA])], registro, reloj, ttl_cache=600.0)

    primera = cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    reloj.avanzar(120.0)
    segunda = cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})

    assert len(registro.peticiones) == 1
    assert segunda.filas == primera.filas
    assert segunda.consulta.desde_cache is True
    assert segunda.consulta.momento == primera.consulta.momento
    cliente.cerrar()


def test_una_consulta_distinta_no_se_sirve_de_la_cache_de_otra() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA]), _ok([])], registro, ttl_cache=600.0)

    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "B"})

    assert len(registro.peticiones) == 2
    cliente.cerrar()


def test_vencida_la_vigencia_se_revalida_por_fecha_y_un_304_no_descarga_de_nuevo() -> None:
    registro = Registro()
    reloj = RelojFalso()
    cliente = _cliente(
        [_ok([FILA]), httpx.Response(304)], registro, reloj, ttl_cache=600.0
    )

    primera = cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    reloj.avanzar(900.0)
    segunda = cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})

    assert len(registro.peticiones) == 2
    assert registro.peticiones[1].headers["If-Modified-Since"] == FRESCO
    assert segunda.filas == primera.filas
    assert segunda.consulta.desde_cache is True
    cliente.cerrar()


def test_un_304_renueva_la_vigencia_sin_volver_a_preguntar() -> None:
    registro = Registro()
    reloj = RelojFalso()
    cliente = _cliente(
        [_ok([FILA]), httpx.Response(304)], registro, reloj, ttl_cache=600.0
    )

    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    reloj.avanzar(900.0)
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    reloj.avanzar(120.0)
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})

    assert len(registro.peticiones) == 2
    cliente.cerrar()


def test_vencida_la_vigencia_un_200_reemplaza_lo_guardado() -> None:
    registro = Registro()
    reloj = RelojFalso()
    otra = {"id_contrato": "CO1.PCCNTR.10147763", "valor_del_contrato": "21000000"}
    cliente = _cliente([_ok([FILA]), _ok([otra])], registro, reloj, ttl_cache=600.0)

    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    reloj.avanzar(900.0)
    segunda = cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})

    assert segunda.filas == [otra]
    assert segunda.consulta.desde_cache is False
    cliente.cerrar()


def test_la_cache_no_crece_sin_limite() -> None:
    registro = Registro()
    cliente = _cliente(
        lambda _p: _ok([FILA]), registro, ttl_cache=600.0, maximo_cache=3
    )

    for numero in range(5):
        cliente.consultar(FUENTE, DATASET, {"id_contrato": str(numero)})
    assert len(registro.peticiones) == 5

    # La primera ya fue desalojada: vuelve a salir a la red.
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "0"})
    assert len(registro.peticiones) == 6
    # La última sigue vigente: no sale.
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "4"})
    assert len(registro.peticiones) == 6
    cliente.cerrar()


def test_con_la_cache_apagada_cada_consulta_sale_a_la_red() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA]), _ok([FILA])], registro, ttl_cache=0.0)

    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})

    assert len(registro.peticiones) == 2
    cliente.cerrar()


# --------------------------------------------------------------------------------------
# Reintentos: donde sirven y donde no
# --------------------------------------------------------------------------------------


def test_un_limite_de_trafico_se_reintenta_y_la_segunda_vez_responde() -> None:
    registro = Registro()
    cliente = _cliente([httpx.Response(429), _ok([FILA])], registro, reintentos=2)

    respuesta = cliente.consultar(FUENTE, DATASET, {})

    assert respuesta.consulta.estado is EstadoConsulta.CONFIRMADO
    assert respuesta.consulta.intentos == 2
    assert registro.esperas == [1.0]
    cliente.cerrar()


def test_se_respeta_el_retry_after_que_pide_el_portal() -> None:
    registro = Registro()
    cliente = _cliente(
        [httpx.Response(429, headers={"Retry-After": "3"}), _ok([FILA])],
        registro,
        reintentos=2,
    )

    cliente.consultar(FUENTE, DATASET, {})

    assert registro.esperas == [3.0]
    cliente.cerrar()


def test_un_retry_after_ilegible_no_rompe_el_reintento() -> None:
    registro = Registro()
    cliente = _cliente(
        [httpx.Response(503, headers={"Retry-After": "en un rato"}), _ok([FILA])],
        registro,
        reintentos=2,
    )

    cliente.consultar(FUENTE, DATASET, {})

    assert registro.esperas == [1.0]
    cliente.cerrar()


def test_un_rechazo_de_la_peticion_no_se_reintenta() -> None:
    registro = Registro()
    cliente = _cliente([httpx.Response(404)], registro, reintentos=2)

    with pytest.raises(FuenteNoDisponible) as capturado:
        cliente.consultar(FUENTE, DATASET, {})

    error = capturado.value
    assert error.codigo_http == 404
    assert error.motivo is MotivoFallo.PETICION_RECHAZADA
    assert error.consulta is not None
    assert error.consulta.intentos == 1
    assert len(registro.peticiones) == 1
    cliente.cerrar()


def test_el_tiempo_de_espera_agota_los_intentos_y_se_informa_el_motivo() -> None:
    registro = Registro()
    cliente = _cliente(
        [
            httpx.TimeoutException("agotado"),
            httpx.TimeoutException("agotado"),
            httpx.TimeoutException("agotado"),
        ],
        registro,
        reintentos=2,
    )

    with pytest.raises(FuenteNoDisponible) as capturado:
        cliente.consultar(FUENTE, DATASET, {})

    error = capturado.value
    assert error.motivo is MotivoFallo.TIEMPO_ESPERA
    assert error.codigo_http is None
    assert error.consulta is not None
    assert error.consulta.intentos == 3
    assert registro.esperas == [1.0, 2.0]
    cliente.cerrar()


def test_la_falta_de_conexion_se_distingue_del_tiempo_de_espera() -> None:
    registro = Registro()
    cliente = _cliente([httpx.ConnectError("sin red")], registro, reintentos=0)

    with pytest.raises(FuenteNoDisponible) as capturado:
        cliente.consultar(FUENTE, DATASET, {})

    assert capturado.value.motivo is MotivoFallo.SIN_CONEXION
    cliente.cerrar()


def test_un_error_del_servidor_agotado_se_informa_como_tal() -> None:
    registro = Registro()
    cliente = _cliente([httpx.Response(500), httpx.Response(500)], registro, reintentos=1)

    with pytest.raises(FuenteNoDisponible) as capturado:
        cliente.consultar(FUENTE, DATASET, {})

    assert capturado.value.motivo is MotivoFallo.ERROR_SERVIDOR
    assert capturado.value.codigo_http == 500
    cliente.cerrar()


def test_una_respuesta_que_no_es_una_lista_no_se_toma_por_dato() -> None:
    registro = Registro()
    cliente = _cliente([httpx.Response(200, json={"error": "mal"})], registro)

    with pytest.raises(FuenteNoDisponible) as capturado:
        cliente.consultar(FUENTE, DATASET, {})

    assert capturado.value.motivo is MotivoFallo.RESPUESTA_ILEGIBLE
    cliente.cerrar()


def test_un_cuerpo_que_no_es_json_no_se_toma_por_dato() -> None:
    registro = Registro()
    cliente = _cliente([httpx.Response(200, text="<html>mantenimiento</html>")], registro)

    with pytest.raises(FuenteNoDisponible) as capturado:
        cliente.consultar(FUENTE, DATASET, {})

    assert capturado.value.motivo is MotivoFallo.RESPUESTA_ILEGIBLE
    cliente.cerrar()


# --------------------------------------------------------------------------------------
# Cortesía con el portal
# --------------------------------------------------------------------------------------


def test_se_respeta_la_pausa_minima_que_pide_el_portal_entre_peticiones() -> None:
    registro = Registro()
    cliente = _cliente(
        [_ok([FILA]), _ok([FILA])], registro, ttl_cache=0.0, pausa_minima=1.0
    )

    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "B"})

    assert registro.esperas and registro.esperas[0] == pytest.approx(1.0)
    cliente.cerrar()


def test_si_ya_paso_el_tiempo_suficiente_no_se_espera_de_mas() -> None:
    registro = Registro()
    reloj = RelojFalso()
    cliente = _cliente(
        [_ok([FILA]), _ok([FILA])], registro, reloj, ttl_cache=0.0, pausa_minima=1.0
    )

    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    reloj.avanzar(5.0)
    cliente.consultar(FUENTE, DATASET, {"id_contrato": "B"})

    assert registro.esperas == []
    cliente.cerrar()


# --------------------------------------------------------------------------------------
# Lo que el cliente puede contar sin volver a salir a la red
# --------------------------------------------------------------------------------------


def test_el_cliente_recuerda_el_ultimo_estado_de_cada_conjunto() -> None:
    registro = Registro()
    cliente = _cliente([_ok([FILA]), _ok([])], registro, ttl_cache=0.0)

    cliente.consultar(FUENTE, DATASET, {"id_contrato": "A"})
    cliente.consultar(FUENTE, "ibyt-yi2f", {"id_contrato": "A"})

    ultimas = cliente.ultimas()
    assert {c.dataset for c in ultimas} == {DATASET, "ibyt-yi2f"}
    por_conjunto = {c.dataset: c for c in ultimas}
    assert por_conjunto[DATASET].estado is EstadoConsulta.CONFIRMADO
    assert por_conjunto["ibyt-yi2f"].estado is EstadoConsulta.SIN_COINCIDENCIA
    cliente.cerrar()


def test_una_fuente_caida_tambien_queda_en_lo_que_el_cliente_recuerda() -> None:
    registro = Registro()
    cliente = _cliente([httpx.Response(404)], registro, reintentos=0)

    with pytest.raises(FuenteNoDisponible):
        cliente.consultar(FUENTE, DATASET, {})

    (ultima,) = cliente.ultimas()
    assert ultima.estado is EstadoConsulta.SIN_RESPUESTA
    assert ultima.codigo_http == 404
    cliente.cerrar()


def test_sin_consultas_el_cliente_no_recuerda_nada() -> None:
    cliente = _cliente([], Registro())
    assert cliente.ultimas() == ()
    cliente.cerrar()
