"""Tier 1 — generador determinista de borrador completo con doble resaltado."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.dominio.borrador_informe import SIGA_NO_ESTIPULADO, completar_borrador
from app.dominio.modelos import (
    Amparo,
    Campo,
    EstadoResaltado,
    Expediente,
    Garantia,
    GarantiaExigida,
    GrupoObligacion,
    InformeSupervision,
    Obligacion,
)

pytestmark = pytest.mark.tier1


def test_completar_borrador_llena_obligaciones_y_distingue_colores() -> None:
    expediente = Expediente(
        objeto="Contratar la compra de materiales de formación del área de deportes.",
        tipo_contrato="Compraventa",
        valor_adjudicado=Decimal("10318193"),
        fecha_inicio=date(2026, 11, 25),
        fecha_terminacion=date(2026, 12, 18),
        garantias_exigidas=(
            GarantiaExigida("Cumplimiento del contrato", Decimal("10.00")),
            GarantiaExigida("Calidad y correcto funcionamiento de los bienes", Decimal("20.00")),
        ),
        garantias_constituidas=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                aseguradora="Seguros mundial",
                amparos=(
                    Amparo("Cumplimiento del contrato", date(2026, 11, 18), date(2027, 6, 18)),
                    Amparo("Otro amparo sin porcentaje"),
                    Amparo("Amparo ya valorado", valor=Decimal("500000")),
                ),
            ),
        ),
    )
    obligaciones = (
        Obligacion(1, "Ejecutar el objeto del contrato bajo las condiciones definidas."),
        Obligacion(2, "Entregar la garantía única de cumplimiento exigida."),
        Obligacion(3, "Presentar la facturación electrónica validada por la DIAN."),
        Obligacion(4, "Presentar constancias de antecedentes fiscales y disciplinarios."),
        Obligacion(5, "Cumplir con el Sistema de Seguridad Social Integral y parafiscales."),
        Obligacion(6, "Mantener durante toda la vigencia los precios incluidos en su oferta."),
        Obligacion(7, "Guardar la confidencialidad de toda la información entregada."),
        Obligacion(8, "Informar cualquier eventualidad de fuerza mayor o caso fortuito."),
        Obligacion(
            9,
            "Para el presente contrato, NO se exigirá dicha obligación.",
            actividad="No aplica según estudios previos.",
            evidencia="Exclusión expresa en estudios previos.",
        ),
        Obligacion(
            10,
            "Cumplir normatividad ambiental.",
            grupo=GrupoObligacion.AMBIENTAL,
            actividad="El contratista presentó soportes ambientales.",
            evidencia="Certificado ambiental verificado.",
        ),
        Obligacion(11, "Recoger y disponer los empaques.", grupo=GrupoObligacion.AMBIENTAL),
        Obligacion(12, "Relación de personal con afiliación ARL.", grupo=GrupoObligacion.SEGURIDAD_SALUD),
    )
    informe = InformeSupervision(
        garantias=expediente.garantias_constituidas,
        obligaciones=obligaciones,
        obligaciones_siga=(
            "1. Presentar informe detallado:",
            "* Registro fotográfico de los bienes entregados.",
            "* Relación de las sustancias químicas utilizadas y manejo de maquinaria.",
        ),
    )

    borrador = completar_borrador(expediente, informe, date(2026, 11, 27))

    assert borrador.borrador_activo is True
    assert borrador.periodo_informe.valor == "Desde el 25/11/2026 al 27/11/2026"
    assert borrador.periodo_informe.resaltado is EstadoResaltado.POR_CONFIRMAR
    assert borrador.periodo_informe.diligenciado is False
    assert "PERIODO DEL INFORME" in borrador.pendientes()

    # Garantía: calcula el amparo con porcentaje, preserva el ya valorado y deja intacto el no exigido.
    amparos = borrador.garantias[0].amparos
    assert amparos[0].valor == Decimal("1031819")
    assert amparos[0].resaltado_valor is EstadoResaltado.POR_CONFIRMAR
    assert amparos[1].valor is None
    assert amparos[2].valor == Decimal("500000")
    assert amparos[2].resaltado_valor is EstadoResaltado.NINGUNO

    # La cláusula excluida (#9 "NO se exigirá") se omite por completo de la tabla.
    assert len(borrador.obligaciones) == 11
    assert all("NO se exigirá" not in ob.texto for ob in borrador.obligaciones)
    # Técnicas y pago: texto base contextual en amarillo sin inventar datos.
    assert "suministró y entregó los bienes" in borrador.obligaciones[0].actividad.lower()
    assert borrador.obligaciones[0].resaltado is EstadoResaltado.POR_CONFIRMAR
    assert "Seguros mundial" in borrador.obligaciones[1].evidencia
    assert "garantía exigida" in borrador.obligaciones[1].actividad
    assert "factura" in borrador.obligaciones[2].actividad.lower()
    assert "precios" in borrador.obligaciones[5].actividad.lower()
    # Confidencialidad y eventuales: conservan borrador sugerido en amarillo.
    assert "confidencialidad" in borrador.obligaciones[6].actividad.lower()
    assert "fuerza mayor" in borrador.obligaciones[7].actividad.lower()
    # Verificada (#10) conserva estado sin resaltado; #11 ambiental y #12 SST quedan por confirmar.
    assert borrador.obligaciones[8].resaltado is EstadoResaltado.NINGUNO
    assert "empaques" in borrador.obligaciones[9].actividad.lower()
    assert "eps, afp y arl" in borrador.obligaciones[10].evidencia.lower()

    # SIGA: marca en turquesa la línea de sustancias químicas/maquinaria en compraventa deportiva.
    assert borrador.resaltado_siga == (
        EstadoResaltado.NINGUNO,
        EstadoResaltado.NINGUNO,
        EstadoResaltado.ELIMINAR_EJEMPLO,
    )
    assert "etapa de seguimiento" in borrador.observaciones.lower()
    assert "soportes de ejecución" in borrador.observaciones.lower()
    assert borrador.resaltado_observaciones is EstadoResaltado.POR_CONFIRMAR
    assert borrador.resaltado_constancia is EstadoResaltado.POR_CONFIRMAR
    assert "veintisiete (27) días del mes de noviembre de 2026" in borrador.constancia_firma


def test_completar_borrador_respeta_campos_ya_diligenciados_y_casos_borde() -> None:
    expediente_mantenimiento = Expediente(
        objeto="Contratar el mantenimiento preventivo del parque automotor.",
        tipo_contrato="Prestación de servicios",
        fecha_inicio=date(2026, 11, 25),
        fecha_terminacion=date(2026, 12, 18),
        garantias_exigidas=(GarantiaExigida("Cumplimiento", None),),
        valor_adjudicado=Decimal("5000000"),
    )
    informe = InformeSupervision(
        periodo_informe=Campo("Desde el 25/11/2026 al 30/11/2026"),
        observaciones="Observación manual.",
        constancia_firma="Constancia manual.",
        obligaciones=(Obligacion(1, "Constituir póliza de garantía única."),),
        obligaciones_siga=("* Relación de las sustancias químicas utilizadas.",),
    )

    borrador = completar_borrador(expediente_mantenimiento, informe, date(2026, 12, 20))

    assert borrador.periodo_informe.valor == "Desde el 25/11/2026 al 30/11/2026"
    assert borrador.periodo_informe.resaltado is EstadoResaltado.NINGUNO
    assert borrador.observaciones == "Observación manual."
    assert borrador.resaltado_observaciones is EstadoResaltado.NINGUNO
    assert borrador.constancia_firma == "Constancia manual."
    assert borrador.resaltado_constancia is EstadoResaltado.NINGUNO
    assert "garantías exigidas" in borrador.obligaciones[0].actividad.lower()
    assert "Ítem 2 del SECOP II" in borrador.obligaciones[0].evidencia
    # En mantenimiento de parque automotor no se marca para eliminar la línea de sustancias químicas.
    assert borrador.resaltado_siga == (EstadoResaltado.NINGUNO,)


def test_completar_borrador_cubre_variantes_base_y_respeta_exclusion_manual() -> None:
    expediente = Expediente(fecha_inicio=date(2026, 11, 25))
    obligaciones = (
        Obligacion(1, "Restituir al SENA los bienes facilitados al finalizar."),
        Obligacion(2, "Garantizar la calidad técnica y reposición por defectos."),
        Obligacion(3, "Cumplir las medidas ambientales de transporte.", grupo=GrupoObligacion.AMBIENTAL),
        Obligacion(4, "Acompañar la jornada institucional de cierre."),
        Obligacion(5, "Obligación desmarcada por el supervisor.", incluida=False),
    )
    borrador = completar_borrador(
        expediente,
        InformeSupervision(obligaciones=obligaciones),
        date(2026, 11, 28),
    )
    assert len(borrador.obligaciones) == 5
    assert "restitución" in borrador.obligaciones[0].actividad.lower()
    assert "reposición" in borrador.obligaciones[1].actividad.lower()
    assert "transporte y entrega" in borrador.obligaciones[2].actividad.lower()
    assert "demás condiciones" in borrador.obligaciones[3].actividad.lower()
    assert borrador.obligaciones[4].incluida is False
    assert borrador.obligaciones[4].actividad == ""


def test_completar_borrador_acota_fechas_y_siga_vacio() -> None:
    expediente = Expediente(
        fecha_inicio=date(2026, 11, 25),
        fecha_terminacion=date(2026, 12, 18),
    )
    # Fecha de corte posterior a terminación -> acota a terminación; SIGA vacío muestra aviso turquesa.
    posterior = completar_borrador(expediente, InformeSupervision(), date(2026, 12, 30))
    assert posterior.periodo_informe.valor == "Desde el 25/11/2026 al 18/12/2026"
    assert posterior.obligaciones_siga == (SIGA_NO_ESTIPULADO,)
    assert posterior.resaltado_siga == (EstadoResaltado.ELIMINAR_EJEMPLO,)

    # Fecha de corte anterior a inicio -> usa fecha_inicio.
    anterior = completar_borrador(expediente, InformeSupervision(), date(2026, 11, 20))
    assert anterior.periodo_informe.valor == "Desde el 25/11/2026 al 25/11/2026"


def test_completar_borrador_regenera_borradores_amarillos_y_preserva_confirmados() -> None:
    from app.dominio.modelos import AporteSeguridadSocial, RegistroFinanciero

    expediente = Expediente(
        numero_contrato="CO1.PCCNTR.10147763",
        objeto="Contratar la compra de materiales de formación.",
        tipo_contrato="Compraventa",
        fecha_inicio=date(2026, 11, 25),
    )
    informe = InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.10147763"),
        observaciones="Por diligenciar por el supervisor.",
        resaltado_observaciones=EstadoResaltado.POR_CONFIRMAR,
        avance_financiero=(
            RegistroFinanciero(
                fecha=date(2026, 11, 27),
                numero_factura="FE-1",
                valor_facturado=Decimal("1000"),
                valor_ejecutado=Decimal("1000"),
                saldo=Decimal("0"),
                porcentaje=Decimal("100"),
            ),
        ),
        seguridad_social=(AporteSeguridadSocial(periodo="Nov 2026", planilla="123456"),),
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA",
                aseguradora="Seguros mundial",
                numero_poliza="100087722",
                fecha_aprobacion=date(2026, 11, 20),
            ),
        ),
        obligaciones=(
            Obligacion(
                1,
                "1. Suministrar y entregar los materiales solicitados conforme a las demás condiciones.",
                actividad="Texto viejo de conducta obsoleto.",
                evidencia="Evidencia vieja.",
                resaltado=EstadoResaltado.POR_CONFIRMAR,
            ),
            Obligacion(
                2,
                "2. Mantener los precios incluidos en su oferta.",
                actividad="Confirmado manualmente por el supervisor.",
                evidencia="Acta firmada.",
                resaltado=EstadoResaltado.NINGUNO,
            ),
        ),
    )

    sin_regenerar = completar_borrador(expediente, informe, date(2026, 11, 27))
    assert sin_regenerar.obligaciones[0].actividad == "Texto viejo de conducta obsoleto."
    assert sin_regenerar.observaciones == "Por diligenciar por el supervisor."

    regenerado = completar_borrador(
        expediente, informe, date(2026, 11, 27), regenerar_borradores=True
    )
    assert "suministró y entregó los bienes" in regenerado.obligaciones[0].actividad.lower()
    assert regenerado.obligaciones[0].resaltado is EstadoResaltado.POR_CONFIRMAR
    # La obligación confirmada (NINGUNO) se preserva intacta.
    assert regenerado.obligaciones[1].actividad == "Confirmado manualmente por el supervisor."
    assert regenerado.obligaciones[1].resaltado is EstadoResaltado.NINGUNO
    # Las observaciones genéricas se reemplazan por el resumen contextual con soportes verificados.
    assert "dado cumplimiento" in regenerado.observaciones.lower()
    assert "soportes verificados" in regenerado.observaciones.lower()
    assert regenerado.resaltado_observaciones is EstadoResaltado.POR_CONFIRMAR
