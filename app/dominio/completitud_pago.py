"""Qué le falta a un trámite de pago para que sus tres formatos salgan completos y correctos.

Es la única lista de datos obligatorios de GIL-F-010, GRF-F-087 y GRF-F-089: de aquí salen el
panel «Completa lo que falta», los pendientes de cada formato y el aviso de descarga. No
realiza entrada ni salida ni consulta el reloj.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import Enum
from typing import Any

from app.dominio.modelos import Clasificacion, Expediente, InformeSupervision, RegistroPresupuestal
from app.dominio.normalizacion import a_decimal, clave_rotulo, formatear_pesos, solo_digitos
from app.dominio.tramite_pago import (
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    FilaPresupuestalRP,
    NaturalezaContratoPago,
    NotaEntradaAlmacen,
    TramitePago,
    concepto_automatico,
    datos_bancarios_expediente,
    documento_contractual_automatico,
    es_codigo_pci,
    total_pago_comunicacion,
    valor_vigente_contrato,
)
from app.dominio.tramite_pago_catalogos import (
    DATOS_FORMATOS_PAGO,
    FORMATO_POR_GRUPO,
    MOTIVOS_POR_CONFIRMAR,
    DatoFormatoPago,
)

MAX_NOTAS_GRF087 = 33  # Filas 24 a 56 de la hoja FORMATO.
_CERO = Decimal("0")


class EstadoDatoPago(str, Enum):
    """Por qué un dato aparece en la lista de lo que falta."""

    FALTA = "falta"
    POR_CONFIRMAR = "por_confirmar"
    REVISAR = "revisar"


@dataclass(frozen=True)
class FaltantePago:
    """Dato por completar, confirmar o revisar, una sola vez aunque lo usen varios formatos."""

    clave: str
    etiqueta: str
    estado: EstadoDatoPago
    formatos: tuple[str, ...]
    destinos: tuple[str, ...] = ()
    donde: str = ""
    tipo: str = "texto"
    mensaje: str = ""
    # Pares (campo, valor) que corrigen la diferencia si el supervisor los acepta.
    sugerencias: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class CompletitudPago:
    """Avance del diligenciamiento de los formatos que aplican al pago."""

    faltantes: tuple[FaltantePago, ...]
    datos_listos: int
    datos_totales: int


@dataclass(frozen=True)
class ContextoPago:
    """Lo que dicen el contrato y sus soportes, para contrastar el trámite."""

    saldo_disponible: Decimal | None = None
    registro: RegistroPresupuestal | None = None
    banco_certificado: str = ""
    cuenta_certificada: str = ""
    valor_inicial: Decimal | None = None
    es_pago_unico: bool = False


def contexto_del_pago(
    expediente: Expediente,
    informe: InformeSupervision,
    otros_pagos: tuple[TramitePago, ...],
) -> ContextoPago:
    """Reúne el saldo sin contar este pago, el registro presupuestal y la cuenta certificada."""
    vigente = valor_vigente_contrato(expediente, informe)
    pagado = sum((total_pago_comunicacion(t.comunicacion_obligacion) for t in otros_pagos), _CERO)
    banco, _, cuenta, _ = datos_bancarios_expediente(expediente)
    valor_inicial = a_decimal(informe.valor_inicial.valor) or expediente.valor_adjudicado
    return ContextoPago(
        saldo_disponible=None if vigente is None else vigente - pagado,
        registro=expediente.registro_presupuestal,
        banco_certificado=banco,
        cuenta_certificada=cuenta,
        valor_inicial=valor_inicial,
        es_pago_unico=not otros_pagos,
    )


# --------------------------------------------------------------------------------------
# Lectura y escritura de un dato por su destino
# --------------------------------------------------------------------------------------


def _leer(tramite: TramitePago, destino: str) -> Any:
    grupo, campo = destino.split(".")
    return getattr(getattr(tramite, grupo), campo)


def _escribir(tramite: TramitePago, destino: str, valor: Any) -> TramitePago:
    grupo, campo = destino.split(".")
    return replace(tramite, **{grupo: replace(getattr(tramite, grupo), **{campo: valor})})


def _vacio(valor: Any) -> bool:
    """Un código PCI en un campo del formato viene de una lectura errada: cuenta como vacío."""
    if valor is None or valor is Clasificacion.NO_MARCADA:
        return True
    return isinstance(valor, str) and (not valor.strip() or es_codigo_pci(valor))


def _grupos_que_aplican(naturaleza: NaturalezaContratoPago) -> tuple[str, ...]:
    """Los formatos de almacén no aplican a los contratos de servicios."""
    if naturaleza == NaturalezaContratoPago.SERVICIOS:
        return ("comunicacion_obligacion",)
    return tuple(FORMATO_POR_GRUPO)


# --------------------------------------------------------------------------------------
# Datos que faltan o que están por confirmar
# --------------------------------------------------------------------------------------


def _faltan_en_notas(notas: tuple[NotaEntradaAlmacen, ...]) -> str:
    if not notas:
        return "Agrega al menos una nota de entrada."
    avisos = []
    for posicion, nota in enumerate(notas, start=1):
        faltan = [
            nombre
            for nombre, vacio in (
                ("el número", not nota.numero_nota.strip()),
                ("la fecha", nota.fecha is None),
                ("el valor", nota.valor <= _CERO),
            )
            if vacio
        ]
        if faltan:
            avisos.append(f"A la nota {posicion} le falta {', '.join(faltan)}.")
    return " ".join(avisos)


def _faltan_en_filas(filas: tuple[FilaPresupuestalRP, ...]) -> str:
    if not filas:
        return "Agrega la línea del registro presupuestal."
    avisos = []
    for posicion, fila in enumerate(filas, start=1):
        faltan = [
            nombre
            for nombre, vacio in (
                ("la dependencia", _vacio(fila.dependencia)),
                ("la posición del gasto", _vacio(fila.posicion_gasto)),
                ("la fuente", _vacio(fila.fuente)),
                ("el recurso", _vacio(fila.recurso)),
                ("la situación", _vacio(fila.situacion)),
                ("el valor", fila.valor_pac <= _CERO),
            )
            if vacio
        ]
        if faltan:
            avisos.append(f"A la fila {posicion} le falta {', '.join(faltan)}.")
    return " ".join(avisos)


def _estado_del_dato(
    dato: DatoFormatoPago, valores: list[Any], por_confirmar: tuple[str, ...]
) -> tuple[EstadoDatoPago, str] | None:
    """Estado del dato y su explicación, o ``None`` si está listo."""
    if dato.tipo in ("notas", "filas_rp"):
        revisar = _faltan_en_notas if dato.tipo == "notas" else _faltan_en_filas
        mensaje = revisar(valores[0])
        return (EstadoDatoPago.FALTA, mensaje) if mensaje else None
    if any(_vacio(valor) for valor in valores):
        return EstadoDatoPago.FALTA, ""
    if dato.clave in por_confirmar:
        return EstadoDatoPago.POR_CONFIRMAR, MOTIVOS_POR_CONFIRMAR.get(dato.clave, "")
    return None


def _pendientes_de(grupo: str, datos: Any, por_confirmar: tuple[str, ...]) -> tuple[str, ...]:
    etiquetas = []
    for dato in DATOS_FORMATOS_PAGO:
        valores = [
            getattr(datos, destino.split(".")[1])
            for destino in dato.destinos
            if destino.startswith(f"{grupo}.")
        ]
        estado = _estado_del_dato(dato, valores, por_confirmar) if valores else None
        if estado is not None:
            confirmar = estado[0] is EstadoDatoPago.POR_CONFIRMAR
            etiquetas.append(f"{dato.etiqueta} (por confirmar)" if confirmar else dato.etiqueta)
    return tuple(etiquetas)


def pendientes_gil_f_010(
    datos: DatosActaRecibo, por_confirmar: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """Datos que faltan o están por confirmar antes de radicar GIL-F-010."""
    return _pendientes_de("acta_recibo", datos, por_confirmar)


def pendientes_grf_f_087(
    datos: DatosRelacionAlmacen, por_confirmar: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """Datos que faltan o están por confirmar antes de radicar GRF-F-087."""
    return _pendientes_de("relacion_almacen", datos, por_confirmar)


def pendientes_grf_f_089(
    datos: DatosComunicacionObligacion, por_confirmar: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """Datos que faltan o están por confirmar antes de radicar GRF-F-089."""
    return _pendientes_de("comunicacion_obligacion", datos, por_confirmar)


# --------------------------------------------------------------------------------------
# Datos diligenciados que no cuadran entre sí o con los soportes
# --------------------------------------------------------------------------------------


def _revisar_valores(tramite: TramitePago, contexto: ContextoPago) -> list[tuple[str, str, str]]:
    com = tramite.comunicacion_obligacion
    total = total_pago_comunicacion(com)
    hallados = []
    tabla = sum((fila.valor_pac for fila in com.filas_rp), _CERO)
    if not _faltan_en_filas(com.filas_rp) and tabla != total:
        hallados.append((
            "total_tabla_rp",
            "comunicacion_obligacion.filas_rp",
            f"La Tabla No. 1 suma {formatear_pesos(tabla)} y el pago es de {formatear_pesos(total)}.",
        ))
    saldo = contexto.saldo_disponible
    if saldo is not None and total > saldo:
        hallados.append((
            "pago_supera_saldo",
            "comunicacion_obligacion.valor_antes_iva",
            f"El pago es de {formatear_pesos(total)} y al contrato le quedan {formatear_pesos(saldo)}.",
        ))
    if com.valor_antes_iva is None:
        return hallados
    factura = com.valor_antes_iva + com.valor_iva
    acta = tramite.acta_recibo.valor_total
    if acta is not None and acta != factura:
        hallados.append((
            "valor_acta_y_factura",
            "acta_recibo.valor_total",
            f"El acta recibe bienes por {formatear_pesos(acta)} y la factura es de "
            f"{formatear_pesos(factura)}.",
        ))
    rel = tramite.relacion_almacen
    notas = sum((nota.valor for nota in rel.notas), _CERO) + rel.iva
    if not _faltan_en_notas(rel.notas) and notas != factura:
        hallados.append((
            "notas_y_factura",
            "relacion_almacen.notas",
            f"Las notas más el IVA suman {formatear_pesos(notas)} y la factura es de "
            f"{formatear_pesos(factura)}.",
        ))
    return hallados


def _revisar_soportes(tramite: TramitePago, contexto: ContextoPago) -> list[tuple[str, str, str]]:
    com = tramite.comunicacion_obligacion
    rel = tramite.relacion_almacen
    hallados = []
    rp = contexto.registro or RegistroPresupuestal()
    for clave, soporte, banco, cuenta in (
        ("cuenta_certificada", "la certificación bancaria",
         contexto.banco_certificado, contexto.cuenta_certificada),
        ("cuenta_registro", "el registro presupuestal", rp.banco, rp.numero_cuenta),
    ):
        otro_banco = bool(com.banco and banco) and clave_rotulo(com.banco) != clave_rotulo(banco)
        otra_cuenta = bool(com.numero_cuenta and cuenta) and (
            solo_digitos(com.numero_cuenta) != solo_digitos(cuenta)
        )
        if otro_banco or otra_cuenta:
            hallados.append((
                clave,
                "comunicacion_obligacion.numero_cuenta",
                f"Según {soporte}, la cuenta es {' '.join(filter(None, (banco, cuenta)))}. "
                "Verifica a cuál se gira.",
            ))
    correo = tramite.acta_recibo.supervisor_correo.strip()
    if correo and not correo.lower().endswith("@sena.edu.co"):
        hallados.append((
            "correo_institucional",
            "acta_recibo.supervisor_correo",
            "El formato pide el correo institucional, que termina en @sena.edu.co.",
        ))
    if len(rel.notas) > MAX_NOTAS_GRF087:
        hallados.append((
            "exceso_notas",
            "relacion_almacen.notas",
            f"El formato admite {MAX_NOTAS_GRF087} notas y hay {len(rel.notas)}. "
            "Divide la relación en dos pagos o agrupa las notas.",
        ))
    return hallados


def _revisar_ordenador(tramite: TramitePago, contexto: ContextoPago) -> tuple[FaltantePago, ...]:
    rp = contexto.registro
    actual = tramite.comunicacion_obligacion.ordenador_gasto
    if rp is None or not rp.ordenador_nombre or _vacio(actual):
        return ()
    if clave_rotulo(rp.ordenador_nombre) == clave_rotulo(actual):
        return ()
    destinos = ("relacion_almacen.{}", "comunicacion_obligacion.{}")
    return (
        FaltantePago(
            clave="ordenador_registro",
            etiqueta="Ordenador del gasto",
            estado=EstadoDatoPago.REVISAR,
            formatos=("GRF-F-087", "GRF-F-089"),
            destinos=tuple(d.format("ordenador_gasto") for d in destinos),
            mensaje=f"El registro presupuestal lo firma {rp.ordenador_nombre}.",
            sugerencias=tuple(
                (d.format(campo), valor)
                for d in destinos
                for campo, valor in (
                    ("ordenador_gasto", rp.ordenador_nombre),
                    ("cargo_ordenador", rp.ordenador_cargo),
                )
                if valor
            ),
        ),
    )


def _revisar_pago_sin_adicion(
    tramite: TramitePago, contexto: ContextoPago, grupos: tuple[str, ...]
) -> tuple[FaltantePago, ...]:
    """Avisa si el pago único conserva solo el valor inicial habiendo adición vigente."""
    if not contexto.es_pago_unico:
        return ()
    inicial = contexto.valor_inicial
    vigente = contexto.saldo_disponible
    if inicial is None or inicial <= _CERO or vigente is None or vigente <= inicial:
        return ()
    com = tramite.comunicacion_obligacion
    total = total_pago_comunicacion(com)
    if total != inicial:
        return ()
    antes_iva = vigente - com.valor_iva if com.valor_iva < vigente else vigente
    sugerencias: list[tuple[str, str]] = [
        ("comunicacion_obligacion.valor_antes_iva", str(antes_iva))
    ]
    if "acta_recibo" in grupos:
        sugerencias.append(("acta_recibo.valor_total", str(vigente)))
    formatos = tuple(
        FORMATO_POR_GRUPO[g] for g in ("acta_recibo", "relacion_almacen", "comunicacion_obligacion") if g in grupos
    )
    return (
        FaltantePago(
            clave="pago_sin_adicion",
            etiqueta="Valor facturado",
            estado=EstadoDatoPago.REVISAR,
            formatos=formatos,
            destinos=("comunicacion_obligacion.valor_antes_iva",),
            mensaje=(
                f"El pago tiene el valor inicial ({formatear_pesos(inicial)}), pero el contrato "
                f"con adiciones vale {formatear_pesos(vigente)}. Si es factura única, "
                "actualízalo al total vigente."
            ),
            sugerencias=tuple(sugerencias),
        ),
    )


_ETIQUETA_POR_DESTINO = {
    destino: dato.etiqueta for dato in DATOS_FORMATOS_PAGO for destino in dato.destinos
}


def evaluar_completitud(
    tramite: TramitePago, contexto: ContextoPago = ContextoPago()
) -> CompletitudPago:
    """Lista lo que falta, lo que está por confirmar y lo que no cuadra, sin repetir datos."""
    grupos = _grupos_que_aplican(tramite.naturaleza)
    faltantes: list[FaltantePago] = []
    totales = 0
    for dato in DATOS_FORMATOS_PAGO:
        destinos = tuple(d for d in dato.destinos if d.split(".")[0] in grupos)
        if not destinos:
            continue
        totales += 1
        estado = _estado_del_dato(
            dato, [_leer(tramite, d) for d in destinos], tramite.campos_por_confirmar
        )
        if estado is None:
            continue
        faltantes.append(
            FaltantePago(
                clave=dato.clave,
                etiqueta=dato.etiqueta,
                estado=estado[0],
                formatos=tuple(FORMATO_POR_GRUPO[d.split(".")[0]] for d in destinos),
                destinos=destinos,
                donde=dato.donde,
                tipo=dato.tipo,
                mensaje=estado[1],
            )
        )
    pendientes = len(faltantes)
    for clave, destino, mensaje in (
        *_revisar_valores(tramite, contexto),
        *_revisar_soportes(tramite, contexto),
    ):
        grupo = destino.split(".")[0]
        if grupo in grupos:
            faltantes.append(
                FaltantePago(
                    clave=clave,
                    etiqueta=_ETIQUETA_POR_DESTINO[destino],
                    estado=EstadoDatoPago.REVISAR,
                    formatos=(FORMATO_POR_GRUPO[grupo],),
                    destinos=(destino,),
                    mensaje=mensaje,
                )
            )
    faltantes.extend(_revisar_pago_sin_adicion(tramite, contexto, grupos))
    faltantes.extend(_revisar_ordenador(tramite, contexto))
    return CompletitudPago(tuple(faltantes), totales - pendientes, totales)


# --------------------------------------------------------------------------------------
# Llenado de vacíos y datos que dependen de otros
# --------------------------------------------------------------------------------------


def _completar_filas(
    actuales: tuple[FilaPresupuestalRP, ...], base: tuple[FilaPresupuestalRP, ...]
) -> tuple[FilaPresupuestalRP, ...]:
    if not base:
        return actuales
    if not actuales or any(es_codigo_pci(fila.posicion_gasto) for fila in actuales):
        return base
    if len(actuales) != len(base):
        return actuales
    return tuple(
        FilaPresupuestalRP(
            dependencia=fila.dependencia or propuesta.dependencia,
            posicion_gasto=fila.posicion_gasto or propuesta.posicion_gasto,
            fuente=fila.fuente or propuesta.fuente,
            recurso=fila.recurso or propuesta.recurso,
            situacion=fila.situacion or propuesta.situacion,
            valor_pac=fila.valor_pac or propuesta.valor_pac,
        )
        for fila, propuesta in zip(actuales, base)
    )


def completar_vacios(actual: TramitePago, base: TramitePago) -> TramitePago:
    """Llena con ``base`` lo que ``actual`` tiene vacío, sin tocar lo que ya está escrito.

    Un valor propuesto que nadie confirmó sí se renueva cuando ahora hay un documento que lo
    respalda. Si las dos versiones hablan de facturas distintas, los datos de la factura de
    ``base`` no se usan.
    """
    com = actual.comunicacion_obligacion
    com_base = base.comunicacion_obligacion
    otra_factura = com.numero_factura.strip() not in ("", com_base.numero_factura.strip())
    propuestos = list(actual.campos_por_confirmar)
    nuevo = actual
    for dato in DATOS_FORMATOS_PAGO:
        if dato.tipo in ("notas", "filas_rp"):
            continue
        if otra_factura and dato.clave in ("fecha_factura", "valor_antes_iva", "valor_acta"):
            continue
        escritos = [v for v in (_leer(actual, d) for d in dato.destinos) if not _vacio(v)]
        de_base = _leer(base, dato.destinos[0])
        renovar = (
            dato.clave in propuestos
            and dato.clave not in base.campos_por_confirmar
            and not _vacio(de_base)
        )
        if escritos and not renovar:
            valor = escritos[0]
        elif not _vacio(de_base):
            valor = de_base
            propuestos = [clave for clave in propuestos if clave != dato.clave]
            propuestos += [dato.clave] if dato.clave in base.campos_por_confirmar else []
            if dato.clave == "valor_antes_iva" and not com.valor_iva:
                nuevo = _escribir(nuevo, "comunicacion_obligacion.valor_iva", com_base.valor_iva)
                nuevo = _escribir(nuevo, "relacion_almacen.iva", com_base.valor_iva)
        else:
            continue
        for destino in dato.destinos:
            if renovar or _vacio(_leer(nuevo, destino)):
                nuevo = _escribir(nuevo, destino, valor)
    filas = _completar_filas(com.filas_rp, com_base.filas_rp)
    if len(filas) == 1 and filas != com.filas_rp:
        filas = (replace(filas[0], valor_pac=total_pago_comunicacion(nuevo.comunicacion_obligacion)),)
    nuevo = _escribir(nuevo, "comunicacion_obligacion.filas_rp", filas)
    vig = actual.vigencias
    nuevo = replace(
        nuevo,
        campos_por_confirmar=tuple(propuestos),
        factura_seleccionada=actual.factura_seleccionada or base.factura_seleccionada,
        vigencias=replace(
            vig,
            fecha_rut=vig.fecha_rut or base.vigencias.fecha_rut,
            fecha_parafiscales=vig.fecha_parafiscales or base.vigencias.fecha_parafiscales,
            fecha_certificacion_bancaria=vig.fecha_certificacion_bancaria
            or base.vigencias.fecha_certificacion_bancaria,
        ),
    )
    return actualizar_derivados(actual, nuevo)


def actualizar_derivados(anterior: TramitePago, nuevo: TramitePago) -> TramitePago:
    """Pone al día lo que se arma con otros datos, salvo que el supervisor lo haya reescrito.

    Son el concepto del pago, el documento contractual, el valor del acta y el de la única
    fila de la Tabla No. 1. Se reconocen porque aún valen lo que daba la versión anterior.
    """
    antes, com = anterior.comunicacion_obligacion, nuevo.comunicacion_obligacion
    acta = nuevo.acta_recibo
    cambios: dict[str, Any] = {}
    if com.concepto_pago.strip() in (
        "", concepto_automatico(antes.numero_contrato, antes.numero_factura)
    ):
        cambios["concepto_pago"] = concepto_automatico(com.numero_contrato, com.numero_factura)
    if com.tipo_documento_contractual.strip() in (
        "", documento_contractual_automatico(antes.numero_contrato)
    ):
        cambios["tipo_documento_contractual"] = documento_contractual_automatico(com.numero_contrato)
    total = total_pago_comunicacion(com)
    if len(com.filas_rp) == 1 and com.filas_rp[0].valor_pac in (
        _CERO, total_pago_comunicacion(antes)
    ):
        cambios["filas_rp"] = (replace(com.filas_rp[0], valor_pac=total),)
    por_confirmar = nuevo.campos_por_confirmar
    if com.valor_antes_iva is not None:
        factura = com.valor_antes_iva + com.valor_iva
        previa = (antes.valor_antes_iva or _CERO) + antes.valor_iva
        if acta.valor_total in (None, previa):
            acta = replace(acta, valor_total=factura)
        if "valor_antes_iva" not in por_confirmar and acta.valor_total == factura:
            por_confirmar = tuple(clave for clave in por_confirmar if clave != "valor_acta")
    return replace(
        nuevo,
        acta_recibo=acta,
        comunicacion_obligacion=replace(com, **cambios),
        campos_por_confirmar=por_confirmar,
    )


def conservar_por_confirmar(
    anterior: TramitePago, nuevo: TramitePago, sin_confirmar: tuple[str, ...]
) -> tuple[str, ...]:
    """Claves que siguen por confirmar: ni el supervisor las confirmó ni les cambió el valor."""
    destinos = {dato.clave: dato.destinos for dato in DATOS_FORMATOS_PAGO}
    return tuple(
        clave
        for clave in anterior.campos_por_confirmar
        if clave in sin_confirmar
        and all(_leer(anterior, d) == _leer(nuevo, d) for d in destinos.get(clave, ()))
    )
