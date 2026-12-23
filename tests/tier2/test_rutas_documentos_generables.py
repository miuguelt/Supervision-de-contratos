"""Tier 2 — Integración del endpoint GET /api/analisis/{clave}/documentos-generables."""

from __future__ import annotations

import importlib
import os
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.dominio.modelos import (
    DetalleJustificacionModificacion,
    Expediente,
    InformeSupervision,
    ItemModificacion,
    TipoModificacion,
)
from app.dominio.tramite_pago import GestionPagosContrato, TramitePago
from app.puertos.repositorio import AnalisisGuardado

pytestmark = pytest.mark.tier2


@pytest.fixture(scope="module")
def entorno_aislado(tmp_path_factory):
    almacen = tmp_path_factory.mktemp("almacen_docs")
    datos = tmp_path_factory.mktemp("datos_docs")
    respaldos = tmp_path_factory.mktemp("respaldos_docs")
    claves = (
        "SUPERVISION_ALMACEN",
        "SUPERVISION_SQLITE_RUTA",
        "SUPERVISION_RESPALDOS",
        "SUPERVISION_MOTOR_BD",
        "SUPERVISION_FUENTES_HABILITADAS",
        "SUPERVISION_IA_PROVEEDOR",
        "SUPERVISION_PG_PUERTO",
    )
    anteriores = {k: os.environ.get(k) for k in claves}
    os.environ["SUPERVISION_ALMACEN"] = str(almacen)
    os.environ["SUPERVISION_SQLITE_RUTA"] = str(datos / "supervision.db")
    os.environ["SUPERVISION_RESPALDOS"] = str(respaldos)
    os.environ["SUPERVISION_MOTOR_BD"] = "sqlite"
    os.environ["SUPERVISION_FUENTES_HABILITADAS"] = ""
    os.environ["SUPERVISION_IA_PROVEEDOR"] = "ninguno"
    os.environ["SUPERVISION_PG_PUERTO"] = "1"

    from app import config, main

    importlib.reload(config)
    importlib.reload(main)
    with TestClient(main.aplicacion) as cliente:
        yield cliente, main

    for k, v in anteriores.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    importlib.reload(config)
    importlib.reload(main)


def _guardar_analisis(main, identificador: str, *, con_mod: bool = False, con_pagos: bool = False) -> None:
    ahora = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    detalle = (
        DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=(ItemModificacion(numero=1, descripcion="Material A", unidad="UND"),),
        )
        if con_mod
        else DetalleJustificacionModificacion()
    )
    pagos = (
        GestionPagosContrato(
            tramites=(
                TramitePago(identificador="pago-1", numero_pago=1),
                TramitePago(identificador="pago-2", numero_pago=2),
            )
        )
        if con_pagos
        else GestionPagosContrato()
    )
    main._MEMORIA.guardar(
        AnalisisGuardado(
            identificador=identificador,
            numero_proceso="MC-DOCS-TEST",
            objeto="Prueba del centro de documentos generables",
            creado=ahora,
            actualizado=ahora,
            expediente=Expediente(),
            informe=InformeSupervision(detalle_modificacion=detalle),
            gestion_pagos=pagos,
            metadatos={"estado": "analizado"},
        )
    )


def test_endpoint_documentos_generables_devuelve_catalogo_y_selector_de_pago(entorno_aislado) -> None:
    cliente, main = entorno_aislado
    clave = "test-docs-gen-001"
    _guardar_analisis(main, clave, con_mod=True, con_pagos=True)

    try:
        resp = cliente.get(f"/api/analisis/{clave}/documentos-generables")
        assert resp.status_code == 200
        datos = resp.json()
        assert datos["contrato_id"] == clave
        assert datos["pago_seleccionado_id"] == "pago-2"
        assert len(datos["pagos"]) == 2
        assert len(datos["categorias"]) == 6
        codigos = {d["codigo"] for d in datos["documentos"]}
        assert "informe-gccon-f-031" in codigos
        assert "modificacion-correo-subdireccion" in codigos
        assert "pago-gil-f-010" in codigos
        assert "aut-paquete-zip" in codigos
        assert "respaldo-contrato-zip" in codigos

        correo_mod = next(
            d for d in datos["documentos"] if d["codigo"] == "modificacion-correo-subdireccion"
        )
        assert correo_mod["estado"] == "listo"
        assert correo_mod["correo_asunto"]

        resp_p1 = cliente.get(f"/api/analisis/{clave}/documentos-generables?pago_id=pago-1")
        assert resp_p1.status_code == 200
        assert resp_p1.json()["pago_seleccionado_id"] == "pago-1"
    finally:
        main._MEMORIA.eliminar(clave)


def test_endpoint_documentos_generables_404_si_no_existe(entorno_aislado) -> None:
    cliente, _ = entorno_aislado
    resp = cliente.get("/api/analisis/no-existe-docs-gen/documentos-generables")
    assert resp.status_code == 404
