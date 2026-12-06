"""Reglas de análisis legal del expediente contractual.

Cada regla cita el fundamento normativo colombiano que la sustenta. Las reglas que
requieren consultar registros oficiales con credenciales no afirman un resultado: entregan
la lista de verificación y marcan el hallazgo como no verificado.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from app.dominio.modelos import (
    Certeza,
    Clasificacion,
    EstadoTramiteModificacion,
    GrupoObligacion,
    Hallazgo,
    ModalidadSeleccion,
    Perspectiva,
    Severidad,
    TipoDocumento,
    TipoModificacion,
)
from app.dominio.normalizacion import (
    a_decimal,
    a_fecha,
    clave_rotulo,
    formatear_fecha,
    formatear_pesos,
    nit_coherente,
    solo_digitos,
)
from app.dominio.reglas.base import (
    ContextoAnalisis,
    DefinicionRegla,
    evidencia_de,
    hallazgo,
    informe_sin_diligenciar,
)
from app.dominio.modelos import Origen
from app.dominio.financiero import deduplicar_registros_presupuestales

LEY_1474 = (
    "Ley 1474 de 2011, artículos 83 y 84: la entidad debe vigilar la ejecución contractual y "
    "el supervisor responde por el seguimiento técnico, administrativo, financiero y jurídico."
)
DECRETO_1082_MINIMA = (
    "Decreto 1082 de 2015, artículos 2.2.1.2.1.5.1 y 2.2.1.2.1.5.2: reglas del procedimiento "
    "de mínima cuantía, incluida la publicación de la invitación y su término."
)
DECRETO_1082_PUBLICIDAD = (
    "Decreto 1082 de 2015, artículo 2.2.1.1.1.7.1, y Ley 1712 de 2014: la entidad debe "
    "publicar en el SECOP los documentos del proceso dentro de los tres días siguientes a su "
    "expedición."
)
LEY_1150_94 = (
    "Ley 1150 de 2007, artículo 94, adicionado por la Ley 1474 de 2011: la mínima cuantía "
    "aplica cuando el valor del proceso no supera el diez por ciento de la menor cuantía de "
    "la entidad."
)

DOCUMENTOS_EXIGIDOS: dict[ModalidadSeleccion, tuple[TipoDocumento, ...]] = {
    ModalidadSeleccion.MINIMA_CUANTIA: (
        TipoDocumento.SOLICITUD_CONTRATACION,
        TipoDocumento.ESTUDIOS_PREVIOS,
        TipoDocumento.ESTUDIO_MERCADO,
        TipoDocumento.ANALISIS_SECTOR,
        TipoDocumento.MATRIZ_RIESGOS,
        TipoDocumento.INVITACION_PUBLICA,
        TipoDocumento.CERTIFICADO_PAA,
        TipoDocumento.CDP,
        TipoDocumento.INFORME_EVALUACION,
        TipoDocumento.COMITE_ESTRUCTURADOR,
    ),
    ModalidadSeleccion.CONTRATACION_DIRECTA: (
        TipoDocumento.ESTUDIOS_PREVIOS,
        TipoDocumento.ANALISIS_SECTOR,
        TipoDocumento.MATRIZ_RIESGOS,
        TipoDocumento.CDP,
        TipoDocumento.CERTIFICADO_PAA,
    ),
    ModalidadSeleccion.SELECCION_ABREVIADA: (
        TipoDocumento.ESTUDIOS_PREVIOS,
        TipoDocumento.ESTUDIO_MERCADO,
        TipoDocumento.ANALISIS_SECTOR,
        TipoDocumento.MATRIZ_RIESGOS,
        TipoDocumento.CDP,
        TipoDocumento.CERTIFICADO_PAA,
        TipoDocumento.INFORME_EVALUACION,
    ),
    ModalidadSeleccion.LICITACION_PUBLICA: (
        TipoDocumento.ESTUDIOS_PREVIOS,
        TipoDocumento.ESTUDIO_MERCADO,
        TipoDocumento.ANALISIS_SECTOR,
        TipoDocumento.MATRIZ_RIESGOS,
        TipoDocumento.CDP,
        TipoDocumento.CERTIFICADO_PAA,
        TipoDocumento.INFORME_EVALUACION,
    ),
    ModalidadSeleccion.CONCURSO_MERITOS: (
        TipoDocumento.ESTUDIOS_PREVIOS,
        TipoDocumento.ANALISIS_SECTOR,
        TipoDocumento.MATRIZ_RIESGOS,
        TipoDocumento.CDP,
        TipoDocumento.CERTIFICADO_PAA,
        TipoDocumento.INFORME_EVALUACION,
    ),
    ModalidadSeleccion.REGIMEN_ESPECIAL: (
        TipoDocumento.ESTUDIOS_PREVIOS,
        TipoDocumento.ANALISIS_SECTOR,
        TipoDocumento.MATRIZ_RIESGOS,
        TipoDocumento.CDP,
    ),
}

DOCUMENTOS_EXIGIDOS_GENERAL: tuple[TipoDocumento, ...] = (
    TipoDocumento.ESTUDIOS_PREVIOS,
    TipoDocumento.ANALISIS_SECTOR,
    TipoDocumento.MATRIZ_RIESGOS,
    TipoDocumento.CDP,
    TipoDocumento.CERTIFICADO_PAA,
)

NOMBRES_DOCUMENTO = {
    TipoDocumento.SOLICITUD_CONTRATACION: "solicitud de contratación",
    TipoDocumento.ESTUDIOS_PREVIOS: "estudios previos",
    TipoDocumento.ESTUDIO_MERCADO: "estudio de mercado",
    TipoDocumento.ANALISIS_SECTOR: "análisis del sector",
    TipoDocumento.MATRIZ_RIESGOS: "matriz de riesgos",
    TipoDocumento.INVITACION_PUBLICA: "invitación pública",
    TipoDocumento.CERTIFICADO_PAA: "certificado de inclusión en el plan anual de adquisiciones",
    TipoDocumento.CDP: "certificado de disponibilidad presupuestal",
    TipoDocumento.INFORME_EVALUACION: "informe de evaluación",
    TipoDocumento.COMITE_ESTRUCTURADOR: "designación del comité estructurador",
    TipoDocumento.CERTIFICADO_INEXISTENCIA: "certificado de inexistencia de personal",
    TipoDocumento.COMITE_EVALUADOR: "designación del comité evaluador",
    TipoDocumento.CARTA_ACEPTACION: "carta de aceptación de la oferta",
    TipoDocumento.REGISTRO_PRESUPUESTAL: "registro presupuestal del compromiso",
    TipoDocumento.CERTIFICADO_REPOSITORIO: "certificado del repositorio de datos",
    TipoDocumento.DESIGNACION_SUPERVISOR: "designación del supervisor del contrato",
    TipoDocumento.ACTA_LIQUIDACION: "acta o acto de liquidación del contrato",
}

# Año de expedición real de las normas que más se citan en los expedientes del Centro.
ANIO_NORMA: dict[int, int] = {
    80: 1993,
    527: 1999,
    594: 2000,
    789: 2002,
    828: 2003,
    996: 2005,
    1150: 2007,
    1437: 2011,
    1474: 2011,
    1562: 2012,
    1581: 2012,
    1712: 2014,
    1819: 2016,
    1882: 2018,
    1918: 2018,
    1952: 2019,
    2022: 2020,
    2046: 2020,
    2069: 2020,
    2097: 2021,
    2160: 2021,
    2195: 2022,
}

_RE_PROCESO = re.compile(r"\b(?:MC|SA|LP|CM|CD|SASI)[-\s]?[A-Z]{2,4}[-\s]?[A-Z]{2,5}[-\s]?\d{2,4}[-\s]?\d{4}\b")
_RE_LEY = re.compile(r"\bLey\s+(\d{2,4})\s+(?:de|del)\s+(\d{4})\b", re.IGNORECASE)


def _sumar_meses(fecha: date, meses: int) -> date:
    """Suma meses calendario ajustando al último día hábil del mes destino."""
    indice_mes = fecha.month - 1 + meses
    anio = fecha.year + indice_mes // 12
    mes = (indice_mes % 12) + 1
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    return date(anio, mes, min(fecha.day, ultimo_dia))


# --------------------------------------------------------------------------------------
# LG-01
# --------------------------------------------------------------------------------------


def lg_01_modalidad_contra_cuantia(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica que la modalidad elegida corresponda al valor del proceso."""
    expediente = contexto.expediente
    if expediente.modalidad is not ModalidadSeleccion.MINIMA_CUANTIA:
        return
    if expediente.presupuesto_oficial is None:
        return
    menor_cuantia = contexto.umbrales.menor_cuantia_entidad
    if menor_cuantia is None:
        yield hallazgo(
            LG_01,
            Severidad.INFORMATIVA,
            "El proceso se adelantó por mínima cuantía con un presupuesto de "
            f"{formatear_pesos(expediente.presupuesto_oficial)}. No está configurada la menor "
            "cuantía de la entidad para la vigencia, así que el tope del diez por ciento no se "
            "pudo comprobar.",
            "Registrar la menor cuantía del SENA para la vigencia en la configuración, para que "
            "la verificación quede automática.",
            (),
            Certeza.SIN_VERIFICAR,
        )
        return
    tope = menor_cuantia / Decimal(10)
    if expediente.presupuesto_oficial > tope:
        yield hallazgo(
            LG_01,
            Severidad.ALTA,
            f"El presupuesto del proceso ({formatear_pesos(expediente.presupuesto_oficial)}) "
            f"supera el diez por ciento de la menor cuantía de la entidad "
            f"({formatear_pesos(tope)}), por lo que la mínima cuantía no es la modalidad "
            "procedente.",
            "Rehacer el proceso por la modalidad que corresponda al valor.",
            (),
        )


