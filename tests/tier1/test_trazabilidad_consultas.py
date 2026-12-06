"""Tier 1 — sello de trazabilidad de las consultas a fuentes públicas.

El dominio debe poder decir, de cada consulta, qué fuente se preguntó, cuándo, con qué
resultado y a qué fecha está cortado el conjunto. También debe distinguir una respuesta
vacía de una fuente que no respondió: una respuesta vacía no prueba que el registro no
exista, y confundirlas es lo que produce un falso «sin antecedentes».
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.dominio.modelos import (
    Certeza,
    ConsultaExterna,
    EstadoConsulta,
    MotivoFallo,
    Origen,
    TipoOrigen,
    certeza_de,
    origen_web,
)

pytestmark = pytest.mark.tier1


MOMENTO = datetime(2026, 11, 30, 14, 12)
CORTE = datetime(2026, 10, 27, 9, 13)


def _confirmada(**cambios: object) -> ConsultaExterna:
    datos: dict[str, object] = {
        "fuente": "SECOP II (datos abiertos)",
        "dataset": "jbjy-vk9h",
        "url": "https://www.datos.gov.co/resource/jbjy-vk9h.json?%24limit=1",
        "criterio": "id_contrato=CO1.PCCNTR.10147763",
        "momento": MOMENTO,
        "estado": EstadoConsulta.CONFIRMADO,
        "filas": 1,
    }
    datos.update(cambios)
    return ConsultaExterna(**datos)  # type: ignore[arg-type]


# --------------------------------------------------------------------------------------
# Rótulo: legible, fechado y sin texto de excepción
# --------------------------------------------------------------------------------------


def test_el_rotulo_de_una_consulta_confirmada_nombra_fuente_conjunto_y_momento() -> None:
    rotulo = _confirmada().rotulo()
    assert "SECOP II (datos abiertos) (jbjy-vk9h)" in rotulo
    assert "confirmada" in rotulo
    assert "consultado el 30/11/2026 a las 14:12" in rotulo


def test_el_rotulo_omite_el_conjunto_cuando_la_fuente_no_tiene_uno() -> None:
    rotulo = _confirmada(fuente="IPC del DANE", dataset="").rotulo()
    assert rotulo.startswith("IPC del DANE ·")
    assert "(" not in rotulo.split("·")[0]


def test_el_rotulo_omite_el_momento_cuando_la_consulta_no_se_intento() -> None:
    consulta = ConsultaExterna(
        fuente="SECOP II (datos abiertos)",
        dataset="jbjy-vk9h",
        estado=EstadoConsulta.NO_CONSULTADO,
        motivo=MotivoFallo.SIN_IDENTIFICADOR,
    )
    rotulo = consulta.rotulo()
    assert "no se consultó" in rotulo
    assert "consultado el" not in rotulo


def test_el_rotulo_de_una_fuente_que_no_respondio_lleva_el_codigo_y_no_la_excepcion() -> None:
    consulta = _confirmada(
        estado=EstadoConsulta.SIN_RESPUESTA,
        codigo_http=429,
        motivo=MotivoFallo.LIMITE_TASA,
        detalle="httpx.HTTPStatusError: Client error '429 Too Many Requests'",
        filas=0,
    )
    rotulo = consulta.rotulo()
    assert "no respondió" in rotulo
    assert "HTTP 429" in rotulo
    assert "httpx" not in rotulo
    assert consulta.detalle.startswith("httpx")


def test_el_rotulo_de_una_fuente_sin_codigo_no_inventa_uno() -> None:
    rotulo = _confirmada(
        estado=EstadoConsulta.SIN_RESPUESTA,
        codigo_http=None,
        motivo=MotivoFallo.TIEMPO_ESPERA,
        filas=0,
    ).rotulo()
    assert "no respondió" in rotulo
    assert "HTTP" not in rotulo


def test_el_rotulo_de_una_respuesta_vacia_no_afirma_ausencia() -> None:
    rotulo = _confirmada(estado=EstadoConsulta.SIN_COINCIDENCIA, filas=0).rotulo()
    assert "sin registro" in rotulo
    assert "no existe" not in rotulo
    assert "sin antecedentes" not in rotulo


def test_el_rotulo_de_un_conjunto_rezagado_dice_a_que_fecha_esta_cortado() -> None:
    rotulo = _confirmada(
        estado=EstadoConsulta.REZAGADO, verdad_del_conjunto=CORTE
    ).rotulo()
    assert "rezagados" in rotulo
    assert "conjunto actualizado el 27/10/2026" in rotulo


def test_el_rotulo_de_una_consulta_no_intentada_sin_motivo_sigue_siendo_legible() -> None:
    rotulo = ConsultaExterna(fuente="Tienda Virtual del Estado").rotulo()
    assert rotulo == "Tienda Virtual del Estado · no se consultó"


# --------------------------------------------------------------------------------------
# Rezago del conjunto
# --------------------------------------------------------------------------------------


def test_sin_fecha_de_corte_el_rezago_es_desconocido_y_no_cero() -> None:
    assert _confirmada(verdad_del_conjunto=None).rezago_dias(date(2026, 11, 30)) is None


def test_el_rezago_se_cuenta_en_dias_desde_el_corte_del_conjunto() -> None:
    consulta = _confirmada(verdad_del_conjunto=CORTE)
    assert consulta.rezago_dias(date(2026, 11, 30)) == 34


def test_un_conjunto_del_mismo_dia_no_tiene_rezago() -> None:
    consulta = _confirmada(verdad_del_conjunto=datetime(2026, 11, 30, 5, 30))
    assert consulta.rezago_dias(date(2026, 11, 30)) == 0


def test_un_corte_posterior_a_la_fecha_de_analisis_no_produce_rezago_negativo() -> None:
    consulta = _confirmada(verdad_del_conjunto=datetime(2026, 12, 2, 5, 30))
    assert consulta.rezago_dias(date(2026, 11, 30)) == 0


# --------------------------------------------------------------------------------------
# Qué trajo datos y qué respalda una afirmación
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("estado", "esperado"),
    [
        (EstadoConsulta.CONFIRMADO, True),
        (EstadoConsulta.REZAGADO, True),
        (EstadoConsulta.SIN_COINCIDENCIA, False),
        (EstadoConsulta.SIN_RESPUESTA, False),
        (EstadoConsulta.NO_CONSULTADO, False),
    ],
)
def test_trajo_datos_distingue_la_consulta_que_devolvio_algo(
    estado: EstadoConsulta, esperado: bool
) -> None:
    assert _confirmada(estado=estado).trajo_datos() is esperado


@pytest.mark.parametrize(
    ("estado", "esperada"),
    [
        (EstadoConsulta.CONFIRMADO, Certeza.VERIFICADO),
        (EstadoConsulta.REZAGADO, Certeza.SIN_VERIFICAR),
        (EstadoConsulta.SIN_COINCIDENCIA, Certeza.SIN_VERIFICAR),
        (EstadoConsulta.SIN_RESPUESTA, Certeza.SIN_VERIFICAR),
        (EstadoConsulta.NO_CONSULTADO, Certeza.SIN_VERIFICAR),
    ],
)
def test_solo_una_consulta_confirmada_respalda_una_afirmacion(
    estado: EstadoConsulta, esperada: Certeza
) -> None:
    assert certeza_de(estado) is esperada


# --------------------------------------------------------------------------------------
# Origen: el documento local y la fuente web se citan distinto
# --------------------------------------------------------------------------------------


def test_un_origen_documental_se_cita_como_siempre() -> None:
    assert Origen("contrato.pdf", 3).citar() == "contrato.pdf, página 3"
    assert Origen("contrato.pdf").citar() == "contrato.pdf"
    assert Origen("contrato.pdf").tipo is TipoOrigen.DOCUMENTO


def test_un_origen_web_se_cita_con_su_conjunto_y_la_fecha_de_consulta() -> None:
    origen = origen_web(_confirmada())
    assert origen.tipo is TipoOrigen.FUENTE_WEB
    assert origen.url.startswith("https://www.datos.gov.co/resource/jbjy-vk9h.json")
    cita = origen.citar()
    assert "SECOP II (datos abiertos)" in cita
    assert "jbjy-vk9h" in cita
    assert "consultado el 30/11/2026 a las 14:12" in cita


def test_un_origen_web_sin_conjunto_ni_momento_cita_solo_la_fuente() -> None:
    origen = origen_web(
        ConsultaExterna(fuente="Tienda Virtual del Estado", estado=EstadoConsulta.CONFIRMADO)
    )
    assert origen.citar() == "Tienda Virtual del Estado"
