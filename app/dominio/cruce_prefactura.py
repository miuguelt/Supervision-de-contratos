"""Funciones puras de emparejamiento y cruce entre prefactura, contrato y entrega."""

from __future__ import annotations

from decimal import Decimal

from app.dominio.modelos import (
    Certeza,
    Expediente,
    InformeSupervision,
    Severidad,
    VerificacionEntrega,
)
from app.dominio.modelos_prefactura import (
    CENTAVO,
    NIT_SENA_BASE,
    TOLERANCIA_REDONDEO,
    ComparacionItemPrefactura,
    DatosPrefactura,
    EstadoCruceItem,
    HallazgoPrefactura,
    ItemPrefactura,
)
from app.dominio.normalizacion import clave_rotulo, formatear_pesos, solo_digitos
from app.dominio.reporte_items import FilaItemContrato

_PALABRAS_VACIAS = frozenset(
    {
        "DE", "DEL", "LA", "LAS", "EL", "LOS", "EN", "CON", "PARA", "POR",
        "Y", "O", "A", "AL", "UN", "UNA", "UND", "UNIDAD", "UNIDADES",
    }
)


def _nit_base(valor: str) -> str:
    """Obtiene los dígitos base de un NIT descartando el dígito de verificación si viene."""
    texto = (valor or "").strip()
    if "-" in texto:
        texto = texto.split("-", 1)[0]
    return solo_digitos(texto)


def _tokens_significativos(texto: str) -> frozenset[str]:
    clave = clave_rotulo(texto)
    return frozenset(tok for tok in clave.split() if len(tok) >= 3 and tok not in _PALABRAS_VACIAS)


def _emparejar_item_contrato(
    item: ItemPrefactura,
    filas_contrato: tuple[FilaItemContrato, ...],
) -> FilaItemContrato | None:
    """Empareja un ítem de la prefactura con la fila correspondiente del contrato."""
    desc_clave = clave_rotulo(item.descripcion)
    if desc_clave:
        for fila in filas_contrato:
            if clave_rotulo(fila.descripcion) == desc_clave:
                return fila
    tokens_pref = _tokens_significativos(item.descripcion)
    mejor: tuple[float, FilaItemContrato | None] = (0.0, None)
    if tokens_pref:
        for fila in filas_contrato:
            tokens_c = _tokens_significativos(fila.descripcion)
            if not tokens_c:
                continue
            inter = len(tokens_pref & tokens_c)
            if inter == 0:
                continue
            puntaje = inter / len(tokens_pref | tokens_c)
            if puntaje > mejor[0]:
                mejor = (puntaje, fila)
    if mejor[1] is not None and mejor[0] >= 0.45:
        return mejor[1]
    if item.numero > 0:
        for fila in filas_contrato:
            if fila.numero == item.numero:
                return fila
    return None


def cantidades_recibidas_por_clave(
    verificacion_entrega: VerificacionEntrega | None,
    recibida_id: str,
) -> dict[str, Decimal]:
    """Obtiene cantidades recibidas indexadas por clave de descripción o número."""
    mapa: dict[str, Decimal] = {}
    if verificacion_entrega is None or not recibida_id:
        return mapa
    recibida = next(
        (r for r in verificacion_entrega.recibidas if r.identificador == recibida_id),
        None,
    )
    if recibida is None:
        return mapa
    por_elemento = {e.identificador: e for e in verificacion_entrega.elementos}
    for partida in recibida.partidas:
        elem = por_elemento.get(partida.elemento_id)
        if elem is None:
            continue
        desc_k = f"desc:{clave_rotulo(elem.descripcion)[:80].strip()}"
        mapa[desc_k] = mapa.get(desc_k, Decimal("0")) + partida.cantidad
        if elem.numero > 0:
            num_k = f"num:{elem.numero}"
            mapa[num_k] = mapa.get(num_k, Decimal("0")) + partida.cantidad
    return mapa


def _buscar_cantidad_recibida(
    fila: FilaItemContrato,
    mapa_recibidas: dict[str, Decimal],
) -> Decimal | None:
    if not mapa_recibidas:
        return None
    desc_k = f"desc:{clave_rotulo(fila.descripcion)[:80].strip()}"
    if desc_k in mapa_recibidas:
        return mapa_recibidas[desc_k]
    return mapa_recibidas.get(f"num:{fila.numero}")


def _formatear_cantidad(valor: Decimal) -> str:
    return format(valor.normalize(), "f")


