"""Tier 1 — Proyección de lectura del acta de entrega.

Las cifras del acta Word y las del reporte imprimible salían de dos cálculos distintos y ya
se habían contradicho. Estas pruebas blindan la única versión que queda: qué elementos entran
en cada alcance, cuánto falta por recibir, de qué jornada salió cada soporte y cuál firma
respalda el consolidado.
"""

from __future__ import annotations

import inspect
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.dominio import entrega_acta
from app.dominio.entrega_acta import RecibidaInexistente, proyectar_acta
from app.dominio.modelos import (
    AporteAdicion,
    ElementoEntrega,
    EstadoElementoEntrega,
    EstadoRecibidaEntrega,
    EvidenciaEntrega,
    PartidaRecibida,
    RecibidaEntrega,
    VerificacionEntrega,
)

pytestmark = pytest.mark.tier1

AHORA = datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc)


def _evidencia(identificador: str, *, recibida_id: str = "", nota: str = "") -> EvidenciaEntrega:
    return EvidenciaEntrega(
        identificador=identificador,
        archivo=f"{identificador}.jpg",
        nombre_original=f"{identificador}.jpg",
        tipo_mime="image/jpeg",
        sha256="a" * 64,
        subido_en=AHORA,
        subido_por="Ana Supervisora",
        recibida_id=recibida_id,
        nota=nota,
    )


def _elemento(
    identificador: str,
    numero: int,
    *,
    contratada: str = "10",
    recibida: str | None = None,
    estado: EstadoElementoEntrega = EstadoElementoEntrega.PENDIENTE,
    observacion: str = "",
    evidencias: tuple[EvidenciaEntrega, ...] = (),
    base: str = "10",
    adicionada: str = "0",
    origen_item: str = "contrato",
    verificado_por: str = "",
    via_publica: bool = False,
) -> ElementoEntrega:
    return ElementoEntrega(
        identificador=identificador,
        numero=numero,
        descripcion=f"Elemento {numero}",
        unidad="UND",
        cantidad_contratada=Decimal(contratada),
        cantidad_recibida=Decimal(recibida) if recibida is not None else None,
        estado=estado,
        observacion=observacion,
        origen_item=origen_item,
        verificado_por=verificado_por,
        verificado_en=AHORA if verificado_por else None,
        via_publica=via_publica,
        evidencias=evidencias,
        cantidad_base=Decimal(base),
        cantidad_adicionada=Decimal(adicionada),
        aportes=(
            (AporteAdicion(secuencia=1, etiqueta="Adición 1", cantidad=Decimal(adicionada)),)
            if Decimal(adicionada) > Decimal(0)
            else ()
        ),
    )


def _recibida(
    identificador: str,
    numero: int,
    *,
    estado: EstadoRecibidaEntrega = EstadoRecibidaEntrega.FINALIZADA,
    partidas: tuple[PartidaRecibida, ...] = (),
    firma_recibe: str = "",
    firma_entrega: str = "",
    anulada_por: str = "",
    motivo: str = "",
) -> RecibidaEntrega:
    return RecibidaEntrega(
        identificador=identificador,
        numero=numero,
        estado=estado,
        iniciada_en=AHORA,
        finalizada_en=AHORA if estado is EstadoRecibidaEntrega.FINALIZADA else None,
        recibido_por="Beto Almacenista",
        entregado_por="Contratista S.A.S.",
        numero_remision=f"REM-{numero}",
        partidas=partidas,
        firma_recibe_archivo=firma_recibe,
        firma_entrega_archivo=firma_entrega,
        anulada_en=AHORA if anulada_por else None,
        anulada_por=anulada_por,
        motivo_anulacion=motivo,
    )


def test_el_pendiente_nunca_baja_de_cero_aunque_se_reciba_de_mas() -> None:
    """Recibir de más es un hallazgo de la observación, no una deuda en contra."""
    verificacion = VerificacionEntrega(
        elementos=(_elemento("e1", 1, contratada="2", recibida="3"),)
    )
    proyeccion = proyectar_acta(verificacion)
    assert proyeccion.lineas[0].pendiente == Decimal(0)
    assert proyeccion.lineas[0].acumulado == Decimal(3)


