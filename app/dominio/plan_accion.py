"""Plan de acción que se le presenta al supervisor al terminar un análisis.

Reúne en un solo lugar lo que el supervisor tiene que hacer: los documentos que le faltan y
dónde conseguirlos, y las recomendaciones de los hallazgos ordenadas por prioridad. Una
misma regla puede dispararse muchas veces (por ejemplo, una especificación abierta en ocho
ítems); en el plan se agrupa en una sola recomendación con el número de casos, porque lo que
el supervisor necesita es saber qué corregir, no leer ocho veces lo mismo.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from app.dominio.fuentes_documentales import EstadoFuente, faltantes
from app.dominio.guias_hallazgos import (
    RegistroGestionHallazgo,
    conteo_severidad_efectivo,
    esta_resuelto,
)
from app.dominio.modelos import (
    Certeza,
    EstadoTramiteModificacion,
    Expediente,
    Hallazgo,
    InformeSupervision,
    Severidad,
    TipoDocumento,
)
from app.dominio.prevencion_sanciones import RiesgoSancion, evaluar_riesgos_sancion

ORDEN_SEVERIDAD = {Severidad.ALTA: 0, Severidad.MEDIA: 1, Severidad.INFORMATIVA: 2}


@dataclass(frozen=True)
class Recomendacion:
    """Acción concreta derivada de uno o varios hallazgos de la misma regla."""

    regla: str
    severidad: Severidad
    titulo: str
    accion: str
    casos: int
    por_verificar: bool
    acciones_adicionales: tuple[str, ...] = ()
    casos_resueltos: int = 0


@dataclass(frozen=True)
class CriterioDecisionJuridica:
    """Veredicto jurídico por frente de decisión para orientar al supervisor."""

    identificador: str
    decision: str
    estado: str
    resumen: str
    accion: str
    reglas_relacionadas: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlanAccion:
    """Lo que falta y lo que hay que hacer, en el orden en que conviene hacerlo."""

    documentos_faltantes: tuple[EstadoFuente, ...]
    recomendaciones: tuple[Recomendacion, ...]
    semaforo_juridico: tuple[CriterioDecisionJuridica, ...] = ()
    riesgos_sancion: tuple[RiesgoSancion, ...] = ()
    urgentes_pendientes: int = 0
    hallazgos_resueltos: int = 0

    @property
    def listo_para_firmar(self) -> bool:
        """El informe puede firmarse cuando no faltan documentos ni hay hallazgos altos pendientes."""
        return not self.documentos_faltantes and self.urgentes_pendientes == 0


def recomendaciones(
    hallazgos: tuple[Hallazgo, ...],
    gestion: Mapping[str, RegistroGestionHallazgo] | None = None,
) -> tuple[Recomendacion, ...]:
    """Agrupa los hallazgos por regla y los ordena de más a menos urgente.

    Dentro de una regla manda la severidad más alta de sus casos pendientes (o de todos si
    ya se resolvieron), conservando también las demás recomendaciones distintas.
    """
    grupos: dict[str, list[Hallazgo]] = {}
    for item in hallazgos:
        if item.recomendacion.strip():
            grupos.setdefault(item.regla, []).append(item)

    resultado: list[Recomendacion] = []
    for regla, casos in grupos.items():
        pendientes = [h for h in casos if not esta_resuelto(h, gestion)]
        base_orden = pendientes if pendientes else casos
        ordenados = sorted(base_orden, key=lambda h: ORDEN_SEVERIDAD[h.severidad])
        principal = ordenados[0]
        distintas = list(dict.fromkeys(h.recomendacion.strip() for h in ordenados))
        adicionales = tuple(a for a in distintas[1:])
        resultado.append(
            Recomendacion(
                regla=regla,
                severidad=principal.severidad,
                titulo=principal.titulo,
                accion=principal.recomendacion,
                casos=len(casos),
                por_verificar=all(h.certeza is Certeza.SIN_VERIFICAR for h in base_orden),
                acciones_adicionales=adicionales,
                casos_resueltos=len(casos) - len(pendientes),
            )
        )
    resultado.sort(key=lambda r: (ORDEN_SEVERIDAD[r.severidad], -(r.casos - r.casos_resueltos), -r.casos, r.regla))
    return tuple(resultado)


def _criterio_desde_hallazgos(
    identificador: str,
    decision: str,
    hallazgos: tuple[Hallazgo, ...],
    reglas: frozenset[str],
    *,
    pendiente_si_aplica: tuple[bool, str, str] | None = None,
    texto_viable: tuple[str, str],
    gestion: Mapping[str, RegistroGestionHallazgo] | None = None,
) -> CriterioDecisionJuridica:
    relacionados = sorted(
        (h for h in hallazgos if h.regla in reglas),
        key=lambda h: ORDEN_SEVERIDAD[h.severidad],
    )
    reglas_usadas = tuple(dict.fromkeys(h.regla for h in relacionados))
    pendientes = [h for h in relacionados if not esta_resuelto(h, gestion)]
    altos = [h for h in pendientes if h.severidad is Severidad.ALTA]
    if altos:
        return CriterioDecisionJuridica(
            identificador=identificador,
            decision=decision,
            estado="bloqueado",
            resumen=altos[0].descripcion,
            accion=altos[0].recomendacion,
            reglas_relacionadas=reglas_usadas,
        )
    if pendiente_si_aplica is not None and pendiente_si_aplica[0]:
        return CriterioDecisionJuridica(
            identificador=identificador,
            decision=decision,
            estado="pendiente",
            resumen=pendiente_si_aplica[1],
            accion=pendiente_si_aplica[2],
            reglas_relacionadas=reglas_usadas,
        )
    medios = [
        h
        for h in pendientes
        if h.severidad is Severidad.MEDIA or h.certeza is Certeza.SIN_VERIFICAR
    ]
    if medios:
        return CriterioDecisionJuridica(
            identificador=identificador,
            decision=decision,
            estado="precaucion",
            resumen=medios[0].descripcion,
            accion=medios[0].recomendacion,
            reglas_relacionadas=reglas_usadas,
        )
    return CriterioDecisionJuridica(
        identificador=identificador,
        decision=decision,
        estado="viable",
        resumen=texto_viable[0],
        accion=texto_viable[1],
        reglas_relacionadas=reglas_usadas,
    )


def evaluar_semaforo_juridico(
    hallazgos: tuple[Hallazgo, ...],
    expediente: Expediente | None = None,
    informe: InformeSupervision | None = None,
    gestion: Mapping[str, RegistroGestionHallazgo] | None = None,
) -> tuple[CriterioDecisionJuridica, ...]:
    """Resume el criterio jurídico del expediente en cinco decisiones clave de supervisión."""
    reglas_activas = {h.regla for h in hallazgos}
    es_precontractual = "LG-13" in reglas_activas
    if expediente is not None:
        presentes = expediente.tipos_presentes()
        sin_contrato = not expediente.numero_contrato.strip() and not (
            presentes & {TipoDocumento.CONTRATO, TipoDocumento.CARTA_ACEPTACION}
        )
        es_precontractual = es_precontractual or (sin_contrato and bool(expediente.documentos))

    solicitud_previa_sin_pago = (
        informe is not None
        and informe.detalle_modificacion.activa
        and informe.detalle_modificacion.estado_tramite is EstadoTramiteModificacion.SOLICITUD_PREVIA
        and not informe.avance_financiero
    )
    modificacion_activa = informe is not None and informe.detalle_modificacion.activa

    criterio_ejecucion = _criterio_desde_hallazgos(
        "ejecucion",
        "Inicio y requisitos de ejecución",
        hallazgos,
        frozenset({"LG-05", "LG-06", "LG-12", "LG-16", "LG-19", "LG-21"}),
        pendiente_si_aplica=(
            es_precontractual,
            "Expediente en etapa precontractual o sin contrato perfeccionado cargado.",
            "Antes de iniciar ejecución, verificar firma en SECOP II, expedición de RP y aprobación de pólizas.",
        ),
        texto_viable=(
            "Respaldo presupuestal, fechas y requisitos habilitantes de ejecución sin bloqueos legales.",
            "Mantener vigilancia sobre plazos, pólizas y obligaciones del contrato.",
        ),
        gestion=gestion,
    )

    criterio_pago = _criterio_desde_hallazgos(
        "pago",
        "Autorización de pago",
        hallazgos,
        frozenset({"LG-07", "LG-08", "LG-09", "FI-01", "FI-02", "FI-05"}),
        pendiente_si_aplica=(
            es_precontractual or solicitud_previa_sin_pago,
            "El informe actual no corresponde a una autorización de desembolso.",
            "Cuando tramite pago, acreditar factura DIAN, planilla PILA vigente, recibo a satisfacción y 4 antecedentes + REDAM.",
        ),
        texto_viable=(
            "Soportes tributarios, antecedentes y avance financiero consistentes para trámite de pago.",
            "Confirmar recibo a satisfacción y publicar los soportes en el Ítem 7 del SECOP II.",
        ),
        gestion=gestion,
    )

    criterio_modificacion = _criterio_desde_hallazgos(
        "modificacion",
        "Modificación contractual",
        hallazgos,
        frozenset({"LG-14", "LG-15", "LG-19", "FI-04", "FI-06", "FI-07", "PR-12"}),
        pendiente_si_aplica=(
            not modificacion_activa,
            "No hay un trámite de modificación contractual activado en el informe.",
            "Si proyecta adición o prórroga, verifique el tope del 50 %, anualidad presupuestal, precios unitarios e idoneidad de pólizas.",
        ),
        texto_viable=(
            "La modificación proyectada cumple tope legal del 50 %, motivación y coherencia contractual.",
            "Tramitar el otrosí en SECOP II y exigir el certificado modificatorio de garantías.",
        ),
        gestion=gestion,
    )

    criterio_sancionatorio = _criterio_desde_hallazgos(
        "sancionatorio",
        "Presunto incumplimiento y artículo 86",
        hallazgos,
        frozenset({"LG-18", "FI-03"}),
        texto_viable=(
            "No se evidencian retrasos, entregas fuera de plazo ni contradicciones con multas.",
            "En caso de retardo futuro, requerir por escrito oportunamente antes de remitir al ordenador del gasto.",
        ),
        gestion=gestion,
    )

    criterio_liquidacion = _criterio_desde_hallazgos(
        "liquidacion",
        "Terminación y liquidación",
        hallazgos,
        frozenset({"LG-17", "LG-22"}),
        texto_viable=(
            "El plazo contractual y las condiciones de cierre archivístico no registran alertas vencidas.",
            "Al finalizar el plazo, suscribir acta de recibo final, liberar saldos del RP y tramitar liquidación.",
        ),
        gestion=gestion,
    )

    return (
        criterio_ejecucion,
        criterio_pago,
        criterio_modificacion,
        criterio_sancionatorio,
        criterio_liquidacion,
    )


def plan_de_accion(
    hallazgos: tuple[Hallazgo, ...],
    estados: tuple[EstadoFuente, ...],
    expediente: Expediente | None = None,
    informe: InformeSupervision | None = None,
    gestion: Mapping[str, RegistroGestionHallazgo] | None = None,
) -> PlanAccion:
    """Arma el plan a partir de los hallazgos, la cobertura, el semáforo y la prevención."""
    efectivos = conteo_severidad_efectivo(hallazgos, gestion)
    resueltos = sum(1 for item in hallazgos if esta_resuelto(item, gestion))
    return PlanAccion(
        documentos_faltantes=faltantes(estados),
        recomendaciones=recomendaciones(hallazgos, gestion),
        semaforo_juridico=evaluar_semaforo_juridico(hallazgos, expediente, informe, gestion),
        riesgos_sancion=evaluar_riesgos_sancion(hallazgos, estados, expediente, informe),
        urgentes_pendientes=efectivos[Severidad.ALTA.value],
        hallazgos_resueltos=resueltos,
    )
