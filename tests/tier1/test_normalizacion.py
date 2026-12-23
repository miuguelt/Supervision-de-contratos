"""Tier 1 — normalización de montos, fechas, porcentajes y documentos de identidad."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.dominio.normalizacion import (
    a_decimal,
    a_fecha,
    a_porcentaje,
    clave_rotulo,
    colapsar_espacios,
    digito_verificacion_nit,
    fecha_en_palabras,
    formatear_fecha,
    formatear_pesos,
    formatear_porcentaje,
    limpiar_cortes_pdf,
    meses_entre,
    nit_coherente,
    periodo_en_texto,
    sin_tildes,
    solo_digitos,
)

pytestmark = pytest.mark.tier1


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("$ 196.000", Decimal("196000")),
        ("200.500,00$", Decimal("200500.00")),
        ("12.139.050 COP", Decimal("12139050")),
        ("10,00", Decimal("10.00")),
        ("1.950", Decimal("1950")),
        ("1,5", Decimal("1.5")),
        ("-1.500,25", Decimal("-1500.25")),
        ("17.000.000,00", Decimal("17000000.00")),
        ("1.234.567,89", Decimal("1234567.89")),
        ("0", Decimal("0")),
        ("9", Decimal("9")),
        ("1,2345", Decimal("12345")),
        ("12.34", Decimal("12.34")),
    ],
)
def test_a_decimal_lee_formato_colombiano(texto: str, esperado: Decimal) -> None:
    assert a_decimal(texto) == esperado


@pytest.mark.parametrize("texto", ["N/A", "", "sin valor", "—"])
def test_a_decimal_sin_numero_devuelve_none(texto: str) -> None:
    assert a_decimal(texto) is None


def test_a_decimal_acepta_otros_tipos() -> None:
    assert a_decimal(None) is None
    assert a_decimal(True) is None
    assert a_decimal(Decimal("5")) == Decimal("5")
    assert a_decimal(7) == Decimal("7")
    assert a_decimal(7.5) == Decimal("7.5")


def test_a_decimal_rechaza_lo_que_no_es_numero() -> None:
    """Un texto con puntuacion imposible no se adivina: devuelve None."""
    assert a_decimal("1..2.") is None


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (Decimal("112090000"), "$112.090.000"),
        (Decimal("200500.00"), "$200.500"),
        (Decimal("200500.50"), "$200.500,50"),
        (Decimal("-1500"), "-$1.500"),
        (0, "$0"),
        (None, ""),
    ],
)
def test_formatear_pesos(valor, esperado: str) -> None:
    assert formatear_pesos(valor) == esperado


def test_formatear_porcentaje_usa_coma_decimal() -> None:
    assert formatear_porcentaje(Decimal("51.5345")) == "51,53%"
    assert formatear_porcentaje(Decimal("15"), decimales=0) == "15%"
    assert formatear_porcentaje(None) == ""


def test_a_porcentaje_reutiliza_la_lectura_de_montos() -> None:
    assert a_porcentaje("10,00") == Decimal("10.00")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("19/06/2026", date(2026, 6, 19)),
        ("2026-06-19", date(2026, 6, 19)),
        ("2026/12/03", date(2026, 12, 3)),
        ("13 de noviembre del 2026", date(2026, 11, 13)),
        ("19 de junio de 2026", date(2026, 6, 19)),
        ("6/05/2027 6:00:00 PM", date(2027, 5, 6)),
        ("19 de JUNIO 2026", date(2026, 6, 19)),
    ],
)
def test_a_fecha_lee_los_formatos_del_expediente(texto: str, esperado: date) -> None:
    assert a_fecha(texto) == esperado


@pytest.mark.parametrize("texto", ["31/02/2026", "sin fecha", "", "32 de junio de 2026"])
def test_a_fecha_rechaza_lo_imposible(texto: str) -> None:
    assert a_fecha(texto) is None


def test_a_fecha_acepta_fecha_y_marca_de_tiempo() -> None:
    assert a_fecha(None) is None
    assert a_fecha(date(2026, 1, 2)) == date(2026, 1, 2)
    assert a_fecha(datetime(2026, 1, 2, 10, 30)) == date(2026, 1, 2)


def test_a_fecha_con_mes_desconocido_cae_al_formato_numerico() -> None:
    assert a_fecha("19 de brumario de 2026") is None


def test_formatear_fecha_y_periodo() -> None:
    assert formatear_fecha(date(2026, 6, 19)) == "19/06/2026"
    assert formatear_fecha(None) == ""
    assert periodo_en_texto(date(2026, 6, 19), date(2026, 7, 29)) == (
        "Desde el 19/06/2026 al 29/07/2026"
    )
    assert periodo_en_texto(None, date(2026, 7, 29)) == ""
    assert periodo_en_texto(date(2026, 7, 29), None) == ""


def test_fecha_en_palabras_como_la_constancia_del_formato() -> None:
    assert fecha_en_palabras(date(2026, 7, 30)) == (
        "treinta (30) días del mes de julio de 2026"
    )
    assert fecha_en_palabras(date(2026, 7, 1)) == "uno (1) día del mes de julio de 2026"
    assert fecha_en_palabras(None) == ""


def test_meses_entre_cuenta_meses_completos() -> None:
    assert meses_entre(date(2026, 1, 15), date(2026, 7, 14)) == 5
    assert meses_entre(date(2026, 1, 15), date(2026, 7, 15)) == 6
    assert meses_entre(date(2026, 7, 15), date(2026, 1, 15)) == 0


def test_nit_con_digito_de_verificacion_real() -> None:
    assert digito_verificacion_nit("901498034") == 6
    assert nit_coherente("901498034-6") is True
    assert nit_coherente("901498034-1") is False
    assert nit_coherente("901498034") is False
    assert nit_coherente("-6") is False
    assert nit_coherente("901498034-") is False


def test_digito_verificacion_con_entradas_fuera_de_rango() -> None:
    assert digito_verificacion_nit("") is None
    assert digito_verificacion_nit("1" * 20) is None
    # 8 x 3 = 24; 24 mod 11 = 2; digito = 11 - 2 = 9.
    assert digito_verificacion_nit("8") == 9


def test_utilidades_de_texto() -> None:
    assert sin_tildes("Pública") == "Publica"
    assert clave_rotulo(" Fecha de suscripción : ") == "FECHA DE SUSCRIPCION"
    assert colapsar_espacios("  dos   espacios \n y salto ") == "dos espacios y salto"
    assert solo_digitos("901.498.034-6") == "9014980346"
    assert solo_digitos(None) == ""


def test_a_decimal_con_punto_decimal_al_final_del_grupo() -> None:
    """Formato mixto anglosajon: el separador decimal es el que queda mas a la derecha."""
    assert a_decimal("1,234.56") == Decimal("1234.56")


def test_a_decimal_con_cuatro_decimales_trata_el_punto_como_miles() -> None:
    assert a_decimal("1.2345") == Decimal("12345")


def test_digito_verificacion_con_residuo_cero() -> None:
    assert digito_verificacion_nit("0") == 0


def test_limpiar_cortes_pdf_recompone_palabras_partidas_sin_afectar_conectores() -> None:
    assert limpiar_cortes_pdf("") == ""
    assert (
        limpiar_cortes_pdf(
            "Entregar con calida d y a satisfacció n del SENA bajo pena l y marc o normativo."
        )
        == "Entregar con calidad y a satisfacción del SENA bajo penal y marco normativo."
    )
    assert (
        limpiar_cortes_pdf(
            "Prevenir la v iolencia y responder ante autor idades conforme al artículo 616 -1 , 617 ."
        )
        == "Prevenir la violencia y responder ante autoridades conforme al artículo 616-1, 617 ."
    )
    # Conserva palabras reales de una sola letra: a, e, o, u, y.
    assert (
        limpiar_cortes_pdf("Entregar a tiempo e informar o corregir u omitir y registrar.")
        == "Entregar a tiempo e informar o corregir u omitir y registrar."
    )
