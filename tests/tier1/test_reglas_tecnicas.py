"""Tier 1 — reglas de ingeniería y financieras del informe.

Los casos técnicos salen del expediente real: «modelo, tallas y colores a convenir» en los
uniformes, el sello FIFA y la tecnología Thermotech en los balones, y la mezcla de «UND»,
«Unidad» y «unidad» en la misma tabla.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    Campo,
    Certeza,
    Cotizacion,
    Garantia,
    InformeSupervision,
    ItemPrecio,
    Obligacion,
    Origen,
    RegistroFinanciero,
    Severidad,
)
from app.dominio.modelos import Amparo
from app.dominio.reglas.base import ContextoAnalisis
from app.dominio.reglas.financieras import (
    fi_01_recalculo_del_avance,
    fi_02_sobreejecucion,
    fi_03_periodo_del_informe,
    fi_04_valor_actual_contra_inicial,
    fi_05_saldo_negativo,
    fi_06_prorroga_y_polizas,
)
from app.dominio.reglas.ingenieria import (
    in_01_especificacion_abierta,
    in_02_marca_o_referencia,
    in_03_unidades_de_medida,
    in_04_descripcion_sin_magnitud,
    in_05_codigo_unspsc,
    in_06_trazabilidad_obligaciones,
    in_07_obligaciones_sin_reportar,
    in_08_plazo_frente_al_objeto,
    in_09_obligaciones_siga,
)

pytestmark = pytest.mark.tier1


def contexto(expediente, informe=None, **extra) -> ContextoAnalisis:
    return ContextoAnalisis(expediente=expediente, informe=informe, **extra)


def item(numero: int, descripcion: str, unidad: str = "UND", cantidad=Decimal(1)) -> ItemPrecio:
    return ItemPrecio(
        numero=numero,
        descripcion=descripcion,
        unidad=unidad,
        cantidad=cantidad,
        cotizaciones=(Cotizacion("GyG", Decimal("100000")),),
        origen=Origen("mercado.pdf", 1),
    )


# --------------------------------------------------------------------------------------
# IN-01 a IN-05
# --------------------------------------------------------------------------------------


def test_in01_detecta_la_especificacion_abierta(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(19, "Uniforme deportivo en tela Yepes. Modelo, tallas y colores a convenir."),
    )
    hallazgos = list(in_01_especificacion_abierta(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "a convenir" in hallazgos[0].descripcion


def test_in01_acepta_la_especificacion_cerrada(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Balón de voleibol de 65 cm y 270 gr, cuero sintético."),)
    assert list(in_01_especificacion_abierta(contexto(expediente_minimo))) == []


def test_in02_detecta_marcas_y_referencias(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(12, "Balón con sello FIFA Quality Pro y DIMAYOR, 68,5 cm."),
        item(25, "Malla de algodón profesional tenis de mesa 9819D de 178 cm."),
    )
    hallazgos = list(in_02_marca_o_referencia(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "FIFA" in hallazgos[0].descripcion
    # Una referencia de catálogo sin marca queda como informativa: restringe menos que un sello.
    assert hallazgos[1].severidad is Severidad.INFORMATIVA
    assert "9819D" in hallazgos[1].descripcion


def test_in02_marca_referencia_sola_como_informativa(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Tablero marcador modelo AB1234 de 38,5 cm por 23 cm."),)
    hallazgos = list(in_02_marca_o_referencia(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.INFORMATIVA


def test_in02_acepta_la_descripcion_sin_marca(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Colchoneta de 100 cm por 50 cm y 4 cm de grosor."),)
    assert list(in_02_marca_o_referencia(contexto(expediente_minimo))) == []


def test_in03_detecta_unidades_faltantes_y_mezcladas(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, "Balón de 65 cm", unidad="UND"),
        item(2, "Colchoneta de 100 cm", unidad="Unidad"),
        item(3, "Malla de 9,5 m", unidad="unidad"),
        item(4, "Jabalina de 1,80 m", unidad="  "),
    )
    hallazgos = list(in_03_unidades_de_medida(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "no indican unidad" in hallazgos[0].descripcion
    assert hallazgos[1].severidad is Severidad.INFORMATIVA
    assert "Unidad, unidad" in hallazgos[1].descripcion


def test_in03_acepta_unidades_consistentes(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Balón de 65 cm"), item(2, "Malla de 9,5 m"))
    assert list(in_03_unidades_de_medida(contexto(expediente_minimo))) == []


def test_in03_sin_items_calla(expediente_minimo) -> None:
    expediente_minimo.items = ()
    assert list(in_03_unidades_de_medida(contexto(expediente_minimo))) == []


def test_in04_detecta_descripciones_sin_magnitud(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(19, "Uniforme deportivo para equipo de futbol masculino en tela Yepes"),
        item(20, "Peto"),
    )
    hallazgos = list(in_04_descripcion_sin_magnitud(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert hallazgos[1].severidad is Severidad.ALTA


def test_in04_acepta_descripciones_medibles(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Balón de voleibol de 65 cm de circunferencia"),)
    assert list(in_04_descripcion_sin_magnitud(contexto(expediente_minimo))) == []


def test_in05_exige_codigos_unspsc(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Balón de 65 cm"),)
    expediente_minimo.unspsc = ()
    hallazgos = list(in_05_codigo_unspsc(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.MEDIA


def test_in05_reporta_codigos_sin_asignar(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Balón de 65 cm"),)
    hallazgos = list(in_05_codigo_unspsc(contexto(expediente_minimo)))
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR


def test_in05_acepta_items_clasificados(expediente_minimo) -> None:
    expediente_minimo.items = (replace(item(1, "Balón de 65 cm"), unspsc="49161504"),)
    assert list(in_05_codigo_unspsc(contexto(expediente_minimo))) == []


def test_in05_sin_items_calla(expediente_minimo) -> None:
    expediente_minimo.items = ()
    assert list(in_05_codigo_unspsc(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# IN-06 a IN-09
# --------------------------------------------------------------------------------------


def test_in06_detecta_obligaciones_sin_actividad_ni_evidencia(
    expediente_minimo, informe_diligenciado
) -> None:
    informe_diligenciado.obligaciones = (
        Obligacion(1, "Entregar los bienes", actividad="", evidencia=""),
        Obligacion(2, "Garantizar la calidad", actividad="Se verificó", evidencia=""),
        Obligacion(3, "Responder a emergencias", actividad="No se ha presentado", evidencia=""),
    )
    hallazgos = list(in_06_trazabilidad_obligaciones(contexto(expediente_minimo, informe_diligenciado)))
    assert any("no reportan actividad" in h.descripcion for h in hallazgos)
    assert any("sin indicar producto ni evidencia" in h.descripcion for h in hallazgos)


def test_in06_detecta_la_evidencia_generica(expediente_minimo, informe_diligenciado) -> None:
    """Caso real: «se encuentra en el archivo de la gestión financiera»."""
    informe_diligenciado.obligaciones = (
        Obligacion(
            1,
            "Entregar las facturas",
            actividad="Se entregaron",
            evidencia="Acta de recibo a satisfacción que se encuentra en el archivo de la gestión financiera.",
        ),
    )
    hallazgos = list(in_06_trazabilidad_obligaciones(contexto(expediente_minimo, informe_diligenciado)))
    assert any("remite a un archivo sin identificar" in h.descripcion for h in hallazgos)


def test_in06_acepta_la_evidencia_identificada(expediente_minimo, informe_diligenciado) -> None:
    assert list(in_06_trazabilidad_obligaciones(contexto(expediente_minimo, informe_diligenciado))) == []


def test_in06_no_juzga_un_informe_en_blanco(expediente_minimo) -> None:
    assert list(in_06_trazabilidad_obligaciones(contexto(expediente_minimo, None))) == []
    assert (
        list(in_06_trazabilidad_obligaciones(contexto(expediente_minimo, InformeSupervision()))) == []
    )


def test_in07_detecta_obligaciones_del_contrato_ausentes(
    expediente_minimo, informe_diligenciado
) -> None:
    expediente_minimo.obligaciones = (
        Obligacion(1, "Proveer el servicio", origen=Origen("estudios.pdf", 11)),
        Obligacion(2, "Entregar los bienes nuevos y originales", origen=Origen("estudios.pdf", 12)),
    )
    hallazgos = list(in_07_obligaciones_sin_reportar(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert hallazgos[0].evidencias


def test_in07_acepta_el_informe_completo(expediente_minimo, informe_diligenciado) -> None:
    expediente_minimo.obligaciones = (Obligacion(1, "Proveer el servicio"),)
    assert list(in_07_obligaciones_sin_reportar(contexto(expediente_minimo, informe_diligenciado))) == []


def test_in07_sin_obligaciones_del_expediente_calla(expediente_minimo, informe_diligenciado) -> None:
    expediente_minimo.obligaciones = ()
    assert list(in_07_obligaciones_sin_reportar(contexto(expediente_minimo, informe_diligenciado))) == []
    assert list(in_07_obligaciones_sin_reportar(contexto(expediente_minimo, None))) == []


def test_in07_ignora_clausulas_no_exigibles_y_exclusiones_del_supervisor(
    expediente_minimo, informe_diligenciado
) -> None:
    expediente_minimo.obligaciones = (
        Obligacion(1, "Proveer el servicio", origen=Origen("estudios.pdf", 11)),
        Obligacion(
            2,
            "Para el presente contrato, NO se exigirá dicha obligación.",
            origen=Origen("estudios.pdf", 13),
        ),
    )
    assert list(in_07_obligaciones_sin_reportar(contexto(expediente_minimo, informe_diligenciado))) == []

    informe_con_exclusion = replace(
        informe_diligenciado,
        obligaciones=(Obligacion(1, "Proveer el servicio", incluida=False),),
    )
    assert list(in_07_obligaciones_sin_reportar(contexto(expediente_minimo, informe_con_exclusion))) == []


def test_in08_advierte_el_plazo_exigente(expediente_minimo) -> None:
    expediente_minimo.items = tuple(item(numero, f"Elemento {numero} de 10 cm") for numero in range(1, 26))
    expediente_minimo.plazo_dias = 10
    hallazgos = list(in_08_plazo_frente_al_objeto(contexto(expediente_minimo)))
    assert hallazgos[0].severidad is Severidad.INFORMATIVA
    assert "confección" not in hallazgos[0].descripcion.lower()
    assert "2.5 ítems por día" in hallazgos[0].descripcion


def test_in06_ignora_obligaciones_excluidas_por_el_supervisor(
    expediente_minimo, informe_diligenciado
) -> None:
    informe_diligenciado.obligaciones = (
        Obligacion(1, "Obligación excluida", actividad="", evidencia="", incluida=False),
    )
    assert list(in_06_trazabilidad_obligaciones(contexto(expediente_minimo, informe_diligenciado))) == []


def test_in08_acepta_el_plazo_holgado(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, "Balón de 65 cm"),)
    expediente_minimo.plazo_dias = 30
    assert list(in_08_plazo_frente_al_objeto(contexto(expediente_minimo))) == []


def test_in08_sin_plazo_o_sin_items_calla(expediente_minimo) -> None:
    expediente_minimo.plazo_dias = None
    assert list(in_08_plazo_frente_al_objeto(contexto(expediente_minimo))) == []


def test_in09_exige_la_seccion_del_sistema_de_gestion(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.obligaciones_siga = ()
    hallazgos = list(in_09_obligaciones_siga(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.MEDIA


def test_in09_acepta_la_seccion_presente(expediente_minimo, informe_diligenciado) -> None:
    assert list(in_09_obligaciones_siga(contexto(expediente_minimo, informe_diligenciado))) == []


def test_in09_no_juzga_un_informe_en_blanco(expediente_minimo) -> None:
    assert list(in_09_obligaciones_siga(contexto(expediente_minimo, None))) == []
    assert list(in_09_obligaciones_siga(contexto(expediente_minimo, InformeSupervision()))) == []


def test_in09_sin_obligaciones_no_exige_la_seccion(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.obligaciones_siga = ()
    informe_diligenciado.obligaciones = ()
    assert list(in_09_obligaciones_siga(contexto(expediente_minimo, informe_diligenciado))) == []


# --------------------------------------------------------------------------------------
# FI-01 a FI-06
# --------------------------------------------------------------------------------------


def test_fi01_acepta_el_avance_del_informe_real(expediente_minimo, informe_diligenciado) -> None:
    assert list(fi_01_recalculo_del_avance(contexto(expediente_minimo, informe_diligenciado))) == []


def test_fi01_detecta_las_tres_cifras_mal_calculadas(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.avance_financiero = (
        RegistroFinanciero(
            fecha=date(2026, 7, 30),
            numero_factura="2210",
            valor_facturado=Decimal("57762500"),
            valor_ejecutado=Decimal("50000000"),
            saldo=Decimal("60000000"),
            porcentaje=Decimal("44.60"),
        ),
    )
    hallazgos = list(fi_01_recalculo_del_avance(contexto(expediente_minimo, informe_diligenciado)))
    assert len(hallazgos) == 3
    assert {h.severidad for h in hallazgos} == {Severidad.ALTA, Severidad.MEDIA}


def test_fi01_sin_valor_del_contrato_lo_dice(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_actual = Campo("")
    informe_diligenciado.valor_inicial = Campo("")
    hallazgos = list(fi_01_recalculo_del_avance(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA
    assert "no se puede verificar" in hallazgos[0].descripcion


def test_fi01_sin_pagos_calla(expediente_minimo) -> None:
    assert list(fi_01_recalculo_del_avance(contexto(expediente_minimo, InformeSupervision()))) == []
    assert list(fi_01_recalculo_del_avance(contexto(expediente_minimo, None))) == []


def test_fi01_usa_la_fecha_cuando_no_hay_factura(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.avance_financiero = (
        RegistroFinanciero(
            fecha=date(2026, 7, 30),
            valor_facturado=Decimal("1000"),
            valor_ejecutado=Decimal("9999"),
        ),
    )
    hallazgos = list(fi_01_recalculo_del_avance(contexto(expediente_minimo, informe_diligenciado)))
    assert "30/07/2026" in hallazgos[0].descripcion


def test_fi02_detecta_la_sobreejecucion(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.avance_financiero = (
        RegistroFinanciero(numero_factura="2210", valor_facturado=Decimal("200000000")),
    )
    hallazgos = list(fi_02_sobreejecucion(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA


def test_fi02_acepta_la_facturacion_dentro_del_valor(expediente_minimo, informe_diligenciado) -> None:
    assert list(fi_02_sobreejecucion(contexto(expediente_minimo, informe_diligenciado))) == []


def test_fi02_sin_valor_del_contrato_calla(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_actual = Campo("")
    informe_diligenciado.valor_inicial = Campo("")
    assert list(fi_02_sobreejecucion(contexto(expediente_minimo, informe_diligenciado))) == []
    assert list(fi_02_sobreejecucion(contexto(expediente_minimo, None))) == []


def test_fi03_detecta_la_factura_fuera_del_plazo(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.avance_financiero = (
        RegistroFinanciero(fecha=date(2027, 3, 1), numero_factura="2300", valor_facturado=Decimal("10")),
    )
    hallazgos = list(fi_03_periodo_del_informe(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.MEDIA


def test_fi03_acepta_la_factura_del_periodo(expediente_minimo, informe_diligenciado) -> None:
    assert list(fi_03_periodo_del_informe(contexto(expediente_minimo, informe_diligenciado))) == []
    assert list(fi_03_periodo_del_informe(contexto(expediente_minimo, None))) == []


def test_fi03_sin_numero_de_factura_lo_dice(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.avance_financiero = (
        RegistroFinanciero(fecha=date(2027, 3, 1), valor_facturado=Decimal("10")),
    )
    hallazgos = list(fi_03_periodo_del_informe(contexto(expediente_minimo, informe_diligenciado)))
    assert "sin número" in hallazgos[0].descripcion


def test_fi04_detecta_el_valor_actual_menor(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_actual = Campo("$100.000.000")
    hallazgos = list(fi_04_valor_actual_contra_inicial(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA


def test_fi04_detecta_la_adicion_sin_registrar(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_actual = Campo("$130.000.000")
    hallazgos = list(fi_04_valor_actual_contra_inicial(contexto(expediente_minimo, informe_diligenciado)))
    assert "no registra adición" in hallazgos[0].descripcion


def test_fi04_detecta_la_adicion_sobre_el_tope(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_actual = Campo("$200.000.000")
    informe_diligenciado.adicion = Campo("01")
    hallazgos = list(fi_04_valor_antes := fi_04_valor_actual_contra_inicial(contexto(expediente_minimo, informe_diligenciado)))
    assert "superan el tope" in hallazgos[0].descripcion


def test_fi04_acepta_la_adicion_dentro_del_tope(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_actual = Campo("$130.000.000")
    informe_diligenciado.adicion = Campo("01")
    assert list(fi_04_valor_actual_contra_inicial(contexto(expediente_minimo, informe_diligenciado))) == []


def test_fi04_acepta_el_contrato_sin_adiciones(expediente_minimo, informe_diligenciado) -> None:
    assert list(fi_04_valor_actual_contra_inicial(contexto(expediente_minimo, informe_diligenciado))) == []
    assert list(fi_04_valor_actual_contra_inicial(contexto(expediente_minimo, None))) == []


def test_fi04_sin_valores_calla(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_inicial = Campo("")
    assert list(fi_04_valor_actual_contra_inicial(contexto(expediente_minimo, informe_diligenciado))) == []


def test_fi05_detecta_el_saldo_negativo(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.avance_financiero = (
        RegistroFinanciero(numero_factura="2210", valor_facturado=Decimal("200000000")),
    )
    hallazgos = list(fi_05_saldo_negativo(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA


def test_fi05_acepta_el_saldo_positivo(expediente_minimo, informe_diligenciado) -> None:
    assert list(fi_05_saldo_negativo(contexto(expediente_minimo, informe_diligenciado))) == []
    assert list(fi_05_saldo_negativo(contexto(expediente_minimo, None))) == []


def test_fi05_sin_valor_del_contrato_calla(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.valor_actual = Campo("")
    informe_diligenciado.valor_inicial = Campo("")
    assert list(fi_05_saldo_negativo(contexto(expediente_minimo, informe_diligenciado))) == []


def test_fi06_exige_ampliar_las_polizas_con_la_prorroga(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.prorroga = Campo("01")
    informe_diligenciado.fecha_terminacion = Campo("18/06/2027")
    informe_diligenciado.garantias = (
        Garantia(
            titulo="GARANTÍA ÚNICA",
            amparos=(Amparo("Cumplimiento del contrato", date(2026, 6, 19), date(2026, 12, 18)),),
        ),
    )
    hallazgos = list(fi_06_prorroga_y_polizas(contexto(expediente_minimo, informe_diligenciado)))
    assert hallazgos[0].severidad is Severidad.ALTA
    assert "vencen antes" in hallazgos[0].descripcion


def test_fi06_reporta_la_prorroga_sin_polizas(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.prorroga = Campo("01")
    informe_diligenciado.garantias = ()
    hallazgos = list(fi_06_prorroga_y_polizas(contexto(expediente_minimo, informe_diligenciado)))
    assert "no reporta pólizas con vigencia verificable" in hallazgos[0].descripcion


def test_fi06_acepta_la_prorroga_con_polizas_vigentes(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.prorroga = Campo("01")
    assert list(fi_06_prorroga_y_polizas(contexto(expediente_minimo, informe_diligenciado))) == []


def test_fi06_sin_prorroga_calla(expediente_minimo, informe_diligenciado) -> None:
    assert list(fi_06_prorroga_y_polizas(contexto(expediente_minimo, informe_diligenciado))) == []
    assert list(fi_06_prorroga_y_polizas(contexto(expediente_minimo, None))) == []


def test_fi06_sin_fecha_de_terminacion_calla(expediente_minimo, informe_diligenciado) -> None:
    informe_diligenciado.prorroga = Campo("01")
    informe_diligenciado.fecha_terminacion = Campo("")
    assert list(fi_06_prorroga_y_polizas(contexto(expediente_minimo, informe_diligenciado))) == []
