"""Lógica pura de verificación de entrega de elementos constitutivos del contrato.

Este módulo no hace entrada ni salida: recibe los datos del expediente, las acciones del
supervisor o del enlace público y el instante ``ahora``, y devuelve un nuevo estado
inmutable de ``VerificacionEntrega``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from app.dominio.modelos import (
    AccionBitacora,
    AporteAdicion,
    BitacoraModificaciones,
    ElementoEntrega,
    EstadoElementoEntrega,
    EstadoRecibidaEntrega,
    EvidenciaEntrega,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    PartidaRecibida,
    RecibidaEntrega,
    VerificacionEntrega,
)
from app.dominio.modificaciones import buscar_item_por_descripcion
from app.dominio.normalizacion import clave_rotulo, colapsar_espacios, formatear_fecha


@dataclass(frozen=True)
class AporteLote:
    """Incremento que una adición concreta aporta a un ítem."""

    clave: str
    numero: int
    descripcion: str
    unidad: str
    cantidad: Decimal


@dataclass(frozen=True)
class LoteAdicion:
    """Una adición o modificación con los incrementos que aportó al alcance del contrato."""

    secuencia: int
    etiqueta: str
    registrado: datetime | None = None
    en_curso: bool = False
    aportes: tuple[AporteLote, ...] = ()


def _clave_origen(origen_item: str, numero: int, descripcion: str) -> str:
    """Genera una clave estable para reconocer un mismo ítem al resincronizar."""
    resumen = clave_rotulo(descripcion)[:48].strip()
    return f"{origen_item}:{numero}:{resumen}"


def _cantidad_positiva(valor: Decimal | None, predeterminado: Decimal = Decimal(1)) -> Decimal:
    if valor is None or valor <= Decimal(0):
        return predeterminado
    return valor


def _clave_item(numero: int, descripcion: str) -> str:
    """Clave de emparejamiento de un ítem entre el contrato y las adiciones."""
    if numero > 0:
        return f"num:{numero}"
    return f"desc:{clave_rotulo(descripcion)[:80].strip()}"


def _items_con_descripcion(items: tuple[ItemModificacion, ...]) -> tuple[ItemModificacion, ...]:
    return tuple(item for item in items if colapsar_espacios(item.descripcion))


def _acumulado_por_clave(
    items: tuple[ItemModificacion, ...]
) -> dict[str, tuple[ItemModificacion, Decimal]]:
    """Resume una foto de la Sección 7 como cantidad acumulada por ítem."""
    resumen: dict[str, tuple[ItemModificacion, Decimal]] = {}
    for item in items:
        clave = _clave_item(item.numero, item.descripcion)
        previo = resumen.get(clave)
        acumulado = (previo[1] if previo is not None else Decimal(0)) + item.cantidad_modificada
        resumen[clave] = (item, acumulado)
    return resumen


def _etiqueta_lote(secuencia: int, registrado: datetime | None, en_curso: bool) -> str:
    sufijo = ""
    if registrado is not None:
        sufijo = f" ({formatear_fecha(registrado.date())})"
    elif en_curso:
        sufijo = " (en trámite, sin aplicar)"
    return f"Adición {secuencia}{sufijo}"


def lotes_de_adicion(
    informe: InformeSupervision | None,
    bitacora: BitacoraModificaciones | None = None,
) -> tuple[LoteAdicion, ...]:
    """Reconstruye lo que aportó cada adición al alcance contratado.

    Cada asiento ``MODIFICACION_APLICADA`` guarda la Sección 7 completa del momento, y esa
    tabla es acumulativa: la segunda adición se suma a la primera en la misma lista. Por eso
    los asientos no se suman entre sí; se comparan en orden y de cada uno se toma solo el
    incremento frente al anterior. Así la suma de los aportes equivale siempre a la última
    foto registrada, sin contar dos veces una adición ni perder la que vino antes de una
    prórroga posterior.

    Un asiento idéntico al anterior es una reaplicación de la misma adición, no una nueva, y
    no aporta nada.
    """
    fotos: list[tuple[tuple[ItemModificacion, ...], datetime | None, bool]] = []
    if bitacora is not None:
        for asiento in bitacora.asientos:
            if asiento.accion is not AccionBitacora.MODIFICACION_APLICADA:
                continue
            items = _items_con_descripcion(asiento.items)
            if not items:
                continue
            if fotos and fotos[-1][0] == items:
                continue
            fotos.append((items, asiento.registrado, False))

    detalle = informe.detalle_modificacion if informe is not None else None
    if detalle is not None and detalle.activa:
        vigentes = _items_con_descripcion(detalle.items)
        if vigentes and (not fotos or fotos[-1][0] != vigentes):
            fotos.append((vigentes, None, True))

    lotes: list[LoteAdicion] = []
    previo: dict[str, tuple[ItemModificacion, Decimal]] = {}
    for indice, (items, registrado, en_curso) in enumerate(fotos, start=1):
        actual = _acumulado_por_clave(items)
        aportes: list[AporteLote] = []
        for clave, (item, acumulado) in actual.items():
            antes = previo[clave][1] if clave in previo else Decimal(0)
            incremento = acumulado - antes
            if incremento == Decimal(0):
                continue
            aportes.append(
                AporteLote(
                    clave=clave,
                    numero=item.numero,
                    descripcion=colapsar_espacios(item.descripcion),
                    unidad=colapsar_espacios(item.unidad) or "UND",
                    cantidad=incremento,
                )
            )
        for clave, (item, acumulado) in previo.items():
            if clave in actual or acumulado == Decimal(0):
                continue
            aportes.append(
                AporteLote(
                    clave=clave,
                    numero=item.numero,
                    descripcion=colapsar_espacios(item.descripcion),
                    unidad=colapsar_espacios(item.unidad) or "UND",
                    cantidad=-acumulado,
                )
            )
        lotes.append(
            LoteAdicion(
                secuencia=indice,
                etiqueta=_etiqueta_lote(indice, registrado, en_curso),
                registrado=registrado,
                en_curso=en_curso,
                aportes=tuple(aportes),
            )
        )
        previo = actual

    return tuple(lote for lote in lotes if lote.aportes)


@dataclass
class _FilaEntrega:
    """Fila en construcción de la lista de entrega, con su desglose por adición."""

    identificador: str
    origen_item: str
    numero: int
    descripcion: str
    unidad: str
    cantidad_base: Decimal
    claves: set[str]
    aportes: list[AporteAdicion]

    @property
    def cantidad_adicionada(self) -> Decimal:
        return sum((a.cantidad for a in self.aportes), Decimal(0))


def _filas_del_contrato(expediente: Expediente) -> list[_FilaEntrega]:
    filas: list[_FilaEntrega] = []
    for indice, item in enumerate(expediente.items, start=1):
        numero = item.numero if item.numero > 0 else indice
        descripcion = colapsar_espacios(item.descripcion)
        if not descripcion:
            continue
        clave_fila = _clave_origen("contrato", numero, descripcion)
        if any(_clave_origen("contrato", f.numero, f.descripcion) == clave_fila for f in filas):
            continue
        filas.append(
            _FilaEntrega(
                identificador=f"c-{numero}-{indice}",
                origen_item="contrato",
                numero=numero,
                descripcion=descripcion,
                unidad=colapsar_espacios(item.unidad),
                cantidad_base=_cantidad_positiva(item.cantidad),
                claves={
                    _clave_item(item.numero, item.descripcion),
                    _clave_item(0, item.descripcion),
                },
                aportes=[],
            )
        )
    return filas


def _fila_para_aporte(
    aporte: AporteLote, filas: list[_FilaEntrega], expediente: Expediente
) -> _FilaEntrega | None:
    """Ubica la fila a la que pertenece un aporte: la del contrato si existe, o la suya."""
    for fila in filas:
        if aporte.clave in fila.claves:
            return fila
    clave_descripcion = _clave_item(0, aporte.descripcion)
    for fila in filas:
        if clave_descripcion in fila.claves:
            return fila
    referencia = buscar_item_por_descripcion(aporte.descripcion, expediente.items)
    if referencia is not None:
        clave_referencia = _clave_item(referencia.numero, referencia.descripcion)
        for fila in filas:
            if clave_referencia in fila.claves:
                return fila
    return None


def filas_de_entrega(
    expediente: Expediente, lotes: tuple[LoteAdicion, ...]
) -> tuple[list[_FilaEntrega], tuple[str, ...]]:
    """Arma una fila por elemento físico, con el total consolidado y su desglose.

    Un ítem de adición que corresponde a un ítem del contrato no genera fila aparte: suma
    sobre la del contrato, para que quien recibe cuente una sola vez y el pendiente se mida
    contra el alcance vigente.
    """
    filas = _filas_del_contrato(expediente)
    avisos: list[str] = []

    for lote in lotes:
        for aporte in lote.aportes:
            fila = _fila_para_aporte(aporte, filas, expediente)
            if fila is None:
                if aporte.cantidad <= Decimal(0):
                    continue
                fila = _FilaEntrega(
                    identificador=f"a-{len(filas) + 1}",
                    origen_item="adicion",
                    numero=0,
                    descripcion=aporte.descripcion,
                    unidad=aporte.unidad,
                    cantidad_base=Decimal(0),
                    claves={aporte.clave, _clave_item(0, aporte.descripcion)},
                    aportes=[],
                )
                filas.append(fila)
            else:
                fila.claves.add(aporte.clave)
                fila.claves.add(_clave_item(0, aporte.descripcion))
            fila.aportes.append(
                AporteAdicion(
                    secuencia=lote.secuencia,
                    etiqueta=lote.etiqueta,
                    cantidad=aporte.cantidad,
                )
            )

    definitivas: list[_FilaEntrega] = []
    for fila in filas:
        if fila.origen_item == "adicion" and fila.cantidad_adicionada <= Decimal(0):
            saldo = format(fila.cantidad_adicionada.normalize(), "f")
            avisos.append(
                f"El ítem «{fila.descripcion}» quedó con un saldo de {saldo} unidades tras los "
                "ajustes de la modificación, así que no entra a la lista de entrega."
            )
            continue
        definitivas.append(fila)

    siguiente = max((f.numero for f in definitivas if f.origen_item == "contrato"), default=0) + 1
    for fila in definitivas:
        if fila.origen_item == "adicion":
            fila.numero = siguiente
            siguiente += 1
    return definitivas, tuple(avisos)


def avisos_de_adiciones(
    expediente: Expediente,
    informe: InformeSupervision | None = None,
    bitacora: BitacoraModificaciones | None = None,
) -> tuple[str, ...]:
    """Enumera los ítems de adición que no pudieron entrar a la lista de entrega."""
    _, avisos = filas_de_entrega(expediente, lotes_de_adicion(informe, bitacora))
    return avisos


def conteo_elementos_con_adicion(
    expediente: Expediente,
    informe: InformeSupervision | None = None,
    bitacora: BitacoraModificaciones | None = None,
) -> int:
    """Cuenta los elementos de entrega cuyo alcance creció por una adición.

    Sirve para distinguir en la lista de contratos cuál de varios análisis del mismo proceso
    tiene la adición incorporada: sin ese dato, dos filas idénticas llevan a abrir la que no
    la tiene y a concluir que las cantidades no se suman.
    """
    filas, _ = filas_de_entrega(expediente, lotes_de_adicion(informe, bitacora))
    return sum(1 for fila in filas if fila.cantidad_adicionada > Decimal(0))


def _claves_repetidas(filas: list[_FilaEntrega]) -> frozenset[str]:
    """Claves cortas que comparten dos adiciones con descripciones que empiezan igual."""
    claves = [
        _clave_origen("adicion", 0, fila.descripcion)
        for fila in filas
        if fila.origen_item == "adicion"
    ]
    return frozenset(clave for clave in claves if claves.count(clave) > 1)


def _elemento_desde_fila(
    fila: _FilaEntrega, repetidas: frozenset[str] = frozenset()
) -> ElementoEntrega:
    adicionada = max(Decimal(0), fila.cantidad_adicionada)
    if fila.origen_item == "adicion":
        total = _cantidad_positiva(adicionada)
    else:
        total = fila.cantidad_base + adicionada
    clave = _clave_origen(
        fila.origen_item,
        fila.numero if fila.origen_item == "contrato" else 0,
        fila.descripcion,
    )
    if clave in repetidas:
        # La clave corta no distingue «Kit … tipo A» de «Kit … tipo B»: se usa la descripción
        # completa. Lo ya verificado con la clave corta se reconoce por su descripción.
        clave = f"adicion:0:{clave_rotulo(fila.descripcion)}"
    return ElementoEntrega(
        identificador=fila.identificador,
        numero=fila.numero,
        descripcion=fila.descripcion,
        unidad=fila.unidad,
        cantidad_contratada=total,
        origen_item=fila.origen_item,
        clave_origen=clave,
        cantidad_base=fila.cantidad_base,
        cantidad_adicionada=adicionada,
        aportes=tuple(fila.aportes),
    )


def _remapear_partidas(
    recibidas: tuple[RecibidaEntrega, ...], equivalencias: dict[str, str]
) -> tuple[RecibidaEntrega, ...]:
    """Traslada las partidas de un elemento fusionado al elemento que lo absorbió."""
    if not equivalencias:
        return recibidas
    nuevas: list[RecibidaEntrega] = []
    for recibida in recibidas:
        agrupadas: dict[str, PartidaRecibida] = {}
        for partida in recibida.partidas:
            destino = equivalencias.get(partida.elemento_id, partida.elemento_id)
            previa = agrupadas.get(destino)
            if previa is None:
                agrupadas[destino] = replace(partida, elemento_id=destino)
            else:
                agrupadas[destino] = replace(
                    previa,
                    cantidad=previa.cantidad + partida.cantidad,
                    observacion=previa.observacion or partida.observacion,
                )
        nuevas.append(replace(recibida, partidas=tuple(agrupadas.values())))
    return tuple(nuevas)


def sincronizar_elementos_desde_expediente(
    verificacion: VerificacionEntrega,
    expediente: Expediente,
    informe: InformeSupervision | None = None,
    *,
    bitacora: BitacoraModificaciones | None = None,
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Sincroniza los elementos del contrato y sus adiciones preservando lo ya verificado."""
    filas, _ = filas_de_entrega(expediente, lotes_de_adicion(informe, bitacora))

    previos_por_clave = {
        elem.clave_origen: elem for elem in verificacion.elementos if elem.clave_origen
    }
    previos_por_descripcion: dict[str, ElementoEntrega] = {}
    for elem in verificacion.elementos:
        if elem.origen_item == "manual":
            continue
        previos_por_descripcion.setdefault(_clave_item(0, elem.descripcion), elem)

    nuevos: list[ElementoEntrega] = []
    equivalencias: dict[str, str] = {}
    repetidas = _claves_repetidas(filas)

    for fila in filas:
        base = _elemento_desde_fila(fila, repetidas)
        previo = previos_por_clave.get(base.clave_origen)
        if previo is None:
            # Un ítem que antes figuraba como fila de adición y ahora corresponde a un ítem del
            # contrato, o que cambió de número, se reconoce por descripción para no perder sus
            # chulos ni sus fotos.
            previo = previos_por_descripcion.get(_clave_item(0, fila.descripcion))
        if previo is None:
            nuevos.append(base)
            continue
        if previo.identificador != base.identificador:
            equivalencias[previo.identificador] = base.identificador
        nuevos.append(
            replace(
                previo,
                identificador=base.identificador,
                numero=base.numero,
                descripcion=base.descripcion,
                unidad=base.unidad,
                cantidad_contratada=base.cantidad_contratada,
                origen_item=base.origen_item,
                clave_origen=base.clave_origen,
                cantidad_base=base.cantidad_base,
                cantidad_adicionada=base.cantidad_adicionada,
                aportes=base.aportes,
            )
        )

    siguiente_numero = max((e.numero for e in nuevos), default=0) + 1
    for elem in verificacion.elementos:
        if elem.origen_item == "manual":
            nuevos.append(replace(elem, numero=siguiente_numero))
            siguiente_numero += 1

    actualizada = replace(
        verificacion,
        elementos=tuple(nuevos),
        recibidas=_remapear_partidas(verificacion.recibidas, equivalencias),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )
    if equivalencias and actualizada.recibidas:
        # Solo cuando una fila absorbió a otra: el acumulado del elemento resultante se vuelve
        # a leer de las partidas ya trasladadas. Fuera de ese caso no se recalcula, para no
        # borrar cantidades registradas directamente sobre el elemento.
        return recalcular_elementos_desde_recibidas(actualizada)
    return actualizada


