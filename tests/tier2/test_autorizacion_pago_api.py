"""Tier 2 — API del Paso 7 (Autorización de pago), carga al repositorio y armado del .zip."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.adaptadores.repositorio_memoria import RepositorioMemoria
from app.dominio.modelos import Expediente, InformeSupervision, RegistroPresupuestal
from app.puertos.repositorio import AnalisisGuardado
from app.servicios.ingesta import Expedientes
from app.servicios.rutas_autorizacion_pago import crear_router_autorizacion_pago

pytestmark = pytest.mark.tier2


def _pdf_con_texto(paginas: list[str]) -> bytes:
    """Construye un PDF mínimo válido con texto legible por pypdf."""
    objetos: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font
    objetos.append(b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n")
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(len(paginas)))
    objetos.append(f"2 0 obj << /Type /Pages /Kids [{kids}] /Count {len(paginas)} >> endobj\n".encode())
    objetos.append(b"3 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n")
    for i, texto in enumerate(paginas):
        page_num = 4 + i * 2
        content_num = page_num + 1
        lineas_pdf = []
        y = 760
        for linea in texto.splitlines():
            segura = linea.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            lineas_pdf.append(f"BT /F1 10 Tf 40 {y} Td ({segura}) Tj ET")
            y -= 14
        stream = "\n".join(lineas_pdf).encode("latin-1", "replace")
        objetos.append(
            (
                f"{page_num} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_num} 0 R >> endobj\n"
            ).encode()
        )
        objetos.append(
            f"{content_num} 0 obj << /Length {len(stream)} >> stream\n".encode()
            + stream
            + b"\nendstream endobj\n"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objetos:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


def _crear_app(tmp_path) -> tuple[TestClient, RepositorioMemoria, Expedientes]:
    repo = RepositorioMemoria()
    exp_store = Expedientes(str(tmp_path / "expedientes"))
    carpeta = exp_store.crear()
    guardado = AnalisisGuardado(
        identificador="an-aut-1",
        numero_proceso="MC-RS-CGAO-024-2026",
        objeto="Contratar la compra de menaje",
        creado=datetime(2026, 12, 1, tzinfo=timezone.utc),
        actualizado=datetime(2026, 12, 1, tzinfo=timezone.utc),
        metadatos={"carpeta": carpeta},
        expediente=Expediente(
            numero_proceso="MC-RS-CGAO-024-2026",
            numero_contrato="CO1.PCCNTR.10228698",
            objeto="Contratar la compra de menaje",
            adjudicatario="CARLOS ALBERTO GUTIERREZ HOYOS",
            nit_adjudicatario="1039695302-4",
            valor_adjudicado=Decimal("51500137"),
            fecha_suscripcion=date(2026, 12, 3),
            registro_presupuestal=RegistroPresupuestal(
                numero="399326",
                fecha=date(2026, 12, 4),
                nit_tercero="1039695302",
                numero_cuenta="37923730568",
                banco="BANCOLOMBIA S.A.",
                tipo_cuenta="ahorros",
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
        crear_router_autorizacion_pago(
            buscar=_buscar,
            persistir=lambda a: (repo.guardar(a), "")[1],
            obtener_expedientes=lambda: exp_store,
        )
    )
    return TestClient(api), repo, exp_store


def test_flujo_completo_autorizacion_pago_y_armado_zip(tmp_path) -> None:
    cliente, repo, _ = _crear_app(tmp_path)

    # 1. Sin pagos creados todavía
    r0 = cliente.get("/api/analisis/an-aut-1/autorizacion-pago")
    assert r0.status_code == 200
    assert r0.json()["diagnostico"] is None

    # 2. Iniciar Pago 1 desde Paso 7
    r_ini = cliente.post("/api/analisis/an-aut-1/autorizacion-pago/iniciar")
    assert r_ini.status_code == 200
    data = r_ini.json()
    pago_id = data["pago_id"]
    assert data["diagnostico"]["es_borrador"] is True
    assert data["diagnostico"]["exigidos_total"] == 16

    # 3. Configurar correos editables del Centro
    r_cfg = cliente.put(
        "/api/analisis/an-aut-1/autorizacion-pago/configuracion",
        json={
            "pago_id": pago_id,
            "nombre_subdireccion": "Clara Inés Peña Cárdenas",
            "correo_subdireccion": "subdireccion@example.edu.co",
            "nombre_recursos_financieros": "Grupo Recursos Financieros",
            "correo_recursos_financieros": "financiera@example.edu.co",
        },
    )
    assert r_cfg.status_code == 200
    assert "financiera@example.edu.co" in r_cfg.json()["diagnostico"]["correos"]["autorizacion_subdireccion"]["para"]

    # 4. Subir varios PDFs (factura + notas de entrada Mov. 102 y 202 + combinado de antecedentes)
    pdf_fv = _pdf_con_texto([
        "FACTURA ELECTRONICA DE VENTA No. FV 123\nCUFE 15962512a99b\nTotal Bruto 43,277,425.86\nIVA 19% 8,222,710.92\nTotal a Pagar 51,500,136.78"
    ])
    pdf_notas = _pdf_con_texto([
        "Movimiento 102 NOTA DE ENTRADA CONSUMO\nTransación No. 88839 Fecha Movimiento 22/12/2026 09:18\nSON: TREINTA MILLONES $ 33.109.518,86",
        "Movimiento 202 DEVOLUTIVOS - NOTA DE ENTRADA\nTransación No. 88840 Fecha Movimiento 22/12/2026 09:24\nSON: TRES MILLONES $ 3.792.272,00",
    ])
    pdf_rp = _pdf_con_texto([
        "REGISTRO PRESUPUESTAL DEL COMPROMISO\nNumero: 399326\nFecha Registro: 2026-12-04\nValor Inicial: 51.500.137,00"
    ])

    r_up = cliente.post(
        f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/documentos",
        files=[
            ("archivos", ("Factura_FV123.pdf", pdf_fv, "application/pdf")),
            ("archivos", ("Notas_entrada_almacen.pdf", pdf_notas, "application/pdf")),
            ("archivos", ("COMPROMISO_399326.pdf", pdf_rp, "application/pdf")),
        ],
    )
    assert r_up.status_code == 200
    up = r_up.json()
    assert up["agregados"] == 3
    assert up["notas_agregadas"] == 2
    guardado = repo.obtener("an-aut-1")
    assert len(guardado.gestion_pagos.tramites[0].relacion_almacen.notas) == 2

    # 5. Re-subir exactamente la misma factura: deduplicación por huella (no duplica)
    r_dup = cliente.post(
        f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/documentos?rol=factura_fv",
        files=[("archivos", ("Factura_copia.pdf", pdf_fv, "application/pdf"))],
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["agregados"] == 0
    assert len(r_dup.json()["ya_cargados"]) == 1

    # 6. Descargar paquete completo (.zip) y validar estructura y orden
    r_zip = cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/paquete.zip")
    assert r_zip.status_code == 200
    assert r_zip.headers["X-Es-Borrador"] == "1"
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        nombres = zf.namelist()
        assert any(n.startswith("FV_") and n.endswith(".pdf") for n in nombres)
        assert any(n.startswith("GF_") and n.endswith(".pdf") for n in nombres)
        assert any(n.startswith("GC_") and n.endswith(".pdf") for n in nombres)
        assert any(n.startswith("GRF-F-089_") and n.endswith(".docx") for n in nombres)
        assert any(n.startswith("Correo_Autorizacion_") and n.endswith(".docx") for n in nombres)
        assert any(n.startswith("Correo_Autorizacion_") and n.endswith(".txt") for n in nombres)
        assert "LEAME_Estado_Paquete.txt" in nombres

        gf_nombre = next(n for n in nombres if n.startswith("GF_"))
        lector_gf = PdfReader(io.BytesIO(zf.read(gf_nombre)))
        # Orden GF: primero RP SIIF, luego copia de Factura FV
        assert len(lector_gf.pages) == 2
        assert "399326" in lector_gf.pages[0].extract_text()
        assert "FV 123" in lector_gf.pages[1].extract_text()

    # 7. Descargas individuales
    assert cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/fv").status_code == 200
    assert cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/gf").status_code == 200
    assert cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/gc").status_code == 200
    assert cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/grf-f-089").status_code == 200
    assert cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/correo-docx").status_code == 200
    assert cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/correo-txt").status_code == 200
    assert cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/noexiste").status_code == 404
    assert cliente.post(
        f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/documentos?rol=invalido",
        files=[("archivos", ("x.pdf", pdf_fv, "application/pdf"))],
    ).status_code == 400


def test_pdf_combinado_se_reparte_en_fv_gf_y_gc_sin_mezclar(tmp_path) -> None:
    cliente, _, _ = _crear_app(tmp_path)
    pago_id = cliente.post("/api/analisis/an-aut-1/autorizacion-pago/iniciar").json()["pago_id"]

    pdf_combinado = _pdf_con_texto([
        "GCCON-F-031 V05 INFORME DE SUPERVISION Contrato CO1.PCCNTR.10228698",
        "CONTRALORIA GENERAL DE LA REPUBLICA SIBOR NO SE ENCUENTRA REPORTADO",
        "PROCURADURIA GENERAL DE LA NACION SIRI NO REGISTRA SANCIONES",
        "REGISTRO PRESUPUESTAL DEL COMPROMISO Numero: 399326",
        "FORMULARIO DEL REGISTRO UNICO TRIBUTARIO DIAN",
        "FACTURA ELECTRONICA DE VENTA No. FV 123 CUFE abc123",
    ])
    r = cliente.post(
        f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/documentos",
        files=[("archivos", ("paquete_combinado.pdf", pdf_combinado, "application/pdf"))],
    )
    assert r.status_code == 200
    roles_cubiertos = {i["definicion"]["rol"] for i in r.json()["diagnostico"]["cubiertos"]}
    assert {
        "gccon_f_031",
        "ant_fiscal",
        "ant_disciplinario",
        "rp_siif",
        "rut",
        "factura_fv",
        "factura_gf",
    } <= roles_cubiertos

    # Verificar orden exacto en GC: GCCON-F-031 -> Contraloría -> Procuraduría
    r_gc = cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/gc")
    assert r_gc.status_code == 200
    gc = PdfReader(io.BytesIO(r_gc.content))
    assert len(gc.pages) == 3
    assert "GCCON-F-031" in gc.pages[0].extract_text()
    assert "SIBOR" in gc.pages[1].extract_text()
    assert "SIRI" in gc.pages[2].extract_text()

    # Verificar orden exacto en GF: RP -> RUT -> Factura
    r_gf = cliente.get(f"/api/analisis/an-aut-1/autorizacion-pago/{pago_id}/descargar/gf")
    assert r_gf.status_code == 200
    gf = PdfReader(io.BytesIO(r_gf.content))
    assert len(gf.pages) == 3
    assert "399326" in gf.pages[0].extract_text()
    assert "TRIBUTARIO" in gf.pages[1].extract_text()
    assert "FV 123" in gf.pages[2].extract_text()

