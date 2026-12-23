"""Reglas financieras del informe de supervisión.

Recalculan el avance del contrato y lo comparan con lo que el supervisor escribió. Un
porcentaje mal calculado en un informe de supervisión autoriza un pago equivocado.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

from app.dominio.financiero import (
    dentro_del_plazo,
    porcentaje_ejecucion,
    recalcular_avance,
    saldo,
    total_facturado,
)
from app.dominio.modelos import Hallazgo, InformeSupervision, Perspectiva, Severidad
from app.dominio.normalizacion import (
    a_decimal,
    a_fecha,
    formatear_fecha,
    formatear_pesos,
    formatear_porcentaje,
)
from app.dominio.reglas.base import ContextoAnalisis, DefinicionRegla, hallazgo

SUPERVISION_FINANCIERA = (
    "Ley 1474 de 2011, artículo 83: el supervisor ejerce el seguimiento financiero del "
    "contrato y responde por la exactitud de lo que certifica."
)


def _valor_actual(informe: InformeSupervision) -> Decimal | None:
    """Valor vigente del contrato: el actual si está diligenciado y, si no, el inicial."""
    return a_decimal(informe.valor_actual.valor) or a_decimal(informe.valor_inicial.valor)


# --------------------------------------------------------------------------------------
# FI-01
# --------------------------------------------------------------------------------------


def fi_01_recalculo_del_avance(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Recalcula saldo, valor ejecutado y porcentaje de cada fila del avance financiero."""
    informe = contexto.informe
    if informe is None or not informe.avance_financiero:
        return
    valor_actual = _valor_actual(informe)
    if valor_actual is None:
        yield hallazgo(
            FI_01,
            Severidad.ALTA,
            "El informe reporta avance financiero sin valor actual del contrato, así que el "
            "porcentaje de ejecución no se puede verificar.",
            "Diligenciar el valor inicial y el valor actual del contrato.",
            (),
        )
        return

    esperados = recalcular_avance(informe.avance_financiero, valor_actual)
    tolerancia = contexto.umbrales.tolerancia_monto
    tolerancia_pct = contexto.umbrales.tolerancia_porcentaje

    for declarado, esperado in zip(informe.avance_financiero, esperados):
        etiqueta = declarado.numero_factura or formatear_fecha(declarado.fecha) or "sin factura"
        if (
            declarado.valor_ejecutado is not None
            and esperado.valor_ejecutado is not None
            and abs(declarado.valor_ejecutado - esperado.valor_ejecutado) > tolerancia
        ):
            yield hallazgo(
                FI_01,
                Severidad.ALTA,
                f"En el registro «{etiqueta}», el valor ejecutado declarado "
                f"({formatear_pesos(declarado.valor_ejecutado)}) no corresponde a la suma de lo "
                f"facturado hasta esa fila ({formatear_pesos(esperado.valor_ejecutado)}).",
                "Corregir el valor ejecutado acumulado del informe.",
                (),
            )
        if (
            declarado.saldo is not None
            and esperado.saldo is not None
            and abs(declarado.saldo - esperado.saldo) > tolerancia
        ):
            yield hallazgo(
                FI_01,
                Severidad.ALTA,
                f"En el registro «{etiqueta}», el saldo declarado "
                f"({formatear_pesos(declarado.saldo)}) no coincide con el valor actual del "
                f"contrato menos lo ejecutado ({formatear_pesos(esperado.saldo)}).",
                "Corregir el saldo del contrato en el informe.",
                (),
            )
        if (
            declarado.porcentaje is not None
            and esperado.porcentaje is not None
            and abs(declarado.porcentaje - esperado.porcentaje) > tolerancia_pct
        ):
            yield hallazgo(
                FI_01,
                Severidad.MEDIA,
                f"En el registro «{etiqueta}», el porcentaje de ejecución declarado "
                f"({formatear_porcentaje(declarado.porcentaje)}) difiere del calculado "
                f"({formatear_porcentaje(esperado.porcentaje)}).",
                "Recalcular el porcentaje como valor ejecutado sobre valor actual del contrato.",
                (),
            )


