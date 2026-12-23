"""Tier 2 — API de guías de corrección, seguimiento y anexo Word de hallazgos."""

from __future__ import annotations

import importlib
import os
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.adaptadores.volcado_docx import volcar_documento
from app.dominio.guias_hallazgos import (
    EstadoGestionHallazgo,
    RegistroGestionHallazgo,
    clave_estable_hallazgo,
)
from app.dominio.modelos import (
    Evidencia,
    Expediente,
    Hallazgo,
    InformeSupervision,
    Origen,
    Perspectiva,
    Severidad,
)
from app.puertos.repositorio import AnalisisGuardado
from app.servicios.anexo_analisis import generar_anexo

pytestmark = pytest.mark.tier2


@pytest.fixture
def entorno_api(tmp_path):
    anteriores = {
        clave: os.environ.get(clave)
        for clave in (
            "SUPERVISION_ALMACEN",
            "SUPERVISION_SQLITE_RUTA",
            "SUPERVISION_RESPALDOS",
            "SUPERVISION_MOTOR_BD",
            "SUPERVISION_FUENTES_HABILITADAS",
            "SUPERVISION_IA_PROVEEDOR",
            "SUPERVISION_PG_PUERTO",
        )
    }
    os.environ["SUPERVISION_ALMACEN"] = str(tmp_path / "almacen")
    os.environ["SUPERVISION_SQLITE_RUTA"] = str(tmp_path / "supervision.db")
    os.environ["SUPERVISION_RESPALDOS"] = str(tmp_path / "respaldos")
    os.environ["SUPERVISION_MOTOR_BD"] = "sqlite"
    os.environ["SUPERVISION_FUENTES_HABILITADAS"] = ""
    os.environ["SUPERVISION_IA_PROVEEDOR"] = "ninguno"
    os.environ["SUPERVISION_PG_PUERTO"] = "1"

    from app import config, main

    importlib.reload(config)
    importlib.reload(main)
    with TestClient(main.aplicacion) as cliente:
        yield cliente, main

    for clave, valor in anteriores.items():
        if valor is None:
            os.environ.pop(clave, None)
        else:
            os.environ[clave] = valor


def _sembrar_analisis(modulo_main) -> tuple[str, tuple[Hallazgo, ...]]:
    hallazgos = (
        Hallazgo(
            regla="LG-06",
            perspectiva=Perspectiva.LEGAL,
            severidad=Severidad.ALTA,
            titulo="Suficiencia y vigencia de las garantías",
            descripcion="Falta vigencia en el amparo de cumplimiento.",
            recomendacion="Actualizar la vigencia en Garantías.",
            fundamento="Decreto 1082 de 2015.",
            evidencias=(Evidencia(Origen("poliza.pdf", 1), "Vigencia vencida"),),
        ),
        Hallazgo(
            regla="LG-08",
            perspectiva=Perspectiva.LEGAL,
            severidad=Severidad.INFORMATIVA,
            titulo="Verificación de inhabilidades del contratista",
            descripcion="Consulta manual requerida.",
            recomendacion="Consultar antecedentes en portales oficiales.",
        ),
    )
    ahora = datetime.now(timezone.utc)
    guardado = AnalisisGuardado(
        identificador="an-guias-001",
        numero_proceso="MC-CGAO-GUIAS-2026",
        objeto="Prueba de guías y gestión de hallazgos",
        creado=ahora,
        actualizado=ahora,
        expediente=Expediente(numero_proceso="MC-CGAO-GUIAS-2026"),
        informe=InformeSupervision(),
        hallazgos=hallazgos,
        sintesis="Síntesis de prueba.",
        metadatos={"estado": "analizado"},
    )
    modulo_main._persistir(guardado)
    return guardado.identificador, hallazgos


def test_get_analisis_entrega_guias_claves_y_gestion(entorno_api) -> None:
    cliente, modulo_main = entorno_api
    analisis_id, _ = _sembrar_analisis(modulo_main)

    respuesta = cliente.get(f"/api/analisis/{analisis_id}")
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert len(datos["hallazgos"]) == 2

    por_regla = {h["regla"]: h for h in datos["hallazgos"]}
    lg06 = por_regla["LG-06"]
    assert lg06["clave_estable"].startswith("LG-06-")
    assert lg06["guia"]["destino"]["vista"] == "vista-informe"
    assert lg06["guia"]["destino"]["bloque"] == "bloque-garantias"
    assert len(lg06["guia"]["pasos"]) >= 2
    assert lg06["gestion"]["estado"] == "pendiente"

    lg08 = por_regla["LG-08"]
    assert lg08["guia"]["tipo"] == "tramite_externo"
    assert len(lg08["guia"]["enlaces_oficiales"]) == 4
    assert len(datos["plantillas_nota"]) >= 3
    assert datos["integridad_historial"]["valida"] is True
    assert datos["integridad_historial"]["total_asientos"] == 0


