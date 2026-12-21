"""Lógica pura del trámite de pagos de bienes y servicios (CGAO · SENA 2026).

No realiza entrada ni salida ni consulta el reloj del sistema: toda fecha actual llega por
parámetro ``hoy``. Las cantidades de dinero usan ``Decimal`` para evitar errores de redondeo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from app.dominio.modelos import (
    Clasificacion,
    Expediente,
    FacturaExpediente,
    InformeSupervision,
    RegistroFinanciero,
    TipoDocumento,
    VerificacionEntrega,
)
from app.dominio.normalizacion import a_decimal, formatear_fecha, formatear_pesos
from app.dominio.tramite_pago_catalogos import (
    DATOS_CGAO_PREDETERMINADOS,
    MESES_ABREVIADOS,
)
from app.dominio.validacion_prefactura import ResultadoValidacionPrefactura

# --------------------------------------------------------------------------------------
# Enumeraciones
# --------------------------------------------------------------------------------------


class NaturalezaContratoPago(str, Enum):
    """Clasificación operativa que define si aplica trámite de almacén."""

    BIENES = "bienes"
    SERVICIOS = "servicios"
    MIXTO = "mixto"


class TipoPago(str, Enum):
    """Tipo de desembolso solicitado en el trámite."""

    PARCIAL = "parcial"
    TOTAL = "total"


class EstadoHitoPago(str, Enum):
    """Estado individual de cada hito de la ruta de pagos."""

    PENDIENTE = "pendiente"
    EN_CURSO = "en_curso"
    COMPLETADO = "completado"
    NO_APLICA = "no_aplica"


class CodigoHitoPago(str, Enum):
    """Los seis hitos del Instructivo de Trámite de Pagos 2026."""

    FACTURACION_PROVEEDOR = "facturacion_proveedor"
    VALIDACION_SIIF = "validacion_siif"
    INGRESO_ALMACEN = "ingreso_almacen"
    PAQUETES_SECOP = "paquetes_secop"
    COMUNICACION_OBLIGACION = "comunicacion_obligacion"
    SOLICITUD_SUBDIRECCION = "solicitud_subdireccion"


class TipoPaqueteSecop(str, Enum):
    """Los tres archivos PDF que el proveedor debe cargar en SECOP II."""

    FV = "FV"
    GF = "GF"
    GC = "GC"


# --------------------------------------------------------------------------------------
# Modelos inmutables
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class NotaEntradaAlmacen:
    """Fila de la tabla de notas de entrada de almacén del formato GRF-F-087."""

    item: int = 1
    regional_centro: str = DATOS_CGAO_PREDETERMINADOS["clave_pci_grf087"]
    codigo_movimiento: int = 102
    numero_nota: str = ""
    fecha: date | None = None
    valor: Decimal = Decimal("0")


@dataclass(frozen=True)
class FilaPresupuestalRP:
    """Fila de la Tabla No. 1 (Registro Presupuestal) del formato GRF-F-089."""

    dependencia: str = ""
    posicion_gasto: str = ""
    fuente: str = ""
    recurso: str = ""
    situacion: str = "CSF"
    valor_pac: Decimal = Decimal("0")


@dataclass(frozen=True)
class DatosActaRecibo:
    """Campos del formato original GIL-F-010 (Acta de recibo a satisfacción)."""

    acta_numero: str = "1"
    fecha: date | None = None
    ciudad_municipio: str = ""
    codigo_regional: str = DATOS_CGAO_PREDETERMINADOS["codigo_regional"]
    centro_costo: str = "Centro de Gestión Agroempresarial del Oriente"
    codigo_centro_costo: str = DATOS_CGAO_PREDETERMINADOS["codigo_centro"]
    tipo_adquisicion: str = "CONTRATO"
    tipo_entrega: str = "UNICA ENTREGA"
    numero_acto_administrativo: str = ""
    fecha_acto_administrativo: date | None = None
    rubro_presupuestal: str = ""
    proveedor: str = ""
    nit_cedula: str = ""
    valor_total: Decimal | None = None
    fecha_vencimiento: date | None = None
    objeto: str = ""
    cantidad_devolutivos: int | None = None
    cantidad_consumo: int | None = None
    observaciones_fichas: str = ""
    supervisor_nombre: str = ""
    supervisor_identificacion: str = ""
    supervisor_correo: str = ""
    supervisor_cargo: str = ""
    supervisor_contacto: str = ""
    clasificacion: Clasificacion = Clasificacion.PUBLICA


@dataclass(frozen=True)
class DatosRelacionAlmacen:
    """Campos del formato original GRF-F-087 (Relación de notas de entrada)."""

    fecha_diligenciamiento: date | None = None
    numero_contrato: str = ""
    fecha_suscripcion: date | None = None
    regional_centro_ejecucion: str = DATOS_CGAO_PREDETERMINADOS["clave_pci_grf087"]
    contratista: str = ""
    nit_cedula: str = ""
    objeto: str = ""
    numero_factura: str = ""
    fecha_factura: date | None = None
    ordenador_gasto: str = DATOS_CGAO_PREDETERMINADOS["ordenador_gasto"]
    cargo_ordenador: str = DATOS_CGAO_PREDETERMINADOS["cargo_ordenador"]
    notas: tuple[NotaEntradaAlmacen, ...] = ()
    observaciones: str = ""
    iva: Decimal = Decimal("0")
    supervisor_nombre: str = ""
    supervisor_cargo: str = ""
    supervisor_cedula: str = ""
    supervisor_correo: str = ""
    clasificacion: Clasificacion = Clasificacion.PUBLICA


@dataclass(frozen=True)
class DatosComunicacionObligacion:
    """Campos del formato original GRF-F-089 (Comunicación interna de obligación)."""

    para: str = DATOS_CGAO_PREDETERMINADOS["para_obligacion"]
    ordenador_gasto: str = DATOS_CGAO_PREDETERMINADOS["ordenador_gasto"]
    cargo_ordenador: str = DATOS_CGAO_PREDETERMINADOS["cargo_ordenador"]
    numero_contrato: str = ""
    tipo_documento_contractual: str = ""
    numero_factura: str = ""
    objeto: str = ""
    proveedor: str = ""
    nit_cedula: str = ""
    concepto_pago: str = ""
    valor_antes_iva: Decimal | None = None
    valor_iva: Decimal = Decimal("0")
    valor_notas_credito: Decimal = Decimal("0")
    valor_notas_debito: Decimal = Decimal("0")
    numero_rp: str = ""
    anio_rp: str = ""
    filas_rp: tuple[FilaPresupuestalRP, ...] = ()
    uso_presupuestal: str = ""
    tipo_cuenta: str = "ahorros"
    numero_cuenta: str = ""
    banco: str = ""
    clasificacion: Clasificacion = Clasificacion.PUBLICA


@dataclass(frozen=True)
class VerificacionVigenciaDocumento:
    """Fechas de expedición para validar vigencias del paquete financiero (GF_)."""

    fecha_rut: date | None = None
    fecha_parafiscales: date | None = None
    fecha_certificacion_bancaria: date | None = None


@dataclass(frozen=True)
class EstadoHitoRegistro:
    """Estado persistido de un hito específico dentro de un trámite de pago."""

    codigo: str
    estado: EstadoHitoPago = EstadoHitoPago.PENDIENTE
    nota: str = ""


@dataclass(frozen=True)
class PerfilSupervisor:
    """Datos reutilizables del supervisor para evitar doble digitación entre pagos."""

    nombre: str = ""
    identificacion: str = ""
    cargo: str = ""
    correo: str = ""
    contacto: str = ""


@dataclass(frozen=True)
class ResumenSaldoPagos:
    """Balance acumulado entre el valor vigente del contrato y los trámites de pago."""

    valor_vigente: Decimal | None
    total_pagos: Decimal
    saldo_restante: Decimal | None
    porcentaje_ejecutado: Decimal | None
    excede_valor_vigente: bool
    mensaje: str


@dataclass(frozen=True)
class TramitePago:
    """Trámite de pago completo (permite múltiples pagos por contrato)."""

    identificador: str = "pago-1"
    numero_pago: int = 1
    naturaleza: NaturalezaContratoPago = NaturalezaContratoPago.BIENES
    tipo_pago: TipoPago = TipoPago.TOTAL
    es_primer_desembolso: bool = True
    incluye_modificacion: bool = False
    es_persona_juridica: bool = True
    mes_cobro: str = "ENE"
    anio_cobro: int = 2026
    pci: str = DATOS_CGAO_PREDETERMINADOS["pci"]
    correo_almacen: str = DATOS_CGAO_PREDETERMINADOS["correo_almacen"]
    fecha_recepcion_factura_siif: date | None = None
    factura_aprobada_siif: bool = False
    hitos: tuple[EstadoHitoRegistro, ...] = ()
    checklist_paquetes: tuple[str, ...] = ()
    vigencias: VerificacionVigenciaDocumento = field(
        default_factory=VerificacionVigenciaDocumento
    )
    acta_recibo: DatosActaRecibo = field(default_factory=DatosActaRecibo)
    relacion_almacen: DatosRelacionAlmacen = field(default_factory=DatosRelacionAlmacen)
    comunicacion_obligacion: DatosComunicacionObligacion = field(
        default_factory=DatosComunicacionObligacion
    )
    creado_en: datetime | None = None
    actualizado_en: datetime | None = None
    factura_seleccionada: str = ""
    recibidas_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class GestionPagosContrato:
    """Contenedor de los trámites de pago de un contrato dentro de AnalisisGuardado."""

    naturaleza_predeterminada: NaturalezaContratoPago = NaturalezaContratoPago.BIENES
    tramites: tuple[TramitePago, ...] = ()
    siif_registrado_supervisor: bool = False
    validaciones_prefactura: tuple[ResultadoValidacionPrefactura, ...] = ()


@dataclass(frozen=True)
class AlertaPlazoSiif:
    """Resultado de evaluar la regla de aceptación tácita a los tres días en SIIF."""

    nivel: str
    dias_transcurridos: int | None
    dias_restantes: int | None
    mensaje: str


@dataclass(frozen=True)
class NombresPaquetesSecop:
    """Nombres oficiales exactos de los tres archivos PDF para SECOP II."""

    fv: str
    gf: str
    gc: str


@dataclass(frozen=True)
class RequisitoPaquete:
    """Documento de la lista de chequeo ordenada para FV_, GF_ o GC_."""

    clave: str
    paquete: TipoPaqueteSecop
    orden: int
    descripcion: str
    aplica: bool
    marcado: bool
    estado_vigencia: str
    detalle_vigencia: str


@dataclass(frozen=True)
class CorreoGenerado:
    """Correo o instrucción lista para copiar al portapapeles."""

    para: str
    asunto: str
    cuerpo: str


@dataclass(frozen=True)
class CorreosTramitePago:
    """Conjunto de textos copiables exigidos por el instructivo de pagos 2026."""

    cadena_observaciones_siif: str
    asunto_envio_manual_siif: str
    proveedor_siif: CorreoGenerado
    almacen: CorreoGenerado
    subdirector: CorreoGenerado


# --------------------------------------------------------------------------------------
# Inferencia y precarga (sin inventar datos faltantes)
# --------------------------------------------------------------------------------------

_PALABRAS_BIENES = (
    "compra",
    "suministro",
    "adquisicion",
    "adquisición",
    "dotacion",
    "dotación",
    "elementos",
    "materiales",
    "equipos",
    "mobiliario",
    "insumos",
    "herramientas",
    "bienes",
    "señalización",
    "senalizacion",
)

_PALABRAS_SERVICIOS = (
    "servicio",
    "servicios",
    "mantenimiento",
    "consultoria",
    "consultoría",
    "asesoria",
    "asesoría",
    "arrendamiento",
    "capacitacion",
    "capacitación",
    "transporte",
    "vigilancia",
    "aseo",
    "prestacion de servicios",
    "prestación de servicios",
)


def inferir_naturaleza_contrato(
    expediente: Expediente,
    informe: InformeSupervision,
) -> NaturalezaContratoPago:
    """Sugiere si el contrato es de bienes, servicios o mixto según su objeto e ítems."""
    texto = " ".join(
        parte.lower()
        for parte in (
            expediente.tipo_contrato,
            informe.objeto.valor or expediente.objeto,
        )
        if parte
    )
    tiene_bienes = any(p in texto for p in _PALABRAS_BIENES) or bool(expediente.items)
    tiene_servicios = any(p in texto for p in _PALABRAS_SERVICIOS)
    if tiene_bienes and tiene_servicios:
        return NaturalezaContratoPago.MIXTO
    if tiene_servicios:
        return NaturalezaContratoPago.SERVICIOS
    return NaturalezaContratoPago.BIENES


def _hitos_iniciales(naturaleza: NaturalezaContratoPago) -> tuple[EstadoHitoRegistro, ...]:
    estado_almacen = (
        EstadoHitoPago.NO_APLICA
        if naturaleza == NaturalezaContratoPago.SERVICIOS
        else EstadoHitoPago.PENDIENTE
    )
    return tuple(
        EstadoHitoRegistro(
            codigo=hito.value,
            estado=(
                estado_almacen
                if hito == CodigoHitoPago.INGRESO_ALMACEN
                else EstadoHitoPago.PENDIENTE
            ),
        )
        for hito in CodigoHitoPago
    )


def _limpiar_numero_archivo(valor: str, respaldo: str) -> str:
    limpio = re.sub(r"[^A-Za-z0-9]+", "", (valor or "").strip())
    return limpio or respaldo


def _cantidades_entrega(
    verificacion_entrega: VerificacionEntrega,
    recibidas_ids: tuple[str, ...],
) -> tuple[int | None, int | None]:
    """Separa cantidades recibidas entre consumo y devolutivos."""
    clasificacion_por_elem = {
        e.identificador: (e.clasificacion_bien or "consumo").strip().lower()
        for e in verificacion_entrega.elementos
    }
    consumo = 0
    devolutivos = 0
    if recibidas_ids:
        seleccion = {rid.strip() for rid in recibidas_ids if rid.strip()}
        for recibida in verificacion_entrega.recibidas:
            if recibida.identificador not in seleccion or recibida.anulada_en is not None:
                continue
            for partida in recibida.partidas:
                cantidad = int(partida.cantidad)
                if clasificacion_por_elem.get(partida.elemento_id, "consumo") == "devolutivo":
                    devolutivos += cantidad
                else:
                    consumo += cantidad
    else:
        for elemento in verificacion_entrega.elementos:
            if not elemento.cantidad_recibida:
                continue
            cantidad = int(elemento.cantidad_recibida)
            if (elemento.clasificacion_bien or "consumo").strip().lower() == "devolutivo":
                devolutivos += cantidad
            else:
                consumo += cantidad
    return (consumo if consumo > 0 else None, devolutivos if devolutivos > 0 else None)


def _seleccionar_factura(
    expediente: Expediente,
    factura_numero: str | None,
) -> FacturaExpediente | None:
    """Devuelve la factura solicitada o la última factura radicada en el expediente."""
    if not expediente.facturas:
        return None
    objetivo = (factura_numero or "").strip().lower()
    if objetivo:
        for factura in expediente.facturas:
            if factura.numero.strip().lower() == objetivo:
                return factura
    return expediente.facturas[-1]


def _extraer_datos_bancarios_expediente(
    expediente: Expediente,
) -> tuple[str, str, str, date | None]:
    """Toma banco, tipo, número de cuenta y fecha desde la última certificación bancaria."""
    for soporte in reversed(expediente.soportes_ejecucion):
        if soporte.tipo_documento == TipoDocumento.CERTIFICACION_BANCARIA:
            return (
                soporte.banco.strip(),
                soporte.tipo_cuenta.strip(),
                soporte.numero_cuenta.strip(),
                soporte.fecha,
            )
    return ("", "", "", None)


def _extraer_vigencias_expediente(
    expediente: Expediente,
    fecha_bancaria: date | None,
) -> VerificacionVigenciaDocumento:
    """Precarga fechas de vigencia desde RUT, planillas PILA y certificación bancaria."""
    fecha_rut: date | None = None
    for soporte in reversed(expediente.soportes_ejecucion):
        if soporte.tipo_documento == TipoDocumento.RUT and soporte.fecha is not None:
            fecha_rut = soporte.fecha
            break
    fecha_parafiscales: date | None = None
    for aporte in reversed(expediente.aportes_seguridad_social):
        if aporte.fecha_pago is not None:
            fecha_parafiscales = aporte.fecha_pago
            break
    return VerificacionVigenciaDocumento(
        fecha_rut=fecha_rut,
        fecha_parafiscales=fecha_parafiscales,
        fecha_certificacion_bancaria=fecha_bancaria,
    )


def _valor_vigente_contrato(
    expediente: Expediente,
    informe: InformeSupervision,
) -> Decimal | None:
    """Obtiene el valor vigente del contrato desde el informe o, en su defecto, el expediente."""
    valor_informe = a_decimal(informe.valor_actual.valor)
    if valor_informe is not None and valor_informe > Decimal("0"):
        return valor_informe
    if expediente.valor_adjudicado is not None and expediente.valor_adjudicado > Decimal("0"):
        return expediente.valor_adjudicado
    return None


def precargar_tramite_pago(
    expediente: Expediente,
    informe: InformeSupervision,
    verificacion_entrega: VerificacionEntrega,
    *,
    numero_pago: int,
    hoy: date,
    naturaleza: NaturalezaContratoPago | None = None,
    ahora: datetime | None = None,
    perfil_supervisor: PerfilSupervisor | None = None,
    factura_numero: str | None = None,
    recibidas_ids: tuple[str, ...] = (),
) -> TramitePago:
    """Construye un trámite precargado desde el expediente, Paso 4, Paso 5 y perfil."""
    nat = naturaleza or inferir_naturaleza_contrato(expediente, informe)
    numero_contrato = (
        informe.numero_contrato.valor
        or expediente.numero_contrato
        or expediente.identificador_secop
        or ""
    ).strip()
    objeto = (informe.objeto.valor or expediente.objeto or "").strip()
    proveedor = (informe.contratista.valor or expediente.adjudicatario or "").strip()
    nit = (informe.documento_contratista.valor or expediente.nit_adjudicatario or "").strip()
    perfil = perfil_supervisor or PerfilSupervisor()
    supervisor_nombre = (perfil.nombre.strip() or expediente.supervisor.strip())
    supervisor_id = perfil.identificacion.strip()
    supervisor_cargo = perfil.cargo.strip()
    supervisor_correo = perfil.correo.strip()
    supervisor_contacto = perfil.contacto.strip()
    ciudad = (informe.lugar_ejecucion.valor or expediente.lugar_ejecucion or "").strip()
    rp = expediente.registro_presupuestal
    numero_rp = rp.numero.strip() if rp else ""
    anio_rp = str(rp.fecha.year) if rp and rp.fecha else str(hoy.year)
    rubro = expediente.cdp.rubro.strip() if expediente.cdp else ""
    valor_contrato = expediente.valor_adjudicado
    fecha_suscripcion = expediente.fecha_suscripcion
    fecha_vencimiento = expediente.fecha_terminacion
    factura = _seleccionar_factura(expediente, factura_numero)
    numero_factura = factura.numero.strip() if factura else ""
    fecha_factura = factura.fecha if factura else None
    valor_pago = factura.valor if factura and factura.valor is not None else valor_contrato
    if factura and factura.subtotal is not None:
        valor_antes_iva: Decimal | None = factura.subtotal
        valor_iva = factura.iva if factura.iva is not None else Decimal("0")
    else:
        valor_antes_iva = valor_pago
        valor_iva = Decimal("0")
    banco, tipo_cuenta_ext, numero_cuenta, fecha_bancaria = _extraer_datos_bancarios_expediente(
        expediente
    )
    vigencias = _extraer_vigencias_expediente(expediente, fecha_bancaria)
    recibidas_limpias = tuple(rid.strip() for rid in recibidas_ids if rid.strip())
    cantidad_consumo, cantidad_devolutivos = _cantidades_entrega(
        verificacion_entrega, recibidas_limpias
    )
    mes_cobro = MESES_ABREVIADOS[hoy.month - 1]
    primer_desembolso = numero_pago == 1

    acta = DatosActaRecibo(
        acta_numero=str(numero_pago),
        fecha=hoy,
        ciudad_municipio=ciudad,
        numero_acto_administrativo=numero_contrato,
        fecha_acto_administrativo=fecha_suscripcion,
        rubro_presupuestal=rubro,
        proveedor=proveedor,
        nit_cedula=nit,
        valor_total=valor_pago,
        fecha_vencimiento=fecha_vencimiento,
        objeto=objeto,
        cantidad_devolutivos=cantidad_devolutivos,
        cantidad_consumo=cantidad_consumo,
        supervisor_nombre=supervisor_nombre,
        supervisor_identificacion=supervisor_id,
        supervisor_correo=supervisor_correo,
        supervisor_cargo=supervisor_cargo,
        supervisor_contacto=supervisor_contacto,
        clasificacion=informe.clasificacion,
    )
    relacion = DatosRelacionAlmacen(
        fecha_diligenciamiento=hoy,
        numero_contrato=numero_contrato,
        fecha_suscripcion=fecha_suscripcion,
        contratista=proveedor,
        nit_cedula=nit,
        objeto=objeto,
        numero_factura=numero_factura,
        fecha_factura=fecha_factura,
        iva=valor_iva,
        supervisor_nombre=supervisor_nombre,
        supervisor_cargo=supervisor_cargo,
        supervisor_cedula=supervisor_id,
        supervisor_correo=supervisor_correo,
        clasificacion=informe.clasificacion,
    )
    filas_rp: tuple[FilaPresupuestalRP, ...] = ()
    if rp and (rp.dependencia or rp.fuente):
        filas_rp = (
            FilaPresupuestalRP(
                dependencia=rp.dependencia.strip(),
                posicion_gasto=rubro,
                fuente=rp.fuente.strip(),
                valor_pac=valor_pago if valor_pago is not None else Decimal("0"),
            ),
        )
    tipo_doc = f"Contrato No. {numero_contrato}" if numero_contrato else ""
    concepto = (
        f"Pago Contrato No. {numero_contrato}, Factura No. {numero_factura}"
        if numero_contrato and numero_factura
        else (f"Pago Contrato No. {numero_contrato}" if numero_contrato else "")
    )
    comunicacion = DatosComunicacionObligacion(
        numero_contrato=numero_contrato,
        tipo_documento_contractual=tipo_doc,
        numero_factura=numero_factura,
        objeto=objeto,
        proveedor=proveedor,
        nit_cedula=nit,
        concepto_pago=concepto,
        valor_antes_iva=valor_antes_iva,
        valor_iva=valor_iva,
        numero_rp=numero_rp,
        anio_rp=anio_rp,
        filas_rp=filas_rp,
        tipo_cuenta=tipo_cuenta_ext or "ahorros",
        numero_cuenta=numero_cuenta,
        banco=banco,
        clasificacion=informe.clasificacion,
    )
    return TramitePago(
        identificador=f"pago-{numero_pago}",
        numero_pago=numero_pago,
        naturaleza=nat,
        tipo_pago=TipoPago.TOTAL if primer_desembolso else TipoPago.PARCIAL,
        es_primer_desembolso=primer_desembolso,
        mes_cobro=mes_cobro,
        anio_cobro=hoy.year,
        hitos=_hitos_iniciales(nat),
        vigencias=vigencias,
        acta_recibo=acta,
        relacion_almacen=relacion,
        comunicacion_obligacion=comunicacion,
        creado_en=ahora,
        actualizado_en=ahora,
        factura_seleccionada=numero_factura,
        recibidas_ids=recibidas_limpias,
    )


def calcular_saldo_acumulado_pagos(
    expediente: Expediente,
    informe: InformeSupervision,
    tramites: tuple[TramitePago, ...],
) -> ResumenSaldoPagos:
    """Calcula el total comprometido en trámites de pago y el saldo frente al valor vigente."""
    valor_vigente = _valor_vigente_contrato(expediente, informe)
    total_pagos = sum(
        (total_pago_comunicacion(t.comunicacion_obligacion) for t in tramites),
        Decimal("0"),
    )
    if valor_vigente is None:
        return ResumenSaldoPagos(
            valor_vigente=None,
            total_pagos=total_pagos,
            saldo_restante=None,
            porcentaje_ejecutado=None,
            excede_valor_vigente=False,
            mensaje="No se ha definido el valor vigente del contrato para calcular el saldo.",
        )
    saldo = valor_vigente - total_pagos
    porcentaje = (total_pagos * Decimal("100") / valor_vigente).quantize(Decimal("0.01"))
    excede = saldo < Decimal("0")
    if excede:
        mensaje = (
            f"Los trámites de pago superan el valor vigente en {formatear_pesos(-saldo)}."
        )
    elif saldo == Decimal("0"):
        mensaje = "Los trámites de pago cubren el 100 % del valor vigente del contrato."
    else:
        mensaje = f"Saldo disponible del contrato: {formatear_pesos(saldo)}."
    return ResumenSaldoPagos(
        valor_vigente=valor_vigente,
        total_pagos=total_pagos,
        saldo_restante=saldo,
        porcentaje_ejecutado=porcentaje,
        excede_valor_vigente=excede,
        mensaje=mensaje,
    )


def sincronizar_pagos_en_informe(
    informe: InformeSupervision,
    expediente: Expediente,
    tramites: tuple[TramitePago, ...],
) -> InformeSupervision:
    """Actualiza el bloque de avance financiero del GCCON-F-031 con los trámites de pago."""
    if not tramites:
        return informe
    elegibles = sorted(
        (
            t
            for t in tramites
            if total_pago_comunicacion(t.comunicacion_obligacion) > Decimal("0")
            or bool(
                (t.comunicacion_obligacion.numero_factura or t.relacion_almacen.numero_factura).strip()
            )
        ),
        key=lambda t: t.numero_pago,
    )
    if not elegibles:
        return informe
    valor_vigente = _valor_vigente_contrato(expediente, informe)
    ejecutado = Decimal("0")
    filas: list[RegistroFinanciero] = []
    for tramite in elegibles:
        valor_facturado = total_pago_comunicacion(tramite.comunicacion_obligacion)
        ejecutado += valor_facturado
        numero_factura = (
            tramite.comunicacion_obligacion.numero_factura
            or tramite.relacion_almacen.numero_factura
        ).strip()
        fecha = tramite.relacion_almacen.fecha_factura or tramite.acta_recibo.fecha
        saldo = valor_vigente - ejecutado if valor_vigente is not None else None
        porcentaje = (
            (ejecutado * Decimal("100") / valor_vigente).quantize(Decimal("0.01"))
            if valor_vigente is not None
            else None
        )
        filas.append(
            RegistroFinanciero(
                fecha=fecha,
                numero_factura=numero_factura,
                valor_facturado=valor_facturado,
                valor_ejecutado=ejecutado,
                saldo=saldo,
                porcentaje=porcentaje,
            )
        )
    return replace(informe, avance_financiero=tuple(filas))


# --------------------------------------------------------------------------------------
# Reglas operativas, plazos y nomenclatura
# --------------------------------------------------------------------------------------


def evaluar_plazo_siif(
    fecha_recepcion: date | None,
    aprobada: bool,
    hoy: date,
) -> AlertaPlazoSiif:
    """Evalúa la regla de los tres días en SIIF Nación (aceptación tácita)."""
    if aprobada:
        return AlertaPlazoSiif(
            nivel="ok",
            dias_transcurridos=None,
            dias_restantes=None,
            mensaje="Factura aprobada en SIIF Nación.",
        )
    if fecha_recepcion is None:
        return AlertaPlazoSiif(
            nivel="sin_fecha",
            dias_transcurridos=None,
            dias_restantes=None,
            mensaje="Registre la fecha de envío de la factura para activar el control de 3 días.",
        )
    dias = (hoy - fecha_recepcion).days
    restantes = 3 - dias
    if dias < 0:
        return AlertaPlazoSiif(
            nivel="ok",
            dias_transcurridos=0,
            dias_restantes=3,
            mensaje="La fecha registrada es futura. El conteo inicia al recibir la factura.",
        )
    if restantes > 1:
        return AlertaPlazoSiif(
            nivel="ok",
            dias_transcurridos=dias,
            dias_restantes=restantes,
            mensaje=f"Quedan {restantes} días para aprobar o rechazar antes de la aceptación tácita.",
        )
    if restantes == 1:
        return AlertaPlazoSiif(
            nivel="alerta",
            dias_transcurridos=dias,
            dias_restantes=1,
            mensaje="Queda 1 día hábil de margen. Revise y gestione la factura hoy en SIIF.",
        )
    if restantes == 0:
        return AlertaPlazoSiif(
            nivel="critico",
            dias_transcurridos=dias,
            dias_restantes=0,
            mensaje="Hoy vence el plazo de 3 días. Si no gestiona la factura quedará aceptada tácitamente.",
        )
    return AlertaPlazoSiif(
        nivel="critico",
        dias_transcurridos=dias,
        dias_restantes=0,
        mensaje=f"Plazo vencido hace {-restantes} día(s). Verifique de inmediato el estado en SIIF Nación.",
    )


def construir_cadena_observaciones_siif(
    pci: str,
    numero_contrato: str,
    correo_supervisor: str,
) -> str:
    """Cadena obligatoria en el campo Notas u observaciones de la factura electrónica."""
    pci_v = pci.strip() or "PENDIENTE_PCI"
    contrato_v = numero_contrato.strip() or "PENDIENTE_CONTRATO"
    correo_v = correo_supervisor.strip() or "PENDIENTE_CORREO_SUPERVISOR"
    return f"#${pci_v};{contrato_v};{correo_v}#$"


def construir_asunto_envio_manual_siif(
    pci: str,
    numero_factura: str,
    correo_supervisor: str,
) -> str:
    """Asunto exacto para enviar el ZIP manualmente al buzón de SIIF Nación."""
    pci_v = pci.strip() or "PENDIENTE_PCI"
    factura_v = numero_factura.strip() or "PENDIENTE_FACTURA"
    correo_v = correo_supervisor.strip() or "PENDIENTE_CORREO_SUPERVISOR"
    return f"{pci_v};{factura_v};{correo_v}"


def construir_nombres_paquetes_secop(
    numero_factura: str,
    documento_proveedor: str,
    numero_rp: str,
    mes_cobro: str,
    anio_cobro: int,
) -> NombresPaquetesSecop:
    """Genera los tres nombres oficiales exigidos por el instructivo para SECOP II."""
    fact = _limpiar_numero_archivo(numero_factura, "FACTURA")
    doc = _limpiar_numero_archivo(documento_proveedor, "NIT")
    rp = _limpiar_numero_archivo(numero_rp, "RP")
    mes = (mes_cobro.strip().upper() or "MES")[:3]
    anio = str(anio_cobro)
    return NombresPaquetesSecop(
        fv=f"FV_{fact}_{doc}_{rp}_{mes}_{anio}.pdf",
        gf=f"GF_{doc}_{rp}_{mes}_{anio}.pdf",
        gc=f"GC_{doc}_{rp}_{mes}_{anio}.pdf",
    )


def _evaluar_vigencia(
    fecha_doc: date | None,
    max_dias: int,
    hoy: date,
    aplica: bool,
) -> tuple[str, str]:
    if not aplica:
        return "no_aplica", "No aplica"
    if fecha_doc is None:
        return "sin_fecha", f"Registre fecha (máx. {max_dias} días)"
    edad = (hoy - fecha_doc).days
    if edad <= max_dias:
        return "vigente", f"Vigente ({edad} de {max_dias} días)"
    return "vencido", f"Vencido ({edad} días; máx. {max_dias})"


def evaluar_requisitos_paquetes(
    tramite: TramitePago,
    hoy: date,
) -> tuple[RequisitoPaquete, ...]:
    """Devuelve la lista ordenada de documentos exigidos en FV_, GF_ y GC_."""
    es_bienes = tramite.naturaleza in (
        NaturalezaContratoPago.BIENES,
        NaturalezaContratoPago.MIXTO,
    )
    marcados = frozenset(tramite.checklist_paquetes)
    aplica_bancaria = tramite.es_primer_desembolso or tramite.incluye_modificacion
    vig_rut, det_rut = _evaluar_vigencia(tramite.vigencias.fecha_rut, 180, hoy, True)
    vig_para, det_para = _evaluar_vigencia(
        tramite.vigencias.fecha_parafiscales,
        30,
        hoy,
        tramite.es_persona_juridica,
    )
    vig_banc, det_banc = _evaluar_vigencia(
        tramite.vigencias.fecha_certificacion_bancaria,
        30,
        hoy,
        aplica_bancaria,
    )

    definiciones: tuple[tuple[str, TipoPaqueteSecop, int, str, bool, str, str], ...] = (
        (
            "fv_factura",
            TipoPaqueteSecop.FV,
            1,
            "Factura electrónica de venta o documento equivalente (art. 617 E.T.).",
            True,
            "ok",
            "",
        ),
        ("gf_rp", TipoPaqueteSecop.GF, 1, "Registro presupuestal (RP).", True, "ok", ""),
        (
            "gf_rut",
            TipoPaqueteSecop.GF,
            2,
            "RUT con fecha no mayor a 180 días.",
            True,
            vig_rut,
            det_rut,
        ),
        (
            "gf_ss_natural",
            TipoPaqueteSecop.GF,
            3,
            "Soporte de pago de seguridad social del mes anterior (persona natural).",
            not tramite.es_persona_juridica,
            "ok",
            "",
        ),
        (
            "gf_parafiscales",
            TipoPaqueteSecop.GF,
            4,
            "Certificación de aportes parafiscales no mayor a 30 días (persona jurídica).",
            tramite.es_persona_juridica,
            vig_para,
            det_para,
        ),
        (
            "gf_contador",
            TipoPaqueteSecop.GF,
            5,
            "Tarjeta profesional, cédula y antecedentes vigentes del contador.",
            tramite.es_persona_juridica,
            "ok",
            "",
        ),
        (
            "gf_bancaria",
            TipoPaqueteSecop.GF,
            6,
            "Certificación bancaria no mayor a 30 días (primer desembolso o cambio).",
            aplica_bancaria,
            vig_banc,
            det_banc,
        ),
        (
            "gf_recibo",
            TipoPaqueteSecop.GF,
            7,
            "Certificación de recibo a satisfacción firmada por el supervisor.",
            True,
            "ok",
            "",
        ),
        (
            "gf_grf087",
            TipoPaqueteSecop.GF,
            8,
            "Formato GRF-F-087 Relación Entradas de Almacén.",
            es_bienes,
            "ok",
            "" if es_bienes else "Solo aplica a bienes o contratos mixtos",
        ),
        ("gf_factura", TipoPaqueteSecop.GF, 9, "Copia de la factura.", True, "ok", ""),
        (
            "gc_informe",
            TipoPaqueteSecop.GC,
            1,
            "Formato GCCON-F-031 Informe de supervisión publicado en Compromiso.",
            True,
            "ok",
            "",
        ),
        (
            "gc_antecedentes",
            TipoPaqueteSecop.GC,
            2,
            "Antecedentes disciplinarios, penales, fiscales y medidas correctivas.",
            True,
            "ok",
            "",
        ),
        (
            "gc_notas_almacen",
            TipoPaqueteSecop.GC,
            3,
            "Notas de entrada al almacén.",
            es_bienes,
            "ok",
            "" if es_bienes else "Solo aplica a bienes o contratos mixtos",
        ),
        (
            "gc_contrato",
            TipoPaqueteSecop.GC,
            4,
            "Copia del contrato (primer pago o cuando haya modificaciones).",
            aplica_bancaria,
            "ok",
            "",
        ),
    )

    return tuple(
        RequisitoPaquete(
            clave=clave,
            paquete=paquete,
            orden=orden,
            descripcion=descripcion,
            aplica=aplica,
            marcado=clave in marcados,
            estado_vigencia=vig,
            detalle_vigencia=det,
        )
        for clave, paquete, orden, descripcion, aplica, vig, det in definiciones
    )


def total_pago_comunicacion(datos: DatosComunicacionObligacion) -> Decimal:
    """Calcula el total del pago en GRF-F-089: base + IVA - notas crédito + notas débito."""
    base = datos.valor_antes_iva if datos.valor_antes_iva is not None else Decimal("0")
    return base + datos.valor_iva - datos.valor_notas_credito + datos.valor_notas_debito


def _fecha_asunto_correo(hoy: date) -> str:
    return f"{hoy.day:02d}{MESES_ABREVIADOS[hoy.month - 1]}{hoy.year}"


def construir_correos_tramite_pago(
    tramite: TramitePago,
    hoy: date,
) -> CorreosTramitePago:
    """Redacta los tres correos/instrucciones listos para copiar del instructivo 2026."""
    com = tramite.comunicacion_obligacion
    contrato = com.numero_contrato or tramite.relacion_almacen.numero_contrato
    correo_sup = (
        tramite.acta_recibo.supervisor_correo
        or tramite.relacion_almacen.supervisor_correo
    )
    factura = com.numero_factura or tramite.relacion_almacen.numero_factura
    cadena = construir_cadena_observaciones_siif(tramite.pci, contrato, correo_sup)
    asunto_manual = construir_asunto_envio_manual_siif(tramite.pci, factura, correo_sup)
    nombres = construir_nombres_paquetes_secop(
        factura,
        com.nit_cedula or tramite.acta_recibo.nit_cedula,
        com.numero_rp,
        tramite.mes_cobro,
        tramite.anio_cobro,
    )
    valor_total = total_pago_comunicacion(com)
    tipo_txt = "Pago total" if tramite.tipo_pago == TipoPago.TOTAL else "Pago parcial"
    cuenta_txt = (
        f"{com.banco}, cuenta {com.tipo_cuenta} No. {com.numero_cuenta}"
        if com.banco and com.numero_cuenta
        else "POR DILIGENCIAR"
    )
    correo_proveedor = CorreoGenerado(
        para="",
        asunto=f"Instrucciones para facturación electrónica — Contrato {contrato or 'POR DILIGENCIAR'}",
        cuerpo=(
            "Cordial saludo.\n\n"
            "Antes de emitir la factura electrónica por el operador tecnológico autorizado, "
            "por favor envíe la prefactura para revisión.\n\n"
            "Datos obligatorios de la factura:\n"
            f"- Datos del Emisor / correo: {correo_sup or 'POR DILIGENCIAR'}\n"
            f"- Notas u observaciones (exacto): {cadena}\n"
            f"- Correo del Adquiriente: {DATOS_CGAO_PREDETERMINADOS['correo_siif']}\n"
            f"- NIT del SENA: {DATOS_CGAO_PREDETERMINADOS['nit_sena']}\n"
            f"- Dirección del SENA: {DATOS_CGAO_PREDETERMINADOS['direccion_sena']}\n\n"
            "Si la factura no aparece en el validador de SIIF Nación, envíe el contenedor ZIP "
            f"(PDF y XML) a {DATOS_CGAO_PREDETERMINADOS['correo_siif']} con el cuerpo vacío y "
            f"este asunto exacto:\n{asunto_manual}"
        ),
    )
    correo_almacen = CorreoGenerado(
        para=tramite.correo_almacen,
        asunto=f"Ingreso a almacén — Contrato {contrato or 'POR DILIGENCIAR'}",
        cuerpo=(
            f"Cordial saludo, {DATOS_CGAO_PREDETERMINADOS['responsable_almacen']}.\n\n"
            "Una vez aprobada la factura en el aplicativo SIIF Nación, remito los soportes "
            f"del contrato {contrato or 'POR DILIGENCIAR'} para el ingreso al almacén:\n"
            "1. Factura electrónica aprobada.\n"
            "2. Formato GIL-F-010 Acta de recibo a satisfacción firmada.\n"
            "3. Contrato SECOP II.\n"
            "4. Oferta económica.\n\n"
            f"Observaciones / fichas: {tramite.acta_recibo.observaciones_fichas or 'POR DILIGENCIAR'}"
        ),
    )
    correo_subdirector = CorreoGenerado(
        para=com.ordenador_gasto,
        asunto=f"{tramite.acta_recibo.codigo_centro_costo}_PAGO_BIENES Y SERVICIOS_{_fecha_asunto_correo(hoy)}",
        cuerpo=(
            f"Respetado {com.ordenador_gasto}.\n\n"
            "Solicito su autorización para iniciar el trámite de pago a favor del proveedor "
            "con la siguiente información:\n\n"
            f"Nombre: {com.proveedor or 'POR DILIGENCIAR'}\n"
            f"No. Contrato: {contrato or 'POR DILIGENCIAR'}\n"
            f"Valor del pago: {formatear_pesos(valor_total)}\n"
            f"No. Factura: {factura or 'POR DILIGENCIAR'}\n"
            f"Descripción del pago: {tipo_txt}\n"
            f"Valor Total del Contrato: {formatear_pesos(tramite.acta_recibo.valor_total) if tramite.acta_recibo.valor_total is not None else 'POR DILIGENCIAR'}\n"
            f"Objeto Contractual: {com.objeto or 'POR DILIGENCIAR'}\n"
            f"Entidad Bancaria, tipo de cuenta y número: {cuenta_txt}\n"
            f"Número del registro presupuestal: {com.numero_rp or 'POR DILIGENCIAR'}\n\n"
            "Archivos adjuntos:\n"
            f"- {nombres.fv}\n"
            f"- {nombres.gf}\n"
            f"- {nombres.gc}\n"
            "- GRF-F-089 Comunicación Interna para Registro de Obligación"
        ),
    )
    return CorreosTramitePago(
        cadena_observaciones_siif=cadena,
        asunto_envio_manual_siif=asunto_manual,
        proveedor_siif=correo_proveedor,
        almacen=correo_almacen,
        subdirector=correo_subdirector,
    )


# --------------------------------------------------------------------------------------
# Pendientes de cada formato (nunca se inventan valores faltantes)
# --------------------------------------------------------------------------------------


def pendientes_gil_f_010(datos: DatosActaRecibo) -> tuple[str, ...]:
    """Lista los campos obligatorios faltantes antes de radicar GIL-F-010."""
    faltan: list[str] = []
    if not datos.acta_numero.strip():
        faltan.append("Acta N°")
    if datos.fecha is None:
        faltan.append("Fecha")
    if not datos.ciudad_municipio.strip():
        faltan.append("Ciudad o municipio")
    if not datos.numero_acto_administrativo.strip():
        faltan.append("N° de acto administrativo")
    if not datos.proveedor.strip():
        faltan.append("Proveedor contratista")
    if not datos.nit_cedula.strip():
        faltan.append("NIT o cédula")
    if datos.valor_total is None:
        faltan.append("Valor total")
    if not datos.objeto.strip():
        faltan.append("Objeto del contrato")
    if not datos.observaciones_fichas.strip():
        faltan.append("Observaciones (programas y fichas)")
    if not datos.supervisor_nombre.strip():
        faltan.append("Nombre del supervisor")
    if not datos.supervisor_identificacion.strip():
        faltan.append("Identificación del supervisor")
    if not datos.supervisor_correo.strip():
        faltan.append("Correo institucional del supervisor")
    return tuple(faltan)


def pendientes_grf_f_087(datos: DatosRelacionAlmacen) -> tuple[str, ...]:
    """Lista los campos obligatorios faltantes antes de radicar GRF-F-087."""
    faltan: list[str] = []
    if not datos.numero_contrato.strip():
        faltan.append("Número de contrato")
    if not datos.contratista.strip():
        faltan.append("Contratista")
    if not datos.nit_cedula.strip():
        faltan.append("NIT o cédula")
    if not datos.numero_factura.strip():
        faltan.append("Número de factura")
    if datos.fecha_factura is None:
        faltan.append("Fecha de la factura")
    if not datos.notas:
        faltan.append("Al menos una nota de entrada de almacén")
    if not datos.supervisor_nombre.strip():
        faltan.append("Nombre del supervisor")
    if not datos.supervisor_cedula.strip():
        faltan.append("Cédula del supervisor")
    if not datos.supervisor_correo.strip():
        faltan.append("Correo del supervisor")
    return tuple(faltan)


def pendientes_grf_f_089(datos: DatosComunicacionObligacion) -> tuple[str, ...]:
    """Lista los campos obligatorios faltantes antes de radicar GRF-F-089."""
    faltan: list[str] = []
    if not datos.numero_contrato.strip():
        faltan.append("Número de contrato")
    if not datos.numero_factura.strip():
        faltan.append("Número de factura")
    if not datos.proveedor.strip():
        faltan.append("Proveedor")
    if not datos.nit_cedula.strip():
        faltan.append("NIT o cédula")
    if datos.valor_antes_iva is None:
        faltan.append("Valor antes de IVA")
    if not datos.numero_rp.strip():
        faltan.append("Número de RP")
    if not datos.filas_rp:
        faltan.append("Filas de la Tabla No. 1 (RP)")
    if not datos.uso_presupuestal.strip():
        faltan.append("Uso presupuestal")
    if not datos.numero_cuenta.strip():
        faltan.append("Número de cuenta bancaria")
    if not datos.banco.strip():
        faltan.append("Banco")
    return tuple(faltan)


def formatear_fecha_corta_ddmmyyyy(fecha: date | None) -> str:
    """Devuelve ``DD/MM/AAAA`` o cadena vacía si no hay fecha."""
    return formatear_fecha(fecha) if fecha is not None else ""
