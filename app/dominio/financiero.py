"""Cálculos financieros del informe de supervisión.

El formato GCCON-F-031 pide valor facturado, valor ejecutado, saldo y porcentaje de
ejecución. Aquí se recalculan a partir del valor actual del contrato y de las facturas
del periodo, para poder contrastarlos contra lo que el supervisor escribió.
"""

from __future__ import annotations

from dataclasses import astuple, replace
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from app.dominio.modelos import RegistroFinanciero, RegistroPresupuestal

CENTESIMA = Decimal("0.01")


def _vigencia_del_reporte(registro: RegistroPresupuestal) -> tuple[date, Decimal]:
    """Orden entre versiones: el reporte más reciente y, sin fecha que decida, el mayor valor."""
    valor = registro.valor_actual if registro.valor_actual is not None else registro.valor_inicial
    return registro.fecha_reporte or date.min, valor or Decimal(0)


def deduplicar_registros_presupuestales(
    registros: tuple[RegistroPresupuestal, ...],
) -> tuple[RegistroPresupuestal, ...]:
    """Deja una sola versión de cada compromiso: la vigente.

    Una adición no expide otro registro: el SIIF actualiza el mismo número, y su nuevo valor ya
    incluye el anterior. Sumar los dos reportes contaría dos veces el valor inicial. El número se
    reinicia cada vigencia, así que se compara junto con el año. Un registro sin número solo se
    descarta si es una copia idéntica.
    """
    vigentes: dict[object, RegistroPresupuestal] = {}
    for registro in registros:
        clave: object = (
            (registro.numero, registro.fecha.year if registro.fecha else None)
            if registro.numero
            else astuple(registro)
        )
        previo = vigentes.get(clave)
        if previo is None or _vigencia_del_reporte(registro) > _vigencia_del_reporte(previo):
            vigentes[clave] = registro
    return tuple(vigentes.values())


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
