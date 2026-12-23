"""Tier 1 — dominio puro de modificaciones contractuales, justificación y reglas asociadas."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.dominio.bitacora_modificaciones import advertencias_de_diagnostico
from app.dominio.modelos import (
    AdvertenciaModificacion,
    AfectacionPresupuestal,
    AporteSeguridadSocial,
    Campo,
    CategoriaAdvertencia,
    CertificadoDisponibilidad,
    DetalleJustificacionModificacion,
    EstadoAdvertencia,
    EstadoResaltado,
    EstadoTramiteModificacion,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    ItemPrecio,
    ModificacionContrato,
    Obligacion,
    RegistroPresupuestal,
    Severidad,
    TipoModificacion,
)
from app.dominio.modificaciones import (
    CATALOGO_MODIFICACIONES,
    analizar_viabilidad_modificacion,
    aplicar_modificacion_a_informe,
    completar_detalle_minimo,
    consolidar_solicitudes_items,
    construir_bloque_justificacion,
    construir_constancia_modificacion,
    parsear_solicitud_filas,
    parsear_solicitud_items_csv,
    advertencias_aceptadas,
    advertencias_para_constancia,
    advertencias_sin_atender,
    parrafos_de_advertencias,
    subtotal_item_modificacion,
    sugerir_ajuste_tope_50,
)
from app.dominio.normalizacion import formatear_pesos_oo, numero_en_letras, pesos_en_letras
from app.dominio.reglas.base import ContextoAnalisis
from app.dominio.reglas.financieras import FI_07
from app.dominio.reglas.ingenieria import IN_10, IN_11
from app.dominio.reglas.legal import LG_14, LG_15
from app.dominio.reglas.precios import PR_12

pytestmark = pytest.mark.tier1


SOLICITUD_1_CSV = """ITEM,DESCRIPCION DEL ELEMENTO,UNIDAD DE,Cantidad,Valor Unitario,subtotal,
,,MEDIDA,,,,

