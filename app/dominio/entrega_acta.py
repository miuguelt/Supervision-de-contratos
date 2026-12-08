"""Proyección de lectura del acta de entrega: lo que el reporte y el acta Word afirman.

El reporte imprimible y el acta ``.docx`` decían lo mismo con dos cálculos distintos y ya
habían empezado a contradecirse: el acta escribía el canal por el que se registró cada dato y
el reporte no, el acta mostraba dieciséis caracteres de la huella y el reporte doce, y la
sección de alcance solo existía en el reporte. Aquí vive la única versión de esos números.

El formato, las rutas de archivo y las imágenes quedan en ``app/servicios/entrega.py``: este
módulo no hace entrada ni salida y no consulta el reloj, de modo que devuelve ``Decimal`` y
``datetime`` crudos y deja que el servicio decida cómo se escriben.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.dominio.entrega_elementos import resumen_entrega
from app.dominio.modelos import (
    AporteAdicion,
    EstadoElementoEntrega,
    EstadoRecibidaEntrega,
    EvidenciaEntrega,
    RecibidaEntrega,
    VerificacionEntrega,
)


class RecibidaInexistente(KeyError):
    """El alcance pedido no corresponde a ninguna recibida del contrato.

    Hereda de ``KeyError`` a propósito: las rutas del reporte ya traducen ``KeyError`` a un
    404 y no hay que tocarlas para que un identificador inventado siga respondiendo igual.
    """


@dataclass(frozen=True)
class SoporteAlcance:
    """Una evidencia dentro del alcance, con la jornada de recepción de la que salió."""

    evidencia: EvidenciaEntrega
    numero_recibida: int
    etiqueta_recibida: str


@dataclass(frozen=True)
class Anulacion:
    """Quién anuló una recibida, cuándo y por qué."""

    anulada_en: datetime | None
    anulada_por: str
    motivo: str


@dataclass(frozen=True)
class RecibidaResumen:
    """Una jornada de recepción tal como la nombran el acta, el historial y el selector."""

    identificador: str
    numero: int
    estado: EstadoRecibidaEntrega
    fecha: datetime | None
    recibido_por: str
    entregado_por: str
    numero_remision: str
    observacion: str
    via_publica: bool
    total_partidas: int
    total_soportes: int
    firma_entrega_archivo: str
    firma_recibe_archivo: str
    anulacion: Anulacion | None
    disponible: bool

    @property
    def tiene_firma(self) -> bool:
        """Dice si la jornada quedó firmada por alguna de las dos partes."""
        return bool(self.firma_entrega_archivo or self.firma_recibe_archivo)


@dataclass(frozen=True)
class LineaActa:
    """Un elemento del contrato dentro del alcance elegido, con sus cantidades."""

    identificador: str
    numero: int
    descripcion: str
    unidad: str
    contratado: Decimal
    base: Decimal
    adicionado: Decimal
    acumulado: Decimal | None
    pendiente: Decimal
    en_esta_recibida: Decimal | None
    estado: EstadoElementoEntrega
    solo_adicion: bool
    tiene_adicion: bool
    observacion: str
    verificado_por: str
    verificado_en: datetime | None
    via_publica: bool
    aportes: tuple[AporteAdicion, ...]
    soportes: tuple[SoporteAlcance, ...]


@dataclass(frozen=True)
class CierreRecepcion:
    """Estado de cierre de la verificación de entrega del contrato."""

    cerrada: bool
    cerrada_en: datetime | None
    cerrada_por: str


@dataclass(frozen=True)
class ProyeccionActa:
    """Todo lo que el acta afirma de un contrato bajo un alcance dado."""

    recibida_alcance: RecibidaResumen | None
    lineas: tuple[LineaActa, ...]
    recibidas: tuple[RecibidaResumen, ...]
    resumen: dict[str, object]
    cierre: CierreRecepcion
    firma_referencia: RecibidaResumen | None
    firma_es_del_alcance: bool
    total_soportes_alcance: int


def _anulacion_de(recibida: RecibidaEntrega) -> Anulacion | None:
    """Devuelve la anulación de la jornada, o ``None`` si sigue vigente."""
    if recibida.estado is not EstadoRecibidaEntrega.ANULADA:
        return None
    return Anulacion(
        anulada_en=recibida.anulada_en,
        anulada_por=recibida.anulada_por,
        motivo=recibida.motivo_anulacion,
    )


def _resumir_recibida(
    recibida: RecibidaEntrega, verificacion: VerificacionEntrega
) -> RecibidaResumen:
    """Resume una jornada de recepción con el conteo de sus soportes."""
    soportes = sum(
        1
        for elemento in verificacion.elementos
        for evidencia in elemento.evidencias
        if evidencia.recibida_id == recibida.identificador
    )
    return RecibidaResumen(
        identificador=recibida.identificador,
        numero=recibida.numero,
        estado=recibida.estado,
        # La fecha del acta es la del cierre de la jornada; mientras está en curso, la de
        # apertura es lo único que hay.
        fecha=recibida.finalizada_en or recibida.iniciada_en,
        recibido_por=recibida.recibido_por,
        entregado_por=recibida.entregado_por,
        numero_remision=recibida.numero_remision,
        observacion=recibida.observacion,
        via_publica=recibida.via_publica,
        total_partidas=len(recibida.partidas),
        total_soportes=soportes,
        firma_entrega_archivo=recibida.firma_entrega_archivo,
        firma_recibe_archivo=recibida.firma_recibe_archivo,
        anulacion=_anulacion_de(recibida),
        disponible=recibida.estado is not EstadoRecibidaEntrega.ANULADA,
    )


def _soporte_de(
    evidencia: EvidenciaEntrega, numeros_por_recibida: dict[str, int]
) -> SoporteAlcance:
    """Rotula de qué jornada salió una evidencia, para no mezclarlas en el consolidado."""
    numero = numeros_por_recibida.get(evidencia.recibida_id, 0)
    if numero:
        return SoporteAlcance(
            evidencia=evidencia,
            numero_recibida=numero,
            etiqueta_recibida=f"Recibida #{numero}",
        )
    # Hay evidencias anteriores a que existieran las recibidas, y evidencias cuya jornada se
    # eliminó: siguen siendo prueba, pero no se pueden atribuir a una jornada.
    return SoporteAlcance(
        evidencia=evidencia, numero_recibida=0, etiqueta_recibida="Sin recibida asociada"
    )


def proyectar_acta(
    verificacion: VerificacionEntrega, *, recibida_id: str | None = None
) -> ProyeccionActa:
    """Proyecta el acta para el alcance pedido: una recibida concreta o el acumulado.

    Con ``recibida_id`` solo entran los elementos con partida en esa jornada o con soportes
    cargados en ella, y ``en_esta_recibida`` trae la cantidad de la partida. Sin
    ``recibida_id`` entran todos los elementos, ``en_esta_recibida`` queda en ``None``
    —«no aplica» no es lo mismo que «cero»— y cada soporte recuerda de cuál jornada salió.

    Levanta ``RecibidaInexistente`` si el identificador no corresponde a ninguna jornada.
    """
    recibidas = tuple(_resumir_recibida(rec, verificacion) for rec in verificacion.recibidas)
    numeros_por_recibida = {rec.identificador: rec.numero for rec in recibidas}

    buscado = (recibida_id or "").strip()
    alcance: RecibidaResumen | None = None
    if buscado:
        alcance = next((rec for rec in recibidas if rec.identificador == buscado), None)
        if alcance is None:
            raise RecibidaInexistente(f"No existe la recibida {buscado}.")

    partidas_alcance = {}
    if alcance is not None:
        origen = next(
            rec for rec in verificacion.recibidas if rec.identificador == alcance.identificador
        )
        partidas_alcance = {partida.elemento_id: partida for partida in origen.partidas}

    lineas: list[LineaActa] = []
    for elemento in verificacion.elementos:
        soportes = tuple(
            _soporte_de(evidencia, numeros_por_recibida)
            for evidencia in elemento.evidencias
            if alcance is None or evidencia.recibida_id == alcance.identificador
        )
        partida = partidas_alcance.get(elemento.identificador)
        if alcance is not None and partida is None and not soportes:
            continue

        acumulado = elemento.cantidad_recibida or Decimal(0)
        # El saldo nunca es negativo: recibir de más es un hallazgo de la observación, no una
        # deuda del contratista en contra.
        pendiente = max(Decimal(0), elemento.cantidad_contratada - acumulado)
        observacion = elemento.observacion
        if partida is not None and partida.observacion:
            # Lo que se anotó en la jornada manda sobre la nota general del elemento.
            observacion = partida.observacion

        lineas.append(
            LineaActa(
                identificador=elemento.identificador,
                numero=elemento.numero,
                descripcion=elemento.descripcion,
                unidad=elemento.unidad or "UND",
                contratado=elemento.cantidad_contratada,
                base=elemento.cantidad_base,
                adicionado=elemento.cantidad_adicionada,
                acumulado=elemento.cantidad_recibida,
                pendiente=pendiente,
                en_esta_recibida=(
                    (partida.cantidad if partida is not None else Decimal(0))
                    if alcance is not None
                    else None
                ),
                estado=elemento.estado,
                solo_adicion=elemento.origen_item == "adicion",
                tiene_adicion=elemento.cantidad_adicionada > Decimal(0),
                observacion=observacion,
                verificado_por=elemento.verificado_por,
                verificado_en=elemento.verificado_en,
                via_publica=elemento.via_publica,
                aportes=elemento.aportes,
                soportes=soportes,
            )
        )

    if alcance is not None:
        firma_referencia: RecibidaResumen | None = alcance
    else:
        firmadas = [rec for rec in recibidas if rec.disponible and rec.tiene_firma]
        firma_referencia = firmadas[-1] if firmadas else None

    return ProyeccionActa(
        recibida_alcance=alcance,
        lineas=tuple(lineas),
        recibidas=recibidas,
        resumen=resumen_entrega(verificacion),
        cierre=CierreRecepcion(
            cerrada=verificacion.cerrada,
            cerrada_en=verificacion.cerrada_en,
            cerrada_por=verificacion.cerrada_por,
        ),
        firma_referencia=firma_referencia,
        # En el consolidado la firma proviene de una jornada concreta y no avala el total: el
        # acta tiene que decirlo con palabras en vez de dejar que el lector lo suponga.
        firma_es_del_alcance=alcance is not None or firma_referencia is None,
        total_soportes_alcance=sum(len(linea.soportes) for linea in lineas),
    )