def test_el_alcance_por_recibida_deja_fuera_los_elementos_que_no_se_tocaron_en_ella() -> None:
    """El acta de una jornada no puede listar lo que se recibió en otra."""
    verificacion = VerificacionEntrega(
        elementos=(_elemento("e1", 1, recibida="4"), _elemento("e2", 2)),
        recibidas=(
            _recibida(
                "r1", 1, partidas=(PartidaRecibida(elemento_id="e1", cantidad=Decimal(4)),)
            ),
        ),
    )
    proyeccion = proyectar_acta(verificacion, recibida_id="r1")
    assert [linea.identificador for linea in proyeccion.lineas] == ["e1"]
    assert proyeccion.lineas[0].en_esta_recibida == Decimal(4)


def test_el_alcance_por_recibida_conserva_el_elemento_que_solo_aporto_fotos() -> None:
    """Se fotografía un elemento sin anotar cantidad: la prueba existe y debe salir."""
    verificacion = VerificacionEntrega(
        elementos=(_elemento("e1", 1, evidencias=(_evidencia("ev1", recibida_id="r1"),)),),
        recibidas=(_recibida("r1", 1),),
    )
    proyeccion = proyectar_acta(verificacion, recibida_id="r1")
    assert [linea.identificador for linea in proyeccion.lineas] == ["e1"]
    # Sin partida, la jornada no acredita cantidad alguna de ese elemento.
    assert proyeccion.lineas[0].en_esta_recibida == Decimal(0)
    assert proyeccion.total_soportes_alcance == 1


def test_en_el_acumulado_la_cantidad_de_la_jornada_queda_sin_definir() -> None:
    """«No aplica» no es «cero»: el consolidado no habla de una jornada en particular."""
    verificacion = VerificacionEntrega(elementos=(_elemento("e1", 1, recibida="4"),))
    assert proyectar_acta(verificacion).lineas[0].en_esta_recibida is None


def test_una_recibida_anulada_no_entra_al_selector_pero_si_al_historial() -> None:
    """El acta no se emite sobre una jornada anulada, pero su rastro no se borra."""
    verificacion = VerificacionEntrega(
        recibidas=(
            _recibida(
                "r1",
                1,
                estado=EstadoRecibidaEntrega.ANULADA,
                anulada_por="Ana Supervisora",
                motivo="Ingreso duplicado",
            ),
            _recibida("r2", 2),
        )
    )
    proyeccion = proyectar_acta(verificacion)
    assert [rec.disponible for rec in proyeccion.recibidas] == [False, True]
    assert len(proyeccion.recibidas) == 2


def test_la_proyeccion_dice_quien_anulo_la_recibida_cuando_y_por_que() -> None:
    """Un auditor pregunta por el motivo, y el historial lo tenía guardado sin mostrarlo."""
    verificacion = VerificacionEntrega(
        recibidas=(
            _recibida(
                "r1",
                1,
                estado=EstadoRecibidaEntrega.ANULADA,
                anulada_por="Ana Supervisora",
                motivo="Ingreso duplicado",
            ),
        )
    )
    anulacion = proyectar_acta(verificacion).recibidas[0].anulacion
    assert anulacion is not None
    assert anulacion.motivo == "Ingreso duplicado"
    assert anulacion.anulada_por == "Ana Supervisora"
    assert anulacion.anulada_en == AHORA


def test_una_recibida_vigente_no_trae_anulacion() -> None:
    """La ausencia de anulación se afirma como ``None``, no como campos vacíos."""
    verificacion = VerificacionEntrega(recibidas=(_recibida("r1", 1),))
    assert proyectar_acta(verificacion).recibidas[0].anulacion is None


def test_la_recibida_en_curso_se_fecha_por_su_apertura() -> None:
    """Mientras no se cierra la jornada, la fecha de apertura es lo único que hay."""
    verificacion = VerificacionEntrega(
        recibidas=(_recibida("r1", 1, estado=EstadoRecibidaEntrega.EN_CURSO),)
    )
    assert proyectar_acta(verificacion).recibidas[0].fecha == AHORA


def test_la_firma_del_consolidado_se_marca_como_ajena_al_alcance() -> None:
    """La firma de una jornada no avala el total, y el acta debe decirlo con palabras."""
    verificacion = VerificacionEntrega(
        recibidas=(
            _recibida("r1", 1, firma_recibe="f1.png"),
            _recibida("r2", 2, firma_recibe="f2.png"),
        )
    )
    proyeccion = proyectar_acta(verificacion)
    assert proyeccion.firma_es_del_alcance is False
    assert proyeccion.firma_referencia is not None
    assert proyeccion.firma_referencia.numero == 2