def agregar_elemento_manual(
    verificacion: VerificacionEntrega,
    *,
    identificador: str,
    descripcion: str,
    unidad: str = "",
    cantidad_contratada: Decimal = Decimal(1),
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Agrega un elemento manual a la lista de entrega."""
    limpia = colapsar_espacios(descripcion)
    if not limpia:
        raise ValueError("La descripción del elemento es obligatoria.")
    if cantidad_contratada <= Decimal(0):
        raise ValueError("La cantidad contratada debe ser mayor que cero.")
    siguiente = max((e.numero for e in verificacion.elementos), default=0) + 1
    nuevo = ElementoEntrega(
        identificador=identificador,
        numero=siguiente,
        descripcion=limpia,
        unidad=colapsar_espacios(unidad),
        cantidad_contratada=cantidad_contratada,
        origen_item="manual",
        clave_origen=_clave_origen("manual", siguiente, limpia),
    )
    return replace(
        verificacion,
        elementos=(*verificacion.elementos, nuevo),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def editar_elemento_manual(
    verificacion: VerificacionEntrega,
    elemento_id: str,
    *,
    descripcion: str,
    unidad: str = "",
    cantidad_contratada: Decimal = Decimal(1),
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Edita un elemento manual existente."""
    limpia = colapsar_espacios(descripcion)
    if not limpia:
        raise ValueError("La descripción del elemento es obligatoria.")
    if cantidad_contratada <= Decimal(0):
        raise ValueError("La cantidad contratada debe ser mayor que cero.")

    encontrado = False
    actualizados: list[ElementoEntrega] = []
    for elem in verificacion.elementos:
        if elem.identificador != elemento_id:
            actualizados.append(elem)
            continue
        if elem.origen_item != "manual":
            raise ValueError("Solo se pueden editar elementos agregados manualmente.")
        encontrado = True
        actualizados.append(
            replace(
                elem,
                descripcion=limpia,
                unidad=colapsar_espacios(unidad),
                cantidad_contratada=cantidad_contratada,
            )
        )
    if not encontrado:
        raise KeyError(f"No existe el elemento {elemento_id}.")

    return replace(
        verificacion,
        elementos=tuple(actualizados),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def eliminar_elemento_manual(
    verificacion: VerificacionEntrega,
    elemento_id: str,
    *,
    ahora: datetime | None = None,
) -> tuple[VerificacionEntrega, ElementoEntrega]:
    """Elimina un elemento manual y devuelve el elemento retirado con sus evidencias."""
    retirado: ElementoEntrega | None = None
    restantes: list[ElementoEntrega] = []
    for elem in verificacion.elementos:
        if elem.identificador != elemento_id:
            restantes.append(elem)
            continue
        if elem.origen_item != "manual":
            raise ValueError("Solo se pueden eliminar elementos agregados manualmente.")
        retirado = elem
    if retirado is None:
        raise KeyError(f"No existe el elemento {elemento_id}.")

    return (
        replace(
            verificacion,
            elementos=tuple(restantes),
            actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
        ),
        retirado,
    )


def registrar_verificacion_elemento(
    verificacion: VerificacionEntrega,
    elemento_id: str,
    *,
    estado: EstadoElementoEntrega | None = None,
    cantidad_recibida: Decimal | None = None,
    observacion: str | None = None,
    verificador: str = "",
    ahora: datetime | None = None,
    via_publica: bool = False,
) -> VerificacionEntrega:
    """Actualiza el chulo, la cantidad recibida y la observación de un elemento."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada y no admite cambios.")
    if cantidad_recibida is not None and cantidad_recibida < Decimal(0):
        raise ValueError("La cantidad recibida no puede ser negativa.")

    encontrado = False
    actualizados: list[ElementoEntrega] = []
    quien = colapsar_espacios(verificador)

    for elem in verificacion.elementos:
        if elem.identificador != elemento_id:
            actualizados.append(elem)
            continue
        encontrado = True
        estado_final, cantidad_final = _resolver_estado_y_cantidad(
            elem.cantidad_contratada, estado, cantidad_recibida
        )
        nota_final = elem.observacion if observacion is None else observacion.strip()
        if estado_final is EstadoElementoEntrega.PENDIENTE:
            actualizados.append(
                replace(
                    elem,
                    estado=estado_final,
                    cantidad_recibida=cantidad_final,
                    observacion=nota_final,
                    verificado_por="",
                    verificado_en=None,
                    via_publica=False,
                )
            )
        else:
            actualizados.append(
                replace(
                    elem,
                    estado=estado_final,
                    cantidad_recibida=cantidad_final,
                    observacion=nota_final,
                    verificado_por=quien or elem.verificado_por,
                    verificado_en=ahora if ahora is not None else elem.verificado_en,
                    via_publica=via_publica,
                )
            )

    if not encontrado:
        raise KeyError(f"No existe el elemento {elemento_id}.")

    return replace(
        verificacion,
        elementos=tuple(actualizados),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def _resolver_estado_y_cantidad(
    cantidad_contratada: Decimal,
    estado: EstadoElementoEntrega | None,
    cantidad_recibida: Decimal | None,
) -> tuple[EstadoElementoEntrega, Decimal | None]:
    if estado is None:
        if cantidad_recibida is None or cantidad_recibida <= Decimal(0):
            return EstadoElementoEntrega.PENDIENTE, None
        if cantidad_recibida >= cantidad_contratada:
            return EstadoElementoEntrega.RECIBIDO, cantidad_recibida
        return EstadoElementoEntrega.PARCIAL, cantidad_recibida

    if estado is EstadoElementoEntrega.PENDIENTE:
        return EstadoElementoEntrega.PENDIENTE, None
    if estado is EstadoElementoEntrega.RECIBIDO:
        return (
            EstadoElementoEntrega.RECIBIDO,
            cantidad_recibida if cantidad_recibida is not None else cantidad_contratada,
        )
    return (
        EstadoElementoEntrega.PARCIAL,
        cantidad_recibida if cantidad_recibida is not None else Decimal(0),
    )


def agregar_evidencia_elemento(
    verificacion: VerificacionEntrega,
    elemento_id: str,
    evidencia: EvidenciaEntrega,
    *,
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Asocia una foto o soporte documental a un elemento del contrato."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada y no admite cambios.")

    encontrado = False
    actualizados: list[ElementoEntrega] = []
    for elem in verificacion.elementos:
        if elem.identificador != elemento_id:
            actualizados.append(elem)
            continue
        encontrado = True
        actualizados.append(replace(elem, evidencias=(*elem.evidencias, evidencia)))

    if not encontrado:
        raise KeyError(f"No existe el elemento {elemento_id}.")

    return replace(
        verificacion,
        elementos=tuple(actualizados),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def eliminar_evidencia_elemento(
    verificacion: VerificacionEntrega,
    elemento_id: str,
    evidencia_id: str,
    *,
    solo_recibida_id: str | None = None,
    ahora: datetime | None = None,
) -> tuple[VerificacionEntrega, EvidenciaEntrega]:
    """Retira una evidencia asociada a un elemento y devuelve el registro eliminado."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada y no admite cambios.")

    encontrado_elemento = False
    eliminada: EvidenciaEntrega | None = None
    actualizados: list[ElementoEntrega] = []
    for elem in verificacion.elementos:
        if elem.identificador != elemento_id:
            actualizados.append(elem)
            continue
        encontrado_elemento = True
        restantes: list[EvidenciaEntrega] = []
        for ev in elem.evidencias:
            if ev.identificador == evidencia_id:
                if solo_recibida_id is not None and ev.recibida_id != solo_recibida_id:
                    raise ValueError(
                        "Solo se pueden eliminar evidencias de la recibida en curso."
                    )
                eliminada = ev
            else:
                restantes.append(ev)
        actualizados.append(replace(elem, evidencias=tuple(restantes)))

    if not encontrado_elemento:
        raise KeyError(f"No existe el elemento {elemento_id}.")
    if eliminada is None:
        raise KeyError(f"No existe la evidencia {evidencia_id}.")

    return (
        replace(
            verificacion,
            elementos=tuple(actualizados),
            actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
        ),
        eliminada,
    )


def configurar_enlace_publico(
    verificacion: VerificacionEntrega,
    *,
    activo: bool | None = None,
    token: str | None = None,
    cerrada: bool | None = None,
    responsable: str = "",
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Actualiza el estado del enlace público y el cierre de la recepción."""
    nuevo_token = verificacion.token_publico if token is None else token.strip()
    nuevo_activo = verificacion.enlace_publico_activo if activo is None else activo
    if nuevo_activo and not nuevo_token:
        raise ValueError("Se requiere un token para activar el enlace público.")

    nueva_cerrada = verificacion.cerrada if cerrada is None else cerrada
    cerrada_en = verificacion.cerrada_en
    cerrada_por = verificacion.cerrada_por
    if cerrada is True:
        cerrada_en = ahora if ahora is not None else verificacion.cerrada_en
        cerrada_por = colapsar_espacios(responsable)
    elif cerrada is False:
        cerrada_en = None
        cerrada_por = ""

    return replace(
        verificacion,
        token_publico=nuevo_token,
        enlace_publico_activo=nuevo_activo,
        cerrada=nueva_cerrada,
        cerrada_en=cerrada_en,
        cerrada_por=cerrada_por,
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def recibida_en_curso(verificacion: VerificacionEntrega) -> RecibidaEntrega | None:
    """Devuelve la recibida actualmente en curso, si existe."""
    for recibida in verificacion.recibidas:
        if recibida.estado is EstadoRecibidaEntrega.EN_CURSO:
            return recibida
    return None


def recalcular_elementos_desde_recibidas(verificacion: VerificacionEntrega) -> VerificacionEntrega:
    """Recalcula el acumulado y el estado de cada elemento a partir de las recibidas activas."""
    if not verificacion.recibidas:
        return verificacion

    acumulados: dict[str, Decimal] = {}
    ultimas: dict[str, PartidaRecibida] = {}
    for recibida in verificacion.recibidas:
        if recibida.estado is EstadoRecibidaEntrega.ANULADA:
            continue
        for partida in recibida.partidas:
            if partida.cantidad <= Decimal(0):
                continue
            acumulados[partida.elemento_id] = (
                acumulados.get(partida.elemento_id, Decimal(0)) + partida.cantidad
            )
            ultimas[partida.elemento_id] = partida

    actualizados: list[ElementoEntrega] = []
    for elem in verificacion.elementos:
        total_rec = acumulados.get(elem.identificador, Decimal(0))
        ultima = ultimas.get(elem.identificador)
        if total_rec <= Decimal(0) or ultima is None:
            actualizados.append(
                replace(
                    elem,
                    cantidad_recibida=None,
                    estado=EstadoElementoEntrega.PENDIENTE,
                    verificado_por="",
                    verificado_en=None,
                    via_publica=False,
                )
            )
            continue
        estado = (
            EstadoElementoEntrega.RECIBIDO
            if total_rec >= elem.cantidad_contratada
            else EstadoElementoEntrega.PARCIAL
        )
        nota_final = ultima.observacion or elem.observacion
        actualizados.append(
            replace(
                elem,
                cantidad_recibida=total_rec,
                estado=estado,
                observacion=nota_final,
                verificado_por=ultima.registrado_por or elem.verificado_por,
                verificado_en=ultima.registrado_en or elem.verificado_en,
                via_publica=ultima.via_publica,
            )
        )
    return replace(verificacion, elementos=tuple(actualizados))


def _consolidar_legado_si_aplica(
    verificacion: VerificacionEntrega,
    *,
    recibida_legado_id: str,
    ahora: datetime | None,
) -> tuple[RecibidaEntrega, ...]:
    """Si existían cantidades previas sin historial de recibidas, las conserva en Recibida #1."""
    if verificacion.recibidas:
        return verificacion.recibidas
    partidas_previas: list[PartidaRecibida] = []
    primer_autor = ""
    primera_fecha: datetime | None = None
    hubo_publica = False
    for elem in verificacion.elementos:
        if elem.cantidad_recibida is not None and elem.cantidad_recibida > Decimal(0):
            partidas_previas.append(
                PartidaRecibida(
                    elemento_id=elem.identificador,
                    cantidad=elem.cantidad_recibida,
                    observacion=elem.observacion,
                    registrado_por=elem.verificado_por,
                    registrado_en=elem.verificado_en,
                    via_publica=elem.via_publica,
                )
            )
            if not primer_autor and elem.verificado_por:
                primer_autor = elem.verificado_por
            if primera_fecha is None and elem.verificado_en is not None:
                primera_fecha = elem.verificado_en
            hubo_publica = hubo_publica or elem.via_publica
    if not partidas_previas:
        return ()
    legada = RecibidaEntrega(
        identificador=recibida_legado_id or "rec-prev",
        numero=1,
        estado=EstadoRecibidaEntrega.FINALIZADA,
        iniciada_en=primera_fecha or ahora,
        finalizada_en=primera_fecha or ahora,
        recibido_por=primer_autor,
        observacion="Registro previo consolidado",
        via_publica=hubo_publica,
        partidas=tuple(partidas_previas),
    )
    return (legada,)


def asegurar_recibida_en_curso(
    verificacion: VerificacionEntrega,
    *,
    recibida_id: str,
    recibido_por: str = "",
    entregado_por: str = "",
    numero_remision: str = "",
    observacion: str = "",
    via_publica: bool = False,
    recibida_legado_id: str = "",
    ahora: datetime | None = None,
) -> tuple[VerificacionEntrega, RecibidaEntrega]:
    """Obtiene la recibida en curso o abre una nueva recibida numerada."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada y no admite nuevas recibidas.")

    recibe_limpio = colapsar_espacios(recibido_por)
    entrega_limpio = colapsar_espacios(entregado_por)
    remision_limpia = colapsar_espacios(numero_remision)
    obs_limpia = observacion.strip()

    actual = recibida_en_curso(verificacion)
    if actual is not None:
        actualizada = replace(
            actual,
            recibido_por=recibe_limpio or actual.recibido_por,
            entregado_por=entrega_limpio or actual.entregado_por,
            numero_remision=remision_limpia or actual.numero_remision,
            observacion=obs_limpia or actual.observacion,
        )
        if actualizada == actual:
            return verificacion, actual
        recibidas = tuple(
            actualizada if r.identificador == actual.identificador else r
            for r in verificacion.recibidas
        )
        nueva_verif = replace(
            verificacion,
            recibidas=recibidas,
            actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
        )
        return nueva_verif, actualizada

    if not recibida_id.strip():
        raise ValueError("Se requiere un identificador para abrir la recibida.")

    base_recibidas = _consolidar_legado_si_aplica(
        verificacion,
        recibida_legado_id=recibida_legado_id or f"{recibida_id}-prev",
        ahora=ahora,
    )
    siguiente_num = max((r.numero for r in base_recibidas), default=0) + 1
    nueva = RecibidaEntrega(
        identificador=recibida_id.strip(),
        numero=siguiente_num,
        estado=EstadoRecibidaEntrega.EN_CURSO,
        iniciada_en=ahora,
        recibido_por=recibe_limpio,
        entregado_por=entrega_limpio,
        numero_remision=remision_limpia,
        observacion=obs_limpia,
        via_publica=via_publica,
    )
    nueva_verif = replace(
        verificacion,
        recibidas=(*base_recibidas, nueva),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )
    return nueva_verif, nueva


def actualizar_datos_recibida(
    verificacion: VerificacionEntrega,
    recibida_id: str,
    *,
    recibido_por: str | None = None,
    entregado_por: str | None = None,
    numero_remision: str | None = None,
    observacion: str | None = None,
    firma_recibe_archivo: str | None = None,
    firma_entrega_archivo: str | None = None,
    solo_en_curso: bool = False,
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Actualiza los datos de cabecera o firmas de una recibida existente."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada y no admite cambios.")

    encontrada = False
    actualizadas: list[RecibidaEntrega] = []
    for rec in verificacion.recibidas:
        if rec.identificador != recibida_id:
            actualizadas.append(rec)
            continue
        if rec.estado is EstadoRecibidaEntrega.ANULADA:
            raise ValueError("No se puede modificar una recibida anulada.")
        if solo_en_curso and rec.estado is not EstadoRecibidaEntrega.EN_CURSO:
            raise ValueError("Solo se puede modificar la recibida en curso.")
        encontrada = True
        actualizadas.append(
            replace(
                rec,
                recibido_por=rec.recibido_por if recibido_por is None else colapsar_espacios(recibido_por),
                entregado_por=rec.entregado_por if entregado_por is None else colapsar_espacios(entregado_por),
                numero_remision=rec.numero_remision if numero_remision is None else colapsar_espacios(numero_remision),
                observacion=rec.observacion if observacion is None else observacion.strip(),
                firma_recibe_archivo=(
                    rec.firma_recibe_archivo if firma_recibe_archivo is None else firma_recibe_archivo.strip()
                ),
                firma_entrega_archivo=(
                    rec.firma_entrega_archivo if firma_entrega_archivo is None else firma_entrega_archivo.strip()
                ),
            )
        )
    if not encontrada:
        raise KeyError(f"No existe la recibida {recibida_id}.")

    return replace(
        verificacion,
        recibidas=tuple(actualizadas),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def registrar_partida_recibida(
    verificacion: VerificacionEntrega,
    elemento_id: str,
    *,
    cantidad: Decimal,
    observacion: str | None = None,
    verificador: str = "",
    via_publica: bool = False,
    permitir_excedente: bool = False,
    recibida_id: str = "",
    recibida_legado_id: str = "",
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Registra o retira la cantidad recibida de un elemento en la recibida en curso."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada y no admite cambios.")
    if cantidad < Decimal(0):
        raise ValueError("La cantidad recibida no puede ser negativa.")

    objetivo = next((e for e in verificacion.elementos if e.identificador == elemento_id), None)
    if objetivo is None:
        raise KeyError(f"No existe el elemento {elemento_id}.")

    verif_base, actual = asegurar_recibida_en_curso(
        verificacion,
        recibida_id=recibida_id or "rec-1",
        recibido_por=verificador,
        via_publica=via_publica,
        recibida_legado_id=recibida_legado_id,
        ahora=ahora,
    )

    acumulado_otras = Decimal(0)
    for rec in verif_base.recibidas:
        if rec.estado is EstadoRecibidaEntrega.ANULADA or rec.identificador == actual.identificador:
            continue
        for partida in rec.partidas:
            if partida.elemento_id == elemento_id:
                acumulado_otras += partida.cantidad

    nuevo_total = acumulado_otras + cantidad
    if nuevo_total > objetivo.cantidad_contratada and not permitir_excedente:
        raise ValueError(
            f"La cantidad total ({nuevo_total}) supera lo contratado ({objetivo.cantidad_contratada}). "
            "Confirma si deseas registrar el excedente."
        )

    quien = colapsar_espacios(verificador) or actual.recibido_por
    partidas_filtradas = [p for p in actual.partidas if p.elemento_id != elemento_id]
    if cantidad > Decimal(0):
        previa = next((p for p in actual.partidas if p.elemento_id == elemento_id), None)
        obs_final = (
            (previa.observacion if previa is not None else "")
            if observacion is None
            else observacion.strip()
        )
        partidas_filtradas.append(
            PartidaRecibida(
                elemento_id=elemento_id,
                cantidad=cantidad,
                observacion=obs_final,
                registrado_por=quien,
                registrado_en=ahora,
                via_publica=via_publica,
            )
        )

    actualizada = replace(actual, partidas=tuple(partidas_filtradas))
    recibidas = tuple(
        actualizada if r.identificador == actual.identificador else r
        for r in verif_base.recibidas
    )
    con_partidas = replace(
        verif_base,
        recibidas=recibidas,
        actualizado_en=ahora if ahora is not None else verif_base.actualizado_en,
    )
    return recalcular_elementos_desde_recibidas(con_partidas)


def finalizar_recibida(
    verificacion: VerificacionEntrega,
    recibida_id: str | None = None,
    *,
    recibido_por: str | None = None,
    entregado_por: str | None = None,
    numero_remision: str | None = None,
    observacion: str | None = None,
    firma_recibe_archivo: str | None = None,
    firma_entrega_archivo: str | None = None,
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Sella la recibida en curso para generar su reporte y habilitar la siguiente visita."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada.")

    actual = recibida_en_curso(verificacion)
    if actual is None:
        raise ValueError("No hay una recibida en curso para finalizar.")
    if recibida_id is not None and actual.identificador != recibida_id:
        raise KeyError(f"La recibida {recibida_id} no está en curso.")

    tiene_evidencia = any(
        ev.recibida_id == actual.identificador
        for elem in verificacion.elementos
        for ev in elem.evidencias
    )
    if not actual.partidas and not tiene_evidencia:
        raise ValueError(
            "Registra al menos un elemento recibido o una foto antes de finalizar la recibida."
        )

    cerrada = replace(
        actual,
        estado=EstadoRecibidaEntrega.FINALIZADA,
        finalizada_en=ahora if ahora is not None else actual.finalizada_en,
        recibido_por=actual.recibido_por if recibido_por is None else colapsar_espacios(recibido_por),
        entregado_por=actual.entregado_por if entregado_por is None else colapsar_espacios(entregado_por),
        numero_remision=(
            actual.numero_remision if numero_remision is None else colapsar_espacios(numero_remision)
        ),
        observacion=actual.observacion if observacion is None else observacion.strip(),
        firma_recibe_archivo=(
            actual.firma_recibe_archivo if firma_recibe_archivo is None else firma_recibe_archivo.strip()
        ),
        firma_entrega_archivo=(
            actual.firma_entrega_archivo if firma_entrega_archivo is None else firma_entrega_archivo.strip()
        ),
    )
    recibidas = tuple(
        cerrada if r.identificador == actual.identificador else r
        for r in verificacion.recibidas
    )
    return replace(
        verificacion,
        recibidas=recibidas,
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def reabrir_recibida(
    verificacion: VerificacionEntrega,
    recibida_id: str,
    *,
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Reabre una recibida finalizada cuando no existe otra recibida en curso."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada.")
    otra = recibida_en_curso(verificacion)
    if otra is not None and otra.identificador != recibida_id:
        raise ValueError("Ya existe otra recibida en curso. Finalízala antes de reabrir esta.")

    encontrada = False
    actualizadas: list[RecibidaEntrega] = []
    for rec in verificacion.recibidas:
        if rec.identificador != recibida_id:
            actualizadas.append(rec)
            continue
        encontrada = True
        if rec.estado is EstadoRecibidaEntrega.ANULADA:
            raise ValueError("No se puede reabrir una recibida anulada.")
        if rec.estado is EstadoRecibidaEntrega.EN_CURSO:
            return verificacion
        actualizadas.append(
            replace(rec, estado=EstadoRecibidaEntrega.EN_CURSO, finalizada_en=None)
        )
    if not encontrada:
        raise KeyError(f"No existe la recibida {recibida_id}.")

    return replace(
        verificacion,
        recibidas=tuple(actualizadas),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )


def anular_recibida(
    verificacion: VerificacionEntrega,
    recibida_id: str,
    *,
    motivo: str = "",
    responsable: str = "",
    ahora: datetime | None = None,
) -> VerificacionEntrega:
    """Anula una recibida y recalcula los acumulados sin eliminar el registro histórico."""
    if verificacion.cerrada:
        raise ValueError("La verificación de entrega ya está cerrada.")

    encontrada = False
    actualizadas: list[RecibidaEntrega] = []
    for rec in verificacion.recibidas:
        if rec.identificador != recibida_id:
            actualizadas.append(rec)
            continue
        encontrada = True
        if rec.estado is EstadoRecibidaEntrega.ANULADA:
            raise ValueError("La recibida ya se encuentra anulada.")
        actualizadas.append(
            replace(
                rec,
                estado=EstadoRecibidaEntrega.ANULADA,
                anulada_en=ahora,
                anulada_por=colapsar_espacios(responsable),
                motivo_anulacion=motivo.strip(),
            )
        )
    if not encontrada:
        raise KeyError(f"No existe la recibida {recibida_id}.")

    con_anulacion = replace(
        verificacion,
        recibidas=tuple(actualizadas),
        actualizado_en=ahora if ahora is not None else verificacion.actualizado_en,
    )
    return recalcular_elementos_desde_recibidas(con_anulacion)


def resumen_entrega(verificacion: VerificacionEntrega) -> dict[str, int]:
    """Calcula conteos globales y porcentaje de avance de la verificación física."""
    total = len(verificacion.elementos)
    recibidos = sum(1 for e in verificacion.elementos if e.estado is EstadoElementoEntrega.RECIBIDO)
    parciales = sum(1 for e in verificacion.elementos if e.estado is EstadoElementoEntrega.PARCIAL)
    pendientes = total - recibidos - parciales
    con_evidencia = sum(1 for e in verificacion.elementos if e.evidencias)
    total_evidencias = sum(len(e.evidencias) for e in verificacion.elementos)
    porcentaje = round(((recibidos + 0.5 * parciales) / total) * 100) if total > 0 else 0
    total_recibidas = sum(
        1 for r in verificacion.recibidas if r.estado is EstadoRecibidaEntrega.FINALIZADA
    )
    en_curso = 1 if recibida_en_curso(verificacion) is not None else 0
    return {
        "total": total,
        "recibidos": recibidos,
        "parciales": parciales,
        "pendientes": pendientes,
        "con_evidencia": con_evidencia,
        "total_evidencias": total_evidencias,
        "porcentaje": porcentaje,
        "total_recibidas": total_recibidas,
        "tiene_recibida_en_curso": en_curso,
    }
