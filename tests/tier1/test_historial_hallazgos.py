"""Tier 1 — historial inmutable con cadena SHA-256 para seguimiento de hallazgos."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.dominio.guias_hallazgos import EstadoGestionHallazgo, RegistroGestionHallazgo
from app.dominio.historial_hallazgos import (
    PLANTILLAS_NOTA_HALLAZGO,
    asiento_a_dict,
    cargar_historial_desde_metadatos,
    guardar_historial_en_metadatos,
    registrar_asiento,
    verificar_historial,
)

pytestmark = pytest.mark.tier1


def test_cadena_valida_de_asientos_y_plantillas() -> None:
    assert len(PLANTILLAS_NOTA_HALLAZGO) >= 3
    ok_vacio, msg_vacio = verificar_historial(())
    assert ok_vacio is True
    assert "Sin asientos" in msg_vacio

    reg1 = RegistroGestionHallazgo(
        clave="LG-06-abc123",
        estado=EstadoGestionHallazgo.JUSTIFICADO,
        nota="En trámite ante la aseguradora.",
        actualizado_en="2026-12-23T14:00:00+00:00",
        actualizado_por="ana@sena.edu.co",
    )
    h1 = registrar_asiento((), reg1)
    ok1, msg1 = verificar_historial(h1)
    assert ok1 is True
    assert "1 asiento" in msg1

    reg2 = RegistroGestionHallazgo(
        clave="LG-06-abc123",
        estado=EstadoGestionHallazgo.ATENDIDO,
        nota="Anexo recibido.",
        actualizado_en="2026-12-23T15:00:00+00:00",
        actualizado_por="ana@sena.edu.co",
    )
    h2 = registrar_asiento(h1, reg2)
    assert h2[1].huella_anterior == h2[0].huella
    ok2, msg2 = verificar_historial(h2)
    assert ok2 is True
    assert "2 asientos" in msg2


def test_verificar_detecta_numeracion_enlace_y_alteracion_de_contenido() -> None:
    reg = RegistroGestionHallazgo(
        clave="LG-08-xyz",
        estado=EstadoGestionHallazgo.ATENDIDO,
        nota="Consultado en portales.",
        actualizado_en="2026-12-23T14:00:00+00:00",
    )
    h1 = registrar_asiento((), reg)
    h2 = registrar_asiento(h1, replace(reg, nota="Reabierto.", estado=EstadoGestionHallazgo.PENDIENTE))

    # Numeración alterada
    ok_num, msg_num = verificar_historial((replace(h1[0], numero=9),))
    assert ok_num is False
    assert "Numeración" in msg_num

    # Cadena rota
    ok_prev, msg_prev = verificar_historial((h1[0], replace(h2[1], huella_anterior="otra")))
    assert ok_prev is False
    assert "Cadena rota" in msg_prev

    # Contenido alterado sin recalcular huella
    ok_hash, msg_hash = verificar_historial((replace(h1[0], nota="Manipulado"),))
    assert ok_hash is False
    assert "Huella inválida" in msg_hash


def test_serializacion_en_metadatos_tolera_datos_previos_o_invalidos() -> None:
    assert cargar_historial_desde_metadatos(None) == ()
    assert cargar_historial_desde_metadatos({}) == ()
    assert cargar_historial_desde_metadatos({"historial_gestion_hallazgos": "no-lista"}) == ()

    reg = RegistroGestionHallazgo(
        clave="FI-01-123",
        estado=EstadoGestionHallazgo.ATENDIDO,
        nota="Recalculado.",
        actualizado_en="2026-12-23T14:00:00+00:00",
    )
    h = registrar_asiento((), reg)
    serializado = guardar_historial_en_metadatos(h)
    assert asiento_a_dict(h[0]) == serializado[0]

    con_ruido = [
        "no-mapa",
        {"estado": "desconocido", "numero": 1},
        {"estado": "atendido", "numero": "abc"},
        *serializado,
    ]
    recuperado = cargar_historial_desde_metadatos({"historial_gestion_hallazgos": con_ruido})
    assert recuperado == h
