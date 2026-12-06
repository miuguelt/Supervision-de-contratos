"""Tier 1 — el contexto de análisis transporta el registro de consultas externas.

Las reglas no salen a la red: reciben por contexto qué se consultó y con qué resultado. El
registro conviven con la lista de texto que ya existía, porque un análisis guardado antes de
este cambio solo trae esa lista.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.dominio.modelos import ConsultaExterna, EstadoConsulta, Expediente
from app.dominio.reglas.base import ContextoAnalisis, Umbrales

pytestmark = pytest.mark.tier1


MOMENTO = datetime(2026, 11, 30, 14, 12)


def _consulta(estado: EstadoConsulta, dataset: str = "jbjy-vk9h") -> ConsultaExterna:
    return ConsultaExterna(
        fuente="SECOP II (datos abiertos)",
        dataset=dataset,
        estado=estado,
        momento=MOMENTO,
    )


def _contexto(**cambios: object) -> ContextoAnalisis:
    return ContextoAnalisis(expediente=Expediente(), **cambios)  # type: ignore[arg-type]


# --------------------------------------------------------------------------------------
# Fuentes que no respondieron
# --------------------------------------------------------------------------------------


def test_sin_fuentes_ni_registro_no_hay_nada_que_constar() -> None:
    assert _contexto().sin_respuesta() == ()


def test_la_lista_de_texto_heredada_se_sigue_respetando() -> None:
    contexto = _contexto(fuentes_sin_respuesta=("Tienda Virtual del Estado: 503",))
    assert contexto.sin_respuesta() == ("Tienda Virtual del Estado: 503",)


def test_una_consulta_sin_respuesta_entra_con_su_rotulo_legible() -> None:
    contexto = _contexto(consultas_externas=(_consulta(EstadoConsulta.SIN_RESPUESTA),))
    (rotulo,) = contexto.sin_respuesta()
    assert "SECOP II (datos abiertos) (jbjy-vk9h)" in rotulo
    assert "no respondió" in rotulo


def test_el_texto_heredado_y_el_registro_se_suman_sin_perder_ninguno() -> None:
    contexto = _contexto(
        fuentes_sin_respuesta=("IPC del DANE: falta el archivo",),
        consultas_externas=(_consulta(EstadoConsulta.SIN_RESPUESTA),),
    )
    assert len(contexto.sin_respuesta()) == 2
    assert contexto.sin_respuesta()[0] == "IPC del DANE: falta el archivo"


@pytest.mark.parametrize(
    "estado",
    [
        EstadoConsulta.CONFIRMADO,
        EstadoConsulta.REZAGADO,
        EstadoConsulta.SIN_COINCIDENCIA,
        EstadoConsulta.NO_CONSULTADO,
    ],
)
def test_una_consulta_que_si_respondio_no_se_cuenta_como_caida(
    estado: EstadoConsulta,
) -> None:
    assert _contexto(consultas_externas=(_consulta(estado),)).sin_respuesta() == ()


# --------------------------------------------------------------------------------------
# Selección por estado
# --------------------------------------------------------------------------------------


def test_consultas_en_filtra_por_los_estados_pedidos() -> None:
    contexto = _contexto(
        consultas_externas=(
            _consulta(EstadoConsulta.CONFIRMADO, "jbjy-vk9h"),
            _consulta(EstadoConsulta.REZAGADO, "gjp9-cutm"),
            _consulta(EstadoConsulta.SIN_COINCIDENCIA, "ibyt-yi2f"),
        )
    )
    elegidas = contexto.consultas_en(EstadoConsulta.REZAGADO, EstadoConsulta.SIN_COINCIDENCIA)
    assert tuple(c.dataset for c in elegidas) == ("gjp9-cutm", "ibyt-yi2f")


def test_consultas_en_sin_coincidencias_devuelve_vacio() -> None:
    contexto = _contexto(consultas_externas=(_consulta(EstadoConsulta.CONFIRMADO),))
    assert contexto.consultas_en(EstadoConsulta.SIN_RESPUESTA) == ()


# --------------------------------------------------------------------------------------
# Umbral de rezago
# --------------------------------------------------------------------------------------


def test_el_umbral_de_rezago_son_quince_dias_por_el_ciclo_del_pago() -> None:
    assert Umbrales().dias_rezago_fuente == 15


def test_el_umbral_de_rezago_se_puede_ajustar_por_entidad() -> None:
    contexto = _contexto(umbrales=Umbrales(dias_rezago_fuente=7))
    assert contexto.umbrales.dias_rezago_fuente == 7


def test_el_rezago_se_mide_contra_la_fecha_del_analisis_no_contra_hoy() -> None:
    consulta = ConsultaExterna(
        fuente="SECOP II (datos abiertos)",
        dataset="gjp9-cutm",
        estado=EstadoConsulta.REZAGADO,
        momento=MOMENTO,
        verdad_del_conjunto=datetime(2026, 10, 27, 9, 13),
    )
    contexto = _contexto(consultas_externas=(consulta,), fecha_analisis=date(2026, 11, 30))
    assert consulta.rezago_dias(contexto.fecha_analisis) == 34
