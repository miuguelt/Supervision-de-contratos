"""Fuentes documentales del informe de supervisión.

Responde a la pregunta que el supervisor se hace frente a cada campo vacío: ¿de qué
documento sale este dato, quién lo expide y dónde lo consigo? El catálogo es dominio puro:
describe las fuentes y calcula, para un expediente dado, cuáles están y cuáles faltan.

Las rutas de consulta se escriben como las ve el supervisor en cada plataforma. Si una
plataforma cambia su menú, se actualiza aquí y en ningún otro lugar.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.dominio.modelos import EstadoResaltado, Expediente, InformeSupervision, TipoDocumento
from app.dominio.normalizacion import a_fecha


class Etapa(str, Enum):
    """Momento del proceso en que el documento existe."""

    PRECONTRACTUAL = "precontractual"
    CONTRACTUAL = "contractual"
    EJECUCION = "ejecucion"


NOMBRE_ETAPA = {
    Etapa.PRECONTRACTUAL: "Etapa precontractual",
    Etapa.CONTRACTUAL: "Celebración del contrato",
    Etapa.EJECUCION: "Ejecución del contrato",
}

# Secciones del formato que no son campos de la tabla de aspectos generales.
SECCION_GARANTIAS = "Garantías contractuales"
SECCION_OBLIGACIONES = "Ejecución contractual (obligaciones)"
SECCION_SIGA = "Obligaciones del sistema integrado de gestión"
SECCION_AVANCE = "Avance financiero del contrato"
SECCION_SEGURIDAD_SOCIAL = "Relación de pagos de seguridad social"
SECCION_ANTECEDENTES = "Certificación de antecedentes del contratista"


@dataclass(frozen=True)
class FuenteDocumental:
    """Documento que alimenta el informe, con quién lo expide y dónde se consigue."""

    tipo: TipoDocumento
    nombre: str
    etapa: Etapa
    expide: str
    donde: str
    campos: tuple[str, ...]
    obligatorio_para_informe: bool = True


@dataclass(frozen=True)
class EstadoFuente:
    """Situación de una fuente frente a un expediente concreto."""

    fuente: FuenteDocumental
    presente: bool
    campos_pendientes: tuple[str, ...]


CATALOGO_FUENTES: tuple[FuenteDocumental, ...] = (
    FuenteDocumental(
        tipo=TipoDocumento.EXPORTACION_SECOP,
        nombre="Exportación del proceso en el SECOP II",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Colombia Compra Eficiente, plataforma SECOP II",
        donde=(
            "SECOP II › Búsqueda pública › número del proceso › botón «Imprimir» o "
            "«Descargar», que guarda la ficha completa del proceso en PDF."
        ),
        campos=("OBJETO", "LUGAR DE EJECUCIÓN", "PLAZO INICIAL DEL CONTRATO"),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.ESTUDIOS_PREVIOS,
        nombre="Estudios previos (GCCON-F-046)",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Área solicitante y Grupo de Gestión Contractual del Centro",
        donde=(
            "SECOP II › proceso › pestaña «Documentos del proceso», archivo de estudios "
            "previos; o la carpeta del expediente en el Grupo de Gestión Contractual."
        ),
        campos=("OBJETO", "FORMA DE PAGO", "PLAZO INICIAL DEL CONTRATO", SECCION_OBLIGACIONES),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.ESTUDIO_MERCADO,
        nombre="Estudio de mercado",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Área solicitante del Centro",
        donde="SECOP II › proceso › «Documentos del proceso», archivo del estudio de mercado.",
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.COTIZACION,
        nombre="Cotizaciones de los proveedores",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Proveedores que respondieron la solicitud de cotización",
        donde="SECOP II › proceso › «Documentos del proceso», archivos de cotización.",
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.ANALISIS_SECTOR,
        nombre="Análisis del sector",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Área solicitante del Centro",
        donde="SECOP II › proceso › «Documentos del proceso», archivo del análisis del sector.",
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.MATRIZ_RIESGOS,
        nombre="Matriz de riesgos",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Comité estructurador del proceso",
        donde="SECOP II › proceso › «Documentos del proceso», archivo de la matriz de riesgos.",
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.INVITACION_PUBLICA,
        nombre="Invitación pública (GCCON-F-023)",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Grupo de Gestión Contractual del Centro",
        donde="SECOP II › proceso › «Documentos del proceso», archivo de la invitación.",
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.CDP,
        nombre="Certificado de disponibilidad presupuestal",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Coordinación de presupuesto del Centro, en el SIIF Nación",
        donde=(
            "SIIF Nación › Gestión de gastos › Certificado de disponibilidad presupuestal › "
            "consulta por número; también va adjunto en «Documentos del proceso» del SECOP II."
        ),
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.INFORME_EVALUACION,
        nombre="Informe de evaluación y recomendación de adjudicación",
        etapa=Etapa.PRECONTRACTUAL,
        expide="Comité evaluador del proceso",
        donde="SECOP II › proceso › «Informes de selección», informe de evaluación consolidado.",
        campos=("CONTRATISTA", "CC O NIT"),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.CONTRATO,
        nombre="Contrato firmado",
        etapa=Etapa.CONTRACTUAL,
        expide="Ordenador del gasto del Centro y el contratista, en el SECOP II",
        donde=(
            "SECOP II › contrato › «Ítem 5. Contract Document» y «Ítem 4. Attestation Documents» "
            "(identificador CO1.PCCNTR.…): descargar el contrato firmado electrónicamente."
        ),
        campos=(
            "CONTRATO NRO.",
            "FECHA DE SUSCRIPCIÓN",
            "CONTRATISTA",
            "CC O NIT",
            "VALOR INICIAL DEL CONTRATO",
            "VALOR ACTUAL DEL CONTRATO",
            "PLAZO INICIAL DEL CONTRATO",
            "FORMA DE PAGO",
        ),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.CARTA_ACEPTACION,
        nombre="Carta de aceptación de la oferta (GCCON-F-083)",
        etapa=Etapa.CONTRACTUAL,
        expide="Ordenador del gasto del Centro",
        donde=(
            "SECOP II › proceso › «Informes de selección» o «Documentos del proceso», "
            "carta de aceptación firmada; en la mínima cuantía hace las veces de contrato "
            "junto con el clausulado anexo."
        ),
        campos=("CONTRATISTA", "CC O NIT", "OBJETO"),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.REGISTRO_PRESUPUESTAL,
        nombre="Registro presupuestal del compromiso",
        etapa=Etapa.CONTRACTUAL,
        expide="Coordinación de presupuesto del Centro, en el SIIF Nación",
        donde=(
            "SIIF Nación › Gestión de gastos › Registro presupuestal del compromiso; también "
            "se consulta en SECOP II › contrato › «Ítem 6. Budget Information»."
        ),
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.ACTA_INICIO,
        nombre="Acta de inicio",
        etapa=Etapa.CONTRACTUAL,
        expide="Supervisor del contrato y contratista",
        donde=(
            "SECOP II › contrato › «Ítem 7. Contract Execution» › documentos; o el archivo "
            "del supervisor si el acta se firmó por fuera de la plataforma."
        ),
        campos=("FECHA DE INICIO", "FECHA DE TERMINACIÓN"),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.POLIZA,
        nombre="Pólizas de garantía y su aprobación",
        etapa=Etapa.CONTRACTUAL,
        expide="Aseguradora del contratista; la aprobación la registra el Centro",
        donde=(
            "SECOP II › contrato › «Ítem 2. Conditions › Garantías del proveedor › Detalle», "
            "donde aparecen la póliza, sus amparos y la fecha de aprobación. La póliza original "
            "la entrega el contratista."
        ),
        campos=(SECCION_GARANTIAS,),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.APROBACION_GARANTIA,
        nombre="Aprobación electrónica de garantías",
        etapa=Etapa.CONTRACTUAL,
        expide="Ordenador del gasto o funcionario competente en el SECOP II",
        donde=(
            "SECOP II › contrato › «Ítem 2. Conditions › Garantías del proveedor › Detalle», "
            "con la fecha de aprobación de la póliza."
        ),
        campos=(SECCION_GARANTIAS,),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.FACTURA,
        nombre="Facturas electrónicas del periodo",
        etapa=Etapa.EJECUCION,
        expide="El contratista; la DIAN las valida",
        donde=(
            "Las radica el contratista ante el supervisor y en SECOP II › contrato › "
            "«Ítem 7. Contract Execution»; su validez se consulta en la DIAN con el CUFE."
        ),
        campos=(SECCION_AVANCE,),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
        nombre="Planilla de pago de seguridad social (PILA)",
        etapa=Etapa.EJECUCION,
        expide="Operador de información PILA, a nombre del contratista",
        donde=(
            "La entrega el contratista con cada cuenta de cobro y en SECOP II › contrato › "
            "«Ítem 7. Contract Execution»; se verifica en el operador PILA con el número."
        ),
        campos=(SECCION_SEGURIDAD_SOCIAL,),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.ANTECEDENTES,
        nombre="Certificados de antecedentes y consultas del contratista",
        etapa=Etapa.EJECUCION,
        expide=(
            "Contraloría General (fiscales), Procuraduría General (disciplinarios), Policía "
            "Nacional (judiciales, RNMC y delitos sexuales) y MinTIC (REDAM)"
        ),
        donde=(
            "Portales en línea de cada entidad por cédula o NIT vigentes a la fecha de cada "
            "informe o pago, o SECOP II › contrato › «Ítem 4. Attestation Documents»."
        ),
        campos=(SECCION_ANTECEDENTES,),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.ACTA_RECIBO,
        nombre="Acta de recibo a satisfacción e informe del contratista",
        etapa=Etapa.EJECUCION,
        expide="Supervisor del contrato, con el informe de actividades del contratista",
        donde=(
            "Archivo del supervisor; se publica en SECOP II › contrato › «Ítem 7. Contract "
            "Execution» junto con la cuenta de cobro y «Ítem 9. Non-Compliances»."
        ),
        campos=(SECCION_OBLIGACIONES, SECCION_SIGA, "PERIODO DEL INFORME"),
    ),
    FuenteDocumental(
        tipo=TipoDocumento.INFORME_CONTRATISTA,
        nombre="Informe periódico de actividades del contratista",
        etapa=Etapa.EJECUCION,
        expide="El contratista durante la ejecución contractual",
        donde=(
            "SECOP II › contrato › «Ítem 7. Contract Execution» › informe de actividades "
            "radicado por el contratista ante el supervisor."
        ),
        campos=(SECCION_OBLIGACIONES, SECCION_SIGA),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.CERTIFICACION_BANCARIA,
        nombre="Certificación bancaria del contratista",
        etapa=Etapa.EJECUCION,
        expide="Entidad financiera titular de la cuenta del contratista",
        donde=(
            "SECOP II › contrato › «Ítem 4. Attestation Documents» o documentos de pago "
            "radicados por el contratista ante la supervisión."
        ),
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.SOPORTE_SST_AMBIENTAL,
        nombre="Soportes de seguridad y salud en el trabajo y gestión ambiental",
        etapa=Etapa.EJECUCION,
        expide="El contratista y su administradora de riesgos laborales",
        donde=(
            "SECOP II › contrato › «Ítem 7. Contract Execution» › anexos de seguridad y salud "
            "en el trabajo, ARL y gestión ambiental."
        ),
        campos=(SECCION_SIGA,),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.MODIFICACION_CONTRATO,
        nombre="Modificaciones, prórrogas o adiciones del contrato",
        etapa=Etapa.EJECUCION,
        expide="Ordenador del gasto del Centro y el contratista, en el SECOP II",
        donde=(
            "SECOP II › contrato › «Ítem 8. Contract Versions» › historial de versiones y "
            "modificaciones aprobadas del contrato."
        ),
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.DESIGNACION_SUPERVISOR,
        nombre="Designación del supervisor del contrato (GCCON-F-032)",
        etapa=Etapa.CONTRACTUAL,
        expide="Ordenador del gasto del Centro de Formación",
        donde=(
            "Carpeta contractual o correo institucional de notificación de supervisión del "
            "ordenador del gasto en el formato oficial GCCON-F-032."
        ),
        campos=(),
        obligatorio_para_informe=False,
    ),
    FuenteDocumental(
        tipo=TipoDocumento.ACTA_LIQUIDACION,
        nombre="Acta o acto de liquidación del contrato",
        etapa=Etapa.EJECUCION,
        expide="Ordenador del gasto, supervisor del contrato y contratista",
        donde=(
            "SECOP II › contrato › sección de liquidación o cierre del expediente "
            "contractual, junto con la liberación de saldos en el SIIF Nación."
        ),
        campos=(),
        obligatorio_para_informe=False,
    ),
)

# Campos que el supervisor diligencia por sí mismo, sin documento externo.
CAMPOS_DEL_SUPERVISOR = ("CONTRATANTE", "PRÓRROGA NRO.", "ADICIÓN NRO.", "INFORME DE SUPERVISIÓN NRO.")


def fuente_de_campo(rotulo: str) -> FuenteDocumental | None:
    """Primera fuente del catálogo que alimenta ese campo o sección del informe.

    Se prefiere la fuente de la etapa más avanzada, porque es la que trae el dato vigente:
    el plazo del contrato firmado manda sobre el plazo de los estudios previos.
    """
    candidatas = [fuente for fuente in CATALOGO_FUENTES if rotulo in fuente.campos]
    if not candidatas:
        return None
    orden = list(Etapa)
    return max(candidatas, key=lambda fuente: orden.index(fuente.etapa))


def cobertura(
    expediente: Expediente, informe: InformeSupervision | None = None
) -> tuple[EstadoFuente, ...]:
    """Qué fuentes del catálogo están en el expediente y qué campos dejan pendientes.

    Un campo cuenta como pendiente por una fuente ausente solo si el informe todavía no lo
    tiene diligenciado: si el supervisor ya lo escribió a mano, la fuente deja de bloquear.
    """
    presentes = expediente.tipos_presentes()
    pendientes_generales = set(informe.pendientes()) if informe is not None else None
    secciones_vacias = _secciones_vacias(informe, expediente)
    estados: list[EstadoFuente] = []
    for fuente in CATALOGO_FUENTES:
        presente = fuente.tipo in presentes
        if presente:
            faltan: tuple[str, ...] = ()
        else:
            faltan = tuple(
                campo
                for campo in fuente.campos
                if pendientes_generales is None
                or campo in pendientes_generales
                or campo in secciones_vacias
            )
        estados.append(EstadoFuente(fuente=fuente, presente=presente, campos_pendientes=faltan))
    return tuple(estados)


def _secciones_vacias(
    informe: InformeSupervision | None, expediente: Expediente | None = None
) -> frozenset[str]:
    if informe is None:
        return frozenset()
    vacias: set[str] = set()

    # Antecedentes y sistema de gestión traen texto predeterminado en el formato, así que solo
    # se consideran cubiertos cuando hay cuatro tipos verificados con fecha o soportes reales.
    tipos_antecedentes = (
        {
            a.tipo.strip().lower()
            for a in expediente.antecedentes
            if a.tipo.strip() and a.fecha is not None
        }
        if expediente is not None
        else set()
    )
    antecedentes_informe_con_fecha = sum(
        1 for linea in informe.antecedentes_verificados if a_fecha(linea) is not None
    )
    if len(tipos_antecedentes) < 4 and antecedentes_informe_con_fecha < 4:
        vacias.add(SECCION_ANTECEDENTES)

    presentes = expediente.tipos_presentes() if expediente is not None else frozenset()
    soportes = expediente.soportes_ejecucion if expediente is not None else ()
    siga_cubierto = any(
        s.items_siga
        or s.tipo_documento in (TipoDocumento.INFORME_CONTRATISTA, TipoDocumento.ACTA_RECIBO)
        for s in soportes
    ) or bool(
        presentes & {TipoDocumento.INFORME_CONTRATISTA, TipoDocumento.ACTA_RECIBO}
    )
    if not siga_cubierto:
        vacias.add(SECCION_SIGA)

    # La exportación del contrato alcanza para la aseguradora y los amparos, pero no para el
    # número de la póliza: sin él la sección sigue incompleta y la póliza se sigue pidiendo.
    if not informe.garantias or any(not g.numero_poliza.strip() for g in informe.garantias):
        vacias.add(SECCION_GARANTIAS)
    if not any(
        o.actividad.strip() and o.resaltado is EstadoResaltado.NINGUNO
        for o in informe.obligaciones
    ):
        vacias.add(SECCION_OBLIGACIONES)
    if not informe.avance_financiero:
        vacias.add(SECCION_AVANCE)
    if not informe.seguridad_social:
        vacias.add(SECCION_SEGURIDAD_SOCIAL)
    return frozenset(vacias)


def faltantes(estados: tuple[EstadoFuente, ...]) -> tuple[EstadoFuente, ...]:
    """Fuentes obligatorias ausentes que todavía dejan campos del informe sin dato."""
    return tuple(
        estado
        for estado in estados
        if not estado.presente
        and estado.fuente.obligatorio_para_informe
        and estado.campos_pendientes
    )
