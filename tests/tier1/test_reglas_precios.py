"""Tier 1 — reglas de precios.

Los casos de referencia salen del expediente real MC-RS-CGAO-032-2026: el ítem 2 con el
promedio tomado de la cotización menor, la columna de precio que suma el presupuesto solo si
se lee como total de la fila, y los veinticinco ítems valorados con dos cotizaciones.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    Certeza,
    ConsultaExterna,
    Cotizacion,
    EstadoConsulta,
    ItemPrecio,
    Origen,
    PrecioReferencia,
    Severidad,
)
from app.dominio.reglas.base import (
    ContextoAnalisis,
    Umbrales,
    coeficiente_variacion,
    desviacion_relativa,
    evidencia_de,
    mediana,
    promedio,
)
from app.dominio.reglas.precios import (
    REFERENCIA_PROCESO,
    pr_01_lectura_del_precio,
    pr_02_dispersion,
    pr_03_cotizacion_atipica,
    pr_04_promedio_declarado,
    pr_05_adjudicado_sobre_promedio,
    pr_06_suma_contra_presupuesto,
    pr_07_vigencia_cotizaciones,
    pr_08_contraste_referencias,
    pr_09_minimo_cotizaciones,
    pr_10_fuentes_sin_respuesta,
    pr_11_proceso_contra_mercado_publico,
)

pytestmark = pytest.mark.tier1


def item(
    numero: int,
    valores: tuple[Decimal, ...],
    cantidad: Decimal = Decimal(1),
    promedio_declarado: Decimal | None = None,
    descripcion: str = "Balón de voleibol tamaño oficial, 65 cm de circunferencia.",
    unidad: str = "UND",
) -> ItemPrecio:
    return ItemPrecio(
        numero=numero,
        descripcion=descripcion,
        unidad=unidad,
        cantidad=cantidad,
        cotizaciones=tuple(
            Cotizacion(f"Proveedor {indice + 1}", valor) for indice, valor in enumerate(valores)
        ),
        promedio_declarado=promedio_declarado,
        origen=Origen("mercado.pdf", 1),
    )


def contexto(expediente, **extra) -> ContextoAnalisis:
    return ContextoAnalisis(expediente=expediente, **extra)


# --------------------------------------------------------------------------------------
# Utilidades estadísticas
# --------------------------------------------------------------------------------------


def test_utilidades_estadisticas() -> None:
    assert mediana((Decimal("1"), Decimal("3"), Decimal("2"))) == Decimal("2")
    assert mediana((Decimal("1"), Decimal("3"))) == Decimal("2")
    assert mediana(()) is None
    assert promedio((Decimal("1"), Decimal("3"))) == Decimal("2")
    assert promedio(()) is None
    assert coeficiente_variacion((Decimal("10"),)) is None
    assert coeficiente_variacion((Decimal("0"), Decimal("0"))) is None
    assert coeficiente_variacion((Decimal("10"), Decimal("10"))) == Decimal("0")
    assert desviacion_relativa(Decimal("12"), Decimal("10")) == Decimal("0.2")
    assert desviacion_relativa(Decimal("12"), Decimal("0")) is None
    assert evidencia_de(None, "texto") == ()
    citas = evidencia_de(Origen("a.pdf", 2), "texto", "respaldo")
    assert citas[0].texto == "texto — respaldo"
    assert citas[0].origen.citar() == "a.pdf, página 2"
    assert Origen("a.pdf").citar() == "a.pdf"


# --------------------------------------------------------------------------------------
# PR-01
# --------------------------------------------------------------------------------------


def test_pr01_detecta_que_la_columna_es_el_total_de_la_fila(expediente_minimo) -> None:
    """Caso real: la suma de la columna iguala el presupuesto solo leída como total."""
    expediente_minimo.items = (
        item(1, (Decimal("896000"), Decimal("1036000")), Decimal(14), Decimal("966000")),
        item(2, (Decimal("782000"), Decimal("1104000")), Decimal(23), Decimal("11173050")),
    )
    expediente_minimo.presupuesto_oficial = Decimal("12139050")

    hallazgos = list(pr_01_lectura_del_precio(contexto(expediente_minimo)))

    assert len(hallazgos) == 1
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "valor total de la fila" in hallazgos[0].descripcion
    assert hallazgos[0].evidencias


def test_pr01_reconoce_la_columna_unitaria(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("100"),), Decimal(10), Decimal("100")),)
    expediente_minimo.presupuesto_oficial = Decimal("1000")

    hallazgos = list(pr_01_lectura_del_precio(contexto(expediente_minimo)))

    assert hallazgos[0].severidad is Severidad.INFORMATIVA


def test_pr01_cuando_ninguna_lectura_cuadra_es_grave(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("100"),), Decimal(10), Decimal("100")),)
    expediente_minimo.presupuesto_oficial = Decimal("7777")

    hallazgos = list(pr_01_lectura_del_precio(contexto(expediente_minimo)))

    assert hallazgos[0].severidad is Severidad.ALTA


def test_pr01_calla_sin_presupuesto_o_sin_cantidades(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("100"),), Decimal(10), Decimal("100")),)
    expediente_minimo.presupuesto_oficial = None
    assert list(pr_01_lectura_del_precio(contexto(expediente_minimo))) == []

    expediente_minimo.presupuesto_oficial = Decimal("100")
    expediente_minimo.items = (item(1, (Decimal("100"),), Decimal(1), Decimal("100")),)
    assert list(pr_01_lectura_del_precio(contexto(expediente_minimo))) == []

    expediente_minimo.items = ()
    assert list(pr_01_lectura_del_precio(contexto(expediente_minimo))) == []


def test_pr01_sin_origen_no_cita_evidencia(expediente_minimo) -> None:
    sin_origen = replace(item(1, (Decimal("100"),), Decimal(10), Decimal("100")), origen=None)
    expediente_minimo.items = (sin_origen,)
    expediente_minimo.presupuesto_oficial = Decimal("100")

    hallazgos = list(pr_01_lectura_del_precio(contexto(expediente_minimo)))

    assert hallazgos[0].evidencias == ()


def test_pr01_ignora_los_items_sin_valor(expediente_minimo) -> None:
    expediente_minimo.items = (
        ItemPrecio(numero=1, descripcion="Sin precio", cantidad=Decimal(5)),
        item(2, (Decimal("100"),), Decimal(10), Decimal("100")),
    )
    expediente_minimo.presupuesto_oficial = Decimal("100")

    hallazgos = list(pr_01_lectura_del_precio(contexto(expediente_minimo)))

    assert hallazgos[0].severidad is Severidad.MEDIA


# --------------------------------------------------------------------------------------
# PR-02 y PR-03
# --------------------------------------------------------------------------------------


def test_pr02_reporta_la_dispersion_alta(expediente_minimo) -> None:
    """Caso real: el ítem 25, cotizado en $25.000 y $75.000."""
    expediente_minimo.items = (item(25, (Decimal("25000"), Decimal("75000"))),)

    hallazgos = list(pr_02_dispersion(contexto(expediente_minimo)))

    assert len(hallazgos) == 1
    assert "50,00%" in hallazgos[0].descripcion


def test_pr02_calla_con_precios_parecidos(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("196000"), Decimal("205000"))),)
    assert list(pr_02_dispersion(contexto(expediente_minimo))) == []


def test_pr03_senala_sobrecosto_y_precio_muy_bajo(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, (Decimal("100"), Decimal("110"), Decimal("1000"))),
        item(2, (Decimal("100"), Decimal("110"), Decimal("10"))),
    )

    hallazgos = list(pr_03_cotizacion_atipica(contexto(expediente_minimo)))

    assert "posible sobrecosto" in hallazgos[0].descripcion
    assert "artificialmente bajo" in hallazgos[1].descripcion


def test_pr03_necesita_tres_cotizaciones(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("100"), Decimal("1000"))),)
    assert list(pr_03_cotizacion_atipica(contexto(expediente_minimo))) == []


def test_pr03_con_mediana_cero_no_divide(expediente_minimo) -> None:
    expediente_minimo.items = (
        ItemPrecio(
            numero=1,
            descripcion="Tres ceros",
            cotizaciones=tuple(Cotizacion(f"P{i}", Decimal("0")) for i in range(3)),
        ),
    )
    assert list(pr_03_cotizacion_atipica(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# PR-04
# --------------------------------------------------------------------------------------


def test_pr04_detecta_el_promedio_del_expediente_real(
    expediente_minimo, item_con_promedio_errado
) -> None:
    expediente_minimo.items = (item_con_promedio_errado,)

    hallazgos = list(pr_04_promedio_declarado(contexto(expediente_minimo)))

    assert len(hallazgos) == 1
    assert hallazgos[0].severidad is Severidad.ALTA
    assert "se tomó la cotización menor" in hallazgos[0].descripcion
    assert "$400.000" in hallazgos[0].descripcion


def test_pr04_detecta_el_uso_de_la_cotizacion_mayor(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, (Decimal("100"), Decimal("300")), promedio_declarado=Decimal("300")),
    )
    hallazgos = list(pr_04_promedio_declarado(contexto(expediente_minimo)))
    assert "se tomó la cotización mayor" in hallazgos[0].descripcion


def test_pr04_detecta_un_valor_sin_relacion(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, (Decimal("100"), Decimal("300")), promedio_declarado=Decimal("777")),
    )
    hallazgos = list(pr_04_promedio_declarado(contexto(expediente_minimo)))
    assert "no corresponde a ninguna" in hallazgos[0].descripcion


def test_pr04_acepta_el_promedio_correcto(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, (Decimal("600000"), Decimal("831200")), promedio_declarado=Decimal("715600")),
    )
    assert list(pr_04_promedio_declarado(contexto(expediente_minimo))) == []


def test_pr04_necesita_promedio_declarado_y_dos_cotizaciones(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, (Decimal("100"), Decimal("300"))),
        item(2, (Decimal("100"),), promedio_declarado=Decimal("100")),
    )
    assert list(pr_04_promedio_declarado(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# PR-05 y PR-06
# --------------------------------------------------------------------------------------


def test_pr05_reporta_adjudicacion_por_encima_del_estudio(expediente_minimo) -> None:
    base = item(1, (Decimal("100"), Decimal("200")), promedio_declarado=Decimal("150"))
    expediente_minimo.items = (
        replace(base, valor_adjudicado=Decimal("300")),
        replace(item(2, (Decimal("100"),), promedio_declarado=Decimal("100")), valor_adjudicado=Decimal("105")),
        replace(item(3, (Decimal("100"),), promedio_declarado=Decimal("100")), valor_adjudicado=Decimal("90")),
        item(4, (Decimal("100"),)),
    )

    hallazgos = list(pr_05_adjudicado_sobre_promedio(contexto(expediente_minimo)))

    assert [h.severidad for h in hallazgos] == [Severidad.MEDIA, Severidad.INFORMATIVA]


def test_pr05_ignora_referencias_en_cero(expediente_minimo) -> None:
    expediente_minimo.items = (
        replace(
            ItemPrecio(numero=1, descripcion="Cero", promedio_declarado=Decimal("0")),
            valor_adjudicado=Decimal("10"),
        ),
    )
    assert list(pr_05_adjudicado_sobre_promedio(contexto(expediente_minimo))) == []


def test_pr06_informa_el_ahorro_del_expediente_real(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("12139050"),), promedio_declarado=Decimal("12139050")),)

    hallazgos = list(pr_06_suma_contra_presupuesto(contexto(expediente_minimo)))

    assert len(hallazgos) == 1
    assert hallazgos[0].severidad is Severidad.INFORMATIVA
    assert "$1.820.857" in hallazgos[0].descripcion


def test_pr06_reporta_suma_que_no_cuadra(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("500"),), promedio_declarado=Decimal("500")),)

    hallazgos = list(pr_06_suma_contra_presupuesto(contexto(expediente_minimo)))

    assert hallazgos[0].severidad is Severidad.ALTA
    assert "no reproduce el presupuesto" in hallazgos[0].descripcion


def test_pr06_reporta_adjudicacion_sobre_el_presupuesto(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("12139050"),), promedio_declarado=Decimal("12139050")),)
    expediente_minimo.valor_adjudicado = Decimal("13000000")

    hallazgos = list(pr_06_suma_contra_presupuesto(contexto(expediente_minimo)))

    assert any("supera el presupuesto oficial" in h.descripcion for h in hallazgos)


def test_pr06_sin_items_no_dice_nada(expediente_minimo) -> None:
    expediente_minimo.items = ()
    assert list(pr_06_suma_contra_presupuesto(contexto(expediente_minimo))) == []


def test_pr06_sin_presupuesto_solo_mira_lo_que_puede(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("500"),), promedio_declarado=Decimal("500")),)
    expediente_minimo.presupuesto_oficial = None
    assert list(pr_06_suma_contra_presupuesto(contexto(expediente_minimo))) == []


# --------------------------------------------------------------------------------------
# PR-07
# --------------------------------------------------------------------------------------


def test_pr07_indexa_una_cotizacion_vieja(expediente_minimo) -> None:
    viejo = ItemPrecio(
        numero=1,
        descripcion="Balón",
        cotizaciones=(Cotizacion("GyG", Decimal("1000000"), fecha=date(2026, 1, 10)),),
        origen=Origen("cotizacion.pdf", 1),
    )
    expediente_minimo.items = (viejo,)

    hallazgos = list(
        pr_07_vigencia_cotizaciones(
            contexto(
                expediente_minimo,
                fecha_analisis=date(2026, 11, 25),
                ipc={"2026-01": Decimal("100"), "2026-11": Decimal("106")},
            )
        )
    )

    assert hallazgos[0].certeza is Certeza.VERIFICADO
    assert "$1.060.000" in hallazgos[0].descripcion


def test_pr07_sin_serie_de_ipc_no_inventa_el_valor(expediente_minimo) -> None:
    expediente_minimo.items = (
        ItemPrecio(
            numero=1,
            descripcion="Balón",
            cotizaciones=(Cotizacion("GyG", Decimal("1000000"), fecha=date(2026, 1, 10)),),
        ),
    )

    hallazgos = list(
        pr_07_vigencia_cotizaciones(
            contexto(expediente_minimo, fecha_analisis=date(2026, 11, 25))
        )
    )

    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "No hay serie de IPC" in hallazgos[0].descripcion


def test_pr07_reporta_las_cotizaciones_sin_fecha(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("100"),)),)

    hallazgos = list(
        pr_07_vigencia_cotizaciones(
            contexto(expediente_minimo, fecha_analisis=date(2026, 11, 25))
        )
    )

    assert len(hallazgos) == 1
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "no se pudo establecer la fecha" in hallazgos[0].descripcion.lower()


def test_pr07_calla_con_cotizaciones_recientes(expediente_minimo) -> None:
    expediente_minimo.items = (
        ItemPrecio(
            numero=1,
            descripcion="Balón",
            cotizaciones=(Cotizacion("GyG", Decimal("100"), fecha=date(2026, 11, 1)),),
        ),
    )
    assert (
        list(
            pr_07_vigencia_cotizaciones(
                contexto(expediente_minimo, fecha_analisis=date(2026, 11, 25))
            )
        )
        == []
    )


def test_pr07_usa_fecha_de_suscripcion_en_contratos_ya_firmados(expediente_minimo) -> None:
    expediente_minimo.fecha_suscripcion = date(2026, 3, 15)
    expediente_minimo.items = (
        ItemPrecio(
            numero=1,
            descripcion="Servicio de mantenimiento",
            cotizaciones=(Cotizacion("Proveedor A", Decimal("100"), fecha=date(2026, 2, 1)),),
        ),
    )
    # Aunque hoy sea noviembre (9 meses después), al firmar el contrato tenía solo 1 mes.
    assert (
        list(
            pr_07_vigencia_cotizaciones(
                contexto(expediente_minimo, fecha_analisis=date(2026, 11, 25))
            )
        )
        == []
    )


# --------------------------------------------------------------------------------------
# PR-08 a PR-11
# --------------------------------------------------------------------------------------


def referencia(valor: str) -> PrecioReferencia:
    return PrecioReferencia(fuente="Catálogo", descripcion="Balón", valor=Decimal(valor))


def test_pr08_contrasta_con_las_referencias_externas(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, (Decimal("500000"),), promedio_declarado=Decimal("500000")),
        item(2, (Decimal("100000"),), promedio_declarado=Decimal("100000")),
    )
    referencias = {
        1: (referencia("200000"), referencia("210000")),
        2: (referencia("500000"), referencia("520000")),
    }

    hallazgos = list(
        pr_08_contraste_referencias(contexto(expediente_minimo, referencias=referencias))
    )

    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "por encima" in hallazgos[0].descripcion
    assert hallazgos[1].severidad is Severidad.INFORMATIVA
    assert "por debajo" in hallazgos[1].descripcion


def test_pr08_calla_sin_referencias_o_con_precios_parecidos(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("200000"),), promedio_declarado=Decimal("200000")),)
    assert list(pr_08_contraste_referencias(contexto(expediente_minimo))) == []

    referencias = {1: (referencia("205000"),)}
    assert (
        list(pr_08_contraste_referencias(contexto(expediente_minimo, referencias=referencias)))
        == []
    )

    assert (
        list(
            pr_08_contraste_referencias(
                contexto(expediente_minimo, referencias={1: (referencia("0"),)})
            )
        )
        == []
    )


def test_pr08_ignora_items_sin_valor(expediente_minimo) -> None:
    expediente_minimo.items = (ItemPrecio(numero=1, descripcion="Sin precio"),)
    referencias = {1: (referencia("200000"),)}
    assert (
        list(pr_08_contraste_referencias(contexto(expediente_minimo, referencias=referencias)))
        == []
    )


def test_pr09_cuenta_las_cotizaciones_por_item(expediente_minimo) -> None:
    expediente_minimo.items = (
        item(1, (Decimal("100"), Decimal("110"))),
        ItemPrecio(numero=2, descripcion="Sin cotizar"),
    )

    hallazgos = list(pr_09_minimo_cotizaciones(contexto(expediente_minimo)))

    assert hallazgos[0].severidad is Severidad.MEDIA
    assert "menos de 3 cotizaciones" in hallazgos[0].descripcion
    assert hallazgos[1].severidad is Severidad.ALTA
    assert "no tienen ninguna cotización" in hallazgos[1].descripcion


def test_pr09_calla_con_tres_cotizaciones(expediente_minimo) -> None:
    expediente_minimo.items = (item(1, (Decimal("100"), Decimal("110"), Decimal("120"))),)
    assert list(pr_09_minimo_cotizaciones(contexto(expediente_minimo))) == []


def test_pr10_deja_constancia_de_las_fuentes_caidas(expediente_minimo) -> None:
    sin_respuesta = ("Tienda Virtual: tiempo de espera agotado",)

    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(expediente_minimo, fuentes_sin_respuesta=sin_respuesta)
        )
    )

    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert list(pr_10_fuentes_sin_respuesta(contexto(expediente_minimo))) == []


def _consulta_externa(estado: EstadoConsulta, **cambios) -> ConsultaExterna:
    datos = {
        "fuente": "SECOP II (datos abiertos)",
        "dataset": "jbjy-vk9h",
        "estado": estado,
        "momento": datetime(2026, 11, 30, 14, 12),
    }
    datos.update(cambios)
    return ConsultaExterna(**datos)


def test_pr10_toma_las_fuentes_caidas_tambien_del_registro(expediente_minimo) -> None:
    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(
                expediente_minimo,
                consultas_externas=(
                    _consulta_externa(
                        EstadoConsulta.SIN_RESPUESTA, codigo_http=429, filas=0
                    ),
                ),
            )
        )
    )

    assert len(hallazgos) == 1
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "HTTP 429" in hallazgos[0].descripcion


def test_pr10_nunca_lleva_el_texto_crudo_del_error_al_documento(expediente_minimo) -> None:
    consulta = _consulta_externa(
        EstadoConsulta.SIN_RESPUESTA,
        codigo_http=503,
        detalle="httpx.ConnectError: [Errno 11001] getaddrinfo failed",
    )

    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(expediente_minimo, consultas_externas=(consulta,))
        )
    )

    assert "httpx" not in hallazgos[0].descripcion
    assert "Errno" not in hallazgos[0].descripcion


def test_pr10_constata_una_respuesta_vacia_sin_afirmar_que_no_existe(
    expediente_minimo,
) -> None:
    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(
                expediente_minimo,
                consultas_externas=(_consulta_externa(EstadoConsulta.SIN_COINCIDENCIA),),
            )
        )
    )

    assert len(hallazgos) == 1
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "no prueba" in hallazgos[0].descripcion
    assert "sin registro" in hallazgos[0].descripcion


def test_pr10_avisa_del_conjunto_rezagado_con_su_corte_y_sus_dias(
    expediente_minimo,
) -> None:
    consulta = _consulta_externa(
        EstadoConsulta.REZAGADO,
        dataset="gjp9-cutm",
        verdad_del_conjunto=datetime(2026, 10, 27, 9, 13),
        filas=3,
    )

    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(
                expediente_minimo,
                consultas_externas=(consulta,),
                fecha_analisis=date(2026, 11, 30),
            )
        )
    )

    assert len(hallazgos) == 1
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert "gjp9-cutm" in hallazgos[0].descripcion
    assert "34 días" in hallazgos[0].descripcion


def test_pr10_informa_el_rezago_sin_inventar_dias_cuando_falta_el_corte(
    expediente_minimo,
) -> None:
    """Un análisis guardado puede traer un rezago sin fecha de corte; no se inventa el dato."""
    consulta = _consulta_externa(EstadoConsulta.REZAGADO, verdad_del_conjunto=None)

    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(expediente_minimo, consultas_externas=(consulta,))
        )
    )

    assert len(hallazgos) == 1
    assert "días de rezago" not in hallazgos[0].descripcion
    assert "jbjy-vk9h" in hallazgos[0].descripcion


def test_pr10_calla_cuando_todas_las_fuentes_confirmaron(expediente_minimo) -> None:
    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(
                expediente_minimo,
                consultas_externas=(
                    _consulta_externa(EstadoConsulta.CONFIRMADO, filas=1),
                    _consulta_externa(EstadoConsulta.NO_CONSULTADO, dataset="ibyt-yi2f"),
                ),
            )
        )
    )

    assert hallazgos == []


def test_pr10_separa_los_tres_motivos_en_hallazgos_distintos(expediente_minimo) -> None:
    hallazgos = list(
        pr_10_fuentes_sin_respuesta(
            contexto(
                expediente_minimo,
                consultas_externas=(
                    _consulta_externa(EstadoConsulta.SIN_RESPUESTA, codigo_http=500),
                    _consulta_externa(
                        EstadoConsulta.SIN_COINCIDENCIA, dataset="ibyt-yi2f"
                    ),
                    _consulta_externa(
                        EstadoConsulta.REZAGADO,
                        dataset="gjp9-cutm",
                        verdad_del_conjunto=datetime(2026, 10, 27, 9, 13),
                    ),
                ),
                fecha_analisis=date(2026, 11, 30),
            )
        )
    )

    assert len(hallazgos) == 3
    assert all(h.certeza is Certeza.SIN_VERIFICAR for h in hallazgos)
    assert all(h.severidad is Severidad.INFORMATIVA for h in hallazgos)


def test_pr11_compara_el_proceso_con_el_mercado_publico(expediente_minimo) -> None:
    referencias = {REFERENCIA_PROCESO: (referencia("4000000"), referencia("5000000"))}

    hallazgos = list(
        pr_11_proceso_contra_mercado_publico(
            contexto(expediente_minimo, referencias=referencias)
        )
    )

    assert hallazgos[0].severidad is Severidad.INFORMATIVA
    assert "no prueba sobrecosto por sí sola" in hallazgos[0].descripcion


def test_pr11_calla_sin_referencias_o_sin_presupuesto(expediente_minimo) -> None:
    assert list(pr_11_proceso_contra_mercado_publico(contexto(expediente_minimo))) == []

    expediente_minimo.presupuesto_oficial = None
    referencias = {REFERENCIA_PROCESO: (referencia("4000000"),)}
    assert (
        list(
            pr_11_proceso_contra_mercado_publico(
                contexto(expediente_minimo, referencias=referencias)
            )
        )
        == []
    )


def test_pr11_calla_con_mediana_en_cero(expediente_minimo) -> None:
    referencias = {REFERENCIA_PROCESO: (referencia("0"),)}
    assert (
        list(
            pr_11_proceso_contra_mercado_publico(
                contexto(expediente_minimo, referencias=referencias)
            )
        )
        == []
    )


def test_pr11_calla_cuando_el_presupuesto_esta_en_rango(expediente_minimo) -> None:
    referencias = {REFERENCIA_PROCESO: (referencia("12000000"),)}
    assert (
        list(
            pr_11_proceso_contra_mercado_publico(
                contexto(expediente_minimo, referencias=referencias)
            )
        )
        == []
    )


def test_umbrales_predeterminados_son_los_documentados() -> None:
    umbrales = Umbrales()
    assert umbrales.dispersion_maxima == Decimal("0.30")
    assert umbrales.minimo_cotizaciones == 3
    assert umbrales.tope_adiciones_porcentaje == Decimal("50")


def test_pr07_agrupa_el_mismo_proveedor_sin_fecha_una_sola_vez(expediente_minimo) -> None:
    sin_fecha = (Cotizacion("GyG", Decimal("100")),)
    expediente_minimo.items = (
        ItemPrecio(numero=1, descripcion="Balón", cotizaciones=sin_fecha),
        ItemPrecio(numero=2, descripcion="Malla", cotizaciones=sin_fecha),
    )

    hallazgos = list(
        pr_07_vigencia_cotizaciones(
            contexto(expediente_minimo, fecha_analisis=date(2026, 11, 25))
        )
    )

    assert len(hallazgos) == 1
    assert hallazgos[0].descripcion.count("GyG") == 1