def test_la_firma_de_una_recibida_concreta_si_pertenece_a_su_alcance() -> None:
    """El acta de una jornada sí está firmada por quienes estuvieron en ella."""
    verificacion = VerificacionEntrega(
        recibidas=(_recibida("r1", 1, firma_entrega="f1.png"),)
    )
    proyeccion = proyectar_acta(verificacion, recibida_id="r1")
    assert proyeccion.firma_es_del_alcance is True
    assert proyeccion.firma_referencia is not None
    assert proyeccion.firma_referencia.identificador == "r1"


def test_sin_ninguna_firma_el_consolidado_no_tiene_nada_que_advertir() -> None:
    """No hay aviso que dar cuando no existe firma que atribuir a una jornada."""
    verificacion = VerificacionEntrega(recibidas=(_recibida("r1", 1),))
    proyeccion = proyectar_acta(verificacion)
    assert proyeccion.firma_referencia is None
    assert proyeccion.firma_es_del_alcance is True


def test_la_firma_de_una_recibida_anulada_no_respalda_el_consolidado() -> None:
    """Una jornada anulada no acredita nada, aunque alguien la hubiera firmado."""
    verificacion = VerificacionEntrega(
        recibidas=(
            _recibida(
                "r1",
                1,
                estado=EstadoRecibidaEntrega.ANULADA,
                firma_recibe="f1.png",
                anulada_por="Ana Supervisora",
                motivo="Firmada por error",
            ),
        )
    )
    assert proyectar_acta(verificacion).firma_referencia is None


def test_cada_soporte_del_acumulado_recuerda_de_cual_recibida_salio() -> None:
    """En el consolidado se mezclaban las fotos de todas las jornadas sin distinguirlas."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento(
                "e1",
                1,
                evidencias=(
                    _evidencia("ev1", recibida_id="r2"),
                    _evidencia("ev2"),
                ),
            ),
        ),
        recibidas=(_recibida("r1", 1), _recibida("r2", 2)),
    )
    soportes = proyectar_acta(verificacion).lineas[0].soportes
    assert soportes[0].numero_recibida == 2
    assert soportes[0].etiqueta_recibida == "Recibida #2"
    assert soportes[1].numero_recibida == 0
    assert soportes[1].etiqueta_recibida == "Sin recibida asociada"


def test_el_conteo_de_soportes_de_la_jornada_viaja_en_su_resumen() -> None:
    """El historial cuenta las fotos por jornada y antes lo calculaba cada consumidor."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento(
                "e1",
                1,
                evidencias=(_evidencia("ev1", recibida_id="r1"), _evidencia("ev2", recibida_id="r1")),
            ),
        ),
        recibidas=(_recibida("r1", 1),),
    )
    assert proyectar_acta(verificacion).recibidas[0].total_soportes == 2


def test_el_cierre_de_la_recepcion_viaja_en_la_proyeccion() -> None:
    """Un contrato con la recepción cerrada no puede verse igual que uno abierto."""
    verificacion = VerificacionEntrega(
        cerrada=True, cerrada_en=AHORA, cerrada_por="Ana Supervisora"
    )
    cierre = proyectar_acta(verificacion).cierre
    assert cierre.cerrada is True
    assert cierre.cerrada_en == AHORA
    assert cierre.cerrada_por == "Ana Supervisora"


def test_la_observacion_de_la_partida_manda_sobre_la_del_elemento() -> None:
    """Lo que se anotó en la jornada es más preciso que la nota general del elemento."""
    verificacion = VerificacionEntrega(
        elementos=(_elemento("e1", 1, observacion="Nota general"),),
        recibidas=(
            _recibida(
                "r1",
                1,
                partidas=(
                    PartidaRecibida(
                        elemento_id="e1", cantidad=Decimal(2), observacion="Llegó rayado"
                    ),
                ),
            ),
        ),
    )
    assert proyectar_acta(verificacion, recibida_id="r1").lineas[0].observacion == "Llegó rayado"


def test_sin_nota_en_la_partida_se_conserva_la_del_elemento() -> None:
    """Si la jornada no anotó nada, la nota del elemento sigue siendo la que aplica."""
    verificacion = VerificacionEntrega(
        elementos=(_elemento("e1", 1, observacion="Nota general"),),
        recibidas=(
            _recibida(
                "r1", 1, partidas=(PartidaRecibida(elemento_id="e1", cantidad=Decimal(2)),)
            ),
        ),
    )
    assert proyectar_acta(verificacion, recibida_id="r1").lineas[0].observacion == "Nota general"


