"""Tier 1 — Dominio puro de verificación de entrega de elementos del contrato."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.dominio.entrega_elementos import (
    actualizar_datos_recibida,
    avisos_de_adiciones,
    conteo_elementos_con_adicion,
    lotes_de_adicion,
    agregar_elemento_manual,
    agregar_evidencia_elemento,
    anular_recibida,
    asegurar_recibida_en_curso,
    configurar_enlace_publico,
    editar_elemento_manual,
    eliminar_elemento_manual,
    eliminar_evidencia_elemento,
    finalizar_recibida,
    reabrir_recibida,
    recalcular_elementos_desde_recibidas,
    recibida_en_curso,
    registrar_partida_recibida,
    registrar_verificacion_elemento,
    resumen_entrega,
    sincronizar_elementos_desde_expediente,
)
from app.dominio.modelos import (
    AccionBitacora,
    AsientoBitacora,
    BitacoraModificaciones,
    DetalleJustificacionModificacion,
    ElementoEntrega,
    EstadoElementoEntrega,
    EstadoRecibidaEntrega,
    EvidenciaEntrega,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    ItemPrecio,
    PartidaRecibida,
    RecibidaEntrega,
    VerificacionEntrega,
)

pytestmark = pytest.mark.tier1

AHORA = datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc)


def _expediente_base() -> Expediente:
    return Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        items=(
            ItemPrecio(numero=1, descripcion="Balón de voleibol profesional", unidad="UND", cantidad=Decimal("6")),
            ItemPrecio(numero=0, descripcion="Malla de voleibol", unidad="UND", cantidad=Decimal("0")),
            ItemPrecio(numero=3, descripcion="   ", unidad="UND", cantidad=Decimal("2")),
            ItemPrecio(numero=1, descripcion="Balón de voleibol profesional", unidad="UND", cantidad=Decimal("6")),
        ),
    )


def _detalle(items: tuple[ItemModificacion, ...]) -> InformeSupervision:
    return InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(activa=True, items=items)
    )


def _item_mod(numero: int, descripcion: str, cantidad: str, unidad: str = "UND") -> ItemModificacion:
    """Ítem tal como lo deja la consolidación: ``cantidad_modificada`` es lo que se adiciona."""
    return ItemModificacion(
        numero=numero,
        descripcion=descripcion,
        unidad=unidad,
        cantidad_modificada=Decimal(cantidad),
    )


def _bitacora(*fotos: tuple[tuple[ItemModificacion, ...], datetime]) -> BitacoraModificaciones:
    return BitacoraModificaciones(
        asientos=tuple(
            AsientoBitacora(
                secuencia=indice,
                registrado=momento,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                items=items,
            )
            for indice, (items, momento) in enumerate(fotos, start=1)
        )
    )


def test_adicion_de_un_item_del_contrato_suma_en_la_misma_fila() -> None:
    informe = _detalle(
        (
            _item_mod(1, "Balón de voleibol profesional", "3"),
            _item_mod(0, "Conos de entrenamiento", "4", "SET"),
        )
    )
    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), _expediente_base(), informe, ahora=AHORA
    )

    balon = verificacion.elementos[0]
    assert balon.origen_item == "contrato"
    assert balon.cantidad_base == Decimal("6")
    assert balon.cantidad_adicionada == Decimal("3")
    assert balon.cantidad_contratada == Decimal("9")
    assert [a.cantidad for a in balon.aportes] == [Decimal("3")]

    # El ítem que no figura en el contrato sí abre su propia fila, numerada al final.
    conos = next(e for e in verificacion.elementos if e.descripcion == "Conos de entrenamiento")
    assert conos.origen_item == "adicion"
    assert conos.cantidad_base == Decimal("0")
    assert conos.cantidad_contratada == Decimal("4")
    assert conos.numero > max(
        e.numero for e in verificacion.elementos if e.origen_item == "contrato"
    )

    # Ningún ítem del contrato se duplica como fila de adición.
    assert sum(1 for e in verificacion.elementos if "Balón" in e.descripcion) == 1


def test_adicion_empareja_por_descripcion_cuando_no_trae_numero() -> None:
    informe = _detalle((_item_mod(0, "balon de voleibol profesional", "2"),))
    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), _expediente_base(), informe, ahora=AHORA
    )
    balon = verificacion.elementos[0]
    assert balon.cantidad_contratada == Decimal("8")
    assert balon.cantidad_adicionada == Decimal("2")
    assert all(e.origen_item != "adicion" for e in verificacion.elementos)


def test_varias_adiciones_acumulan_sin_contar_dos_veces() -> None:
    primera = (_item_mod(1, "Balón de voleibol profesional", "3"),)
    # La Sección 7 es acumulativa: la segunda foto ya incluye lo de la primera.
    segunda = (
        _item_mod(1, "Balón de voleibol profesional", "5"),
        _item_mod(0, "Conos de entrenamiento", "2", "SET"),
    )
    bitacora = _bitacora(
        (primera, datetime(2026, 11, 10, tzinfo=timezone.utc)),
        (segunda, datetime(2026, 12, 1, tzinfo=timezone.utc)),
        # Reaplicación de la misma adición: no debe aportar nada.
        (segunda, datetime(2026, 12, 2, tzinfo=timezone.utc)),
    )
    lotes = lotes_de_adicion(_detalle(segunda), bitacora)
    assert [lote.secuencia for lote in lotes] == [1, 2]
    assert [a.cantidad for a in lotes[0].aportes] == [Decimal("3")]
    assert sorted(a.cantidad for a in lotes[1].aportes) == [Decimal("2"), Decimal("2")]

    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), _expediente_base(), _detalle(segunda), bitacora=bitacora, ahora=AHORA
    )
    balon = verificacion.elementos[0]
    assert balon.cantidad_adicionada == Decimal("5")
    assert balon.cantidad_contratada == Decimal("11")
    assert [(a.secuencia, a.cantidad) for a in balon.aportes] == [
        (1, Decimal("3")),
        (2, Decimal("2")),
    ]


def test_adiciones_sobreviven_a_una_prorroga_posterior() -> None:
    adicion = (_item_mod(1, "Balón de voleibol profesional", "4"),)
    bitacora = _bitacora((adicion, datetime(2026, 11, 10, tzinfo=timezone.utc)))
    # Una prórroga posterior deja la Sección 7 activa pero sin materiales.
    informe = _detalle(())
    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), _expediente_base(), informe, bitacora=bitacora, ahora=AHORA
    )
    assert verificacion.elementos[0].cantidad_contratada == Decimal("10")


def test_items_de_adicion_sin_cantidad_util_se_reportan_en_vez_de_desaparecer() -> None:
    informe = _detalle(
        (
            _item_mod(0, "Lona de protección", "0"),
            _item_mod(0, "   ", "5"),
        )
    )
    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), _expediente_base(), informe, ahora=AHORA
    )
    assert all(e.origen_item != "adicion" for e in verificacion.elementos)
    assert avisos_de_adiciones(_expediente_base(), informe) == ()

    retiro = _bitacora(
        ((_item_mod(0, "Lona de protección", "5"),), datetime(2026, 11, 1, tzinfo=timezone.utc)),
        ((_item_mod(0, "Lona de protección", "0"),), datetime(2026, 11, 20, tzinfo=timezone.utc)),
    )
    avisos = avisos_de_adiciones(_expediente_base(), _detalle(()), retiro)
    assert len(avisos) == 1
    assert "Lona de protección" in avisos[0]


def test_el_conteo_de_elementos_con_adicion_distingue_analisis_del_mismo_proceso() -> None:
    """Es el dato que separa dos análisis idénticos en la lista: uno con adición y otro sin."""
    # Sin modificación activa ni bitácora, nada creció: el alcance es el del contrato.
    assert conteo_elementos_con_adicion(_expediente_base()) == 0
    assert conteo_elementos_con_adicion(_expediente_base(), _detalle(())) == 0

    # Una adición sobre un ítem del contrato y otra que entra como ítem nuevo: dos elementos.
    informe = _detalle(
        (
            _item_mod(1, "Balón de voleibol profesional", "4"),
            _item_mod(0, "Lona de protección", "3"),
        )
    )
    assert conteo_elementos_con_adicion(_expediente_base(), informe) == 2

    # Lo mismo registrado en la bitácora, sin detalle vigente, cuenta igual.
    aplicada = _bitacora(
        ((_item_mod(1, "Balón de voleibol profesional", "4"),), AHORA),
    )
    assert conteo_elementos_con_adicion(_expediente_base(), None, aplicada) == 1

    # Un ítem que la modificación dejó en cero no cuenta: no creció el alcance.
    assert conteo_elementos_con_adicion(
        _expediente_base(), _detalle((_item_mod(1, "Balón de voleibol profesional", "0"),))
    ) == 0


def test_resincroniza_preservando_estado_y_fusiona_filas_de_adicion() -> None:
    informe = _detalle((_item_mod(1, "Balón de voleibol profesional", "3"),))
    inicial = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), _expediente_base(), informe, ahora=AHORA
    )
    con_manual = agregar_elemento_manual(
        inicial,
        identificador="m-1",
        descripcion="Acta física de entrega",
        unidad="DOC",
        cantidad_contratada=Decimal("1"),
        ahora=AHORA,
    )
    verificada = registrar_verificacion_elemento(
        con_manual,
        inicial.elementos[0].identificador,
        estado=EstadoElementoEntrega.RECIBIDO,
        verificador="Ana Pérez",
        ahora=AHORA,
    )
    resincronizada = sincronizar_elementos_desde_expediente(
        verificada, _expediente_base(), informe, ahora=AHORA
    )
    assert len(resincronizada.elementos) == len(verificada.elementos)
    assert resincronizada.elementos[0].estado is EstadoElementoEntrega.RECIBIDO
    assert resincronizada.elementos[0].verificado_por == "Ana Pérez"
    assert resincronizada.elementos[-1].origen_item == "manual"
    assert resincronizada.elementos[-1].numero == len(resincronizada.elementos)


def test_fila_de_adicion_previa_se_absorbe_sin_perder_fotos_ni_cantidades() -> None:
    """Datos escritos por la versión anterior, donde la adición era una fila aparte."""
    evidencia = EvidenciaEntrega(
        identificador="ev-1", archivo="conos.jpg", tipo_mime="image/jpeg", recibida_id="rec-1"
    )
    previa = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="a-9-1",
                numero=9,
                descripcion="Balón de voleibol profesional",
                unidad="UND",
                cantidad_contratada=Decimal("3"),
                origen_item="adicion",
                clave_origen="adicion:9:BALON DE VOLEIBOL PROFESIONAL",
                evidencias=(evidencia,),
            ),
        ),
        recibidas=(
            RecibidaEntrega(
                identificador="rec-1",
                numero=1,
                estado=EstadoRecibidaEntrega.FINALIZADA,
                partidas=(PartidaRecibida(elemento_id="a-9-1", cantidad=Decimal("2")),),
            ),
        ),
    )
    informe = _detalle((_item_mod(1, "Balón de voleibol profesional", "3"),))
    fusionada = sincronizar_elementos_desde_expediente(
        previa, _expediente_base(), informe, ahora=AHORA
    )
    balon = fusionada.elementos[0]
    assert balon.origen_item == "contrato"
    assert balon.cantidad_contratada == Decimal("9")
    assert balon.evidencias == (evidencia,)
    assert balon.cantidad_recibida == Decimal("2")
    assert balon.estado is EstadoElementoEntrega.PARCIAL
    assert fusionada.recibidas[0].partidas[0].elemento_id == balon.identificador
    assert all(e.identificador != "a-9-1" for e in fusionada.elementos)


def test_crud_elementos_manuales_y_validaciones() -> None:
    base = sincronizar_elementos_desde_expediente(VerificacionEntrega(), _expediente_base())
    with pytest.raises(ValueError):
        agregar_elemento_manual(base, identificador="m-x", descripcion="   ")
    with pytest.raises(ValueError):
        agregar_elemento_manual(
            base, identificador="m-x", descripcion="Silla", cantidad_contratada=Decimal("0")
        )

    con_manual = agregar_elemento_manual(
        base,
        identificador="m-1",
        descripcion="Silla ergonómica",
        unidad="UND",
        cantidad_contratada=Decimal("2"),
    )
    with pytest.raises(ValueError):
        editar_elemento_manual(con_manual, "m-1", descripcion=" ")
    with pytest.raises(ValueError):
        editar_elemento_manual(
            con_manual, "m-1", descripcion="Silla", cantidad_contratada=Decimal("-1")
        )
    with pytest.raises(ValueError):
        editar_elemento_manual(
            con_manual, base.elementos[0].identificador, descripcion="Editado"
        )
    with pytest.raises(KeyError):
        editar_elemento_manual(con_manual, "inexistente", descripcion="Editado")

    editada = editar_elemento_manual(
        con_manual,
        "m-1",
        descripcion="Silla ergonómica negra",
        unidad="PZA",
        cantidad_contratada=Decimal("3"),
        ahora=AHORA,
    )
    assert editada.elementos[-1].descripcion == "Silla ergonómica negra"
    assert editada.elementos[-1].cantidad_contratada == Decimal("3")

    with pytest.raises(ValueError):
        eliminar_elemento_manual(editada, base.elementos[0].identificador)
    with pytest.raises(KeyError):
        eliminar_elemento_manual(editada, "inexistente")

    sin_manual, retirado = eliminar_elemento_manual(editada, "m-1", ahora=AHORA)
    assert retirado.identificador == "m-1"
    assert len(sin_manual.elementos) == len(base.elementos)


def test_verificacion_estados_cantidades_evidencias_y_cierre() -> None:
    verif = sincronizar_elementos_desde_expediente(VerificacionEntrega(), _expediente_base(), ahora=AHORA)
    elem_id = verif.elementos[0].identificador

    with pytest.raises(ValueError):
        registrar_verificacion_elemento(verif, elem_id, cantidad_recibida=Decimal("-1"))
    with pytest.raises(KeyError):
        registrar_verificacion_elemento(verif, "no-existe", estado=EstadoElementoEntrega.RECIBIDO)

    # Inferencia automática por cantidad: parcial -> recibido -> pendiente
    parcial = registrar_verificacion_elemento(
        verif,
        elem_id,
        cantidad_recibida=Decimal("3"),
        observacion="Llegó la mitad",
        verificador="Carlos",
        ahora=AHORA,
        via_publica=True,
    )
    assert parcial.elementos[0].estado is EstadoElementoEntrega.PARCIAL
    assert parcial.elementos[0].via_publica is True

    completo = registrar_verificacion_elemento(
        parcial,
        elem_id,
        cantidad_recibida=Decimal("6"),
        verificador="Carlos",
        ahora=AHORA,
    )
    assert completo.elementos[0].estado is EstadoElementoEntrega.RECIBIDO

    pendiente_por_cant = registrar_verificacion_elemento(
        completo, elem_id, cantidad_recibida=Decimal("0"), ahora=AHORA
    )
    assert pendiente_por_cant.elementos[0].estado is EstadoElementoEntrega.PENDIENTE
    assert pendiente_por_cant.elementos[0].cantidad_recibida is None

    # Estado explícito PARCIAL y PENDIENTE
    parcial_explicito = registrar_verificacion_elemento(
        pendiente_por_cant,
        elem_id,
        estado=EstadoElementoEntrega.PARCIAL,
        verificador="Supervisor",
        ahora=AHORA,
    )
    assert parcial_explicito.elementos[0].cantidad_recibida == Decimal("0")

    pendiente_explicito = registrar_verificacion_elemento(
        parcial_explicito,
        elem_id,
        estado=EstadoElementoEntrega.PENDIENTE,
        ahora=AHORA,
    )
    assert pendiente_explicito.elementos[0].estado is EstadoElementoEntrega.PENDIENTE

    # Evidencias
    ev = EvidenciaEntrega(
        identificador="ev-1", archivo="foto1.jpg", tipo_mime="image/jpeg", recibida_id="rec-1"
    )
    with pytest.raises(KeyError):
        agregar_evidencia_elemento(pendiente_explicito, "no-existe", ev)

    con_ev = agregar_evidencia_elemento(pendiente_explicito, elem_id, ev, ahora=AHORA)
    con_ev = agregar_evidencia_elemento(
        con_ev,
        elem_id,
        EvidenciaEntrega(
            identificador="ev-2", archivo="foto2.jpg", tipo_mime="image/jpeg", recibida_id="rec-2"
        ),
    )
    assert resumen_entrega(con_ev)["total_evidencias"] == 2

    with pytest.raises(KeyError):
        eliminar_evidencia_elemento(con_ev, "no-existe", "ev-1")
    with pytest.raises(KeyError):
        eliminar_evidencia_elemento(con_ev, elem_id, "ev-inexistente")
    with pytest.raises(ValueError):
        eliminar_evidencia_elemento(con_ev, elem_id, "ev-2", solo_recibida_id="rec-1")

    sin_una, eliminada = eliminar_evidencia_elemento(
        con_ev, elem_id, "ev-1", solo_recibida_id="rec-1", ahora=AHORA
    )
    assert eliminada.identificador == "ev-1"
    assert len(sin_una.elementos[0].evidencias) == 1

    # Enlace público y cierre
    with pytest.raises(ValueError):
        configurar_enlace_publico(sin_una, activo=True, token="")

    publica = configurar_enlace_publico(
        sin_una, activo=True, token="tok-abc", cerrada=True, responsable="Supervisor", ahora=AHORA
    )
    assert publica.enlace_publico_activo is True
    assert publica.cerrada is True
    assert publica.cerrada_por == "Supervisor"

    with pytest.raises(ValueError):
        registrar_verificacion_elemento(publica, elem_id, estado=EstadoElementoEntrega.RECIBIDO)
    with pytest.raises(ValueError):
        agregar_evidencia_elemento(publica, elem_id, ev)
    with pytest.raises(ValueError):
        eliminar_evidencia_elemento(publica, elem_id, "ev-2")

    reabierta = configurar_enlace_publico(publica, cerrada=False, ahora=AHORA)
    assert reabierta.cerrada is False
    assert reabierta.cerrada_por == ""

    desactivada = configurar_enlace_publico(reabierta, activo=False, ahora=AHORA)
    assert desactivada.enlace_publico_activo is False

    assert resumen_entrega(VerificacionEntrega())["porcentaje"] == 0


def test_recibidas_parciales_multiples_consolidacion_legado_y_anulacion() -> None:
    base = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), _expediente_base(), ahora=AHORA
    )
    elem1 = base.elementos[0].identificador  # contratado 6
    elem2 = base.elementos[1].identificador  # contratado 1

    # Recalcular sin recibidas no altera el estado
    assert recalcular_elementos_desde_recibidas(base) == base

    # Validaciones de entrada para abrir y registrar partidas
    with pytest.raises(ValueError):
        asegurar_recibida_en_curso(base, recibida_id="  ")
    with pytest.raises(ValueError):
        registrar_partida_recibida(base, elem1, cantidad=Decimal("-1"))
    with pytest.raises(KeyError):
        registrar_partida_recibida(base, "inexistente", cantidad=Decimal("1"))
    with pytest.raises(ValueError):
        finalizar_recibida(base)

    # Recibida #1 parcial: 2 de 6 del elemento 1
    r1 = registrar_partida_recibida(
        base,
        elem1,
        cantidad=Decimal("2"),
        observacion="Primera entrega parcial",
        verificador="Laura Almacén",
        via_publica=True,
        recibida_id="rec-1",
        ahora=AHORA,
    )
    assert recibida_en_curso(r1) is not None
    assert r1.elementos[0].estado is EstadoElementoEntrega.PARCIAL
    assert r1.elementos[0].cantidad_recibida == Decimal("2")
    assert resumen_entrega(r1)["tiene_recibida_en_curso"] == 1

    # Actualizar datos en la misma recibida en curso (sin cambiar y cambiando)
    mismo, actual = asegurar_recibida_en_curso(r1, recibida_id="rec-otro")
    assert mismo == r1
    assert actual.identificador == "rec-1"

    con_datos, _ = asegurar_recibida_en_curso(
        r1,
        recibida_id="rec-1",
        entregado_por="Pedro Transportador",
        numero_remision="REM-100",
        observacion="Caja sellada",
        ahora=AHORA,
    )
    assert con_datos.recibidas[0].numero_remision == "REM-100"

    # Retirar partida con cantidad 0 deja la recibida vacía y no permite finalizar
    vacia = registrar_partida_recibida(con_datos, elem1, cantidad=Decimal("0"), ahora=AHORA)
    assert vacia.elementos[0].estado is EstadoElementoEntrega.PENDIENTE
    with pytest.raises(ValueError):
        finalizar_recibida(vacia)

    # Registrar partida 2 + excedente rechazado y luego permitido
    con_2 = registrar_partida_recibida(
        vacia,
        elem1,
        cantidad=Decimal("2"),
        observacion="Dos unidades",
        verificador="Laura Almacén",
        ahora=AHORA,
    )
    with pytest.raises(ValueError):
        registrar_partida_recibida(con_2, elem1, cantidad=Decimal("7"), ahora=AHORA)
    con_excedente = registrar_partida_recibida(
        con_2,
        elem1,
        cantidad=Decimal("7"),
        permitir_excedente=True,
        ahora=AHORA,
    )
    assert con_excedente.elementos[0].estado is EstadoElementoEntrega.RECIBIDO

    # Corregir de vuelta a 2 y finalizar Recibida #1
    corregida = registrar_partida_recibida(con_excedente, elem1, cantidad=Decimal("2"), ahora=AHORA)
    con_firma = actualizar_datos_recibida(
        corregida,
        "rec-1",
        firma_recibe_archivo="firma_r1.png",
        solo_en_curso=True,
        ahora=AHORA,
    )
    fin_r1 = finalizar_recibida(
        con_firma,
        "rec-1",
        entregado_por="Pedro Gómez",
        firma_entrega_archivo="firma_e1.png",
        ahora=AHORA,
    )
    assert fin_r1.recibidas[0].estado is EstadoRecibidaEntrega.FINALIZADA
    assert resumen_entrega(fin_r1)["total_recibidas"] == 1
    assert resumen_entrega(fin_r1)["tiene_recibida_en_curso"] == 0

    with pytest.raises(KeyError):
        actualizar_datos_recibida(fin_r1, "rec-no-existe", observacion="x")
    with pytest.raises(ValueError):
        actualizar_datos_recibida(fin_r1, "rec-1", observacion="x", solo_en_curso=True)

    # Recibida #2: excedente acumulado (2 + 5 = 7 > 6) exige confirmación; 4 completa los 6
    with pytest.raises(ValueError):
        registrar_partida_recibida(
            fin_r1, elem1, cantidad=Decimal("5"), recibida_id="rec-2", ahora=AHORA
        )
    r2 = registrar_partida_recibida(
        fin_r1,
        elem1,
        cantidad=Decimal("4"),
        verificador="Supervisor",
        recibida_id="rec-2",
        ahora=AHORA,
    )
    assert r2.elementos[0].estado is EstadoElementoEntrega.RECIBIDO
    assert r2.elementos[0].cantidad_recibida == Decimal("6")

    # No se puede finalizar una recibida que no es la en curso ni reabrir mientras hay otra en curso
    with pytest.raises(KeyError):
        finalizar_recibida(r2, "rec-1")
    with pytest.raises(ValueError):
        reabrir_recibida(r2, "rec-1")

    # Finalizar solo con evidencia fotográfica (sin nuevas partidas de cantidad)
    r2_sin_partida = registrar_partida_recibida(r2, elem1, cantidad=Decimal("0"), ahora=AHORA)
    r2_con_foto = agregar_evidencia_elemento(
        r2_sin_partida,
        elem2,
        EvidenciaEntrega(identificador="ev-r2", archivo="r2.jpg", recibida_id="rec-2"),
        ahora=AHORA,
    )
    fin_r2_foto = finalizar_recibida(r2_con_foto, ahora=AHORA)
    assert fin_r2_foto.recibidas[1].estado is EstadoRecibidaEntrega.FINALIZADA

    # Reabrir Recibida #2 (ya en curso retorna igual), agregar partida y finalizar
    reabierta_r2 = reabrir_recibida(fin_r2_foto, "rec-2", ahora=AHORA)
    assert reabrir_recibida(reabierta_r2, "rec-2") == reabierta_r2
    r2_completa = registrar_partida_recibida(
        reabierta_r2, elem1, cantidad=Decimal("4"), verificador="Supervisor", ahora=AHORA
    )
    fin_r2 = finalizar_recibida(r2_completa, ahora=AHORA)
    assert fin_r2.elementos[0].cantidad_recibida == Decimal("6")

    # Anular Recibida #2 recalcula a solo 2 recibidos
    anulada_r2 = anular_recibida(
        fin_r2, "rec-2", motivo="Error de conteo", responsable="Supervisor", ahora=AHORA
    )
    assert anulada_r2.elementos[0].cantidad_recibida == Decimal("2")
    assert anulada_r2.elementos[0].estado is EstadoElementoEntrega.PARCIAL
    with pytest.raises(ValueError):
        anular_recibida(anulada_r2, "rec-2")
    with pytest.raises(ValueError):
        reabrir_recibida(anulada_r2, "rec-2")
    with pytest.raises(ValueError):
        actualizar_datos_recibida(anulada_r2, "rec-2", observacion="x")
    with pytest.raises(KeyError):
        reabrir_recibida(anulada_r2, "rec-no")
    with pytest.raises(KeyError):
        anular_recibida(anulada_r2, "rec-no")

    # Consolidación automática de datos legados (sin recibidas previas)
    legado = registrar_verificacion_elemento(
        base, elem1, cantidad_recibida=Decimal("3"), verificador="Ana", ahora=AHORA
    )
    con_nueva = registrar_partida_recibida(
        legado,
        elem2,
        cantidad=Decimal("1"),
        verificador="Luis",
        recibida_id="rec-new",
        ahora=AHORA,
    )
    assert len(con_nueva.recibidas) == 2
    assert con_nueva.recibidas[0].numero == 1
    assert con_nueva.recibidas[0].estado is EstadoRecibidaEntrega.FINALIZADA
    assert con_nueva.recibidas[0].partidas[0].cantidad == Decimal("3")
    assert con_nueva.recibidas[1].numero == 2
    assert con_nueva.recibidas[1].estado is EstadoRecibidaEntrega.EN_CURSO

    # Cobertura de ramas en verificación cerrada
    cerrada = configurar_enlace_publico(con_nueva, cerrada=True, responsable="Sup", ahora=AHORA)
    with pytest.raises(ValueError):
        asegurar_recibida_en_curso(cerrada, recibida_id="rec-x")
    with pytest.raises(ValueError):
        actualizar_datos_recibida(cerrada, "rec-new", observacion="x")
    with pytest.raises(ValueError):
        registrar_partida_recibida(cerrada, elem1, cantidad=Decimal("1"))
    with pytest.raises(ValueError):
        finalizar_recibida(cerrada)
    with pytest.raises(ValueError):
        reabrir_recibida(cerrada, "rec-new")
    with pytest.raises(ValueError):
        anular_recibida(cerrada, "rec-new")

    # Cobertura de rama cuando una partida de recibida previa quedó en 0 o elemento ya no existe
    manual_rec = VerificacionEntrega(
        elementos=base.elementos,
        recibidas=(
            RecibidaEntrega(
                identificador="rec-mix",
                numero=1,
                partidas=(
                    PartidaRecibida(elemento_id=elem1, cantidad=Decimal("0")),
                    PartidaRecibida(elemento_id="otro-id", cantidad=Decimal("2")),
                ),
            ),
        ),
    )
    recalc = recalcular_elementos_desde_recibidas(manual_rec)
    assert recalc.elementos[0].estado is EstadoElementoEntrega.PENDIENTE


def _informe_con_adiciones(*items: tuple[int, str, str]) -> InformeSupervision:
    return InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            items=tuple(
                ItemModificacion(
                    numero=numero, descripcion=texto, unidad="UND",
                    cantidad_modificada=Decimal(cantidad),
                )
                for numero, texto, cantidad in items
            ),
        )
    )


_KIT = "Kit de herramientas para mantenimiento de motores eléctricos tipo "


def test_dos_adiciones_que_empiezan_igual_entran_las_dos_a_la_entrega():
    """La clave recortaba la descripción y la segunda desaparecía sin aviso."""
    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(),
        Expediente(),
        _informe_con_adiciones((0, _KIT + "A", "3"), (0, _KIT + "B", "5")),
    )
    assert [(e.descripcion, e.cantidad_contratada) for e in verificacion.elementos] == [
        (_KIT + "A", Decimal(3)),
        (_KIT + "B", Decimal(5)),
    ]
    assert len({e.clave_origen for e in verificacion.elementos}) == 2


def test_agregar_una_adicion_parecida_conserva_lo_ya_verificado():
    primera = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), Expediente(), _informe_con_adiciones((0, _KIT + "B", "5"))
    )
    verificada = replace(
        primera,
        elementos=(replace(primera.elementos[0], observacion="Revisado en bodega"),),
    )
    despues = sincronizar_elementos_desde_expediente(
        verificada,
        Expediente(),
        _informe_con_adiciones((0, _KIT + "A", "3"), (0, _KIT + "B", "5")),
    )
    assert {e.descripcion[-1]: e.observacion for e in despues.elementos} == {
        "A": "",
        "B": "Revisado en bodega",
    }


def test_un_asiento_sin_fecha_no_se_presenta_como_adicion_en_tramite():
    bitacora = BitacoraModificaciones(
        asientos=(
            AsientoBitacora(
                secuencia=1,
                accion=AccionBitacora.MODIFICACION_APLICADA,
                registrado=None,
                items=(ItemModificacion(numero=0, descripcion="Silbato", cantidad_modificada=Decimal(2)),),
            ),
        )
    )
    assert [lote.etiqueta for lote in lotes_de_adicion(None, bitacora)] == ["Adición 1"]


@pytest.mark.parametrize(
    ("numero", "descripcion"),
    [(50, "Balón de voleibol"), (0, "Balón de voleibol profesional número cinco")],
)
def test_una_adicion_con_otro_numero_o_mas_detalle_suma_al_item_del_contrato(numero, descripcion):
    """Se reconoce por la descripción igual, o porque una contiene a la otra."""
    expediente = Expediente(
        items=(
            ItemPrecio(numero=1, descripcion="Malla", cantidad=Decimal(1)),
            ItemPrecio(numero=2, descripcion="Balón de voleibol", cantidad=Decimal(6)),
        )
    )
    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), expediente, _informe_con_adiciones((numero, descripcion, "4"))
    )
    assert [e.cantidad_contratada for e in verificacion.elementos] == [Decimal(1), Decimal(10)]


def test_una_referencia_del_contrato_sin_descripcion_no_absorbe_la_adicion():
    expediente = Expediente(items=(ItemPrecio(numero=1, descripcion="", cantidad=Decimal(1)),))
    verificacion = sincronizar_elementos_desde_expediente(
        VerificacionEntrega(), expediente, _informe_con_adiciones((0, "Colchoneta plegable", "4"))
    )
    assert [e.origen_item for e in verificacion.elementos] == ["adicion"]