def test_put_gestion_hallazgo_valida_persiste_y_descuenta_efectivos(entorno_api) -> None:
    cliente, modulo_main = entorno_api
    analisis_id, hallazgos = _sembrar_analisis(modulo_main)
    clave_lg06 = clave_estable_hallazgo(hallazgos[0])

    # Estado inválido
    r_invalido = cliente.put(
        f"/api/analisis/{analisis_id}/hallazgos/{clave_lg06}/gestion",
        json={"estado": "inventado", "nota": ""},
    )
    assert r_invalido.status_code == 400

    # Justificación demasiado corta
    r_corta = cliente.put(
        f"/api/analisis/{analisis_id}/hallazgos/{clave_lg06}/gestion",
        json={"estado": "justificado", "nota": "muy corta"},
    )
    assert r_corta.status_code == 400

    # Clave inexistente
    r_404 = cliente.put(
        f"/api/analisis/{analisis_id}/hallazgos/LG-06-noexiste/gestion",
        json={"estado": "atendido", "nota": ""},
    )
    assert r_404.status_code == 404

    # Justificación válida
    nota = "La aseguradora emitió anexo modificatorio radicado en SECOP II."
    r_ok = cliente.put(
        f"/api/analisis/{analisis_id}/hallazgos/{clave_lg06}/gestion",
        json={"estado": "justificado", "nota": nota},
    )
    assert r_ok.status_code == 200
    datos = r_ok.json()
    assert datos["conteo_efectivo"]["alta"] == 0
    assert datos["conteo_severidad"]["alta"] == 1
    assert datos["conteo_resueltos"] == 1
    assert datos["cobertura"]["plan_accion"]["urgentes_pendientes"] == 0

    # Se conserva al releer GET /api/analisis/{id}
    r_get = cliente.get(f"/api/analisis/{analisis_id}")
    lg06 = next(h for h in r_get.json()["hallazgos"] if h["regla"] == "LG-06")
    assert lg06["gestion"]["estado"] == "justificado"
    assert lg06["gestion"]["nota"] == nota
    assert lg06["gestion"]["resuelto"] is True

    # Reabrir vuelve a contarlo como pendiente y deja 2 asientos encadenados
    r_reabrir = cliente.put(
        f"/api/analisis/{analisis_id}/hallazgos/{clave_lg06}/gestion",
        json={"estado": "pendiente", "nota": ""},
    )
    assert r_reabrir.status_code == 200
    datos_reabrir = r_reabrir.json()
    assert datos_reabrir["conteo_efectivo"]["alta"] == 1
    assert datos_reabrir["integridad_historial"]["valida"] is True
    assert datos_reabrir["integridad_historial"]["total_asientos"] == 2
    lg06_hist = next(h for h in datos_reabrir["hallazgos"] if h["regla"] == "LG-06")["historial"]
    assert len(lg06_hist) == 2
    assert lg06_hist[1]["huella_anterior"] == lg06_hist[0]["huella"]


def test_anexo_word_incluye_guia_paso_a_paso_y_gestion(tmp_path) -> None:
    from app.dominio.historial_hallazgos import registrar_asiento

    hallazgo = Hallazgo(
        regla="LG-06",
        perspectiva=Perspectiva.LEGAL,
        severidad=Severidad.ALTA,
        titulo="Suficiencia y vigencia de las garantías",
        descripcion="Falta vigencia en el amparo de cumplimiento.",
        recomendacion="Actualizar la vigencia en Garantías.",
    )
    clave = clave_estable_hallazgo(hallazgo)
    registro = RegistroGestionHallazgo(
        clave=clave,
        estado=EstadoGestionHallazgo.JUSTIFICADO,
        nota="Anexo modificatorio en trámite ante la aseguradora.",
        actualizado_en="2026-12-23T14:00:00+00:00",
    )
    gestion = {clave: registro}
    historial = registrar_asiento((), registro)
    destino = str(tmp_path / "anexo_guias.docx")
    ruta = generar_anexo(
        Expediente(numero_proceso="MC-CGAO-001-2026"),
        (hallazgo,),
        destino,
        gestion_hallazgos=gestion,
        historial_hallazgos=historial,
    )
    volcado = volcar_documento(ruta)
    assert "Dónde se corrige:" in volcado
    assert "Qué necesitas:" in volcado
    assert "Cómo corregirlo paso a paso:" in volcado
    assert "Cómo verificar:" in volcado
    assert "Justificado con nota" in volcado
    assert "Anexo modificatorio en trámite ante la aseguradora." in volcado
    assert "Historial auditable de gestión de hallazgos" in volcado
    assert "Integridad de la cadena SHA-256:" in volcado
    assert "Asiento #1" in volcado
