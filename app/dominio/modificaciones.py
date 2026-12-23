"""Lógica de dominio para modificaciones contractuales y Sección 7 del GCCON-F-031.

Es dominio puro: no lee archivos del disco ni realiza consultas de red. Modela los seis
tipos de modificación contractual del SENA, consolida y valida solicitudes de ítems
(incluyendo análisis de tope legal del 50 %, precios invariables y saldo por fuente del CDP),
construye la justificación estructurada con tabla de cuatro columnas y calcula los cambios
coherentes sobre todo el informe de supervisión.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Sequence

from app.dominio.financiero import deduplicar_registros_presupuestales, valor_actual_contrato
from app.dominio.modelos import (
    CERTIFICACION_PREDETERMINADA,
    AdvertenciaModificacion,
    CambioInforme,
    Campo,
    DetalleJustificacionModificacion,
    EstadoAdvertencia,
    EstadoResaltado,
    EstadoTramiteModificacion,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    ItemPrecio,
    Obligacion,
    RegistroPresupuestal,
    Severidad,
    TipoModificacion,
)
from app.dominio.normalizacion import (
    a_decimal,
    clave_rotulo,
    colapsar_espacios,
    fecha_en_palabras,
    formatear_fecha,
    formatear_pesos,
    formatear_pesos_oo,
    formatear_porcentaje,
    pesos_en_letras,
)

# --------------------------------------------------------------------------------------
# Catálogo de modificaciones SENA
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DefinicionTipoModificacion:
    """Reglas operativas y efectos esperados de un tipo de modificación contractual."""

    tipo: TipoModificacion
    nombre: str
    resumen: str
    verbo_autorizacion: str
    normas_base: tuple[str, ...]
    cambios_esperados: tuple[str, ...]
    requiere_items: bool = False
    requiere_plazo: bool = False
    asunto_correo: str = ""
    peticion_correo: str = ""
    anexos_exigidos: tuple[str, ...] = ()


CATALOGO_MODIFICACIONES: dict[TipoModificacion, DefinicionTipoModificacion] = {
    TipoModificacion.ADICION_VALOR: DefinicionTipoModificacion(
        tipo=TipoModificacion.ADICION_VALOR,
        nombre="Adición en valor y/o mayores cantidades",
        resumen=(
            "Amplía el alcance cuantitativo con ítems del contrato inicial manteniendo los "
            "precios unitarios adjudicados, sin superar el 50 % del valor inicial."
        ),
        verbo_autorizacion="autorizo la adición al contrato",
        normas_base=(
            "Ley 80 de 1993, artículo 40, parágrafo (tope del 50 % del valor inicial)",
            "Decreto 111 de 1996, artículo 71 (disponibilidad presupuestal previa)",
            "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1 (ampliación de garantías)",
        ),
        cambios_esperados=(
            "Sección 7: justificación técnica, tabla de 4 columnas (ITEM, DESCRIPCIÓN, UNIDAD, CANT.) y valor en letras y números.",
            "Aspectos generales: en solicitud previa conserva ADICIÓN NRO. en N/A y VALOR ACTUAL vigente; en seguimiento formalizado actualiza ambos.",
            "Garantías: exige certificado modificatorio ampliando el valor asegurado en proporción a la adición.",
            "Ejecución contractual: permite marcar obligaciones sin entrega como «Esta actividad no se ha ejecutado» / «N/A».",
            "Certificación: en solicitud previa cambia el cierre a «autorizo la adición al contrato».",
        ),
        requiere_items=True,
        asunto_correo="adición en valor y mayores cantidades",
        peticion_correo=(
            "autorizar la adición al contrato y ordenar la expedición del certificado de "
            "disponibilidad presupuestal que la respalde, para suscribir el otrosí "
            "correspondiente"
        ),
        anexos_exigidos=(
            "Solicitud de materiales de las áreas requirentes, con cantidades y precios unitarios.",
            "Certificado de disponibilidad presupuestal con el saldo que respalda la adición.",
            "Cuadro comparativo de precios unitarios frente a la oferta adjudicada.",
        ),
    ),
    TipoModificacion.PRORROGA_PLAZO: DefinicionTipoModificacion(
        tipo=TipoModificacion.PRORROGA_PLAZO,
        nombre="Prórroga en plazo de ejecución",
        resumen=(
            "Extiende el término de ejecución antes de su vencimiento por causas objetivas o "
            "necesidad institucional debidamente motivada, sin modificar el valor."
        ),
        verbo_autorizacion="autorizo la prórroga al contrato",
        normas_base=(
            "Ley 80 de 1993, artículos 24 y 40 (motivación y vigencia del plazo)",
            "Ley 1474 de 2011, artículos 83 y 84 (seguimiento oportuno de supervisión)",
            "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1 (extensión de vigencia de amparos)",
        ),
        cambios_esperados=(
            "Sección 7: motiva los hechos sobrevinientes o institucionales, los días adicionales y la nueva fecha proyectada.",
            "Aspectos generales: en solicitud previa conserva PRÓRROGA NRO. y FECHA DE TERMINACIÓN vigentes; en formalizada los actualiza.",
            "Garantías: obliga a ampliar la vigencia de todos los amparos hasta cubrir la nueva terminación.",
            "Certificación: en solicitud previa cambia el cierre a «autorizo la prórroga al contrato».",
        ),
        requiere_plazo=True,
        asunto_correo="prórroga del plazo de ejecución",
        peticion_correo=(
            "autorizar la prórroga del plazo de ejecución y ordenar la suscripción del "
            "otrosí antes de su vencimiento"
        ),
        anexos_exigidos=(
            "Solicitud del contratista con la causa sobreviniente que motiva la prórroga.",
            "Cronograma de entregas ajustado a la nueva fecha de terminación.",
            "Certificación de vigencia de los amparos de la garantía única.",
        ),
    ),
    TipoModificacion.ADICION_Y_PRORROGA: DefinicionTipoModificacion(
        tipo=TipoModificacion.ADICION_Y_PRORROGA,
        nombre="Modificación mixta (adición en valor y prórroga en plazo)",
        resumen=(
            "Combina adición de cantidades/valor y extensión del plazo de entrega para garantizar "
            "la ejecución material completa."
        ),
        verbo_autorizacion="autorizo la adición y prórroga al contrato",
        normas_base=(
            "Ley 80 de 1993, artículo 40, parágrafo (tope del 50 %)",
            "Decreto 111 de 1996, artículo 71 (respaldo presupuestal)",
            "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1 (ampliación en valor y vigencia)",
        ),
        cambios_esperados=(
            "Sección 7: incluye tabla de 4 columnas de elementos adicionales, días adicionales y nueva fecha de terminación.",
            "Aspectos generales: en formalizada actualiza ADICIÓN NRO., PRÓRROGA NRO., VALOR ACTUAL y FECHA DE TERMINACIÓN.",
            "Garantías: exige ampliar simultáneamente el valor asegurado y la vigencia de los amparos.",
            "Certificación: en solicitud previa cambia el cierre a «autorizo la adición y prórroga al contrato».",
        ),
        requiere_items=True,
        requiere_plazo=True,
        asunto_correo="adición en valor y prórroga del plazo",
        peticion_correo=(
            "autorizar la adición y la prórroga en un mismo otrosí, con el certificado de "
            "disponibilidad presupuestal que respalde el mayor valor"
        ),
        anexos_exigidos=(
            "Solicitud de materiales de las áreas requirentes, con cantidades y precios unitarios.",
            "Certificado de disponibilidad presupuestal con el saldo que respalda la adición.",
            "Solicitud del contratista con la causa sobreviniente que motiva la prórroga.",
            "Cronograma de entregas ajustado a la nueva fecha de terminación.",
        ),
    ),
    TipoModificacion.COMPENSACION_REDUCCION: DefinicionTipoModificacion(
        tipo=TipoModificacion.COMPENSACION_REDUCCION,
        nombre="Compensación, reducción o equivalencia técnica de ítems",
        resumen=(
            "Ajusta cantidades entre ítems contratados, reduce cantidades no requeridas (liberando "
            "saldo de RP) o aprueba equivalencia técnica igual o superior sin sobrecosto."
        ),
        verbo_autorizacion="autorizo la modificación de alcance al contrato",
        normas_base=(
            "Ley 1150 de 2007, artículo 5 (selección objetiva sin desmejorar especificaciones)",
            "Ley 80 de 1993, artículo 40 (autonomía y equilibrio contractual)",
            "Decreto 111 de 1996, artículo 71 (liberación de saldo en reducción presupuestal)",
        ),
        cambios_esperados=(
            "Sección 7: relaciona los elementos ajustados en la tabla de 4 columnas y precisa el saldo neto ($0 en compensación o monto a liberar en reducción).",
            "Aspectos generales: en reducción formalizada actualiza VALOR ACTUAL; en compensación neutra mantiene el valor.",
            "Certificación: en solicitud previa cambia el cierre a «autorizo la modificación de alcance al contrato».",
        ),
        requiere_items=True,
        asunto_correo="modificación de alcance por compensación o reducción de ítems",
        peticion_correo=(
            "autorizar el ajuste de alcance entre los ítems contratados y, cuando haya "
            "reducción, la liberación del saldo del registro presupuestal"
        ),
        anexos_exigidos=(
            "Cuadro de los ítems que se reducen y de los que se incrementan, con su saldo neto.",
            "Concepto técnico de equivalencia igual o superior de las especificaciones.",
            "Aceptación escrita del contratista sobre el ajuste de cantidades.",
        ),
    ),
    TipoModificacion.SUSPENSION_REINICIO: DefinicionTipoModificacion(
        tipo=TipoModificacion.SUSPENSION_REINICIO,
        nombre="Suspensión temporal o reinicio del plazo contractual",
        resumen=(
            "Suspende de manera excepcional y temporal la ejecución por mutuo acuerdo u orden "
            "judicial, o deja constancia del reinicio y desplazamiento de la fecha de terminación."
        ),
        verbo_autorizacion="autorizo la suspensión temporal del contrato",
        normas_base=(
            "Clausulado SENA GCCON-F-021, cláusula de Suspensión (mutuo acuerdo u orden judicial)",
            "Decreto 1082 de 2015, artículo 2.2.1.2.3.1.1 (aviso al asegurador y ajuste de vigencia)",
            "Ley 1474 de 2011, artículo 83 (control del plazo por supervisión)",
        ),
        cambios_esperados=(
            "Sección 7: consigna fechas de suspensión/reinicio, causal objetiva no imputable y días suspendidos.",
            "Garantías: obliga a informar a la aseguradora y ampliar la vigencia proporcionalmente al término suspendido.",
            "Avance financiero: sin pagos por periodos suspendidos.",
            "Certificación: en solicitud previa cambia el cierre a «autorizo la suspensión temporal del contrato».",
        ),
        requiere_plazo=True,
        asunto_correo="suspensión temporal del plazo de ejecución",
        peticion_correo=(
            "autorizar la suspensión temporal del contrato y la suscripción del acta "
            "correspondiente, con el ajuste de vigencia de los amparos"
        ),
        anexos_exigidos=(
            "Acta de suspensión por mutuo acuerdo o la orden judicial que la impone.",
            "Soporte de la causal objetiva no imputable a las partes.",
            "Comunicación a la aseguradora para ajustar la vigencia de los amparos.",
        ),
    ),
    TipoModificacion.MODIFICACION_ADMINISTRATIVA: DefinicionTipoModificacion(
        tipo=TipoModificacion.MODIFICACION_ADMINISTRATIVA,
        nombre="Modificación administrativa (lugar, forma de pago, cronograma o cesión)",
        resumen=(
            "Ajusta condiciones operativas no económicas (sede/subsede, entregas parciales o "
            "forma de pago) o documenta cesión previa verificación de idoneidad e inhabilidades."
        ),
        verbo_autorizacion="autorizo la modificación contractual",
        normas_base=(
            "Ley 80 de 1993, artículo 41, inciso 3 (cesión con autorización previa escrita)",
            "Clausulado SENA GCCON-F-021, cláusula de Cesión y subcontratación",
            "Ley 1437 de 2011, artículo 42 (motivación de los actos contractuales)",
        ),
        cambios_esperados=(
            "Sección 7: contrasta la condición anterior frente a la nueva condición aprobada y, en cesión, identifica al cesionario.",
            "Aspectos generales: actualiza LUGAR DE EJECUCIÓN, FORMA DE PAGO o CONTRATISTA solo cuando la modificación esté formalizada.",
            "Certificación: en solicitud previa cambia el cierre a «autorizo la modificación contractual».",
        ),
        asunto_correo="modificación administrativa del contrato",
        peticion_correo=(
            "autorizar la modificación administrativa del contrato y, cuando corresponda, la "
            "cesión a favor del cesionario identificado"
        ),
        anexos_exigidos=(
            "Solicitud escrita del contratista con la condición vigente y la propuesta.",
            "Documentos de idoneidad del cesionario y verificación de inhabilidades, en caso de cesión.",
            "Constancia de que la modificación no altera el objeto ni el valor del contrato.",
        ),
    ),
}


# --------------------------------------------------------------------------------------
# Análisis y parseo de solicitudes CSV / tabulares
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ResultadoParseoSolicitud:
    """Resultado de interpretar una solicitud tabular de materiales o ítems."""

    items: tuple[ItemModificacion, ...]
    total_declarado: Decimal | None
    advertencias: tuple[str, ...]


_COLUMNAS_ITEM_EXACTAS = frozenset({"ITEM", "N", "NO", "NRO", "NUM", "NUMERO", "#"})
_COLUMNAS_UNIDAD_EXACTAS = frozenset({"UND", "UM", "U M"})
_COLUMNAS_SUBTOTAL_EXACTAS = frozenset({"TOTAL", "V TOTAL", "VR TOTAL"})
_REGLAS_COLUMNA: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("descripcion", ("DESCRIPCION", "ELEMENTO", "MATERIAL", "BIEN", "PRODUCTO", "ESPECIFICACION", "DETALLE")),
    ("unidad", ("UNIDAD", "U M", "UM", "MEDIDA")),
    ("cantidad", ("CANTIDAD", "CANT")),
    ("valor_unitario", ("UNITARIO", "PRECIO UNIT", "VALOR UNIT", "VR UNIT", "V UNIT")),
    ("subtotal", ("SUBTOTAL", "SUB TOTAL", "VALOR TOTAL")),
)


def _detectar_delimitador(texto: str) -> str:
    muestra = texto[:2000]
    conteo_tab = muestra.count("\t")
    conteo_pyc = muestra.count(";")
    conteo_coma = muestra.count(",")
    if conteo_tab >= conteo_pyc and conteo_tab >= conteo_coma and conteo_tab > 0:
        return "\t"
    if conteo_pyc > conteo_coma:
        return ";"
    return ","


def _mapear_columnas_solicitud(fila: Sequence[str]) -> dict[str, int] | None:
    claves = [
        clave_rotulo(celda).replace(".", "").replace("°", "").replace("º", "").strip()
        for celda in fila
    ]
    indices: dict[str, int] = {}
    for i, clave in enumerate(claves):
        if not clave:
            continue
        if "item" not in indices and (clave in _COLUMNAS_ITEM_EXACTAS or "ITEM" in clave):
            indices["item"] = i
            continue
        if "unidad" not in indices and clave in _COLUMNAS_UNIDAD_EXACTAS:
            indices["unidad"] = i
            continue
        mapeada = False
        for campo, palabras in _REGLAS_COLUMNA:
            if any(p in clave for p in palabras):
                # Una celda de subtotal puede estar combinada sobre varias columnas.
                # La última coincidencia corresponde a la columna numérica final.
                if campo == "subtotal" or campo not in indices:
                    indices[campo] = i
                mapeada = True
                break
        if not mapeada and clave in _COLUMNAS_SUBTOTAL_EXACTAS:
            indices["subtotal"] = i
    if "descripcion" not in indices:
        return None
    if "item" not in indices and "cantidad" not in indices:
        return None
    return indices


def _celda(fila: Sequence[str], indice: int | None) -> str:
    if indice is None or indice >= len(fila):
        return ""
    return colapsar_espacios(fila[indice])


def _es_fila_total(fila: Sequence[str]) -> Decimal | None:
    texto = clave_rotulo(" ".join(c for c in fila if c))
    if not texto.startswith("TOTAL") and " TOTAL " not in f" {texto} ":
        return None
    for celda in reversed(fila):
        monto = a_decimal(celda)
        if monto is not None and monto > 0:
            return monto
    return None


def _numero_item_entero(crudo: str) -> int | None:
    limpio = crudo.strip().rstrip(".")
    return int(limpio) if limpio.isdigit() else None


def parsear_solicitud_filas(
    filas: Sequence[Sequence[str]], origen: str = "Solicitud"
) -> ResultadoParseoSolicitud:
    """Interpreta filas tabulares de ítems (desde CSV o Excel) y fusiona continuaciones."""
    if not filas:
        return ResultadoParseoSolicitud((), None, ("La solicitud está vacía.",))

    columnas: dict[str, int] | None = None
    items: list[ItemModificacion] = []
    total_declarado: Decimal | None = None
    advertencias: list[str] = []

    for fila in filas:
        if not any((c or "").strip() for c in fila):
            continue
        if columnas is None:
            columnas = _mapear_columnas_solicitud(fila)
            continue

        # Segunda fila del encabezado partido (ej. ",,MEDIDA,,,,")
        clave_fila = clave_rotulo(" ".join(c for c in fila if c))
        if clave_fila in {"MEDIDA", "DE MEDIDA", "UNIDAD DE MEDIDA"}:
            continue

        crudo_item = _celda(fila, columnas.get("item"))
        numero_item = _numero_item_entero(crudo_item)

        posible_total = _es_fila_total(fila)
        if posible_total is not None and numero_item is None:
            total_declarado = posible_total
            continue

        desc = _celda(fila, columnas.get("descripcion"))
        unidad = _celda(fila, columnas.get("unidad"))
        cant = a_decimal(_celda(fila, columnas.get("cantidad")))
        vu = a_decimal(_celda(fila, columnas.get("valor_unitario")))
        sub = a_decimal(_celda(fila, columnas.get("subtotal")))

        # Fila de continuación de la descripción del ítem inmediatamente anterior.
        if (
            not crudo_item
            and cant is None
            and not unidad
            and vu is None
            and sub is None
            and desc
            and items
        ):
            anterior = items[-1]
            items[-1] = replace(
                anterior,
                descripcion=colapsar_espacios(f"{anterior.descripcion} {desc}"),
            )
            continue

        tiene_columna_item = "item" in columnas
        if (tiene_columna_item and numero_item is None) or not desc:
            continue
        if not tiene_columna_item and cant is None:
            continue

        cantidad_final = cant if cant is not None else Decimal("0")
        if vu is None and sub is not None and cantidad_final > 0:
            vu = (sub / cantidad_final).quantize(Decimal("0.01"))
        items.append(
            ItemModificacion(
                numero=numero_item if numero_item is not None else 0,
                descripcion=desc,
                unidad=unidad or "UND",
                cantidad_modificada=cantidad_final,
                valor_unitario=vu,
                subtotal_declarado=sub,
                origen_solicitud=origen,
            )
        )

    if columnas is None:
        advertencias.append(
            "No se encontró fila de encabezado con columnas ITEM/CANTIDAD y DESCRIPCIÓN."
        )
    elif not items:
        advertencias.append("No se identificaron ítems válidos en la solicitud.")

    return ResultadoParseoSolicitud(tuple(items), total_declarado, tuple(advertencias))


def parsear_solicitud_items_csv(
    texto: str, origen: str = "Solicitud"
) -> ResultadoParseoSolicitud:
    """Interpreta una solicitud tabular CSV/TSV de ítems y fusiona filas de continuación."""
    limpio = (texto or "").strip()
    if not limpio:
        return ResultadoParseoSolicitud((), None, ("La solicitud está vacía.",))

    delimitador = _detectar_delimitador(limpio)
    filas = list(csv.reader(io.StringIO(limpio), delimiter=delimitador))
    return parsear_solicitud_filas(filas, origen=origen)


# --------------------------------------------------------------------------------------
# Consolidación y diagnóstico de viabilidad
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SaldoFuenteCdp:
    """Disponibilidad por línea/dependencia del CDP frente a los RPs registrados."""

    dependencia: str
    fuente: str
    valor_cdp: Decimal
    valor_comprometido: Decimal
    saldo_disponible: Decimal


@dataclass(frozen=True)
class DiagnosticoModificacion:
    """Resumen financiero, técnico y jurídico de una modificación propuesta."""

    valor_contrato_inicial: Decimal | None
    adiciones_previas: Decimal
    valor_modificacion: Decimal
    nuevo_valor_proyectado: Decimal | None
    porcentaje_sobre_inicial: Decimal | None
    tope_50_valor: Decimal | None
    exceso_tope_50: Decimal
    cumple_tope_50: bool
    items_repetidos: tuple[int, ...]
    items_nuevos: tuple[int, ...]
    diferencias_precio: tuple[str, ...]
    diferencias_redondeo: tuple[str, ...]
    saldo_cdp_total: Decimal | None
    cumple_cdp: bool | None
    saldos_por_fuente: tuple[SaldoFuenteCdp, ...]
    advertencias_criticas: tuple[str, ...]
    # El registro presupuestal vigente ya incluye esta adición: no se le pide saldo otra vez.
    adicion_ya_comprometida: bool = False


def _indice_contrato_por_numero(expediente: Expediente) -> dict[int, ItemPrecio]:
    return {item.numero: item for item in expediente.items}


def _precio_unitario_referencia(item: ItemPrecio) -> Decimal | None:
    if item.precio_unitario_adjudicado is not None:
        return item.precio_unitario_adjudicado
    if item.valor_adjudicado is not None and item.cantidad > 0:
        return (item.valor_adjudicado / item.cantidad).quantize(Decimal("0.01"))
    return None


def subtotal_item_modificacion(item: ItemModificacion) -> Decimal:
    """Subtotal exacto del ítem modificado, usando subtotal declarado si no hay unitario."""
    if item.valor_unitario is not None:
        return item.cantidad_modificada * item.valor_unitario
    if item.subtotal_declarado is not None:
        return item.subtotal_declarado
    return Decimal("0")


def buscar_item_por_descripcion(
    descripcion: str, items_contrato: Sequence[ItemPrecio]
) -> ItemPrecio | None:
    desc_clave = clave_rotulo(descripcion)
    if not desc_clave or not items_contrato:
        return None
    exactos = [it for it in items_contrato if clave_rotulo(it.descripcion) == desc_clave]
    if len(exactos) == 1:
        return exactos[0]
    if len(desc_clave) >= 8:
        parciales = [
            it
            for it in items_contrato
            if desc_clave in clave_rotulo(it.descripcion)
            or clave_rotulo(it.descripcion) in desc_clave
        ]
        if len(parciales) == 1:
            return parciales[0]
    return None


def consolidar_solicitudes_items(
    solicitudes: Sequence[tuple[str, Sequence[ItemModificacion]]],
    expediente: Expediente,
) -> tuple[ItemModificacion, ...]:
    """Consolida múltiples solicitudes de áreas por número de ítem y cruza con el contrato."""
    contrato = _indice_contrato_por_numero(expediente)
    acumulado: dict[tuple[int, str], dict[str, object]] = {}
    orden: list[tuple[int, str]] = []

    for etiqueta_area, lista in solicitudes:
        etiqueta = etiqueta_area.strip() or "Solicitud"
        for item in lista:
            ref = contrato.get(item.numero) if item.numero > 0 else None
            if ref is None and item.numero <= 0:
                ref = buscar_item_por_descripcion(item.descripcion, expediente.items)
            numero_resuelto = ref.numero if ref is not None and item.numero <= 0 else item.numero
            clave = (
                (numero_resuelto, "")
                if numero_resuelto > 0
                else (0, clave_rotulo(item.descripcion)[:80])
            )
            subtotal_item = subtotal_item_modificacion(item)
            if clave not in acumulado:
                orden.append(clave)
                vu = item.valor_unitario
                if vu is None and ref is not None:
                    vu = _precio_unitario_referencia(ref)
                acumulado[clave] = {
                    "numero": numero_resuelto,
                    "descripcion": ref.descripcion if ref is not None and len(ref.descripcion) >= len(item.descripcion) else item.descripcion,
                    "unidad": item.unidad or (ref.unidad if ref is not None else "UND"),
                    "cantidad_inicial": ref.cantidad if ref is not None else item.cantidad_inicial,
                    "cantidad": item.cantidad_modificada,
                    "valor_unitario": vu,
                    "subtotal": subtotal_item,
                    "origenes": [f"{etiqueta} ({_fmt_cant(item.cantidad_modificada)})"],
                    "observaciones": [item.observacion] if item.observacion else [],
                }
                continue

            reg = acumulado[clave]
            reg["cantidad"] = Decimal(reg["cantidad"]) + item.cantidad_modificada  # type: ignore[arg-type]
            reg["subtotal"] = Decimal(reg["subtotal"]) + subtotal_item  # type: ignore[arg-type]
            origenes: list[str] = reg["origenes"]  # type: ignore[assignment]
            origenes.append(f"{etiqueta} ({_fmt_cant(item.cantidad_modificada)})")
            if item.observacion:
                obs: list[str] = reg["observaciones"]  # type: ignore[assignment]
                obs.append(item.observacion)

    resultado: list[ItemModificacion] = []
    for clave in orden:
        reg = acumulado[clave]
        origenes = reg["origenes"]  # type: ignore[assignment]
        observaciones = list(dict.fromkeys(reg["observaciones"]))  # type: ignore[arg-type]
        if len(origenes) > 1:
            observaciones.append("Ítem consolidado de múltiples solicitudes.")
        resultado.append(
            ItemModificacion(
                numero=int(reg["numero"]),  # type: ignore[arg-type]
                descripcion=str(reg["descripcion"]),
                unidad=str(reg["unidad"]),
                cantidad_inicial=Decimal(reg["cantidad_inicial"]),  # type: ignore[arg-type]
                cantidad_modificada=Decimal(reg["cantidad"]),  # type: ignore[arg-type]
                valor_unitario=reg["valor_unitario"],  # type: ignore[arg-type]
                subtotal_declarado=Decimal(reg["subtotal"]),  # type: ignore[arg-type]
                origen_solicitud=" + ".join(origenes),
                observacion=" ".join(observaciones).strip(),
            )
        )
    resultado.sort(key=lambda i: (i.numero if i.numero > 0 else 99999, i.descripcion))
    return tuple(resultado)


def _registros_vigentes(expediente: Expediente) -> tuple[RegistroPresupuestal, ...]:
    return deduplicar_registros_presupuestales(
        expediente.registros_presupuestales
        or ((expediente.registro_presupuestal,) if expediente.registro_presupuestal else ())
    )


def _total_comprometido(registros: tuple[RegistroPresupuestal, ...]) -> Decimal:
    return sum(
        (
            r.valor_actual if r.valor_actual is not None else (r.valor_inicial or Decimal("0"))
            for r in registros
        ),
        Decimal("0"),
    )


def _saldos_cdp(
    expediente: Expediente,
) -> tuple[Decimal | None, tuple[SaldoFuenteCdp, ...]]:
    cdp = expediente.cdp
    if cdp is None:
        return None, ()
    registros = _registros_vigentes(expediente)
    comprometido_total = _total_comprometido(registros)
    base_cdp = cdp.saldo if cdp.saldo is not None else cdp.valor_total
    if base_cdp is None:
        return None, ()
    if cdp.valor_total is not None and comprometido_total > 0 and base_cdp == cdp.valor_total:
        saldo_total = base_cdp - comprometido_total
    else:
        saldo_total = base_cdp

    saldos_fuente: list[SaldoFuenteCdp] = []
    for afectacion in cdp.afectaciones:
        valor_linea = afectacion.valor_inicial or Decimal("0")
        dep_clave = clave_rotulo(afectacion.dependencia)
        usado_linea = Decimal("0")
        for r in registros:
            # Un registro con varias líneas compromete en cada dependencia solo su parte.
            for parte in r.lineas if len(r.lineas) > 1 else (r,):
                r_dep = clave_rotulo(parte.dependencia)
                r_val = parte.valor_actual if parte.valor_actual is not None else (parte.valor_inicial or Decimal("0"))
                if r_dep and (r_dep in dep_clave or dep_clave in r_dep or r_dep.split()[0] == dep_clave.split()[0]):
                    usado_linea += r_val
        saldos_fuente.append(
            SaldoFuenteCdp(
                dependencia=afectacion.dependencia,
                fuente=afectacion.fuente,
                valor_cdp=valor_linea,
                valor_comprometido=usado_linea,
                saldo_disponible=valor_linea - usado_linea,
            )
        )
    return saldo_total, tuple(saldos_fuente)


def _valor_modificacion_efectivo(detalle: DetalleJustificacionModificacion) -> Decimal:
    if detalle.items:
        total_items = sum((subtotal_item_modificacion(i) for i in detalle.items), Decimal("0"))
        if total_items != Decimal("0") or detalle.valor_modificacion is None:
            return total_items
    return detalle.valor_modificacion or Decimal("0")


def _adiciones_previas_sin_actual(
    expediente: Expediente,
    detalle: DetalleJustificacionModificacion,
    valor_mod: Decimal,
    es_adicion_economica: bool,
) -> Decimal:
    """Suma las adiciones previas formalizadas excluyendo una coincidencia de la actual ya guardada."""
    definicion = CATALOGO_MODIFICACIONES.get(detalle.tipo)
    nombre_actual = definicion.nombre if definicion is not None else ""
    excluir_actual = (
        definicion is not None
        and detalle.estado_tramite is EstadoTramiteModificacion.FORMALIZADA
        and es_adicion_economica
        and valor_mod > 0
    )
    total = Decimal("0")
    ya_excluida = False
    for mod in expediente.modificaciones:
        if mod.valor is None or mod.valor <= 0:
            continue
        if (
            excluir_actual
            and not ya_excluida
            and mod.tipo == nombre_actual
            and mod.valor == valor_mod
            and mod.dias == detalle.dias_adicionales
            and mod.nueva_fecha_terminacion == detalle.nueva_fecha_terminacion
        ):
            ya_excluida = True
            continue
        total += mod.valor
    return total


def analizar_viabilidad_modificacion(
    expediente: Expediente,
    informe: InformeSupervision | None,
    detalle: DetalleJustificacionModificacion,
    tope_porcentaje: Decimal = Decimal("50"),
) -> DiagnosticoModificacion:
    """Evalúa topes legales, precios invariables, duplicados y respaldo presupuestal."""
    valor_inicial = expediente.valor_adjudicado or (
        a_decimal(informe.valor_inicial.valor) if informe else None
    )
    valor_mod = _valor_modificacion_efectivo(detalle)
    es_adicion_economica = detalle.tipo in (
        TipoModificacion.ADICION_VALOR,
        TipoModificacion.ADICION_Y_PRORROGA,
    )
    adiciones_previas = _adiciones_previas_sin_actual(
        expediente, detalle, valor_mod, es_adicion_economica
    )
    adicion_acumulada = adiciones_previas + (valor_mod if es_adicion_economica and valor_mod > 0 else Decimal("0"))

    tope_50 = (
        (valor_inicial * tope_porcentaje / Decimal("100")).quantize(Decimal("0.01"))
        if valor_inicial is not None and valor_inicial > 0
        else None
    )
    porcentaje = (
        (adicion_acumulada / valor_inicial * Decimal("100")).quantize(Decimal("0.01"))
        if valor_inicial is not None and valor_inicial > 0 and es_adicion_economica
        else None
    )
    exceso = (
        max(Decimal("0"), adicion_acumulada - tope_50)
        if tope_50 is not None and es_adicion_economica
        else Decimal("0")
    )
    cumple_50 = exceso == Decimal("0")
    nuevo_valor = (
        valor_actual_contrato(valor_inicial, (adicion_acumulada,))
        if valor_inicial is not None and es_adicion_economica
        else (
            valor_inicial + valor_mod
            if valor_inicial is not None and detalle.tipo is TipoModificacion.COMPENSACION_REDUCCION
            else valor_inicial
        )
    )

    contrato = _indice_contrato_por_numero(expediente)
    repetidos: list[int] = []
    nuevos: list[int] = []
    dif_precios: list[str] = []
    dif_redondeo: list[str] = []

    for item in detalle.items:
        if "+" in item.origen_solicitud:
            repetidos.append(item.numero)
        ref = contrato.get(item.numero)
        if ref is None and contrato:
            nuevos.append(item.numero)
        elif ref is not None and item.valor_unitario is not None:
            vu_ref = _precio_unitario_referencia(ref)
            if vu_ref is not None and abs(item.valor_unitario - vu_ref) > Decimal("1"):
                dif_precios.append(
                    f"Ítem {item.numero}: precio en solicitud {formatear_pesos(item.valor_unitario)} "
                    f"difiere del adjudicado ({formatear_pesos(vu_ref)})."
                )
        if item.valor_unitario is not None and item.subtotal_declarado is not None:
            calculado = item.cantidad_modificada * item.valor_unitario
            if abs(calculado - item.subtotal_declarado) > Decimal("0"):
                dif_redondeo.append(
                    f"Ítem {item.numero}: { _fmt_cant(item.cantidad_modificada) } × "
                    f"{formatear_pesos(item.valor_unitario)} = {formatear_pesos(calculado)} "
                    f"(diferencia de {formatear_pesos(abs(calculado - item.subtotal_declarado))} "
                    f"frente a {formatear_pesos(item.subtotal_declarado)})."
                )

    saldo_cdp, saldos_fuente = _saldos_cdp(expediente)
    # Solo se reconoce si lo comprometido es justo el contrato con esta adición. Un exceso por
    # otro valor puede ser de otra modificación, y entonces sí hay que exigir saldo.
    ya_comprometida = (
        es_adicion_economica
        and valor_mod > 0
        and valor_inicial is not None
        and abs(
            _total_comprometido(_registros_vigentes(expediente))
            - (valor_inicial + adiciones_previas + valor_mod)
        )
        <= Decimal("1")
    )
    cumple_cdp = (
        None
        if saldo_cdp is None or not es_adicion_economica or valor_mod <= 0
        else ya_comprometida or valor_mod <= saldo_cdp
    )

    advertencias: list[str] = []
    if not cumple_50 and tope_50 is not None and porcentaje is not None:
        advertencias.append(
            f"EXCESO SOBRE TOPE LEGAL DEL 50 % (Ley 80 de 1993, art. 40, parágrafo): la adición "
            f"solicitada ({formatear_pesos(adicion_acumulada)}, equivalente al "
            f"{formatear_porcentaje(porcentaje)} del valor inicial) supera el máximo legal "
            f"permitido de {formatear_pesos(tope_50)} en {formatear_pesos(exceso)}. "
            "No es viable suscribir el otrosí por el monto completo; debe ajustarse al tope "
            "legal o adelantarse un nuevo proceso de selección por el excedente."
        )
    if repetidos:
        advertencias.append(
            "Ítems repetidos entre solicitudes consolidados: "
            + ", ".join(str(n) for n in repetidos)
            + ". Verificar que no exista duplicidad de pedido entre áreas."
        )
    if cumple_cdp is False and saldo_cdp is not None:
        advertencias.append(
            f"El valor de la adición ({formatear_pesos(valor_mod)}) supera el saldo disponible "
            f"del CDP ({formatear_pesos(saldo_cdp)})."
        )
    if saldos_fuente and es_adicion_economica and valor_mod > 0:
        detalle_fuentes = "; ".join(
            f"{s.dependencia} ({s.fuente}): saldo {formatear_pesos(s.saldo_disponible)}"
            for s in saldos_fuente
        )
        advertencias.append(
            f"Distribución presupuestal del CDP por fuente — {detalle_fuentes}. "
            + (
                "El RP vigente ya incluye esta adición."
                if ya_comprometida
                else "Verificar que el nuevo RP afecte la dependencia con saldo disponible."
            )
        )
    advertencias.extend(dif_precios)

    return DiagnosticoModificacion(
        valor_contrato_inicial=valor_inicial,
        adiciones_previas=adiciones_previas,
        valor_modificacion=valor_mod,
        nuevo_valor_proyectado=nuevo_valor,
        porcentaje_sobre_inicial=porcentaje,
        tope_50_valor=tope_50,
        exceso_tope_50=exceso,
        cumple_tope_50=cumple_50,
        items_repetidos=tuple(repetidos),
        items_nuevos=tuple(nuevos),
        diferencias_precio=tuple(dif_precios),
        diferencias_redondeo=tuple(dif_redondeo),
        saldo_cdp_total=saldo_cdp,
        cumple_cdp=cumple_cdp,
        saldos_por_fuente=saldos_fuente,
        advertencias_criticas=tuple(advertencias),
        adicion_ya_comprometida=ya_comprometida,
    )


def sugerir_ajuste_tope_50(
    items: tuple[ItemModificacion, ...],
    tope_valor: Decimal,
) -> tuple[tuple[ItemModificacion, ...], Decimal]:
    """Propone una reducción de cantidades para encuadrar la solicitud dentro del tope del 50 %.

    Prioriza reducir unidades en ítems repetidos entre áreas y en los ítems de mayor peso,
    conservando la mayor diversidad posible de elementos antes de suprimir un ítem completo.
    """
    actuales = list(items)
    total = sum((subtotal_item_modificacion(i) for i in actuales), Decimal("0"))
    if total <= tope_valor or tope_valor <= 0:
        return tuple(actuales), total

    # Recorre iterativamente reduciendo una unidad al ítem candidato de mayor subtotal.
    while total > tope_valor:
        candidatos = [
            (idx, item)
            for idx, item in enumerate(actuales)
            if item.cantidad_modificada > 0 and (item.valor_unitario or Decimal("0")) > 0
        ]
        if not candidatos:
            break
        candidatos.sort(
            key=lambda par: (
                0 if "+" in par[1].origen_solicitud else 1,
                0 if par[1].cantidad_modificada > 1 else 1,
                -subtotal_item_modificacion(par[1]),
            )
        )
        idx, elegido = candidatos[0]
        nueva_cant = max(Decimal("0"), elegido.cantidad_modificada - Decimal("1"))
        vu = elegido.valor_unitario or Decimal("0")
        actuales[idx] = replace(
            elegido,
            cantidad_modificada=nueva_cant,
            subtotal_declarado=nueva_cant * vu,
            observacion=(
                f"{elegido.observacion} Cantidad ajustada por tope del 50 %.".strip()
            ),
        )
        total = sum((subtotal_item_modificacion(i) for i in actuales), Decimal("0"))

    filtrados = tuple(i for i in actuales if i.cantidad_modificada > 0)
    return filtrados, total


# --------------------------------------------------------------------------------------
# Constructor de justificación y efectos en el informe
# --------------------------------------------------------------------------------------


_ORDEN_SEVERIDAD: dict[Severidad, int] = {
    Severidad.ALTA: 0,
    Severidad.MEDIA: 1,
    Severidad.INFORMATIVA: 2,
}

_ENCABEZADO_ADVERTENCIA: dict[Severidad, str] = {
    Severidad.ALTA: "ADVERTENCIA CRÍTICA DE CONTROL LEGAL",
    Severidad.MEDIA: "ADVERTENCIA DE CONTROL",
    Severidad.INFORMATIVA: "NOTA DE CONTROL",
}


def _ordenar_advertencias(
    advertencias: Sequence[AdvertenciaModificacion],
) -> tuple[AdvertenciaModificacion, ...]:
    return tuple(
        sorted(advertencias, key=lambda a: (_ORDEN_SEVERIDAD[a.severidad], a.codigo))
    )


def advertencias_sin_atender(
    advertencias: Sequence[AdvertenciaModificacion],
    severidad: Severidad = Severidad.ALTA,
) -> tuple[AdvertenciaModificacion, ...]:
    """Advertencias vigentes de la severidad pedida, en orden estable."""
    return _ordenar_advertencias(
        [
            a
            for a in advertencias
            if a.estado is EstadoAdvertencia.VIGENTE and a.severidad is severidad
        ]
    )


def advertencias_aceptadas(
    advertencias: Sequence[AdvertenciaModificacion],
) -> tuple[AdvertenciaModificacion, ...]:
    """Advertencias que el supervisor aceptó dejando una nota motivada."""
    return _ordenar_advertencias(
        [
            a
            for a in advertencias
            if a.estado is EstadoAdvertencia.ACEPTADA and a.nota_supervisor.strip()
        ]
    )


def advertencias_para_constancia(
    advertencias: Sequence[AdvertenciaModificacion],
) -> tuple[AdvertenciaModificacion, ...]:
    """Advertencias que deben quedar escritas en la Sección 7 del informe.

    Entran las vigentes de severidad alta y media, porque condicionan la decisión, y las
    aceptadas con nota, porque la constancia del supervisor es parte de la motivación. Las
    informativas vigentes quedan en la bitácora y no cargan el texto del informe.
    """
    elegidas = [
        a
        for a in advertencias
        if (a.estado is EstadoAdvertencia.VIGENTE and a.severidad is not Severidad.INFORMATIVA)
        or (a.estado is EstadoAdvertencia.ACEPTADA and a.nota_supervisor.strip())
    ]
    return _ordenar_advertencias(elegidas)


def parrafos_de_advertencias(
    advertencias: Sequence[AdvertenciaModificacion],
) -> tuple[str, ...]:
    """Redacta la constancia de advertencias que se escribe al cierre de la Sección 7."""
    parrafos: list[str] = []
    for adv in advertencias_para_constancia(advertencias):
        if adv.estado is EstadoAdvertencia.ACEPTADA:
            parrafos.append(
                f"CONSTANCIA DEL SUPERVISOR: {adv.mensaje} El supervisor dejó constancia "
                f"motivada: {adv.nota_supervisor.strip()}"
            )
            continue
        texto = f"{_ENCABEZADO_ADVERTENCIA[adv.severidad]}: {adv.mensaje}"
        if adv.recomendacion.strip():
            texto = f"{texto} {adv.recomendacion.strip()}"
        parrafos.append(texto)
    return tuple(parrafos)


@dataclass(frozen=True)
class BloqueJustificacion:
    """Contenido estructurado de la Sección 7 listo para texto o Word con tabla de 4 columnas."""

    parrafos_previos: tuple[str, ...]
    filas_tabla: tuple[tuple[str, str, str, str], ...]
    parrafos_posteriores: tuple[str, ...]
    texto_plano: str
    advertencia_critica: str = ""


def _fmt_cant(valor: Decimal) -> str:
    if valor == valor.to_integral_value():
        return str(int(valor))
    return f"{valor.normalize()}"


def _fundamento_sectorial_sugerido(expediente: Expediente, detalle: DetalleJustificacionModificacion) -> str:
    if detalle.fundamento_sectorial.strip():
        return detalle.fundamento_sectorial.strip()
    contexto = clave_rotulo(f"{expediente.objeto} {detalle.area_solicitante}")
    if any(p in contexto for p in ("DEPORT", "BIENESTAR", "APRENDIZ")):
        return (
            "Que los bienes atienden una necesidad institucional identificada desde el Centro, "
            "y se requieren para dar cumplimiento al Plan Nacional de Bienestar al Aprendiz "
            "(Resolución 1-01399 de 2021) y a los programas de formación titulada, en armonía "
            "con el artículo 2 de la Ley 119 de 1994 y los artículos 25 y 27 del Decreto 249 de 2004."
        )
    if any(p in contexto for p in ("SENALIZACION", "SST", "SEGURIDAD", "SG SST")):
        return (
            "Que los bienes atienden una necesidad identificada desde el interior del Centro, y "
            "se requieren para dar cumplimiento a la Resolución 2400 de 1979 del Ministerio de "
            "Trabajo y a las Normas Técnicas Colombianas NTC 1461, NTC 4695 y NTC 1931 sobre "
            "colores y señales de seguridad."
        )
    return (
        "Que los bienes o servicios atienden una necesidad sobreviniente y verificable del "
        "Centro de Formación, en cumplimiento de los principios de planeación y economía de la "
        "Ley 80 de 1993, la Ley 1150 de 2007 y el Decreto 1082 de 2015."
    )


def construir_constancia_modificacion(informe: InformeSupervision) -> str:
    """Constancia histórica breve de la modificación para el informe final o de pago.

    Omite la tabla de solicitud y las advertencias de trámite: sirve cuando la
    modificación ya se formalizó y el informe GCCON-F-031 se emite para pago o cierre.
    """
    detalle = informe.detalle_modificacion
    if not detalle.activa:
        return ""
    definicion = CATALOGO_MODIFICACIONES.get(detalle.tipo)
    etiqueta_tipo = definicion.nombre.lower() if definicion else "modificación contractual"
    partes = [f"Constancia histórica: se tramitó una {etiqueta_tipo}"]
    numero_adicion = informe.adicion.valor.strip()
    if numero_adicion and numero_adicion.upper() != "N/A":
        partes[0] += f" (adición N.º {numero_adicion})"
    numero_prorroga = informe.prorroga.valor.strip()
    if numero_prorroga and numero_prorroga.upper() != "N/A":
        partes[0] += f" (prórroga N.º {numero_prorroga})"
    clausulas: list[str] = []
    if detalle.valor_modificacion is not None and detalle.valor_modificacion > 0:
        clausulas.append(
            f"por valor de {formatear_pesos(detalle.valor_modificacion)}"
        )
    if detalle.dias_adicionales > 0:
        clausulas.append(f"con {detalle.dias_adicionales} días adicionales de plazo")
    valor_actual = informe.valor_actual.valor.strip()
    if valor_actual and valor_actual.upper() != "N/A":
        clausulas.append(f"quedando el valor vigente del contrato en {valor_actual}")
    fecha_fin = informe.fecha_terminacion.valor.strip()
    if detalle.dias_adicionales > 0 and fecha_fin and fecha_fin.upper() != "N/A":
        clausulas.append(f"y la fecha de terminación en {fecha_fin}")
    if clausulas:
        partes.append(", ".join(clausulas))
    frase = " ".join(partes) + "."
    return (
        f"{frase} El soporte completo de la solicitud y su justificación técnica "
        "reposan en el informe de modificación correspondiente."
    )


def construir_bloque_justificacion(
    expediente: Expediente,
    informe: InformeSupervision,
    detalle: DetalleJustificacionModificacion,
    diagnostico: DiagnosticoModificacion | None = None,
    advertencias: Sequence[AdvertenciaModificacion] = (),
) -> BloqueJustificacion:
    """Construye la narrativa lógica y jurídica de la Sección 7 acorde al tipo de modificación."""
    if not detalle.activa or detalle.tipo is TipoModificacion.NINGUNA:
        texto = informe.justificacion_modificacion.strip() or "N/A"
        return BloqueJustificacion((texto,), (), (), texto)

    diag = diagnostico or analizar_viabilidad_modificacion(expediente, informe, detalle)
    solicitante = detalle.area_solicitante.strip() or "el área requirente del Centro"
    necesidad = detalle.necesidad_tecnica.strip()
    sectorial = _fundamento_sectorial_sugerido(expediente, detalle)
    tipo = detalle.tipo

    previos: list[str] = [
        f"El Centro de Gestión Agroempresarial del Oriente requiere modificar el contrato en "
        f"atención a la necesidad identificada por {solicitante}."
    ]
    if necesidad:
        previos.append(necesidad)

    filas_tabla = tuple(
        (
            str(item.numero),
            item.descripcion,
            (item.unidad or "UND").upper(),
            _fmt_cant(item.cantidad_modificada),
        )
        for item in detalle.items
    )
    if filas_tabla:
        previos.append("Que las necesidades identificadas corresponden a los siguientes elementos:")

    posteriores: list[str] = []
    if tipo is TipoModificacion.ADICION_VALOR:
        posteriores.append(
            "Que el contrato adicional consiste esencialmente en la adición de cantidades de "
            "elementos contenidos en el contrato inicial, conservando los precios unitarios ofertados."
        )
    elif tipo is TipoModificacion.PRORROGA_PLAZO:
        fin_nueva = formatear_fecha(detalle.nueva_fecha_terminacion) or "por definir"
        posteriores.append(
            f"Que la modificación consiste en prorrogar el plazo de ejecución en "
            f"{detalle.dias_adicionales} días calendario (nueva fecha proyectada de terminación: "
            f"{fin_nueva}), sin incrementar el valor del contrato."
        )
    elif tipo is TipoModificacion.ADICION_Y_PRORROGA:
        fin_nueva = formatear_fecha(detalle.nueva_fecha_terminacion) or "por definir"
        posteriores.append(
            f"Que la modificación consiste en adicionar cantidades de elementos contenidos en el "
            f"contrato inicial y prorrogar el plazo de ejecución en {detalle.dias_adicionales} días "
            f"calendario (nueva fecha proyectada de terminación: {fin_nueva})."
        )
    elif tipo is TipoModificacion.COMPENSACION_REDUCCION:
        posteriores.append(
            "Que la modificación consiste en ajustar o compensar cantidades y/o especificaciones "
            "técnicas equivalentes o superiores frente a los ítems inicialmente contratados, sin "
            "incrementar el valor total comprometido."
        )
    elif tipo is TipoModificacion.SUSPENSION_REINICIO:
        desde = formatear_fecha(detalle.fecha_suspension) or "por definir"
        hasta = formatear_fecha(detalle.fecha_reinicio) or "hasta que cese la causal"
        posteriores.append(
            f"Que por causal objetiva no imputable al contratista, en los términos de la cláusula "
            f"de Suspensión del clausulado anexo GCCON-F-021, se requiere suspender temporalmente "
            f"la ejecución del contrato desde el {desde} hasta el {hasta} ({detalle.dias_adicionales} días), "
            "manteniendo vigentes las pólizas proporcionalmente al término de suspensión."
        )
    else:
        if detalle.cesionario_nombre.strip():
            posteriores.append(
                f"Que se solicita autorizar la cesión contractual a favor de {detalle.cesionario_nombre} "
                f"(CC/NIT {detalle.cesionario_documento or 'por verificar'}), previa comprobación "
                "de requisitos habilitantes iguales o superiores e inexistencia de inhabilidades, "
                "conforme al artículo 41 de la Ley 80 de 1993."
            )
        else:
            posteriores.append(
                f"Que se requiere ajustar la condición operativa pactada (de «{detalle.clausula_anterior or 'condición inicial'}» "
                f"a «{detalle.clausula_nueva or 'nueva condición'}») para asegurar la adecuada ejecución."
            )

    if detalle.acuerdo_contratista:
        posteriores.append(
            "Que mediante comunicación sostenida con el Contratista, ambas partes están de "
            "acuerdo con formalizar la presente modificación al contrato."
        )

    posteriores.append(sectorial)

    if detalle.conserva_condiciones:
        posteriores.append(
            "Que el contrato conserva las mismas condiciones originales, con la única "
            "modificación aquí descrita."
        )

    if tipo in (TipoModificacion.ADICION_VALOR, TipoModificacion.ADICION_Y_PRORROGA):
        valor = diag.valor_modificacion
        fuente_txt = (
            f" con cargo a {detalle.fuente_presupuestal.strip()}"
            if detalle.fuente_presupuestal.strip()
            else ""
        )
        posteriores.append(
            f"Que por lo anterior, se hace necesario adicionar al presente contrato recursos "
            f"presupuestales por valor de {pesos_en_letras(valor)} ({formatear_pesos_oo(valor)})"
            f"{fuente_txt}, en atención a que no implica modificación sustancial ni altera el "
            "objeto del contrato y sólo amplía el alcance del contrato inicial."
        )
    elif tipo is TipoModificacion.COMPENSACION_REDUCCION:
        if diag.valor_modificacion < 0:
            posteriores.append(
                f"Que la presente modificación genera una reducción neta de "
                f"{pesos_en_letras(abs(diag.valor_modificacion))} "
                f"({formatear_pesos_oo(abs(diag.valor_modificacion))}), saldo que deberá "
                "liberarse del registro presupuestal."
            )
        else:
            posteriores.append(
                "Que la compensación de cantidades mantiene el equilibrio económico del contrato "
                "sin requerir recursos presupuestales adicionales ($0.oo)."
            )

    if detalle.notas_adicionales.strip():
        posteriores.append(detalle.notas_adicionales.strip())

    advertencia = ""
    if advertencias:
        posteriores.extend(parrafos_de_advertencias(advertencias))
        vigentes_altas = advertencias_sin_atender(advertencias)
        if vigentes_altas:
            advertencia = vigentes_altas[0].mensaje
    elif not diag.cumple_tope_50:
        advertencia = diag.advertencias_criticas[0]
        posteriores.append(f"ADVERTENCIA CRÍTICA DE CONTROL LEGAL: {advertencia}")

    lineas_plano = list(previos)
    for num, desc, uni, cant in filas_tabla:
        lineas_plano.append(f"- Ítem {num} | {desc} | {uni} | Cant.: {cant}")
    lineas_plano.extend(posteriores)

    return BloqueJustificacion(
        parrafos_previos=tuple(previos),
        filas_tabla=filas_tabla,
        parrafos_posteriores=tuple(posteriores),
        texto_plano="\n\n".join(lineas_plano),
        advertencia_critica=advertencia,
    )


def _obligaciones_para_modificacion(
    obligaciones: tuple[Obligacion, ...],
    modo_obligaciones: str,
) -> tuple[Obligacion, ...]:
    if modo_obligaciones != "sin_ejecucion":
        return obligaciones
    actualizadas: list[Obligacion] = []
    for ob in obligaciones:
        clave = clave_rotulo(ob.texto)
        es_garantia_confirmada = (
            ("GARANTIA" in clave or "POLIZA" in clave)
            and ob.resaltado is EstadoResaltado.NINGUNO
            and bool(ob.actividad.strip())
        )
        if es_garantia_confirmada:
            actualizadas.append(ob)
            continue
        actualizadas.append(
            replace(
                ob,
                actividad="Esta actividad no se ha ejecutado",
                evidencia="N/A",
                resaltado=EstadoResaltado.NINGUNO,
            )
        )
    return tuple(actualizadas)


def resumen_cambios_informe(
    antes: InformeSupervision,
    despues: InformeSupervision,
    detalle: DetalleJustificacionModificacion,
    diagnostico: DiagnosticoModificacion,
    advertencias: Sequence[AdvertenciaModificacion] = (),
) -> tuple[CambioInforme, ...]:
    """Documenta exactamente qué cambia en el informe GCCON-F-031 y por qué."""
    if not detalle.activa or detalle.tipo is TipoModificacion.NINGUNA:
        return ()

    definicion = CATALOGO_MODIFICACIONES[detalle.tipo]
    cambios: list[CambioInforme] = []

    pares = (
        ("Aspectos generales", "ADICIÓN NRO.", antes.adicion.valor, despues.adicion.valor,
         "En solicitud previa permanece en N/A hasta perfeccionar el otrosí; en seguimiento formalizado registra el número de adición."),
        ("Aspectos generales", "VALOR ACTUAL DEL CONTRATO", antes.valor_actual.valor, despues.valor_actual.valor,
         "Refleja el valor vigente antes o después de formalizar la modificación."),
        ("Aspectos generales", "PRÓRROGA NRO.", antes.prorroga.valor, despues.prorroga.valor,
         "Solo se actualiza cuando la prórroga ya fue formalizada en SECOP II."),
        ("Aspectos generales", "FECHA DE TERMINACIÓN", antes.fecha_terminacion.valor, despues.fecha_terminacion.valor,
         "Se ajusta a la nueva fecha cuando la prórroga está formalizada."),
        ("Sección 7", "JUSTIFICACIÓN PARA LA MODIFICACIÓN", antes.justificacion_modificacion[:60], despues.justificacion_modificacion[:60],
         f"Construida acorde a «{definicion.nombre}» con tabla de 4 columnas y fundamento normativo."),
        ("Sección 8", "CERTIFICACIÓN", antes.certificacion[-55:], despues.certificacion[-55:],
         "Cambia la autorización de pago por autorización del trámite modificatorio cuando es solicitud previa."),
    )
    for seccion, campo, val_a, val_d, motivo in pares:
        if val_a != val_d:
            cambios.append(CambioInforme(seccion, campo, val_a, val_d, motivo))

    if antes.obligaciones != despues.obligaciones:
        cambios.append(
            CambioInforme(
                "Ejecución contractual",
                "OBLIGACIONES",
                f"{len(antes.obligaciones)} obligaciones en borrador/seguimiento",
                "Marcadas como «Esta actividad no se ha ejecutado» / «N/A»",
                "Corresponde a informe previo a la entrega de bienes (como en CO1.PCCNTR.8641245).",
            )
        )

    if detalle.tipo in (
        TipoModificacion.ADICION_VALOR,
        TipoModificacion.ADICION_Y_PRORROGA,
        TipoModificacion.PRORROGA_PLAZO,
        TipoModificacion.SUSPENSION_REINICIO,
    ):
        cambios.append(
            CambioInforme(
                "Garantías contractuales",
                "PÓLIZA / AMPAROS",
                "Cobertura inicial del contrato",
                "Requiere certificado modificatorio en valor y/o vigencia",
                "Obligación prevista en Decreto 1082 de 2015, art. 2.2.1.2.3.1.1 y clausulado GCCON-F-021.",
            )
        )

    vigentes = advertencias_sin_atender(advertencias)
    aceptadas = advertencias_aceptadas(advertencias)
    if vigentes or aceptadas:
        cambios.append(
            CambioInforme(
                "Control de advertencias",
                "SECCIÓN 7 · CONSTANCIA DE ADVERTENCIAS",
                f"{len(advertencias)} advertencias registradas en la bitácora",
                f"{len(vigentes)} sin resolver y {len(aceptadas)} aceptadas con nota",
                "Las vigentes de severidad alta y media y las aceptadas con nota se escriben "
                "en la Sección 7 y condicionan la certificación.",
            )
        )
    if not diagnostico.cumple_tope_50:
        cambios.append(
            CambioInforme(
                "Control legal y financiero",
                "TOPE 50 % (LEY 80 ART. 40)",
                formatear_pesos(diagnostico.tope_50_valor),
                f"{formatear_pesos(diagnostico.valor_modificacion)} ({formatear_porcentaje(diagnostico.porcentaje_sobre_inicial)})",
                f"Advertencia crítica: excede el tope legal en {formatear_pesos(diagnostico.exceso_tope_50)}.",
            )
        )
    return tuple(cambios)


def aplicar_modificacion_a_informe(
    expediente: Expediente,
    informe: InformeSupervision,
    detalle: DetalleJustificacionModificacion,
    fecha_corte: date,
    *,
    modo_obligaciones: str = "conservar",
    advertencias: Sequence[AdvertenciaModificacion] = (),
) -> tuple[InformeSupervision, tuple[CambioInforme, ...], DiagnosticoModificacion]:
    """Aplica la modificación sobre una copia del informe, manteniendo coherencia total."""
    diagnostico = analizar_viabilidad_modificacion(expediente, informe, detalle)
    if not detalle.activa or detalle.tipo is TipoModificacion.NINGUNA:
        actualizado = replace(
            informe,
            detalle_modificacion=DetalleJustificacionModificacion(activa=False),
            justificacion_modificacion="N/A",
            certificacion=CERTIFICACION_PREDETERMINADA,
        )
        return actualizado, (), diagnostico

    definicion = CATALOGO_MODIFICACIONES[detalle.tipo]
    bloque = construir_bloque_justificacion(
        expediente, informe, detalle, diagnostico, advertencias
    )

    # 1. Aspectos generales según estado del trámite
    adicion_campo = informe.adicion
    prorroga_campo = informe.prorroga
    valor_actual_campo = informe.valor_actual
    fecha_fin_campo = informe.fecha_terminacion
    valor_inicial_num = diagnostico.valor_contrato_inicial

    if detalle.estado_tramite is EstadoTramiteModificacion.SOLICITUD_PREVIA:
        adicion_campo = Campo("N/A", informe.adicion.origen)
        prorroga_campo = Campo("N/A", informe.prorroga.origen)
        if valor_inicial_num is not None:
            valor_actual_campo = Campo(formatear_pesos(valor_inicial_num), informe.valor_inicial.origen)
        if expediente.fecha_terminacion is not None:
            fecha_fin_campo = Campo(formatear_fecha(expediente.fecha_terminacion), informe.fecha_terminacion.origen)
    else:
        if detalle.tipo in (TipoModificacion.ADICION_VALOR, TipoModificacion.ADICION_Y_PRORROGA):
            adicion_campo = Campo("1", informe.adicion.origen)
            if diagnostico.nuevo_valor_proyectado is not None:
                valor_actual_campo = Campo(formatear_pesos(diagnostico.nuevo_valor_proyectado))
        elif detalle.tipo is TipoModificacion.COMPENSACION_REDUCCION and diagnostico.nuevo_valor_proyectado is not None:
            valor_actual_campo = Campo(formatear_pesos(diagnostico.nuevo_valor_proyectado))
        if detalle.tipo in (TipoModificacion.PRORROGA_PLAZO, TipoModificacion.ADICION_Y_PRORROGA, TipoModificacion.SUSPENSION_REINICIO):
            if detalle.dias_adicionales > 0:
                prorroga_campo = Campo(f"1 ({detalle.dias_adicionales} días)")
            if detalle.nueva_fecha_terminacion is not None:
                fecha_fin_campo = Campo(formatear_fecha(detalle.nueva_fecha_terminacion))
            elif expediente.fecha_terminacion is not None and detalle.dias_adicionales > 0:
                fecha_fin_campo = Campo(
                    formatear_fecha(expediente.fecha_terminacion + timedelta(days=detalle.dias_adicionales))
                )

    # 2. Certificación coherente con el trámite
    if detalle.estado_tramite is EstadoTramiteModificacion.SOLICITUD_PREVIA:
        impedimentos: list[str] = []
        constancias = [
            f"{adv.mensaje.rstrip('.')} ({adv.nota_supervisor.strip()})"
            for adv in advertencias_aceptadas(advertencias)
        ]
        if advertencias:
            impedimentos.extend(
                adv.mensaje for adv in advertencias_sin_atender(advertencias)
            )
        elif diagnostico.cumple_tope_50 is False and diagnostico.tope_50_valor is not None:
            impedimentos.append(
                "la adición acumulada solicitada excede el tope calculado de "
                f"{formatear_pesos(diagnostico.tope_50_valor)} en "
                f"{formatear_pesos(diagnostico.exceso_tope_50)}"
            )
        if (
            not advertencias
            and diagnostico.cumple_cdp is False
            and diagnostico.saldo_cdp_total is not None
        ):
            impedimentos.append(
                "el valor solicitado supera el saldo disponible del certificado de "
                f"disponibilidad presupuestal ({formatear_pesos(diagnostico.saldo_cdp_total)}) "
                f"en {formatear_pesos(diagnostico.valor_modificacion - diagnostico.saldo_cdp_total)}"
            )

        if impedimentos and advertencias:
            certificacion = (
                "Con la firma de este informe, en mi calidad de supervisor(a), dejo constancia "
                "de que la solicitud fue revisada con la información disponible en SECOP II. "
                "El análisis dejó advertencias sin resolver: "
                + " ".join(impedimentos)
                + " En consecuencia, este informe no autoriza la suscripción del otrosí por el "
                "valor presentado. Antes de continuar, corrija las condiciones indicadas y "
                "verifique los demás requisitos legales, presupuestales y contractuales."
            )
        elif impedimentos:
            certificacion = (
                "Con la firma de este informe, en mi calidad de supervisor(a), dejo constancia "
                "de que la solicitud fue revisada con la información disponible en SECOP II. "
                "El análisis identificó estas condiciones: "
                + "; ".join(impedimentos)
                + ". En consecuencia, este informe no autoriza la suscripción del otrosí por el "
                "valor presentado. Antes de continuar, corrija las condiciones indicadas y "
                "verifique los demás requisitos legales, presupuestales y contractuales."
            )
        else:
            certificacion = (
                "Con la firma del presente informe, en mi calidad de supervisor(a), previa revisión "
                "de los documentos en la plataforma SECOP II, certifico el cumplimiento a cabalidad "
                "de las obligaciones establecidas en el contrato por parte del contratista y la plena "
                "autonomía en desarrollo de sus actividades durante el respectivo periodo. Con base en "
                f"lo anterior, {definicion.verbo_autorizacion}."
            )
            if constancias:
                certificacion = (
                    f"{certificacion} Se deja constancia motivada sobre: "
                    + "; ".join(constancias)
                    + "."
                )
    else:
        certificacion = CERTIFICACION_PREDETERMINADA

    # 3. Obligaciones y observaciones
    obligaciones = _obligaciones_para_modificacion(informe.obligaciones, modo_obligaciones)
    avance = () if modo_obligaciones == "sin_ejecucion" else informe.avance_financiero

    notas_obs: list[str] = []
    if detalle.estado_tramite is EstadoTramiteModificacion.SOLICITUD_PREVIA:
        notas_obs.append(
            f"Informe emitido para sustentar {definicion.nombre.lower()}."
        )
    if bloque.advertencia_critica:
        notas_obs.append(bloque.advertencia_critica)
    pendientes = advertencias_sin_atender(advertencias)
    if pendientes:
        notas_obs.append(
            f"La Sección 7 registra {len(pendientes)} "
            + ("advertencia" if len(pendientes) == 1 else "advertencias")
            + " de severidad alta sin resolver en la bitácora de la modificación."
        )
    observaciones = " ".join(notas_obs).strip() or informe.observaciones
    constancia = (
        informe.constancia_firma
        if informe.constancia_firma.strip() and informe.resaltado_constancia is EstadoResaltado.NINGUNO
        else f"Para constancia se firma a los {fecha_en_palabras(fecha_corte)}."
    )

    actualizado = replace(
        informe,
        adicion=adicion_campo,
        prorroga=prorroga_campo,
        valor_actual=valor_actual_campo,
        fecha_terminacion=fecha_fin_campo,
        obligaciones=obligaciones,
        avance_financiero=avance,
        justificacion_modificacion=bloque.texto_plano,
        detalle_modificacion=detalle,
        certificacion=certificacion,
        observaciones=observaciones,
        resaltado_observaciones=EstadoResaltado.NINGUNO,
        constancia_firma=constancia,
        resaltado_constancia=EstadoResaltado.NINGUNO,
    )
    cambios = resumen_cambios_informe(
        informe, actualizado, detalle, diagnostico, advertencias
    )
    return actualizado, cambios, diagnostico


_ORIGENES_GENERICOS = frozenset({"", "SOLICITUD", "MANUAL", "CONTRATO"})


def _areas_desde_items(items: Sequence[ItemModificacion]) -> str:
    vistas: list[str] = []
    for item in items:
        for trozo in item.origen_solicitud.split("+"):
            limpio = trozo.split("(", 1)[0].strip()
            if clave_rotulo(limpio) in _ORIGENES_GENERICOS:
                continue
            if limpio not in vistas:
                vistas.append(limpio)
    return ", ".join(vistas)


def completar_detalle_minimo(
    expediente: Expediente,
    informe: InformeSupervision | None,
    detalle: DetalleJustificacionModificacion,
) -> DetalleJustificacionModificacion:
    """Completa área, necesidad y CDP desde los materiales y el expediente si quedaron vacíos."""
    if not detalle.activa or detalle.tipo is TipoModificacion.NINGUNA:
        return detalle

    area = detalle.area_solicitante.strip()
    if not area:
        area = _areas_desde_items(detalle.items) or "el área requirente del Centro"

    necesidad = detalle.necesidad_tecnica.strip()
    if not necesidad:
        objeto = colapsar_espacios(
            expediente.objeto or (informe.objeto.valor if informe is not None else "")
        )
        if detalle.items:
            sufijo_obj = f" dentro del objeto «{objeto[:140]}»" if objeto else ""
            necesidad = (
                "Atender requerimiento adicional de materiales y elementos necesarios para "
                f"cumplir adecuadamente la ejecución{sufijo_obj}."
            )
        else:
            necesidad = CATALOGO_MODIFICACIONES[detalle.tipo].resumen

    fuente = detalle.fuente_presupuestal.strip()
    if (
        not fuente
        and detalle.tipo in (TipoModificacion.ADICION_VALOR, TipoModificacion.ADICION_Y_PRORROGA)
        and expediente.cdp is not None
        and expediente.cdp.numero.strip()
    ):
        fuente = f"CDP {expediente.cdp.numero.strip()}"

    return replace(
        detalle,
        area_solicitante=area,
        necesidad_tecnica=necesidad,
        fuente_presupuestal=fuente,
    )