FI_01 = DefinicionRegla(
    identificador="FI-01",
    perspectiva=Perspectiva.FINANCIERA,
    titulo="Recálculo del avance financiero",
    fundamento=SUPERVISION_FINANCIERA,
    evaluador=fi_01_recalculo_del_avance,
)


# --------------------------------------------------------------------------------------
# FI-02
# --------------------------------------------------------------------------------------


def fi_02_sobreejecucion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Detecta facturación por encima del valor del contrato."""
    informe = contexto.informe
    if informe is None or not informe.avance_financiero:
        return
    valor_actual = _valor_actual(informe)
    if valor_actual is None or valor_actual == 0:
        return
    acumulado = total_facturado(informe.avance_financiero)
    if acumulado <= valor_actual:
        return
    exceso = acumulado - valor_actual
    yield hallazgo(
        FI_02,
        Severidad.ALTA,
        f"Lo facturado ({formatear_pesos(acumulado)}) supera el valor actual del contrato "
        f"({formatear_pesos(valor_actual)}) en {formatear_pesos(exceso)}: el porcentaje de "
        f"ejecución daría {formatear_porcentaje(porcentaje_ejecucion(valor_actual, acumulado))}.",
        "No autorizar el pago: tramitar la adición antes de recibir facturación por encima del "
        "valor contratado.",
        (),
    )


FI_02 = DefinicionRegla(
    identificador="FI-02",
    perspectiva=Perspectiva.FINANCIERA,
    titulo="Sobreejecución del contrato",
    fundamento=(
        "Ley 80 de 1993, artículo 40, parágrafo: los contratos no pueden ejecutarse por encima "
        "del valor comprometido sin la modificación correspondiente."
    ),
    evaluador=fi_02_sobreejecucion,
)


# --------------------------------------------------------------------------------------
# FI-03
# --------------------------------------------------------------------------------------


def fi_03_periodo_del_informe(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Comprueba que las facturas del informe caigan dentro del plazo contractual."""
    informe = contexto.informe
    if informe is None or not informe.avance_financiero:
        return
    inicio = a_fecha(informe.fecha_inicio.valor)
    fin = a_fecha(informe.fecha_terminacion.valor)
    for registro in informe.avance_financiero:
        veredicto = dentro_del_plazo(registro.fecha, inicio, fin)
        if veredicto is None or veredicto:
            continue
        etiqueta = registro.numero_factura or "sin número"
        yield hallazgo(
            FI_03,
            Severidad.MEDIA,
            f"La factura {etiqueta} tiene fecha {formatear_fecha(registro.fecha)}, fuera del "
            f"plazo del contrato ({formatear_fecha(inicio)} a {formatear_fecha(fin)}).",
            "Verificar la fecha de la factura y, si corresponde a una entrega posterior al "
            "plazo, documentar la prórroga o el incumplimiento.",
            (),
        )


FI_03 = DefinicionRegla(
    identificador="FI-03",
    perspectiva=Perspectiva.FINANCIERA,
    titulo="Facturas fuera del plazo contractual",
    fundamento=SUPERVISION_FINANCIERA,
    evaluador=fi_03_periodo_del_informe,
)


# --------------------------------------------------------------------------------------
# FI-04
# --------------------------------------------------------------------------------------