def test_el_desglose_de_la_adicion_llega_a_la_linea_del_acta() -> None:
    """El acta Word no mostraba qué parte del total entró por una adición."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento("e1", 1, contratada="12", base="10", adicionada="2"),
            _elemento("e2", 2, contratada="5", base="0", adicionada="5", origen_item="adicion"),
        )
    )
    primera, segunda = proyectar_acta(verificacion).lineas
    assert (primera.base, primera.adicionado, primera.tiene_adicion) == (
        Decimal(10),
        Decimal(2),
        True,
    )
    assert primera.solo_adicion is False
    assert segunda.solo_adicion is True
    assert primera.aportes[0].etiqueta == "Adición 1"


def test_el_elemento_sin_unidad_se_acredita_en_unidades() -> None:
    """Una celda de unidad vacía en el acta impresa no dice nada."""
    verificacion = VerificacionEntrega(
        elementos=(
            ElementoEntrega(
                identificador="e1",
                numero=1,
                descripcion="Elemento sin unidad",
                cantidad_contratada=Decimal(1),
            ),
        )
    )
    assert proyectar_acta(verificacion).lineas[0].unidad == "UND"


def test_la_trazabilidad_de_quien_verifico_y_por_donde_llega_a_la_linea() -> None:
    """El reporte perdía el canal del registro, que el acta Word sí escribía."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento("e1", 1, verificado_por="Carla Ciudadana", via_publica=True),
        )
    )
    linea = proyectar_acta(verificacion).lineas[0]
    assert linea.verificado_por == "Carla Ciudadana"
    assert linea.verificado_en == AHORA
    assert linea.via_publica is True


def test_el_alcance_en_blanco_se_entiende_como_el_consolidado() -> None:
    """Las rutas pasan una cadena vacía cuando no se pidió ninguna jornada."""
    verificacion = VerificacionEntrega(
        elementos=(_elemento("e1", 1),), recibidas=(_recibida("r1", 1),)
    )
    assert proyectar_acta(verificacion, recibida_id="   ").recibida_alcance is None


def test_proyectar_un_alcance_inexistente_se_rechaza_como_recibida_inexistente() -> None:
    """Un identificador inventado en la dirección tiene que seguir respondiendo 404."""
    verificacion = VerificacionEntrega(recibidas=(_recibida("r1", 1),))
    with pytest.raises(RecibidaInexistente) as fallo:
        proyectar_acta(verificacion, recibida_id="inventado")
    assert isinstance(fallo.value, KeyError)


def test_el_resumen_del_contrato_viaja_sin_recalcularse() -> None:
    """El acta y el reporte citan el mismo resumen que la pantalla de entrega."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento("e1", 1, recibida="10", estado=EstadoElementoEntrega.RECIBIDO),
            _elemento("e2", 2),
        )
    )
    resumen = proyectar_acta(verificacion).resumen
    assert resumen["total"] == 2
    assert resumen["recibidos"] == 1
    assert resumen["pendientes"] == 1


def test_la_proyeccion_del_acta_no_consulta_el_reloj_del_sistema() -> None:
    """El dominio recibe el instante desde las rutas; si lo tomara, el acta no sería fiel."""
    fuente = inspect.getsource(entrega_acta)
    for prohibido in ("datetime.now", "date.today", "time.time", "utcnow"):
        assert prohibido not in fuente, prohibido


def test_por_defecto_la_proyeccion_agrupa_en_por_entregar_parciales_y_entregados() -> None:
    """El orden operativo muestra primero lo que falta, luego lo parcial y al final lo recibido."""
    from app.dominio.entrega_acta import GrupoActa

    verificacion = VerificacionEntrega(
        elementos=(
            _elemento("e1", 1, recibida="10", estado=EstadoElementoEntrega.RECIBIDO),
            _elemento("e2", 2, recibida="4", estado=EstadoElementoEntrega.PARCIAL),
            _elemento("e3", 3, estado=EstadoElementoEntrega.PENDIENTE),
        )
    )
    proyeccion = proyectar_acta(verificacion)
    assert proyeccion.grupo is GrupoActa.AGRUPADO
    assert [g.clave for g in proyeccion.grupos] == ["por_entregar", "parciales", "entregados"]
    assert [g.lineas[0].identificador for g in proyeccion.grupos] == ["e3", "e2", "e1"]
    assert proyeccion.mostrar_firmas is True


def test_el_filtro_por_entregar_incluye_pendientes_y_parciales_y_oculta_firmas() -> None:
    """«Por entregar» es una lista de saldo pendiente, no un acta firmable."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento("e1", 1, recibida="10", estado=EstadoElementoEntrega.RECIBIDO),
            _elemento("e2", 2, recibida="4", estado=EstadoElementoEntrega.PARCIAL),
            _elemento("e3", 3, estado=EstadoElementoEntrega.PENDIENTE),
        )
    )
    proyeccion = proyectar_acta(verificacion, grupo="por_entregar")
    assert [linea.identificador for linea in proyeccion.lineas] == ["e2", "e3"]
    assert len(proyeccion.grupos) == 1
    assert proyeccion.grupos[0].clave == "por_entregar"
    assert proyeccion.mostrar_firmas is False


