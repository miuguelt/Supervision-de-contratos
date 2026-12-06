"""Evaluación preventiva de riesgos sancionatorios para el supervisor.

Traduce los hallazgos del análisis y la cobertura documental en frentes de riesgo
disciplinario, fiscal, tributario y contractual, citando la norma colombiana aplicable y la
acción concreta para evitar sanciones. Es dominio puro, determinista y sin E/S.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.dominio.fuentes_documentales import EstadoFuente
from app.dominio.modelos import (
    Certeza,
    Expediente,
    Hallazgo,
    InformeSupervision,
    Severidad,
    TipoDocumento,
)

ORDEN_SEVERIDAD = {Severidad.ALTA: 0, Severidad.MEDIA: 1, Severidad.INFORMATIVA: 2}
ORDEN_NIVEL_RIESGO = {"critico": 0, "alto": 1, "preventivo": 2, "controlado": 3}


@dataclass(frozen=True)
class RiesgoSancion:
    """Frente preventivo de responsabilidad jurídica o fiscal del supervisor."""

    identificador: str
    frente: str
    nivel: str
    norma: str
    consecuencia_potencial: str
    diagnostico: str
    recomendacion_preventiva: str
    reglas_relacionadas: tuple[str, ...] = ()
    documentos_relacionados: tuple[str, ...] = ()
    requiere_verificacion_manual: bool = False


@dataclass(frozen=True)
class _DefinicionFrente:
    identificador: str
    frente: str
    norma: str
    consecuencia_potencial: str
    reglas: frozenset[str]
    tipos_documento: frozenset[TipoDocumento]
    recomendacion_base: str
    diagnostico_controlado: str
    recomendacion_controlada: str


_DEFINICIONES_FRENTES: tuple[_DefinicionFrente, ...] = (
    _DefinicionFrente(
        identificador="SAN-01",
        frente="Autorización de pagos sin requisitos legales ni tributarios",
        norma=(
            "Ley 828 de 2003, artículo 1; Ley 1474 de 2011, artículos 83 y 84; "
            "Estatuto Tributario, artículo 616-1; Ley 2097 de 2021 (REDAM)"
        ),
        consecuencia_potencial=(
            "Falta disciplinaria grave y responsabilidad fiscal o tributaria por autorizar "
            "desembolsos sin planilla PILA vigente, factura electrónica DIAN o antecedentes al día."
        ),
        reglas=frozenset({"LG-07", "LG-08", "LG-09", "LG-21", "FI-01", "FI-05"}),
        tipos_documento=frozenset(
            {
                TipoDocumento.FACTURA,
                TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
                TipoDocumento.ANTECEDENTES,
                TipoDocumento.CERTIFICACION_BANCARIA,
            }
        ),
        recomendacion_base=(
            "Antes de autorizar cualquier pago, exige factura electrónica DIAN validada, "
            "planilla PILA pagada del periodo y los cuatro antecedentes + REDAM vigentes."
        ),
        diagnostico_controlado=(
            "Los soportes tributarios, de seguridad social y antecedentes no registran bloqueos."
        ),
        recomendacion_controlada=(
            "Conserva en el Ítem 7 del SECOP II las consultas vigentes con fecha exacta en cada pago."
        ),
    ),
    _DefinicionFrente(
        identificador="SAN-02",
        frente="Compromisos y ejecución sin respaldo presupuestal o fuera de tope",
        norma=(
            "Decreto 111 de 1996, artículos 14 y 71; Ley 80 de 1993, artículo 40, parágrafo; "
            "Ley 819 de 2003, artículo 10"
        ),
        consecuencia_potencial=(
            "Responsabilidad fiscal y disciplinaria por hechos cumplidos sin registro presupuestal "
            "(RP), sobreejecución del valor contratado o adiciones superiores al 50 %."
        ),
        reglas=frozenset({"LG-05", "LG-16", "LG-19", "FI-02", "FI-04", "FI-07"}),
        tipos_documento=frozenset({TipoDocumento.CDP, TipoDocumento.REGISTRO_PRESUPUESTAL}),
        recomendacion_base=(
            "Verifica CDP y registro presupuestal del compromiso (RP) previos al inicio y no "
            "recibas bienes o facturas por encima del saldo ni del tope legal del 50 %."
        ),
        diagnostico_controlado=(
            "El respaldo presupuestal y los topes de valor contractual están dentro de límite."
        ),
        recomendacion_controlada=(
            "Controla el saldo ejecutado acumulado antes de recibir nuevas entregas o tramitar adiciones."
        ),
    ),
    _DefinicionFrente(
        identificador="SAN-03",
        frente="Ejecución o prórroga sin garantías aprobadas y vigentes",
        norma=(
            "Ley 80 de 1993, artículo 41; Ley 1150 de 2007, artículo 23; "
            "Decreto 1082 de 2015, artículos 2.2.1.2.3.1.1 y siguientes"
        ),
        consecuencia_potencial=(
            "Desprotección patrimonial de la entidad y responsabilidad disciplinaria por permitir "
            "ejecución o prorrogar plazos sin póliza suficiente ni aprobación electrónica en SECOP II."
        ),
        reglas=frozenset({"LG-06", "LG-15", "FI-06"}),
        tipos_documento=frozenset({TipoDocumento.POLIZA, TipoDocumento.APROBACION_GARANTIA}),
        recomendacion_base=(
            "Exige la carátula de póliza verificada en el portal de la aseguradora y registra su "
            "aprobación electrónica en el Ítem 2 del SECOP II antes de iniciar o prorrogar."
        ),
        diagnostico_controlado=(
            "Las garantías reportadas cubren los amparos, valores asegurados y vigencias exigidas."
        ),
        recomendacion_controlada=(
            "Ante cualquier prórroga o adición, exige y aprueba de inmediato el certificado modificatorio."
        ),
    ),
    _DefinicionFrente(
        identificador="SAN-04",
        frente="Seguimiento técnico y debido proceso sancionatorio contractual",
        norma=(
            "Ley 1474 de 2011, artículos 83, 84 y 86; Ley 1150 de 2007, artículo 17; "
            "Decreto 1072 de 2015, artículo 2.2.4.6.28"
        ),
        consecuencia_potencial=(
            "Pérdida de oportunidad para imponer multas o declarar incumplimiento y responsabilidad "
            "por omitir requerir al contratista o verificar cumplimiento técnico, SST y ambiental."
        ),
        reglas=frozenset(
            {
                "LG-18",
                "FI-03",
                "IN-01",
                "IN-02",
                "IN-03",
                "IN-04",
                "IN-05",
                "IN-06",
                "IN-07",
                "IN-08",
                "IN-09",
                "IN-10",
                "IN-11",
            }
        ),
        tipos_documento=frozenset(
            {
                TipoDocumento.ACTA_RECIBO,
                TipoDocumento.INFORME_CONTRATISTA,
                TipoDocumento.SOPORTE_SST_AMBIENTAL,
            }
        ),
        recomendacion_base=(
            "Documenta cada entrega con acta de recibo e informe del contratista; si hay atraso o "
            "falla técnica, requiere por escrito con plazo y remite informe al ordenador del gasto."
        ),
        diagnostico_controlado=(
            "No se evidencian retrasos, entregas fuera de plazo ni omisiones técnicas reportadas."
        ),
        recomendacion_controlada=(
            "Deja evidencia fotográfica y soporte de entrega en cada periodo para respaldar el recibo."
        ),
    ),
    _DefinicionFrente(
        identificador="SAN-05",
        frente="Certificación del informe sin verificación documental ni contraste de precios",
        norma=(
            "Ley 1474 de 2011, artículo 84; Ley 1437 de 2011, artículo 42; "
            "Decreto 1082 de 2015, artículo 2.2.1.1.1.6.1"
        ),
        consecuencia_potencial=(
            "Responsabilidad por certificar hechos no comprobados, firmar campos heredados de otro "
            "proceso o avalar precios sin contraste verificable."
        ),
        reglas=frozenset(
            {
                "LG-11",
                "LG-12",
                "LG-13",
                "LG-20",
                "LG-22",
                "PR-01",
                "PR-02",
                "PR-03",
                "PR-04",
                "PR-05",
                "PR-06",
                "PR-07",
                "PR-08",
                "PR-09",
                "PR-10",
                "PR-11",
                "PR-12",
            }
        ),
        tipos_documento=frozenset(
            {
                TipoDocumento.ESTUDIOS_PREVIOS,
                TipoDocumento.ESTUDIO_MERCADO,
                TipoDocumento.COTIZACION,
                TipoDocumento.CONTRATO,
            }
        ),
        recomendacion_base=(
            "Contrasta cada dato del borrador contra el documento fuente original y elimina o "
            "confirma toda casilla resaltada en amarillo o turquesa antes de firmar."
        ),
        diagnostico_controlado=(
            "La coherencia documental, clasificación de información y trazabilidad están verificadas."
        ),
        recomendacion_controlada=(
            "Revisa la trazabilidad de documento y página antes de descargar la versión final en Word."
        ),
    ),
    _DefinicionFrente(
        identificador="SAN-06",
        frente="Publicidad en el SECOP II, expediente completo y liquidación oportuna",
        norma=(
            "Decreto 1082 de 2015, artículo 2.2.1.1.1.7.1; Ley 1712 de 2014; "
            "Ley 80 de 1993, artículo 60; Ley 1150 de 2007, artículo 11"
        ),
        consecuencia_potencial=(
            "Observaciones de control interno y disciplinarias por publicación tardía (> 3 días), "
            "expediente incompleto o vencimiento de términos para liquidar y liberar saldos."
        ),
        reglas=frozenset({"LG-01", "LG-02", "LG-03", "LG-04", "LG-10", "LG-14", "LG-17"}),
        tipos_documento=frozenset(
            {
                TipoDocumento.ACTA_INICIO,
                TipoDocumento.ACTA_LIQUIDACION,
                TipoDocumento.DESIGNACION_SUPERVISOR,
                TipoDocumento.MODIFICACION_CONTRATO,
            }
        ),
        recomendacion_base=(
            "Publica en el SECOP II cada acta o informe dentro de los tres días siguientes a su "
            "expedición y gestiona la liquidación bilateral y liberación de saldos al cierre."
        ),
        diagnostico_controlado=(
            "Las condiciones de publicidad, expediente y términos de liquidación no muestran alertas."
        ),
        recomendacion_controlada=(
            "Verifica al cierre que todas las actuaciones queden publicadas en el expediente del SECOP II."
        ),
    ),
)


def _es_expediente_precontractual(
    hallazgos: tuple[Hallazgo, ...],
    expediente: Expediente | None,
) -> bool:
    if any(h.regla == "LG-13" for h in hallazgos):
        return True
    if expediente is None:
        return False
    presentes = expediente.tipos_presentes()
    sin_contrato = not expediente.numero_contrato.strip() and not (
        presentes & {TipoDocumento.CONTRATO, TipoDocumento.CARTA_ACEPTACION}
    )
    return sin_contrato and bool(expediente.documentos)


def evaluar_riesgos_sancion(
    hallazgos: tuple[Hallazgo, ...],
    estados: tuple[EstadoFuente, ...],
    expediente: Expediente | None = None,
    informe: InformeSupervision | None = None,
) -> tuple[RiesgoSancion, ...]:
    """Evalúa los seis frentes preventivos contra hallazgos y documentos del expediente."""
    _ = informe  # Reservado para consistencia de firma con evaluar_semaforo_juridico.
    es_precontractual = _es_expediente_precontractual(hallazgos, expediente)
    documentos_exp = expediente.documentos if expediente is not None else ()

    riesgos: list[RiesgoSancion] = []
    for definicion in _DEFINICIONES_FRENTES:
        relacionados = sorted(
            (h for h in hallazgos if h.regla in definicion.reglas),
            key=lambda h: ORDEN_SEVERIDAD[h.severidad],
        )
        faltantes_frente = [
            e
            for e in estados
            if not e.presente
            and e.fuente.tipo in definicion.tipos_documento
            and bool(e.campos_pendientes)
        ]
        docs_evidencia = [
            ev.origen.documento
            for h in relacionados
            for ev in h.evidencias
            if ev.origen.documento
        ]
        docs_cargados = [
            d.nombre for d in documentos_exp if d.tipo in definicion.tipos_documento
        ]
        documentos_relacionados = tuple(dict.fromkeys([*docs_evidencia, *docs_cargados]))
        reglas_relacionadas = tuple(dict.fromkeys(h.regla for h in relacionados))
        requiere_verificacion = any(
            h.certeza is Certeza.SIN_VERIFICAR for h in relacionados
        )

        altos = [h for h in relacionados if h.severidad is Severidad.ALTA]
        medios = [h for h in relacionados if h.severidad is Severidad.MEDIA]

        if altos:
            nivel = "critico"
            diagnostico = altos[0].descripcion
            recomendacion = altos[0].recomendacion
        elif medios:
            nivel = "alto"
            diagnostico = medios[0].descripcion
            recomendacion = medios[0].recomendacion
        elif faltantes_frente and not es_precontractual:
            nivel = "alto"
            nombres = ", ".join(e.fuente.nombre for e in faltantes_frente)
            diagnostico = f"Faltan soportes obligatorios en ejecución: {nombres}."
            recomendacion = definicion.recomendacion_base
        elif relacionados or faltantes_frente:
            nivel = "preventivo"
            if relacionados:
                diagnostico = relacionados[0].descripcion
                recomendacion = relacionados[0].recomendacion
            else:
                nombres = ", ".join(e.fuente.nombre for e in faltantes_frente)
                diagnostico = (
                    f"Documentos por incorporar al avanzar a ejecución: {nombres}."
                )
                recomendacion = definicion.recomendacion_base
        else:
            nivel = "controlado"
            diagnostico = definicion.diagnostico_controlado
            recomendacion = definicion.recomendacion_controlada

        riesgos.append(
            RiesgoSancion(
                identificador=definicion.identificador,
                frente=definicion.frente,
                nivel=nivel,
                norma=definicion.norma,
                consecuencia_potencial=definicion.consecuencia_potencial,
                diagnostico=diagnostico,
                recomendacion_preventiva=recomendacion,
                reglas_relacionadas=reglas_relacionadas,
                documentos_relacionados=documentos_relacionados,
                requiere_verificacion_manual=requiere_verificacion,
            )
        )

    riesgos.sort(key=lambda r: (ORDEN_NIVEL_RIESGO[r.nivel], r.identificador))
    return tuple(riesgos)


__all__ = ["RiesgoSancion", "evaluar_riesgos_sancion"]
