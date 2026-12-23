"""Bitácora verificable de la modificación contractual y de la Sección 7.

Es dominio puro: no toca disco ni red. El instante de cada movimiento llega desde el
servicio y nunca se consulta aquí, para que un asiento sea reproducible y su huella se pueda
comprobar meses después.

La bitácora solo crece. Marcar una advertencia no corrige el asiento donde apareció: escribe
uno nuevo. Cada asiento guarda la huella SHA-256 de su contenido canónico y la del asiento
anterior, así que alterar un dato ya registrado rompe la cadena y ``verificar`` lo dice con
nombre y número de asiento.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Sequence

from app.dominio.modelos import (
    AccionBitacora,
    AdvertenciaModificacion,
    AsientoBitacora,
    BitacoraModificaciones,
    CambioInforme,
    CategoriaAdvertencia,
    DetalleJustificacionModificacion,
    EstadoAdvertencia,
    EstadoTramiteModificacion,
    Expediente,
    FacturaExpediente,
    FuenteModificacion,
    InformeSupervision,
    ItemModificacion,
    ModificacionContrato,
    Severidad,
    TipoFuenteModificacion,
    TipoModificacion,
)
from app.dominio.modificaciones import (
    CATALOGO_MODIFICACIONES,
    DiagnosticoModificacion,
)
from app.dominio.normalizacion import (
    a_decimal,
    clave_rotulo,
    colapsar_espacios,
    formatear_fecha,
    formatear_pesos,
    formatear_porcentaje,
)

# --------------------------------------------------------------------------------------
# Códigos estables de advertencia
# --------------------------------------------------------------------------------------

# El código es la clave que conserva el estado y la nota del supervisor cuando la misma
# advertencia se vuelve a levantar. Por eso se construye con datos que no cambian de una
# corrida a otra: el tipo de comprobación y el ítem, el archivo o la factura que la origina.

CODIGO_TOPE_50 = "TOPE-50"
CODIGO_CDP_SALDO = "CDP-SALDO"
CODIGO_CDP_FUENTES = "CDP-FUENTES"
CODIGO_DUPLICIDAD = "DUP-ITEMS"
CODIGO_FACTURA_EXCEDE = "FACTURA-EXCEDE-VALOR"
CODIGO_GARANTIA = "GARANTIA-AMPLIAR"

PREFIJO_PARSEO = "PARSEO"
PREFIJO_PRECIO = "PRECIO-ITEM"
PREFIJO_REDONDEO = "REDONDEO-ITEM"
PREFIJO_FACTURA_SUSPENSION = "FACTURA-EN-SUSPENSION"
PREFIJO_FACTURA_PLAZO = "FACTURA-FUERA-DE-PLAZO"
PREFIJO_FACTURA_DUPLICADA = "FACTURA-DUPLICADA"

_TIPOS_ECONOMICOS = (
    TipoModificacion.ADICION_VALOR,
    TipoModificacion.ADICION_Y_PRORROGA,
    TipoModificacion.COMPENSACION_REDUCCION,
)

_TIPOS_CON_AMPAROS = (
    TipoModificacion.ADICION_VALOR,
    TipoModificacion.ADICION_Y_PRORROGA,
    TipoModificacion.PRORROGA_PLAZO,
    TipoModificacion.SUSPENSION_REINICIO,
)

_RE_NUMERO_ITEM = re.compile(r"^\s*Ítem\s+(\d+)")
_RE_NO_ALFANUMERICO = re.compile(r"[^A-Z0-9]+")


def _slug(texto: str, largo: int = 40) -> str:
    """Clave corta, en mayúsculas y sin tildes, para componer el código de una advertencia."""
    partes = [p for p in _RE_NO_ALFANUMERICO.split(clave_rotulo(texto)) if p]
    unido = "-".join(partes)[:largo].strip("-")
    return unido or "SIN-NOMBRE"


def _codigo_por_item(prefijo: str, mensaje: str) -> str:
    """Código del mensaje de un ítem: usa su número cuando el mensaje lo trae al inicio."""
    coincidencia = _RE_NUMERO_ITEM.match(mensaje)
    if coincidencia is not None:
        return f"{prefijo}-{coincidencia.group(1)}"
    return f"{prefijo}-{_slug(mensaje, 24)}"


# --------------------------------------------------------------------------------------
# Derivación de advertencias
# --------------------------------------------------------------------------------------


def advertencias_de_parseo(
    avisos: Sequence[tuple[str, str]], ahora: datetime
) -> tuple[AdvertenciaModificacion, ...]:
    """Una advertencia por archivo u hoja que no se pudo interpretar completo.

    ``avisos`` llega como pares de origen y mensaje, tal como los produce la lectura de los
    libros de Excel o del texto pegado.
    """
    resultado: list[AdvertenciaModificacion] = []
    for origen, mensaje in avisos:
        texto = colapsar_espacios(mensaje or "")
        if not texto:
            continue
        nombre = colapsar_espacios(origen or "") or "Solicitud"
        resultado.append(
            AdvertenciaModificacion(
                codigo=f"{PREFIJO_PARSEO}-{_slug(nombre, 32)}-{_slug(texto, 24)}",
                categoria=CategoriaAdvertencia.PARSEO,
                severidad=Severidad.MEDIA,
                mensaje=f"Al leer «{nombre}» quedó este aviso: {texto}",
                recomendacion=(
                    "Revise el archivo cargado y vuelva a extraer los materiales si falta "
                    "algún ítem de la solicitud."
                ),
                fuente=nombre,
                registrada=ahora,
                actualizada=ahora,
            )
        )
    return tuple(resultado)


def advertencias_de_diagnostico(
    detalle: DetalleJustificacionModificacion,
    diagnostico: DiagnosticoModificacion,
    ahora: datetime,
) -> tuple[AdvertenciaModificacion, ...]:
    """Advertencias del análisis de viabilidad: tope legal, respaldo presupuestal y precios."""
    resultado: list[AdvertenciaModificacion] = []

    if not diagnostico.cumple_tope_50 and diagnostico.tope_50_valor is not None:
        resultado.append(
            AdvertenciaModificacion(
                codigo=CODIGO_TOPE_50,
                categoria=CategoriaAdvertencia.TOPE_LEGAL,
                severidad=Severidad.ALTA,
                mensaje=(
                    f"La adición acumulada ({formatear_pesos(diagnostico.valor_modificacion)}, "
                    f"{formatear_porcentaje(diagnostico.porcentaje_sobre_inicial)} del valor "
                    f"inicial) supera el tope legal de "
                    f"{formatear_pesos(diagnostico.tope_50_valor)} en "
                    f"{formatear_pesos(diagnostico.exceso_tope_50)}."
                ),
                recomendacion=(
                    "Ajuste las cantidades hasta el tope permitido o adelante un proceso de "
                    "selección nuevo por el excedente, conforme al parágrafo del artículo 40 "
                    "de la Ley 80 de 1993."
                ),
                fuente="Análisis de viabilidad",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    if diagnostico.cumple_cdp is False and diagnostico.saldo_cdp_total is not None:
        faltante = diagnostico.valor_modificacion - diagnostico.saldo_cdp_total
        resultado.append(
            AdvertenciaModificacion(
                codigo=CODIGO_CDP_SALDO,
                categoria=CategoriaAdvertencia.PRESUPUESTO,
                severidad=Severidad.ALTA,
                mensaje=(
                    f"El valor de la modificación ({formatear_pesos(diagnostico.valor_modificacion)}) "
                    f"supera el saldo disponible del certificado de disponibilidad presupuestal "
                    f"({formatear_pesos(diagnostico.saldo_cdp_total)}) en "
                    f"{formatear_pesos(faltante)}."
                ),
                recomendacion=(
                    "Tramite un certificado de disponibilidad presupuestal adicional antes de "
                    "suscribir el otrosí, según el artículo 71 del Decreto 111 de 1996."
                ),
                fuente="Certificado de disponibilidad presupuestal",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    if diagnostico.saldos_por_fuente and diagnostico.valor_modificacion > 0:
        detalle_fuentes = "; ".join(
            f"{s.dependencia} ({s.fuente}): saldo {formatear_pesos(s.saldo_disponible)}"
            for s in diagnostico.saldos_por_fuente
        )
        resultado.append(
            AdvertenciaModificacion(
                codigo=CODIGO_CDP_FUENTES,
                categoria=CategoriaAdvertencia.PRESUPUESTO,
                severidad=Severidad.INFORMATIVA,
                mensaje=f"Saldo disponible por fuente del certificado — {detalle_fuentes}.",
                recomendacion=(
                    "El registro presupuestal vigente ya incluye esta adición. Verifique que el "
                    "reporte del SIIF corresponda al otrosí."
                    if diagnostico.adicion_ya_comprometida
                    else "Verifique que el nuevo registro presupuestal afecte la dependencia con "
                    "saldo suficiente."
                ),
                fuente="Certificado de disponibilidad presupuestal",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    if diagnostico.items_repetidos:
        numeros = ", ".join(str(n) for n in diagnostico.items_repetidos)
        resultado.append(
            AdvertenciaModificacion(
                codigo=CODIGO_DUPLICIDAD,
                categoria=CategoriaAdvertencia.DUPLICIDAD,
                severidad=Severidad.MEDIA,
                mensaje=(
                    f"Los ítems {numeros} llegaron en más de una solicitud y quedaron "
                    "consolidados en una sola cantidad."
                ),
                recomendacion=(
                    "Confirme con las áreas solicitantes que no se trate del mismo pedido "
                    "enviado dos veces."
                ),
                fuente="Consolidación de solicitudes",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    for mensaje in diagnostico.diferencias_precio:
        resultado.append(
            AdvertenciaModificacion(
                codigo=_codigo_por_item(PREFIJO_PRECIO, mensaje),
                categoria=CategoriaAdvertencia.PRECIO,
                severidad=Severidad.MEDIA,
                mensaje=mensaje,
                recomendacion=(
                    "La adición de cantidades conserva los precios unitarios adjudicados: "
                    "corrija la solicitud o justifique la diferencia."
                ),
                fuente="Comparación con la oferta adjudicada",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    for mensaje in diagnostico.diferencias_redondeo:
        resultado.append(
            AdvertenciaModificacion(
                codigo=_codigo_por_item(PREFIJO_REDONDEO, mensaje),
                categoria=CategoriaAdvertencia.REDONDEO,
                severidad=Severidad.INFORMATIVA,
                mensaje=mensaje,
                recomendacion="Ajuste el subtotal declarado en la solicitud al valor calculado.",
                fuente="Comprobación aritmética de la solicitud",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    if detalle.tipo in _TIPOS_CON_AMPAROS:
        resultado.append(
            AdvertenciaModificacion(
                codigo=CODIGO_GARANTIA,
                categoria=CategoriaAdvertencia.GARANTIA,
                severidad=Severidad.INFORMATIVA,
                mensaje=(
                    "Esta modificación obliga a ampliar el valor asegurado o la vigencia de "
                    "los amparos de la garantía única."
                ),
                recomendacion=(
                    "Solicite el certificado modificatorio a la aseguradora y apruébelo antes "
                    "de continuar, conforme al artículo 2.2.1.2.3.1.1 del Decreto 1082 de 2015."
                ),
                fuente="Garantías contractuales",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    return tuple(resultado)


def _valor_vigente(expediente: Expediente, informe: InformeSupervision | None) -> Decimal | None:
    """Valor del contrato contra el que se mide la facturación radicada."""
    if informe is not None:
        actual = a_decimal(informe.valor_actual.valor)
        if actual is not None and actual > 0:
            return actual
    return expediente.valor_adjudicado


def _terminacion_vigente(
    expediente: Expediente, detalle: DetalleJustificacionModificacion
) -> date | None:
    """Fecha de terminación que rige después de la modificación propuesta."""
    if detalle.nueva_fecha_terminacion is not None:
        return detalle.nueva_fecha_terminacion
    return expediente.fecha_terminacion


def advertencias_de_facturacion(
    expediente: Expediente,
    informe: InformeSupervision | None,
    detalle: DetalleJustificacionModificacion,
    ahora: datetime,
) -> tuple[AdvertenciaModificacion, ...]:
    """Advertencias de las facturas radicadas frente al contrato y a la modificación."""
    facturas = tuple(f for f in expediente.facturas if f.numero.strip())
    if not facturas:
        return ()

    resultado: list[AdvertenciaModificacion] = []

    total = sum((f.valor for f in facturas if f.valor is not None), Decimal("0"))
    vigente = _valor_vigente(expediente, informe)
    if vigente is not None and vigente > 0 and total > vigente:
        resultado.append(
            AdvertenciaModificacion(
                codigo=CODIGO_FACTURA_EXCEDE,
                categoria=CategoriaAdvertencia.FACTURACION,
                severidad=Severidad.ALTA,
                mensaje=(
                    f"La facturación radicada ({formatear_pesos(total)}) supera el valor "
                    f"vigente del contrato ({formatear_pesos(vigente)}) en "
                    f"{formatear_pesos(total - vigente)}."
                ),
                recomendacion=(
                    "No autorice el pago del excedente: verifique las facturas cargadas y, si "
                    "la mayor cantidad era necesaria, formalice primero la adición."
                ),
                fuente="Facturas del expediente",
                registrada=ahora,
                actualizada=ahora,
            )
        )

    vistas: dict[str, Decimal | None] = {}
    terminacion = _terminacion_vigente(expediente, detalle)
    for factura in facturas:
        numero = colapsar_espacios(factura.numero)
        if numero in vistas and vistas[numero] != factura.valor:
            resultado.append(
                AdvertenciaModificacion(
                    codigo=f"{PREFIJO_FACTURA_DUPLICADA}-{_slug(numero, 24)}",
                    categoria=CategoriaAdvertencia.FACTURACION,
                    severidad=Severidad.MEDIA,
                    mensaje=(
                        f"La factura {numero} aparece dos veces con valores distintos "
                        f"({formatear_pesos(vistas[numero])} y {formatear_pesos(factura.valor)})."
                    ),
                    recomendacion="Deje una sola radicación por factura y corrija el valor.",
                    fuente=f"Factura {numero}",
                    registrada=ahora,
                    actualizada=ahora,
                )
            )
        vistas[numero] = factura.valor

        if factura.fecha is None:
            continue
        if detalle.fecha_suspension is not None and factura.fecha >= detalle.fecha_suspension:
            dentro = (
                detalle.fecha_reinicio is None or factura.fecha <= detalle.fecha_reinicio
            )
            if dentro:
                resultado.append(
                    AdvertenciaModificacion(
                        codigo=f"{PREFIJO_FACTURA_SUSPENSION}-{_slug(numero, 24)}",
                        categoria=CategoriaAdvertencia.FACTURACION,
                        severidad=Severidad.MEDIA,
                        mensaje=(
                            f"La factura {numero}, del {formatear_fecha(factura.fecha)}, quedó "
                            "dentro del periodo de suspensión del contrato."
                        ),
                        recomendacion=(
                            "Durante la suspensión no corren entregas ni pagos: verifique la "
                            "fecha de la factura o el acta de suspensión."
                        ),
                        fuente=f"Factura {numero}",
                        registrada=ahora,
                        actualizada=ahora,
                    )
                )
        if terminacion is not None and factura.fecha > terminacion:
            resultado.append(
                AdvertenciaModificacion(
                    codigo=f"{PREFIJO_FACTURA_PLAZO}-{_slug(numero, 24)}",
                    categoria=CategoriaAdvertencia.FACTURACION,
                    severidad=Severidad.MEDIA,
                    mensaje=(
                        f"La factura {numero}, del {formatear_fecha(factura.fecha)}, es "
                        f"posterior a la terminación vigente del contrato "
                        f"({formatear_fecha(terminacion)})."
                    ),
                    recomendacion=(
                        "Confirme la fecha de la factura o tramite la prórroga antes de "
                        "recibir la entrega."
                    ),
                    fuente=f"Factura {numero}",
                    registrada=ahora,
                    actualizada=ahora,
                )
            )

    return tuple(resultado)


# --------------------------------------------------------------------------------------
# Memoria del conjunto vigente de advertencias
# --------------------------------------------------------------------------------------


def fusionar_advertencias(
    previas: Sequence[AdvertenciaModificacion],
    nuevas: Sequence[AdvertenciaModificacion],
    ahora: datetime,
) -> tuple[AdvertenciaModificacion, ...]:
    """Conserva lo que el supervisor decidió cuando la misma advertencia se vuelve a levantar.

    La advertencia que ya no se levanta sale del conjunto vigente, pero sigue en el asiento
    donde se registró. La que había quedado como atendida y reaparece vuelve a estar vigente:
    el dato que la originaba no se corrigió.
    """
    por_codigo = {a.codigo: a for a in previas}
    resultado: list[AdvertenciaModificacion] = []
    for nueva in nuevas:
        anterior = por_codigo.get(nueva.codigo)
        if anterior is None:
            resultado.append(nueva)
            continue
        estado = anterior.estado
        if estado is EstadoAdvertencia.ATENDIDA:
            estado = EstadoAdvertencia.VIGENTE
        resultado.append(
            replace(
                nueva,
                estado=estado,
                nota_supervisor=anterior.nota_supervisor,
                registrada=anterior.registrada,
                actualizada=ahora,
            )
        )
    return tuple(resultado)


def advertencias_persistentes(
    previas: Sequence[AdvertenciaModificacion],
) -> tuple[AdvertenciaModificacion, ...]:
    """Advertencias que no se vuelven a derivar y deben seguir en el conjunto vigente.

    El aviso de lectura de un archivo es un hecho del pasado: el archivo quedó guardado tal
    como llegó. Si se dejara fuera en la siguiente derivación desaparecería sin que nadie lo
    hubiera atendido. La que el supervisor marcó como atendida sí sale, porque corrigió el
    dato que la originaba.
    """
    return tuple(
        a
        for a in previas
        if a.categoria is CategoriaAdvertencia.PARSEO
        and a.estado is not EstadoAdvertencia.ATENDIDA
    )


def combinar_advertencias(
    *grupos: Sequence[AdvertenciaModificacion],
) -> tuple[AdvertenciaModificacion, ...]:
    """Une grupos de advertencias sin repetir código; gana la última aparición."""
    por_codigo: dict[str, AdvertenciaModificacion] = {}
    for grupo in grupos:
        for advertencia in grupo:
            por_codigo[advertencia.codigo] = advertencia
    return tuple(por_codigo.values())


def advertencias_vigentes(
    bitacora: BitacoraModificaciones,
) -> tuple[AdvertenciaModificacion, ...]:
    """Advertencias que el supervisor todavía no atendió ni aceptó."""
    return tuple(
        a for a in bitacora.advertencias if a.estado is EstadoAdvertencia.VIGENTE
    )


def buscar_advertencia(
    bitacora: BitacoraModificaciones, codigo: str
) -> AdvertenciaModificacion | None:
    """Advertencia vigente con ese código, o ``None`` si la bitácora no la tiene."""
    for advertencia in bitacora.advertencias:
        if advertencia.codigo == codigo:
            return advertencia
    return None


# --------------------------------------------------------------------------------------
# Huella y encadenamiento
# --------------------------------------------------------------------------------------


def _una_linea(texto: str) -> str:
    """Texto sin saltos de línea ni barras verticales, para que el canónico sea estable."""
    return colapsar_espacios(texto or "").replace("|", "/")


def _monto(valor: Decimal | None) -> str:
    return "" if valor is None else str(valor)


def _fecha(valor: date | None) -> str:
    return "" if valor is None else valor.isoformat()


def texto_canonico(asiento: AsientoBitacora) -> str:
    """Forma textual de un asiento, campo por campo, sobre la que se calcula su huella.

    Se escribe de forma explícita y no por reflexión sobre la clase: así, agregar un campo al
    modelo no cambia en silencio la huella de los asientos ya registrados.
    """
    lineas = [
        f"secuencia={asiento.secuencia}",
        f"registrado={asiento.registrado.isoformat()}",
        f"accion={asiento.accion.value}",
        f"tipo={asiento.tipo.value}",
        f"estado_tramite={asiento.estado_tramite.value}",
        f"resumen={_una_linea(asiento.resumen)}",
        f"valor_modificacion={_monto(asiento.valor_modificacion)}",
        f"huella_previa={asiento.huella_previa}",
    ]
    for item in asiento.items:
        lineas.append(
            "item="
            + "|".join(
                (
                    str(item.numero),
                    _una_linea(item.descripcion),
                    _una_linea(item.unidad),
                    _monto(item.cantidad_modificada),
                    _monto(item.valor_unitario),
                    _monto(item.subtotal_declarado),
                    _una_linea(item.origen_solicitud),
                    _una_linea(item.observacion),
                )
            )
        )
    for advertencia in asiento.advertencias:
        lineas.append(
            "advertencia="
            + "|".join(
                (
                    advertencia.codigo,
                    advertencia.categoria.value,
                    advertencia.severidad.value,
                    _una_linea(advertencia.mensaje),
                    advertencia.estado.value,
                    _una_linea(advertencia.nota_supervisor),
                    _una_linea(advertencia.fuente),
                )
            )
        )
    for fuente in asiento.fuentes:
        lineas.append(
            "fuente="
            + "|".join(
                (
                    _una_linea(fuente.nombre),
                    _una_linea(fuente.hoja),
                    fuente.tipo.value,
                    fuente.sha256,
                    str(fuente.bytes),
                    str(fuente.items_aportados),
                )
            )
        )
    for factura in asiento.facturas:
        lineas.append(
            "factura="
            + "|".join(
                (_una_linea(factura.numero), _fecha(factura.fecha), _monto(factura.valor))
            )
        )
    for cambio in asiento.cambios:
        lineas.append(
            "cambio="
            + "|".join(
                (
                    _una_linea(cambio.seccion),
                    _una_linea(cambio.campo),
                    _una_linea(cambio.antes),
                    _una_linea(cambio.despues),
                )
            )
        )
    return "\n".join(lineas) + "\n"


def huella_asiento(asiento: AsientoBitacora) -> str:
    """Huella SHA-256 del contenido canónico del asiento, en hexadecimal."""
    return hashlib.sha256(texto_canonico(asiento).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProblemaIntegridad:
    """Asiento de la bitácora que no corresponde a su huella o rompe la cadena."""

    secuencia: int
    motivo: str


def verificar(bitacora: BitacoraModificaciones) -> tuple[ProblemaIntegridad, ...]:
    """Recalcula cada huella y comprueba la cadena y la continuidad de la secuencia."""
    problemas: list[ProblemaIntegridad] = []
    esperada = ""
    for indice, asiento in enumerate(bitacora.asientos, start=1):
        if asiento.secuencia != indice:
            problemas.append(
                ProblemaIntegridad(
                    asiento.secuencia,
                    f"La secuencia esperada era {indice} y el asiento dice "
                    f"{asiento.secuencia}.",
                )
            )
        if asiento.huella_previa != esperada:
            problemas.append(
                ProblemaIntegridad(
                    asiento.secuencia,
                    "La huella del asiento anterior no coincide: la cadena quedó "
                    "interrumpida.",
                )
            )
        if asiento.huella != huella_asiento(asiento):
            problemas.append(
                ProblemaIntegridad(
                    asiento.secuencia,
                    "El contenido del asiento no corresponde a la huella registrada.",
                )
            )
        esperada = asiento.huella
    return tuple(problemas)


def resumen_integridad(bitacora: BitacoraModificaciones) -> str:
    """Frase que resume el resultado de la comprobación, para la interfaz y el anexo."""
    total = len(bitacora.asientos)
    if total == 0:
        return "La bitácora no tiene asientos todavía."
    problemas = verificar(bitacora)
    if not problemas:
        return (
            f"La cadena de {total} "
            + ("asiento" if total == 1 else "asientos")
            + " está íntegra: cada huella corresponde a su contenido."
        )
    return (
        f"Se encontraron {len(problemas)} "
        + ("problema" if len(problemas) == 1 else "problemas")
        + " de integridad en la bitácora: "
        + " ".join(f"asiento {p.secuencia}, {p.motivo}" for p in problemas)
    )


# --------------------------------------------------------------------------------------
# Escritura de asientos
# --------------------------------------------------------------------------------------


def _nombre_base_relativo(ruta: str) -> str:
    """Extrae el nombre de archivo sin depender de ``os`` dentro del dominio."""
    limpia = (ruta or "").replace("\\", "/").strip("/")
    return limpia.rsplit("/", 1)[-1] if limpia else ""


def retirar_fuentes_por_archivo(
    fuentes: Sequence[FuenteModificacion],
    nombres_archivo: Sequence[str],
) -> tuple[FuenteModificacion, ...]:
    """Retira de las fuentes vigentes las asociadas a los archivos eliminados."""
    objetivos = {_nombre_base_relativo(n).lower() for n in nombres_archivo if n}
    if not objetivos:
        return tuple(fuentes)
    resultado: list[FuenteModificacion] = []
    for fuente in fuentes:
        if fuente.tipo is TipoFuenteModificacion.DOCUMENTO:
            resultado.append(fuente)
            continue
        base_relativa = _nombre_base_relativo(fuente.ruta_relativa).lower()
        base_nombre = _nombre_base_relativo(fuente.nombre).lower()
        if base_relativa in objetivos or base_nombre in objetivos:
            continue
        resultado.append(fuente)
    return tuple(resultado)


def retirar_facturas_de_soporte(
    facturas: Sequence[FacturaExpediente],
    nombres_archivo: Sequence[str],
) -> tuple[FacturaExpediente, ...]:
    """Retira las facturas cuyo documento de origen fue eliminado de la modificación."""
    objetivos = {_nombre_base_relativo(n).lower() for n in nombres_archivo if n}
    if not objetivos:
        return tuple(facturas)
    return tuple(
        factura
        for factura in facturas
        if factura.origen is None
        or _nombre_base_relativo(factura.origen.documento).lower() not in objetivos
    )


def _fusionar_fuentes(
    previas: Sequence[FuenteModificacion], nuevas: Sequence[FuenteModificacion]
) -> tuple[FuenteModificacion, ...]:
    """Acumula las fuentes sin repetir el mismo archivo, hoja y huella."""
    resultado = list(previas)
    vistas = {(f.nombre, f.hoja, f.sha256) for f in previas}
    for fuente in nuevas:
        clave = (fuente.nombre, fuente.hoja, fuente.sha256)
        if clave in vistas:
            continue
        vistas.add(clave)
        resultado.append(fuente)
    return tuple(resultado)


def registrar(
    bitacora: BitacoraModificaciones,
    accion: AccionBitacora,
    ahora: datetime,
    *,
    resumen: str = "",
    tipo: TipoModificacion = TipoModificacion.NINGUNA,
    estado_tramite: EstadoTramiteModificacion = EstadoTramiteModificacion.SOLICITUD_PREVIA,
    valor_modificacion: Decimal | None = None,
    items: Sequence[ItemModificacion] = (),
    advertencias: Sequence[AdvertenciaModificacion] = (),
    fuentes: Sequence[FuenteModificacion] = (),
    facturas: Sequence[FacturaExpediente] = (),
    cambios: Sequence[CambioInforme] = (),
    fuentes_vigentes: Sequence[FuenteModificacion] | None = None,
) -> BitacoraModificaciones:
    """Agrega un asiento encadenado y deja ``advertencias`` como el conjunto vigente.

    ``advertencias`` es el conjunto completo después de fusionar, no solo las nuevas: el
    asiento guarda la foto del momento y la bitácora queda con ese mismo conjunto.
    """
    huella_previa = bitacora.asientos[-1].huella if bitacora.asientos else ""
    asiento = AsientoBitacora(
        secuencia=len(bitacora.asientos) + 1,
        registrado=ahora,
        accion=accion,
        tipo=tipo,
        estado_tramite=estado_tramite,
        resumen=resumen,
        valor_modificacion=valor_modificacion,
        items=tuple(items),
        advertencias=tuple(advertencias),
        fuentes=tuple(fuentes),
        facturas=tuple(facturas),
        cambios=tuple(cambios),
        huella_previa=huella_previa,
    )
    asiento = replace(asiento, huella=huella_asiento(asiento))
    siguientes_fuentes = (
        tuple(fuentes_vigentes)
        if fuentes_vigentes is not None
        else _fusionar_fuentes(bitacora.fuentes, fuentes)
    )
    return BitacoraModificaciones(
        asientos=bitacora.asientos + (asiento,),
        advertencias=tuple(advertencias),
        fuentes=siguientes_fuentes,
    )


def marcar_advertencia(
    bitacora: BitacoraModificaciones,
    codigo: str,
    estado: EstadoAdvertencia,
    nota: str,
    ahora: datetime,
) -> BitacoraModificaciones:
    """Deja constancia de lo que el supervisor hizo con una advertencia.

    Aceptar una advertencia exige nota motivada: sin nota, la advertencia sigue vigente,
    porque el informe no puede citar una constancia que nadie escribió.
    """
    if buscar_advertencia(bitacora, codigo) is None:
        return bitacora

    limpia = colapsar_espacios(nota or "")
    efectivo = estado
    if estado is EstadoAdvertencia.ACEPTADA and not limpia:
        efectivo = EstadoAdvertencia.VIGENTE

    actualizadas = tuple(
        replace(a, estado=efectivo, nota_supervisor=limpia, actualizada=ahora)
        if a.codigo == codigo
        else a
        for a in bitacora.advertencias
    )
    resumen = f"El supervisor dejó la advertencia {codigo} en estado «{efectivo.value}»."
    if limpia:
        resumen = f"{resumen} Constancia: {limpia}"
    return registrar(
        bitacora,
        AccionBitacora.ADVERTENCIA_RESUELTA,
        ahora,
        resumen=resumen,
        advertencias=actualizadas,
    )


# --------------------------------------------------------------------------------------
# Acumulación de modificaciones formalizadas
# --------------------------------------------------------------------------------------


def modificacion_formalizada(
    detalle: DetalleJustificacionModificacion, diagnostico: DiagnosticoModificacion
) -> ModificacionContrato:
    """Registro del otrosí perfeccionado, con el dato que afecta valor y plazo."""
    definicion = CATALOGO_MODIFICACIONES[detalle.tipo]
    valor = diagnostico.valor_modificacion if detalle.tipo in _TIPOS_ECONOMICOS else None
    justificacion = detalle.necesidad_tecnica.strip() or definicion.resumen
    return ModificacionContrato(
        tipo=definicion.nombre,
        dias=detalle.dias_adicionales,
        valor=valor,
        nueva_fecha_terminacion=detalle.nueva_fecha_terminacion,
        justificacion=justificacion,
    )


def acumular_modificacion_en_expediente(
    expediente: Expediente,
    detalle: DetalleJustificacionModificacion,
    diagnostico: DiagnosticoModificacion,
) -> Expediente:
    """Suma la modificación formalizada a la memoria del expediente, sin repetirla.

    Importa porque el tope del 50 % se mide sobre la adición acumulada: sin este registro, una
    segunda adición no contaría la primera.
    """
    if not detalle.activa or detalle.tipo is TipoModificacion.NINGUNA:
        return expediente
    if detalle.estado_tramite is not EstadoTramiteModificacion.FORMALIZADA:
        return expediente

    registro = modificacion_formalizada(detalle, diagnostico)
    for previa in expediente.modificaciones:
        if (
            previa.tipo == registro.tipo
            and previa.valor == registro.valor
            and previa.dias == registro.dias
            and previa.nueva_fecha_terminacion == registro.nueva_fecha_terminacion
        ):
            return expediente
    return replace(
        expediente, modificaciones=expediente.modificaciones + (registro,)
    )
