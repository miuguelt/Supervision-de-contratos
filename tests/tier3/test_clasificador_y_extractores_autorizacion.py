"""Tier 3 — Clasificación y extracción de notas de entrada, cert. SS y RP persona natural."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.adaptadores.clasificador import clasificar
from app.dominio.modelos import TipoDocumento
from app.puertos.extraccion import DocumentoLeido
from app.servicios.extraccion_campos import DocumentoClasificado, leer_registro_presupuestal
from app.servicios.extraccion_ejecucion import (
    leer_certificacion_seguridad_social,
    leer_nota_entrada_almacen,
)

pytestmark = pytest.mark.tier3


def test_clasificar_y_extraer_nota_entrada_almacen() -> None:
    pag1 = (
        "SENA- SERVICIO NACIONAL DE APRENDIZAJE\n"
        "FECHA 22/12/26\n"
        "Movimiento 102 NOTA DE ENTRADA CONSUMO\n"
        "Transación No. 88839 Fecha Movimiento 22/12/2026 09:18\n"
        "ORIGEN\n99 ALMACEN AREAS EXTERNAS\n1039695302 CARLOS ALBERTO GUTIERREZ HOYOS\n"
        "CTO CO1.PCCNTR.10228698 DEL 2026\n"
    )
    pag2 = (
        "Movimiento 102 NOTA DE ENTRADA CONSUMO\n"
        "Transación No. 88839 Fecha Movimiento 22/12/2026 09:18\n"
        "SON: TREINTA Y TRES MILLONES CIENTO NUEVE MIL QUINIENTOS DIECIOCHO PESOS M/cte CON 86/100 CTVS $ 33.109.518,86\n"
    )
    pag3 = (
        "Movimiento 202 DEVOLUTIVOS - NOTA DE ENTRADA\n"
        "Transación No. 88840 Fecha Movimiento 22/12/2026 09:24\n"
        "ORIGEN\n99 ALMACEN AREAS EXTERNAS\n1039695302\n"
        "SON: TRES MILLONES SETECIENTOS NOVENTA Y DOS MIL DOSCIENTOS SETENTA Y DOS PESOS M/cte CON 0/100 CTVS $ 3.792.272,00\n"
    )
    doc = DocumentoLeido(nombre="paquete_almacen.pdf", paginas=(pag1, pag2, pag3))
    tipo, _ = clasificar(doc)
    assert tipo is TipoDocumento.NOTA_ENTRADA_ALMACEN

    notas = leer_nota_entrada_almacen(DocumentoClasificado(doc, tipo, None))
    assert len(notas) == 2
    assert notas[0].codigo_movimiento == 102
    assert notas[0].numero_nota == "88839"
    assert notas[0].fecha == date(2026, 12, 22)
    assert notas[0].valor_total == Decimal("33109518.86")
    assert notas[0].numero_contrato == "CO1.PCCNTR.10228698"
    assert notas[0].nit_proveedor == "1039695302"
    assert notas[1].codigo_movimiento == 202
    assert notas[1].numero_nota == "88840"
    assert notas[1].valor_total == Decimal("3792272.00")


def test_clasificar_y_extraer_certificacion_seguridad_social() -> None:
    texto = (
        "CERTIFICACIÓN DE PAGOS A SEGURIDAD SOCIAL Y APORTES PARAFISCALES\n"
        "Certifico que me encuentro a Paz y Salvo por concepto de aportes durante los últimos seis (6) meses.\n"
        "En cumplimiento de lo dispuesto en el artículo 50 de la Ley 789 de 2002.\n"
        "La presente se expide a los (19) días del mes de diciembre de 2026.\n"
    )
    doc = DocumentoLeido(nombre="cert_parafiscales.pdf", paginas=(texto,))
    tipo, _ = clasificar(doc)
    assert tipo is TipoDocumento.CERTIFICACION_SEGURIDAD_SOCIAL

    soporte = leer_certificacion_seguridad_social(DocumentoClasificado(doc, tipo, None))
    assert soporte is not None
    assert soporte.fecha == date(2026, 12, 19)


def test_rp_persona_natural_lee_cedula_ciudadania() -> None:
    texto = (
        "REGISTRO PRESUPUESTAL DEL COMPROMISO\n"
        "Número: 399326\n"
        "Fecha Registro: 2026-12-04\n"
        "Valor Inicial: 51.500.137,00\n"
        "Identificación: Cédula de Ciudadanía 1039695302\n"
        "Razón Social: CARLOS ALBERTO GUTIERREZ HOYOS\n"
        "CUENTA BANCARIA\nNúmero: 37923730568\nBanco: BANCOLOMBIA S.A.\nTipo: Ahorro\n"
        "ORDENADOR DEL GASTO\nNombre: CLARA INES PEÑA CARDENAS\n"
        "DOCUMENTO SOPORTE\nNúmero: CO1.PCCNTR.10228698\n"
    )
    doc = DocumentoLeido(nombre="COMPROMISO_399326.pdf", paginas=(texto,))
    rp = leer_registro_presupuestal(DocumentoClasificado(doc, TipoDocumento.REGISTRO_PRESUPUESTAL, None))
    assert rp is not None
    assert rp.numero == "399326"
    assert rp.nit_tercero == "1039695302"
    assert rp.numero_cuenta == "37923730568"