def fi_04_valor_actual_contra_inicial(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa la coherencia entre valor inicial, valor actual y adiciones declaradas."""
    informe = contexto.informe
    if informe is None:
        return
    inicial = a_decimal(informe.valor_inicial.valor)
    actual = a_decimal(informe.valor_actual.valor)
    if inicial is None or actual is None:
        return

    sin_adicion = informe.adicion.valor.strip().upper() in {"", "N/A", "NO", "NINGUNA"}
    if actual == inicial:
        return
    if actual < inicial:
        yield hallazgo(
            FI_04,
            Severidad.ALTA,
            f"El valor actual del contrato ({formatear_pesos(actual)}) es menor que el valor "
            f"inicial ({formatear_pesos(inicial)}).",
            "Corregir el valor actual o documentar la reducción con el acta de modificación.",
            (),
        )
        return
    if sin_adicion:
        yield hallazgo(
            FI_04,
            Severidad.ALTA,
            f"El valor actual ({formatear_pesos(actual)}) supera el inicial "
            f"({formatear_pesos(inicial)}) en {formatear_pesos(actual - inicial)}, pero el "
            "informe no registra adición.",
            "Registrar el número y la fecha de la adición, o corregir el valor actual.",
            (),
        )
        return

    proporcion = ((actual - inicial) / inicial) * Decimal(100)
    if proporcion > contexto.umbrales.tope_adiciones_porcentaje:
        yield hallazgo(
            FI_04,
            Severidad.ALTA,
            f"Las adiciones representan {formatear_porcentaje(proporcion)} del valor inicial y "
            f"superan el tope del {contexto.umbrales.tope_adiciones_porcentaje}%.",
            "No adicionar el contrato por encima del cincuenta por ciento de su valor inicial: "
            "adelantar un nuevo proceso de selección.",
            (),
        )


FI_04 = DefinicionRegla(
    identificador="FI-04",
    perspectiva=Perspectiva.FINANCIERA,
    titulo="Adiciones y valor actual del contrato",
    fundamento=(
        "Ley 80 de 1993, artículo 40, parágrafo: los contratos no pueden adicionarse en más "
        "del cincuenta por ciento de su valor inicial, expresado en salarios mínimos."
    ),
    evaluador=fi_04_valor_actual_contra_inicial,
)


# --------------------------------------------------------------------------------------
# FI-05
# --------------------------------------------------------------------------------------


def fi_05_saldo_negativo(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Advierte cuando el saldo del contrato queda en negativo."""
    informe = contexto.informe
    if informe is None or not informe.avance_financiero:
        return
    valor_actual = _valor_actual(informe)
    if valor_actual is None:
        return
    acumulado = total_facturado(informe.avance_financiero)
    resultado = saldo(valor_actual, acumulado)
    if resultado is None or resultado >= 0:
        return
    yield hallazgo(
        FI_05,
        Severidad.ALTA,
        f"El saldo del contrato queda en {formatear_pesos(resultado)}.",
        "Suspender la autorización de pago hasta conciliar la facturación con el valor "
        "comprometido.",
        (),
    )


FI_05 = DefinicionRegla(
    identificador="FI-05",
    perspectiva=Perspectiva.FINANCIERA,
    titulo="Saldo del contrato en negativo",
    fundamento=SUPERVISION_FINANCIERA,
    evaluador=fi_05_saldo_negativo,
)


# --------------------------------------------------------------------------------------
# FI-06
# --------------------------------------------------------------------------------------


def fi_06_prorroga_y_polizas(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Comprueba que una prórroga venga acompañada de la ampliación de las pólizas."""
    informe = contexto.informe
    if informe is None:
        return
    tiene_prorroga = informe.prorroga.valor.strip().upper() not in {"", "N/A", "NO", "NINGUNA"}
    if not tiene_prorroga:
        return
    fin = a_fecha(informe.fecha_terminacion.valor)
    if fin is None:
        return
    amparos = [a for g in informe.garantias for a in g.amparos if a.hasta is not None]
    if not amparos:
        yield hallazgo(
            FI_06,
            Severidad.ALTA,
            f"El contrato registra la prórroga {informe.prorroga.valor} y el informe no reporta "
            "pólizas con vigencia verificable.",
            "Adjuntar el certificado modificatorio de las pólizas que extienda la vigencia.",
            (),
        )
        return
    cortos = [a for a in amparos if a.hasta < fin]
    if cortos:
        nombres = ", ".join(a.nombre for a in cortos)
        yield hallazgo(
            FI_06,
            Severidad.ALTA,
            f"El contrato fue prorrogado hasta el {formatear_fecha(fin)} y los amparos "
            f"{nombres} vencen antes de esa fecha.",
            "Requerir el certificado modificatorio de las pólizas antes de autorizar nuevos "
            "pagos.",
            (),
        )


FI_06 = DefinicionRegla(
    identificador="FI-06",
    perspectiva=Perspectiva.FINANCIERA,
    titulo="Prórroga sin ampliación de garantías",
    fundamento=(
        "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1: la garantía debe cubrir el plazo del "
        "contrato, incluidas sus prórrogas."
    ),
    evaluador=fi_06_prorroga_y_polizas,
)


# --------------------------------------------------------------------------------------
# FI-07
# --------------------------------------------------------------------------------------


def fi_07_tope_y_respaldo_modificacion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica el tope legal del 50 % y el saldo del CDP sobre la modificación propuesta."""
    from app.dominio.modelos import TipoModificacion
    from app.dominio.modificaciones import analizar_viabilidad_modificacion

    informe = contexto.informe
    if informe is None or not informe.detalle_modificacion.activa:
        return
    detalle = informe.detalle_modificacion
    if detalle.tipo not in (
        TipoModificacion.ADICION_VALOR,
        TipoModificacion.ADICION_Y_PRORROGA,
        TipoModificacion.COMPENSACION_REDUCCION,
    ):
        return

    diag = analizar_viabilidad_modificacion(
        contexto.expediente,
        informe,
        detalle,
        contexto.umbrales.tope_adiciones_porcentaje,
    )
    if not diag.cumple_tope_50 and diag.tope_50_valor is not None:
        yield hallazgo(
            FI_07,
            Severidad.ALTA,
            f"La adición proyectada ({formatear_pesos(diag.valor_modificacion)}, equivalente al "
            f"{formatear_porcentaje(diag.porcentaje_sobre_inicial)}) supera el tope legal del "
            f"{contexto.umbrales.tope_adiciones_porcentaje}% ({formatear_pesos(diag.tope_50_valor)}) "
            f"en {formatear_pesos(diag.exceso_tope_50)}.",
            "Ajustar las cantidades hasta el máximo permitido de "
            f"{formatear_pesos(diag.tope_50_valor)} o adelantar un nuevo proceso por el excedente.",
            (),
        )
    if diag.cumple_cdp is False and diag.saldo_cdp_total is not None:
        yield hallazgo(
            FI_07,
            Severidad.ALTA,
            f"El valor de la adición ({formatear_pesos(diag.valor_modificacion)}) excede el saldo "
            f"disponible del certificado de disponibilidad presupuestal "
            f"({formatear_pesos(diag.saldo_cdp_total)}).",
            "Tramitar un nuevo certificado de disponibilidad presupuestal antes de suscribir el otrosí.",
            (),
        )
    elif diag.saldos_por_fuente and diag.valor_modificacion > 0:
        insuficientes = [
            f"{s.dependencia} ({s.fuente}): {formatear_pesos(s.saldo_disponible)}"
            for s in diag.saldos_por_fuente
        ]
        yield hallazgo(
            FI_07,
            Severidad.INFORMATIVA,
            "Saldo disponible por fuente del CDP: " + "; ".join(insuficientes) + ".",
            "El registro presupuestal vigente ya incluye esta adición; verificar que corresponda al otrosí."
            if diag.adicion_ya_comprometida
            else "Verificar que el nuevo registro presupuestal afecte la dependencia con saldo suficiente.",
            (),
        )


FI_07 = DefinicionRegla(
    identificador="FI-07",
    perspectiva=Perspectiva.FINANCIERA,
    titulo="Tope del 50 % y disponibilidad presupuestal de la modificación",
    fundamento=(
        "Ley 80 de 1993, artículo 40, parágrafo, y Decreto 111 de 1996, artículo 71: las "
        "adiciones no pueden superar el cincuenta por ciento ni comprometerse sin CDP disponible."
    ),
    evaluador=fi_07_tope_y_respaldo_modificacion,
)


REGLAS_FINANCIERAS: tuple[DefinicionRegla, ...] = (
    FI_01,
    FI_02,
    FI_03,
    FI_04,
    FI_05,
    FI_06,
    FI_07,
)
