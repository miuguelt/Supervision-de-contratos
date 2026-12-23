"""Tier 1 — correo a la Subdirección y pasos legales del trámite modificatorio.

Se revisan tres cosas: que el correo diga las cifras y las normas que corresponden a cada
tipo de modificación, que un requisito que el expediente no acredita quede en «sin
verificar» y nunca como cumplido, y que una advertencia alta vigente impida remitir la
solicitud.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    AdvertenciaModificacion,
    Campo,
    CategoriaAdvertencia,
    DetalleJustificacionModificacion,
    EstadoAdvertencia,
    EstadoTramiteModificacion,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    ItemPrecio,
    Severidad,
    TipoModificacion,
)
from app.dominio.modificaciones import DiagnosticoModificacion
from app.dominio.tramite_modificacion import (
    ANEXOS_COMUNES,
    MARCA_PENDIENTE,
    NOMBRE_RESPONSABLE,
    Responsable,
    pasos_del_tramite,
    preparar_tramite,
    redactar_correo_subdireccion,
)

pytestmark = pytest.mark.tier1

FECHA_CORTE = date(2026, 12, 4)


def _expediente() -> Expediente:
    return Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        numero_contrato="CO1.PCCNTR.10147763",
        objeto="Compra de materiales de formación del área de deportes.",
        adjudicatario="GRAN COMERCIALIZADORA DE SANTANDER DEPORTES S.A.S.",
        valor_adjudicado=Decimal("10318193"),
        supervisor="Vladimir Velásquez Cañas",
        fecha_inicio=date(2026, 11, 25),
        fecha_terminacion=date(2026, 12, 18),
        items=(
            ItemPrecio(
                numero=6,
                descripcion="Balón de voleibol profesional tamaño oficial.",
                unidad="UND",
                cantidad=Decimal(5),
                precio_unitario_adjudicado=Decimal("187000"),
            ),
        ),
    )


def _informe() -> InformeSupervision:
    return InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.10147763"),
        contratista=Campo("GRAN COMERCIALIZADORA DE SANTANDER DEPORTES S.A.S."),
        objeto=Campo("Compra de materiales de formación del área de deportes."),
        valor_inicial=Campo("$10.318.193.oo"),
        fecha_terminacion=Campo("18/12/2026"),
    )


def _detalle(**cambios) -> DetalleJustificacionModificacion:
    base = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_VALOR,
        estado_tramite=EstadoTramiteModificacion.SOLICITUD_PREVIA,
        area_solicitante="el Grupo de Bienestar al Aprendiz",
        necesidad_tecnica="Se requieren cuatro balones adicionales para los juegos interáreas.",
        fuente_presupuestal="CDP 8526",
        items=(
            ItemModificacion(
                numero=6,
                descripcion="Balón de voleibol profesional tamaño oficial.",
                unidad="UND",
                cantidad_modificada=Decimal(4),
                valor_unitario=Decimal("187000"),
            ),
        ),
    )
    return replace(base, **cambios)


def _diagnostico(**cambios) -> DiagnosticoModificacion:
    base = DiagnosticoModificacion(
        valor_contrato_inicial=Decimal("10318193"),
        adiciones_previas=Decimal("0"),
        valor_modificacion=Decimal("748000"),
        nuevo_valor_proyectado=Decimal("11066193"),
        porcentaje_sobre_inicial=Decimal("7.25"),
        tope_50_valor=Decimal("5159096.50"),
        exceso_tope_50=Decimal("0"),
        cumple_tope_50=True,
        items_repetidos=(),
        items_nuevos=(),
        diferencias_precio=(),
        diferencias_redondeo=(),
        saldo_cdp_total=Decimal("2000000"),
        cumple_cdp=True,
        saldos_por_fuente=(),
        advertencias_criticas=(),
    )
    return replace(base, **cambios)


def _advertencia(codigo: str, severidad: Severidad, estado=EstadoAdvertencia.VIGENTE, nota=""):
    return AdvertenciaModificacion(
        codigo=codigo,
        categoria=CategoriaAdvertencia.TOPE_LEGAL,
        severidad=severidad,
        mensaje=f"Mensaje de la advertencia {codigo}.",
        recomendacion="Revise el dato que la origina.",
        estado=estado,
        nota_supervisor=nota,
    )


# --------------------------------------------------------------------------------------
# El correo
# --------------------------------------------------------------------------------------


def test_el_correo_de_adicion_dice_el_valor_la_fuente_y_el_tope() -> None:
    correo = redactar_correo_subdireccion(
        _expediente(), _informe(), _detalle(), _diagnostico()
    )

    assert correo.destinatario.startswith("Subdirección del Centro")
    assert "adición en valor y mayores cantidades" in correo.asunto
    assert "CO1.PCCNTR.10147763" in correo.asunto
    cuerpo = "\n".join(correo.parrafos)
    assert "Setecientos Cuarenta y Ocho Mil Pesos ($748.000.oo)" in cuerpo
    assert "CDP 8526" in cuerpo
    assert "tope del 50 %" in cuerpo
    assert "Ley 80 de 1993, artículo 40, parágrafo" in cuerpo
    assert "los precios unitarios coinciden con los adjudicados" in cuerpo
    assert correo.anexos[: len(ANEXOS_COMUNES)] == ANEXOS_COMUNES
    assert "Certificado de disponibilidad presupuestal" in " ".join(correo.anexos)
    assert correo.firma[0] == "Vladimir Velásquez Cañas"
    assert correo.advertencia_previa == ""
    assert "Asunto:" in correo.texto_plano and "Cordialmente," in correo.texto_plano


def test_el_correo_sin_datos_del_contrato_marca_lo_que_falta_por_diligenciar() -> None:
    correo = redactar_correo_subdireccion(
        Expediente(), InformeSupervision(), _detalle(), _diagnostico()
    )

    assert MARCA_PENDIENTE in correo.asunto
    assert correo.firma[0] == MARCA_PENDIENTE


def test_el_correo_sin_necesidad_escrita_remite_a_la_seccion_siete() -> None:
    correo = redactar_correo_subdireccion(
        _expediente(),
        _informe(),
        _detalle(necesidad_tecnica="", area_solicitante=""),
        _diagnostico(),
    )

    cuerpo = "\n".join(correo.parrafos)
    assert "el área requirente del Centro" in cuerpo
    assert "justificación técnica quedó escrita en la Sección 7" in cuerpo


def test_el_correo_advierte_cuando_hay_una_alta_vigente_y_relaciona_las_medias() -> None:
    advertencias = (
        _advertencia("TOPE-50", Severidad.ALTA),
        _advertencia("DUP-ITEMS", Severidad.MEDIA),
    )

    correo = redactar_correo_subdireccion(
        _expediente(), _informe(), _detalle(), _diagnostico(), advertencias
    )

    assert "No remita este correo todavía" in correo.advertencia_previa
    assert "TOPE-50" in correo.advertencia_previa
    assert "advertencia de severidad alta sin atender" in correo.advertencia_previa
    assert any("DUP-ITEMS" in parrafo for parrafo in correo.parrafos)
    assert any("advertencia de control vigente" in parrafo for parrafo in correo.parrafos)


def test_el_correo_cuenta_en_plural_varias_advertencias_altas() -> None:
    advertencias = (
        _advertencia("TOPE-50", Severidad.ALTA),
        _advertencia("CDP-SALDO", Severidad.ALTA),
        _advertencia("DUP-ITEMS", Severidad.MEDIA),
        _advertencia("PRECIO-ITEM-6", Severidad.MEDIA),
    )

    correo = redactar_correo_subdireccion(
        _expediente(), _informe(), _detalle(), _diagnostico(), advertencias
    )

    assert "advertencias de severidad alta sin atender" in correo.advertencia_previa
    assert any("advertencias de control vigentes" in parrafo for parrafo in correo.parrafos)


def test_el_correo_que_excede_el_tope_lo_dice_con_el_exceso_en_pesos() -> None:
    correo = redactar_correo_subdireccion(
        _expediente(),
        _informe(),
        _detalle(),
        _diagnostico(cumple_tope_50=False, exceso_tope_50=Decimal("1200000")),
    )

    cuerpo = "\n".join(correo.parrafos)
    assert "supera ese tope en $1.200.000.oo" in cuerpo
    assert "no es viable por el valor completo" in cuerpo


@pytest.mark.parametrize(
    ("cambios", "esperado"),
    [
        ({"cumple_cdp": False}, "no alcanza para la modificación"),
        ({"cumple_cdp": None}, "queda por verificar"),
        ({"adicion_ya_comprometida": True}, "vigente ya incluye el valor de la adición"),
        (
            {"diferencias_precio": ("El ítem 6 difiere del adjudicado.",)},
            "1 ítem presenta un precio unitario distinto al adjudicado",
        ),
        (
            {
                "diferencias_precio": (
                    "El ítem 6 difiere del adjudicado.",
                    "El ítem 7 difiere del adjudicado.",
                )
            },
            "2 ítems presentan un precio unitario distinto al adjudicado",
        ),
        ({"porcentaje_sobre_inicial": None}, "se mantiene dentro del tope"),
    ],
)
def test_el_parrafo_de_verificacion_refleja_lo_que_dice_el_diagnostico(cambios, esperado) -> None:
    correo = redactar_correo_subdireccion(
        _expediente(), _informe(), _detalle(), _diagnostico(**cambios)
    )

    assert esperado in "\n".join(correo.parrafos)


def test_la_modificacion_sin_items_no_afirma_nada_sobre_los_precios() -> None:
    correo = redactar_correo_subdireccion(
        _expediente(),
        _informe(),
        _detalle(tipo=TipoModificacion.PRORROGA_PLAZO, items=(), dias_adicionales=10),
        _diagnostico(valor_modificacion=Decimal("0"), porcentaje_sobre_inicial=None),
    )

    cuerpo = "\n".join(correo.parrafos)
    assert "precios unitarios coinciden" not in cuerpo
    assert "precio unitario distinto" not in cuerpo


@pytest.mark.parametrize(
    ("detalle_cambios", "diagnostico_cambios", "esperado"),
    [
        (
            {"tipo": TipoModificacion.ADICION_VALOR, "items": ()},
            {},
            "de 0 ítems relacionados",
        ),
        (
            {
                "tipo": TipoModificacion.PRORROGA_PLAZO,
                "dias_adicionales": 1,
                "nueva_fecha_terminacion": date(2026, 12, 19),
            },
            {},
            "de 1 día calendario, con nueva fecha de terminación proyectada para el 19/12/2026",
        ),
        (
            {
                "tipo": TipoModificacion.ADICION_Y_PRORROGA,
                "dias_adicionales": 15,
                "nueva_fecha_terminacion": date(2027, 1, 2),
            },
            {},
            "y una prórroga de 15 días calendario",
        ),
        (
            {"tipo": TipoModificacion.ADICION_Y_PRORROGA, "dias_adicionales": 15},
            {},
            f"proyectada para el {MARCA_PENDIENTE}",
        ),
        (
            {"tipo": TipoModificacion.COMPENSACION_REDUCCION},
            {"valor_modificacion": Decimal("-500000")},
            "reducción neta de Quinientos Mil Pesos ($500.000.oo)",
        ),
        (
            {"tipo": TipoModificacion.COMPENSACION_REDUCCION},
            {"valor_modificacion": Decimal("0")},
            "no requiere recursos presupuestales adicionales ($0.oo)",
        ),
        (
            {
                "tipo": TipoModificacion.SUSPENSION_REINICIO,
                "fecha_suspension": date(2026, 12, 5),
                "fecha_reinicio": date(2026, 12, 15),
                "dias_adicionales": 10,
            },
            {},
            "La suspensión va del 05/12/2026 al 15/12/2026, por 10 días",
        ),
        (
            {
                "tipo": TipoModificacion.SUSPENSION_REINICIO,
                "dias_adicionales": 1,
            },
            {},
            "se extiende hasta que cese la causal",
        ),
        (
            {
                "tipo": TipoModificacion.MODIFICACION_ADMINISTRATIVA,
                "clausula_anterior": "Sede Vélez",
                "clausula_nueva": "Sede Vélez y Subsede Barbosa",
            },
            {},
            "cambia la condición «Sede Vélez» por «Sede Vélez y Subsede Barbosa»",
        ),
        (
            {"tipo": TipoModificacion.MODIFICACION_ADMINISTRATIVA},
            {},
            f"cambia la condición «{MARCA_PENDIENTE}» por «{MARCA_PENDIENTE}»",
        ),
    ],
)
def test_el_correo_dice_las_cifras_propias_de_cada_tipo(
    detalle_cambios, diagnostico_cambios, esperado
) -> None:
    correo = redactar_correo_subdireccion(
        _expediente(),
        _informe(),
        _detalle(**detalle_cambios),
        _diagnostico(**diagnostico_cambios),
    )

    assert esperado in "\n".join(correo.parrafos)


def test_la_adicion_sin_fuente_presupuestal_la_deja_por_diligenciar() -> None:
    correo = redactar_correo_subdireccion(
        _expediente(), _informe(), _detalle(fuente_presupuestal=""), _diagnostico()
    )

    assert f"con cargo a {MARCA_PENDIENTE}" in "\n".join(correo.parrafos)


# --------------------------------------------------------------------------------------
# Los pasos
# --------------------------------------------------------------------------------------


def _pasos(detalle_cambios=None, diagnostico_cambios=None, fecha_corte=FECHA_CORTE, informe=None):
    return pasos_del_tramite(
        _expediente(),
        informe if informe is not None else _informe(),
        _detalle(**(detalle_cambios or {})),
        _diagnostico(**(diagnostico_cambios or {})),
        fecha_corte,
    )


def test_los_pasos_van_numerados_y_reparten_responsables() -> None:
    pasos = _pasos()

    assert [paso.orden for paso in pasos] == list(range(1, len(pasos) + 1))
    responsables = {paso.responsable for paso in pasos}
    assert responsables == {
        Responsable.CONTRATISTA,
        Responsable.SUPERVISOR,
        Responsable.SUBDIRECCION,
    }
    assert set(NOMBRE_RESPONSABLE) == responsables
    assert all(paso.fundamento.rstrip().endswith(".") for paso in pasos)
    assert all(paso.oportunidad.rstrip().endswith(".") for paso in pasos)


def test_la_adicion_exige_tope_cdp_precios_y_ampliacion_de_garantia() -> None:
    pasos = _pasos()
    acciones = [paso.accion for paso in pasos]

    assert any("no supere el cincuenta por ciento" in a for a in acciones)
    assert any("certificado de disponibilidad presupuestal que respalde" in a for a in acciones)
    assert any("precios unitarios de la oferta adjudicada" in a for a in acciones)
    assert any("amplíe el valor asegurado" in a for a in acciones)


def test_el_tope_excedido_y_el_cdp_insuficiente_quedan_como_requisitos_incumplidos() -> None:
    pasos = _pasos(diagnostico_cambios={"cumple_tope_50": False, "cumple_cdp": False})

    incumplidos = [paso.accion for paso in pasos if paso.cumplido is False]
    assert any("cincuenta por ciento" in a for a in incumplidos)
    assert any("certificado de disponibilidad presupuestal que respalde" in a for a in incumplidos)


def test_el_saldo_del_cdp_que_no_se_puede_calcular_queda_sin_verificar() -> None:
    pasos = _pasos(diagnostico_cambios={"cumple_cdp": None})

    paso = next(p for p in pasos if "certificado de disponibilidad presupuestal que respalde" in p.accion)
    assert paso.cumplido is None


def test_el_precio_distinto_al_adjudicado_incumple_el_paso_de_invariabilidad() -> None:
    pasos = _pasos(diagnostico_cambios={"diferencias_precio": ("El ítem 6 difiere.",)})

    paso = next(p for p in pasos if "precios unitarios de la oferta adjudicada" in p.accion)
    assert paso.cumplido is False


def test_la_prorroga_pedida_dentro_del_plazo_queda_acreditada() -> None:
    pasos = _pasos(
        detalle_cambios={
            "tipo": TipoModificacion.PRORROGA_PLAZO,
            "dias_adicionales": 15,
            "nueva_fecha_terminacion": date(2027, 1, 2),
        }
    )

    solicitud = next(p for p in pasos if "Solicitar la prórroga" in p.accion)
    fechas = next(p for p in pasos if "días adicionales y la nueva fecha" in p.accion)
    assert solicitud.cumplido is True
    assert fechas.cumplido is True
    assert any("vigencia de todos los amparos" in p.accion for p in pasos)


def test_la_prorroga_pedida_despues_del_vencimiento_queda_incumplida() -> None:
    pasos = _pasos(
        detalle_cambios={"tipo": TipoModificacion.PRORROGA_PLAZO, "dias_adicionales": 15},
        fecha_corte=date(2027, 2, 1),
    )

    solicitud = next(p for p in pasos if "Solicitar la prórroga" in p.accion)
    fechas = next(p for p in pasos if "días adicionales y la nueva fecha" in p.accion)
    assert solicitud.cumplido is False
    assert fechas.cumplido is False


def test_sin_fecha_de_terminacion_conocida_la_oportunidad_queda_sin_verificar() -> None:
    expediente = replace(_expediente(), fecha_terminacion=None)

    pasos = pasos_del_tramite(
        expediente,
        InformeSupervision(),
        _detalle(tipo=TipoModificacion.PRORROGA_PLAZO, dias_adicionales=5),
        _diagnostico(),
        FECHA_CORTE,
    )

    solicitud = next(p for p in pasos if "Solicitar la prórroga" in p.accion)
    assert solicitud.cumplido is None


def test_la_fecha_del_informe_manda_sobre_la_del_expediente() -> None:
    informe = replace(_informe(), fecha_terminacion=Campo("01/01/2026"))

    pasos = _pasos(
        detalle_cambios={"tipo": TipoModificacion.PRORROGA_PLAZO, "dias_adicionales": 5},
        informe=informe,
    )

    solicitud = next(p for p in pasos if "Solicitar la prórroga" in p.accion)
    assert solicitud.cumplido is False


def test_la_compensacion_exige_equivalencia_tecnica_y_liberacion_de_saldo() -> None:
    pasos = _pasos(detalle_cambios={"tipo": TipoModificacion.COMPENSACION_REDUCCION})
    acciones = [paso.accion for paso in pasos]

    assert any("especificación técnica igual o superior" in a for a in acciones)
    assert any("Liberar del registro presupuestal" in a for a in acciones)


def test_la_suspension_exige_acta_aviso_al_asegurador_y_reinicio() -> None:
    pasos = _pasos(
        detalle_cambios={
            "tipo": TipoModificacion.SUSPENSION_REINICIO,
            "fecha_suspension": date(2026, 12, 5),
            "fecha_reinicio": date(2026, 12, 15),
        }
    )

    acta = next(p for p in pasos if "acta de suspensión" in p.accion)
    reinicio = next(p for p in pasos if "acta de reinicio" in p.accion)
    assert acta.cumplido is True
    assert reinicio.cumplido is True
    assert any("Informar a la aseguradora" in p.accion for p in pasos)


def test_la_suspension_sin_fechas_deja_el_acta_y_el_reinicio_sin_cumplir() -> None:
    pasos = _pasos(detalle_cambios={"tipo": TipoModificacion.SUSPENSION_REINICIO})

    acta = next(p for p in pasos if "acta de suspensión" in p.accion)
    reinicio = next(p for p in pasos if "acta de reinicio" in p.accion)
    assert acta.cumplido is False
    assert reinicio.cumplido is False


def test_la_modificacion_administrativa_contrasta_las_condiciones() -> None:
    pasos = _pasos(
        detalle_cambios={
            "tipo": TipoModificacion.MODIFICACION_ADMINISTRATIVA,
            "clausula_anterior": "Sede Vélez",
            "clausula_nueva": "Sede Vélez y Subsede Barbosa",
        }
    )

    contraste = next(p for p in pasos if "condición vigente frente a la nueva" in p.accion)
    assert contraste.cumplido is True
    assert not any("cesión del contrato" in p.accion for p in pasos)


def test_la_cesion_agrega_la_autorizacion_previa_de_la_subdireccion() -> None:
    pasos = _pasos(
        detalle_cambios={
            "tipo": TipoModificacion.MODIFICACION_ADMINISTRATIVA,
            "cesionario_nombre": "DEPORTES DEL ORIENTE S.A.S.",
            "cesionario_documento": "900123456-7",
        }
    )

    cesion = next(p for p in pasos if "cesión del contrato" in p.accion)
    assert cesion.responsable is Responsable.SUBDIRECCION
    assert cesion.cumplido is True
    assert "Ley 80 de 1993, artículo 41, inciso 3." == cesion.fundamento


def test_la_cesion_sin_documento_del_cesionario_queda_sin_cumplir() -> None:
    pasos = _pasos(
        detalle_cambios={
            "tipo": TipoModificacion.MODIFICACION_ADMINISTRATIVA,
            "cesionario_nombre": "DEPORTES DEL ORIENTE S.A.S.",
        }
    )

    cesion = next(p for p in pasos if "cesión del contrato" in p.accion)
    assert cesion.cumplido is False


def test_la_modificacion_sin_acuerdo_ni_necesidad_incumple_los_dos_primeros_pasos() -> None:
    pasos = _pasos(
        detalle_cambios={
            "acuerdo_contratista": False,
            "necesidad_tecnica": "",
            "no_altera_objeto": False,
        }
    )

    assert pasos[0].cumplido is False
    assert pasos[1].cumplido is False


def test_el_tramite_formalizado_acredita_la_autorizacion_y_el_otrosi() -> None:
    pasos = _pasos(
        detalle_cambios={"estado_tramite": EstadoTramiteModificacion.FORMALIZADA}
    )

    autorizacion = next(p for p in pasos if "ordenador del gasto" in p.accion)
    otrosi = next(p for p in pasos if "Suscribir el otrosí" in p.accion)
    assert autorizacion.cumplido is True
    assert otrosi.cumplido is True


def test_en_solicitud_previa_la_autorizacion_y_el_otrosi_quedan_sin_verificar() -> None:
    pasos = _pasos()

    autorizacion = next(p for p in pasos if "ordenador del gasto" in p.accion)
    otrosi = next(p for p in pasos if "Suscribir el otrosí" in p.accion)
    assert autorizacion.cumplido is None
    assert otrosi.cumplido is None


def test_todos_los_tramites_cierran_con_publicacion_y_archivo() -> None:
    for tipo in (
        TipoModificacion.ADICION_VALOR,
        TipoModificacion.PRORROGA_PLAZO,
        TipoModificacion.ADICION_Y_PRORROGA,
        TipoModificacion.COMPENSACION_REDUCCION,
        TipoModificacion.SUSPENSION_REINICIO,
        TipoModificacion.MODIFICACION_ADMINISTRATIVA,
    ):
        acciones = [paso.accion for paso in _pasos(detalle_cambios={"tipo": tipo})]
        assert any("dentro de los tres días hábiles" in a for a in acciones)
        assert any("Archivar en el expediente contractual" in a for a in acciones)


# --------------------------------------------------------------------------------------
# El trámite completo
# --------------------------------------------------------------------------------------


def test_el_tramite_reune_el_correo_y_los_pasos_de_cada_parte() -> None:
    tramite = preparar_tramite(
        _expediente(), _informe(), _detalle(), FECHA_CORTE, _diagnostico()
    )

    assert tramite is not None
    assert tramite.correo.asunto
    assert tramite.pasos_de(Responsable.CONTRATISTA)
    assert tramite.pasos_de(Responsable.SUPERVISOR)
    assert tramite.pasos_de(Responsable.SUBDIRECCION)
    assert tramite.advertencias_que_bloquean == ()
    assert tramite.listo_para_remitir is True


def test_el_tramite_calcula_el_diagnostico_cuando_no_se_lo_entregan() -> None:
    tramite = preparar_tramite(_expediente(), _informe(), _detalle(), FECHA_CORTE)

    assert tramite is not None
    assert "Setecientos Cuarenta y Ocho Mil Pesos" in "\n".join(tramite.correo.parrafos)


def test_una_advertencia_alta_vigente_impide_remitir_el_correo() -> None:
    tramite = preparar_tramite(
        _expediente(),
        _informe(),
        _detalle(),
        FECHA_CORTE,
        _diagnostico(),
        (_advertencia("TOPE-50", Severidad.ALTA),),
    )

    assert tramite is not None
    assert tramite.advertencias_que_bloquean == ("TOPE-50",)
    assert tramite.listo_para_remitir is False


def test_una_advertencia_aceptada_con_constancia_deja_remitir_el_correo() -> None:
    tramite = preparar_tramite(
        _expediente(),
        _informe(),
        _detalle(),
        FECHA_CORTE,
        _diagnostico(),
        (
            _advertencia(
                "TOPE-50",
                Severidad.ALTA,
                estado=EstadoAdvertencia.ACEPTADA,
                nota="El excedente se tramita en un proceso nuevo.",
            ),
        ),
    )

    assert tramite is not None
    assert tramite.advertencias_que_bloquean == ()
    assert tramite.listo_para_remitir is True
    assert tramite.correo.advertencia_previa == ""


def test_un_requisito_incumplido_tambien_impide_remitir_el_correo() -> None:
    tramite = preparar_tramite(
        _expediente(),
        _informe(),
        _detalle(),
        FECHA_CORTE,
        _diagnostico(cumple_tope_50=False, exceso_tope_50=Decimal("1000000")),
    )

    assert tramite is not None
    assert tramite.listo_para_remitir is False


@pytest.mark.parametrize(
    "cambios",
    [{"activa": False}, {"tipo": TipoModificacion.NINGUNA}],
)
def test_sin_modificacion_activa_no_hay_tramite(cambios) -> None:
    assert (
        preparar_tramite(_expediente(), _informe(), _detalle(**cambios), FECHA_CORTE) is None
    )
