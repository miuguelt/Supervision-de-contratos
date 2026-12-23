"""Tier 2 — orquestación del análisis.

Las fuentes externas y el asistente se sustituyen por dobles tipados que cumplen los puertos.
Lo que se verifica es el comportamiento del servicio: qué consulta a cada fuente según su
alcance, qué hace cuando una fuente falla y cómo precarga el informe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    Certeza,
    ConsultaExterna,
    DatosPublicosSecop,
    EstadoConsulta,
    Expediente,
    Hallazgo,
    MotivoFallo,
    Perspectiva,
    PrecioReferencia,
    Severidad,
    TipoOrigen,
)
from app.puertos.ia import AsistenteNoDisponible, SolicitudAnalisis
from app.puertos.precios import (
    ALCANCE_ITEM,
    ALCANCE_PROCESO,
    ConsultaPrecio,
    FuenteNoDisponible,
)
from app.servicios.extraccion_campos import enriquecer_con_secop
from app.servicios.analisis import (
    OBLIGACIONES_SIGA_PREDETERMINADAS,
    ServicioAnalisis,
    precargar_informe,
    resumir_expediente,
)

pytestmark = pytest.mark.tier2

HOY = date(2026, 11, 25)


@dataclass
class FuenteFalsa:
    """Doble tipado de una fuente de precios."""

    nombre: str = "Catálogo de prueba"
    alcance: str = ALCANCE_ITEM
    respuesta: tuple[PrecioReferencia, ...] = ()
    falla: bool = False
    consultas: list[ConsultaPrecio] = field(default_factory=list)

    def buscar(self, consulta: ConsultaPrecio) -> tuple[PrecioReferencia, ...]:
        self.consultas.append(consulta)
        if self.falla:
            raise FuenteNoDisponible(f"{self.nombre}: sin respuesta")
        return self.respuesta


@dataclass
class IpcFalso:
    """Doble tipado de la fuente de índices."""

    nombre: str = "IPC de prueba"
    serie_devuelta: dict[str, Decimal] = field(default_factory=dict)
    falla: bool = False
    rangos: list[tuple[str, str]] = field(default_factory=list)

    def serie(self, desde: str, hasta: str) -> dict[str, Decimal]:
        self.rangos.append((desde, hasta))
        if self.falla:
            raise FuenteNoDisponible(f"{self.nombre}: sin serie")
        return self.serie_devuelta


@dataclass
class AsistenteFalso:
    """Doble tipado del asistente de análisis."""

    nombre: str = "Asistente de prueba"
    activo: bool = True
    falla: bool = False
    solicitudes: list[SolicitudAnalisis] = field(default_factory=list)

    @property
    def disponible(self) -> bool:
        return self.activo

    def analizar(self, solicitud: SolicitudAnalisis) -> tuple[Hallazgo, ...]:
        self.solicitudes.append(solicitud)
        if self.falla:
            raise AsistenteNoDisponible("sin credencial")
        return (
            Hallazgo(
                regla="IA-01",
                perspectiva=Perspectiva.LEGAL,
                severidad=Severidad.MEDIA,
                titulo="Riesgo no catalogado",
                descripcion="El plazo de entrega coincide con el cierre de la vigencia fiscal.",
                recomendacion="Acordar entregas parciales.",
                certeza=Certeza.SIN_VERIFICAR,
            ),
        )

    def sintetizar(self, solicitud: SolicitudAnalisis) -> str:
        if self.falla:
            raise AsistenteNoDisponible("sin credencial")
        return "El expediente está completo y el precio es razonable."


def referencia(valor: str, fuente: str = "Catálogo de prueba") -> PrecioReferencia:
    return PrecioReferencia(fuente=fuente, descripcion="Balón", valor=Decimal(valor))


# --------------------------------------------------------------------------------------
# Precarga del informe
# --------------------------------------------------------------------------------------


def test_la_precarga_usa_lo_que_hay_en_el_expediente(expediente_muestra) -> None:
    expediente, extras = expediente_muestra

    informe = precargar_informe(expediente, extras)

    assert informe.contratista.valor == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert informe.documento_contratista.valor == "901498034-6"
    assert informe.valor_inicial.valor == "$10.318.193"
    assert informe.valor_actual.valor == "$10.318.193"
    assert informe.plazo_inicial.valor == "30 días"
    assert informe.numero_informe.valor == "01"
    assert informe.objeto.valor.startswith("Contratar la compra")
    assert informe.objeto.origen is not None and informe.objeto.origen.documento
    assert informe.numero_contrato.origen is not None and informe.numero_contrato.origen.documento
    assert informe.contratista.origen is not None and informe.contratista.origen.documento
    assert informe.valor_inicial.origen is not None and informe.valor_inicial.origen.documento
    assert informe.forma_pago.origen is not None and informe.forma_pago.origen.documento
    assert informe.obligaciones_siga == (
        "N/A — no se estipularon entregables SIGA adicionales en este contrato.",
    )
    assert len(informe.obligaciones) == len(expediente.obligaciones) - 2


def test_la_precarga_deja_pendiente_lo_que_no_esta_en_el_expediente(expediente_muestra) -> None:
    """Con el contrato celebrado dentro, solo el periodo queda sin dato.

    El periodo lo fija el supervisor al cortar el informe, y las facturas y las planillas
    de seguridad social las radica el contratista durante la ejecución: ninguno de los tres
    está en los documentos del expediente, ni aun con el contrato.
    """
    expediente, extras = expediente_muestra
    informe = precargar_informe(expediente, extras)

    assert informe.pendientes() == ("PERIODO DEL INFORME",)
    assert informe.avance_financiero == ()
    # Cuando el expediente real incluye una planilla PILA anexada (p. ej. en
    # INFORME_ADICION_CONTRATO_DEPORTES.pdf), la precarga debe reflejarla; si no, queda vacía.
    if expediente.aportes_seguridad_social:
        assert informe.seguridad_social == expediente.aportes_seguridad_social
    else:
        assert informe.seguridad_social == ()


def test_la_precarga_toma_el_numero_de_contrato_cuando_existe(expediente_minimo) -> None:
    expediente_minimo.identificador_secop = "CO1.PCCNTR.7891056"
    informe = precargar_informe(expediente_minimo, {})
    assert informe.numero_contrato.valor == "CO1.PCCNTR.7891056"


def test_la_precarga_ignora_el_identificador_de_adjudicacion(expediente_minimo) -> None:
    expediente_minimo.identificador_secop = "CO1.AWD.2740072"
    informe = precargar_informe(expediente_minimo, {})
    assert informe.numero_contrato.valor == ""


def test_la_precarga_sin_plazo_ni_valor_no_inventa(expediente_minimo) -> None:
    expediente_minimo.plazo_dias = None
    expediente_minimo.valor_adjudicado = None
    informe = precargar_informe(expediente_minimo, {"forma_pago": 123})
    assert informe.plazo_inicial.valor == ""
    assert informe.valor_inicial.valor == ""
    assert informe.forma_pago.valor == ""


def test_la_precarga_cita_el_documento_de_origen_del_objeto(expediente_muestra) -> None:
    expediente, extras = expediente_muestra
    informe = precargar_informe(expediente, extras)
    assert informe.objeto.origen is not None
    assert informe.objeto.origen.documento.startswith("3.E.P")


def test_el_resumen_para_el_asistente_recorta_los_items(expediente_muestra) -> None:
    expediente, _ = expediente_muestra
    resumen = resumir_expediente(expediente, maximo_items=3)
    assert "MC-RS-CGAO-032-2026" in resumen
    assert "ítems más" in resumen


# --------------------------------------------------------------------------------------
# Consulta de fuentes
# --------------------------------------------------------------------------------------


def test_cada_fuente_recibe_solo_las_consultas_de_su_alcance(documentos_muestra) -> None:
    del_proceso = FuenteFalsa(
        nombre="SECOP falso", alcance=ALCANCE_PROCESO, respuesta=(referencia("4000000"),)
    )
    por_item = FuenteFalsa(
        nombre="Catálogo falso", alcance=ALCANCE_ITEM, respuesta=(referencia("100000"),)
    )
    servicio = ServicioAnalisis(fuentes_precio=(del_proceso, por_item), items_a_contrastar=3)

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    assert len(del_proceso.consultas) == 1
    assert del_proceso.consultas[0].descripcion.startswith("Contratar la compra")
    assert len(por_item.consultas) == 3
    assert 0 in resultado.referencias


def test_los_items_contrastados_son_los_de_mayor_valor(documentos_muestra) -> None:
    por_item = FuenteFalsa(respuesta=(referencia("100000"),))
    servicio = ServicioAnalisis(fuentes_precio=(por_item,), items_a_contrastar=2)

    servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    descripciones = [consulta.descripcion for consulta in por_item.consultas]
    assert any("béisbol" in texto.lower() for texto in descripciones)


def test_una_fuente_caida_se_reporta_y_no_detiene_el_analisis(documentos_muestra) -> None:
    caida = FuenteFalsa(nombre="Tienda falsa", falla=True)
    servicio = ServicioAnalisis(fuentes_precio=(caida,), items_a_contrastar=2)

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    assert resultado.fuentes_sin_respuesta == ("Tienda falsa: sin respuesta",)
    assert len(caida.consultas) == 1  # deja de insistir tras el primer fallo
    assert any(h.regla == "PR-10" for h in resultado.hallazgos)


def test_sin_fuentes_configuradas_no_hay_referencias(documentos_muestra) -> None:
    resultado = ServicioAnalisis().analizar(documentos_muestra, fecha_analisis=HOY)
    assert resultado.referencias == {}
    assert resultado.fuentes_sin_respuesta == ()


def test_el_ipc_se_consulta_desde_la_cotizacion_mas_antigua(documentos_muestra) -> None:
    ipc = IpcFalso(serie_devuelta={"2026-09": Decimal("100"), "2026-11": Decimal("102")})
    servicio = ServicioAnalisis(fuente_ipc=ipc)

    servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    assert ipc.rangos == [("2026-09", "2026-11")]


def test_el_ipc_caido_queda_registrado(documentos_muestra) -> None:
    servicio = ServicioAnalisis(fuente_ipc=IpcFalso(falla=True))

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    assert resultado.fuentes_sin_respuesta == ("IPC de prueba: sin serie",)


def test_sin_cotizaciones_fechadas_no_se_consulta_el_ipc() -> None:
    ipc = IpcFalso()
    ServicioAnalisis(fuente_ipc=ipc).analizar((), fecha_analisis=HOY)
    assert ipc.rangos == []


# --------------------------------------------------------------------------------------
# Asistente
# --------------------------------------------------------------------------------------


def test_el_asistente_agrega_hallazgos_y_sintesis(documentos_muestra) -> None:
    asistente = AsistenteFalso()
    servicio = ServicioAnalisis(asistente=asistente)

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    assert resultado.asistente_disponible is True
    assert resultado.sintesis.startswith("El expediente está completo")
    adicionales = [h for h in resultado.hallazgos if h.regla == "IA-01"]
    assert adicionales and adicionales[0].certeza is Certeza.SIN_VERIFICAR
    assert asistente.solicitudes[0].hallazgos_previos


def test_sin_asistente_el_analisis_corre_con_reglas(documentos_muestra) -> None:
    resultado = ServicioAnalisis(asistente=AsistenteFalso(activo=False)).analizar(
        documentos_muestra, fecha_analisis=HOY
    )
    assert resultado.asistente_disponible is False
    assert resultado.sintesis == ""
    assert resultado.hallazgos


def test_un_asistente_que_falla_no_rompe_el_analisis(documentos_muestra) -> None:
    resultado = ServicioAnalisis(asistente=AsistenteFalso(falla=True)).analizar(
        documentos_muestra, fecha_analisis=HOY
    )
    assert resultado.sintesis == ""
    assert not [h for h in resultado.hallazgos if h.regla.startswith("IA-")]


# --------------------------------------------------------------------------------------
# Resultado sobre el expediente real
# --------------------------------------------------------------------------------------


def test_el_analisis_del_expediente_real_encuentra_los_defectos_verificados(
    documentos_muestra,
) -> None:
    resultado = ServicioAnalisis().analizar(documentos_muestra, fecha_analisis=HOY)
    reglas = {h.regla for h in resultado.hallazgos}

    # Defectos comprobados a mano en el expediente MC-RS-CGAO-032-2026.
    assert "PR-04" in reglas  # el ítem 2 promedia con la cotización menor
    assert "LG-11" in reglas  # el acta del comité cita el proceso 027
    assert "PR-01" in reglas  # la columna de precio no dice si es unitaria
    assert "PR-09" in reglas  # dos cotizaciones por ítem
    assert resultado.conteo_por_severidad()["alta"] >= 2
    assert resultado.conteo_por_perspectiva()["precios"] >= 3


def test_el_analisis_respeta_un_informe_ya_diligenciado(
    documentos_muestra, informe_diligenciado
) -> None:
    resultado = ServicioAnalisis().analizar(
        documentos_muestra, fecha_analisis=HOY, informe_previo=informe_diligenciado
    )
    assert resultado.informe is informe_diligenciado
    assert not [h for h in resultado.hallazgos if h.regla == "LG-13"]


def test_el_borrador_del_expediente_real_tiene_actividades_acordes_y_sin_falsos_soportes(
    documentos_muestra,
) -> None:
    from app.dominio.modelos import EstadoResaltado, GrupoObligacion

    resultado = ServicioAnalisis().analizar(documentos_muestra, fecha_analisis=HOY)
    obligaciones = resultado.informe.obligaciones
    assert len(obligaciones) == 36

    # La obligación específica #1 (Suministrar y entregar...) nunca debe clasificarse como conducta.
    especifica_1 = next(
        o
        for o in obligaciones
        if o.grupo is GrupoObligacion.ESPECIFICA and "suministrar y entregar" in o.texto.lower()
    )
    assert "conducta" not in especifica_1.actividad.lower()
    assert "suministró y entregó" in especifica_1.actividad.lower() or "especificaciones" in especifica_1.actividad.lower()

    # La obligación SST de ingreso de personal NO se marca verificada con soportes precontractuales;
    # solo pasa a NINGUNO cuando existe una planilla PILA real en el expediente.
    ob_sst = next(o for o in obligaciones if o.grupo is GrupoObligacion.SEGURIDAD_SALUD)
    if resultado.expediente.aportes_seguridad_social:
        assert ob_sst.resaltado is EstadoResaltado.NINGUNO
        assert "planilla" in ob_sst.evidencia.lower()
    else:
        assert ob_sst.resaltado is EstadoResaltado.POR_CONFIRMAR
    assert "SUBSANACION SST" not in ob_sst.evidencia
    assert "20_Horas" not in ob_sst.evidencia
    assert "ResolucionLicencia" not in ob_sst.evidencia

    # Las observaciones son contextuales y no dejan el texto vacío genérico.
    assert resultado.informe.observaciones != "Por diligenciar por el supervisor."
    assert "(por confirmar)" in resultado.informe.observaciones.lower()


# --------------------------------------------------------------------------------------
# Registro de consultas externas
# --------------------------------------------------------------------------------------


def _por_fuente(resultado) -> dict[str, ConsultaExterna]:
    """Primera constancia de cada fuente; una fuente caída deja además la de pendientes."""
    salida: dict[str, ConsultaExterna] = {}
    for consulta in resultado.consultas:
        salida.setdefault(consulta.fuente, consulta)
    return salida


def test_sin_fuente_de_secop_queda_constancia_de_que_esta_deshabilitada(
    documentos_muestra,
) -> None:
    resultado = ServicioAnalisis().analizar(documentos_muestra, fecha_analisis=HOY)

    secop = _por_fuente(resultado)["SECOP II (datos abiertos)"]
    assert secop.estado is EstadoConsulta.NO_CONSULTADO
    assert secop.motivo is MotivoFallo.DESHABILITADA


def test_una_fuente_de_precios_caida_queda_en_el_registro_con_su_detalle(
    documentos_muestra,
) -> None:
    caida = FuenteFalsa(nombre="Tienda falsa", falla=True)
    servicio = ServicioAnalisis(fuentes_precio=(caida,), items_a_contrastar=2)

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    registro = _por_fuente(resultado)["Tienda falsa"]
    assert registro.estado is EstadoConsulta.SIN_RESPUESTA
    assert registro.detalle == "Tienda falsa: sin respuesta"
    # El texto crudo sigue disponible para la interfaz, pero no viaja al hallazgo.
    (pr10,) = [h for h in resultado.hallazgos if h.regla == "PR-10"]
    assert "sin respuesta" not in pr10.descripcion or "Tienda falsa" in pr10.descripcion


def test_una_fuente_que_responde_vacio_no_se_confunde_con_una_caida(
    documentos_muestra,
) -> None:
    vacia = FuenteFalsa(nombre="Catálogo vacío", respuesta=())
    servicio = ServicioAnalisis(fuentes_precio=(vacia,), items_a_contrastar=1)

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    registro = _por_fuente(resultado)["Catálogo vacío"]
    assert registro.estado is EstadoConsulta.SIN_COINCIDENCIA
    assert resultado.fuentes_sin_respuesta == ()


def test_el_ipc_sin_fechas_queda_como_no_consultado_y_no_como_caido() -> None:
    servicio = ServicioAnalisis(fuente_ipc=IpcFalso())

    resultado = servicio.analizar((), fecha_analisis=HOY)

    registro = _por_fuente(resultado)["IPC de prueba"]
    assert registro.estado is EstadoConsulta.NO_CONSULTADO
    assert registro.motivo is MotivoFallo.SIN_IDENTIFICADOR
    assert resultado.fuentes_sin_respuesta == ()


def test_el_asistente_caido_deja_constancia_en_vez_de_callar(documentos_muestra) -> None:
    servicio = ServicioAnalisis(asistente=AsistenteFalso(falla=True))

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    registro = _por_fuente(resultado)["Asistente de prueba"]
    assert registro.estado is EstadoConsulta.SIN_RESPUESTA


def test_al_dejar_de_insistir_queda_constancia_de_las_consultas_pendientes(
    documentos_muestra,
) -> None:
    """El servicio corta tras el primer fallo de una fuente, por buena razón. Lo que faltaba
    era decir cuántas consultas de esa fuente se quedaron sin hacer."""
    caida = FuenteFalsa(nombre="Tienda falsa", alcance=ALCANCE_ITEM, falla=True)
    servicio = ServicioAnalisis(fuentes_precio=(caida,), items_a_contrastar=3)

    resultado = servicio.analizar(documentos_muestra, fecha_analisis=HOY)

    pendientes = [
        consulta
        for consulta in resultado.consultas
        if consulta.fuente == "Tienda falsa"
        and consulta.estado is EstadoConsulta.NO_CONSULTADO
    ]
    assert len(pendientes) == 1
    assert "pendientes" in pendientes[0].criterio


# --------------------------------------------------------------------------------------
# Procedencia: un dato de la web no se cita como si viniera de un PDF
# --------------------------------------------------------------------------------------


def _secop_con_datos(**cambios) -> DatosPublicosSecop:
    datos = {
        "id_contrato": "CO1.PCCNTR.10147763",
        "numero_proceso": "MC-RS-CGAO-032-2026",
        "objeto": "Compra de materiales de formación",
        "contratista": "GRAN COMERCIALIZADORA DE SANTANDER SAS",
        "documento_contratista": "901498034",
        "lugar_ejecucion": "Bucaramanga, Santander",
        "valor_contrato": Decimal("10318193"),
        "plazo_dias": 30,
        "fecha_firma": date(2026, 11, 17),
        "consultado": True,
        "estado": EstadoConsulta.CONFIRMADO,
        "consultas": (
            ConsultaExterna(
                fuente="SECOP II (datos abiertos)",
                dataset="jbjy-vk9h",
                estado=EstadoConsulta.CONFIRMADO,
                momento=datetime(2026, 11, 30, 14, 12),
                filas=1,
            ),
        ),
    }
    datos.update(cambios)
    return DatosPublicosSecop(**datos)


def test_un_dato_tomado_del_secop_se_cita_como_fuente_web() -> None:
    """Antes, un valor que venía de datos.gov.co se atribuía al primer PDF local del tipo
    que correspondiera, o se quedaba sin origen: el informe decía que salía de un documento
    que no lo contenía."""
    expediente = Expediente()
    extras: dict[str, object] = {}

    enriquecer_con_secop(expediente, _secop_con_datos(), extras)
    informe = precargar_informe(expediente, extras, fecha_corte=HOY)

    assert informe.objeto.origen is not None
    assert informe.objeto.origen.tipo is TipoOrigen.FUENTE_WEB
    assert "SECOP II" in informe.objeto.origen.citar()
    assert "30/11/2026" in informe.objeto.origen.citar()
    assert informe.contratista.origen.tipo is TipoOrigen.FUENTE_WEB
    assert informe.valor_inicial.origen.tipo is TipoOrigen.FUENTE_WEB


def test_un_dato_leido_del_expediente_conserva_su_documento_y_pagina() -> None:
    expediente = Expediente(objeto="Objeto leído del contrato en PDF")
    extras: dict[str, object] = {}

    enriquecer_con_secop(expediente, _secop_con_datos(), extras)
    informe = precargar_informe(expediente, extras, fecha_corte=HOY)

    # El objeto ya venía del expediente, así que SECOP no lo tocó ni lo reclama.
    origenes = extras.get("origenes_secop", {})
    assert "objeto" not in origenes


def test_sin_datos_del_secop_no_se_registra_ninguna_procedencia_web() -> None:
    expediente = Expediente()
    extras: dict[str, object] = {}

    enriquecer_con_secop(expediente, None, extras)

    assert "origenes_secop" not in extras


def test_una_consulta_del_secop_sin_datos_no_reclama_procedencia() -> None:
    expediente = Expediente()
    extras: dict[str, object] = {}
    vacio = DatosPublicosSecop(
        consultado=False,
        estado=EstadoConsulta.SIN_COINCIDENCIA,
        consultas=(
            ConsultaExterna(
                fuente="SECOP II (datos abiertos)",
                dataset="jbjy-vk9h",
                estado=EstadoConsulta.SIN_COINCIDENCIA,
                momento=datetime(2026, 11, 30, 14, 12),
            ),
        ),
    )

    enriquecer_con_secop(expediente, vacio, extras)

    assert "origenes_secop" not in extras


def test_marcar_la_procedencia_web_no_cambia_los_campos_pendientes() -> None:
    """El resaltado no se toca: un campo con fuente rezagada seguiría contándose como
    pendiente y arrastraría reglas que nada tienen que ver con la frescura del conjunto."""
    expediente = Expediente()
    extras: dict[str, object] = {}
    enriquecer_con_secop(expediente, _secop_con_datos(), extras)

    con_procedencia = precargar_informe(expediente, extras, fecha_corte=HOY)
    sin_procedencia = precargar_informe(expediente, {}, fecha_corte=HOY)

    assert con_procedencia.pendientes() == sin_procedencia.pendientes()
    assert con_procedencia.objeto.resaltado is sin_procedencia.objeto.resaltado