def validar_partes_y_contrato(
    datos: DatosPrefactura,
    expediente: Expediente,
    informe: InformeSupervision | None,
    hallazgos: list[HallazgoPrefactura],
) -> None:
    """Verifica NIT emisor, NIT del SENA (899999034-1) y referencia del contrato."""
    nit_contrato = (
        (informe.documento_contratista.valor if informe is not None else "").strip()
        or expediente.nit_adjudicatario
    )
    base_emisor = _nit_base(datos.nit_emisor)
    base_contrato = _nit_base(nit_contrato)
    if not base_emisor:
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-PARTES-01", categoria="partes", severidad=Severidad.MEDIA,
            certeza=Certeza.SIN_VERIFICAR, titulo="NIT del emisor sin verificar",
            detalle="No se logró leer el NIT del contratista emisor en la prefactura.",
        ))
    elif base_contrato and base_emisor != base_contrato:
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-PARTES-02", categoria="partes", severidad=Severidad.ALTA,
            certeza=Certeza.VERIFICADO, titulo="El NIT del emisor no coincide con el contratista",
            detalle=f"La prefactura indica NIT {datos.nit_emisor} y el contrato corresponde a NIT {nit_contrato}.",
        ))

    base_adq = _nit_base(datos.nit_adquirente)
    if not base_adq:
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-PARTES-03", categoria="partes", severidad=Severidad.MEDIA,
            certeza=Certeza.SIN_VERIFICAR, titulo="NIT del adquirente sin verificar",
            detalle="No se identificó el NIT del SENA (899999034-1) en los datos del cliente.",
        ))
    elif base_adq != NIT_SENA_BASE:
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-PARTES-04", categoria="partes", severidad=Severidad.ALTA,
            certeza=Certeza.VERIFICADO, titulo="El NIT del adquirente no corresponde al SENA",
            detalle=f"La prefactura registra NIT {datos.nit_adquirente}, distinto al NIT institucional del SENA (899999034-1).",
        ))

    numero_contrato = (
        (informe.numero_contrato.valor if informe is not None else "").strip()
        or expediente.numero_contrato
    )
    referencias_validas = {
        clave_rotulo(r) for r in (numero_contrato, expediente.numero_proceso) if r and r.strip()
    }
    ref_pref = clave_rotulo(datos.referencia_contrato)
    if not ref_pref:
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-CONT-01", categoria="contrato", severidad=Severidad.MEDIA,
            certeza=Certeza.SIN_VERIFICAR, titulo="Referencia del contrato ausente",
            detalle="No se encontró el número de contrato o de proceso en la prefactura.",
        ))
    elif referencias_validas and not any(ref in ref_pref or ref_pref in ref for ref in referencias_validas):
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-CONT-02", categoria="contrato", severidad=Severidad.ALTA,
            certeza=Certeza.VERIFICADO, titulo="La referencia del contrato no coincide",
            detalle=f"La prefactura cita «{datos.referencia_contrato}», pero el contrato activo es «{numero_contrato or expediente.numero_proceso}».",
        ))


def _agregar_novedad(
    hallazgos: list[HallazgoPrefactura], codigo: str, categoria: str, titulo: str, detalle: str
) -> None:
    hallazgos.append(HallazgoPrefactura(
        codigo=codigo, categoria=categoria, severidad=Severidad.ALTA,
        certeza=Certeza.VERIFICADO, titulo=titulo, detalle=detalle,
    ))


