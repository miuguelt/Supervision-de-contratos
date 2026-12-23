"""Cálculos financieros del informe de supervisión.

El formato GCCON-F-031 pide valor facturado, valor ejecutado, saldo y porcentaje de
ejecución. Aquí se recalculan a partir del valor actual del contrato y de las facturas
del periodo, para poder contrastarlos contra lo que el supervisor escribió.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from app.dominio.modelos import RegistroFinanciero, RegistroPresupuestal

CENTESIMA = Decimal("0.01")


def deduplicar_registros_presupuestales(
    registros: tuple[RegistroPresupuestal, ...],
) -> tuple[RegistroPresupuestal, ...]:
    """Descarta copias idénticas del mismo registro encontradas en varios soportes."""
    unicos: dict[tuple[object, ...], RegistroPresupuestal] = {}
    for registro in registros:
        clave = (
            registro.numero,
            registro.fecha,
            registro.valor_inicial,
            registro.valor_actual,
            registro.saldo_por_obligar,
            registro.estado,
            registro.cdp_numero,
            registro.tercero,
            registro.nit_tercero,
            registro.contrato,
            registro.dependencia,
            registro.fuente,
            registro.lineas,
        )
        unicos.setdefault(clave, registro)
    return tuple(unicos.values())


def saldo(valor_actual: Decimal | None, valor_ejecutado: Decimal | None) -> Decimal | None:
    """Saldo del contrato después de descontar lo ejecutado."""
    if valor_actual is None or valor_ejecutado is None:
        return None
    return valor_actual - valor_ejecutado


def porcentaje_ejecucion(
    valor_actual: Decimal | None, valor_ejecutado: Decimal | None
) -> Decimal | None:
    """Porcentaje de ejecución financiera, redondeado a dos decimales.

    Devuelve ``None`` cuando el valor actual del contrato es cero o falta, porque no existe
    un porcentaje de ejecución sobre un contrato sin valor.
    """
    if valor_actual is None or valor_ejecutado is None or valor_actual == 0:
        return None
    bruto = (valor_ejecutado / valor_actual) * Decimal(100)
    return bruto.quantize(CENTESIMA, rounding=ROUND_HALF_UP)


def valor_actual_contrato(
    valor_inicial: Decimal | None, adiciones: tuple[Decimal, ...] = ()
) -> Decimal | None:
    """Valor del contrato una vez sumadas las adiciones."""
    if valor_inicial is None:
        return None
    return valor_inicial + sum(adiciones, Decimal(0))


def porcentaje_adiciones(
    valor_inicial: Decimal | None, adiciones: tuple[Decimal, ...]
) -> Decimal | None:
    """Proporción que representan las adiciones sobre el valor inicial del contrato."""
    if valor_inicial is None or valor_inicial == 0:
        return None
    total = sum(adiciones, Decimal(0))
    return ((total / valor_inicial) * Decimal(100)).quantize(CENTESIMA, rounding=ROUND_HALF_UP)


def recalcular_avance(
    registros: tuple[RegistroFinanciero, ...], valor_actual: Decimal | None
) -> tuple[RegistroFinanciero, ...]:
    """Recalcula valor ejecutado acumulado, saldo y porcentaje de cada fila.

    El valor ejecutado de una fila es la suma de lo facturado hasta esa fila, inclusive. Las
    filas conservan su orden de presentación, que es el orden de los informes del contrato.
    """
    acumulado = Decimal(0)
    recalculados: list[RegistroFinanciero] = []
    for registro in registros:
        facturado = registro.valor_facturado or Decimal(0)
        acumulado += facturado
        recalculados.append(
            replace(
                registro,
                valor_ejecutado=acumulado,
                saldo=saldo(valor_actual, acumulado),
                porcentaje=porcentaje_ejecucion(valor_actual, acumulado),
            )
        )
    return tuple(recalculados)


def total_facturado(registros: tuple[RegistroFinanciero, ...]) -> Decimal:
    """Suma de las facturas reportadas."""
    return sum((r.valor_facturado or Decimal(0) for r in registros), Decimal(0))


def dentro_del_plazo(
    momento: date | None, inicio: date | None, terminacion: date | None
) -> bool | None:
    """Indica si una fecha cae dentro del plazo contractual.

    Devuelve ``None`` cuando falta alguno de los extremos del plazo: sin plazo conocido no se
    puede afirmar ni negar que el periodo esté dentro.
    """
    if momento is None or inicio is None or terminacion is None:
        return None
    return inicio <= momento <= terminacion


def indexar_por_ipc(
    valor: Decimal | None, ipc_origen: Decimal | None, ipc_destino: Decimal | None
) -> Decimal | None:
    """Lleva un precio de un mes a otro usando el índice de precios al consumidor.

    Se usa para saber si una cotización quedó desfasada por el paso del tiempo y no por
    sobrecosto. Devuelve ``None`` si falta cualquiera de los dos índices.
    """
    if valor is None or not ipc_origen or ipc_destino is None:
        return None
    return (valor * ipc_destino / ipc_origen).quantize(CENTESIMA, rounding=ROUND_HALF_UP)
