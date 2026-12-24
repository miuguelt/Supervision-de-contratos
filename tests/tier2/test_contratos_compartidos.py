"""Pruebas Tier 2 de contratos compartidos, preflight SHA-256, caché y concurrencia (ADR-016)."""

from __future__ import annotations

import hashlib
import io
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.dominio.modelos import Campo, DocumentoExpediente, Expediente, InformeSupervision, TipoDocumento
from app.puertos.repositorio import AnalisisGuardado, ConflictoVersion, EntradaIndiceDocumento
from app.servicios.acceso_compartido import clasificar_con_cache
from app.servicios.extraccion_campos import DocumentoClasificado
from app.puertos.extraccion import DocumentoLeido
from tests.tier2.test_regresion_auditoria import _contrato, servidor  # noqa: F401
from tests.tier2.test_seguridad_y_usuarios import _iniciar_sesion, entorno_seguro  # noqa: F401

pytestmark = pytest.mark.tier2

PROCESO = "MC-RS-CGAO-777-2026"


def _xml(texto: str) -> bytes:
    return f"<nota>{texto}</nota>".encode()


def _sha(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def _carta(proceso: str) -> bytes:
    from docx import Document

    documento = Document()
    documento.add_paragraph("CARTA DE ACEPTACIÓN DE OFERTA")
    documento.add_paragraph(f"Proceso No. {proceso}")
    salida = io.BytesIO()
    documento.save(salida)
    return salida.getvalue()


def _partes(archivos: dict[str, bytes]):
    return [("archivos", (n, c, "application/octet-stream")) for n, c in archivos.items()]


def test_preflight_vincula_prueba_fuerte_y_no_reenvia_repetidos(entorno_seguro) -> None:  # noqa: F811
    main = entorno_seguro
    doc_a = _carta(PROCESO)
    doc_b = _xml("anexo-b")
    doc_c = _xml("anexo-c-nuevo")

    with TestClient(main.aplicacion) as sup_a, TestClient(main.aplicacion) as sup_b:
        _iniciar_sesion(sup_a, "code_sup_a")
        _iniciar_sesion(sup_b, "code_sup_b")

        carga = sup_a.post(
            "/api/expedientes", files=_partes({"carta.docx": doc_a, "b.xml": doc_b})
        )
        assert carga.status_code == 200, carga.text
        clave = carga.json()["analisis"]

        # Preflight completo: no necesita subir nada y vincula a sup_b
        pre_full = sup_b.post(
            "/api/expedientes/preflight",
            json={
                "numero_proceso": PROCESO,
                "archivos": [
                    {"nombre": "carta.docx", "tamano_bytes": len(doc_a), "sha256": _sha(doc_a)},
                    {"nombre": "b.xml", "tamano_bytes": len(doc_b), "sha256": _sha(doc_b)},
                ],
            },
        )
        assert pre_full.status_code == 200, pre_full.text
        datos_full = pre_full.json()
        assert datos_full["estado"] == "existente_completo"
        assert datos_full["analisis"] == clave
        assert datos_full["vinculado"] is True
        assert datos_full["faltantes"] == []

        # Ahora sup_b ve el contrato en su listado como colaborador
        listado_b = sup_b.get("/api/analisis").json()["analisis"]
        assert len(listado_b) == 1
        assert listado_b[0]["identificador"] == clave
        assert listado_b[0]["rol_acceso"] == "colaborador"
        assert listado_b[0]["total_colaboradores"] == 2

        # Preflight parcial: indica únicamente el archivo faltante
        pre_parcial = sup_b.post(
            "/api/expedientes/preflight",
            json={
                "numero_proceso": PROCESO,
                "archivos": [
                    {"nombre": "carta.docx", "tamano_bytes": len(doc_a), "sha256": _sha(doc_a)},
                    {"nombre": "c.xml", "tamano_bytes": len(doc_c), "sha256": _sha(doc_c)},
                ],
            },
        )
        assert pre_parcial.status_code == 200
        assert pre_parcial.json()["estado"] == "existente_parcial"
        assert pre_parcial.json()["faltantes"] == ["c.xml"]


def test_coincidencia_debil_crea_solicitud_y_propietario_aprueba(entorno_seguro) -> None:  # noqa: F811
    main = entorno_seguro
    doc_a = _xml("doc-1")
    doc_b = _xml("doc-2")
    doc_c = _xml("doc-3")

    with TestClient(main.aplicacion) as sup_a, TestClient(main.aplicacion) as sup_b:
        _iniciar_sesion(sup_a, "code_sup_a")
        _iniciar_sesion(sup_b, "code_sup_b")

        carga = sup_a.post(
            "/api/expedientes",
            files=_partes({"a.xml": doc_a, "b.xml": doc_b, "c.xml": doc_c}),
        )
        assert carga.status_code == 200
        clave = carga.json()["analisis"]

        # sup_b sube solo 1 de los 3 archivos (prueba débil) -> NO revela el contrato
        subida_b = sup_b.post("/api/expedientes", files=_partes({"a.xml": doc_a}))
        assert subida_b.status_code == 200
        body_b = subida_b.json()
        assert body_b["solicitud_creada"] is True
        assert body_b["analisis"] == ""
        solicitud_id = body_b["solicitud_id"]

        # sup_b aún no puede leer el contrato ajeno
        assert sup_b.get(f"/api/analisis/{clave}").status_code == 403

        # sup_a (propietario) ve la solicitud pendiente y la aprueba
        pendientes = sup_a.get("/api/solicitudes-acceso").json()["solicitudes"]
        assert len(pendientes) == 1
        assert pendientes[0]["identificador"] == solicitud_id

        resuelta = sup_a.post(
            f"/api/solicitudes-acceso/{solicitud_id}/resolver",
            json={"estado": "aprobada"},
        )
        assert resuelta.status_code == 200
        assert resuelta.json()["estado"] == "aprobada"

        # Ahora sup_b puede leer y editar, pero NO eliminar el contrato ni retirar colaboradores
        detalle_b = sup_b.get(f"/api/analisis/{clave}")
        assert detalle_b.status_code == 200
        informe = detalle_b.json()["informe"]
        informe["observaciones"] = "Revisado por colaborador B"
        edicion_b = sup_b.put(
            f"/api/analisis/{clave}/informe",
            json={"informe": informe, "version_esperada": detalle_b.json()["version"]},
        )
        assert edicion_b.status_code == 200, edicion_b.text
        assert edicion_b.json()["version"] > detalle_b.json()["version"]

        assert sup_b.delete(f"/api/analisis/{clave}").status_code == 403
        colabs = sup_a.get(f"/api/analisis/{clave}/colaboradores").json()["colaboradores"]
        assert len(colabs) == 1
        assert sup_b.delete(
            f"/api/analisis/{clave}/colaboradores/{colabs[0]['usuario_id']}"
        ).status_code == 403


def test_version_desactualizada_devuelve_conflicto_409(entorno_seguro) -> None:  # noqa: F811
    main = entorno_seguro
    with TestClient(main.aplicacion) as sup_a:
        _iniciar_sesion(sup_a, "code_sup_a")
        carga = sup_a.post("/api/expedientes", files=_partes({"a.xml": _xml("uno")}))
        clave = carga.json()["analisis"]
        detalle = sup_a.get(f"/api/analisis/{clave}").json()
        ver_inicial = detalle["version"]

        ok = sup_a.put(
            f"/api/analisis/{clave}/informe",
            json={"informe": detalle["informe"], "version_esperada": ver_inicial},
        )
        assert ok.status_code == 200
        assert ok.json()["version"] == ver_inicial + 1

        # Guardar de nuevo con la versión vieja => 409 Conflict
        conflicto = sup_a.put(
            f"/api/analisis/{clave}/informe",
            json={"informe": detalle["informe"], "version_esperada": ver_inicial},
        )
        assert conflicto.status_code == 409
        assert "Otro colaborador" in conflicto.json()["detail"]


def test_cache_lectura_persistente_evita_releer_el_mismo_sha256(servidor, tmp_path) -> None:  # noqa: F811
    repo, _ = servidor._repositorio()
    archivo = tmp_path / "prueba.xml"
    archivo.write_bytes(_xml("contenido-cacheable"))
    llamadas = {"n": 0}

    def clasificar_falso(rutas, _tipos=None):
        llamadas["n"] += 1
        return tuple(
            DocumentoClasificado(
                DocumentoLeido(
                    nombre="prueba.xml",
                    paginas=("Pagina 1 texto",),
                    ruta=r,
                ),
                TipoDocumento.ESTUDIOS_PREVIOS,
                "GCCON-F-001",
            )
            for r in rutas
        )

    primera = clasificar_con_cache(repo, (str(archivo),), clasificar_fn=clasificar_falso)
    segunda = clasificar_con_cache(repo, (str(archivo),), clasificar_fn=clasificar_falso)
    assert llamadas["n"] == 1
    assert primera[0].tipo is TipoDocumento.ESTUDIOS_PREVIOS
    assert segunda[0].tipo is TipoDocumento.ESTUDIOS_PREVIOS
    assert segunda[0].documento.paginas == ("Pagina 1 texto",)


def test_fusionar_duplicados_conserva_principal_une_colaboradores_y_archiva(servidor) -> None:  # noqa: F811
    repo, _ = servidor._repositorio()
    ahora = datetime.now(timezone.utc)
    # Insertar manualmente dos contratos con el mismo numero_proceso en SQLite (simulando base previa)
    a1 = AnalisisGuardado(
        identificador="",
        numero_proceso=PROCESO,
        objeto="Inicial",
        creado=ahora,
        actualizado=ahora,
        expediente=Expediente(
            numero_proceso=PROCESO,
            documentos=(DocumentoExpediente("a.xml", TipoDocumento.DESCONOCIDO, 1),),
        ),
        informe=InformeSupervision(),
        metadatos={"estado": "cargado", "carpeta": "c1"},
        usuario_id="u-1",
    )
    id1 = repo.guardar(a1)
    # Segunda fila creada vía SQL directo para simular duplicado previo a la migración
    import sqlite3
    import json
    from contextlib import closing
    from app.adaptadores.serializacion import a_dict

    id2 = "dup-2-id"
    exp2 = Expediente(
        numero_proceso=PROCESO,
        documentos=(
            DocumentoExpediente("a.xml", TipoDocumento.ESTUDIOS_PREVIOS, 2),
            DocumentoExpediente("b.xml", TipoDocumento.CDP, 1),
        ),
    )
    inf2 = InformeSupervision(numero_contrato=Campo("CO1.PCCNTR.9999"))
    with closing(repo._conectar()) as con:
        with con:
            con.execute(
                """
                INSERT INTO analisis (
                    id, usuario_id, numero_proceso, objeto, estado, carpeta, creado,
                    actualizado, expediente, informe, hallazgos, sintesis, metadatos,
                    bitacora, verificacion_entrega, token_entrega, gestion_pagos, version
                )
                VALUES (?, ?, ?, ?, 'analizado', 'c2', ?, ?, ?, ?, '[]', '', '{}', '{}', '{}', '', '{}', 1)
                """,
                (
                    id2,
                    "u-2",
                    PROCESO,
                    "Completo",
                    ahora.isoformat(),
                    ahora.isoformat(),
                    json.dumps(a_dict(exp2)),
                    json.dumps(a_dict(inf2)),
                ),
            )
    repo.registrar_documentos_indice(
        id1,
        (EntradaIndiceDocumento(id1, "h1" * 32, "a.xml", "a.xml", 10, "desconocido", "u-1"),),
    )
    repo.registrar_documentos_indice(
        id2,
        (EntradaIndiceDocumento(id2, "h2" * 32, "b.xml", "b.xml", 20, "cdp", "u-2"),),
    )

    res = repo.fusionar_duplicados()
    assert res.grupos_procesados == 1
    assert res.duplicados_archivados == 1
    # El más completo (id2) queda como principal y u-1 queda vinculado como colaborador
    activos = repo.listar(limite=50)
    assert [f.identificador for f in activos] == [id2]
    assert repo.usuario_tiene_acceso(id2, "u-1") is True
    assert repo.usuario_tiene_acceso(id2, "u-2") is True
    # El índice de documentos de id1 pasó a id2
    encontrados = repo.buscar_contratos_por_sha256(["h1" * 32])
    assert len(encontrados) == 1
    assert encontrados[0]["identificador"] == id2
    # Y existe rastro en auditoría
    assert any(e.accion == "fusionar_duplicado" for e in repo.listar_auditoria())
