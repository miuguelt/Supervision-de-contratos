"""Tier 1 — Consolidación de ítems del contrato vigente (100 % funciones y ramas)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    AccionBitacora,
    AsientoBitacora,
    BitacoraModificaciones,
    Campo,
    DetalleJustificacionModificacion,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    ItemPrecio,
    TipoModificacion,
)
from app.dominio.reporte_items import (
    consolidar_items_contrato,
    detectar_descuadre_redondeo,
)

pytestmark = pytest.mark.tier1


def _ahora() -> datetime:
    return datetime(2026, 8, 10, 14, 0, tzinfo=timezone.utc)


def test_contrato_inicial_con_precios_directos_derivados_y_sin_precio() -> None:
    expediente = Expediente(
        numero_proceso="MC-CGAO-010-2026",
        numero_contrato="CO1.PCCNTR.9001",
        adjudicatario="Suministros Oriente SAS",
        nit_adjudicatario="900555111-2",
        objeto="Compra de materiales de laboratorio",
        valor_adjudicado=Decimal("500000"),
        items=(
            ItemPrecio(
                numero=1,
                descripcion="Frasco de vidrio 500 ml",
                unidad="UND",
                cantidad=Decimal("10"),
                precio_unitario_adjudicado=Decimal("20000"),
            ),
            ItemPrecio(
                numero=0,
                descripcion="Guante de nitrilo talla M",
                unidad="",
                cantidad=Decimal("5"),
                valor_adjudicado=Decimal("50000"),
            ),
            ItemPrecio(
                numero=3,
                descripcion="   ",
                cantidad=Decimal("1"),
            ),
            ItemPrecio(
                numero=4,
                descripcion="Reactivo sin precio en expediente",
                unidad="L",
                cantidad=Decimal("2"),
                valor_adjudicado=Decimal("10000"),
            ),
            ItemPrecio(
                numero=5,
                descripcion="Servicio especial sin valor",
                unidad="GLB",
                cantidad=Decimal("0"),
                valor_adjudicado=Decimal("10000"),
            ),
        ),
    )
    # Quitar valor adjudicado al ítem 4 para probar rama sin precio verificable.
    items_lista = list(expediente.items)
    items_lista[3] = ItemPrecio(
        numero=4,
        descripcion="Reactivo sin precio en expediente",
        unidad="L",
        cantidad=Decimal("2"),
    )
    expediente.items = tuple(items_lista)

    resumen = consolidar_items_contrato(expediente)

    assert resumen.numero_contrato == "CO1.PCCNTR.9001"
    assert resumen.numero_proceso == "MC-CGAO-010-2026"
    assert resumen.contratista == "Suministros Oriente SAS"
    assert resumen.valor_vigente == Decimal("500000")
    assert len(resumen.filas) == 4
    assert resumen.filas[0].precio_unitario == Decimal("20000.00")
    assert resumen.filas[0].total == Decimal("200000.00")
    assert resumen.filas[0].precio_verificado is True
    assert resumen.filas[1].numero == 2
    assert resumen.filas[1].unidad == "UND"
    assert resumen.filas[1].precio_unitario == Decimal("10000.00")
    assert resumen.filas[1].total == Decimal("50000.00")
    assert resumen.filas[2].precio_unitario is None
    assert resumen.filas[2].total is None
    assert resumen.filas[2].precio_verificado is False
    assert "sin verificar" in resumen.filas[2].nota.lower()
    assert resumen.filas[3].precio_unitario is None
    assert resumen.items_sin_precio == 2
    assert resumen.total_calculado == Decimal("250000.00")


def test_adiciones_formalizadas_consolidan_y_ignoran_adicion_en_curso() -> None:
    expediente = Expediente(
        numero_proceso="MC-CGAO-020-2026",
        numero_contrato="CO1.PCCNTR.9002",
        valor_adjudicado=Decimal("300000"),
        items=(
            ItemPrecio(
                numero=1,
                descripcion="Balón de voleibol profesional",
                unidad="UND",
                cantidad=Decimal("4"),
                precio_unitario_adjudicado=Decimal("50000"),
            ),
            ItemPrecio(
                numero=2,
                descripcion="Malla para cancha de voleibol",
                unidad="UND",
                cantidad=Decimal("2"),
                precio_unitario_adjudicado=Decimal("50000"),
            ),
        ),
    )
    bitacora = BitacoraModificaciones(
        asientos=(
            AsientoBitacora(
                secuencia=1,
                accion=AccionBitacora.ITEMS_CARGADOS,
                registrado=_ahora(),
                resumen="Carga inicial de solicitud",
                items=(
                    ItemModificacion(
                        numero=1,
                        descripcion="Balón de voleibol profesional",
                        unidad="UND",
                        cantidad_modificada=Decimal("1"),
                        valor_unitario=Decimal("50000"),
                    ),
                ),
            ),
            AsientoBitacora(
                secuencia=2,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                registrado=_ahora(),
                resumen="Primera adición formalizada",
                items=(
                    ItemModificacion(
                        numero=1,
                        descripcion="Balón de voleibol profesional",
                        unidad="UND",
                        cantidad_modificada=Decimal("2"),
                        valor_unitario=Decimal("50000"),
                    ),
                    ItemModificacion(
                        numero=0,
                        descripcion="Malla para cancha de voleibol",
                        unidad="UND",
                        cantidad_modificada=Decimal("1"),
                        valor_unitario=None,
                    ),
                    ItemModificacion(
                        numero=0,
                        descripcion="Silbato arbitral metálico",
                        unidad="",
                        cantidad_modificada=Decimal("3"),
                        valor_unitario=Decimal("15000"),
                    ),
                    ItemModificacion(
                        numero=0,
                        descripcion="Reducción de ítem inexistente",
                        unidad="UND",
                        cantidad_modificada=Decimal("-1"),
                        valor_unitario=Decimal("5000"),
                    ),
                    ItemModificacion(
                        numero=0,
                        descripcion="Cono de entrenamiento naranja",
                        unidad="UND",
                        cantidad_modificada=Decimal("5"),
                        valor_unitario=Decimal("8000"),
                    ),
                ),
            ),
            AsientoBitacora(
                secuencia=3,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                registrado=_ahora(),
                resumen="Segunda adición con ajuste y emparejamiento aproximado",
                items=(
                    ItemModificacion(
                        numero=1,
                        descripcion="Balón de voleibol profesional",
                        unidad="UND",
                        cantidad_modificada=Decimal("2"),
                        valor_unitario=Decimal("50000"),
                    ),
                    ItemModificacion(
                        numero=0,
                        descripcion="Silbato arbitral metálico",
                        unidad="UND",
                        cantidad_modificada=Decimal("3"),
                        valor_unitario=Decimal("15000"),
                    ),
                    ItemModificacion(
                        numero=0,
                        descripcion="Cono entrenamiento naranja",
                        unidad="UND",
                        cantidad_modificada=Decimal("5"),
                        valor_unitario=None,
                    ),
                    ItemModificacion(
                        numero=0,
                        descripcion="Bomba inflar balón voleibol",
                        unidad="UND",
                        cantidad_modificada=Decimal("1"),
                        valor_unitario=None,
                    ),
                ),
            ),
        )
    )
    # Adición en curso (no formalizada) no debe sumarse.
    informe = InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.9002-REV"),
        contratista=Campo("Deportes Santander SAS"),
        documento_contratista=Campo("901000222-3"),
        objeto=Campo("Dotación deportiva actualizada"),
        valor_actual=Campo("$ 485.000"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=(
                ItemModificacion(
                    numero=1,
                    descripcion="Balón de voleibol profesional",
                    unidad="UND",
                    cantidad_modificada=Decimal("99"),
                    valor_unitario=Decimal("50000"),
                ),
            ),
        ),
    )

    resumen = consolidar_items_contrato(expediente, informe, bitacora)

    assert resumen.numero_contrato == "CO1.PCCNTR.9002-REV"
    assert resumen.contratista == "Deportes Santander SAS"
    assert resumen.nit_contratista == "901000222-3"
    assert resumen.objeto == "Dotación deportiva actualizada"
    assert resumen.valor_vigente == Decimal("485000")

    por_desc = {f.descripcion: f for f in resumen.filas}
    balon = por_desc["Balón de voleibol profesional"]
    assert balon.cantidad_inicial == Decimal("4")
    assert balon.cantidad_adicionada == Decimal("2")
    assert balon.cantidad_vigente == Decimal("6")
    assert "adición de 2" in balon.nota

    malla = por_desc["Malla para cancha de voleibol"]
    assert malla.cantidad_adicionada == Decimal("0")

    silbato = por_desc["Silbato arbitral metálico"]
    assert silbato.origen_item == "adicion"
    assert silbato.numero == 3
    assert silbato.precio_unitario == Decimal("15000.00")
    assert silbato.total == Decimal("45000.00")
    assert "incorporado por adición formalizada" in silbato.nota

    bomba = por_desc["Bomba inflar balón voleibol"]
    assert bomba.precio_unitario is None
    assert bomba.precio_verificado is False


def test_valor_vigente_desde_expediente_si_informe_no_tiene_monto_positivo() -> None:
    expediente = Expediente(
        valor_adjudicado=Decimal("100000"),
        items=(
            ItemPrecio(
                numero=1,
                descripcion="Resma papel carta",
                unidad="UND",
                cantidad=Decimal("4"),
                precio_unitario_adjudicado=Decimal("25000"),
            ),
        ),
    )
    informe = InformeSupervision(valor_actual=Campo("0"))
    resumen = consolidar_items_contrato(expediente, informe)
    assert resumen.valor_vigente == Decimal("100000")


def test_reduccion_en_item_del_contrato_deja_nota_de_reduccion() -> None:
    expediente = Expediente(
        valor_adjudicado=Decimal("200000"),
        items=(
            ItemPrecio(
                numero=1,
                descripcion="Tóner negro láser",
                unidad="UND",
                cantidad=Decimal("4"),
                precio_unitario_adjudicado=Decimal("50000"),
            ),
        ),
    )
    bitacora = BitacoraModificaciones(
        asientos=(
            AsientoBitacora(
                secuencia=1,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                registrado=_ahora(),
                resumen="Reducción de cantidades",
                items=(
                    ItemModificacion(
                        numero=1,
                        descripcion="Tóner negro láser",
                        unidad="UND",
                        cantidad_modificada=Decimal("2"),
                        valor_unitario=Decimal("50000"),
                    ),
                ),
            ),
            AsientoBitacora(
                secuencia=2,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                registrado=_ahora(),
                resumen="Ajuste a una sola unidad adicional",
                items=(
                    ItemModificacion(
                        numero=1,
                        descripcion="Tóner negro láser",
                        unidad="UND",
                        cantidad_modificada=Decimal("1"),
                        valor_unitario=Decimal("50000"),
                    ),
                ),
            ),
        )
    )
    # Comprobar nota de reducción directa con una fila que baja desde un lote previo.
    # Se verifica usando un lote de reducción (el primer asiento suma 2 y el segundo baja a 1 → neto +1).
    resumen = consolidar_items_contrato(expediente, None, bitacora)
    assert resumen.filas[0].cantidad_adicionada == Decimal("1")

    # Caso de reducción neta negativa directa mediante un asiento con cantidad negativa.
    bitacora_red = BitacoraModificaciones(
        asientos=(
            AsientoBitacora(
                secuencia=1,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                registrado=_ahora(),
                resumen="Reducción neta",
                items=(
                    ItemModificacion(
                        numero=1,
                        descripcion="Tóner negro láser",
                        unidad="UND",
                        cantidad_modificada=Decimal("-1"),
                        valor_unitario=Decimal("50000"),
                    ),
                ),
            ),
        )
    )
    resumen_red = consolidar_items_contrato(expediente, None, bitacora_red)
    assert resumen_red.filas[0].cantidad_adicionada == Decimal("-1")
    assert resumen_red.filas[0].cantidad_vigente == Decimal("3")
    assert "reducción de 1" in resumen_red.filas[0].nota


def test_emparejamiento_por_descripcion_sin_numero_y_por_similitud_parcial() -> None:
    expediente = Expediente(
        valor_adjudicado=Decimal("100000"),
        items=(
            ItemPrecio(
                numero=1,
                descripcion="Silla ergonómica giratoria negra con brazos",
                unidad="UND",
                cantidad=Decimal("2"),
                precio_unitario_adjudicado=Decimal("50000"),
            ),
        ),
    )
    bitacora = BitacoraModificaciones(
        asientos=(
            AsientoBitacora(
                secuencia=1,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                registrado=_ahora(),
                resumen="Coincidencia aproximada por palabras clave",
                items=(
                    ItemModificacion(
                        numero=99,
                        descripcion="Silla ergonómica giratoria negra",
                        unidad="UND",
                        cantidad_modificada=Decimal("1"),
                        valor_unitario=Decimal("50000"),
                    ),
                ),
            ),
        )
    )
    resumen = consolidar_items_contrato(expediente, None, bitacora)
    assert len(resumen.filas) == 1
    assert resumen.filas[0].cantidad_vigente == Decimal("3")


def test_detectar_descuadre_redondeo_cubre_todas_las_ramas() -> None:
    from app.dominio.reporte_items import ResumenReporteItems

    base = dict(
        numero_contrato="C1",
        numero_proceso="P1",
        contratista="ACME",
        nit_contratista="900",
        objeto="Obj",
        filas=(),
        items_sin_precio=0,
    )
    assert detectar_descuadre_redondeo(ResumenReporteItems(**base, valor_vigente=None, total_calculado=Decimal("100"))) == ""
    assert detectar_descuadre_redondeo(ResumenReporteItems(**base, valor_vigente=Decimal("100"), total_calculado=Decimal("100"))) == ""
    assert "supera" in detectar_descuadre_redondeo(ResumenReporteItems(**base, valor_vigente=Decimal("15477100"), total_calculado=Decimal("15477104")))
    assert "inferior" in detectar_descuadre_redondeo(ResumenReporteItems(**base, valor_vigente=Decimal("15477100"), total_calculado=Decimal("15477099")))
    assert detectar_descuadre_redondeo(ResumenReporteItems(**{**base, "items_sin_precio": 1}, valor_vigente=Decimal("100"), total_calculado=Decimal("104"))) == ""
