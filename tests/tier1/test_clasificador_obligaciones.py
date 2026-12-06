"""Tier 1 — clasificador y redactor semántico determinista de obligaciones contractuales."""

from __future__ import annotations

from datetime import date

import pytest

from app.dominio.clasificador_obligaciones import redactar_borrador_obligacion
from app.dominio.modelos import Expediente, Garantia, GrupoObligacion, Obligacion

pytestmark = pytest.mark.tier1


@pytest.mark.parametrize(
    ("texto", "grupo", "fragmento_actividad", "fragmento_evidencia"),
    [
        (
            "Informar al SENA cualquier evento de fuerza mayor o caso fortuito.",
            GrupoObligacion.GENERAL,
            "fuerza mayor o caso fortuito",
            "sin novedades",
        ),
        (
            "No acceder a peticiones o amenazas de quienes actúen por fuera de la ley.",
            GrupoObligacion.GENERAL,
            "No se ha presentado en el periodo.",
            "sin novedades",
        ),
        (
            "Presentar la factura electrónica y documentos para el trámite de pago.",
            GrupoObligacion.GENERAL,
            "factura electrónica",
            "DIAN",
        ),
        (
            "Mantener vigentes los certificados de antecedentes fiscales y medidas correctivas.",
            GrupoObligacion.GENERAL,
            "antecedentes",
            "Contraloría",
        ),
        (
            "Entregar certificación bancaria vigente de la cuenta para pagos.",
            GrupoObligacion.GENERAL,
            "certificación de cuenta bancaria",
            "entidad financiera",
        ),
        (
            "Relación del personal que ingresa a las instalaciones con afiliación a EPS, AFP y ARL.",
            GrupoObligacion.SEGURIDAD_SALUD,
            "personal autorizado",
            "EPS, AFP y ARL",
        ),
        (
            "Cumplir con el pago de aportes al Sistema de Seguridad Social Integral y parafiscales.",
            GrupoObligacion.GENERAL,
            "Seguridad Social Integral",
            "Planilla PILA",
        ),
        (
            "Mantener los precios incluidos en su oferta durante toda la vigencia.",
            GrupoObligacion.GENERAL,
            "oferta adjudicada",
            "Oferta económica",
        ),
        (
            "Controlar la ejecución para evitar sobre-ejecución del valor contratado.",
            GrupoObligacion.GENERAL,
            "sobre-ejecución",
            "avance financiero",
        ),
        (
            "Recoger, separar y disponer los residuos y empaques generados en el punto ecológico.",
            GrupoObligacion.AMBIENTAL,
            "residuos, empaques",
            "gestión de residuos",
        ),
        (
            "Utilizar empaques y embalajes reutilizables o aptos para reciclaje.",
            GrupoObligacion.AMBIENTAL,
            "empaques y embalajes",
            "Registro fotográfico de empaques",
        ),
        (
            "Adoptar medidas preventivas en el transporte para evitar derrames o contaminación.",
            GrupoObligacion.AMBIENTAL,
            "transporte y entrega",
            "sin novedades ambientales",
        ),
        (
            "Cumplir con la normatividad ambiental vigente aplicable al objeto contractual.",
            GrupoObligacion.AMBIENTAL,
            "normatividad y lineamientos ambientales",
            "Certificación de cumplimiento de normatividad ambiental",
        ),
        (
            "Acatar el protocolo SENA de prevención de violencias basadas en género y acoso sexual.",
            GrupoObligacion.GENERAL,
            "violencias basadas en género",
            "sin reportes ni quejas",
        ),
        (
            "Guardar reserva y confidencialidad de la información conocida en el contrato.",
            GrupoObligacion.GENERAL,
            "reserva y confidencialidad",
            "divulgación indebida",
        ),
        (
            "Obrar con lealtad y buena fe evitando dilaciones injustificadas.",
            GrupoObligacion.GENERAL,
            "lealtad y buena fe",
            "comunicaciones del contrato",
        ),
        (
            "Restituir al SENA los bienes puestos a su disposición al finalizar el contrato.",
            GrupoObligacion.GENERAL,
            "restitución al cierre",
            "acta de inventario",
        ),
        (
            "Realizar el cambio o reposición sin costo adicional por fallas de calidad.",
            GrupoObligacion.ESPECIFICA,
            "reposición sin costo adicional",
            "constancia de reposición",
        ),
        (
            "Responder por defectos de fabricación durante el término de garantía técnica.",
            GrupoObligacion.ESPECIFICA,
            "garantía técnica",
            "Certificado de garantía técnica",
        ),
        (
            "No realizar sustituciones de referencias sin previa autorización del supervisor.",
            GrupoObligacion.ESPECIFICA,
            "sin sustituciones",
            "referencias ofertadas",
        ),
        (
            "Entregar bienes nuevos, originales y en óptimas condiciones, libres de defectos.",
            GrupoObligacion.ESPECIFICA,
            "nuevos, originales",
            "registro fotográfico",
        ),
        (
            "Garantizar que los elementos sean aptos para el uso previsto por la entidad.",
            GrupoObligacion.ESPECIFICA,
            "aptos y funcionales",
            "visto bueno técnico",
        ),
        (
            "Realizar la entrega completa con manuales y certificados de garantía.",
            GrupoObligacion.ESPECIFICA,
            "entrega completa",
            "inventario de ítems",
        ),
        (
            "Coordinar con el supervisor para facilitar su recepción, verificación y registro.",
            GrupoObligacion.ESPECIFICA,
            "coordinó previamente",
            "comprobante de ingreso",
        ),
        (
            "Atender los requerimientos y observaciones formuladas por la supervisión.",
            GrupoObligacion.GENERAL,
            "observaciones, instrucciones y requerimientos",
            "Registro de comunicaciones",
        ),
        (
            "Cumplir a cabalidad las especificaciones técnicas presentadas en la oferta.",
            GrupoObligacion.ESPECIFICA,
            "especificaciones técnicas",
            "propuesta técnica",
        ),
        (
            "Cumplir con las demás actividades inherentes a la naturaleza del contrato.",
            GrupoObligacion.GENERAL,
            "demás condiciones derivadas",
            "Seguimiento de supervisión",
        ),
    ],
)
def test_redactar_borrador_cubre_todos_los_perfiles_contractuales(
    texto: str,
    grupo: GrupoObligacion,
    fragmento_actividad: str,
    fragmento_evidencia: str,
) -> None:
    expediente = Expediente(
        objeto="Contratar la compra de materiales de formación del área de deportes.",
        tipo_contrato="Compraventa",
        lugar_ejecucion="Vélez, Santander",
    )
    actividad, evidencia = redactar_borrador_obligacion(
        expediente, Obligacion(1, texto, grupo=grupo)
    )
    assert fragmento_actividad.lower() in actividad.lower()
    assert fragmento_evidencia.lower() in evidencia.lower()


