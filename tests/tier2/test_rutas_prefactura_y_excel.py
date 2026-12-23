"""Tier 2 — Rutas FastAPI de reporte Excel de ítems y validación de prefacturas."""

from __future__ import annotations

import io
from datetime import date, datetime, timezone
from decimal import Decimal

import openpyxl
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.adaptadores.repositorio_memoria import RepositorioMemoria
from app.dominio.modelos import (
    Expediente,
    InformeSupervision,
    ItemPrecio,
    RegistroPresupuestal,
)
from app.puertos.repositorio import AnalisisGuardado
from app.servicios.rutas_pagos import crear_router_pagos
from app.servicios.rutas_prefactura import crear_router_prefactura

pytestmark = pytest.mark.tier2


def _construir_pdf_texto(lineas: list[str]) -> bytes:
    """Genera un PDF mínimo con capa de texto real sin dependencias adicionales."""
    escapadas = [
        linea.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for linea in lineas
    ]
    comandos = ["BT", "/F1 11 Tf", "50 750 Td", "14 TL"]
    for idx, linea in enumerate(escapadas):
        if idx == 0:
            comandos.append(f"({linea}) Tj")
        else:
            comandos.append(f"T* ({linea}) Tj")
    comandos.append("ET")
    stream = "\n".join(comandos).encode("latin-1", errors="replace")

    objetos = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
        + stream
        + b"\nendstream endobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objetos:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return buf.getvalue()


def _cliente() -> tuple[TestClient, RepositorioMemoria]:
    repo = RepositorioMemoria()
    guardado = AnalisisGuardado(
        identificador="an-1",
        numero_proceso="MC-CGAO-001-2026",
        objeto="Compra de papelería institucional",
        creado=datetime(2026, 7, 1, tzinfo=timezone.utc),
        actualizado=datetime(2026, 7, 1, tzinfo=timezone.utc),
        expediente=Expediente(
            numero_proceso="MC-CGAO-001-2026",
            numero_contrato="CO1.PCCNTR.1234",
            objeto="Compra de papelería institucional",
            adjudicatario="ACME SAS",
            nit_adjudicatario="900123456-7",
            valor_adjudicado=Decimal("500000"),
            fecha_suscripcion=date(2026, 3, 1),
            registro_presupuestal=RegistroPresupuestal(numero="79020", fecha=date(2026, 3, 2)),
            items=(
                ItemPrecio(
                    numero=1,
                    descripcion="Resma papel bond carta",
                    unidad="UND",
                    cantidad=Decimal("10"),
                    precio_unitario_adjudicado=Decimal("20000"),
                ),
                ItemPrecio(
                    numero=2,
                    descripcion="Cuaderno argollado grande",
                    unidad="UND",
                    cantidad=Decimal("5"),
                ),
            ),
        ),
        informe=InformeSupervision(),
    )
    repo.guardar(guardado)

    api = FastAPI()

    def _buscar(clave: str):
        res = repo.obtener(clave)
        if res is None:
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
    api.include_router(
        crear_router_prefactura(
            buscar=_buscar,
            persistir=lambda g: (repo.guardar(g), "")[1],
            nombre_seguro=lambda s: s.replace(" ", "_"),
        )
    )
    return TestClient(api), repo


def test_descargar_items_excel_con_formulas_y_encabezado() -> None:
    cliente, _ = _cliente()
    resp = cliente.get("/api/analisis/an-1/items.xlsx")
    assert resp.status_code == 200
    assert resp.headers["X-Total-Items"] == "2"
    assert resp.headers["X-Items-Sin-Precio"] == "1"

    libro = openpyxl.load_workbook(io.BytesIO(resp.content), data_only=False)
    hoja = libro["Ítems del contrato"]
    assert hoja["A1"].value == "REPORTE DE ÍTEMS DEL CONTRATO VIGENTE"
    assert "CO1.PCCNTR.1234" in str(hoja["C2"].value)
    assert hoja["F8"].value == "=D8*E8"
    assert hoja["E9"].value is None
    assert hoja["F9"].value is None
    assert hoja["F10"].value == "=SUM(F8:F9)"


