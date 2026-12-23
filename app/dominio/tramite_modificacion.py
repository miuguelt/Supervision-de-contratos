"""Trámite de la modificación contractual: correo a Subdirección y pasos legales.

La Sección 7 deja escrita la justificación, pero la modificación no queda perfeccionada con
el informe: hay que pedirla por escrito, autorizarla, suscribir el otrosí, ajustar las
garantías y publicarlo en el SECOP II. Este módulo redacta esa parte del trámite —el correo
que el supervisor remite a la Subdirección del Centro y los pasos que le corresponden a cada
parte— a partir del tipo de modificación, de las cifras del diagnóstico y de lo que el
expediente ya acredita.

Es dominio puro: no lee archivos, no consulta la red y recibe la fecha de corte en lugar de
preguntarla al reloj. Un paso que el expediente no permite comprobar queda en «sin
verificar» y nunca se escribe como cumplido.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Sequence

from app.dominio.modelos import (
    AdvertenciaModificacion,
    DetalleJustificacionModificacion,
    EstadoTramiteModificacion,
    Expediente,
    InformeSupervision,
    Severidad,
    TipoModificacion,
)
from app.dominio.modificaciones import (
    CATALOGO_MODIFICACIONES,
    DiagnosticoModificacion,
    advertencias_sin_atender,
    analizar_viabilidad_modificacion,
)
from app.dominio.normalizacion import (
    a_fecha,
    formatear_fecha,
    formatear_pesos_oo,
    formatear_porcentaje,
    pesos_en_letras,
)

MARCA_PENDIENTE = "POR DILIGENCIAR"

DESTINATARIO_CORREO = "Subdirección del Centro de Gestión Agroempresarial del Oriente"
COPIAS_CORREO = (
    "Apoyo a la Supervisión del Centro",
    "Grupo de Apoyo Administrativo Mixto",
)
SALUDO_CORREO = "Respetado Subdirector:"
CIERRE_CORREO = "Cordialmente,"

ANEXOS_COMUNES = (
    "Informe de supervisión GCCON-F-031 con la Sección 7 diligenciada.",
    "Solicitud escrita y motivada del contratista.",
    "Anexo de análisis del expediente, con las advertencias y su estado.",
)

TIPOS_CON_ADICION = (TipoModificacion.ADICION_VALOR, TipoModificacion.ADICION_Y_PRORROGA)
TIPOS_CON_PRORROGA = (TipoModificacion.PRORROGA_PLAZO, TipoModificacion.ADICION_Y_PRORROGA)


class Responsable(str, Enum):
    """Quién ejecuta cada paso del trámite modificatorio."""

    CONTRATISTA = "contratista"
    SUPERVISOR = "supervisor"
    SUBDIRECCION = "subdireccion"


NOMBRE_RESPONSABLE: dict[Responsable, str] = {
    Responsable.CONTRATISTA: "Contratista",
    Responsable.SUPERVISOR: "Supervisor",
    Responsable.SUBDIRECCION: "Subdirección del Centro",
}


@dataclass(frozen=True)
class CorreoTramite:
    """Correo con el que el supervisor pide a la Subdirección autorizar la modificación."""

    destinatario: str
    copias: tuple[str, ...]
    asunto: str
    saludo: str
    parrafos: tuple[str, ...]
    anexos: tuple[str, ...]
    cierre: str
    firma: tuple[str, ...]
    texto_plano: str
    advertencia_previa: str = ""


@dataclass(frozen=True)
class PasoTramite:
    """Actuación concreta que una parte debe cumplir para que la modificación sea legal.

    ``cumplido`` distingue tres situaciones y la diferencia importa: ``True`` es un hecho que
    el expediente acredita, ``False`` es un requisito que hoy no se cumple y ``None`` es lo
    que la aplicación no puede comprobar y queda a cargo de quien supervisa.
    """

    orden: int
    responsable: Responsable
    accion: str
    fundamento: str
    oportunidad: str
    cumplido: bool | None = None


@dataclass(frozen=True)
class TramiteModificacion:
    """Lo que falta hacer para que la modificación quede perfeccionada, y a quién le toca."""

    correo: CorreoTramite
    pasos: tuple[PasoTramite, ...]
    advertencias_que_bloquean: tuple[str, ...] = ()

    def pasos_de(self, responsable: Responsable) -> tuple[PasoTramite, ...]:
        """Los pasos de una de las partes, en el orden del trámite."""
        return tuple(paso for paso in self.pasos if paso.responsable is responsable)

    @property
    def listo_para_remitir(self) -> bool:
        """El correo se puede remitir cuando ningún requisito comprobado está incumplido."""
        return not self.advertencias_que_bloquean and not any(
            paso.cumplido is False for paso in self.pasos
        )


# --------------------------------------------------------------------------------------
# Datos del contrato que encabezan el correo
# --------------------------------------------------------------------------------------


def _primero(*valores: str) -> str:
    """El primer valor con texto, o la marca de pendiente del formato."""
    for valor in valores:
        if valor.strip():
            return valor.strip()
    return MARCA_PENDIENTE


def _plazo_vigente(
    expediente: Expediente, informe: InformeSupervision, fecha_corte: date
) -> bool | None:
    """Si a la fecha de corte el plazo de ejecución sigue corriendo; ``None`` si no se sabe."""
    fin = a_fecha(informe.fecha_terminacion.valor) or expediente.fecha_terminacion
    if fin is None:
        return None
    return fecha_corte <= fin


def _plural(cantidad: int, singular: str, plural: str) -> str:
    return singular if cantidad == 1 else plural


# --------------------------------------------------------------------------------------
# Correo a la Subdirección
# --------------------------------------------------------------------------------------


def _parrafo_cifras(
    detalle: DetalleJustificacionModificacion, diagnostico: DiagnosticoModificacion
) -> str:
    """Las cifras y fechas de la modificación, escritas según su tipo."""
    tipo = detalle.tipo
    valor = diagnostico.valor_modificacion
    fuente = detalle.fuente_presupuestal.strip() or MARCA_PENDIENTE
    dias = detalle.dias_adicionales
    nueva_fecha = formatear_fecha(detalle.nueva_fecha_terminacion) or MARCA_PENDIENTE

    if tipo is TipoModificacion.ADICION_VALOR:
        return (
            f"La adición solicitada asciende a {pesos_en_letras(valor)} "
            f"({formatear_pesos_oo(valor)}), con cargo a {fuente}, y conserva los precios "
            f"unitarios adjudicados de {len(detalle.items)} "
            f"{_plural(len(detalle.items), 'ítem relacionado', 'ítems relacionados')} en la "
            "Sección 7 del informe."
        )
    if tipo is TipoModificacion.PRORROGA_PLAZO:
        return (
            f"La prórroga solicitada es de {dias} "
            f"{_plural(dias, 'día calendario', 'días calendario')}, con nueva fecha de "
            f"terminación proyectada para el {nueva_fecha}, y no incrementa el valor del "
            "contrato."
        )
    if tipo is TipoModificacion.ADICION_Y_PRORROGA:
        return (
            f"La modificación comprende una adición de {pesos_en_letras(valor)} "
            f"({formatear_pesos_oo(valor)}), con cargo a {fuente}, y una prórroga de {dias} "
            f"{_plural(dias, 'día calendario', 'días calendario')}, con nueva fecha de "
            f"terminación proyectada para el {nueva_fecha}."
        )
    if tipo is TipoModificacion.COMPENSACION_REDUCCION:
        if valor < 0:
            return (
                f"El ajuste de cantidades genera una reducción neta de "
                f"{pesos_en_letras(abs(valor))} ({formatear_pesos_oo(abs(valor))}), saldo que "
                "debe liberarse del registro presupuestal."
            )
        return (
            "La compensación de cantidades mantiene el equilibrio económico del contrato y no "
            "requiere recursos presupuestales adicionales ($0.oo)."
        )
    if tipo is TipoModificacion.SUSPENSION_REINICIO:
        desde = formatear_fecha(detalle.fecha_suspension) or MARCA_PENDIENTE
        hasta = formatear_fecha(detalle.fecha_reinicio)
        if not hasta:
            return (
                f"La suspensión empieza el {desde} y se extiende hasta que cese la causal, "
                "término que desplaza en la misma medida la fecha de terminación del contrato."
            )
        return (
            f"La suspensión va del {desde} al {hasta}, por {dias} "
            f"{_plural(dias, 'día', 'días')}, y desplaza en el mismo término la fecha de "
            "terminación del contrato."
        )
    return (
        f"La modificación cambia la condición «{detalle.clausula_anterior.strip() or MARCA_PENDIENTE}» "
        f"por «{detalle.clausula_nueva.strip() or MARCA_PENDIENTE}», sin alterar el objeto ni el "
        "valor del contrato."
    )


def _parrafo_verificacion(
    detalle: DetalleJustificacionModificacion, diagnostico: DiagnosticoModificacion
) -> str:
    """Lo que la revisión del expediente dice sobre el tope, el respaldo y los precios."""
    partes: list[str] = []
    if diagnostico.porcentaje_sobre_inicial is not None:
        partes.append(
            f"la adición acumulada equivale al "
            f"{formatear_porcentaje(diagnostico.porcentaje_sobre_inicial)} del valor inicial"
        )
    if diagnostico.cumple_tope_50:
        partes.append(
            "se mantiene dentro del tope del 50 % del parágrafo del artículo 40 de la "
            "Ley 80 de 1993"
        )
    else:
        partes.append(
            f"supera ese tope en {formatear_pesos_oo(diagnostico.exceso_tope_50)}, de modo que "
            "el otrosí no es viable por el valor completo"
        )
    if diagnostico.adicion_ya_comprometida:
        partes.append("el registro presupuestal vigente ya incluye el valor de la adición")
    elif diagnostico.cumple_cdp is True:
        partes.append(
            f"el certificado de disponibilidad presupuestal tiene un saldo de "
            f"{formatear_pesos_oo(diagnostico.saldo_cdp_total)}, suficiente para la modificación"
        )
    elif diagnostico.cumple_cdp is False:
        partes.append(
            "el saldo del certificado de disponibilidad presupuestal no alcanza para la "
            "modificación"
        )
    else:
        partes.append(
            "el saldo del certificado de disponibilidad presupuestal queda por verificar ante "
            "el Grupo de Apoyo Administrativo Mixto"
        )
    if diagnostico.diferencias_precio:
        total = len(diagnostico.diferencias_precio)
        partes.append(
            f"{total} {_plural(total, 'ítem presenta', 'ítems presentan')} un precio unitario "
            "distinto al adjudicado"
        )
    elif detalle.items:
        partes.append("los precios unitarios coinciden con los adjudicados")
    return f"La revisión del expediente arroja que {'; '.join(partes)}."


def redactar_correo_subdireccion(
    expediente: Expediente,
    informe: InformeSupervision,
    detalle: DetalleJustificacionModificacion,
    diagnostico: DiagnosticoModificacion,
    advertencias: Sequence[AdvertenciaModificacion] = (),
) -> CorreoTramite:
    """Redacta el correo con el que el supervisor pide autorizar la modificación."""
    definicion = CATALOGO_MODIFICACIONES[detalle.tipo]
    numero = _primero(informe.numero_contrato.valor, expediente.numero_contrato)
    contratista = _primero(informe.contratista.valor, expediente.adjudicatario)
    objeto = _primero(informe.objeto.valor, expediente.objeto)
    supervisor = _primero(expediente.supervisor)
    solicitante = detalle.area_solicitante.strip() or "el área requirente del Centro"

    asunto = (
        f"Solicitud de autorización de {definicion.asunto_correo} — contrato {numero} — "
        f"{contratista}"
    )

    parrafos: list[str] = [
        f"En mi condición de supervisor del contrato {numero}, suscrito con {contratista} y "
        f"cuyo objeto es «{objeto}», solicito a la Subdirección del Centro autorizar una "
        f"{definicion.nombre.lower()}."
    ]
    if detalle.necesidad_tecnica.strip():
        parrafos.append(
            f"La necesidad fue identificada por {solicitante}: "
            f"{detalle.necesidad_tecnica.strip()}"
        )
    else:
        parrafos.append(
            f"La necesidad fue identificada por {solicitante} y su justificación técnica quedó "
            "escrita en la Sección 7 del informe de supervisión."
        )
    parrafos.append(_parrafo_cifras(detalle, diagnostico))
    parrafos.append(_parrafo_verificacion(detalle, diagnostico))
    parrafos.append(
        f"El sustento normativo de la modificación es el siguiente: "
        f"{'; '.join(definicion.normas_base)}."
    )
    medias = advertencias_sin_atender(advertencias, Severidad.MEDIA)
    if medias:
        codigos = ", ".join(adv.codigo for adv in medias)
        parrafos.append(
            f"Queda constancia de {len(medias)} "
            f"{_plural(len(medias), 'advertencia de control vigente', 'advertencias de control vigentes')} "
            f"en la Sección 7 ({codigos}), que no impiden el trámite y se relacionan en el anexo "
            "de análisis."
        )
    parrafos.append(f"Por lo expuesto, solicito {definicion.peticion_correo}.")

    anexos = ANEXOS_COMUNES + definicion.anexos_exigidos
    firma = (
        supervisor,
        f"Supervisor del contrato {numero}",
        "Centro de Gestión Agroempresarial del Oriente — SENA",
    )

    altas = advertencias_sin_atender(advertencias)
    advertencia_previa = ""
    if altas:
        codigos = ", ".join(adv.codigo for adv in altas)
        advertencia_previa = (
            f"No remita este correo todavía: la Sección 7 tiene {len(altas)} "
            f"{_plural(len(altas), 'advertencia de severidad alta sin atender', 'advertencias de severidad alta sin atender')} "
            f"({codigos}). Corrija el dato que las origina o acéptelas con una constancia "
            "motivada; mientras sigan vigentes, el informe no autoriza el otrosí."
        )

    lineas = [
        f"Para: {DESTINATARIO_CORREO}",
        f"Copia: {', '.join(COPIAS_CORREO)}",
        f"Asunto: {asunto}",
        "",
        SALUDO_CORREO,
    ]
    for parrafo in parrafos:
        lineas.extend(["", parrafo])
    lineas.extend(["", "Anexos:"])
    lineas.extend(f"- {anexo}" for anexo in anexos)
    lineas.extend(["", CIERRE_CORREO, ""])
    lineas.extend(firma)

    return CorreoTramite(
        destinatario=DESTINATARIO_CORREO,
        copias=COPIAS_CORREO,
        asunto=asunto,
        saludo=SALUDO_CORREO,
        parrafos=tuple(parrafos),
        anexos=anexos,
        cierre=CIERRE_CORREO,
        firma=firma,
        texto_plano="\n".join(lineas),
        advertencia_previa=advertencia_previa,
    )


# --------------------------------------------------------------------------------------
# Pasos del trámite
# --------------------------------------------------------------------------------------

_Fila = tuple[Responsable, str, str, str, bool | None]


def _pasos_de_adicion(diagnostico: DiagnosticoModificacion) -> list[_Fila]:
    return [
        (
            Responsable.SUPERVISOR,
            "Comprobar que la adición acumulada del contrato no supere el cincuenta por ciento "
            "de su valor inicial.",
            "Ley 80 de 1993, artículo 40, parágrafo.",
            "Antes de remitir la solicitud a la Subdirección.",
            diagnostico.cumple_tope_50,
        ),
        (
            Responsable.SUBDIRECCION,
            "Expedir el certificado de disponibilidad presupuestal que respalde la adición, con "
            "cargo a la fuente indicada en la Sección 7.",
            "Decreto 111 de 1996, artículo 71.",
            "Antes de la suscripción del otrosí.",
            diagnostico.cumple_cdp,
        ),
        (
            Responsable.SUPERVISOR,
            "Verificar que los ítems adicionados conserven los precios unitarios de la oferta "
            "adjudicada.",
            "Ley 1150 de 2007, artículo 5.",
            "Al consolidar las solicitudes de las áreas.",
            not diagnostico.diferencias_precio,
        ),
        (
            Responsable.CONTRATISTA,
            "Aportar el certificado modificatorio de la garantía única que amplíe el valor "
            "asegurado en proporción a la adición.",
            "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1.",
            "Dentro de los días siguientes a la suscripción del otrosí.",
            None,
        ),
    ]


def _pasos_de_prorroga(
    detalle: DetalleJustificacionModificacion, plazo_vigente: bool | None
) -> list[_Fila]:
    return [
        (
            Responsable.CONTRATISTA,
            "Solicitar la prórroga antes del vencimiento del plazo de ejecución, acreditando la "
            "causa sobreviniente que la motiva.",
            "Ley 80 de 1993, artículos 24 y 40.",
            "Antes del vencimiento del plazo de ejecución.",
            plazo_vigente,
        ),
        (
            Responsable.SUPERVISOR,
            "Precisar los días adicionales y la nueva fecha de terminación en la Sección 7 del "
            "informe.",
            "Ley 1474 de 2011, artículos 83 y 84.",
            "Al preparar la solicitud de modificación.",
            detalle.dias_adicionales > 0 and detalle.nueva_fecha_terminacion is not None,
        ),
        (
            Responsable.CONTRATISTA,
            "Aportar el certificado modificatorio que amplíe la vigencia de todos los amparos "
            "hasta cubrir la nueva fecha de terminación.",
            "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1.",
            "Dentro de los días siguientes a la suscripción del otrosí.",
            None,
        ),
    ]


def _pasos_de_compensacion(diagnostico: DiagnosticoModificacion) -> list[_Fila]:
    return [
        (
            Responsable.SUPERVISOR,
            "Acreditar que los ítems compensados tienen especificación técnica igual o superior "
            "a la contratada y no generan sobrecosto.",
            "Ley 1150 de 2007, artículo 5.",
            "Antes de remitir la solicitud a la Subdirección.",
            not diagnostico.diferencias_precio,
        ),
        (
            Responsable.SUBDIRECCION,
            "Liberar del registro presupuestal el saldo que deje la reducción de cantidades.",
            "Decreto 111 de 1996, artículo 71.",
            "Una vez suscrito el otrosí.",
            None,
        ),
    ]


def _pasos_de_suspension(detalle: DetalleJustificacionModificacion) -> list[_Fila]:
    return [
        (
            Responsable.SUPERVISOR,
            "Suscribir con el contratista el acta de suspensión, con la causal objetiva no "
            "imputable a las partes y la fecha prevista de reanudación.",
            "Clausulado SENA GCCON-F-021, cláusula de Suspensión.",
            "El día en que cesa la ejecución.",
            detalle.fecha_suspension is not None,
        ),
        (
            Responsable.CONTRATISTA,
            "Informar a la aseguradora la suspensión para que ajuste la vigencia de los amparos "
            "al término suspendido.",
            "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1.",
            "Dentro de los días siguientes al acta de suspensión.",
            None,
        ),
        (
            Responsable.SUPERVISOR,
            "Suscribir el acta de reinicio y desplazar la fecha de terminación por el término "
            "efectivamente suspendido.",
            "Ley 1474 de 2011, artículo 83.",
            "El día en que se reanuda la ejecución.",
            detalle.fecha_reinicio is not None,
        ),
    ]


def _pasos_administrativos(detalle: DetalleJustificacionModificacion) -> list[_Fila]:
    filas: list[_Fila] = [
        (
            Responsable.SUPERVISOR,
            "Contrastar en la Sección 7 la condición vigente frente a la nueva condición "
            "propuesta y motivar el cambio.",
            "Ley 1437 de 2011, artículo 42.",
            "Al preparar la solicitud de modificación.",
            bool(detalle.clausula_anterior.strip() and detalle.clausula_nueva.strip()),
        )
    ]
    if detalle.cesionario_nombre.strip() or detalle.cesionario_documento.strip():
        filas.append(
            (
                Responsable.SUBDIRECCION,
                "Autorizar por escrito y de manera previa la cesión del contrato, una vez "
                "verificada la idoneidad del cesionario y la ausencia de inhabilidades e "
                "incompatibilidades.",
                "Ley 80 de 1993, artículo 41, inciso 3.",
                "Antes de que el cesionario asuma la ejecución.",
                bool(
                    detalle.cesionario_nombre.strip() and detalle.cesionario_documento.strip()
                ),
            )
        )
    return filas


def pasos_del_tramite(
    expediente: Expediente,
    informe: InformeSupervision,
    detalle: DetalleJustificacionModificacion,
    diagnostico: DiagnosticoModificacion,
    fecha_corte: date,
) -> tuple[PasoTramite, ...]:
    """Las actuaciones de cada parte, en el orden en que la ley exige cumplirlas."""
    tipo = detalle.tipo
    formalizada = detalle.estado_tramite is EstadoTramiteModificacion.FORMALIZADA
    plazo_vigente = _plazo_vigente(expediente, informe, fecha_corte)

    filas: list[_Fila] = [
        (
            Responsable.CONTRATISTA,
            "Radicar ante el supervisor la solicitud escrita y motivada de la modificación, con "
            "los soportes que acrediten la causa invocada.",
            "Ley 80 de 1993, artículo 40: la modificación es un acuerdo de las partes y consta "
            "por escrito.",
            "Antes del vencimiento del plazo de ejecución.",
            detalle.acuerdo_contratista,
        ),
        (
            Responsable.SUPERVISOR,
            "Verificar que la modificación no altere el objeto del contrato y dejar su "
            "justificación técnica en la Sección 7 del informe GCCON-F-031.",
            "Ley 1474 de 2011, artículos 83 y 84.",
            "Antes de remitir la solicitud a la Subdirección.",
            detalle.no_altera_objeto and bool(detalle.necesidad_tecnica.strip()),
        ),
    ]

    if tipo in TIPOS_CON_ADICION:
        filas.extend(_pasos_de_adicion(diagnostico))
    if tipo in TIPOS_CON_PRORROGA:
        filas.extend(_pasos_de_prorroga(detalle, plazo_vigente))
    if tipo is TipoModificacion.COMPENSACION_REDUCCION:
        filas.extend(_pasos_de_compensacion(diagnostico))
    if tipo is TipoModificacion.SUSPENSION_REINICIO:
        filas.extend(_pasos_de_suspension(detalle))
    if tipo is TipoModificacion.MODIFICACION_ADMINISTRATIVA:
        filas.extend(_pasos_administrativos(detalle))

    filas.extend(
        [
            (
                Responsable.SUPERVISOR,
                "Remitir a la Subdirección del Centro el correo de solicitud con el informe de "
                "supervisión y los anexos relacionados.",
                "Ley 1437 de 2011, artículo 42.",
                "Una vez atendidas las advertencias de la Sección 7.",
                None,
            ),
            (
                Responsable.SUBDIRECCION,
                "Autorizar la modificación como ordenador del gasto y ordenar la elaboración "
                "del otrosí.",
                "Decreto 249 de 2004, artículo 27, y Ley 80 de 1993, artículo 40.",
                "Antes del vencimiento del plazo de ejecución.",
                True if formalizada else None,
            ),
            (
                Responsable.CONTRATISTA,
                "Suscribir el otrosí con la entidad antes de que venza el plazo de ejecución del "
                "contrato.",
                "Ley 80 de 1993, artículo 40.",
                "Antes del vencimiento del plazo de ejecución.",
                True if formalizada else None,
            ),
            (
                Responsable.SUPERVISOR,
                "Aprobar el certificado modificatorio de las garantías antes de reanudar o "
                "continuar la ejecución.",
                "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1.",
                "Antes de autorizar pagos con cargo a la modificación.",
                None,
            ),
            (
                Responsable.SUPERVISOR,
                "Publicar el otrosí y sus soportes en el SECOP II dentro de los tres días "
                "hábiles siguientes a su expedición.",
                "Decreto 1082 de 2015, artículo 2.2.1.1.1.7.1.",
                "Dentro de los tres días hábiles siguientes al otrosí.",
                None,
            ),
            (
                Responsable.SUPERVISOR,
                "Archivar en el expediente contractual el otrosí, el certificado modificatorio "
                "de garantías y la constancia de publicación.",
                "Ley 594 de 2000, artículo 11.",
                "Al cierre del trámite modificatorio.",
                None,
            ),
        ]
    )

    return tuple(
        PasoTramite(
            orden=indice,
            responsable=responsable,
            accion=accion,
            fundamento=fundamento,
            oportunidad=oportunidad,
            cumplido=cumplido,
        )
        for indice, (responsable, accion, fundamento, oportunidad, cumplido) in enumerate(
            filas, start=1
        )
    )


def preparar_tramite(
    expediente: Expediente,
    informe: InformeSupervision,
    detalle: DetalleJustificacionModificacion,
    fecha_corte: date,
    diagnostico: DiagnosticoModificacion | None = None,
    advertencias: Sequence[AdvertenciaModificacion] = (),
) -> TramiteModificacion | None:
    """Arma el correo y los pasos del trámite; ``None`` si no hay modificación activa."""
    if not detalle.activa or detalle.tipo is TipoModificacion.NINGUNA:
        return None
    diag = diagnostico or analizar_viabilidad_modificacion(expediente, informe, detalle)
    return TramiteModificacion(
        correo=redactar_correo_subdireccion(
            expediente, informe, detalle, diag, advertencias
        ),
        pasos=pasos_del_tramite(expediente, informe, detalle, diag, fecha_corte),
        advertencias_que_bloquean=tuple(
            adv.codigo for adv in advertencias_sin_atender(advertencias)
        ),
    )