def test_el_filtro_entregados_incluye_solo_completos_y_conserva_firmas() -> None:
    """Solo los recibidos completos integran el reporte de entregados."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento("e1", 1, recibida="10", estado=EstadoElementoEntrega.RECIBIDO),
            _elemento("e2", 2, recibida="4", estado=EstadoElementoEntrega.PARCIAL),
            _elemento("e3", 3, estado=EstadoElementoEntrega.PENDIENTE),
        )
    )
    proyeccion = proyectar_acta(verificacion, grupo="entregados")
    assert [linea.identificador for linea in proyeccion.lineas] == ["e1"]
    assert len(proyeccion.grupos) == 1
    assert proyeccion.grupos[0].clave == "entregados"
    assert proyeccion.mostrar_firmas is True


def test_el_modo_todos_conserva_la_lista_corrida_por_numero() -> None:
    """La opción «todos» devuelve una sola sección corrida, como el informe anterior."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento("e1", 1, recibida="10", estado=EstadoElementoEntrega.RECIBIDO),
            _elemento("e2", 2, estado=EstadoElementoEntrega.PENDIENTE),
        )
    )
    proyeccion = proyectar_acta(verificacion, grupo="todos")
    assert len(proyeccion.grupos) == 1
    assert proyeccion.grupos[0].clave == "todos"
    assert [linea.identificador for linea in proyeccion.grupos[0].lineas] == ["e1", "e2"]
    assert proyeccion.mostrar_firmas is True


def test_un_grupo_vacio_no_genera_secciones_vacias() -> None:
    """Cuando no hay elementos en un estado, no aparece una tabla vacía."""
    verificacion = VerificacionEntrega(
        elementos=(_elemento("e1", 1, recibida="10", estado=EstadoElementoEntrega.RECIBIDO),)
    )
    assert [g.clave for g in proyectar_acta(verificacion).grupos] == ["entregados"]
    assert proyectar_acta(verificacion, grupo="por_entregar").grupos == ()
    assert proyectar_acta(verificacion, grupo="por_entregar").lineas == ()


def test_normalizar_grupo_acta_cae_en_agrupado_para_valores_desconocidos() -> None:
    """Un parámetro desconocido no rompe la ruta del reporte."""
    from app.dominio.entrega_acta import GrupoActa, normalizar_grupo_acta

    assert normalizar_grupo_acta("") is GrupoActa.AGRUPADO
    assert normalizar_grupo_acta(None) is GrupoActa.AGRUPADO
    assert normalizar_grupo_acta("desconocido") is GrupoActa.AGRUPADO
    assert normalizar_grupo_acta("POR_ENTREGAR") is GrupoActa.POR_ENTREGAR
    assert normalizar_grupo_acta("entregados") is GrupoActa.ENTREGADOS
    assert normalizar_grupo_acta("todos") is GrupoActa.TODOS


def test_cada_soporte_recibe_un_codigo_corto_estable_y_el_conteo_respeta_el_grupo() -> None:
    """La miniatura en la fila enlaza al anexo con su código E{n}-{i}."""
    verificacion = VerificacionEntrega(
        elementos=(
            _elemento(
                "e1",
                1,
                recibida="10",
                estado=EstadoElementoEntrega.RECIBIDO,
                evidencias=(_evidencia("a"), _evidencia("b"), _evidencia("c")),
            ),
            _elemento(
                "e2",
                2,
                estado=EstadoElementoEntrega.PENDIENTE,
                evidencias=(_evidencia("d"),),
            ),
        )
    )
    completa = proyectar_acta(verificacion)
    assert [s.codigo for s in completa.lineas[0].soportes] == ["E1-1", "E1-2", "E1-3"]
    assert [s.codigo for s in completa.lineas[1].soportes] == ["E2-1"]
    assert completa.total_soportes_alcance == 4

    pendientes = proyectar_acta(verificacion, grupo="por_entregar")
    assert pendientes.total_soportes_alcance == 1
    assert [s.codigo for s in pendientes.lineas[0].soportes] == ["E2-1"]
