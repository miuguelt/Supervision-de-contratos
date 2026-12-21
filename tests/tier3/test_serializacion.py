"""Tier 3 — conversión entre los modelos y JSON.

La conversión es la frontera por la que pasan la interfaz, la persistencia y las pruebas
doradas. Lo que se verifica es que la ida y vuelta conserve los tipos exactos —un peso sigue
siendo ``Decimal`` y una fecha sigue siendo ``date``— y que un dato ilegible devuelva ``None``
en lugar de un modelo construido a medias.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.adaptadores.serializacion import a_dict, desde_dict
from app.dominio.modelos import (
    Amparo,
    Campo,
    Clasificacion,
    Cotizacion,
    Expediente,
    Garantia,
    Hallazgo,
    InformeSupervision,
    ItemPrecio,
    ModalidadSeleccion,
    Obligacion,
    Origen,
    Perspectiva,
    RegistroFinanciero,
    Severidad,
)

pytestmark = pytest.mark.tier3


def test_el_informe_va_y_vuelve_sin_perder_tipos() -> None:
    informe = InformeSupervision(
        clasificacion=Clasificacion.PUBLICA,
        numero_contrato=Campo("CO1.PCCNTR.7891056", Origen("contrato.pdf", 1)),
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA",
                fecha_expedicion=date(2026, 6, 19),
                amparos=(Amparo("Cumplimiento", date(2026, 6, 19), date(2027, 6, 18), Decimal("11209000")),),
            ),
        ),
        avance_financiero=(
            RegistroFinanciero(
                fecha=date(2026, 7, 30),
                numero_factura="2210",
                valor_facturado=Decimal("57762500"),
                porcentaje=Decimal("51.53"),
            ),
        ),
        obligaciones=(Obligacion(1, "Entregar", actividad="Hecho", evidencia="Acta 1"),),
    )

    plano = a_dict(informe)
    json.dumps(plano)  # debe ser serializable sin ayuda
    recuperado = desde_dict(InformeSupervision, plano)

    assert a_dict(recuperado) == plano
    assert isinstance(recuperado.garantias[0].amparos[0].valor, Decimal)
    assert isinstance(recuperado.garantias[0].amparos[0].desde, date)
    assert recuperado.clasificacion is Clasificacion.PUBLICA
    assert recuperado.numero_contrato.origen == Origen("contrato.pdf", 1)


def test_el_expediente_va_y_vuelve_sin_perder_tipos() -> None:
    expediente = Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        modalidad=ModalidadSeleccion.MINIMA_CUANTIA,
        presupuesto_oficial=Decimal("12139050"),
        unspsc=("49161504", "53102900"),
        items=(
            ItemPrecio(
                numero=1,
                descripcion="Balón",
                cantidad=Decimal(2),
                cotizaciones=(Cotizacion("GyG", Decimal("430000"), fecha=date(2026, 9, 4)),),
                promedio_declarado=Decimal("440000"),
            ),
        ),
    )

    plano = a_dict(expediente)
    recuperado = desde_dict(Expediente, plano)

    assert a_dict(recuperado) == plano
    assert recuperado.modalidad is ModalidadSeleccion.MINIMA_CUANTIA
    assert recuperado.items[0].cotizaciones[0].fecha == date(2026, 9, 4)
    assert isinstance(recuperado.unspsc, tuple)


def test_un_hallazgo_va_y_vuelve_con_su_evidencia() -> None:
    hallazgo = Hallazgo(
        regla="PR-04",
        perspectiva=Perspectiva.PRECIOS,
        severidad=Severidad.ALTA,
        titulo="Promedio errado",
        descripcion="El ítem 2 promedia con la cotización menor.",
        recomendacion="Corregir el promedio.",
    )
    recuperado = desde_dict(Hallazgo, a_dict(hallazgo))
    assert recuperado == hallazgo


@dataclass
class Caja:
    """Modelo de prueba con todos los tipos que la conversión debe cubrir."""

    texto: str = ""
    entero: int | None = None
    flotante: float | None = None
    bandera: bool = False
    monto: Decimal | None = None
    dia: date | None = None
    momento: datetime | None = None
    lista: list[str] = field(default_factory=list)
    mapa: dict[str, Decimal] = field(default_factory=dict)
    conjunto: frozenset[str] = frozenset()
    par: tuple[str, int] = ("", 0)
    severidad: Severidad = Severidad.MEDIA


def test_todos_los_tipos_admitidos_van_y_vuelven() -> None:
    caja = Caja(
        texto="hola",
        entero=5,
        flotante=1.5,
        bandera=True,
        monto=Decimal("1.25"),
        dia=date(2026, 1, 2),
        momento=datetime(2026, 1, 2, 10, 30),
        lista=["a", "b"],
        mapa={"x": Decimal("2")},
        conjunto=frozenset({"p"}),
        par=("a", 1),
        severidad=Severidad.ALTA,
    )

    plano = a_dict(caja)
    recuperado = desde_dict(Caja, plano)

    assert recuperado == caja


def test_los_datos_ilegibles_no_construyen_modelos_a_medias() -> None:
    assert desde_dict(InformeSupervision, "no es un objeto") is None
    assert desde_dict(Campo, 42) is None
    assert desde_dict(Caja, {"entero": "no es un número"}).entero is None
    assert desde_dict(Caja, {"flotante": "no es un número"}).flotante is None
    assert desde_dict(Caja, {"monto": "no es un monto"}).monto is None
    assert desde_dict(Caja, {"dia": "no es una fecha"}).dia is None
    assert desde_dict(Caja, {"momento": "no es una marca"}).momento is None
    assert desde_dict(Caja, {"severidad": "inventada"}).severidad is None


def test_los_valores_ausentes_quedan_en_su_vacio() -> None:
    caja = desde_dict(Caja, {})
    assert caja.texto == ""
    assert caja.lista == []
    assert caja.mapa == {}
    assert desde_dict(str, None) == ""
    assert desde_dict(tuple[str, ...], None) == ()
    assert desde_dict(list[str], None) == []
    assert desde_dict(dict[str, str], None) == {}
    assert desde_dict(int, None) is None
    assert desde_dict(Campo, None) == Campo()
    assert desde_dict(Origen, None) is None


def test_la_conversion_acepta_tipos_ya_resueltos() -> None:
    assert desde_dict(date, date(2026, 1, 2)) == date(2026, 1, 2)
    assert desde_dict(date, datetime(2026, 1, 2, 8, 0)) == date(2026, 1, 2)
    assert desde_dict(datetime, datetime(2026, 1, 2, 8, 0)) == datetime(2026, 1, 2, 8, 0)
    assert desde_dict(str, 42) == "42"
    assert desde_dict(bool, 1) is True


def test_a_dict_convierte_las_colecciones_y_lo_desconocido() -> None:
    assert a_dict({1: Decimal("2")}) == {"1": "2"}
    assert a_dict({Decimal("1"), Decimal("2")}) in ([["1"], ["2"]], ["1", "2"], ["2", "1"])
    assert a_dict(frozenset({"a"})) == ["a"]
    assert a_dict(object()).startswith("<object")
    assert a_dict(None) is None
    assert a_dict(Severidad.ALTA) == "alta"


def test_nuevos_campos_pagos_y_soportes_ida_y_vuelta() -> None:
    from app.dominio.modelos import (
        ElementoEntrega,
        FacturaExpediente,
        SoporteEjecucion,
        TipoDocumento,
    )
    from app.dominio.tramite_pago import PerfilSupervisor, TramitePago

    factura = FacturaExpediente(
        numero="FE-99",
        fecha=date(2026, 7, 10),
        valor=Decimal("1190000"),
        subtotal=Decimal("1000000"),
        iva=Decimal("190000"),
    )
    assert desde_dict(FacturaExpediente, a_dict(factura)) == factura

    # Retrocompatibilidad con JSON antiguo sin subtotal/iva
    factura_antigua = desde_dict(FacturaExpediente, {"numero": "FE-1"})
    assert factura_antigua.subtotal is None
    assert factura_antigua.iva is None

    soporte = SoporteEjecucion(
        tipo_documento=TipoDocumento.CERTIFICACION_BANCARIA,
        fecha=date(2026, 7, 5),
        banco="Bancolombia",
        tipo_cuenta="ahorros",
        numero_cuenta="123-456789-01",
    )
    assert desde_dict(SoporteEjecucion, a_dict(soporte)) == soporte

    elemento = ElementoEntrega(
        identificador="e-1",
        numero=1,
        descripcion="Computador",
        clasificacion_bien="devolutivo",
    )
    assert desde_dict(ElementoEntrega, a_dict(elemento)) == elemento
    assert desde_dict(ElementoEntrega, {"identificador": "e-2", "numero": 2, "descripcion": "Resma"}).clasificacion_bien == "consumo"

    tramite = TramitePago(
        identificador="pago-1",
        numero_pago=1,
        factura_seleccionada="FE-99",
        recibidas_ids=("r1", "r2"),
    )
    recuperado = desde_dict(TramitePago, a_dict(tramite))
    assert recuperado.factura_seleccionada == "FE-99"
    assert recuperado.recibidas_ids == ("r1", "r2")

    perfil = PerfilSupervisor(
        nombre="Ana Ruiz",
        identificacion="1098765432",
        cargo="Supervisora",
        correo="aruiz@sena.edu.co",
        contacto="3001112233",
    )
    assert desde_dict(PerfilSupervisor, a_dict(perfil)) == perfil
