"""Tier 3 — contratos de los puertos de fuentes externas.

Dos cosas que el `Protocol` en tiempo de ejecución no vigila por sí solo: que la excepción de
fuente no disponible lleve el motivo y el código sin cambiar el mensaje que ya leen los
servicios, y que la firma del adaptador no se separe de la del puerto. La divergencia de
firma es la que obligaba al servicio a olfatear un atributo de infraestructura para saber si
podía pasar el NIT.
"""

from __future__ import annotations

import inspect

import pytest

from app.adaptadores.secop_abierto import ClienteSecopAbierto
from app.dominio.modelos import ConsultaExterna, EstadoConsulta, MotivoFallo
from app.puertos.precios import FuenteNoDisponible
from app.puertos.secop_abierto import FuenteSecopAbierto

pytestmark = pytest.mark.tier3


# --------------------------------------------------------------------------------------
# La excepción conserva su mensaje y gana el motivo
# --------------------------------------------------------------------------------------


def test_la_excepcion_pelada_sigue_siendo_valida_y_conserva_su_mensaje() -> None:
    error = FuenteNoDisponible("SECOP II (jbjy-vk9h): tiempo de espera agotado")

    assert str(error) == "SECOP II (jbjy-vk9h): tiempo de espera agotado"
    assert error.motivo is MotivoFallo.DESCONOCIDO
    assert error.codigo_http is None
    assert error.consulta is None


def test_la_excepcion_sigue_atrapandose_como_error_de_ejecucion() -> None:
    with pytest.raises(RuntimeError):
        raise FuenteNoDisponible("la fuente no respondió")


def test_la_excepcion_lleva_codigo_motivo_y_sello_cuando_el_adaptador_los_conoce() -> None:
    consulta = ConsultaExterna(
        fuente="SECOP II (datos abiertos)",
        dataset="jbjy-vk9h",
        estado=EstadoConsulta.SIN_RESPUESTA,
        codigo_http=429,
        motivo=MotivoFallo.LIMITE_TASA,
    )
    error = FuenteNoDisponible(
        "SECOP II (jbjy-vk9h): la fuente limitó el tráfico",
        codigo_http=429,
        motivo=MotivoFallo.LIMITE_TASA,
        consulta=consulta,
    )

    assert error.codigo_http == 429
    assert error.motivo is MotivoFallo.LIMITE_TASA
    assert error.consulta is consulta
    assert "429" not in str(error) or "HTTP" not in str(error)


def test_el_motivo_y_el_codigo_solo_se_pasan_por_nombre() -> None:
    with pytest.raises(TypeError):
        FuenteNoDisponible("mensaje", 429)  # type: ignore[misc]


# --------------------------------------------------------------------------------------
# El puerto declara el NIT y el adaptador no se separa de él
# --------------------------------------------------------------------------------------


def test_el_puerto_declara_el_nit_del_contratista() -> None:
    firma = inspect.signature(FuenteSecopAbierto.consultar)

    assert list(firma.parameters) == [
        "self",
        "id_contrato",
        "numero_proceso",
        "nit_contratista",
    ]
    assert firma.parameters["nit_contratista"].default == ""


def test_la_firma_del_adaptador_coincide_con_la_del_puerto() -> None:
    """Lo que ``isinstance`` contra un ``Protocol`` no detecta: la firma, no solo el nombre."""
    del_puerto = inspect.signature(FuenteSecopAbierto.consultar)
    del_adaptador = inspect.signature(ClienteSecopAbierto.consultar)

    assert list(del_adaptador.parameters) == list(del_puerto.parameters)
    for nombre, parametro in del_puerto.parameters.items():
        if nombre == "self":
            continue
        assert del_adaptador.parameters[nombre].default == parametro.default


def test_un_doble_con_la_firma_completa_satisface_el_puerto() -> None:
    class FuenteDoble:
        nombre = "SECOP II (doble)"

        def consultar(
            self,
            id_contrato: str = "",
            numero_proceso: str = "",
            nit_contratista: str = "",
        ):
            return None

    assert isinstance(FuenteDoble(), FuenteSecopAbierto)
