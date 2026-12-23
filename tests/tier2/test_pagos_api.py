"""Tier 2 — API REST de trámites de pago, descarga de formatos e instructivos."""

from __future__ import annotations

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.adaptadores.repositorio_memoria import RepositorioMemoria
from app.dominio.modelos import Expediente, InformeSupervision, RegistroPresupuestal
from app.puertos.repositorio import AnalisisGuardado
from app.servicios import rutas_pagos
from app.servicios.rutas_pagos import crear_router_pagos

pytestmark = pytest.mark.tier2


def _cliente_pagos() -> tuple[TestClient, RepositorioMemoria, str]:
    from datetime import date, datetime, timezone
    from decimal import Decimal

    repo = RepositorioMemoria()
    guardado = AnalisisGuardado(
        identificador="an-1",
        numero_proceso="MC-CGAO-001-2026",
        objeto="Compra de señalización",
        creado=datetime(2026, 7, 1, tzinfo=timezone.utc),
        actualizado=datetime(2026, 7, 1, tzinfo=timezone.utc),
        expediente=Expediente(
            numero_proceso="MC-CGAO-001-2026",
            numero_contrato="CO1.PCCNTR.1234",
            objeto="Compra de señalización",
            adjudicatario="ACME SAS",
            nit_adjudicatario="900123456-7",
            valor_adjudicado=Decimal("2000000"),
            fecha_suscripcion=date(2026, 3, 1),
            registro_presupuestal=RegistroPresupuestal(numero="79020", fecha=date(2026, 3, 2)),
        ),
        informe=InformeSupervision(),
    )
    repo.guardar(guardado)

    api = FastAPI()

    def _buscar(clave: str):
        res = repo.obtener(clave)
        if res is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="No existe")
        return res

    api.include_router(
        crear_router_pagos(
            buscar=_buscar,
            persistir=lambda g: (repo.guardar(g), "")[1],
            nombre_seguro=lambda s: s.replace(" ", "_"),
            obtener_perfil=lambda: repo.obtener_perfil_supervisor("u-1"),
            guardar_perfil=lambda p: repo.guardar_perfil_supervisor("u-1", p),
        )
    )
    return TestClient(api), repo, "an-1"


def test_crud_pagos_descarga_formatos_ensamblado_e_instructivos(monkeypatch, tmp_path) -> None:
    cliente, _repo, clave = _cliente_pagos()

    # 1. Inicialmente sin trámites
    r = cliente.get(f"/api/analisis/{clave}/pagos")
    assert r.status_code == 200
    assert r.json()["tramites"] == []

    # 2. Crear pago precargado
    r = cliente.post(f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"})
    assert r.status_code == 200
    data = r.json()
    assert len(data["tramites"]) == 1
    pago_id = data["tramite_creado_id"]
    tramite = data["tramites"][0]["tramite"]
    assert tramite["acta_recibo"]["proveedor"] == "ACME SAS"

    # 3. Actualizar configuración SIIF
    r = cliente.put(f"/api/analisis/{clave}/pagos/configuracion", json={"siif_registrado_supervisor": True})
    assert r.status_code == 200
    assert r.json()["siif_registrado_supervisor"] is True

    # 4. Actualizar pago a servicios (hito almacén pasa a no_aplica)
    r = cliente.put(
        f"/api/analisis/{clave}/pagos/{pago_id}",
        json={"naturaleza": "servicios", "mes_cobro": "JUL"},
    )
    assert r.status_code == 200
    hitos = {h["codigo"]: h["estado"] for h in r.json()["tramites"][0]["tramite"]["hitos"]}
    assert hitos["ingreso_almacen"] == "no_aplica"

    # 5. Descargar los 3 formatos originales
    for codigo, media in [
        ("gil-f-010", "spreadsheetml"),
        ("grf-f-087", "spreadsheetml"),
        ("grf-f-089", "wordprocessingml"),
    ]:
        r = cliente.get(f"/api/analisis/{clave}/pagos/{pago_id}/formato/{codigo}")
        assert r.status_code == 200
        assert media in r.headers["content-type"]
        assert len(r.content) > 10000

    assert cliente.get(f"/api/analisis/{clave}/pagos/{pago_id}/formato/invalido").status_code == 404

    # 6. Ensamblar PDF oficial
    escritor = PdfWriter()
    escritor.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    escritor.write(buf)
    pdf_bytes = buf.getvalue()
    r = cliente.post(
        f"/api/analisis/{clave}/pagos/{pago_id}/ensamblar-pdf/gf",
        files=[("archivos", ("uno.pdf", pdf_bytes, "application/pdf")), ("archivos", ("dos.pdf", pdf_bytes, "application/pdf"))],
    )
    assert r.status_code == 200
    assert r.headers["x-total-paginas"] == "2"
    assert "GF_9001234567_79020_JUL_" in r.headers["content-disposition"]

    # 7. Instructivos seguros (solo 2 slugs permitidos)
    for slug, (_, nombre) in list(rutas_pagos._INSTRUCTIVOS_PERMITIDOS.items()):
        instructivo = tmp_path / nombre
        instructivo.write_bytes(pdf_bytes)
        monkeypatch.setitem(rutas_pagos._INSTRUCTIVOS_PERMITIDOS, slug, (str(instructivo), nombre))
        respuesta = cliente.get(f"/api/instructivos/{slug}")
        assert respuesta.status_code == 200
        assert respuesta.content == pdf_bytes
        instructivo.unlink()
        assert cliente.get(f"/api/instructivos/{slug}").status_code == 404
    assert cliente.get("/api/instructivos/../../.env").status_code == 404
    assert cliente.get("/api/instructivos/desconocido").status_code == 404

    # 8. Eliminar pago
    r = cliente.delete(f"/api/analisis/{clave}/pagos/{pago_id}")
    assert r.status_code == 200
    assert r.json()["tramites"] == []


def test_perfil_supervisor_saldo_aplicar_fuentes_y_sincronizacion_informe() -> None:
    cliente, repo, clave = _cliente_pagos()

    # Guardar perfil reutilizable
    r = cliente.put(
        "/api/perfil-supervisor",
        json={
            "nombre": "Carlos Ruiz",
            "identificacion": "91234567",
            "cargo": "Profesional",
            "correo": "cruiz@sena.edu.co",
            "contacto": "3120009999",
        },
    )
    assert r.status_code == 200
    assert cliente.get("/api/perfil-supervisor").json()["nombre"] == "Carlos Ruiz"

    # Crear pago: precarga perfil y sincroniza informe.avance_financiero
    r = cliente.post(f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"})
    assert r.status_code == 200
    data = r.json()
    assert data["informe_sincronizado"] is True
    assert data["saldo_acumulado"]["valor_vigente"] == "2000000"
    assert data["tramites"][0]["tramite"]["acta_recibo"]["supervisor_nombre"] == "Carlos Ruiz"
    pago_id = data["tramite_creado_id"]

    guardado = repo.obtener(clave)
    assert guardado is not None
    assert len(guardado.informe.avance_financiero) == 1
    assert guardado.informe.avance_financiero[0].valor_ejecutado == guardado.expediente.valor_adjudicado

    # Aplicar fuentes recalcula y mantiene sincronizado
    r = cliente.post(
        f"/api/analisis/{clave}/pagos/{pago_id}/aplicar-fuentes",
        json={"factura_numero": "", "recibidas_ids": []},
    )
    assert r.status_code == 200
    assert r.json()["informe_sincronizado"] is True
