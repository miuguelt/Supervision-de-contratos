"""Modelos del dominio.

Estructuras puras, sin entrada ni salida. Representan el expediente contractual, el
informe de supervisión GCCON-F-031 y los hallazgos del análisis. Los montos usan
``Decimal`` porque un peso de diferencia en un informe de supervisión es un error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

# --------------------------------------------------------------------------------------
# Enumeraciones
# --------------------------------------------------------------------------------------


class Perspectiva(str, Enum):
    """Mirada desde la que se evalúa el expediente."""

    LEGAL = "legal"
    INGENIERIA = "ingenieria"
    PRECIOS = "precios"
    FINANCIERA = "financiera"


class Severidad(str, Enum):
    """Gravedad del hallazgo.

    ``ALTA`` impide firmar el informe o autorizar el pago sin aclaración previa.
    ``MEDIA`` exige corrección documental. ``INFORMATIVA`` deja constancia.
    """

    ALTA = "alta"
    MEDIA = "media"
    INFORMATIVA = "informativa"


class Certeza(str, Enum):
    """Respaldo del hallazgo.

    ``VERIFICADO`` sale de un dato presente en el expediente o de una fuente externa que
    respondió y confirmó. ``SIN_VERIFICAR`` cubre todo lo demás: la fuente no respondió,
    no se consultó, respondió sin registro o respondió con datos rezagados. Nunca se
    reemplaza un dato que no se pudo verificar por un valor supuesto.

    Esta enumeración responde si el hallazgo está respaldado. De qué fuente, cuándo y con
    qué frescura responde ``ConsultaExterna``, que es donde vive la trazabilidad.
    """

    VERIFICADO = "verificado"
    SIN_VERIFICAR = "sin_verificar"


class TipoOrigen(str, Enum):
    """Clase de respaldo al que apunta un ``Origen``."""

    DOCUMENTO = "documento"
    FUENTE_WEB = "fuente_web"


class EstadoConsulta(str, Enum):
    """Resultado de preguntarle algo a una fuente pública.

    ``SIN_COINCIDENCIA`` es el estado que más importa distinguir: la fuente respondió bien y
    no trajo ningún registro para lo que se preguntó. Eso no prueba que el registro no
    exista, así que no puede leerse ni escribirse como una ausencia confirmada.
    """

    NO_CONSULTADO = "no_consultado"
    SIN_RESPUESTA = "sin_respuesta"
    SIN_COINCIDENCIA = "sin_coincidencia"
    CONFIRMADO = "confirmado"
    REZAGADO = "rezagado"


class MotivoFallo(str, Enum):
    """Por qué una consulta no dejó un dato utilizable."""

    NINGUNO = "ninguno"
    TIEMPO_ESPERA = "tiempo_espera"
    SIN_CONEXION = "sin_conexion"
    LIMITE_TASA = "limite_tasa"
    ERROR_SERVIDOR = "error_servidor"
    PETICION_RECHAZADA = "peticion_rechazada"
    RESPUESTA_ILEGIBLE = "respuesta_ilegible"
    SIN_IDENTIFICADOR = "sin_identificador"
    DESHABILITADA = "deshabilitada"
    DESCONOCIDO = "desconocido"


class TipoDocumento(str, Enum):
    """Tipos de documento que componen un expediente del Centro."""

    COMITE_ESTRUCTURADOR = "comite_estructurador"
    SOLICITUD_CONTRATACION = "solicitud_contratacion"
    ESTUDIOS_PREVIOS = "estudios_previos"
    SOLICITUD_ESTUDIO_MERCADO = "solicitud_estudio_mercado"
    CONSTANCIA_PUBLICACION = "constancia_publicacion"
    COTIZACION = "cotizacion"
    ESTUDIO_MERCADO = "estudio_mercado"
    ANALISIS_SECTOR = "analisis_sector"
    MATRIZ_RIESGOS = "matriz_riesgos"
    INVITACION_PUBLICA = "invitacion_publica"
    CERTIFICADO_PAA = "certificado_paa"
    CERTIFICADO_INEXISTENCIA = "certificado_inexistencia"
    CDP = "cdp"
    INFORME_EVALUACION = "informe_evaluacion"
    EXPORTACION_SECOP = "exportacion_secop"
    COMITE_EVALUADOR = "comite_evaluador"
    CONTRATO = "contrato"
    # En la mínima cuantía no hay minuta: la carta de aceptación de la oferta, el clausulado
    # anexo y los estudios previos conforman el contrato (Decreto 1082 de 2015, numeral 7 del
    # artículo 2.2.1.2.1.5.2).
    CARTA_ACEPTACION = "carta_aceptacion"
    REGISTRO_PRESUPUESTAL = "registro_presupuestal"
    CERTIFICADO_REPOSITORIO = "certificado_repositorio"
    POLIZA = "poliza"
    APROBACION_GARANTIA = "aprobacion_garantia"
    FACTURA = "factura"
    PLANILLA_SEGURIDAD_SOCIAL = "planilla_seguridad_social"
    CERTIFICACION_SEGURIDAD_SOCIAL = "certificacion_seguridad_social"
    NOTA_ENTRADA_ALMACEN = "nota_entrada_almacen"
    ACTA_RECIBO = "acta_recibo"
    INFORME_CONTRATISTA = "informe_contratista"
    ACTA_INICIO = "acta_inicio"
    ANTECEDENTES = "antecedentes"
    CERTIFICACION_BANCARIA = "certificacion_bancaria"
    RUT = "rut"
    SOPORTE_SST_AMBIENTAL = "soporte_sst_ambiental"
    MODIFICACION_CONTRATO = "modificacion_contrato"
    DESIGNACION_SUPERVISOR = "designacion_supervisor"
    ACTA_LIQUIDACION = "acta_liquidacion"
    DESCONOCIDO = "desconocido"


class ModalidadSeleccion(str, Enum):
    """Modalidades de selección previstas en la Ley 1150 de 2007."""

    MINIMA_CUANTIA = "minima_cuantia"
    SELECCION_ABREVIADA = "seleccion_abreviada"
    LICITACION_PUBLICA = "licitacion_publica"
    CONCURSO_MERITOS = "concurso_meritos"
    CONTRATACION_DIRECTA = "contratacion_directa"
    REGIMEN_ESPECIAL = "regimen_especial"
    DESCONOCIDA = "desconocida"


class GrupoObligacion(str, Enum):
    """Agrupación de obligaciones según los estudios previos GCCON-F-046."""

    GENERAL = "general"
    ESPECIFICA = "especifica"
    SEGURIDAD_SALUD = "seguridad_salud"
    AMBIENTAL = "ambiental"
    SIGA = "siga"


class Clasificacion(str, Enum):
    """Clasificación de la información según la Ley 1712 de 2014.

    ``NO_MARCADA`` existe porque el formato llega sin marcar con frecuencia y el sistema no
    debe elegir por el supervisor: se reporta como campo pendiente.
    """

    NO_MARCADA = "no_marcada"
    PUBLICA = "publica"
    PUBLICA_CLASIFICADA = "publica_clasificada"
    PUBLICA_RESERVADA = "publica_reservada"


class EstadoResaltado(str, Enum):
    """Nivel visual de revisión en el borrador del informe de supervisión.

    ``NINGUNO`` corresponde a datos verificados o confirmados por el supervisor.
    ``POR_CONFIRMAR`` resalta en amarillo redacciones borrador sugeridas.
    ``ELIMINAR_EJEMPLO`` resalta en turquesa textos heredados del formato ejemplo
    o cláusulas excluidas que conviene depurar o retirar.
    """

    NINGUNO = "ninguno"
    POR_CONFIRMAR = "por_confirmar"
    ELIMINAR_EJEMPLO = "eliminar_ejemplo"


class TipoModificacion(str, Enum):
    """Tipos de modificación contractual previstos en la gestión del SENA."""

    NINGUNA = "ninguna"
    ADICION_VALOR = "adicion_valor"
    PRORROGA_PLAZO = "prorroga_plazo"
    ADICION_Y_PRORROGA = "adicion_y_prorroga"
    COMPENSACION_REDUCCION = "compensacion_reduccion"
    SUSPENSION_REINICIO = "suspension_reinicio"
    MODIFICACION_ADMINISTRATIVA = "modificacion_administrativa"


class EstadoTramiteModificacion(str, Enum):
    """Momento del trámite modificatorio reflejado en el informe de supervisión.

    ``SOLICITUD_PREVIA`` sustenta y autoriza la modificación antes del otrosí (conserva
    adición/prórroga vigentes en N/A y el valor actual sin modificar, ajustando la
    certificación para autorizar el trámite). ``FORMALIZADA`` refleja una modificación ya
    perfeccionada en SECOP II.
    """

    SOLICITUD_PREVIA = "solicitud_previa"
    FORMALIZADA = "formalizada"


class CategoriaAdvertencia(str, Enum):
    """Origen temático de una advertencia registrada en la Sección 7."""

    PARSEO = "parseo"
    TOPE_LEGAL = "tope_legal"
    PRESUPUESTO = "presupuesto"
    PRECIO = "precio"
    REDONDEO = "redondeo"
    DUPLICIDAD = "duplicidad"
    FACTURACION = "facturacion"
    PLAZO = "plazo"
    GARANTIA = "garantia"


class EstadoAdvertencia(str, Enum):
    """Qué hizo el supervisor con una advertencia de la modificación contractual.

    ``VIGENTE`` es la advertencia que sigue sin resolverse. ``ATENDIDA`` la marca el
    supervisor cuando corrigió el dato que la originó. ``ACEPTADA`` la deja constar con una
    nota motivada: el informe la cita en lugar de ocultarla.
    """

    VIGENTE = "vigente"
    ATENDIDA = "atendida"
    ACEPTADA = "aceptada"


class TipoFuenteModificacion(str, Enum):
    """Qué papel cumple un archivo registrado en la bitácora de la modificación."""

    SOLICITUD = "solicitud"
    FACTURA = "factura"
    COTIZACION = "cotizacion"
    SOPORTE = "soporte"
    DOCUMENTO = "documento"


class AccionBitacora(str, Enum):
    """Movimiento que origina un asiento en la bitácora de la Sección 7."""

    ITEMS_CARGADOS = "items_cargados"
    SOPORTE_AGREGADO = "soporte_agregado"
    SOPORTE_ELIMINADO = "soporte_eliminado"
    DOCUMENTO_AGREGADO = "documento_agregado"
    MODIFICACION_APLICADA = "modificacion_aplicada"
    ADVERTENCIA_RESUELTA = "advertencia_resuelta"


class EstadoElementoEntrega(str, Enum):
    """Estado de verificación física de un elemento constitutivo del contrato."""

    PENDIENTE = "pendiente"
    PARCIAL = "parcial"
    RECIBIDO = "recibido"


class EstadoRecibidaEntrega(str, Enum):
    """Estado del ciclo de vida de una recibida parcial o total."""

    EN_CURSO = "en_curso"
    FINALIZADA = "finalizada"
    ANULADA = "anulada"


# --------------------------------------------------------------------------------------
# Trazabilidad
# --------------------------------------------------------------------------------------


NOMBRE_MODALIDAD: dict["ModalidadSeleccion", str] = {}


def nombre_modalidad(modalidad: "ModalidadSeleccion") -> str:
    """Nombre de la modalidad tal como se escribe en un documento."""
    return NOMBRE_MODALIDAD.get(modalidad, modalidad.value.replace("_", " "))


FRASE_ESTADO_CONSULTA: dict[EstadoConsulta, str] = {
    EstadoConsulta.NO_CONSULTADO: "no se consultó",
    EstadoConsulta.SIN_RESPUESTA: "no respondió",
    EstadoConsulta.SIN_COINCIDENCIA: "sin registro para lo consultado",
    EstadoConsulta.CONFIRMADO: "confirmada",
    EstadoConsulta.REZAGADO: "confirmada con datos rezagados",
}

FRASE_MOTIVO_FALLO: dict[MotivoFallo, str] = {
    MotivoFallo.NINGUNO: "",
    MotivoFallo.TIEMPO_ESPERA: "se agotó el tiempo de espera",
    MotivoFallo.SIN_CONEXION: "no hubo conexión",
    MotivoFallo.LIMITE_TASA: "la fuente limitó el tráfico",
    MotivoFallo.ERROR_SERVIDOR: "la fuente respondió con error",
    MotivoFallo.PETICION_RECHAZADA: "la fuente rechazó la consulta",
    MotivoFallo.RESPUESTA_ILEGIBLE: "la respuesta no se pudo interpretar",
    MotivoFallo.SIN_IDENTIFICADOR: "falta el identificador para consultarla",
    MotivoFallo.DESHABILITADA: "la fuente está deshabilitada en la configuración",
    MotivoFallo.DESCONOCIDO: "no se pudo determinar la causa",
}


@dataclass(frozen=True)
class ConsultaExterna:
    """Sello de una consulta a una fuente pública.

    Existe una por petición, haya traído un dato o no. La que no trajo nada es justamente la
    que hay que constar: sin ella, la ausencia de hallazgos se lee como que se verificó.

    ``detalle`` guarda el texto crudo del error para la interfaz y el registro técnico. No se
    imprime en el informe ni en el anexo: un mensaje de la librería de red no es redacción
    para un documento que se firma.
    """

    fuente: str
    dataset: str = ""
    url: str = ""
    criterio: str = ""
    momento: datetime | None = None
    estado: EstadoConsulta = EstadoConsulta.NO_CONSULTADO
    codigo_http: int | None = None
    motivo: MotivoFallo = MotivoFallo.NINGUNO
    detalle: str = ""
    filas: int = 0
    verdad_del_conjunto: datetime | None = None
    campos: tuple[str, ...] = ()
    intentos: int = 1
    desde_cache: bool = False

    def rotulo(self) -> str:
        """Línea legible de la consulta, apta para un documento."""
        encabezado = self.fuente
        if self.dataset:
            encabezado = f"{self.fuente} ({self.dataset})"
        partes = [encabezado, self._frase_del_estado()]
        if self.momento is not None:
            partes.append(f"consultado el {self.momento:%d/%m/%Y a las %H:%M}")
        if self.verdad_del_conjunto is not None:
            partes.append(f"conjunto actualizado el {self.verdad_del_conjunto:%d/%m/%Y}")
        return " · ".join(partes)

    def _frase_del_estado(self) -> str:
        frase = FRASE_ESTADO_CONSULTA[self.estado]
        if self.estado is EstadoConsulta.SIN_RESPUESTA and self.codigo_http is not None:
            return f"{frase}: HTTP {self.codigo_http}"
        if self.estado is EstadoConsulta.NO_CONSULTADO and self.motivo is not MotivoFallo.NINGUNO:
            return f"{frase}: {FRASE_MOTIVO_FALLO[self.motivo]}"
        return frase

    def rezago_dias(self, hasta: date) -> int | None:
        """Días entre el corte del conjunto y la fecha dada, o ``None`` si no se sabe."""
        if self.verdad_del_conjunto is None:
            return None
        return max(0, (hasta - self.verdad_del_conjunto.date()).days)

    def trajo_datos(self) -> bool:
        """Indica si la consulta devolvió registros, aunque estén rezagados."""
        return self.estado in (EstadoConsulta.CONFIRMADO, EstadoConsulta.REZAGADO)


def certeza_de(estado: EstadoConsulta) -> Certeza:
    """Traduce el resultado de una consulta al respaldo que puede afirmar un hallazgo."""
    if estado is EstadoConsulta.CONFIRMADO:
        return Certeza.VERIFICADO
    return Certeza.SIN_VERIFICAR


@dataclass(frozen=True)
class Origen:
    """Lugar exacto de donde se tomó un dato: un documento del expediente o una fuente web."""

    documento: str
    pagina: int | None = None
    tipo: TipoOrigen = TipoOrigen.DOCUMENTO
    url: str = ""
    dataset: str = ""
    consultado_en: datetime | None = None

    def citar(self) -> str:
        if self.tipo is TipoOrigen.FUENTE_WEB:
            return self._citar_fuente_web()
        if self.pagina is None:
            return self.documento
        return f"{self.documento}, página {self.pagina}"

    def _citar_fuente_web(self) -> str:
        partes = [self.documento]
        if self.dataset:
            partes.append(self.dataset)
        if self.consultado_en is not None:
            partes.append(f"consultado el {self.consultado_en:%d/%m/%Y a las %H:%M}")
        return " · ".join(partes)


def origen_web(consulta: ConsultaExterna) -> Origen:
    """Convierte el sello de una consulta en el origen citable de un dato."""
    return Origen(
        documento=consulta.fuente,
        tipo=TipoOrigen.FUENTE_WEB,
        url=consulta.url,
        dataset=consulta.dataset,
        consultado_en=consulta.momento,
    )


@dataclass(frozen=True)
class Evidencia:
    """Fragmento citado que sustenta un hallazgo."""

    origen: Origen
    texto: str


@dataclass(frozen=True)
class Hallazgo:
    """Resultado de una regla de análisis."""

    regla: str
    perspectiva: Perspectiva
    severidad: Severidad
    titulo: str
    descripcion: str
    recomendacion: str
    fundamento: str = ""
    certeza: Certeza = Certeza.VERIFICADO
    evidencias: tuple[Evidencia, ...] = ()


@dataclass
class Campo:
    """Valor de un campo del informe junto con su procedencia."""

    valor: str = ""
    origen: Origen | None = None
    resaltado: EstadoResaltado = EstadoResaltado.NINGUNO

    @property
    def diligenciado(self) -> bool:
        return bool(self.valor.strip()) and self.resaltado is EstadoResaltado.NINGUNO


# --------------------------------------------------------------------------------------
# Precios
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Cotizacion:
    """Precio ofrecido por un proveedor para un ítem del estudio de mercado."""

    proveedor: str
    valor: Decimal
    nit: str | None = None
    fecha: date | None = None


@dataclass
class ItemPrecio:
    """Ítem del estudio de mercado o de la lista de artículos del proceso."""

    numero: int
    descripcion: str
    unidad: str = ""
    cantidad: Decimal = Decimal(1)
    cotizaciones: tuple[Cotizacion, ...] = ()
    promedio_declarado: Decimal | None = None
    unspsc: str | None = None
    valor_adjudicado: Decimal | None = None
    precio_unitario_adjudicado: Decimal | None = None
    origen: Origen | None = None

    @property
    def valores(self) -> tuple[Decimal, ...]:
        return tuple(c.valor for c in self.cotizaciones)


@dataclass(frozen=True)
class PrecioReferencia:
    """Precio hallado en una fuente externa para contrastar un ítem."""

    fuente: str
    descripcion: str
    valor: Decimal
    unidad: str = ""
    fecha: date | None = None
    enlace: str | None = None


# --------------------------------------------------------------------------------------
# Expediente precontractual
# --------------------------------------------------------------------------------------


@dataclass
class DocumentoExpediente:
    """Documento cargado por el supervisor."""

    nombre: str
    tipo: TipoDocumento = TipoDocumento.DESCONOCIDO
    paginas: int = 0
    ruta: str = ""
    codigo_formato: str | None = None
    tipo_confirmado_por_usuario: bool = False


@dataclass
class Proponente:
    """Oferente evaluado en el informe consolidado."""

    nombre: str
    nit: str | None = None
    evaluacion_juridica: str = ""
    evaluacion_tecnica: str = ""
    evaluacion_financiera: str = ""
    resultado: str = ""


@dataclass
class HitoCronograma:
    """Fecha del cronograma del proceso."""

    nombre: str
    fecha: date | None = None


@dataclass(frozen=True)
class AfectacionPresupuestal:
    """Línea «ítem para afectación de gasto» de un CDP o de un registro presupuestal."""

    dependencia: str = ""
    fuente: str = ""
    recurso: str = ""
    valor_inicial: Decimal | None = None
    saldo: Decimal | None = None
    posicion_gasto: str = ""
    situacion: str = ""
    valor_actual: Decimal | None = None


@dataclass
class CertificadoDisponibilidad:
    """Certificado de disponibilidad presupuestal."""

    numero: str = ""
    valor_total: Decimal | None = None
    valor_a_utilizar: Decimal | None = None
    saldo: Decimal | None = None
    rubro: str = ""
    estado: str = ""
    afectaciones: tuple[AfectacionPresupuestal, ...] = ()


@dataclass
class RegistroPresupuestal:
    """Registro presupuestal del compromiso, expedido en el SIIF Nación.

    Es el requisito de ejecución que convierte la disponibilidad del CDP en un compromiso a
    nombre del contratista. El clausulado del SENA lo exige junto con las garantías antes de
    iniciar, así que el informe de supervisión se apoya en él para afirmar que el contrato
    cuenta con respaldo presupuestal.
    """

    numero: str = ""
    fecha: date | None = None
    valor_inicial: Decimal | None = None
    valor_actual: Decimal | None = None
    saldo_por_obligar: Decimal | None = None
    estado: str = ""
    cdp_numero: str = ""
    tercero: str = ""
    nit_tercero: str = ""
    contrato: str = ""
    dependencia: str = ""
    fuente: str = ""
    lineas: tuple[AfectacionPresupuestal, ...] = ()
    banco: str = ""
    tipo_cuenta: str = ""
    numero_cuenta: str = ""
    ordenador_nombre: str = ""
    ordenador_cargo: str = ""
    # Cuándo se imprimió el reporte: distingue la versión vigente de una anterior del mismo RP.
    fecha_reporte: date | None = None


@dataclass(frozen=True)
class GarantiaExigida:
    """Amparo que el proceso exige constituir, con su porcentaje y vigencia."""

    amparo: str
    porcentaje: Decimal | None = None
    desde: date | None = None
    hasta: date | None = None
    meses_adicionales: int = 0


@dataclass
class Obligacion:
    """Fila de la tabla de ejecución contractual del informe."""

    numero: int
    texto: str
    grupo: GrupoObligacion = GrupoObligacion.GENERAL
    actividad: str = ""
    evidencia: str = ""
    origen: Origen | None = None
    resaltado: EstadoResaltado = EstadoResaltado.NINGUNO
    incluida: bool = True
    motivo_exclusion: str = ""


@dataclass
class Expediente:
    """Conjunto de documentos y datos del proceso de contratación."""

    numero_proceso: str = ""
    objeto: str = ""
    entidad: str = "Centro de Gestión Agroempresarial del Oriente"
    modalidad: ModalidadSeleccion = ModalidadSeleccion.DESCONOCIDA
    tipo_contrato: str = ""
    presupuesto_oficial: Decimal | None = None
    valor_adjudicado: Decimal | None = None
    adjudicatario: str = ""
    nit_adjudicatario: str = ""
    plazo_dias: int | None = None
    lugar_ejecucion: str = ""
    unspsc: tuple[str, ...] = ()
    # Etapa contractual: solo tienen valor cuando el expediente trae el contrato celebrado.
    numero_contrato: str = ""
    fecha_suscripcion: date | None = None
    fecha_inicio: date | None = None
    fecha_terminacion: date | None = None
    supervisor: str = ""
    garantias_constituidas: tuple["Garantia", ...] = ()
    documentos: tuple[DocumentoExpediente, ...] = ()
    items: tuple[ItemPrecio, ...] = ()
    obligaciones: tuple[Obligacion, ...] = ()
    proponentes: tuple[Proponente, ...] = ()
    cronograma: tuple[HitoCronograma, ...] = ()
    cdp: CertificadoDisponibilidad | None = None
    registro_presupuestal: RegistroPresupuestal | None = None
    registros_presupuestales: tuple[RegistroPresupuestal, ...] = ()
    garantias_exigidas: tuple[GarantiaExigida, ...] = ()
    identificador_secop: str = ""
    ofertas_recibidas: int = 0
    facturas: tuple["FacturaExpediente", ...] = ()
    aportes_seguridad_social: tuple["AporteSeguridadSocial", ...] = ()
    antecedentes: tuple["CertificadoAntecedente", ...] = ()
    soportes_ejecucion: tuple["SoporteEjecucion", ...] = ()
    notas_entrada_almacen: tuple["NotaEntradaExtraida", ...] = ()
    modificaciones: tuple["ModificacionContrato", ...] = ()
    fecha_acta_inicio: date | None = None
    fecha_liquidacion: date | None = None
    liquidacion_pactada: bool | None = None
    ley_garantias_electorales: bool = False
    causal_contratacion_directa: str = ""
    datos_secop_abierto: "DatosPublicosSecop | None" = None

    def tipos_presentes(self) -> frozenset[TipoDocumento]:
        return frozenset(d.tipo for d in self.documentos)


# --------------------------------------------------------------------------------------
# Informe de supervisión GCCON-F-031
# --------------------------------------------------------------------------------------


@dataclass
class Amparo:
    """Amparo de una póliza, con vigencia y valor asegurado."""

    nombre: str
    desde: date | None = None
    hasta: date | None = None
    valor: Decimal | None = None
    resaltado_valor: EstadoResaltado = EstadoResaltado.NINGUNO


@dataclass
class Garantia:
    """Póliza reportada en el informe de supervisión."""

    titulo: str
    aseguradora: str = ""
    numero_poliza: str = ""
    certificado: str = ""
    fecha_expedicion: date | None = None
    fecha_aprobacion: date | None = None
    amparos: tuple[Amparo, ...] = ()
    anexo: str = ""
    codigo_seguridad: str = ""
    estado_verificacion_web: str = ""
    fuente_verificacion: str = ""
    # Sello de la consulta que respalda la verificación, cuando vino de una fuente pública.
    verificacion: "ConsultaExterna | None" = None
    url_qr: str = ""
    origen_extraccion: str = ""
    estado_secop_contrato: str = ""
    nota_validacion: str = ""
    id_garantia_secop: str = ""
    fecha_entrega_secop: date | None = None


@dataclass
class RegistroFinanciero:
    """Fila del avance financiero del contrato."""

    fecha: date | None = None
    numero_factura: str = ""
    valor_facturado: Decimal | None = None
    valor_ejecutado: Decimal | None = None
    saldo: Decimal | None = None
    porcentaje: Decimal | None = None


@dataclass
class AporteSeguridadSocial:
    """Relación de pagos de seguridad social del periodo."""

    conceptos: str = "SALUD, PENSIÓN Y ARL"
    periodo: str = ""
    planilla: str = ""
    fecha_pago: date | None = None


@dataclass
class FacturaExpediente:
    """Factura o documento equivalente radicado en la ejecución del contrato."""

    numero: str
    fecha: date | None = None
    valor: Decimal | None = None
    nit_emisor: str = ""
    nit_adquirente: str = ""
    cufe: str = ""
    subtotal: Decimal | None = None
    iva: Decimal | None = None
    origen: Origen | None = None


@dataclass
class CertificadoAntecedente:
    """Certificado de antecedentes o medidas correctivas del contratista.

    Tipos admitidos: ``"fiscal"``, ``"disciplinario"``, ``"judicial"``,
    ``"medidas_correctivas"``.
    """

    tipo: str
    entidad: str = ""
    documento_consultado: str = ""
    fecha: date | None = None
    sin_novedad: bool = True
    origen: Origen | None = None


@dataclass
class ModificacionContrato:
    """Modificación, prórroga o adición registrada en la ejecución del contrato."""

    numero: str = ""
    tipo: str = ""
    dias: int = 0
    valor: Decimal | None = None
    nueva_fecha_terminacion: date | None = None
    justificacion: str = ""
    origen: Origen | None = None


@dataclass(frozen=True)
class NotaEntradaExtraida:
    """Nota de entrada al almacén extraída de un PDF oficial del SENA (Mov. 102/202/204/208)."""

    numero_nota: str = ""
    codigo_movimiento: int = 102
    nombre_movimiento: str = ""
    fecha: date | None = None
    valor_total: Decimal | None = None
    numero_contrato: str = ""
    nit_proveedor: str = ""
    origen: Origen | None = None


@dataclass
class SoporteEjecucion:
    """Soporte documental de ejecución, informe del contratista o anexo técnico."""

    tipo_documento: TipoDocumento
    numero: str = ""
    fecha: date | None = None
    periodo_desde: date | None = None
    periodo_hasta: date | None = None
    resumen: str = ""
    observaciones: str = ""
    items_siga: tuple[str, ...] = ()
    banco: str = ""
    tipo_cuenta: str = ""
    numero_cuenta: str = ""
    origen: Origen | None = None


@dataclass(frozen=True)
class ProveedorSecop:
    """Datos públicos del proveedor contratista en SECOP II (conjunto qmzu-gj57)."""

    nit: str = ""
    nombre: str = ""
    activo: bool | None = None
    tipo_empresa: str = ""
    direccion: str = ""
    telefono: str = ""
    correo: str = ""
    municipio: str = ""
    departamento: str = ""


@dataclass
class DatosPublicosSecop:
    """Datos públicos del contrato y del proceso consultados en Datos Abiertos SECOP II."""

    id_contrato: str = ""
    numero_proceso: str = ""
    estado_contrato: str = ""
    objeto: str = ""
    tipo_contrato: str = ""
    modalidad: str = ""
    fecha_firma: date | None = None
    fecha_inicio: date | None = None
    fecha_fin: date | None = None
    plazo_dias: int | None = None
    valor_contrato: Decimal | None = None
    valor_facturado: Decimal | None = None
    valor_pagado: Decimal | None = None
    dias_adicionados: int = 0
    contratista: str = ""
    documento_contratista: str = ""
    representante_legal: str = ""
    supervisor: str = ""
    ordenador_gasto: str = ""
    lugar_ejecucion: str = ""
    presupuesto_oficial: Decimal | None = None
    ofertas_recibidas: int = 0
    id_adjudicacion: str = ""
    proponentes: tuple[Proponente, ...] = ()
    cronograma: tuple[HitoCronograma, ...] = ()
    garantias: tuple[Garantia, ...] = ()
    garantias_rechazadas: tuple[Garantia, ...] = ()
    proveedor_publico: ProveedorSecop | None = None
    facturas: tuple[FacturaExpediente, ...] = ()
    modificaciones: tuple[ModificacionContrato, ...] = ()
    # ``consultado`` dice si la consulta trajo datos; lo leen la interfaz y el contraste de
    # pólizas. ``estado`` dice además por qué no los trajo, que es lo que distingue una
    # respuesta vacía de una fuente caída.
    consultado: bool = False
    estado: EstadoConsulta = EstadoConsulta.NO_CONSULTADO
    consultas: tuple[ConsultaExterna, ...] = ()


@dataclass
class Firma:
    """Firma al pie del informe."""

    nombre: str = ""
    rol: str = ""


CERTIFICACION_PREDETERMINADA = (
    "Con la firma del presente informe, en mi calidad de supervisor(a), previa revisión de "
    "los documentos en la plataforma SECOP II, certifico el cumplimiento a cabalidad de las "
    "obligaciones establecidas en el contrato por parte del contratista y la plena autonomía "
    "en desarrollo de sus actividades durante el respectivo periodo. Con base en lo anterior, "
    "autorizo el pago conforme lo pactado contractualmente."
)

MULTAS_PREDETERMINADO = (
    "A la fecha de presentación del presente informe, se certifica como supervisor del "
    "contrato y de acuerdo a la información reportada, que no se han presentado multas, "
    "indemnizaciones, reintegros ni sanciones."
)

ANTECEDENTES_PREDETERMINADOS = (
    "Certificación de antecedentes fiscales",
    "Certificación de antecedentes penales",
    "Certificación de antecedentes disciplinarios",
    "Certificación de registro nacional de medidas correctivas",
)


@dataclass(frozen=True)
class ItemModificacion:
    """Ítem o elemento incluido en una solicitud o justificación de modificación contractual."""

    numero: int
    descripcion: str
    unidad: str = "UND"
    cantidad_inicial: Decimal = Decimal("0")
    cantidad_modificada: Decimal = Decimal("0")
    valor_unitario: Decimal | None = None
    subtotal_declarado: Decimal | None = None
    origen_solicitud: str = ""
    observacion: str = ""


@dataclass
class DetalleJustificacionModificacion:
    """Estructura lógica completa de la Sección 7 y sus efectos en el informe."""

    activa: bool = False
    tipo: TipoModificacion = TipoModificacion.NINGUNA
    estado_tramite: EstadoTramiteModificacion = EstadoTramiteModificacion.SOLICITUD_PREVIA
    area_solicitante: str = ""
    dependencia_cargo: str = ""
    necesidad_tecnica: str = ""
    fundamento_sectorial: str = ""
    acuerdo_contratista: bool = True
    conserva_condiciones: bool = True
    no_altera_objeto: bool = True
    dias_adicionales: int = 0
    nueva_fecha_terminacion: date | None = None
    fecha_suspension: date | None = None
    fecha_reinicio: date | None = None
    valor_modificacion: Decimal | None = None
    clausula_anterior: str = ""
    clausula_nueva: str = ""
    cesionario_nombre: str = ""
    cesionario_documento: str = ""
    fuente_presupuestal: str = ""
    items: tuple[ItemModificacion, ...] = ()
    notas_adicionales: str = ""


@dataclass
class InformeSupervision:
    """Contenido del formato GCCON-F-031, informe de supervisión unificado."""

    # Encabezado
    clasificacion: Clasificacion = Clasificacion.PUBLICA
    titulo: str = "INFORME DE SUPERVISIÓN – CONTRATOS DE BIENES Y SERVICIOS"

    # Aspectos generales
    contratante: Campo = field(
        default_factory=lambda: Campo("Centro de Gestión Agroempresarial del Oriente")
    )
    numero_contrato: Campo = field(default_factory=Campo)
    fecha_suscripcion: Campo = field(default_factory=Campo)
    objeto: Campo = field(default_factory=Campo)
    contratista: Campo = field(default_factory=Campo)
    documento_contratista: Campo = field(default_factory=Campo)
    lugar_ejecucion: Campo = field(default_factory=Campo)
    fecha_inicio: Campo = field(default_factory=Campo)
    plazo_inicial: Campo = field(default_factory=Campo)
    valor_inicial: Campo = field(default_factory=Campo)
    prorroga: Campo = field(default_factory=lambda: Campo("N/A"))
    fecha_terminacion: Campo = field(default_factory=Campo)
    adicion: Campo = field(default_factory=lambda: Campo("N/A"))
    valor_actual: Campo = field(default_factory=Campo)
    forma_pago: Campo = field(default_factory=Campo)
    numero_informe: Campo = field(default_factory=Campo)
    periodo_informe: Campo = field(default_factory=Campo)

    # Secciones
    garantias: tuple[Garantia, ...] = ()
    obligaciones: tuple[Obligacion, ...] = ()
    obligaciones_siga: tuple[str, ...] = ()
    avance_financiero: tuple[RegistroFinanciero, ...] = ()
    seguridad_social: tuple[AporteSeguridadSocial, ...] = ()
    multas_y_sanciones: str = MULTAS_PREDETERMINADO
    antecedentes_verificados: tuple[str, ...] = ANTECEDENTES_PREDETERMINADOS
    justificacion_modificacion: str = "N/A"
    detalle_modificacion: DetalleJustificacionModificacion = field(
        default_factory=DetalleJustificacionModificacion
    )
    certificacion: str = CERTIFICACION_PREDETERMINADA
    observaciones: str = ""
    constancia_firma: str = ""
    firmas: tuple[Firma, ...] = ()
    elaboro: str = ""
    borrador_activo: bool = False
    resaltado_siga: tuple[EstadoResaltado, ...] = ()
    resaltado_observaciones: EstadoResaltado = EstadoResaltado.NINGUNO
    resaltado_constancia: EstadoResaltado = EstadoResaltado.NINGUNO

    def campos_generales(self) -> dict[str, Campo]:
        """Campos de la tabla de aspectos generales, en el orden del formato."""
        return {
            "CONTRATANTE": self.contratante,
            "CONTRATO NRO.": self.numero_contrato,
            "FECHA DE SUSCRIPCIÓN": self.fecha_suscripcion,
            "OBJETO": self.objeto,
            "CONTRATISTA": self.contratista,
            "CC O NIT": self.documento_contratista,
            "LUGAR DE EJECUCIÓN": self.lugar_ejecucion,
            "FECHA DE INICIO": self.fecha_inicio,
            "PLAZO INICIAL DEL CONTRATO": self.plazo_inicial,
            "VALOR INICIAL DEL CONTRATO": self.valor_inicial,
            "PRÓRROGA NRO.": self.prorroga,
            "FECHA DE TERMINACIÓN": self.fecha_terminacion,
            "ADICIÓN NRO.": self.adicion,
            "VALOR ACTUAL DEL CONTRATO": self.valor_actual,
            "FORMA DE PAGO": self.forma_pago,
            "INFORME DE SUPERVISIÓN NRO.": self.numero_informe,
            "PERIODO DEL INFORME": self.periodo_informe,
        }

    def pendientes(self) -> tuple[str, ...]:
        """Rótulos de los campos generales que aún no tienen dato."""
        return tuple(
            rotulo for rotulo, campo in self.campos_generales().items() if not campo.diligenciado
        )


# --------------------------------------------------------------------------------------
# Bitácora de la modificación contractual (Sección 7)
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CambioInforme:
    """Trazabilidad de un ajuste aplicado automáticamente al informe por la modificación."""

    seccion: str
    campo: str
    antes: str
    despues: str
    motivo: str


@dataclass(frozen=True)
class AdvertenciaModificacion:
    """Advertencia de la Sección 7 con su estado y la constancia del supervisor.

    El ``codigo`` es estable entre corridas: es la clave que permite conservar el estado y la
    nota del supervisor cuando la misma advertencia se vuelve a levantar.
    """

    codigo: str
    categoria: CategoriaAdvertencia
    severidad: Severidad
    mensaje: str
    recomendacion: str = ""
    fuente: str = ""
    estado: EstadoAdvertencia = EstadoAdvertencia.VIGENTE
    nota_supervisor: str = ""
    registrada: datetime | None = None
    actualizada: datetime | None = None


@dataclass(frozen=True)
class FuenteModificacion:
    """Archivo registrado en la bitácora, con su huella para poder comprobarlo después."""

    nombre: str
    hoja: str = ""
    tipo: TipoFuenteModificacion = TipoFuenteModificacion.SOLICITUD
    sha256: str = ""
    bytes: int = 0
    items_aportados: int = 0
    cargada: datetime | None = None
    ruta_relativa: str = ""


@dataclass(frozen=True)
class AsientoBitacora:
    """Un movimiento registrado de la Sección 7, inmutable una vez escrito."""

    secuencia: int
    registrado: datetime
    accion: AccionBitacora
    tipo: TipoModificacion = TipoModificacion.NINGUNA
    estado_tramite: EstadoTramiteModificacion = EstadoTramiteModificacion.SOLICITUD_PREVIA
    resumen: str = ""
    valor_modificacion: Decimal | None = None
    items: tuple["ItemModificacion", ...] = ()
    advertencias: tuple[AdvertenciaModificacion, ...] = ()
    fuentes: tuple[FuenteModificacion, ...] = ()
    facturas: tuple[FacturaExpediente, ...] = ()
    cambios: tuple[CambioInforme, ...] = ()
    huella: str = ""
    huella_previa: str = ""


@dataclass(frozen=True)
class BitacoraModificaciones:
    """Memoria de la Sección 7: lo que pasó, qué advertencias quedan y de dónde salió cada dato.

    ``asientos`` solo crece: marcar una advertencia escribe un asiento nuevo en lugar de
    corregir uno anterior, que es lo que permite comprobar la cadena de huellas.
    """

    asientos: tuple[AsientoBitacora, ...] = ()
    advertencias: tuple[AdvertenciaModificacion, ...] = ()
    fuentes: tuple[FuenteModificacion, ...] = ()


# --------------------------------------------------------------------------------------
# Verificación de entrega de elementos del contrato
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class EvidenciaEntrega:
    """Foto o soporte documental que acredita la entrega de un elemento del contrato."""

    identificador: str
    archivo: str
    nombre_original: str = ""
    tipo_mime: str = ""
    tamano_bytes: int = 0
    sha256: str = ""
    subido_en: datetime | None = None
    subido_por: str = ""
    via_publica: bool = False
    nota: str = ""
    recibida_id: str = ""


@dataclass(frozen=True)
class PartidaRecibida:
    """Cantidad recibida de un elemento específico dentro de una recibida."""

    elemento_id: str
    cantidad: Decimal
    observacion: str = ""
    registrado_por: str = ""
    registrado_en: datetime | None = None
    via_publica: bool = False


@dataclass(frozen=True)
class RecibidaEntrega:
    """Registro de una visita o jornada de recepción física de elementos."""

    identificador: str
    numero: int
    estado: EstadoRecibidaEntrega = EstadoRecibidaEntrega.EN_CURSO
    iniciada_en: datetime | None = None
    finalizada_en: datetime | None = None
    recibido_por: str = ""
    entregado_por: str = ""
    numero_remision: str = ""
    observacion: str = ""
    via_publica: bool = False
    partidas: tuple[PartidaRecibida, ...] = ()
    firma_recibe_archivo: str = ""
    firma_entrega_archivo: str = ""
    anulada_en: datetime | None = None
    anulada_por: str = ""
    motivo_anulacion: str = ""


@dataclass(frozen=True)
class AporteAdicion:
    """Cantidad que una modificación concreta agregó a un elemento de entrega."""

    secuencia: int = 0
    etiqueta: str = ""
    cantidad: Decimal = Decimal(0)


@dataclass(frozen=True)
class ElementoEntrega:
    """Elemento constitutivo del contrato sujeto a verificación física de entrega.

    ``cantidad_contratada`` es siempre el total que debe recibirse: la cantidad del
    contrato inicial más lo que sumen las adiciones. El desglose queda en
    ``cantidad_base``, ``cantidad_adicionada`` y ``aportes`` para que el acta y el
    reporte puedan mostrar qué se pactó al principio y qué entró después.
    """

    identificador: str
    numero: int
    descripcion: str
    unidad: str = ""
    cantidad_contratada: Decimal = Decimal(1)
    cantidad_recibida: Decimal | None = None
    estado: EstadoElementoEntrega = EstadoElementoEntrega.PENDIENTE
    observacion: str = ""
    origen_item: str = "contrato"
    clave_origen: str = ""
    verificado_por: str = ""
    verificado_en: datetime | None = None
    via_publica: bool = False
    evidencias: tuple[EvidenciaEntrega, ...] = ()
    cantidad_base: Decimal = Decimal(0)
    cantidad_adicionada: Decimal = Decimal(0)
    aportes: tuple[AporteAdicion, ...] = ()
    clasificacion_bien: str = "consumo"


@dataclass(frozen=True)
class VerificacionEntrega:
    """Estado de la lista de verificación física de entregas de un contrato."""

    elementos: tuple[ElementoEntrega, ...] = ()
    recibidas: tuple[RecibidaEntrega, ...] = ()
    token_publico: str = ""
    enlace_publico_activo: bool = False
    cerrada: bool = False
    cerrada_en: datetime | None = None
    cerrada_por: str = ""
    actualizado_en: datetime | None = None


NOMBRE_MODALIDAD.update(
    {
        ModalidadSeleccion.MINIMA_CUANTIA: "mínima cuantía",
        ModalidadSeleccion.SELECCION_ABREVIADA: "selección abreviada",
        ModalidadSeleccion.LICITACION_PUBLICA: "licitación pública",
        ModalidadSeleccion.CONCURSO_MERITOS: "concurso de méritos",
        ModalidadSeleccion.CONTRATACION_DIRECTA: "contratación directa",
        ModalidadSeleccion.REGIMEN_ESPECIAL: "régimen especial",
        ModalidadSeleccion.DESCONOCIDA: "sin identificar",
    }
)