def test_flujo_completo_prefactura_validar_revalidar_excel_y_eliminar() -> None:
    cliente, _ = _cliente()

    # Rechazar archivo no PDF y vacío.
    r_txt = cliente.post(
        "/api/analisis/an-1/prefacturas/validar",
        files={"archivo": ("notas.txt", b"hola", "text/plain")},
    )
    assert r_txt.status_code == 400
    r_vacio = cliente.post(
        "/api/analisis/an-1/prefacturas/validar",
        files={"archivo": ("vacio.pdf", b"", "application/pdf")},
    )
    assert r_vacio.status_code == 400

    pdf_bytes = _construir_pdf_texto(
        [
            "PREFACTURA No. PF-101",
            "Fecha: 2026-08-12",
            "NIT Emisor: 900123456-7",
            "Cliente: SENA NIT 899999034-1",
            "Contrato: CO1.PCCNTR.1234",
            "1 Resma papel bond carta 10 25000 250000",
            "Subtotal: 250000",
            "IVA: 0",
            "Total a pagar: 250000",
        ]
    )
    r_val = cliente.post(
        "/api/analisis/an-1/prefacturas/validar",
        files={"archivo": ("pf101.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_val.status_code == 200
    data = r_val.json()
    validacion = data["validacion"]
    val_id = validacion["identificador"]
    assert validacion["veredicto"] == "no_conforme"
    assert any(h["codigo"] == "PF-ITEM-03" for h in validacion["hallazgos"])

    # Verificar que GET /pagos incluye las validaciones persistidas.
    r_pagos = cliente.get("/api/analisis/an-1/pagos")
    assert r_pagos.status_code == 200
    assert len(r_pagos.json()["validaciones_prefactura"]) == 1

    # Corregir precio unitario y revalidar -> debe pasar a conforme.
    datos_corregidos = dict(validacion["datos"])
    datos_corregidos["cadena_observaciones_siif"] = (
        "#$36-02-00-068-954610;CO1.PCCNTR.1234;supervisor@sena.edu.co#$"
    )
    datos_corregidos["correo_adquirente"] = "siifnacion.facturaelectronica@minhacienda.gov.co"
    datos_corregidos["direccion_adquirente"] = "CL 57 8 69"
    datos_corregidos["subtotal"] = "200000"
    datos_corregidos["total"] = "200000"
    datos_corregidos["items"] = [
        {
            "numero": 1,
            "descripcion": "Resma papel bond carta",
            "unidad": "UND",
            "cantidad": "10",
            "precio_unitario": "20000",
            "total_linea": "200000",
            "sin_verificar": False,
            "nota_extraccion": "",
        }
    ]
    r_put = cliente.put(
        f"/api/analisis/an-1/prefacturas/{val_id}",
        json={"datos": datos_corregidos},
    )
    assert r_put.status_code == 200
    assert r_put.json()["validacion"]["veredicto"] == "conforme"

    # Aplicar la prefactura conforme directamente al trámite de pago.
    r_aplicar = cliente.post(
        f"/api/analisis/an-1/prefacturas/{val_id}/aplicar-a-pago",
        json={},
    )
    assert r_aplicar.status_code == 200
    pago_data = r_aplicar.json()
    assert pago_data["tramite_aplicado_id"]
    tramite_aplicado = pago_data["tramites"][0]["tramite"]
    assert tramite_aplicado["comunicacion_obligacion"]["numero_factura"] == "PF-101"
    assert tramite_aplicado["comunicacion_obligacion"]["valor_antes_iva"] == "200000"
    # La prefactura respalda el valor, así que ya no es una propuesta por confirmar.
    assert "valor_antes_iva" not in tramite_aplicado["campos_por_confirmar"]
    assert tramite_aplicado["acta_recibo"]["valor_total"] == "200000"
    assert cliente.post(
        "/api/analisis/an-1/prefacturas/pf-inexistente/aplicar-a-pago",
        json={},
    ).status_code == 404

    # Descargar comparativo en Excel.
    r_xlsx = cliente.get(f"/api/analisis/an-1/prefacturas/{val_id}/comparativo.xlsx")
    assert r_xlsx.status_code == 200
    libro = openpyxl.load_workbook(io.BytesIO(r_xlsx.content))
    hoja = libro["Validación prefactura"]
    assert hoja["D2"].value == "CONFORME"

    # Eliminar validación.
    r_del = cliente.delete(f"/api/analisis/an-1/prefacturas/{val_id}")
    assert r_del.status_code == 200
    assert r_del.json()["validaciones_prefactura"] == []

    # 404 para validación inexistente.
    assert cliente.delete(f"/api/analisis/an-1/prefacturas/{val_id}").status_code == 404
    assert (
        cliente.get(f"/api/analisis/an-1/prefacturas/{val_id}/comparativo.xlsx").status_code
        == 404
    )