def test_redactar_borrador_no_confunde_suministro_con_conducta_y_adapta_naturaleza() -> None:
    obligacion_suministro = Obligacion(
        1,
        "1. Suministrar y entregar los materiales solicitados de conformidad con la calidad "
        "y demás condiciones establecidas en el contrato.",
        grupo=GrupoObligacion.ESPECIFICA,
    )

    exp_bienes = Expediente(
        objeto="Contratar la compra de materiales de formación.",
        tipo_contrato="Compraventa",
    )
    act_b, ev_b = redactar_borrador_obligacion(exp_bienes, obligacion_suministro)
    assert "suministró y entregó los bienes" in act_b.lower()
    assert "conducta" not in act_b.lower()
    assert "ingreso a almacén" in ev_b.lower()

    exp_mant = Expediente(
        objeto="Contratar el mantenimiento preventivo de equipos.",
        tipo_contrato="Prestación de servicios",
    )
    act_m, ev_m = redactar_borrador_obligacion(exp_mant, obligacion_suministro)
    assert "actividades de mantenimiento" in act_m.lower()
    assert "registro fotográfico" in ev_m.lower()

    exp_serv = Expediente(
        objeto="Prestar servicios profesionales de asesoría pedagógica.",
        tipo_contrato="Prestación de servicios",
    )
    act_s, ev_s = redactar_borrador_obligacion(exp_serv, obligacion_suministro)
    assert "actividades y servicios" in act_s.lower()
    assert "informe de actividades" in ev_s.lower()


def test_redactar_borrador_garantia_y_lugar_con_y_sin_datos_del_expediente() -> None:
    ob_garantia = Obligacion(1, "Entregar la garantía única de cumplimiento exigida.")
    ob_lugar = Obligacion(2, "Entregar los bienes en el lugar o lugares dentro del plazo.")

    con_datos = Expediente(
        lugar_ejecucion="Centro de Gestión Agroempresarial del Oriente",
        garantias_constituidas=(
            Garantia("GARANTÍA ÚNICA", aseguradora="SEGUROS MUNDIAL", fecha_expedicion=date(2026, 11, 18)),
        ),
    )
    act_g1, ev_g1 = redactar_borrador_obligacion(con_datos, ob_garantia)
    assert "SEGUROS MUNDIAL" in act_g1
    assert "SEGUROS MUNDIAL" in ev_g1

    act_l1, _ = redactar_borrador_obligacion(con_datos, ob_lugar)
    assert "Centro de Gestión Agroempresarial del Oriente" in act_l1

    sin_datos = Expediente()
    act_g2, ev_g2 = redactar_borrador_obligacion(sin_datos, ob_garantia)
    assert "Pendiente verificar la constitución" in act_g2
    assert "Ítem 2 del SECOP II" in ev_g2

    act_l2, _ = redactar_borrador_obligacion(sin_datos, ob_lugar)
    assert "en el lugar pactado" in act_l2
