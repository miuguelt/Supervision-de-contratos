"""Tier 1 — Validación pura de prefacturas (100 % funciones y ramas)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    ElementoEntrega,
    Expediente,
    InformeSupervision,
    ItemPrecio,
    PartidaRecibida,
    RecibidaEntrega,
    VerificacionEntrega,
)
from app.dominio.tramite_pago import (
    DatosComunicacionObligacion,
    GestionPagosContrato,
    TramitePago,
)
from app.dominio.validacion_prefactura import (
    DatosPrefactura,
    EstadoCruceItem,
    ItemPrefactura,
    VeredictoPrefactura,
    validar_prefactura,
)

pytestmark = pytest.mark.tier1


def _ahora() -> datetime:
    return datetime(2026, 8, 12, 9, 30, tzinfo=timezone.utc)


def _expediente_base() -> Expediente:
    return Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        numero_contrato="CO1.PCCNTR.5555",
        adjudicatario="Proveedor Alfa SAS",
        nit_adjudicatario="900111222-3",
        valor_adjudicado=Decimal("500000"),
        items=(
            ItemPrecio(
                numero=1,
                descripcion="Resma papel bond tamaño carta",
                unidad="UND",
                cantidad=Decimal("10"),
                precio_unitario_adjudicado=Decimal("20000"),
            ),
            ItemPrecio(
                numero=2,
                descripcion="Marcador borrable negro punta biselada",
                unidad="UND",
                cantidad=Decimal("20"),
                precio_unitario_adjudicado=Decimal("5000"),
            ),
        ),
    )


def test_prefactura_conforme_completa() -> None:
    exp = _expediente_base()
    entrega = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e-1",
                numero=1,
                descripcion="Resma papel bond tamaño carta",
                cantidad_contratada=Decimal("10"),
            ),
            ElementoEntrega(
                identificador="e-2",
                numero=2,
                descripcion="Marcador borrable negro punta biselada",
                cantidad_contratada=Decimal("20"),
            ),
        ),
        recibidas=(
            RecibidaEntrega(
                identificador="rec-1",
                numero=1,
                partidas=(
                    PartidaRecibida(elemento_id="e-1", cantidad=Decimal("10")),
                    PartidaRecibida(elemento_id="e-2", cantidad=Decimal("20")),
                    PartidaRecibida(elemento_id="e-inexistente", cantidad=Decimal("1")),
                ),
            ),
        ),
    )
    datos = DatosPrefactura(
        archivo="prefactura_ok.pdf",
        numero_prefactura="PF-001",
        nit_emisor="900.111.222-3",
        nit_adquirente="899999034-1",
        referencia_contrato="CO1.PCCNTR.5555",
        subtotal=Decimal("300000"),
        iva=Decimal("57000"),
        total=Decimal("357000"),
        items=(
            ItemPrefactura(
                numero=1,
                descripcion="Resma papel bond tamaño carta",
                cantidad=Decimal("10"),
                precio_unitario=Decimal("20000"),
                total_linea=Decimal("200000"),
            ),
            ItemPrefactura(
                numero=2,
                descripcion="Marcador borrable negro punta",
                cantidad=Decimal("20"),
                precio_unitario=Decimal("5000"),
                total_linea=Decimal("100000"),
            ),
        ),
    )
    gestion = GestionPagosContrato(
        tramites=(
            TramitePago(
                identificador="pago-1",
                comunicacion_obligacion=DatosComunicacionObligacion(
                    valor_antes_iva=Decimal("400000"),
                    valor_iva=Decimal("0"),
                ),
            ),
        )
    )

    res = validar_prefactura(
        identificador="pf-1",
        datos=datos,
        expediente=exp,
        informe=InformeSupervision(),
        bitacora=None,
        gestion_pagos=gestion,
        verificacion_entrega=entrega,
        ahora=_ahora(),
        pago_id="pago-1",
        recibida_id="rec-1",
    )

    assert res.veredicto is VeredictoPrefactura.CONFORME
    assert res.hallazgos == ()
    assert res.total_calculado_items == Decimal("300000.00")
    assert res.saldo_disponible == Decimal("500000")
    assert all(c.estado is EstadoCruceItem.CONFORME for c in res.comparaciones)
    assert "no se encontraron inconsistencias" in res.observaciones_contratista.lower()


def test_prefactura_con_observaciones_por_datos_sin_verificar_y_sin_items() -> None:
    exp = _expediente_base()
    # Dejar ítem 1 sin precio en contrato para probar PF-ITEM-05.
    exp.items = (
        ItemPrecio(numero=1, descripcion="Ítem sin precio", cantidad=Decimal("5")),
        ItemPrecio(numero=2, descripcion="Otro ítem", cantidad=Decimal("1")),
    )
    datos = DatosPrefactura(
        archivo="escaneada.pdf",
        numero_prefactura="",
        nit_emisor="",
        nit_adquirente="",
        referencia_contrato="",
        items=(),
        campos_sin_verificar=("numero_prefactura", "items"),
    )
    res = validar_prefactura(
        identificador="pf-2",
        datos=datos,
        expediente=exp,
        informe=None,
        bitacora=None,
        gestion_pagos=None,
        verificacion_entrega=None,
        ahora=_ahora(),
        recibida_id="rec-ausente",
    )
    assert res.veredicto is VeredictoPrefactura.CON_OBSERVACIONES
    codigos = {h.codigo for h in res.hallazgos}
    assert {"PF-LECT-01", "PF-PARTES-01", "PF-PARTES-03", "PF-CONT-01", "PF-ITEM-00"} <= codigos
    assert "observaciones a la prefactura" in res.observaciones_contratista.lower()

    # Ahora con un ítem incompleto y otro que cruza con ítem sin precio en contrato.
    datos_2 = DatosPrefactura(
        archivo="parcial.pdf",
        numero_prefactura="PF-002",
        nit_emisor="900111222",
        nit_adquirente="899999034",
        referencia_contrato="MC-RS-CGAO-032-2026",
        items=(
            ItemPrefactura(
                numero=1,
                descripcion="Ítem sin precio",
                cantidad=Decimal("2"),
                precio_unitario=Decimal("1000"),
                total_linea=Decimal("2000"),
            ),
            ItemPrefactura(
                numero=2,
                descripcion="Otro ítem",
                cantidad=None,
                precio_unitario=Decimal("500"),
                total_linea=Decimal("500"),
            ),
        ),
    )
    res_2 = validar_prefactura(
        identificador="pf-3",
        datos=datos_2,
        expediente=exp,
        informe=None,
        bitacora=None,
        gestion_pagos=None,
        verificacion_entrega=None,
        ahora=_ahora(),
    )
    assert res_2.veredicto is VeredictoPrefactura.CON_OBSERVACIONES
    estados = {c.estado for c in res_2.comparaciones}
    assert estados == {EstadoCruceItem.SIN_VERIFICAR}
    codigos_2 = {h.codigo for h in res_2.hallazgos}
    assert {"PF-ITEM-02", "PF-ITEM-05"} <= codigos_2


def test_prefactura_no_conforme_por_multiples_errores() -> None:
    exp = _expediente_base()
    entrega = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e-1",
                numero=1,
                descripcion="Resma papel bond tamaño carta",
                cantidad_contratada=Decimal("10"),
            ),
            ElementoEntrega(
                identificador="e-2",
                numero=2,
                descripcion="Marcador borrable negro punta biselada",
                cantidad_contratada=Decimal("20"),
            ),
        ),
        recibidas=(
            RecibidaEntrega(
                identificador="rec-1",
                numero=1,
                partidas=(
                    PartidaRecibida(elemento_id="e-1", cantidad=Decimal("5")),
                ),
            ),
        ),
    )
    datos = DatosPrefactura(
        archivo="prefactura_mala.pdf",
        numero_prefactura="PF-999",
        nit_emisor="800999888-1",
        nit_adquirente="800000000-0",
        referencia_contrato="CO1.PCCNTR.0000",
        subtotal=Decimal("900000"),
        iva=Decimal("10000"),
        total=Decimal("999000"),
        items=(
            ItemPrefactura(
                numero=1,
                descripcion="Resma papel bond tamaño carta",
                cantidad=Decimal("12"),
                precio_unitario=Decimal("25000"),
                total_linea=Decimal("100000"),
            ),
            ItemPrefactura(
                numero=99,
                descripcion="Artículo completamente ajeno",
                cantidad=Decimal("1"),
                precio_unitario=Decimal("5000"),
                total_linea=Decimal("5000"),
            ),
            ItemPrefactura(
                numero=2,
                descripcion="Descripción distinta pero número dos",
                cantidad=Decimal("25"),
                precio_unitario=Decimal("5000"),
                total_linea=Decimal("125000"),
            ),
        ),
    )
    res = validar_prefactura(
        identificador="pf-mal",
        datos=datos,
        expediente=exp,
        informe=InformeSupervision(),
        bitacora=None,
        gestion_pagos=GestionPagosContrato(),
        verificacion_entrega=entrega,
        ahora=_ahora(),
        recibida_id="rec-1",
    )

    assert res.veredicto is VeredictoPrefactura.NO_CONFORME
    codigos = {h.codigo for h in res.hallazgos}
    assert {
        "PF-PARTES-02",
        "PF-PARTES-04",
        "PF-CONT-02",
        "PF-ITEM-01",
        "PF-ITEM-03",
        "PF-ITEM-04",
        "PF-ENT-01",
        "PF-ARIT-01",
        "PF-ARIT-02",
        "PF-ARIT-03",
        "PF-SALDO-01",
    } <= codigos
    estados_por_num = {c.numero_prefactura: c.estado for c in res.comparaciones}
    assert estados_por_num[1] is EstadoCruceItem.PRECIO_DISTINTO
    assert estados_por_num[99] is EstadoCruceItem.NO_ENCONTRADO
    assert estados_por_num[2] is EstadoCruceItem.CANTIDAD_EXCEDIDA


def test_excede_recibido_y_error_aritmetico_aislados_y_emparejamiento_sin_tokens() -> None:
    exp = _expediente_base()
    entrega = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e-1",
                numero=1,
                descripcion="Resma papel bond tamaño carta",
                cantidad_contratada=Decimal("10"),
            ),
        ),
        recibidas=(
            RecibidaEntrega(
                identificador="rec-1",
                numero=1,
                partidas=(PartidaRecibida(elemento_id="e-1", cantidad=Decimal("2")),),
            ),
        ),
    )
    datos = DatosPrefactura(
        numero_prefactura="PF-A",
        nit_emisor="900111222-3",
        nit_adquirente="899999034-1",
        referencia_contrato="CO1.PCCNTR.5555",
        items=(
            ItemPrefactura(
                numero=1,
                descripcion="Resma papel bond tamaño carta",
                cantidad=Decimal("4"),
                precio_unitario=Decimal("20000"),
                total_linea=Decimal("80000"),
            ),
            ItemPrefactura(
                numero=2,
                descripcion="Marcador borrable negro punta biselada",
                cantidad=Decimal("2"),
                precio_unitario=Decimal("5000"),
                total_linea=Decimal("12000"),
            ),
            ItemPrefactura(
                numero=0,
                descripcion="de la",
                cantidad=Decimal("1"),
                precio_unitario=Decimal("100"),
                total_linea=Decimal("100"),
            ),
        ),
    )
    res = validar_prefactura(
        identificador="pf-a",
        datos=datos,
        expediente=exp,
        informe=None,
        bitacora=None,
        gestion_pagos=None,
        verificacion_entrega=entrega,
        ahora=_ahora(),
        recibida_id="rec-1",
    )
    assert res.veredicto is VeredictoPrefactura.NO_CONFORME
    por_num = {c.numero_prefactura: c.estado for c in res.comparaciones}
    assert por_num[1] is EstadoCruceItem.EXCEDE_RECIBIDO
    assert por_num[2] is EstadoCruceItem.ERROR_ARITMETICO
    assert por_num[0] is EstadoCruceItem.NO_ENCONTRADO

    # Probar búsqueda de cantidad recibida por número cuando la descripción difiere levemente.
    entrega_por_num = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e-x",
                numero=1,
                descripcion="Descripción alterna",
                cantidad_contratada=Decimal("10"),
            ),
        ),
        recibidas=(
            RecibidaEntrega(
                identificador="rec-n",
                numero=2,
                partidas=(PartidaRecibida(elemento_id="e-x", cantidad=Decimal("1")),),
            ),
        ),
    )
    exp_con_elem_sin_tokens = Expediente(
        numero_contrato="CO1.PCCNTR.5555",
        nit_adjudicatario="900111222-3",
        items=(
            ItemPrecio(
                numero=1,
                descripcion="de",
                cantidad=Decimal("10"),
                precio_unitario_adjudicado=Decimal("20000"),
            ),
        ),
    )
    res_n = validar_prefactura(
        identificador="pf-n",
        datos=DatosPrefactura(
            numero_prefactura="PF-N",
            nit_emisor="900111222-3",
            nit_adquirente="899999034-1",
            referencia_contrato="CO1.PCCNTR.5555",
            items=(
                ItemPrefactura(
                    numero=1,
                    descripcion="Papel oficio blanco",
                    cantidad=Decimal("3"),
                    precio_unitario=Decimal("20000"),
                    total_linea=Decimal("60000"),
                ),
            ),
        ),
        expediente=exp_con_elem_sin_tokens,
        informe=None,
        bitacora=None,
        gestion_pagos=None,
        verificacion_entrega=entrega_por_num,
        ahora=_ahora(),
        recibida_id="rec-n",
    )
    assert res_n.comparaciones[0].cantidad_recibida == Decimal("1")
    assert res_n.comparaciones[0].estado is EstadoCruceItem.EXCEDE_RECIBIDO

    # Probar recibida_id no encontrada, elemento sin número e ítem sin total alguno.
    entrega_sin_num = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e-0",
                numero=0,
                descripcion="Ítem sin número",
                cantidad_contratada=Decimal("5"),
            ),
        ),
        recibidas=(
            RecibidaEntrega(
                identificador="rec-0",
                numero=1,
                partidas=(PartidaRecibida(elemento_id="e-0", cantidad=Decimal("2")),),
            ),
        ),
    )
    res_rec_no = validar_prefactura(
        identificador="pf-rec-no",
        datos=DatosPrefactura(
            numero_prefactura="PF-X",
            nit_emisor="900111222-3",
            nit_adquirente="899999034-1",
            referencia_contrato="CO1.PCCNTR.5555",
            items=(
                ItemPrefactura(
                    numero=1,
                    descripcion="Resma papel bond tamaño carta",
                    cantidad=None,
                    precio_unitario=None,
                    total_linea=None,
                ),
            ),
        ),
        expediente=exp,
        informe=None,
        bitacora=None,
        gestion_pagos=None,
        verificacion_entrega=entrega_sin_num,
        ahora=_ahora(),
        recibida_id="rec-inexistente",
    )
    assert res_rec_no.total_calculado_items is None
    res_elem_cero = validar_prefactura(
        identificador="pf-elem-0",
        datos=DatosPrefactura(
            numero_prefactura="PF-Y",
            nit_emisor="900111222-3",
            nit_adquirente="899999034-1",
            referencia_contrato="CO1.PCCNTR.5555",
            items=(
                ItemPrefactura(
                    numero=1,
                    descripcion="Resma papel bond tamaño carta",
                    cantidad=Decimal("1"),
                    precio_unitario=Decimal("20000"),
                    total_linea=Decimal("20000"),
                ),
            ),
        ),
        expediente=exp,
        informe=None,
        bitacora=None,
        gestion_pagos=None,
        verificacion_entrega=entrega_sin_num,
        ahora=_ahora(),
        recibida_id="rec-0",
    )
    assert res_elem_cero.comparaciones[0].cantidad_recibida is None