LG_01 = DefinicionRegla(
    identificador="LG-01",
    perspectiva=Perspectiva.LEGAL,
    titulo="Modalidad de selección frente a la cuantía",
    fundamento=LEY_1150_94,
    evaluador=lg_01_modalidad_contra_cuantia,
)


# --------------------------------------------------------------------------------------
# LG-02
# --------------------------------------------------------------------------------------


def lg_02_documentos_del_expediente(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa que el expediente traiga los documentos exigidos por la modalidad."""
    expediente = contexto.expediente
    if not expediente.documentos:
        return
    exigidos = DOCUMENTOS_EXIGIDOS.get(expediente.modalidad, DOCUMENTOS_EXIGIDOS_GENERAL)
    presentes = expediente.tipos_presentes()
    faltantes = [t for t in exigidos if t not in presentes]
    if faltantes:
        nombres = ", ".join(NOMBRES_DOCUMENTO.get(t, t.value) for t in faltantes)
        yield hallazgo(
            LG_02,
            Severidad.ALTA,
            f"Al expediente le faltan documentos exigidos para esta modalidad: {nombres}.",
            "Incorporar los documentos faltantes al expediente y publicarlos en el SECOP II "
            "antes de continuar.",
            (),
        )
    en_ejecucion = bool(expediente.numero_contrato.strip()) or bool(
        presentes & {TipoDocumento.CONTRATO, TipoDocumento.CARTA_ACEPTACION}
    )
    if (
        en_ejecucion
        and TipoDocumento.DESIGNACION_SUPERVISOR not in presentes
        and not expediente.supervisor.strip()
    ):
        yield hallazgo(
            LG_02,
            Severidad.INFORMATIVA,
            "No se identificó el formato de designación de supervisión (GCCON-F-032) ni "
            "el supervisor designado en el contrato.",
            "Incorporar el memorando o formato GCCON-F-032 de designación del supervisor "
            "expedido por el ordenador del gasto.",
            (),
            Certeza.SIN_VERIFICAR,
        )
    if TipoDocumento.DESCONOCIDO in presentes:
        sin_clasificar = [d.nombre for d in expediente.documentos if d.tipo is TipoDocumento.DESCONOCIDO]
        yield hallazgo(
            LG_02,
            Severidad.INFORMATIVA,
            f"{len(sin_clasificar)} documentos no se pudieron clasificar automáticamente: "
            f"{', '.join(sin_clasificar[:5])}"
            + (" y otros." if len(sin_clasificar) > 5 else "."),
            "Asignar el tipo a mano en la interfaz para que la lista de chequeo quede completa.",
            (),
            Certeza.SIN_VERIFICAR,
        )


LG_02 = DefinicionRegla(
    identificador="LG-02",
    perspectiva=Perspectiva.LEGAL,
    titulo="Integridad documental del expediente",
    fundamento=DECRETO_1082_MINIMA,
    evaluador=lg_02_documentos_del_expediente,
)


# --------------------------------------------------------------------------------------
# LG-03
# --------------------------------------------------------------------------------------


def lg_03_pluralidad_de_oferentes(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Advierte cuando el proceso se decidió con un solo oferente."""
    expediente = contexto.expediente
    proponentes = expediente.proponentes
    if expediente.ofertas_recibidas > max(len(proponentes), 1) and proponentes:
        yield hallazgo(
            LG_03,
            Severidad.ALTA,
            f"El SECOP II registra {expediente.ofertas_recibidas} ofertas recibidas, pero el "
            f"informe consolidado solo evalúa {len(proponentes)}. Las ofertas que no aparecen "
            "evaluadas quedan sin respuesta de la entidad.",
            "Verificar en el SECOP II el estado de cada oferta recibida y dejar en el "
            "expediente la evaluación o el rechazo motivado de todas.",
            (),
        )
    if not proponentes:
        return
    if len(proponentes) == 1 and expediente.modalidad is not ModalidadSeleccion.CONTRATACION_DIRECTA:
        yield hallazgo(
            LG_03,
            Severidad.MEDIA,
            f"El proceso se evaluó con un único proponente ({proponentes[0].nombre}). No hay "
            "nulidad por ello, pero la ausencia de pluralidad debilita la comparación de "
            "ofertas y suele ser objeto de observación por los organismos de control.",
            "Documentar en el expediente las gestiones de divulgación del proceso y revisar si "
            "los requisitos habilitantes restringieron la participación.",
            (),
        )
    rechazados = [p for p in proponentes if clave_rotulo(p.resultado).startswith("RECHAZ")]
    if rechazados and len(rechazados) == len(proponentes):
        yield hallazgo(
            LG_03,
            Severidad.ALTA,
            "Todos los proponentes quedaron rechazados; el proceso no tiene oferta habilitada.",
            "Declarar desierto el proceso y revisar los requisitos habilitantes antes de "
            "publicarlo de nuevo.",
            (),
        )


LG_03 = DefinicionRegla(
    identificador="LG-03",
    perspectiva=Perspectiva.LEGAL,
    titulo="Pluralidad de oferentes",
    fundamento=(
        "Ley 80 de 1993, artículo 24, y Ley 1150 de 2007, artículo 5: los principios de "
        "transparencia y selección objetiva suponen concurrencia de oferentes."
    ),
    evaluador=lg_03_pluralidad_de_oferentes,
)


# --------------------------------------------------------------------------------------
# LG-04
# --------------------------------------------------------------------------------------


def lg_04_cronograma(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Comprueba que el cronograma del proceso avance en orden."""
    hitos = tuple(h for h in contexto.expediente.cronograma if h.fecha is not None)
    if len(hitos) < 2:
        return
    desordenados: list[str] = []
    for anterior, siguiente in zip(hitos, hitos[1:]):
        if siguiente.fecha < anterior.fecha:
            desordenados.append(
                f"«{siguiente.nombre}» ({formatear_fecha(siguiente.fecha)}) antes de "
                f"«{anterior.nombre}» ({formatear_fecha(anterior.fecha)})"
            )
    if desordenados:
        yield hallazgo(
            LG_04,
            Severidad.MEDIA,
            "El cronograma publicado tiene hitos fuera de orden: " + "; ".join(desordenados) + ".",
            "Corregir el cronograma en el SECOP II mediante adenda y dejar constancia del "
            "ajuste.",
            (),
        )


LG_04 = DefinicionRegla(
    identificador="LG-04",
    perspectiva=Perspectiva.LEGAL,
    titulo="Orden del cronograma del proceso",
    fundamento=DECRETO_1082_MINIMA,
    evaluador=lg_04_cronograma,
)


# --------------------------------------------------------------------------------------
# LG-05
# --------------------------------------------------------------------------------------


def lg_05_disponibilidad_presupuestal(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica que el certificado de disponibilidad presupuestal respalde el proceso."""
    expediente = contexto.expediente
    cdp = expediente.cdp
    if cdp is None:
        if expediente.documentos:
            yield hallazgo(
                LG_05,
                Severidad.ALTA,
                "No se identificó certificado de disponibilidad presupuestal en el expediente.",
                "Incorporar el certificado antes de comprometer recursos.",
                (),
            )
        return

    respaldo = cdp.saldo or cdp.valor_total or cdp.valor_a_utilizar
    if respaldo is None:
        yield hallazgo(
            LG_05,
            Severidad.MEDIA,
            f"El certificado de disponibilidad presupuestal {cdp.numero} no muestra un valor "
            "legible.",
            "Verificar el valor del certificado contra el SIIF y registrarlo en el expediente.",
            (),
            Certeza.SIN_VERIFICAR,
        )
        return

    for etiqueta, monto in (
        ("presupuesto oficial", expediente.presupuesto_oficial),
        ("valor adjudicado", expediente.valor_adjudicado),
    ):
        if monto is not None and monto > respaldo:
            yield hallazgo(
                LG_05,
                Severidad.ALTA,
                f"El {etiqueta} ({formatear_pesos(monto)}) supera el respaldo del certificado de "
                f"disponibilidad presupuestal {cdp.numero} ({formatear_pesos(respaldo)}).",
                "Tramitar el certificado adicional o ajustar el valor antes de celebrar el "
                "contrato.",
                (),
            )

    if not cdp.rubro:
        yield hallazgo(
            LG_05,
            Severidad.INFORMATIVA,
            f"El certificado de disponibilidad presupuestal {cdp.numero} no trae rubro legible "
            "en el documento cargado.",
            "Registrar el rubro presupuestal para la trazabilidad del gasto.",
            (),
            Certeza.SIN_VERIFICAR,
        )


LG_05 = DefinicionRegla(
    identificador="LG-05",
    perspectiva=Perspectiva.LEGAL,
    titulo="Respaldo presupuestal del proceso",
    fundamento=(
        "Decreto 111 de 1996, artículo 71: no se pueden contraer obligaciones sobre "
        "apropiaciones inexistentes o en exceso del saldo disponible."
    ),
    evaluador=lg_05_disponibilidad_presupuestal,
)


# --------------------------------------------------------------------------------------
# LG-06
# --------------------------------------------------------------------------------------


def _buscar_amparo_reportado(
    nombre_exigido: str, amparos_reportados: dict[str, object]
):
    clave = clave_rotulo(nombre_exigido)
    if clave in amparos_reportados:
        return amparos_reportados[clave]
    palabras_exigido = {p for p in clave.split() if len(p) > 3}
    for clave_rep, amparo in amparos_reportados.items():
        if clave_rep.startswith(clave) or clave.startswith(clave_rep):
            return amparo
        palabras_rep = {p for p in clave_rep.split() if len(p) > 3}
        if palabras_exigido and palabras_rep and (
            palabras_rep <= palabras_exigido or palabras_exigido <= palabras_rep
        ):
            return amparo
    return None


def lg_06_garantias(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Contrasta las garantías exigidas con las pólizas reportadas en el informe."""
    expediente = contexto.expediente
    informe = contexto.informe
    exigidas = expediente.garantias_exigidas
    if informe is None or informe_sin_diligenciar(informe):
        return

    amparos_reportados = {
        clave_rotulo(a.nombre): a for g in informe.garantias for a in g.amparos
    }
    valor_contrato = a_decimal(informe.valor_actual.valor)
    fin_contrato = a_fecha(informe.fecha_terminacion.valor)
    inicio_contrato = a_fecha(informe.fecha_inicio.valor)

    for exigida in exigidas:
        amparo = _buscar_amparo_reportado(exigida.amparo, amparos_reportados)
        if amparo is None:
            yield hallazgo(
                LG_06,
                Severidad.ALTA,
                f"El proceso exige el amparo «{exigida.amparo}» y el informe no reporta una "
                "póliza que lo cubra.",
                "Exigir al contratista la constitución del amparo y aprobar la póliza antes de "
                "autorizar pagos.",
                (),
            )
            continue
        if (
            amparo.valor is not None
            and exigida.porcentaje is not None
            and valor_contrato is not None
        ):
            minimo = (valor_contrato * exigida.porcentaje) / Decimal(100)
            if amparo.valor + contexto.umbrales.tolerancia_monto < minimo:
                yield hallazgo(
                    LG_06,
                    Severidad.ALTA,
                    f"El valor asegurado del amparo «{amparo.nombre}» "
                    f"({formatear_pesos(amparo.valor)}) es inferior al mínimo exigido del "
                    f"{exigida.porcentaje}% sobre el valor del contrato "
                    f"({formatear_pesos(minimo)}).",
                    "Requerir al contratista la modificación de la póliza para ajustar el valor "
                    "asegurado al porcentaje exigido y aprobar el certificado modificatorio.",
                    (),
                )
        if (
            exigida.meses_adicionales > 0
            and amparo.hasta is not None
            and fin_contrato is not None
        ):
            minimo_hasta = _sumar_meses(fin_contrato, exigida.meses_adicionales)
            if amparo.hasta < minimo_hasta:
                yield hallazgo(
                    LG_06,
                    Severidad.ALTA,
                    f"El amparo postcontractual «{amparo.nombre}» vence el "
                    f"{formatear_fecha(amparo.hasta)}, antes del término exigido "
                    f"({exigida.meses_adicionales} meses adicionales hasta el "
                    f"{formatear_fecha(minimo_hasta)}).",
                    "Requerir al contratista la ampliación de vigencia del amparo postcontractual "
                    "y aprobar el certificado modificatorio en el SECOP II.",
                    (),
                )

    for garantia in informe.garantias:
        tiene_identidad = bool(garantia.aseguradora.strip() or garantia.amparos)
        poliza_pendiente = (
            (not garantia.numero_poliza.strip() and tiene_identidad)
            or "confirmar" in garantia.numero_poliza.lower()
        )
        cert_pendiente = "confirmar" in garantia.certificado.lower()
        if poliza_pendiente or cert_pendiente:
            yield hallazgo(
                LG_06,
                Severidad.MEDIA,
                f"La garantía ante «{garantia.aseguradora or garantia.titulo}» conserva datos "
                "por confirmar en carátula (número de póliza o certificado anexo).",
                "Verificar la póliza en el portal oficial de la aseguradora o descargar la "
                "carátula y el certificado desde «Ítem 2. Conditions › Detalle» del SECOP II "
                "y registrar los números exactos.",
                (),
                Certeza.SIN_VERIFICAR,
            )
        if garantia.fecha_aprobacion is None and (garantia.numero_poliza.strip() or garantia.amparos):
            etiqueta = garantia.numero_poliza or garantia.titulo or "reportada"
            yield hallazgo(
                LG_06,
                Severidad.MEDIA,
                f"La póliza {etiqueta} no registra fecha de aprobación por la entidad.",
                "Verificar y registrar la fecha de aprobación electrónica de la garantía en el "
                "Ítem 2 del SECOP II antes de iniciar o autorizar pagos.",
                (),
                Certeza.SIN_VERIFICAR,
            )
        if (
            garantia.fecha_aprobacion is not None
            and inicio_contrato is not None
            and garantia.fecha_aprobacion > inicio_contrato
        ):
            yield hallazgo(
                LG_06,
                Severidad.MEDIA,
                f"La póliza {garantia.numero_poliza} se aprobó el "
                f"{formatear_fecha(garantia.fecha_aprobacion)}, después del inicio del contrato "
                f"({formatear_fecha(inicio_contrato)}): la ejecución empezó sin amparo aprobado.",
                "Dejar constancia del hecho y verificar que la vigencia de la póliza cubra desde "
                "la fecha de inicio.",
                (),
            )
        for amparo in garantia.amparos:
            if amparo.hasta is None or fin_contrato is None:
                continue
            if amparo.hasta < fin_contrato:
                yield hallazgo(
                    LG_06,
                    Severidad.ALTA,
                    f"El amparo «{amparo.nombre}» de la póliza {garantia.numero_poliza} vence el "
                    f"{formatear_fecha(amparo.hasta)}, antes de la terminación del contrato "
                    f"({formatear_fecha(fin_contrato)}).",
                    "Requerir al contratista la ampliación de la vigencia del amparo y aprobar "
                    "el certificado modificatorio.",
                    (),
                )

    secop = expediente.datos_secop_abierto
    if secop is not None and secop.garantias_rechazadas:
        numeros = ", ".join(
            g.numero_poliza or g.aseguradora or g.titulo for g in secop.garantias_rechazadas
        )
        yield hallazgo(
            LG_06,
            Severidad.MEDIA,
            f"Datos Abiertos SECOP II (gjp9-cutm) registra garantía(s) rechazada(s) para el "
            f"contrato: {numeros}.",
            "Confirmar en el Ítem 2 del SECOP II que la póliza vigente haya sido aprobada y "
            "reemplace la garantía rechazada.",
            (),
        )


LG_06 = DefinicionRegla(
    identificador="LG-06",
    perspectiva=Perspectiva.LEGAL,
    titulo="Suficiencia y vigencia de las garantías",
    fundamento=(
        "Decreto 1082 de 2015, artículos 2.2.1.2.3.1.1 y siguientes: suficiencia de los "
        "amparos y vigencia que cubra el plazo del contrato y su liquidación."
    ),
    evaluador=lg_06_garantias,
)


# --------------------------------------------------------------------------------------
# LG-07
# --------------------------------------------------------------------------------------


def _es_persona_juridica(expediente) -> bool:
    nombre = clave_rotulo(expediente.adjudicatario)
    nit = solo_digitos(expediente.nit_adjudicatario)
    marcas = (" SAS", " S A S", " LTDA", " S A ", " S A", " E U", " CORPORACION", " FUNDACION", " COOPERATIVA")
    if any(nombre.endswith(m.strip()) or m in nombre for m in marcas):
        return True
    return len(nit) >= 9 and nit[0] in {"8", "9"}


def lg_07_requisitos_de_pago(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa que el informe acredite lo que la ley exige antes de autorizar un pago."""
    informe = contexto.informe
    if informe is None or informe_sin_diligenciar(informe):
        return
    es_tramite_previo_sin_pago = (
        informe.detalle_modificacion.activa
        and informe.detalle_modificacion.estado_tramite is EstadoTramiteModificacion.SOLICITUD_PREVIA
        and not informe.avance_financiero
    )
    if not informe.antecedentes_verificados:
        yield hallazgo(
            LG_07,
            Severidad.ALTA,
            "El informe no deja constancia de la verificación de antecedentes fiscales, "
            "penales, disciplinarios y de medidas correctivas del contratista.",
            "Consultar los cuatro antecedentes, adjuntar las certificaciones y registrar la "
            "fecha de consulta en el informe.",
            (),
        )
    elif not any(a_fecha(linea) is not None for linea in informe.antecedentes_verificados) and not any(
        a.fecha is not None for a in contexto.expediente.antecedentes
    ):
        yield hallazgo(
            LG_07,
            Severidad.MEDIA,
            "La sección de antecedentes del informe solo contiene las etiquetas base sin fecha "
            "de verificación ni constancia en el expediente.",
            "Adjuntar los cuatro certificados vigentes o registrar su fecha de verificación en "
            "el informe antes de autorizar el pago.",
            (),
            Certeza.SIN_VERIFICAR,
        )
    else:
        fecha_corte = a_fecha(informe.periodo_informe.valor) or contexto.fecha_analisis
        vigencia_max = contexto.umbrales.dias_vigencia_antecedentes
        vencidos = [
            f"{cert.tipo} ({formatear_fecha(cert.fecha)})"
            for cert in contexto.expediente.antecedentes
            if cert.fecha is not None and (fecha_corte - cert.fecha).days > vigencia_max
        ]
        if vencidos:
            yield hallazgo(
                LG_07,
                Severidad.MEDIA,
                f"Los certificados de antecedentes {', '.join(vencidos)} superan {vigencia_max} días "
                f"de antigüedad frente a la fecha del informe ({formatear_fecha(fecha_corte)}).",
                "Renovar los certificados de antecedentes con fecha actual antes de autorizar el pago.",
                (),
            )

    if not informe.seguridad_social and not es_tramite_previo_sin_pago:
        yield hallazgo(
            LG_07,
            Severidad.ALTA,
            "El informe no relaciona el pago de aportes al Sistema de Seguridad Social "
            "Integral del periodo, que es requisito para autorizar el pago.",
            "Adjuntar la planilla del periodo y relacionarla en el informe antes de autorizar "
            "el pago.",
            (),
        )
    elif informe.seguridad_social:
        sin_planilla = [a for a in informe.seguridad_social if not a.planilla.strip()]
        if sin_planilla:
            yield hallazgo(
                LG_07,
                Severidad.MEDIA,
                f"{len(sin_planilla)} registros de seguridad social no indican el número de "
                "planilla.",
                "Registrar el número y la fecha de la planilla de cada periodo reportado.",
                (),
            )


LG_07 = DefinicionRegla(
    identificador="LG-07",
    perspectiva=Perspectiva.LEGAL,
    titulo="Requisitos previos al pago",
    fundamento=(
        "Ley 828 de 2003, artículo 1, parágrafo, y Ley 1474 de 2011, artículo 83: acreditación "
        "de aportes al sistema de seguridad social y verificación a cargo del supervisor."
    ),
    evaluador=lg_07_requisitos_de_pago,
)


# --------------------------------------------------------------------------------------
# LG-08
# --------------------------------------------------------------------------------------


_ETIQUETAS_ANTECEDENTES: dict[str, str] = {
    "fiscal": "boletín de responsables fiscales de la Contraloría",
    "disciplinario": "antecedentes disciplinarios de la Procuraduría",
    "judicial": "antecedentes judiciales de la Policía Nacional",
    "medidas_correctivas": "registro nacional de medidas correctivas",
}

NIT_SENA = "899999034"


_PALABRAS_MENORES = (
    "NINO",
    "NINA",
    "NINOS",
    "NINAS",
    "MENOR",
    "MENORES",
    "INFANCIA",
    "ADOLESCENCIA",
    "JUVENIL",
    "ESCOLAR",
)


def _documento_coincide_base(doc_a: str, doc_b: str) -> bool:
    base_a = solo_digitos(doc_a.partition("-")[0])
    base_b = solo_digitos(doc_b.partition("-")[0])
    return bool(base_a and base_b and base_a == base_b)


def lg_08_inhabilidades(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Entrega la lista de verificación de inhabilidades, sin afirmar el resultado.

    La consulta en el SIRI, el boletín de responsables fiscales, el REDAM y el registro
    nacional de medidas correctivas exige credenciales o desafío antirrobot, así que la
    aplicación reporta lo acreditado en el expediente y pide lo que falte.
    """
    expediente = contexto.expediente
    if not expediente.adjudicatario:
        return

    verificados = {
        a.tipo.strip().lower(): a
        for a in expediente.antecedentes
        if a.fecha is not None and a.tipo.strip().lower() in _ETIQUETAS_ANTECEDENTES
    }
    if not verificados:
        yield hallazgo(
            LG_08,
            Severidad.INFORMATIVA,
            f"La verificación de inhabilidades e incompatibilidades de {expediente.adjudicatario} "
            "no se consulta de forma automática. Quedan por acreditar: boletín de responsables "
            "fiscales de la Contraloría, antecedentes disciplinarios de la Procuraduría, "
            "antecedentes judiciales de la Policía Nacional y registro nacional de medidas "
            "correctivas.",
            "Adjuntar las cuatro consultas con su fecha al expediente y registrar la constancia en "
            "el informe de supervisión.",
            (),
            Certeza.SIN_VERIFICAR,
        )
        return

    for tipo, etiqueta in _ETIQUETAS_ANTECEDENTES.items():
        cert = verificados.get(tipo)
        if cert is None:
            continue
        if (
            cert.documento_consultado.strip()
            and solo_digitos(expediente.nit_adjudicatario)
            and not _documento_coincide_base(cert.documento_consultado, expediente.nit_adjudicatario)
        ):
            yield hallazgo(
                LG_08,
                Severidad.MEDIA,
                f"El certificado de {etiqueta} registra el documento «{cert.documento_consultado}», "
                f"que no coincide con el NIT o cédula del contratista ({expediente.nit_adjudicatario}).",
                "Confirmar si la consulta corresponde al representante legal o reemplazar el "
                "certificado por el del contratista.",
                evidencia_de(cert.origen, etiqueta),
            )
        if not cert.sin_novedad:
            sobreviniente = (
                expediente.fecha_inicio is not None
                and cert.fecha is not None
                and cert.fecha > expediente.fecha_inicio
            )
            aviso_sobrev = (
                " Por ser posterior al inicio del contrato, puede configurar inhabilidad "
                "sobreviniente (artículo 9 de la Ley 80 de 1993)."
                if sobreviniente
                else ""
            )
            yield hallazgo(
                LG_08,
                Severidad.ALTA,
                f"El certificado de {etiqueta} ({formatear_fecha(cert.fecha)}) registra novedad "
                f"para {expediente.adjudicatario}.{aviso_sobrev}",
                "Revisar el certificado adjunto, informar al ordenador del gasto sobre posible "
                "inhabilidad o cesión obligatoria y abstenerse de autorizar pagos.",
                evidencia_de(cert.origen, etiqueta),
            )

    acreditados = [
        f"{_ETIQUETAS_ANTECEDENTES[tipo]} ({formatear_fecha(verificados[tipo].fecha)})"
        for tipo in _ETIQUETAS_ANTECEDENTES
        if tipo in verificados
    ]
    faltantes = [
        etiqueta
        for tipo, etiqueta in _ETIQUETAS_ANTECEDENTES.items()
        if tipo not in verificados
    ]
    if faltantes:
        yield hallazgo(
            LG_08,
            Severidad.INFORMATIVA,
            f"Para {expediente.adjudicatario} están acreditados: {', '.join(acreditados)}. "
            f"Quedan por acreditar: {', '.join(faltantes)}.",
            "Adjuntar las consultas faltantes con su fecha al expediente y registrar la constancia "
            "en el informe de supervisión.",
            (),
            Certeza.SIN_VERIFICAR,
        )


LG_08 = DefinicionRegla(
    identificador="LG-08",
    perspectiva=Perspectiva.LEGAL,
    titulo="Verificación de inhabilidades del contratista",
    fundamento=(
        "Ley 80 de 1993, artículos 8 y 9, y Ley 1474 de 2011: régimen de inhabilidades e "
        "incompatibilidades para contratar con el Estado."
    ),
    evaluador=lg_08_inhabilidades,
)


# --------------------------------------------------------------------------------------
# LG-09
# --------------------------------------------------------------------------------------


def _nits_coinciden(nit_a: str, nit_b: str) -> bool:
    digitos_a = solo_digitos(nit_a)
    digitos_b = solo_digitos(nit_b)
    if digitos_a == digitos_b:
        return True
    if "-" in nit_a and "-" in nit_b:
        return False
    return solo_digitos(nit_a.partition("-")[0]) == solo_digitos(nit_b.partition("-")[0])


def lg_09_facturacion_electronica(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Comprueba que cada pago tenga factura y que emisor y adquirente correspondan."""
    expediente = contexto.expediente
    nit_contratista = expediente.nit_adjudicatario
    for factura in expediente.facturas:
        evidencia = evidencia_de(factura.origen, f"Factura {factura.numero}")
        if (
            solo_digitos(factura.nit_emisor)
            and solo_digitos(nit_contratista)
            and not _nits_coinciden(factura.nit_emisor, nit_contratista)
        ):
            yield hallazgo(
                LG_09,
                Severidad.ALTA,
                f"La factura {factura.numero} registra NIT emisor {factura.nit_emisor}, "
                f"distinto al del contratista ({nit_contratista}).",
                "Verificar si la factura corresponde al contratista antes de autorizar el pago.",
                evidencia,
            )
        if solo_digitos(factura.nit_adquirente) and not _nits_coinciden(
            factura.nit_adquirente, NIT_SENA
        ):
            yield hallazgo(
                LG_09,
                Severidad.ALTA,
                f"La factura {factura.numero} registra NIT adquirente {factura.nit_adquirente}, "
                f"distinto al del SENA ({NIT_SENA}).",
                "Solicitar al contratista la factura electrónica expedida a nombre del SENA.",
                evidencia,
            )

    informe = contexto.informe
    if informe is None or not informe.avance_financiero:
        return
    sin_factura = [r for r in informe.avance_financiero if not r.numero_factura.strip()]
    if sin_factura:
        yield hallazgo(
            LG_09,
            Severidad.ALTA,
            f"{len(sin_factura)} pagos del avance financiero no identifican la factura o "
            "documento equivalente.",
            "Registrar el número de la factura electrónica validada por la DIAN para cada pago.",
            (),
        )


LG_09 = DefinicionRegla(
    identificador="LG-09",
    perspectiva=Perspectiva.LEGAL,
    titulo="Factura electrónica como soporte del pago",
    fundamento=(
        "Estatuto Tributario, artículo 616-1, y Decreto 358 de 2020: obligación de expedir "
        "factura electrónica validada previamente por la DIAN."
    ),
    evaluador=lg_09_facturacion_electronica,
)


# --------------------------------------------------------------------------------------
# LG-10
# --------------------------------------------------------------------------------------


def lg_10_publicidad(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Deja constancia del deber de publicidad cuando falta la constancia de publicación."""
    expediente = contexto.expediente
    if not expediente.documentos:
        return
    presentes = expediente.tipos_presentes()
    if TipoDocumento.CONSTANCIA_PUBLICACION in presentes:
        return
    con_ejecucion = bool(
        presentes
        & {
            TipoDocumento.ACTA_INICIO,
            TipoDocumento.FACTURA,
            TipoDocumento.ACTA_RECIBO,
            TipoDocumento.MODIFICACION_CONTRATO,
            TipoDocumento.ACTA_LIQUIDACION,
        }
    )
    alcance = (
        " Incluir las actuaciones de ejecución, informes y modificaciones en los ítems 7, 8 y 9 "
        "del SECOP II."
        if con_ejecucion
        else ""
    )
    yield hallazgo(
        LG_10,
        Severidad.MEDIA,
        "El expediente no incluye constancia de publicación de los documentos del proceso en el "
        f"SECOP II dentro de los {contexto.umbrales.dias_publicidad_secop} días siguientes a su "
        "expedición.",
        "Adjuntar la constancia de publicación de cada documento, que es la prueba del "
        f"cumplimiento del deber de publicidad.{alcance}",
        (),
    )


LG_10 = DefinicionRegla(
    identificador="LG-10",
    perspectiva=Perspectiva.LEGAL,
    titulo="Deber de publicidad en el SECOP II",
    fundamento=DECRETO_1082_PUBLICIDAD,
    evaluador=lg_10_publicidad,
)


# --------------------------------------------------------------------------------------
# LG-11
# --------------------------------------------------------------------------------------


def lg_11_coherencia_documental(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Busca señales de expediente armado con partes de otro proceso.

    Revisa tres cosas en el texto de los documentos: números de proceso distintos al del
    expediente, citas normativas con año equivocado y el dígito de verificación del NIT.
    """
    expediente = contexto.expediente
    esperado = clave_rotulo(expediente.numero_proceso).replace(" ", "")
    # El mismo número de proceso aparece escrito de varias formas en un documento
    # («MC RS CGAO 027 2026», «MC RSCGAO 027 2026»); se reporta una sola vez.
    reportados: set[tuple[str, str]] = set()

    for nombre, paginas in contexto.textos.items():
        for indice, texto in enumerate(paginas, start=1):
            if esperado:
                for encontrado in set(_RE_PROCESO.findall(texto)):
                    normalizado = clave_rotulo(encontrado).replace(" ", "").replace("-", "")
                    nuevo = (nombre, normalizado) not in reportados
                    if nuevo and normalizado and normalizado != esperado.replace("-", ""):
                        reportados.add((nombre, normalizado))
                        yield hallazgo(
                            LG_11,
                            Severidad.MEDIA,
                            f"El documento «{nombre}» menciona el proceso «{encontrado}», "
                            f"distinto del proceso del expediente ({expediente.numero_proceso}).",
                            "Verificar si el documento pertenece a otro proceso y reemplazarlo; "
                            "un expediente con piezas de otro proceso invalida la trazabilidad.",
                            evidencia_de(Origen(nombre, indice), encontrado),
                        )
            for numero, anio in _RE_LEY.findall(texto):
                real = ANIO_NORMA.get(int(numero))
                if real is not None and int(anio) != real:
                    yield hallazgo(
                        LG_11,
                        Severidad.MEDIA,
                        f"El documento «{nombre}» cita la «Ley {numero} de {anio}», pero esa ley "
                        f"es de {real}.",
                        "Corregir la cita normativa: una referencia errada debilita la "
                        "motivación del acto.",
                        evidencia_de(Origen(nombre, indice), f"Ley {numero} de {anio}"),
                    )

    nit = expediente.nit_adjudicatario
    if nit and "-" in nit and not nit_coherente(nit):
        yield hallazgo(
            LG_11,
            Severidad.ALTA,
            f"El NIT del adjudicatario ({nit}) no pasa la verificación del dígito de control de "
            "la DIAN.",
            "Confirmar el NIT contra el registro único tributario antes de celebrar el contrato.",
            (),
        )

    secop = expediente.datos_secop_abierto
    prov = secop.proveedor_publico if secop is not None else None
    if prov is not None:
        if prov.activo is False:
            yield hallazgo(
                LG_11,
                Severidad.ALTA,
                f"El proveedor «{prov.nombre or expediente.adjudicatario}» (NIT {prov.nit}) "
                "figura inactivo en el registro público de proveedores de SECOP II.",
                "Verificar el estado del registro del contratista en SECOP II y en RUES antes "
                "de continuar la ejecución o autorizar pagos.",
                (),
            )
        if nit and prov.nit and not _documento_coincide_base(nit, prov.nit):
            yield hallazgo(
                LG_11,
                Severidad.ALTA,
                f"El NIT consultado en proveedores de SECOP II ({prov.nit}) no coincide con "
                f"el del contratista en el expediente ({nit}).",
                "Conciliar el NIT del tomador y del contratista contra el RUT.",
                (),
            )
        palabras_exp = {p for p in clave_rotulo(expediente.adjudicatario).split() if len(p) > 3}
        palabras_secop = {p for p in clave_rotulo(prov.nombre).split() if len(p) > 3}
        if palabras_exp and palabras_secop and not (palabras_exp & palabras_secop):
            yield hallazgo(
                LG_11,
                Severidad.MEDIA,
                f"La razón social en proveedores SECOP II («{prov.nombre}») difiere de la del "
                f"expediente («{expediente.adjudicatario}»).",
                "Verificar la razón social del contratista en el certificado de existencia y "
                "representación legal.",
                (),
            )


LG_11 = DefinicionRegla(
    identificador="LG-11",
    perspectiva=Perspectiva.LEGAL,
    titulo="Coherencia documental del expediente",
    fundamento=(
        "Ley 1437 de 2011, artículo 42, y Ley 80 de 1993, artículo 24: los actos del proceso "
        "deben estar motivados con información cierta y referida al proceso correspondiente."
    ),
    evaluador=lg_11_coherencia_documental,
)


# --------------------------------------------------------------------------------------
# LG-12
# --------------------------------------------------------------------------------------


def lg_12_fechas_del_contrato(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa la coherencia entre inicio, terminación, plazo y periodo del informe."""
    informe = contexto.informe
    if informe is None:
        return
    inicio = a_fecha(informe.fecha_inicio.valor)
    fin = a_fecha(informe.fecha_terminacion.valor)
    suscripcion = a_fecha(informe.fecha_suscripcion.valor)

    if inicio is not None and fin is not None and fin <= inicio:
        yield hallazgo(
            LG_12,
            Severidad.ALTA,
            f"La fecha de terminación ({formatear_fecha(fin)}) no es posterior a la de inicio "
            f"({formatear_fecha(inicio)}).",
            "Corregir las fechas del informe contra el contrato y el acta de inicio.",
            (),
        )

    if suscripcion is not None and inicio is not None and inicio < suscripcion:
        yield hallazgo(
            LG_12,
            Severidad.ALTA,
            f"El contrato se registra iniciado el {formatear_fecha(inicio)}, antes de su "
            f"suscripción ({formatear_fecha(suscripcion)}).",
            "Corregir las fechas: la ejecución no puede empezar antes de la firma.",
            (),
        )

    if inicio is not None and fin is not None:
        for extremo, etiqueta in ((inicio, "inicio"), (fin, "terminación")):
            if extremo.year < 2000 or extremo.year > contexto.fecha_analisis.year + 5:
                yield hallazgo(
                    LG_12,
                    Severidad.MEDIA,
                    f"La fecha de {etiqueta} ({formatear_fecha(extremo)}) está fuera de un rango "
                    "razonable para la vigencia fiscal.",
                    "Verificar la fecha contra el contrato original.",
                    (),
                )
        plazo_m = re.search(r"\b(\d{1,4})\s*d[ií]as\b", informe.plazo_inicial.valor, re.IGNORECASE)
        plazo_dias = (
            int(plazo_m.group(1))
            if plazo_m
            else (
                contexto.expediente.plazo_dias
                if (
                    contexto.expediente.numero_contrato.strip()
                    and informe.numero_contrato.valor.strip() == contexto.expediente.numero_contrato.strip()
                )
                else None
            )
        )
        sin_prorroga = informe.prorroga.valor.strip().upper() in {"", "N/A", "NO", "NINGUNA"}
        duracion = (fin - inicio).days
        if plazo_dias is not None and plazo_dias > 0 and sin_prorroga and duracion > plazo_dias + 2:
            yield hallazgo(
                LG_12,
                Severidad.MEDIA,
                f"Entre el inicio ({formatear_fecha(inicio)}) y la terminación "
                f"({formatear_fecha(fin)}) transcurren {duracion} días, pero el plazo pactado es "
                f"de {plazo_dias} días sin prórroga ni suspensión registrada.",
                "Verificar contra el acta de inicio o registrar en Aspectos Generales la prórroga "
                "o suspensión formalizada.",
                (),
            )


LG_12 = DefinicionRegla(
    identificador="LG-12",
    perspectiva=Perspectiva.LEGAL,
    titulo="Coherencia de las fechas contractuales",
    fundamento=LEY_1474,
    evaluador=lg_12_fechas_del_contrato,
)


# --------------------------------------------------------------------------------------
# LG-13
# --------------------------------------------------------------------------------------


def lg_13_informe_por_diligenciar(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Avisa, una sola vez, que el informe de supervisión está sin diligenciar."""
    informe = contexto.informe
    if informe is None or not informe_sin_diligenciar(informe):
        return
    pendientes = informe.pendientes()
    detalle = (
        f" Faltan {len(pendientes)} campos de aspectos generales: {', '.join(pendientes)}."
        if pendientes
        else ""
    )
    yield hallazgo(
        LG_13,
        Severidad.INFORMATIVA,
        "El informe de supervisión está sin diligenciar: no hay pólizas, ni avance "
        "financiero, ni actividades reportadas frente a las obligaciones. Es lo esperado en "
        "un expediente precontractual, donde esos documentos todavía no existen." + detalle,
        "Diligenciar el formulario con los datos del contrato firmado, las pólizas aprobadas, "
        "las facturas del periodo y la actividad cumplida frente a cada obligación.",
        (),
        Certeza.VERIFICADO,
    )


LG_13 = DefinicionRegla(
    identificador="LG-13",
    perspectiva=Perspectiva.LEGAL,
    titulo="Informe de supervisión por diligenciar",
    fundamento=LEY_1474,
    evaluador=lg_13_informe_por_diligenciar,
)


# --------------------------------------------------------------------------------------
# LG-14
# --------------------------------------------------------------------------------------


def lg_14_sustento_modificacion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica motivación, alcance, acuerdo y requisitos de forma en modificaciones."""
    from app.dominio.modelos import TipoModificacion

    informe = contexto.informe
    if informe is None or not informe.detalle_modificacion.activa:
        return
    detalle = informe.detalle_modificacion
    if detalle.tipo is TipoModificacion.NINGUNA:
        return

    if not detalle.no_altera_objeto:
        yield hallazgo(
            LG_14,
            Severidad.ALTA,
            "La modificación indicada altera sustancialmente el objeto contractual, lo cual "
            "vulnera los principios de selección objetiva y planeación.",
            "Tramitar un nuevo proceso de contratación para necesidades ajenas al objeto.",
            (),
        )
    if not detalle.acuerdo_contratista:
        yield hallazgo(
            LG_14,
            Severidad.MEDIA,
            "La modificación contractual no acredita todavía la manifestación de acuerdo del "
            "contratista.",
            "Obtener aceptación escrita del contratista manteniendo las condiciones pactadas.",
            (),
        )
    if not detalle.area_solicitante.strip() or not detalle.necesidad_tecnica.strip():
        yield hallazgo(
            LG_14,
            Severidad.MEDIA,
            "La justificación de la modificación no precisa el área solicitante o la necesidad "
            "técnica sobreviniente que la motiva.",
            "Documentar el área requirente y la necesidad concreta en la Sección 7 del informe.",
            (),
        )
    if detalle.tipo is TipoModificacion.SUSPENSION_REINICIO and detalle.fecha_suspension is None:
        yield hallazgo(
            LG_14,
            Severidad.MEDIA,
            "La suspensión temporal del contrato no registra fecha de inicio de la suspensión.",
            "Consignar la fecha exacta de suspensión y el término estimado en el acta.",
            (),
        )
    if (
        detalle.tipo is TipoModificacion.MODIFICACION_ADMINISTRATIVA
        and detalle.cesionario_nombre.strip()
        and not detalle.cesionario_documento.strip()
    ):
        yield hallazgo(
            LG_14,
            Severidad.MEDIA,
            f"La cesión propuesta a favor de {detalle.cesionario_nombre} no registra documento "
            "de identificación ni verificación de requisitos habilitantes.",
            "Verificar identidad, capacidad igual o superior e inhabilidades del cesionario.",
            (),
        )


LG_14 = DefinicionRegla(
    identificador="LG-14",
    perspectiva=Perspectiva.LEGAL,
    titulo="Sustento jurídico y alcance de la modificación contractual",
    fundamento=(
        "Ley 80 de 1993, artículos 40 y 41, y Ley 1150 de 2007, artículo 5: toda modificación "
        "contractual debe ser motivada, consensuada y sin alterar el objeto del contrato."
    ),
    evaluador=lg_14_sustento_modificacion,
)


# --------------------------------------------------------------------------------------
# LG-15
# --------------------------------------------------------------------------------------


def lg_15_requisitos_tramite_modificacion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa seguridad social, texto de certificación y ajuste de garantías al modificar."""
    from app.dominio.modelos import EstadoTramiteModificacion, TipoModificacion

    informe = contexto.informe
    if informe is None or not informe.detalle_modificacion.activa:
        return
    detalle = informe.detalle_modificacion
    if detalle.tipo is TipoModificacion.NINGUNA:
        return

    if not informe.seguridad_social:
        yield hallazgo(
            LG_15,
            Severidad.MEDIA,
            "El informe de modificación no relaciona la planilla vigente de aportes al Sistema "
            "de Seguridad Social Integral del contratista.",
            "Adjuntar y registrar la planilla PILA vigente antes de autorizar la modificación.",
            (),
        )
    if (
        detalle.estado_tramite is EstadoTramiteModificacion.SOLICITUD_PREVIA
        and "autorizo el pago" in informe.certificacion.lower()
    ):
        yield hallazgo(
            LG_15,
            Severidad.MEDIA,
            "El informe sustenta una solicitud previa de modificación, pero la certificación "
            "conserva el texto de autorización de pago en lugar de autorizar la modificación.",
            "Ajustar el cierre de la certificación para autorizar el trámite modificatorio.",
            (),
        )
    if detalle.tipo in (
        TipoModificacion.ADICION_VALOR,
        TipoModificacion.PRORROGA_PLAZO,
        TipoModificacion.ADICION_Y_PRORROGA,
        TipoModificacion.SUSPENSION_REINICIO,
    ):
        yield hallazgo(
            LG_15,
            Severidad.INFORMATIVA,
            "Una vez perfeccionado el otrosí modificatorio, el contratista deberá tramitar y "
            "cargar el certificado modificatorio de las pólizas ampliando valor y/o vigencia.",
            "Exigir y aprobar la modificación de la garantía única en el Ítem 2 del SECOP II.",
            (),
        )


LG_15 = DefinicionRegla(
    identificador="LG-15",
    perspectiva=Perspectiva.LEGAL,
    titulo="Requisitos previos y ajuste de garantías en la modificación",
    fundamento=(
        "Ley 828 de 2003, artículo 1, y Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1: la "
        "modificación contractual exige verificar seguridad social y ampliar las garantías."
    ),
    evaluador=lg_15_requisitos_tramite_modificacion,
)


# --------------------------------------------------------------------------------------
# LG-16
# --------------------------------------------------------------------------------------


def _registros_rp(contexto: ContextoAnalisis):
    expediente = contexto.expediente
    if expediente.registros_presupuestales:
        return deduplicar_registros_presupuestales(expediente.registros_presupuestales)
    if expediente.registro_presupuestal is not None:
        return deduplicar_registros_presupuestales((expediente.registro_presupuestal,))
    return ()


def lg_16_perfeccionamiento_y_rp(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica perfeccionamiento y requisitos previos de ejecución (RP y garantías)."""
    expediente = contexto.expediente
    presentes = expediente.tipos_presentes()
    contrato_celebrado = bool(expediente.numero_contrato.strip()) or bool(
        presentes & {TipoDocumento.CONTRATO, TipoDocumento.CARTA_ACEPTACION}
    )
    if not contrato_celebrado:
        return

    registros = _registros_rp(contexto)
    if not registros:
        yield hallazgo(
            LG_16,
            Severidad.ALTA,
            f"El contrato {expediente.numero_contrato or 'celebrado'} no cuenta con Registro "
            "Presupuestal del compromiso (RP del SIIF Nación) cargado en el expediente.",
            "Incorporar el Registro Presupuestal expedido en el SIIF Nación antes de autorizar "
            "el inicio de la ejecución.",
            (),
        )
        return

    total_rp = Decimal(0)
    for rp in registros:
        etiqueta = rp.numero or "sin número"
        valor_rp = rp.valor_actual if rp.valor_actual is not None else rp.valor_inicial
        if valor_rp is not None:
            total_rp += valor_rp
        if rp.estado.strip() and "ANUL" in clave_rotulo(rp.estado):
            yield hallazgo(
                LG_16,
                Severidad.ALTA,
                f"El Registro Presupuestal {etiqueta} figura en estado «{rp.estado}».",
                "Verificar en el SIIF Nación el compromiso presupuestal vigente que respalda el "
                "contrato y abstenerse de ejecutar recursos sin RP activo.",
                (),
            )
        if (
            solo_digitos(rp.nit_tercero)
            and solo_digitos(expediente.nit_adjudicatario)
            and not _documento_coincide_base(rp.nit_tercero, expediente.nit_adjudicatario)
        ):
            yield hallazgo(
                LG_16,
                Severidad.ALTA,
                f"El RP {etiqueta} registra el tercero NIT {rp.nit_tercero}, distinto del "
                f"contratista ({expediente.nit_adjudicatario}).",
                "Solicitar la corrección del tercero en el SIIF Nación antes de autorizar pagos.",
                (),
            )
        if (
            expediente.cdp is not None
            and rp.cdp_numero.strip()
            and expediente.cdp.numero.strip()
            and rp.cdp_numero.strip() != expediente.cdp.numero.strip()
        ):
            yield hallazgo(
                LG_16,
                Severidad.MEDIA,
                f"El RP {etiqueta} referencia el CDP {rp.cdp_numero}, distinto del CDP "
                f"del expediente ({expediente.cdp.numero}).",
                "Conciliar el número de CDP asociado al compromiso en el SIIF Nación.",
                (),
            )
        if (
            rp.fecha is not None
            and expediente.fecha_inicio is not None
            and rp.fecha > expediente.fecha_inicio
        ):
            yield hallazgo(
                LG_16,
                Severidad.ALTA,
                f"El RP {etiqueta} fue expedido el {formatear_fecha(rp.fecha)}, después del inicio "
                f"del contrato ({formatear_fecha(expediente.fecha_inicio)}): el inicio de "
                "ejecución requiere RP previo.",
                "Dejar constancia formal del ajuste de fecha de inicio posterior al RP y a la "
                "aprobación de las garantías.",
                (),
            )

    valor_ref = (
        a_decimal(contexto.informe.valor_actual.valor) if contexto.informe is not None else None
    ) or expediente.valor_adjudicado
    if (
        valor_ref is not None
        and total_rp > Decimal(0)
        and total_rp + contexto.umbrales.tolerancia_monto < valor_ref
    ):
        yield hallazgo(
            LG_16,
            Severidad.ALTA,
            f"El valor comprometido en RP ({formatear_pesos(total_rp)}) es inferior al valor "
            f"vigente del contrato ({formatear_pesos(valor_ref)}).",
            "Tramitar el ajuste o registro presupuestal complementario en el SIIF Nación antes "
            "de recibir entregas o autorizar pagos.",
            (),
        )


LG_16 = DefinicionRegla(
    identificador="LG-16",
    perspectiva=Perspectiva.LEGAL,
    titulo="Perfeccionamiento y registro presupuestal previo",
    fundamento=(
        "Ley 80 de 1993, artículo 41, y Ley 1150 de 2007, artículo 23: la ejecución exige "
        "aprobación de garantías y existencia de las disponibilidades y registros presupuestales."
    ),
    evaluador=lg_16_perfeccionamiento_y_rp,
)


# --------------------------------------------------------------------------------------
# LG-17
# --------------------------------------------------------------------------------------


def lg_17_vencimiento_y_liquidacion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Evalúa proximidad de vencimiento, obligación de liquidar y liberación de saldos."""
    informe = contexto.informe
    expediente = contexto.expediente
    fin = (
        a_fecha(informe.fecha_terminacion.valor) if informe is not None else None
    ) or expediente.fecha_terminacion
    if fin is None:
        return

    presentes = expediente.tipos_presentes()
    tiene_liquidacion = (
        expediente.fecha_liquidacion is not None or TipoDocumento.ACTA_LIQUIDACION in presentes
    )
    if tiene_liquidacion:
        return

    hoy = contexto.fecha_analisis
    dias_restantes = (fin - hoy).days
    registros = _registros_rp(contexto)
    saldo_rp = sum((r.saldo_por_obligar or Decimal(0)) for r in registros)
    detalle_saldo = (
        f" Saldo por obligar en RP: {formatear_pesos(saldo_rp)}."
        if saldo_rp > Decimal(0)
        else ""
    )

    if 0 <= dias_restantes <= contexto.umbrales.dias_alerta_vencimiento_contrato:
        tiene_recibo = TipoDocumento.ACTA_RECIBO in presentes
        if not tiene_recibo and not (informe is not None and informe.detalle_modificacion.activa):
            yield hallazgo(
                LG_17,
                Severidad.MEDIA,
                f"El plazo contractual vence el {formatear_fecha(fin)} (en {dias_restantes} días) "
                "y no consta acta de recibo final ni trámite de prórroga o suspensión.",
                "Gestionar recibo a satisfacción antes del vencimiento o radicar solicitud de "
                "prórroga/suspensión motivada con suficiente antelación.",
                (),
            )
        return

    if dias_restantes >= 0:
        return

    limite_bilateral = _sumar_meses(fin, contexto.umbrales.meses_liquidacion_bilateral)
    limite_unilateral = _sumar_meses(
        limite_bilateral, contexto.umbrales.meses_liquidacion_unilateral
    )
    if hoy <= limite_bilateral:
        etapa = (
            f"etapa de liquidación bilateral (vence el {formatear_fecha(limite_bilateral)})"
        )
        severidad = Severidad.MEDIA
    elif hoy <= limite_unilateral:
        etapa = (
            f"etapa de liquidación unilateral (vence el {formatear_fecha(limite_unilateral)})"
        )
        severidad = Severidad.ALTA
    else:
        etapa = "término posterior a liquidación unilateral (caducidad contractual de 24 meses)"
        severidad = Severidad.ALTA

    yield hallazgo(
        LG_17,
        severidad,
        f"El plazo del contrato venció el {formatear_fecha(fin)} sin acta de liquidación "
        f"ni cierre cargado; el expediente cursa {etapa}.{detalle_saldo}",
        "Elaborar el proyecto de acta de recibo final y liquidación, conciliar saldos con "
        "presupuesto para liberar remanentes del RP en el SIIF Nación y cerrar el contrato en el SECOP II.",
        (),
    )


LG_17 = DefinicionRegla(
    identificador="LG-17",
    perspectiva=Perspectiva.LEGAL,
    titulo="Vencimiento del plazo, liquidación y saldos",
    fundamento=(
        "Ley 80 de 1993, artículo 60, Ley 1150 de 2007, artículo 11, y Ley 1437 de 2011, "
        "artículo 164: términos para la liquidación bilateral, unilateral y liberación de saldos."
    ),
    evaluador=lg_17_vencimiento_y_liquidacion,
)


# --------------------------------------------------------------------------------------
# LG-18
# --------------------------------------------------------------------------------------


_MARCAS_INCUMPLIMIENTO = (
    "INCUMPLIMIENTO",
    "INCUMPLIO",
    "RETRASO",
    "MORA",
    "MULTA",
    "SANCION",
    "APREMIO",
    "CLAUSULA PENAL",
    "SINIESTRO",
)


def lg_18_incumplimiento_y_sancionatorio(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Detecta señales de mora/incumplimiento y orienta el procedimiento del artículo 86."""
    informe = contexto.informe
    if informe is None:
        return

    multas_clave = clave_rotulo(informe.multas_y_sanciones)
    obs_clave = clave_rotulo(informe.observaciones)
    cert_clave = clave_rotulo(informe.certificacion)

    declara_sin_multas = "NO SE HAN PRESENTADO MULTAS" in multas_clave or "SIN NOVEDAD" in multas_clave
    senala_multa_en_multas = bool(multas_clave) and not declara_sin_multas and any(
        m in multas_clave for m in _MARCAS_INCUMPLIMIENTO
    )
    senala_mora_en_obs = any(m in obs_clave for m in _MARCAS_INCUMPLIMIENTO) and (
        "SIN INCUMPLIMIENTO" not in obs_clave and "NO SE HA PRESENTADO" not in obs_clave
    )

    fin = a_fecha(informe.fecha_terminacion.valor)
    entregas_tardias = bool(
        fin is not None
        and any(f.fecha is not None and f.fecha > fin for f in contexto.expediente.facturas)
    )

    if not (senala_multa_en_multas or senala_mora_en_obs or entregas_tardias):
        return

    if "CUMPLIMIENTO A CABALIDAD" in cert_clave:
        yield hallazgo(
            LG_18,
            Severidad.ALTA,
            "El informe reporta señales de retraso, multa o entrega fuera de plazo, pero la "
            "certificación afirma cumplimiento a cabalidad del contrato.",
            "Corregir la certificación para no validar cumplimiento pleno y remitir informe "
            "motivado al ordenador del gasto (artículo 86 de la Ley 1474 de 2011).",
            (),
        )
        return

    yield hallazgo(
        LG_18,
        Severidad.MEDIA,
        "El expediente evidencia novedades de cumplimiento, mora o trámite sancionatorio "
        "que exigen sustanciar el debido proceso contractual.",
        "Documentar requerimientos previos, cuantificar perjuicios o multas conforme al "
        "clausulado y remitir informe técnico-jurídico al ordenador del gasto para citación "
        "de audiencia al contratista y a la aseguradora (artículo 86 de la Ley 1474 de 2011).",
        (),
    )


LG_18 = DefinicionRegla(
    identificador="LG-18",
    perspectiva=Perspectiva.LEGAL,
    titulo="Incumplimientos y debido proceso sancionatorio",
    fundamento=(
        "Ley 1474 de 2011, artículo 86, y Ley 1150 de 2007, artículo 17: el supervisor "
        "sustancia los presuntos incumplimientos ante el ordenador del gasto garantizando defensa."
    ),
    evaluador=lg_18_incumplimiento_y_sancionatorio,
)


# --------------------------------------------------------------------------------------
# LG-19
# --------------------------------------------------------------------------------------


def lg_19_anualidad_presupuestal(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Advierte cuando la ejecución o prórroga cruza hacia otra vigencia fiscal anual."""
    expediente = contexto.expediente
    informe = contexto.informe

    anio_base: int | None = None
    if expediente.fecha_inicio is not None:
        anio_base = expediente.fecha_inicio.year
    elif expediente.fecha_suscripcion is not None:
        anio_base = expediente.fecha_suscripcion.year
    elif informe is not None:
        base_f = a_fecha(informe.fecha_inicio.valor) or a_fecha(informe.fecha_suscripcion.valor)
        anio_base = base_f.year if base_f is not None else None
    if anio_base is None:
        return

    fin_vigente = (
        a_fecha(informe.fecha_terminacion.valor) if informe is not None else None
    ) or expediente.fecha_terminacion
    fin_proyectada = fin_vigente
    if informe is not None and informe.detalle_modificacion.activa:
        det = informe.detalle_modificacion
        if det.nueva_fecha_terminacion is not None:
            fin_proyectada = det.nueva_fecha_terminacion
        elif det.dias_adicionales > 0 and fin_vigente is not None:
            from datetime import timedelta

            fin_proyectada = fin_vigente + timedelta(days=det.dias_adicionales)

    if fin_proyectada is not None and fin_proyectada.year > anio_base:
        yield hallazgo(
            LG_19,
            Severidad.ALTA,
            f"La fecha de terminación proyectada ({formatear_fecha(fin_proyectada)}) supera "
            f"el 31 de diciembre de la vigencia fiscal {anio_base}.",
            "Verificar con el área financiera y de presupuesto la existencia de autorización "
            "de vigencias futuras o constitución de reserva presupuestal antes de ejecutar o prorrogar.",
            (),
        )


LG_19 = DefinicionRegla(
    identificador="LG-19",
    perspectiva=Perspectiva.LEGAL,
    titulo="Anualidad presupuestal y vigencias futuras",
    fundamento=(
        "Decreto 111 de 1996, artículos 14 y 71, y Ley 819 de 2003, artículo 10: la ejecución "
        "más allá del cierre fiscal anual requiere reserva presupuestal o vigencias futuras."
    ),
    evaluador=lg_19_anualidad_presupuestal,
)


# --------------------------------------------------------------------------------------
# LG-20
# --------------------------------------------------------------------------------------


def lg_20_riesgos_clasificacion_y_vigilancia(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica clasificación Ley 1712, matriz de riesgos y soportes SST/ambientales."""
    informe = contexto.informe
    expediente = contexto.expediente
    presentes = expediente.tipos_presentes()

    if informe is not None and not informe_sin_diligenciar(informe):
        if informe.clasificacion is Clasificacion.NO_MARCADA:
            yield hallazgo(
                LG_20,
                Severidad.MEDIA,
                "El informe de supervisión diligenciado no marca la clasificación de la "
                "información según la Ley de Transparencia.",
                "Marcar la casilla correspondiente (Pública, Pública Clasificada o Pública "
                "Reservada) conforme a la Ley 1712 de 2014.",
                (),
            )

    en_ejecucion = bool(expediente.numero_contrato.strip()) or bool(
        presentes & {TipoDocumento.CONTRATO, TipoDocumento.CARTA_ACEPTACION}
    )
    tiene_obligaciones_sst_amb = any(
        ob.grupo in (GrupoObligacion.SEGURIDAD_SALUD, GrupoObligacion.AMBIENTAL)
        for ob in expediente.obligaciones
    )
    if (
        en_ejecucion
        and tiene_obligaciones_sst_amb
        and TipoDocumento.SOPORTE_SST_AMBIENTAL not in presentes
        and TipoDocumento.ACTA_RECIBO not in presentes
        and not (
            informe is not None
            and informe.detalle_modificacion.activa
            and informe.detalle_modificacion.estado_tramite is EstadoTramiteModificacion.SOLICITUD_PREVIA
        )
    ):
        yield hallazgo(
            LG_20,
            Severidad.INFORMATIVA,
            "El contrato incluye obligaciones de seguridad y salud en el trabajo o gestión "
            "ambiental sin soporte específico cargado en etapa de ejecución.",
            "Exigir al contratista los soportes SST, afiliación ARL según riesgo y evidencias "
            "ambientales antes de autorizar pagos o recibo final (Decreto 1072 de 2015).",
            (),
            Certeza.SIN_VERIFICAR,
        )


LG_20 = DefinicionRegla(
    identificador="LG-20",
    perspectiva=Perspectiva.LEGAL,
    titulo="Transparencia, riesgos y vigilancia SST",
    fundamento=(
        "Ley 1712 de 2014, artículo 6, Ley 1474 de 2011, artículo 84, y Decreto 1072 de 2015: "
        "clasificación documental y control integral de obligaciones SST y ambientales."
    ),
    evaluador=lg_20_riesgos_clasificacion_y_vigilancia,
)


# --------------------------------------------------------------------------------------
# LG-21
# --------------------------------------------------------------------------------------


def lg_21_reglas_especiales_modalidad(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa requisitos jurídicos propios de contratación directa y prestación de servicios."""
    expediente = contexto.expediente
    presentes = expediente.tipos_presentes()
    objeto_clave = clave_rotulo(expediente.objeto)

    if expediente.modalidad is ModalidadSeleccion.CONTRATACION_DIRECTA:
        if not expediente.causal_contratacion_directa.strip():
            yield hallazgo(
                LG_21,
                Severidad.MEDIA,
                "El proceso se tramita por contratación directa sin causal jurídica expresa "
                "identificada ni verificación del acto administrativo de justificación.",
                "Verificar en el expediente la causal del numeral 4 del artículo 2 de la Ley 1150 "
                "de 2007, el acto de justificación y restricciones de la Ley 996 de 2005 cuando aplique.",
                (),
                Certeza.SIN_VERIFICAR,
            )
        if expediente.ley_garantias_electorales:
            yield hallazgo(
                LG_21,
                Severidad.ALTA,
                "Se activó alerta de periodo de restricciones de Ley de Garantías Electorales "
                "para contratación directa.",
                "Verificar con el área jurídica que el contrato encuadre en una excepción legal "
                "permitida antes de suscribir, modificar o celebrar convenios.",
                (),
            )

    es_prestacion_servicios = "PRESTACION DE SERVICIOS" in objeto_clave or (
        "SERVICIOS PROFESIONALES" in objeto_clave or "APOYO A LA GESTION" in objeto_clave
    )
    if es_prestacion_servicios and TipoDocumento.CERTIFICADO_INEXISTENCIA not in presentes:
        yield hallazgo(
            LG_21,
            Severidad.MEDIA,
            "El objeto corresponde a prestación de servicios personales sin certificado de "
            "inexistencia o insuficiencia de personal de planta cargado.",
            "Verificar e incorporar el certificado de inexistencia de personal de planta y velar "
            "por la autonomía técnica sin subordinación laboral (Decreto 1082 de 2015).",
            (),
        )

    tipos_ant = {a.tipo.strip().lower() for a in expediente.antecedentes}
    if expediente.adjudicatario.strip() and "redam" not in tipos_ant:
        yield hallazgo(
            LG_21,
            Severidad.INFORMATIVA,
            f"No figura constancia del Registro de Deudores Alimentarios Morosos (REDAM) para "
            f"{expediente.adjudicatario} o su representante legal.",
            "Verificar e incorporar el certificado REDAM vigente antes de suscribir, modificar "
            "o pagar el contrato (artículo 6 de la Ley 2097 de 2021).",
            (),
            Certeza.SIN_VERIFICAR,
        )
    if (
        any(palabra in objeto_clave.split() for palabra in _PALABRAS_MENORES)
        and "delitos_sexuales" not in tipos_ant
    ):
        yield hallazgo(
            LG_21,
            Severidad.MEDIA,
            "El objeto contractual involucra población infantil o juvenil y no consta consulta "
            "de inhabilidades por delitos sexuales (Ley 1918 de 2018).",
            "Exigir y adjuntar la verificación de inhabilidad por delitos sexuales contra "
            "menores respecto del personal vinculado a la ejecución.",
            (),
            Certeza.SIN_VERIFICAR,
        )
    if (
        contexto.informe is not None
        and contexto.informe.seguridad_social
        and _es_persona_juridica(expediente)
        and not any("PARAFISCAL" in clave_rotulo(a.conceptos) for a in contexto.informe.seguridad_social)
    ):
        yield hallazgo(
            LG_21,
            Severidad.INFORMATIVA,
            "El contratista es persona jurídica y la relación de seguridad social no registra "
            "expresamente aportes parafiscales ni certificación de seis meses.",
            "Verificar certificación de aportes a seguridad social y parafiscales de los últimos "
            "seis meses firmada por revisor fiscal o representante legal (Ley 789 de 2002).",
            (),
            Certeza.SIN_VERIFICAR,
        )


LG_21 = DefinicionRegla(
    identificador="LG-21",
    perspectiva=Perspectiva.LEGAL,
    titulo="Controles especiales y requisitos de modalidad",
    fundamento=(
        "Ley 1150 de 2007, artículo 2, numeral 4, Ley 996 de 2005, Ley 2097 de 2021 y "
        "Decreto 1082 de 2015: causal directa, REDAM, parafiscales y autonomía."
    ),
    evaluador=lg_21_reglas_especiales_modalidad,
)


# --------------------------------------------------------------------------------------
# LG-22
# --------------------------------------------------------------------------------------


def lg_22_proteccion_datos_y_cierre(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa protección de datos personales, requisitos bancarios de giro y cierre."""
    expediente = contexto.expediente
    informe = contexto.informe
    presentes = expediente.tipos_presentes()

    for factura in expediente.facturas:
        if not factura.cufe.strip():
            yield hallazgo(
                LG_22,
                Severidad.INFORMATIVA,
                f"La factura o cuenta {factura.numero} no registra CUFE legible en el documento.",
                "Validar la autenticidad del CUFE ante la DIAN o confirmar si corresponde a "
                "documento equivalente de sujeto no obligado a facturar.",
                evidencia_de(factura.origen, f"Factura {factura.numero}"),
                Certeza.SIN_VERIFICAR,
            )

    if (
        informe is not None
        and informe.avance_financiero
        and TipoDocumento.CERTIFICACION_BANCARIA not in presentes
    ):
        yield hallazgo(
            LG_22,
            Severidad.MEDIA,
            "El informe reporta pagos en ejecución sin certificación bancaria vigente del "
            "contratista adjunta en el expediente.",
            "Incorporar la certificación bancaria actualizada y verificar coincidencia con la "
            "cuenta registrada en el SIIF Nación antes del desembolso.",
            (),
            Certeza.SIN_VERIFICAR,
        )

    contiene_datos_personales = bool(
        presentes & {TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL, TipoDocumento.ANTECEDENTES}
    )
    if (
        contiene_datos_personales
        and informe is not None
        and informe.clasificacion is Clasificacion.PUBLICA
    ):
        yield hallazgo(
            LG_22,
            Severidad.INFORMATIVA,
            "El expediente contiene planillas PILA o antecedentes con datos personales mientras "
            "el informe está marcado únicamente como información pública.",
            "Verificar si las planillas detallan incapacidades, salarios o datos sensibles para "
            "protegerlos antes de publicar en el SECOP II (Ley 1581 de 2012 y Ley 1712 de 2014).",
            (),
        )

    fin = (
        a_fecha(informe.fecha_terminacion.valor) if informe is not None else None
    ) or expediente.fecha_terminacion
    if (
        fin is not None
        and contexto.fecha_analisis > fin
        and TipoDocumento.CERTIFICADO_REPOSITORIO not in presentes
    ):
        yield hallazgo(
            LG_22,
            Severidad.INFORMATIVA,
            "El contrato superó su fecha de terminación sin certificado de repositorio archivístico "
            "en el expediente.",
            "Incorporar el certificado de repositorio de datos y verificar el expediente completo "
            "en el SECOP II para archivo definitivo (Ley 594 de 2000).",
            (),
        )


LG_22 = DefinicionRegla(
    identificador="LG-22",
    perspectiva=Perspectiva.LEGAL,
    titulo="Protección de datos, giro y archivo documental",
    fundamento=(
        "Ley 1581 de 2012, artículo 4, Decreto 358 de 2020 y Ley 594 de 2000: protección de "
        "datos personales, soportes bancarios de desembolso y archivo contractual."
    ),
    evaluador=lg_22_proteccion_datos_y_cierre,
)


REGLAS_LEGALES: tuple[DefinicionRegla, ...] = (
    LG_01,
    LG_02,
    LG_03,
    LG_04,
    LG_05,
    LG_06,
    LG_07,
    LG_08,
    LG_09,
    LG_10,
    LG_11,
    LG_12,
    LG_13,
    LG_14,
    LG_15,
    LG_16,
    LG_17,
    LG_18,
    LG_19,
    LG_20,
    LG_21,
    LG_22,
)