3,"Jabalinas de atletismo para entrenamiento y aprendizaje.",UND,1,304130,,304130
,"Diseñadas para iniciación de estudiantes en técnica de lanzamiento.",,,,,
6,"Balón de voleibol profesional tamaño oficial.",UND,5,187000,,935000
7,"Balón de futbol sala diseñado para práctica.",UND,2,197625,,395250
,"La cubierta externa deberá estar fabricada en cuero sintético.",,,,,
21,"Peto deportivo sin mangas, masculino.",unidad,9,22525,,202725
,convenir.,,,,,
Nota al pie sin numero ni descripcion,,,,,
Total,,,,,,1837105
"""

SOLICITUD_2_CSV = """ITEM,DESCRIPCIÓN,,,,,UNIDAD DE MEDIDA,CANTIDAD ,Valor unitario,Sub total
6,"Balón de voleibol profesional tamaño oficial.",,,,,UND,4,187000,748000
15,"Juego de Cartas Uno.",,,,,Unidad,5,9988,49940
21,"Peto deportivo sin mangas, masculino.",,,,,unidad,10,22525,225250
,,,,,,,,Total,1023190
"""


def _expediente_base() -> Expediente:
    return Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        objeto=(
            "Contratar la compra de materiales de formación del área de deportes para apoyar "
            "los programas de formación titulada y el programa de bienestar al aprendiz."
        ),
        valor_adjudicado=Decimal("10318193"),
        fecha_inicio=date(2026, 11, 25),
        fecha_terminacion=date(2026, 12, 18),
        items=(
            ItemPrecio(3, "Jabalinas", "UND", Decimal("2"), precio_unitario_adjudicado=Decimal("304130")),
            ItemPrecio(4, "Balas", "UND", Decimal("3")),
            ItemPrecio(6, "Balón voleibol", "UND", Decimal("2"), precio_unitario_adjudicado=Decimal("187000")),
            ItemPrecio(7, "Balón futsal", "UND", Decimal("2"), precio_unitario_adjudicado=Decimal("197625")),
            ItemPrecio(15, "Cartas Uno", "Unidad", Decimal("5"), valor_adjudicado=Decimal("49940")),
            ItemPrecio(21, "Peto masculino", "unidad", Decimal("10"), precio_unitario_adjudicado=Decimal("22525")),
        ),
        cdp=CertificadoDisponibilidad(
            numero="8526",
            valor_total=Decimal("17000000"),
            saldo=Decimal("17000000"),
            afectaciones=(
                AfectacionPresupuestal("954642 BIENESTAR APRENDICES", "Propios", "20", Decimal("12000000")),
                AfectacionPresupuestal("954645 FORMACION", "Nación", "10", Decimal("5000000")),
            ),
        ),
        registros_presupuestales=(
            RegistroPresupuestal(
                numero="389026",
                valor_inicial=Decimal("10318193"),
                valor_actual=Decimal("10318193"),
                dependencia="954642 BIENESTAR APRENDICES",
            ),
        ),
    )


def _informe_base() -> InformeSupervision:
    return InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.10147763"),
        valor_inicial=Campo("$10.318.193"),
        valor_actual=Campo("$10.318.193"),
        fecha_inicio=Campo("25/11/2026"),
        fecha_terminacion=Campo("18/12/2026"),
        obligaciones=(
            Obligacion(1, "1. Constituir garantía única.", actividad="Constituida", evidencia="Póliza", resaltado=EstadoResaltado.NINGUNO),
            Obligacion(2, "2. Entregar materiales.", actividad="Borrador", evidencia="Pendiente", resaltado=EstadoResaltado.POR_CONFIRMAR),
        ),
        seguridad_social=(AporteSeguridadSocial(periodo="Noviembre", planilla="35436819"),),
    )


# --------------------------------------------------------------------------------------
# Normalización monetaria en letras
# --------------------------------------------------------------------------------------


def test_numero_y_pesos_en_letras_cubren_casos_colombianos() -> None:
    assert numero_en_letras(0) == "cero"
    assert numero_en_letras(-5) == "menos cinco"
    assert numero_en_letras(100) == "cien"
    assert numero_en_letras(101) == "ciento uno"
    assert numero_en_letras(30) == "treinta"
    assert numero_en_letras(45) == "cuarenta y cinco"
    assert numero_en_letras(1000) == "mil"
    assert numero_en_letras(21000) == "veintiún mil"
    assert numero_en_letras(1_000_000) == "un millón"
    assert pesos_en_letras(None) == ""
    assert pesos_en_letras(Decimal("1")) == "Un Peso"
    assert pesos_en_letras(Decimal("31")) == "Treinta y Un Pesos"
    assert pesos_en_letras(Decimal("-2000000")) == "Menos Dos Millones de Pesos"
    assert pesos_en_letras(Decimal("6664045.50")) == (
        "Seis Millones Seiscientos Sesenta y Cuatro Mil Cuarenta y Cinco Pesos con Cincuenta Centavos"
    )
    assert formatear_pesos_oo(Decimal("3544000")) == "$3.544.000.oo"
    assert formatear_pesos_oo(Decimal("10.50")) == "$10,50"
    assert formatear_pesos_oo(None) == ""


# --------------------------------------------------------------------------------------
# Parseo y consolidación de solicitudes
# --------------------------------------------------------------------------------------


def test_parseo_csv_fusiona_continuaciones_y_detecta_totales() -> None:
    res1 = parsear_solicitud_items_csv(SOLICITUD_1_CSV, "Bienestar")
    assert res1.total_declarado == Decimal("1837105")
    assert len(res1.items) == 4
    assert "Diseñadas para iniciación" in res1.items[0].descripcion
    assert "La cubierta externa" in res1.items[2].descripcion
    assert res1.items[3].descripcion.endswith("convenir.")

    res2 = parsear_solicitud_items_csv(SOLICITUD_2_CSV, "Formación")
    assert res2.total_declarado == Decimal("1023190")
    assert [i.numero for i in res2.items] == [6, 15, 21]

    vacio = parsear_solicitud_items_csv("   ")
    assert vacio.advertencias
    sin_enc = parsear_solicitud_items_csv("A;B;C\n1;x;2")
    assert "encabezado" in sin_enc.advertencias[0]
    solo_enc = parsear_solicitud_items_csv("ITEM\tDESCRIPCION\tCANTIDAD\n")
    assert "válidos" in solo_enc.advertencias[0]

    # Delimitador punto y coma con subtotal pero sin valor unitario explícito y total en cero
    pyc = parsear_solicitud_items_csv(
        "ITEM;DESCRIPCION;UNIDAD;CANTIDAD;SUBTOTAL\n1;Balón;UND;2;200000\nTotal;;;;0"
    )
    assert pyc.items[0].valor_unitario == Decimal("100000.00")
    assert pyc.total_declarado is None


def test_parseo_filas_excel_encabezados_variados_y_cruce_por_descripcion() -> None:
    assert parsear_solicitud_filas(()).advertencias == ("La solicitud está vacía.",)
    assert "encabezado" in parsear_solicitud_filas((("Descripción", "Observación"), ("X", "Y"))).advertencias[0]

    filas_membrete = (
        ("CENTRO DE GESTIÓN AGROEMPRESARIAL DEL ORIENTE", "", "", "", ""),
        ("", "", "", "", ""),
        ("No.", "Material", "U.M.", "Cant.", "Precio Unitario"),
        ("3.", "Jabalinas de atletismo", "UND", "2", "304130"),
        ("6", "Balón voleibol", "UND", "1", ""),
    )
    res_con_num = parsear_solicitud_filas(filas_membrete, "Excel 1")
    assert len(res_con_num.items) == 2
    assert res_con_num.items[0].numero == 3

    # Un encabezado combinado para subtotal puede ocupar también la columna contigua;
    # se debe leer el importe desde la última columna del rango.
    filas_subtotal_combinado = (
        ("ITEM", "DESCRIPCION", "UNIDAD", "CANTIDAD", "VALOR UNITARIO", "SUBTOTAL", "SUBTOTAL"),
        ("6", "Balón de voleibol", "UND", "5", "187000", "", "935000"),
    )
    subtotal_combinado = parsear_solicitud_filas(filas_subtotal_combinado)
    assert subtotal_combinado.items[0].subtotal_declarado == Decimal("935000")
    encabezado_descripcion_duplicado = parsear_solicitud_filas(
        (
            ("ITEM", "DESCRIPCION", "DESCRIPCION", "CANTIDAD"),
            ("6", "Balón original", "Descripción alterna", "5"),
        )
    )
    assert encabezado_descripcion_duplicado.items[0].descripcion == "Balón original"

    # Encabezados frecuentes en solicitudes de deportes: N°, UND, VR. UNIT. y TOTAL
    filas_formato_deportes = (
        ("N°", "ELEMENTO", "UND", "CANT.", "VR. UNIT.", "TOTAL", "OBSERVACIONES"),
        ("1", "Balón baloncesto", "UND", "3", "120000", "360000", "Entrega inmediata"),
    )
    res_deportes = parsear_solicitud_filas(filas_formato_deportes, "Deportes")
    assert len(res_deportes.items) == 1
    assert res_deportes.items[0].numero == 1
    assert res_deportes.items[0].unidad == "UND"
    assert res_deportes.items[0].valor_unitario == Decimal("120000")
    assert res_deportes.items[0].subtotal_declarado == Decimal("360000")

    # Sin columna ITEM: solo descripción y cantidad, más fila sin cantidad que se omite
    filas_sin_item = (
        ("Descripción", "Unidad", "Cantidad", "Subtotal"),
        ("Balón futsal", "UND", "2", "395250"),
        ("Balón voleibol", "UND", "", "0"),
        ("", "UND", "4", "1000"),
        ("Sin cantidad", "UND", "abc", ""),
    )
    res_sin_item = parsear_solicitud_filas(filas_sin_item, "Bienestar")
    assert len(res_sin_item.items) == 1
    assert res_sin_item.items[0].numero == 0

    exp = _expediente_base()
    # Incluir también coincidencia parcial única (>= 8 chars), descripción vacía y sin coincidencia
    extra = (
        ItemModificacion(0, "", "UND", cantidad_modificada=Decimal("1")),
        ItemModificacion(0, "Jabalinas de atletismo", "UND", cantidad_modificada=Decimal("1")),
        ItemModificacion(0, "Balón", "UND", cantidad_modificada=Decimal("1")),
        ItemModificacion(0, "Elemento inexistente en contrato", "UND", cantidad_modificada=Decimal("1")),
    )
    consolidados = consolidar_solicitudes_items(
        (("Bienestar", res_sin_item.items), ("Extra", extra)),
        exp,
    )
    por_num = {i.numero: i for i in consolidados}
    assert 7 in por_num
    assert 3 in por_num
    assert por_num[7].valor_unitario == Decimal("197625")
    # Sin expediente también debe cubrir el retorno rápido
    assert len(consolidar_solicitudes_items((("S", (ItemModificacion(0, "Jabalinas", "UND", Decimal("1")),)),), Expediente())) == 1


def test_completar_detalle_minimo_autocompleta_solo_campos_vacios() -> None:
    exp = _expediente_base()
    inf = _informe_base()

    inactivo = DetalleJustificacionModificacion(activa=False)
    assert completar_detalle_minimo(exp, inf, inactivo) is inactivo

    solo_materiales = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_VALOR,
        items=(
            ItemModificacion(3, "Jabalinas", "UND", cantidad_modificada=Decimal("1"), origen_solicitud="Bienestar (1) + Manual (1)"),
            ItemModificacion(6, "Balón", "UND", cantidad_modificada=Decimal("2"), origen_solicitud="Bienestar (2) + Formación (1)"),
        ),
    )
    completado = completar_detalle_minimo(exp, inf, solo_materiales)
    assert completado.area_solicitante == "Bienestar, Formación"
    assert "objeto" in completado.necesidad_tecnica
    assert completado.fuente_presupuestal == "CDP 8526"

    # Sin ítems ni objeto ni áreas reconocibles (prórroga)
    prorroga_vacia = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.PRORROGA_PLAZO,
        dias_adicionales=5,
    )
    comp_prorr = completar_detalle_minimo(Expediente(), None, prorroga_vacia)
    assert comp_prorr.area_solicitante == "el área requirente del Centro"
    assert comp_prorr.necesidad_tecnica == CATALOGO_MODIFICACIONES[TipoModificacion.PRORROGA_PLAZO].resumen

    # Si el usuario ya diligenció todo, se preserva intacto
    personalizado = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_VALOR,
        area_solicitante="Mi Área",
        necesidad_tecnica="Mi necesidad.",
        fuente_presupuestal="CDP 999",
        items=(ItemModificacion(3, "Jabalinas", "UND", cantidad_modificada=Decimal("1")),),
    )
    assert completar_detalle_minimo(exp, inf, personalizado) == personalizado


def test_consolidacion_suma_repetidos_y_detecta_exceso_y_cdp() -> None:
    exp = _expediente_base()
    s1 = parsear_solicitud_items_csv(SOLICITUD_1_CSV, "Solicitud 1").items
    s2 = parsear_solicitud_items_csv(SOLICITUD_2_CSV, "Solicitud 2").items
    extra = (
        ItemModificacion(0, "Elemento sin número", "UND", cantidad_modificada=Decimal("1"), subtotal_declarado=Decimal("50000")),
        ItemModificacion(99, "Elemento sin precio", "UND", cantidad_modificada=Decimal("2"), observacion="Prueba"),
    )
    consolidados = consolidar_solicitudes_items(
        (("Solicitud 1", s1), ("Solicitud 2", s2), ("Extra", extra)),
        exp,
    )
    por_num = {i.numero: i for i in consolidados}
    assert por_num[6].cantidad_modificada == Decimal("9")
    assert por_num[21].cantidad_modificada == Decimal("19")
    assert "+" in por_num[6].origen_solicitud
    assert subtotal_item_modificacion(por_num[0]) == Decimal("50000")
    assert subtotal_item_modificacion(por_num[99]) == Decimal("0")


# --------------------------------------------------------------------------------------
# Viabilidad, ajuste al 50 % y aplicación al informe
# --------------------------------------------------------------------------------------


def test_diagnostico_detecta_incumplimiento_tope_50_y_sugiere_ajuste() -> None:
    exp = _expediente_base()
    inf = _informe_base()
    items = (
        ItemModificacion(6, "Balón voleibol", "UND", cantidad_modificada=Decimal("30"), valor_unitario=Decimal("187000"), origen_solicitud="S1 (15) + S2 (15)"),
        ItemModificacion(3, "Jabalinas", "UND", cantidad_modificada=Decimal("2"), valor_unitario=Decimal("304130"), origen_solicitud="S1 (2)"),
    )
    detalle = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_VALOR,
        area_solicitante="Bienestar al Aprendiz y Coordinación Académica",
        necesidad_tecnica="Ampliar dotación de formación titulada y bienestar.",
        items=items,
        fuente_presupuestal="CDP 8526",
    )
    diag = analizar_viabilidad_modificacion(exp, inf, detalle)
    assert not diag.cumple_tope_50
    assert diag.exceso_tope_50 > 0
    assert diag.items_repetidos == (6,)
    assert diag.saldo_cdp_total == Decimal("6681807")
    assert diag.cumple_cdp is True
    assert len(diag.saldos_por_fuente) == 2

    assert exp.registros_presupuestales
    expediente_con_copias_rp = replace(
        exp,
        registros_presupuestales=(exp.registros_presupuestales[0],) * 4,
    )
    diagnostico_sin_doble_conteo = analizar_viabilidad_modificacion(
        expediente_con_copias_rp, inf, detalle
    )
    assert diagnostico_sin_doble_conteo.saldo_cdp_total == diag.saldo_cdp_total
    assert diagnostico_sin_doble_conteo.cumple_cdp is True

    # Un registro con varias líneas compromete en cada dependencia solo su parte.
    assert exp.cdp is not None
    cdp_dos_lineas = replace(
        exp.cdp,
        afectaciones=tuple(
            AfectacionPresupuestal(dependencia=dep, valor_inicial=Decimal("1000"))
            for dep in ("954642 BIENESTAR", "954645 CAMPESENA")
        ),
    )
    registro_dos_lineas = replace(
        exp.registros_presupuestales[0],
        lineas=(
            AfectacionPresupuestal(dependencia="954642 BIENESTAR", valor_actual=Decimal("600")),
            AfectacionPresupuestal(dependencia="954645 CAMPESENA", valor_inicial=Decimal("400")),
        ),
    )
    por_linea = analizar_viabilidad_modificacion(
        replace(exp, cdp=cdp_dos_lineas, registros_presupuestales=(registro_dos_lineas,)), inf, detalle
    )
    assert [s.valor_comprometido for s in por_linea.saldos_por_fuente] == [600, 400]

    ajustados, total_aj = sugerir_ajuste_tope_50(items, diag.tope_50_valor or Decimal("0"))
    assert total_aj <= (diag.tope_50_valor or Decimal("0"))
    assert ajustados

    # Caso sin exceso ya cumple
    mismos, total_igual = sugerir_ajuste_tope_50(ajustados, Decimal("99999999"))
    assert total_igual == total_aj and mismos == ajustados
    sin_precio, total_cero = sugerir_ajuste_tope_50(
        (ItemModificacion(1, "Sin precio", cantidad_modificada=Decimal("1")),),
        Decimal("10"),
    )
    assert total_cero == Decimal("0") and len(sin_precio) == 1


def test_aplicar_todos_los_tipos_de_modificacion_al_informe() -> None:
    exp = _expediente_base()
    inf = _informe_base()

    # Inactiva restaura informe normal
    inactivo, cambios_vacios, _ = aplicar_modificacion_a_informe(
        exp, inf, DetalleJustificacionModificacion(activa=False), date(2026, 11, 28)
    )
    assert inactivo.justificacion_modificacion == "N/A"
    assert not cambios_vacios

    # Solicitud previa de adición con modo_obligaciones="sin_ejecucion"
    detalle_adic = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_VALOR,
        estado_tramite=EstadoTramiteModificacion.SOLICITUD_PREVIA,
        area_solicitante="Bienestar al Aprendiz",
        necesidad_tecnica="Mayor número de aprendices.",
        items=(ItemModificacion(3, "Jabalinas", "UND", cantidad_modificada=Decimal("1"), valor_unitario=Decimal("304130")),),
        notas_adicionales="Nota operativa.",
    )
    act_adic, cambios, _ = aplicar_modificacion_a_informe(
        exp, inf, detalle_adic, date(2026, 11, 28), modo_obligaciones="sin_ejecucion"
    )
    assert act_adic.adicion.valor == "N/A"
    assert act_adic.valor_actual.valor == "$10.318.193"
    assert "autorizo la adición al contrato" in act_adic.certificacion
    assert act_adic.obligaciones[0].actividad == "Constituida"
    assert act_adic.obligaciones[1].actividad == "Esta actividad no se ha ejecutado"
    assert act_adic.avance_financiero == ()
    assert cambios

    # Prórroga formalizada
    detalle_prorr = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.PRORROGA_PLAZO,
        estado_tramite=EstadoTramiteModificacion.FORMALIZADA,
        area_solicitante="SST",
        necesidad_tecnica="Señalización pendiente.",
        dias_adicionales=10,
        acuerdo_contratista=False,
        conserva_condiciones=False,
    )
    act_prorr, _, _ = aplicar_modificacion_a_informe(exp, inf, detalle_prorr, date(2026, 11, 28))
    assert act_prorr.prorroga.valor == "1 (10 días)"
    assert act_prorr.fecha_terminacion.valor == "28/12/2026"
    assert "autorizo el pago" in act_prorr.certificacion

    # Mixta formalizada con fecha explícita
    detalle_mix = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_Y_PRORROGA,
        estado_tramite=EstadoTramiteModificacion.FORMALIZADA,
        area_solicitante="Mantenimiento",
        dias_adicionales=5,
        nueva_fecha_terminacion=date(2026, 12, 23),
        valor_modificacion=Decimal("1000000"),
    )
    act_mix, _, _ = aplicar_modificacion_a_informe(exp, inf, detalle_mix, date(2026, 11, 28))
    assert act_mix.adicion.valor == "1"
    assert act_mix.valor_actual.valor == "$11.318.193"
    assert act_mix.fecha_terminacion.valor == "23/12/2026"

    # Compensación/reducción (neutra y negativa)
    comp_neutra = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.COMPENSACION_REDUCCION,
        estado_tramite=EstadoTramiteModificacion.FORMALIZADA,
        valor_modificacion=Decimal("0"),
    )
    act_comp, _, _ = aplicar_modificacion_a_informe(exp, inf, comp_neutra, date(2026, 11, 28))
    assert "$0.oo" in act_comp.justificacion_modificacion

    comp_neg = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.COMPENSACION_REDUCCION,
        estado_tramite=EstadoTramiteModificacion.FORMALIZADA,
        valor_modificacion=Decimal("-500000"),
    )
    act_neg, _, _ = aplicar_modificacion_a_informe(exp, inf, comp_neg, date(2026, 11, 28))
    assert "liberarse" in act_neg.justificacion_modificacion

    # Suspensión y administrativa (cesión y cambio de cláusula)
    susp = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.SUSPENSION_REINICIO,
        fecha_suspension=date(2026, 12, 1),
        fecha_reinicio=date(2026, 12, 10),
        dias_adicionales=9,
    )
    assert "suspender temporalmente" in construir_bloque_justificacion(exp, inf, susp).texto_plano

    admin_cesion = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.MODIFICACION_ADMINISTRATIVA,
        cesionario_nombre="NUEVO PROVEEDOR SAS",
        cesionario_documento="900123456-1",
    )
    assert "cesión contractual" in construir_bloque_justificacion(exp, inf, admin_cesion).texto_plano

    admin_lugar = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.MODIFICACION_ADMINISTRATIVA,
        clausula_anterior="Sede Vélez",
        clausula_nueva="Sede Vélez y Subsede Barbosa",
        fundamento_sectorial="Decreto 249 de 2004.",
    )
    assert "Subsede Barbosa" in construir_bloque_justificacion(exp, inf, admin_lugar).texto_plano

    # Fundamento automático SST y genérico
    exp_sst = Expediente(objeto="Señalización de seguridad SST")
    assert "Resolución 2400 de 1979" in construir_bloque_justificacion(exp_sst, inf, detalle_prorr).texto_plano
    exp_gen = Expediente(objeto="Servicio de internet")
    detalle_gen = replace(detalle_prorr, area_solicitante="Dirección")
    assert "Ley 80 de 1993" in construir_bloque_justificacion(exp_gen, inf, detalle_gen).texto_plano

    # Adición que supera 50% en bloque y aplicación con exceso
    detalle_exceso = replace(
        detalle_adic,
        items=(ItemModificacion(3, "Jabalinas", "UND", cantidad_modificada=Decimal("30"), valor_unitario=Decimal("304130")),),
    )
    act_exc, cambios_exc, diag_exc = aplicar_modificacion_a_informe(exp, inf, detalle_exceso, date(2026, 11, 28))
    assert not diag_exc.cumple_tope_50
    assert "ADVERTENCIA CRÍTICA" in act_exc.justificacion_modificacion
    assert "no autoriza la suscripción del otrosí" in act_exc.certificacion
    assert "autorizo la adición al contrato" not in act_exc.certificacion
    assert any(c.campo == "TOPE 50 % (LEY 80 ART. 40)" for c in cambios_exc)

    exp_cdp_insuficiente = replace(
        exp,
        cdp=replace(exp.cdp, saldo=Decimal("1")),
    )
    act_cdp, _, diag_cdp = aplicar_modificacion_a_informe(
        exp_cdp_insuficiente, inf, detalle_adic, date(2026, 11, 28)
    )
    assert diag_cdp.cumple_cdp is False
    assert "no autoriza la suscripción del otrosí" in act_cdp.certificacion
    assert "certificado de disponibilidad presupuestal" in act_cdp.certificacion

    # Cantidad decimal no entera y bloque inactivo
    assert "2.5" in construir_bloque_justificacion(
        exp,
        inf,
        DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=(ItemModificacion(1, "Cable", "MTS", cantidad_modificada=Decimal("2.5"), valor_unitario=Decimal("1000")),),
        ),
    ).filas_tabla[0][3]
    assert construir_bloque_justificacion(exp, inf, DetalleJustificacionModificacion(activa=False)).texto_plano == "N/A"
    assert len(CATALOGO_MODIFICACIONES) == 6


# --------------------------------------------------------------------------------------
# Reglas deterministas de modificación (LG-14, LG-15, IN-10, IN-11, PR-12, FI-07)
# --------------------------------------------------------------------------------------


def test_reglas_modificacion_disparan_y_callan_segun_corresponda() -> None:
    exp = _expediente_base()
    inf_base = _informe_base()

    # Caso silencioso cuando no hay modificación activa
    ctx_inactivo = ContextoAnalisis(expediente=exp, informe=inf_base)
    for regla in (LG_14, LG_15, IN_10, IN_11, PR_12, FI_07):
        assert list(regla.evaluador(ctx_inactivo)) == []

    # Caso sin informe o tipo NINGUNA
    inf_ninguna = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(activa=True, tipo=TipoModificacion.NINGUNA)
    )
    ctx_ninguna = ContextoAnalisis(expediente=exp, informe=inf_ninguna)
    assert list(LG_14.evaluador(ctx_ninguna)) == []
    assert list(LG_15.evaluador(ctx_ninguna)) == []
    assert list(IN_10.evaluador(ctx_ninguna)) == []
    assert list(IN_11.evaluador(ctx_ninguna)) == []
    assert list(PR_12.evaluador(ctx_ninguna)) == []
    assert list(FI_07.evaluador(ctx_ninguna)) == []

    # LG-14: faltan datos + no altera objeto + suspensión sin fecha + cesión sin documento
    det_lg14 = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.SUSPENSION_REINICIO,
        no_altera_objeto=False,
        acuerdo_contratista=False,
    )
    inf_lg14 = InformeSupervision(detalle_modificacion=det_lg14)
    assert len(list(LG_14.evaluador(ContextoAnalisis(exp, inf_lg14)))) == 4

    det_cesion = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.MODIFICACION_ADMINISTRATIVA,
        area_solicitante="Contratación",
        necesidad_tecnica="Cesión",
        cesionario_nombre="OTRO SAS",
    )
    assert len(list(LG_14.evaluador(ContextoAnalisis(exp, InformeSupervision(detalle_modificacion=det_cesion))))) == 1

    # LG-15: sin PILA + certificación todavía autorizando pago + recordatorio póliza
    inf_lg15 = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(activa=True, tipo=TipoModificacion.ADICION_VALOR)
    )
    assert len(list(LG_15.evaluador(ContextoAnalisis(exp, inf_lg15)))) == 3

    # Silencio de LG-15 en modificación administrativa con PILA y certificación adecuada
    inf_lg15_ok = InformeSupervision(
        seguridad_social=(AporteSeguridadSocial(periodo="Nov", planilla="123"),),
        certificacion="Con base en lo anterior, autorizo la modificación contractual.",
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.MODIFICACION_ADMINISTRATIVA,
            area_solicitante="Dirección",
            necesidad_tecnica="Cambio de sede",
        ),
    )
    assert list(LG_15.evaluador(ContextoAnalisis(exp, inf_lg15_ok))) == []

    # IN-10: ítem nuevo, unidad distinta, repetido, unidad igual y expediente sin ítems
    inf_in10 = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=(
                ItemModificacion(99, "Nuevo", "UND", cantidad_modificada=Decimal("1")),
                ItemModificacion(3, "Jabalinas", "CAJA", cantidad_modificada=Decimal("1")),
                ItemModificacion(6, "Balón", "UND", cantidad_modificada=Decimal("2"), origen_solicitud="A + B"),
                ItemModificacion(7, "Balón futsal", "UND", cantidad_modificada=Decimal("1")),
            ),
        )
    )
    assert len(list(IN_10.evaluador(ContextoAnalisis(exp, inf_in10)))) == 3
    assert len(list(IN_10.evaluador(ContextoAnalisis(Expediente(), inf_in10)))) == 1
    inf_in10_ok = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=(ItemModificacion(4, "Balas", "UND", cantidad_modificada=Decimal("1")),),
        )
    )
    assert list(IN_10.evaluador(ContextoAnalisis(exp, inf_in10_ok))) == []

    # IN-11: contrato vencido vs próximo a vencer vs holgado vs sin fecha
    inf_vencido = InformeSupervision(
        fecha_terminacion=Campo("10/11/2026"),
        detalle_modificacion=DetalleJustificacionModificacion(activa=True, tipo=TipoModificacion.ADICION_VALOR),
    )
    assert len(list(IN_11.evaluador(ContextoAnalisis(exp, inf_vencido, fecha_analisis=date(2026, 11, 28))))) == 1

    inf_proximo = InformeSupervision(
        fecha_terminacion=Campo("02/12/2026"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=tuple(ItemModificacion(i, f"Item {i}") for i in range(1, 6)),
        ),
    )
    assert len(list(IN_11.evaluador(ContextoAnalisis(exp, inf_proximo, fecha_analisis=date(2026, 11, 28))))) == 1

    inf_holgado = InformeSupervision(
        fecha_terminacion=Campo("20/12/2026"),
        detalle_modificacion=DetalleJustificacionModificacion(activa=True, tipo=TipoModificacion.ADICION_VALOR),
    )
    assert list(IN_11.evaluador(ContextoAnalisis(exp, inf_holgado, fecha_analisis=date(2026, 11, 28)))) == []

    inf_sin_fin = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(activa=True, tipo=TipoModificacion.ADICION_VALOR)
    )
    assert list(IN_11.evaluador(ContextoAnalisis(exp, inf_sin_fin, fecha_analisis=date(2026, 11, 28)))) == []

    # PR-12: precio unitario distinto al adjudicado + diferencia de redondeo + ítem exacto + ítem sin ref
    inf_pr12 = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=(
                ItemModificacion(3, "Jabalinas", "UND", cantidad_modificada=Decimal("1"), valor_unitario=Decimal("310000"), subtotal_declarado=Decimal("310005")),
                ItemModificacion(15, "Cartas", "UND", cantidad_modificada=Decimal("5"), valor_unitario=Decimal("9988"), subtotal_declarado=Decimal("49938")),
                ItemModificacion(6, "Balón", "UND", cantidad_modificada=Decimal("2"), valor_unitario=Decimal("187000"), subtotal_declarado=Decimal("374000")),
                ItemModificacion(7, "Futsal", "UND", cantidad_modificada=Decimal("1")),
                ItemModificacion(4, "Balas", "UND", cantidad_modificada=Decimal("1"), valor_unitario=Decimal("146838")),
                ItemModificacion(99, "Nuevo", "UND", cantidad_modificada=Decimal("1"), valor_unitario=Decimal("5000")),
            ),
        )
    )
    assert len(list(PR_12.evaluador(ContextoAnalisis(exp, inf_pr12)))) == 3

    # Diagnóstico con ítem valor cero y valor_modificacion explícito
    diag_cero = analizar_viabilidad_modificacion(
        exp,
        inf_base,
        DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            valor_modificacion=Decimal("50000"),
            items=(ItemModificacion(99, "Sin precio", "UND", cantidad_modificada=Decimal("1")),),
        ),
    )
    assert diag_cero.valor_modificacion == Decimal("50000")
    assert diag_cero.items_nuevos == (99,)

    # FI-07: exceso del 50 % y exceso de CDP
    inf_fi07 = InformeSupervision(
        valor_inicial=Campo("$10.318.193"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            valor_modificacion=Decimal("7000000"),
        ),
    )
    hallazgos_fi07 = list(FI_07.evaluador(ContextoAnalisis(exp, inf_fi07)))
    assert len(hallazgos_fi07) == 2

    # FI-07: dentro de CDP sin exceso pero con fuentes (informativa)
    inf_fi07_ok = InformeSupervision(
        valor_inicial=Campo("$10.318.193"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            valor_modificacion=Decimal("1000000"),
        ),
    )
    assert len(list(FI_07.evaluador(ContextoAnalisis(exp, inf_fi07_ok)))) == 1

    # FI-07 sin CDP ni fuentes y adición previa
    exp_sin_cdp = Expediente(
        valor_adjudicado=Decimal("10000000"),
        modificaciones=(ModificacionContrato(numero="1", tipo="adicion", valor=Decimal("1000000")),),
    )
    inf_fi07_sin_cdp = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.COMPENSACION_REDUCCION,
            valor_modificacion=Decimal("0"),
        )
    )
    assert list(FI_07.evaluador(ContextoAnalisis(exp_sin_cdp, inf_fi07_sin_cdp))) == []


# --------------------------------------------------------------------------------------
# Advertencias de la bitácora dentro de la Sección 7 y de la certificación
# --------------------------------------------------------------------------------------


def _advertencia(codigo: str, **extra) -> AdvertenciaModificacion:
    base = {
        "codigo": codigo,
        "categoria": CategoriaAdvertencia.FACTURACION,
        "severidad": Severidad.ALTA,
        "mensaje": f"Mensaje de {codigo}.",
        "recomendacion": "Revise el soporte antes de continuar.",
    }
    base.update(extra)
    return AdvertenciaModificacion(**base)


def _detalle_adicion_simple() -> DetalleJustificacionModificacion:
    return DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_VALOR,
        area_solicitante="Bienestar al Aprendiz",
        necesidad_tecnica="Atender la demanda del semestre.",
        items=(
            ItemModificacion(
                numero=6,
                descripcion="Balón voleibol",
                unidad="UND",
                cantidad_modificada=Decimal("2"),
                valor_unitario=Decimal("187000"),
                origen_solicitud="Bienestar (2)",
            ),
        ),
    )


def test_la_seleccion_para_constancia_deja_fuera_las_informativas_vigentes() -> None:
    advertencias = (
        _advertencia("ALTA-1"),
        _advertencia("MEDIA-1", severidad=Severidad.MEDIA),
        _advertencia("INFO-1", severidad=Severidad.INFORMATIVA),
        _advertencia(
            "ACEPTADA-1",
            severidad=Severidad.INFORMATIVA,
            estado=EstadoAdvertencia.ACEPTADA,
            nota_supervisor="Queda constancia.",
        ),
        _advertencia("ATENDIDA-1", estado=EstadoAdvertencia.ATENDIDA),
        _advertencia("ACEPTADA-SIN-NOTA", estado=EstadoAdvertencia.ACEPTADA),
    )
    codigos = [a.codigo for a in advertencias_para_constancia(advertencias)]
    assert codigos == ["ALTA-1", "MEDIA-1", "ACEPTADA-1"]
    assert [a.codigo for a in advertencias_sin_atender(advertencias)] == ["ALTA-1"]
    assert [a.codigo for a in advertencias_aceptadas(advertencias)] == ["ACEPTADA-1"]


def test_los_parrafos_distinguen_la_advertencia_de_la_constancia() -> None:
    parrafos = parrafos_de_advertencias(
        (
            _advertencia("ALTA-1"),
            _advertencia("MEDIA-1", severidad=Severidad.MEDIA, recomendacion=" "),
            _advertencia(
                "ACEPTADA-1",
                estado=EstadoAdvertencia.ACEPTADA,
                nota_supervisor="El excedente irá a un proceso nuevo.",
            ),
        )
    )
    # El orden es por severidad y luego por código, así que se comprueba por contenido.
    alta = next(p for p in parrafos if "Mensaje de ALTA-1." in p)
    media = next(p for p in parrafos if "Mensaje de MEDIA-1." in p)
    aceptada = next(p for p in parrafos if "Mensaje de ACEPTADA-1." in p)
    assert alta.startswith("ADVERTENCIA CRÍTICA DE CONTROL LEGAL: ")
    assert "Revise el soporte" in alta
    assert media == "ADVERTENCIA DE CONTROL: Mensaje de MEDIA-1."
    assert aceptada.startswith("CONSTANCIA DEL SUPERVISOR: ")
    assert "El excedente irá a un proceso nuevo." in aceptada


def test_sin_advertencias_la_seccion_siete_queda_igual_que_antes() -> None:
    expediente = _expediente_base()
    informe = _informe_base()
    detalle = _detalle_adicion_simple()
    sin = construir_bloque_justificacion(expediente, informe, detalle)
    con_vacias = construir_bloque_justificacion(expediente, informe, detalle, None, ())
    assert sin.texto_plano == con_vacias.texto_plano
    assert sin.advertencia_critica == ""


def test_la_advertencia_alta_entra_en_la_seccion_siete_y_la_deja_marcada() -> None:
    bloque = construir_bloque_justificacion(
        _expediente_base(),
        _informe_base(),
        _detalle_adicion_simple(),
        None,
        (_advertencia("FACTURA-EXCEDE-VALOR"),),
    )
    assert "ADVERTENCIA CRÍTICA DE CONTROL LEGAL" in bloque.texto_plano
    assert bloque.advertencia_critica == "Mensaje de FACTURA-EXCEDE-VALOR."


def test_la_advertencia_aceptada_entra_como_constancia_sin_marcar_el_bloque() -> None:
    bloque = construir_bloque_justificacion(
        _expediente_base(),
        _informe_base(),
        _detalle_adicion_simple(),
        None,
        (
            _advertencia(
                "FACTURA-EXCEDE-VALOR",
                estado=EstadoAdvertencia.ACEPTADA,
                nota_supervisor="La diferencia corresponde a un anticipo ya legalizado.",
            ),
        ),
    )
    assert "CONSTANCIA DEL SUPERVISOR" in bloque.texto_plano
    assert bloque.advertencia_critica == ""


def test_una_advertencia_alta_vigente_impide_que_la_certificacion_autorice() -> None:
    expediente = _expediente_base()
    informe = _informe_base()
    actualizado, cambios, _ = aplicar_modificacion_a_informe(
        expediente,
        informe,
        _detalle_adicion_simple(),
        date(2026, 12, 1),
        advertencias=(_advertencia("FACTURA-EXCEDE-VALOR"),),
    )
    assert "no autoriza la suscripción del otrosí" in actualizado.certificacion
    assert "advertencias sin resolver" in actualizado.certificacion
    assert "sin resolver en la bitácora" in actualizado.observaciones
    assert any(c.seccion == "Control de advertencias" for c in cambios)


def test_la_advertencia_aceptada_con_nota_permite_autorizar_y_queda_citada() -> None:
    actualizado, cambios, _ = aplicar_modificacion_a_informe(
        _expediente_base(),
        _informe_base(),
        _detalle_adicion_simple(),
        date(2026, 12, 1),
        advertencias=(
            _advertencia(
                "FACTURA-EXCEDE-VALOR",
                estado=EstadoAdvertencia.ACEPTADA,
                nota_supervisor="La diferencia corresponde a un anticipo ya legalizado.",
            ),
        ),
    )
    assert "autorizo la adición al contrato" in actualizado.certificacion
    assert "Se deja constancia motivada sobre" in actualizado.certificacion
    assert "anticipo ya legalizado" in actualizado.certificacion
    assert any(c.seccion == "Control de advertencias" for c in cambios)


def test_dos_advertencias_altas_se_nombran_en_plural_en_las_observaciones() -> None:
    actualizado, _, _ = aplicar_modificacion_a_informe(
        _expediente_base(),
        _informe_base(),
        _detalle_adicion_simple(),
        date(2026, 12, 1),
        advertencias=(
            _advertencia("FACTURA-EXCEDE-VALOR"),
            _advertencia("CDP-SALDO", categoria=CategoriaAdvertencia.PRESUPUESTO),
        ),
    )
    assert "registra 2 advertencias de severidad alta" in actualizado.observaciones


def test_la_modificacion_formalizada_no_cambia_la_certificacion_por_advertencias() -> None:
    detalle = replace(
        _detalle_adicion_simple(),
        estado_tramite=EstadoTramiteModificacion.FORMALIZADA,
    )
    actualizado, _, _ = aplicar_modificacion_a_informe(
        _expediente_base(),
        _informe_base(),
        detalle,
        date(2026, 12, 1),
        advertencias=(_advertencia("FACTURA-EXCEDE-VALOR"),),
    )
    assert "autorizo el pago conforme lo pactado" in actualizado.certificacion


# --------------------------------------------------------------------------------------
# Adición que el registro presupuestal ya incluye
# --------------------------------------------------------------------------------------


def _adicion_con_rp(comprometido: str, valor: str = "5158907", **cambios):
    exp = _expediente_base()
    rp = replace(exp.registros_presupuestales[0], valor_actual=Decimal(comprometido))
    detalle = DetalleJustificacionModificacion(
        activa=True, tipo=TipoModificacion.ADICION_VALOR, valor_modificacion=Decimal(valor)
    )
    exp = replace(exp, registros_presupuestales=(rp,), **cambios)
    return exp, detalle, analizar_viabilidad_modificacion(exp, _informe_base(), detalle)


def test_una_adicion_ya_incluida_en_el_rp_no_vuelve_a_exigir_saldo() -> None:
    exp, detalle, diag = _adicion_con_rp("15477100")
    assert diag.saldo_cdp_total == Decimal("1522900")
    assert diag.adicion_ya_comprometida is True
    assert diag.cumple_cdp is True
    textos = " ".join(diag.advertencias_criticas)
    assert "supera el saldo disponible" not in textos
    assert "El RP vigente ya incluye esta adición." in textos
    derivadas = {
        a.codigo: a for a in advertencias_de_diagnostico(detalle, diag, datetime(2026, 12, 23))
    }
    assert "CDP-SALDO" not in derivadas
    assert "ya incluye esta adición" in derivadas["CDP-FUENTES"].recomendacion
    informe = replace(_informe_base(), detalle_modificacion=detalle)
    (aviso,) = FI_07.evaluador(ContextoAnalisis(exp, informe))
    assert aviso.severidad is Severidad.INFORMATIVA
    assert "ya incluye esta adición" in aviso.recomendacion


@pytest.mark.parametrize("comprometido", ["10318193", "14000000", "16000000"])
def test_un_rp_que_no_cuadra_con_la_adicion_si_exige_saldo(comprometido) -> None:
    """Un exceso por otro valor puede ser de otra modificación."""
    _, _, diag = _adicion_con_rp(comprometido)
    assert diag.adicion_ya_comprometida is False
    assert diag.cumple_cdp is (Decimal("5158907") <= Decimal("17000000") - Decimal(comprometido))
    assert "Verificar que el nuevo RP" in " ".join(diag.advertencias_criticas)


def test_sin_valor_del_contrato_no_se_sabe_si_el_rp_incluye_la_adicion() -> None:
    exp, detalle, _ = _adicion_con_rp("15477100", valor_adjudicado=None)
    diag = analizar_viabilidad_modificacion(exp, None, detalle)
    assert diag.adicion_ya_comprometida is False
    assert diag.cumple_cdp is False


def test_la_adicion_previa_tambien_cuenta_al_comparar_con_el_rp() -> None:
    previa = ModificacionContrato(tipo="Adición en valor", valor=Decimal("1000000"))
    _, _, diag = _adicion_con_rp("16477100", modificaciones=(previa,))
    assert diag.adicion_ya_comprometida is True
    _, _, sin_registrar = _adicion_con_rp("15477100", modificaciones=(previa,))
    assert sin_registrar.adicion_ya_comprometida is False


def test_construir_constancia_modificacion_cubre_todas_las_ramas() -> None:
    assert construir_constancia_modificacion(InformeSupervision()) == ""

    inf_adicion = InformeSupervision(
        adicion=Campo("1"),
        prorroga=Campo("N/A"),
        valor_actual=Campo("$15.477.100"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            valor_modificacion=Decimal("5158907"),
        ),
    )
    constancia = construir_constancia_modificacion(inf_adicion)
    assert "Constancia histórica:" in constancia
    assert "adición N.º 1" in constancia
    assert "$5.158.907" in constancia
    assert "$15.477.100" in constancia

    inf_prorroga = InformeSupervision(
        adicion=Campo("N/A"),
        prorroga=Campo("1"),
        fecha_terminacion=Campo("30/12/2026"),
        valor_actual=Campo("N/A"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.PRORROGA_PLAZO,
            dias_adicionales=12,
        ),
    )
    constancia_p = construir_constancia_modificacion(inf_prorroga)
    assert "prórroga N.º 1" in constancia_p
    assert "12 días adicionales" in constancia_p
    assert "30/12/2026" in constancia_p

    inf_minima = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.NINGUNA,
        )
    )
    constancia_min = construir_constancia_modificacion(inf_minima)
    assert constancia_min.startswith("Constancia histórica: se tramitó una modificación contractual.")
