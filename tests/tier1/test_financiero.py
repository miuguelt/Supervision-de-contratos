"""Tier 1 — cálculos del avance financiero del contrato.

Las cifras de referencia son las del informe real del contrato CO1.PCCNTR.7891056: valor del
contrato $112.090.000, facturado $57.762.500, saldo $54.327.500 y ejecución del 51,53 %.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.dominio.financiero import (
    dentro_del_plazo,
    deduplicar_registros_presupuestales,
    indexar_por_ipc,
    porcentaje_adiciones,
    porcentaje_ejecucion,
    recalcular_avance,
    saldo,
    total_facturado,
    valor_actual_contrato,
)
from app.dominio.modelos import RegistroFinanciero, RegistroPresupuestal

pytestmark = pytest.mark.tier1

VALOR_CONTRATO = Decimal("112090000")
FACTURADO = Decimal("57762500")


def test_saldo_del_informe_real() -> None:
    assert saldo(VALOR_CONTRATO, FACTURADO) == Decimal("54327500")


def test_saldo_sin_datos() -> None:
    assert saldo(None, FACTURADO) is None
    assert saldo(VALOR_CONTRATO, None) is None


def test_porcentaje_de_ejecucion_del_informe_real() -> None:
    assert porcentaje_ejecucion(VALOR_CONTRATO, FACTURADO) == Decimal("51.53")


def test_porcentaje_de_ejecucion_sin_base() -> None:
    assert porcentaje_ejecucion(Decimal(0), FACTURADO) is None
    assert porcentaje_ejecucion(None, FACTURADO) is None
    assert porcentaje_ejecucion(VALOR_CONTRATO, None) is None


def test_valor_actual_suma_adiciones() -> None:
    assert valor_actual_contrato(Decimal("100"), (Decimal("20"), Decimal("5"))) == Decimal("125")
    assert valor_actual_contrato(Decimal("100")) == Decimal("100")
    assert valor_actual_contrato(None, (Decimal("20"),)) is None


def test_porcentaje_de_adiciones() -> None:
    assert porcentaje_adiciones(Decimal("100"), (Decimal("60"),)) == Decimal("60.00")
    assert porcentaje_adiciones(Decimal(0), (Decimal("60"),)) is None
    assert porcentaje_adiciones(None, (Decimal("60"),)) is None


def test_copias_identicas_de_un_registro_presupuestal_se_cuentan_una_vez() -> None:
    rp = RegistroPresupuestal(
        numero="389026",
        valor_inicial=Decimal("10318193"),
        valor_actual=Decimal("10318193"),
        cdp_numero="8526",
        contrato="CO1.PCCNTR.10147763",
    )
    otro = RegistroPresupuestal(
        numero="389027",
        valor_inicial=Decimal("500000"),
        valor_actual=Decimal("500000"),
        cdp_numero="8526",
    )

    assert deduplicar_registros_presupuestales((rp, rp, otro)) == (rp, otro)
    assert deduplicar_registros_presupuestales(()) == ()


def test_de_un_registro_presupuestal_actualizado_cuenta_solo_la_version_vigente() -> None:
    inicial = RegistroPresupuestal(
        numero="389026",
        fecha=date(2026, 11, 24),
        valor_inicial=Decimal("10318193"),
        valor_actual=Decimal("10318193"),
        fecha_reporte=date(2026, 11, 24),
    )
    adicionado = replace(
        inicial, valor_actual=Decimal("15477100"), fecha_reporte=date(2026, 12, 14)
    )
    assert deduplicar_registros_presupuestales((inicial, adicionado)) == (adicionado,)
    assert deduplicar_registros_presupuestales((adicionado, inicial)) == (adicionado,)

    # Una reducción posterior también manda, aunque su valor sea menor.
    reducido = replace(inicial, valor_actual=Decimal("9000000"), fecha_reporte=date(2026, 12, 20))
    assert deduplicar_registros_presupuestales((adicionado, reducido)) == (reducido,)

    # Los análisis guardados antes no traen la fecha del reporte: decide el mayor valor.
    sin_fecha = replace(inicial, fecha_reporte=None)
    mayor = replace(sin_fecha, valor_inicial=Decimal("15477100"), valor_actual=None)
    assert deduplicar_registros_presupuestales((sin_fecha, mayor)) == (mayor,)

    # El número se reinicia cada vigencia, y sin número no se sabe si es el mismo compromiso.
    otra_vigencia = replace(inicial, fecha=date(2025, 11, 24))
    assert len(deduplicar_registros_presupuestales((inicial, otra_vigencia))) == 2
    uno = RegistroPresupuestal(valor_actual=Decimal(1))
    dos = RegistroPresupuestal(valor_actual=Decimal(2))
    vacio = RegistroPresupuestal()
    assert deduplicar_registros_presupuestales((uno, uno, dos, vacio)) == (uno, dos, vacio)


def test_recalculo_acumula_las_facturas() -> None:
    registros = (
        RegistroFinanciero(fecha=date(2026, 7, 30), numero_factura="2210", valor_facturado=FACTURADO),
        RegistroFinanciero(fecha=date(2026, 8, 30), numero_factura="2290", valor_facturado=Decimal("20000000")),
    )
    recalculados = recalcular_avance(registros, VALOR_CONTRATO)

    assert recalculados[0].valor_ejecutado == FACTURADO
    assert recalculados[0].saldo == Decimal("54327500")
    assert recalculados[0].porcentaje == Decimal("51.53")
    assert recalculados[1].valor_ejecutado == Decimal("77762500")
    assert recalculados[1].saldo == Decimal("34327500")
    # 77.762.500 / 112.090.000 = 69,37505 %, que redondeado hacia arriba da 69,38 %.
    assert recalculados[1].porcentaje == Decimal("69.38")


def test_recalculo_tolera_filas_sin_valor() -> None:
    registros = (RegistroFinanciero(numero_factura="sin monto"),)
    recalculados = recalcular_avance(registros, VALOR_CONTRATO)
    assert recalculados[0].valor_ejecutado == Decimal(0)
    assert recalculados[0].porcentaje == Decimal("0.00")


def test_recalculo_sin_valor_del_contrato_no_calcula_porcentaje() -> None:
    registros = (RegistroFinanciero(valor_facturado=FACTURADO),)
    recalculados = recalcular_avance(registros, None)
    assert recalculados[0].porcentaje is None
    assert recalculados[0].saldo is None


def test_total_facturado() -> None:
    registros = (
        RegistroFinanciero(valor_facturado=Decimal("10")),
        RegistroFinanciero(valor_facturado=None),
        RegistroFinanciero(valor_facturado=Decimal("5")),
    )
    assert total_facturado(registros) == Decimal("15")
    assert total_facturado(()) == Decimal(0)


def test_dentro_del_plazo() -> None:
    inicio, fin = date(2026, 6, 19), date(2026, 12, 18)
    assert dentro_del_plazo(date(2026, 7, 30), inicio, fin) is True
    assert dentro_del_plazo(date(2026, 6, 19), inicio, fin) is True
    assert dentro_del_plazo(date(2027, 1, 5), inicio, fin) is False
    assert dentro_del_plazo(None, inicio, fin) is None
    assert dentro_del_plazo(date(2026, 7, 30), None, fin) is None
    assert dentro_del_plazo(date(2026, 7, 30), inicio, None) is None


def test_indexacion_por_ipc() -> None:
    indexado = indexar_por_ipc(Decimal("1000000"), Decimal("100"), Decimal("105.5"))
    assert indexado == Decimal("1055000.00")


def test_indexacion_sin_serie_no_inventa_valor() -> None:
    assert indexar_por_ipc(Decimal("1000000"), None, Decimal("105")) is None
    assert indexar_por_ipc(Decimal("1000000"), Decimal("0"), Decimal("105")) is None
    assert indexar_por_ipc(Decimal("1000000"), Decimal("100"), None) is None
    assert indexar_por_ipc(None, Decimal("100"), Decimal("105")) is None