def cruzar_item(
    item: ItemPrefactura,
    filas_contrato: tuple[FilaItemContrato, ...],
    mapa_recibidas: dict[str, Decimal],
    hallazgos: list[HallazgoPrefactura],
) -> tuple[ComparacionItemPrefactura, Decimal | None]:
    """Cruza una línea de la prefactura contra el contrato vigente y lo recibido en Paso 5."""
    fila = _emparejar_item_contrato(item, filas_contrato)
    total_calc = (
        (item.cantidad * item.precio_unitario).quantize(CENTAVO)
        if item.cantidad is not None and item.precio_unitario is not None
        else None
    )
    if fila is None:
        _agregar_novedad(
            hallazgos, "PF-ITEM-01", "items", f"Ítem {item.numero} no encontrado en el contrato",
            f"«{item.descripcion}» no coincide con ningún ítem del contrato vigente.",
        )
        return (ComparacionItemPrefactura(
            item.numero, item.descripcion, None, "", EstadoCruceItem.NO_ENCONTRADO,
            item.cantidad, None, None, item.precio_unitario, None, item.total_linea,
            total_calc, None, "No figura en los ítems vigentes del contrato.",
        ), total_calc)

    cantidad_recibida = _buscar_cantidad_recibida(fila, mapa_recibidas)
    if item.sin_verificar or item.cantidad is None or item.precio_unitario is None:
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-ITEM-02", categoria="lectura", severidad=Severidad.MEDIA,
            certeza=Certeza.SIN_VERIFICAR, titulo=f"Ítem {item.numero} requiere revisión manual",
            detalle=f"No se pudo verificar cantidad o precio unitario de «{item.descripcion}».",
        ))
        return (ComparacionItemPrefactura(
            item.numero, item.descripcion, fila.numero, fila.descripcion, EstadoCruceItem.SIN_VERIFICAR,
            item.cantidad, fila.cantidad_vigente, cantidad_recibida, item.precio_unitario,
            fila.precio_unitario, item.total_linea, total_calc, None,
            item.nota_extraccion or "Datos incompletos en la lectura del PDF.",
        ), total_calc)

    notas_error: list[str] = []
    estado = EstadoCruceItem.CONFORME
    diferencia: Decimal | None = None

    if fila.precio_unitario is not None and item.precio_unitario.quantize(CENTAVO) != fila.precio_unitario:
        estado = EstadoCruceItem.PRECIO_DISTINTO
        diferencia = (item.precio_unitario - fila.precio_unitario).quantize(CENTAVO)
        nota = f"Precio unitario {formatear_pesos(item.precio_unitario)} distinto al pactado ({formatear_pesos(fila.precio_unitario)})."
        notas_error.append(nota)
        _agregar_novedad(hallazgos, "PF-ITEM-03", "items", f"Precio unitario distinto en el ítem {item.numero}", f"«{fila.descripcion}»: {nota}")

    if item.cantidad > fila.cantidad_vigente:
        estado = EstadoCruceItem.CANTIDAD_EXCEDIDA if estado is EstadoCruceItem.CONFORME else estado
        nota = f"Cantidad facturada ({_formatear_cantidad(item.cantidad)}) supera la contratada ({_formatear_cantidad(fila.cantidad_vigente)})."
        notas_error.append(nota)
        _agregar_novedad(hallazgos, "PF-ITEM-04", "items", f"Cantidad excedida en el ítem {item.numero}", f"«{fila.descripcion}»: {nota}")

    if cantidad_recibida is not None and item.cantidad > cantidad_recibida:
        estado = EstadoCruceItem.EXCEDE_RECIBIDO if estado is EstadoCruceItem.CONFORME else estado
        nota = f"Cantidad facturada ({_formatear_cantidad(item.cantidad)}) supera lo recibido en el Paso 5 ({_formatear_cantidad(cantidad_recibida)})."
        notas_error.append(nota)
        _agregar_novedad(hallazgos, "PF-ENT-01", "entrega", f"Ítem {item.numero} supera lo recibido", f"«{fila.descripcion}»: {nota}")

    if item.total_linea is not None and total_calc is not None and abs(total_calc - item.total_linea) > TOLERANCIA_REDONDEO:
        estado = EstadoCruceItem.ERROR_ARITMETICO if estado is EstadoCruceItem.CONFORME else estado
        diferencia = (item.total_linea - total_calc).quantize(CENTAVO)
        nota = f"Total de línea {formatear_pesos(item.total_linea)} no coincide con cantidad × precio unitario ({formatear_pesos(total_calc)})."
        notas_error.append(nota)
        _agregar_novedad(hallazgos, "PF-ARIT-01", "aritmetica", f"Error aritmético en el ítem {item.numero}", f"«{fila.descripcion}»: {nota}")

    detalle_fila = " ".join(notas_error) if notas_error else "Coincide con el contrato vigente."
    if not notas_error and fila.precio_unitario is None:
        estado = EstadoCruceItem.SIN_VERIFICAR
        detalle_fila = "Precio unitario del contrato sin verificar en el expediente."
        hallazgos.append(HallazgoPrefactura(
            codigo="PF-ITEM-05", categoria="items", severidad=Severidad.MEDIA,
            certeza=Certeza.SIN_VERIFICAR, titulo=f"Precio contractual sin verificar para el ítem {item.numero}",
            detalle=f"«{fila.descripcion}» no tiene precio unitario verificable en el contrato.",
        ))

    return (ComparacionItemPrefactura(
        item.numero, item.descripcion, fila.numero, fila.descripcion, estado,
        item.cantidad, fila.cantidad_vigente, cantidad_recibida, item.precio_unitario,
        fila.precio_unitario, item.total_linea, total_calc, diferencia, detalle_fila,
    ), total_calc)
