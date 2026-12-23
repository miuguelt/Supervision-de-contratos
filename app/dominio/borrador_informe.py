"""Generación determinista de borrador completo del informe de supervisión.

Es dominio puro: no lee archivos ni consulta servicios externos. Toma los datos reales del
expediente y redacta borradores claros en español de Colombia para las celdas aún sin
soporte, marcando cada pieza con su nivel de revisión visual:

* ``NINGUNO``: dato verificado directamente en el expediente o confirmado por el supervisor.
* ``POR_CONFIRMAR`` (amarillo): borrador sugerido para revisión y ajuste del supervisor.
* ``ELIMINAR_EJEMPLO`` (turquesa): texto heredado del formato ejemplo o cláusula excluida
  que conviene depurar o retirar según el objeto del contrato.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.dominio.clasificador_obligaciones import redactar_borrador_obligacion
from app.dominio.evidencias_obligaciones import _RE_NO_APLICA
from app.dominio.modelos import (
    Amparo,
    Campo,
    EstadoResaltado,
    Expediente,
    Garantia,
    InformeSupervision,
    Obligacion,
)
from app.dominio.normalizacion import (
    a_decimal,
    clave_rotulo,
    fecha_en_palabras,
    periodo_en_texto,
)

_RE_OBJETO_TECNICO_QUIMICO = re.compile(
    r"\b(?:MANTENIMIENTO|OBRA|QUIMIC\w*|VEHICULO\w*|AUTOMOTOR|MAQUINARIA|"
    r"TALLER|ASEO|LABORATORIO|FUMIGACION)\b"
)
_RE_SIGA_EJEMPLO_ELIMINABLE = re.compile(
    r"\b(?:SUSTANCIAS QUIMICAS|PARQUE AUTOMOTOR|MAQUINARIA)\b"
)


SIGA_NO_ESTIPULADO = (
    "N/A — no se estipularon entregables SIGA adicionales en este contrato."
)


def _completar_obligaciones(
    expediente: Expediente,
    obligaciones: tuple[Obligacion, ...],
    *,
    regenerar_borradores: bool = False,
) -> tuple[Obligacion, ...]:
    resultado: list[Obligacion] = []
    for obligacion in obligaciones:
        clave = clave_rotulo(obligacion.texto)
        if _RE_NO_APLICA.search(clave):
            continue
        if not obligacion.incluida:
            resultado.append(obligacion)
            continue
        ya_diligenciada = bool(obligacion.actividad.strip() or obligacion.evidencia.strip())
        if ya_diligenciada and (
            not regenerar_borradores or obligacion.resaltado is EstadoResaltado.NINGUNO
        ):
            resultado.append(obligacion)
            continue
        actividad, evidencia = redactar_borrador_obligacion(expediente, obligacion)
        resultado.append(
            replace(
                obligacion,
                actividad=actividad,
                evidencia=evidencia,
                resaltado=EstadoResaltado.POR_CONFIRMAR,
            )
        )
    return tuple(resultado)


def _borrador_observaciones(expediente: Expediente, informe: InformeSupervision) -> str:
    faltan_ejecucion = not (
        expediente.facturas
        or expediente.aportes_seguridad_social
        or expediente.soportes_ejecucion
        or informe.avance_financiero
        or informe.seguridad_social
    )
    if faltan_ejecucion:
        return (
            "Contrato en etapa de seguimiento; se encuentran pendientes por radicar y verificar "
            "los soportes de ejecución y pago del periodo (por confirmar)."
        )
    return (
        "El contratista ha dado cumplimiento a las obligaciones del periodo conforme a los "
        "soportes verificados, sujeto a confirmación final del supervisor (por confirmar)."
    )


def _completar_garantias(
    expediente: Expediente,
    garantias: tuple[Garantia, ...],
    valor_actual: Decimal | None = None,
) -> tuple[Garantia, ...]:
    base = (
        valor_actual
        if valor_actual is not None and valor_actual > 0
        else expediente.valor_adjudicado
    )
    if base is None or base <= 0 or not expediente.garantias_exigidas:
        return garantias
    porcentajes = {
        clave_rotulo(g.amparo): g.porcentaje
        for g in expediente.garantias_exigidas
        if g.porcentaje is not None and g.porcentaje > 0
    }
    if not porcentajes:
        return garantias

    actualizadas: list[Garantia] = []
    for garantia in garantias:
        amparos_nuevos: list[Amparo] = []
        for amparo in garantia.amparos:
            if amparo.valor is not None:
                amparos_nuevos.append(amparo)
                continue
            porcentaje = porcentajes.get(clave_rotulo(amparo.nombre))
            if porcentaje is None:
                amparos_nuevos.append(amparo)
                continue
            calculado = (base * porcentaje / Decimal("100")).quantize(Decimal("1"))
            amparos_nuevos.append(
                replace(
                    amparo,
                    valor=calculado,
                    resaltado_valor=EstadoResaltado.POR_CONFIRMAR,
                )
            )
        actualizadas.append(replace(garantia, amparos=tuple(amparos_nuevos)))
    return tuple(actualizadas)


def _resaltado_siga(
    expediente: Expediente, lineas_siga: tuple[str, ...]
) -> tuple[EstadoResaltado, ...]:
    contexto = clave_rotulo(f"{expediente.objeto} {expediente.tipo_contrato}")
    requiere_quimicos_o_taller = bool(_RE_OBJETO_TECNICO_QUIMICO.search(contexto))
    if requiere_quimicos_o_taller:
        return tuple(EstadoResaltado.NINGUNO for _ in lineas_siga)
    return tuple(
        EstadoResaltado.ELIMINAR_EJEMPLO
        if _RE_SIGA_EJEMPLO_ELIMINABLE.search(clave_rotulo(linea))
        else EstadoResaltado.NINGUNO
        for linea in lineas_siga
    )


def completar_borrador(
    expediente: Expediente,
    informe: InformeSupervision,
    fecha_corte: date,
    *,
    regenerar_borradores: bool = False,
) -> InformeSupervision:
    """Completa un informe en modo borrador guiado con doble resaltado visual.

    Nunca sobrescribe datos ya verificados o confirmados por el supervisor (``NINGUNO``);
    completa vacíos con borradores marcados ``POR_CONFIRMAR`` (amarillo) y, cuando
    ``regenerar_borradores=True``, actualiza también los borradores amarillos previos al
    algoritmo vigente. Señala con ``ELIMINAR_EJEMPLO`` (turquesa) los textos heredados del
    formato ejemplo o avisos SIGA por depurar.
    """
    periodo = informe.periodo_informe
    if not periodo.valor.strip() and expediente.fecha_inicio is not None:
        hasta = fecha_corte
        if (
            expediente.fecha_terminacion is not None
            and expediente.fecha_terminacion >= expediente.fecha_inicio
            and hasta > expediente.fecha_terminacion
        ):
            hasta = expediente.fecha_terminacion
        if hasta < expediente.fecha_inicio:
            hasta = expediente.fecha_inicio
        periodo = Campo(
            valor=periodo_en_texto(expediente.fecha_inicio, hasta),
            resaltado=EstadoResaltado.POR_CONFIRMAR,
        )

    observaciones = informe.observaciones
    resaltado_obs = informe.resaltado_observaciones
    if not observaciones.strip() or (
        regenerar_borradores and resaltado_obs is EstadoResaltado.POR_CONFIRMAR
    ):
        observaciones = _borrador_observaciones(expediente, informe)
        resaltado_obs = EstadoResaltado.POR_CONFIRMAR

    constancia = informe.constancia_firma
    resaltado_const = informe.resaltado_constancia
    if not constancia.strip():
        constancia = f"Para constancia se firma a los {fecha_en_palabras(fecha_corte)}."
        resaltado_const = EstadoResaltado.POR_CONFIRMAR

    obligaciones_siga = informe.obligaciones_siga
    if not obligaciones_siga or obligaciones_siga == (SIGA_NO_ESTIPULADO,):
        obligaciones_siga = (SIGA_NO_ESTIPULADO,)
        resaltado_siga = (EstadoResaltado.ELIMINAR_EJEMPLO,)
    else:
        resaltado_siga = _resaltado_siga(expediente, obligaciones_siga)

    return replace(
        informe,
        periodo_informe=periodo,
        garantias=_completar_garantias(
            expediente,
            informe.garantias,
            a_decimal(informe.valor_actual.valor),
        ),
        obligaciones=_completar_obligaciones(
            expediente, informe.obligaciones, regenerar_borradores=regenerar_borradores
        ),
        obligaciones_siga=obligaciones_siga,
        observaciones=observaciones,
        constancia_firma=constancia,
        borrador_activo=True,
        resaltado_siga=resaltado_siga,
        resaltado_observaciones=resaltado_obs,
        resaltado_constancia=resaltado_const,
    )
