"""Tier 1 — Qué falta para que los formatos de pago salgan completos (sin mocks)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.dominio.completitud_pago import (
    MAX_NOTAS_GRF087,
    ContextoPago,
    EstadoDatoPago,
    actualizar_derivados,
    completar_vacios,
    conservar_por_confirmar,
    contexto_del_pago,
    evaluar_completitud,
    pendientes_gil_f_010,
    pendientes_grf_f_087,
    pendientes_grf_f_089,
)
from app.dominio.modelos import (
    Clasificacion,
    Expediente,
    InformeSupervision,
    RegistroPresupuestal,
    SoporteEjecucion,
    TipoDocumento,
)
from app.dominio.tramite_pago import (
    DatosActaRecibo,
    DatosComunicacionObligacion,
    DatosRelacionAlmacen,
    FilaPresupuestalRP,
    NaturalezaContratoPago,
    NotaEntradaAlmacen,
    TramitePago,
    VerificacionVigenciaDocumento,
)
from app.dominio.tramite_pago_catalogos import (
    CAMPOS_COMPARTIDOS,
    DATOS_FORMATOS_PAGO,
    MOTIVOS_POR_CONFIRMAR,
)

pytestmark = pytest.mark.tier1

_FILA = FilaPresupuestalRP("954642", "C-1", "Propios", "20", "CSF", Decimal("1190"))
_NOTA = NotaEntradaAlmacen(item=1, numero_nota="451", fecha=date(2026, 7, 22), valor=Decimal("1000"))


def _completo() -> TramitePago:
    supervisor = {"supervisor_nombre": "Ana", "supervisor_cargo": "Instructora",
                  "supervisor_correo": "ana@sena.edu.co"}
    contrato = {"objeto": "Compra", "nit_cedula": "900", "clasificacion": Clasificacion.PUBLICA}
    return TramitePago(
        acta_recibo=DatosActaRecibo(
            fecha=date(2026, 7, 1),
            ciudad_municipio="Vélez, Santander",
            numero_acto_administrativo="C-1",
            fecha_acto_administrativo=date(2026, 3, 1),
            rubro_presupuestal="C-1",
            proveedor="ACME",
            valor_total=Decimal("1190"),
            fecha_vencimiento=date(2026, 12, 1),
            cantidad_consumo=10,
            cantidad_devolutivos=0,
            observaciones_fichas="Ficha 289",
            supervisor_identificacion="123",
            supervisor_contacto="310",
            **supervisor,
            **contrato,
        ),
        relacion_almacen=DatosRelacionAlmacen(
            fecha_diligenciamiento=date(2026, 7, 22),
            numero_contrato="C-1",
            fecha_suscripcion=date(2026, 3, 1),
            contratista="ACME",
            numero_factura="FE-1",
            fecha_factura=date(2026, 7, 1),
            iva=Decimal("190"),
            notas=(_NOTA,),
            supervisor_cedula="123",
            **supervisor,
            **contrato,
        ),
        comunicacion_obligacion=DatosComunicacionObligacion(
            numero_contrato="C-1",
            tipo_documento_contractual="Contrato No. C-1",
            numero_factura="FE-1",
            proveedor="ACME",
            concepto_pago="Pago Contrato No. C-1, Factura No. FE-1",
            valor_antes_iva=Decimal("1000"),
            valor_iva=Decimal("190"),
            numero_rp="79020",
            anio_rp="2026",
            filas_rp=(_FILA,),
            uso_presupuestal="A-02",
            tipo_cuenta="ahorros",
            numero_cuenta="123-4",
            banco="BBVA",
            **contrato,
        ),
    )


def _con(tramite: TramitePago, grupo: str, **cambios) -> TramitePago:
    return replace(tramite, **{grupo: replace(getattr(tramite, grupo), **cambios)})


def _faltantes(tramite: TramitePago, contexto: ContextoPago = ContextoPago()) -> dict:
    return {f.clave: f for f in evaluar_completitud(tramite, contexto).faltantes}


def test_el_catalogo_apunta_a_campos_que_existen() -> None:
    vacio = TramitePago()
    claves = [dato.clave for dato in DATOS_FORMATOS_PAGO]
    destinos = [d for dato in DATOS_FORMATOS_PAGO for d in dato.destinos]
    assert len(claves) == len(set(claves))
    assert len(destinos) == len(set(destinos))
    for destino in destinos:
        grupo, campo = destino.split(".")
        assert hasattr(getattr(vacio, grupo), campo), destino
    assert set(MOTIVOS_POR_CONFIRMAR) <= set(claves)
    assert all(len(grupo) > 1 for grupo in CAMPOS_COMPARTIDOS)


def test_un_tramite_completo_no_tiene_faltantes() -> None:
    tramite = _completo()
    resultado = evaluar_completitud(tramite)
    assert resultado.faltantes == ()
    assert resultado.datos_listos == resultado.datos_totales == len(DATOS_FORMATOS_PAGO)
    assert pendientes_gil_f_010(tramite.acta_recibo) == ()
    assert pendientes_grf_f_087(tramite.relacion_almacen) == ()
    assert pendientes_grf_f_089(tramite.comunicacion_obligacion) == ()


def test_cada_dato_se_pide_una_sola_vez_y_dice_a_que_formatos_va() -> None:
    tramite = _con(_completo(), "relacion_almacen", numero_contrato="")
    faltantes = _faltantes(tramite)
    assert list(faltantes) == ["numero_contrato"]
    dato = faltantes["numero_contrato"]
    assert dato.estado is EstadoDatoPago.FALTA
    assert dato.formatos == ("GIL-F-010", "GRF-F-087", "GRF-F-089")
    assert dato.donde
    assert pendientes_grf_f_087(tramite.relacion_almacen) == ("Número del contrato",)


def test_los_servicios_solo_piden_la_comunicacion_de_obligacion() -> None:
    vacio = TramitePago(naturaleza=NaturalezaContratoPago.SERVICIOS)
    resultado = evaluar_completitud(vacio)
    assert {f for dato in resultado.faltantes for f in dato.formatos} == {"GRF-F-089"}
    assert resultado.datos_totales < len(DATOS_FORMATOS_PAGO)
    # Una diferencia que solo afecta al acta no se reporta si el acta no aplica.
    servicios = replace(
        _con(_completo(), "acta_recibo", valor_total=Decimal("5")),
        naturaleza=NaturalezaContratoPago.SERVICIOS,
    )
    assert evaluar_completitud(servicios).faltantes == ()


def test_un_codigo_pci_cuenta_como_dato_vacio() -> None:
    tramite = _con(_completo(), "acta_recibo", rubro_presupuestal="36-02-00-068-954610")
    assert _faltantes(tramite)["rubro"].estado is EstadoDatoPago.FALTA


def test_los_datos_por_confirmar_explican_de_donde_salen() -> None:
    claves = ("cantidad_consumo", "banco")
    tramite = replace(_completo(), campos_por_confirmar=claves)
    faltantes = _faltantes(tramite)
    assert faltantes["cantidad_consumo"].estado is EstadoDatoPago.POR_CONFIRMAR
    assert "contratada" in faltantes["cantidad_consumo"].mensaje
    assert faltantes["banco"].mensaje == ""
    assert pendientes_gil_f_010(tramite.acta_recibo, claves) == (
        "Cantidad de bienes de consumo (por confirmar)",
    )


def test_las_notas_y_las_filas_incompletas_dicen_que_les_falta() -> None:
    tramite = _con(_completo(), "relacion_almacen", notas=(_NOTA, NotaEntradaAlmacen(item=2)))
    assert _faltantes(tramite)["notas"].mensaje == (
        "A la nota 2 le falta el número, la fecha, el valor."
    )
    sin_notas = _con(_completo(), "relacion_almacen", notas=())
    assert "al menos una nota" in _faltantes(sin_notas)["notas"].mensaje

    fila = replace(_FILA, recurso="", valor_pac=Decimal("0"))
    tramite = _con(_completo(), "comunicacion_obligacion", filas_rp=(_FILA, fila))
    assert _faltantes(tramite)["filas_rp"].mensaje == "A la fila 2 le falta el recurso, el valor."
    sin_filas = _con(_completo(), "comunicacion_obligacion", filas_rp=())
    assert "Agrega la línea" in _faltantes(sin_filas)["filas_rp"].mensaje


def test_avisa_cuando_los_valores_no_cuadran() -> None:
    tramite = _con(_completo(), "acta_recibo", valor_total=Decimal("900"))
    tramite = _con(tramite, "relacion_almacen", notas=(replace(_NOTA, valor=Decimal("800")),))
    tramite = _con(
        tramite, "comunicacion_obligacion", filas_rp=(replace(_FILA, valor_pac=Decimal("1")),)
    )
    contexto = ContextoPago(saldo_disponible=Decimal("1000"))
    resultado = evaluar_completitud(tramite, contexto)
    assert {f.clave for f in resultado.faltantes} == {
        "total_tabla_rp", "pago_supera_saldo", "valor_acta_y_factura", "notas_y_factura",
    }
    assert {f.estado for f in resultado.faltantes} == {EstadoDatoPago.REVISAR}
    # Son datos diligenciados: no bajan el avance.
    assert resultado.datos_listos == resultado.datos_totales

    sin_valor = _con(_completo(), "comunicacion_obligacion", valor_antes_iva=None)
    assert "valor_acta_y_factura" not in _faltantes(sin_valor)
    assert evaluar_completitud(_completo(), ContextoPago(Decimal("1190"))).faltantes == ()


def test_avisa_cuando_los_soportes_dicen_otra_cosa() -> None:
    contexto = ContextoPago(
        registro=RegistroPresupuestal(banco="Davivienda", numero_cuenta="55"),
        banco_certificado="bbva",
        cuenta_certificada="1234",
    )
    faltantes = _faltantes(_completo(), contexto)
    assert list(faltantes) == ["cuenta_registro"]
    assert "Davivienda 55" in faltantes["cuenta_registro"].mensaje
    otra = replace(contexto, registro=None, cuenta_certificada="999")
    assert list(_faltantes(_completo(), otra)) == ["cuenta_certificada"]

    personal = _con(_completo(), "acta_recibo", supervisor_correo="ana@gmail.com")
    assert list(_faltantes(personal)) == ["correo_institucional"]

    muchas = tuple(
        replace(_NOTA, valor=Decimal("1000") / 40) for _ in range(MAX_NOTAS_GRF087 + 7)
    )
    exceso = _con(_completo(), "relacion_almacen", notas=muchas)
    assert f"admite {MAX_NOTAS_GRF087} notas y hay 40" in _faltantes(exceso)["exceso_notas"].mensaje


def test_sugiere_el_ordenador_que_firma_el_registro() -> None:
    rp = RegistroPresupuestal(ordenador_nombre="Clara Peña", ordenador_cargo="Subdirectora")
    dato = _faltantes(_completo(), ContextoPago(registro=rp))["ordenador_registro"]
    assert ("comunicacion_obligacion.ordenador_gasto", "Clara Peña") in dato.sugerencias
    assert ("relacion_almacen.cargo_ordenador", "Subdirectora") in dato.sugerencias

    sin_cargo = ContextoPago(registro=replace(rp, ordenador_cargo=""))
    assert len(_faltantes(_completo(), sin_cargo)["ordenador_registro"].sugerencias) == 2
    igual = _con(_completo(), "comunicacion_obligacion", ordenador_gasto="CLARA PEÑA")
    assert "ordenador_registro" not in _faltantes(igual, ContextoPago(registro=rp))
    vacio = _con(_completo(), "comunicacion_obligacion", ordenador_gasto="")
    assert "ordenador_registro" not in _faltantes(vacio, ContextoPago(registro=rp))


def test_el_contexto_descuenta_los_otros_pagos() -> None:
    rp = RegistroPresupuestal(numero="1")
    exp = Expediente(
        valor_adjudicado=Decimal("5000"),
        registro_presupuestal=rp,
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.CERTIFICACION_BANCARIA, banco="BBVA", numero_cuenta="1"
            ),
        ),
    )
    assert contexto_del_pago(exp, InformeSupervision(), (_completo(),)) == ContextoPago(
        Decimal("3810"), rp, "BBVA", "1", valor_inicial=Decimal("5000"), es_pago_unico=False
    )
    assert contexto_del_pago(Expediente(), InformeSupervision(), ()).saldo_disponible is None


# --------------------------------------------------------------------------------------
# Completar lo vacío
# --------------------------------------------------------------------------------------


def test_completar_llena_un_tramite_vacio() -> None:
    base = replace(
        _completo(),
        campos_por_confirmar=("cantidad_consumo",),
        factura_seleccionada="FE-1",
        vigencias=VerificacionVigenciaDocumento(date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)),
    )
    nuevo = completar_vacios(TramitePago(), base)
    pendientes = {f.clave: f.estado for f in evaluar_completitud(nuevo).faltantes}
    # Las notas de almacén nunca se proponen: las escribe el supervisor.
    assert pendientes == {
        "notas": EstadoDatoPago.FALTA,
        "cantidad_consumo": EstadoDatoPago.POR_CONFIRMAR,
    }
    assert nuevo.comunicacion_obligacion.valor_iva == nuevo.relacion_almacen.iva == Decimal("190")
    assert nuevo.comunicacion_obligacion.filas_rp == (_FILA,)
    assert nuevo.vigencias == base.vigencias
    assert nuevo.factura_seleccionada == "FE-1"


def test_completar_no_toca_lo_escrito_y_lo_lleva_a_los_demas_formatos() -> None:
    actual = _con(TramitePago(), "relacion_almacen", contratista="Nombre corregido")
    actual = _con(actual, "comunicacion_obligacion", valor_iva=Decimal("7"))
    nuevo = completar_vacios(actual, _completo())
    assert nuevo.acta_recibo.proveedor == "Nombre corregido"
    assert nuevo.comunicacion_obligacion.proveedor == "Nombre corregido"
    assert nuevo.comunicacion_obligacion.valor_iva == Decimal("7")
    assert completar_vacios(_completo(), TramitePago()) == _completo()
    assert completar_vacios(TramitePago(), TramitePago()) == TramitePago()


def test_completar_renueva_una_propuesta_cuando_llega_el_soporte() -> None:
    propuesto = replace(
        _con(_completo(), "acta_recibo", cantidad_consumo=99),
        campos_por_confirmar=("cantidad_consumo",),
    )
    nuevo = completar_vacios(propuesto, _completo())
    assert nuevo.acta_recibo.cantidad_consumo == 10
    assert nuevo.campos_por_confirmar == ()
    # Si el expediente tampoco lo respalda, sigue como estaba.
    igual = completar_vacios(propuesto, replace(_completo(), campos_por_confirmar=("cantidad_consumo",)))
    assert igual.acta_recibo.cantidad_consumo == 99
    assert igual.campos_por_confirmar == ("cantidad_consumo",)


def test_completar_no_mezcla_datos_de_otra_factura() -> None:
    actual = _con(TramitePago(), "comunicacion_obligacion", numero_factura="FE-9")
    nuevo = completar_vacios(actual, _completo())
    assert nuevo.relacion_almacen.numero_factura == "FE-9"
    assert nuevo.relacion_almacen.fecha_factura is None
    assert nuevo.comunicacion_obligacion.valor_antes_iva is None
    assert nuevo.acta_recibo.valor_total is None


def test_completar_la_tabla_del_registro() -> None:
    def filas(actuales, base) -> tuple[FilaPresupuestalRP, ...]:
        nuevo = completar_vacios(
            _con(_completo(), "comunicacion_obligacion", filas_rp=actuales),
            _con(_completo(), "comunicacion_obligacion", filas_rp=base),
        )
        return nuevo.comunicacion_obligacion.filas_rp

    errada = replace(_FILA, posicion_gasto="36-02-00-068-954610")
    assert filas((errada,), (_FILA,)) == (_FILA,)
    assert filas((replace(_FILA, recurso="", fuente="Escrita"),), (_FILA,)) == (
        replace(_FILA, fuente="Escrita"),
    )
    assert filas((_FILA,), (_FILA, _FILA)) == (_FILA,)


# --------------------------------------------------------------------------------------
# Datos que dependen de otros
# --------------------------------------------------------------------------------------


def test_los_derivados_siguen_a_la_factura() -> None:
    antes = replace(_completo(), campos_por_confirmar=("valor_acta",))
    cambio = _con(
        antes, "comunicacion_obligacion", numero_contrato="C-2", numero_factura="FE-2",
        valor_antes_iva=Decimal("2000"), valor_iva=Decimal("380"),
    )
    nuevo = actualizar_derivados(antes, cambio)
    com = nuevo.comunicacion_obligacion
    assert com.concepto_pago == "Pago Contrato No. C-2, Factura No. FE-2"
    assert com.tipo_documento_contractual == "Contrato No. C-2"
    assert com.filas_rp[0].valor_pac == nuevo.acta_recibo.valor_total == Decimal("2380")
    assert nuevo.campos_por_confirmar == ()


def test_los_derivados_respetan_lo_que_reescribio_el_supervisor() -> None:
    antes = _con(
        _completo(), "comunicacion_obligacion", concepto_pago="Mi concepto",
        tipo_documento_contractual="Orden 5", filas_rp=(replace(_FILA, valor_pac=Decimal("7")),),
    )
    antes = _con(antes, "acta_recibo", valor_total=Decimal("9"))
    cambio = replace(
        _con(antes, "comunicacion_obligacion", valor_antes_iva=Decimal("2000")),
        campos_por_confirmar=("valor_acta",),
    )
    assert actualizar_derivados(antes, cambio) == cambio

    # Mientras el valor del pago esté por confirmar, el del acta también lo está.
    propuesto = replace(_completo(), campos_por_confirmar=("valor_antes_iva", "valor_acta"))
    assert actualizar_derivados(propuesto, propuesto) == propuesto
    sin_valor = _con(_completo(), "comunicacion_obligacion", valor_antes_iva=None)
    assert actualizar_derivados(sin_valor, sin_valor).acta_recibo == sin_valor.acta_recibo


def test_confirmar_o_editar_un_dato_lo_saca_de_la_lista() -> None:
    claves = ("cantidad_consumo", "banco", "clave_retirada")
    antes = replace(_completo(), campos_por_confirmar=claves)
    assert conservar_por_confirmar(antes, antes, claves) == claves
    assert conservar_por_confirmar(antes, antes, ("banco",)) == ("banco",)
    editado = _con(antes, "acta_recibo", cantidad_consumo=11)
    assert conservar_por_confirmar(antes, editado, claves) == ("banco", "clave_retirada")


def test_pago_unico_con_valor_inicial_y_adicion_ofrece_actualizar() -> None:
    tramite = _con(
        _completo(),
        "comunicacion_obligacion",
        valor_antes_iva=Decimal("10318193"),
        valor_iva=Decimal("0"),
    )
    tramite = _con(tramite, "acta_recibo", valor_total=Decimal("10318193"))
    contexto = ContextoPago(
        saldo_disponible=Decimal("15477100"),
        valor_inicial=Decimal("10318193"),
        es_pago_unico=True,
    )
    resultado = evaluar_completitud(tramite, contexto)
    aviso = next(f for f in resultado.faltantes if f.clave == "pago_sin_adicion")
    assert aviso.estado is EstadoDatoPago.REVISAR
    assert ("comunicacion_obligacion.valor_antes_iva", "15477100") in aviso.sugerencias
    assert ("acta_recibo.valor_total", "15477100") in aviso.sugerencias
    assert "$15.477.100" in aviso.mensaje

    # En contratos de servicios no se sugiere acta_recibo.
    servicios = replace(tramite, naturaleza=NaturalezaContratoPago.SERVICIOS)
    aviso_serv = next(
        f for f in evaluar_completitud(servicios, contexto).faltantes if f.clave == "pago_sin_adicion"
    )
    assert aviso_serv.sugerencias == (("comunicacion_obligacion.valor_antes_iva", "15477100"),)

    # No alerta si no es pago único, no hay adición o el monto ya coincide con el total vigente.
    assert "pago_sin_adicion" not in {
        f.clave for f in evaluar_completitud(tramite, replace(contexto, es_pago_unico=False)).faltantes
    }
    assert "pago_sin_adicion" not in {
        f.clave
        for f in evaluar_completitud(tramite, replace(contexto, saldo_disponible=Decimal("10318193"))).faltantes
    }
    ya_actualizado = _con(tramite, "comunicacion_obligacion", valor_antes_iva=Decimal("15477100"))
    assert "pago_sin_adicion" not in {
        f.clave for f in evaluar_completitud(ya_actualizado, contexto).faltantes
    }
