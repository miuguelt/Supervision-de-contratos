"""Tier 2 — API, persistencia, evidencias, ZIP, acta Word y enlace público de entregas."""

from __future__ import annotations

import importlib
import io
import os
import re
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from docx import Document
from PIL import Image
from fastapi.testclient import TestClient

from app.adaptadores.repositorio_memoria import RepositorioMemoria
from app.adaptadores.repositorio_sqlite import RepositorioSqlite
from app.dominio.entrega_elementos import sincronizar_elementos_desde_expediente
from app.dominio.modelos import Expediente, InformeSupervision, ItemPrecio, VerificacionEntrega
from app.puertos.repositorio import AnalisisGuardado
from app.servicios.ingesta import Expedientes
from app.servicios.respaldos import ServicioRespaldos

pytestmark = pytest.mark.tier2


def _imagen_png_bytes(ancho: int = 2000, alto: int = 1200, modo: str = "RGBA") -> bytes:
    buf = io.BytesIO()
    img = Image.new(modo, (ancho, alto), (31, 111, 139, 255) if modo == "RGBA" else (31, 111, 139))
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def entorno_api(tmp_path):
    almacen = tmp_path / "almacen"
    datos = tmp_path / "datos"
    respaldos = tmp_path / "respaldos"
    claves = (
        "SUPERVISION_ALMACEN",
        "SUPERVISION_SQLITE_RUTA",
        "SUPERVISION_RESPALDOS",
        "SUPERVISION_MOTOR_BD",
        "SUPERVISION_FUENTES_HABILITADAS",
        "SUPERVISION_IA_PROVEEDOR",
        "SUPERVISION_PG_PUERTO",
        "SUPERVISION_AUTH_OBLIGATORIA",
    )
    anteriores = {k: os.environ.get(k) for k in claves}
    os.environ["SUPERVISION_ALMACEN"] = str(almacen)
    os.environ["SUPERVISION_SQLITE_RUTA"] = str(datos / "supervision.db")
    os.environ["SUPERVISION_RESPALDOS"] = str(respaldos)
    os.environ["SUPERVISION_MOTOR_BD"] = "sqlite"
    os.environ["SUPERVISION_FUENTES_HABILITADAS"] = ""
    os.environ["SUPERVISION_IA_PROVEEDOR"] = "ninguno"
    os.environ["SUPERVISION_PG_PUERTO"] = "1"
    os.environ["SUPERVISION_AUTH_OBLIGATORIA"] = "false"

    from app import config, main

    importlib.reload(config)
    importlib.reload(main)

    with TestClient(main.aplicacion) as client:
        yield client, main

    for k, v in anteriores.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    importlib.reload(config)
    importlib.reload(main)


def _sembrar_contrato(main_mod) -> str:
    ahora = datetime.now(timezone.utc)
    exp = Expediente(
        numero_proceso="MC-RS-CGAO-099-2026",
        numero_contrato="CO1.PCCNTR.999999",
        objeto="Adquisición de equipos de laboratorio",
        adjudicatario="Proveedor CGAO S.A.S.",
        items=(
            ItemPrecio(numero=1, descripcion="Microscopio óptico", unidad="UND", cantidad=Decimal("2")),
            ItemPrecio(numero=2, descripcion="Balanza analítica", unidad="UND", cantidad=Decimal("1")),
        ),
    )
    analisis = AnalisisGuardado(
        identificador="",
        numero_proceso=exp.numero_proceso,
        objeto=exp.objeto,
        creado=ahora,
        actualizado=ahora,
        expediente=exp,
        informe=InformeSupervision(),
        metadatos={"carpeta": main_mod.expedientes.crear(), "estado": "analizado"},
    )
    repo, _ = main_mod._repositorio()
    return repo.guardar(analisis)


def test_flujo_completo_entrega_supervisor_y_enlace_publico(entorno_api) -> None:
    cliente, main_mod = entorno_api
    clave = _sembrar_contrato(main_mod)

    # 1. Carga inicial sincronizada desde ítems del contrato
    resp = cliente.get(f"/api/analisis/{clave}/entrega")
    assert resp.status_code == 200
    datos = resp.json()
    assert datos["resumen"]["total"] == 2
    assert datos["verificacion"]["elementos"][0]["descripcion"] == "Microscopio óptico"

    # 2. Agregar elemento manual
    resp_add = cliente.post(
        f"/api/analisis/{clave}/entrega/elementos",
        json={"descripcion": "Manual de operación impreso", "unidad": "DOC", "cantidad_contratada": "1"},
    )
    assert resp_add.status_code == 200
    elementos = resp_add.json()["verificacion"]["elementos"]
    assert len(elementos) == 3
    manual_id = elementos[-1]["identificador"]

    # 3. Editar elemento manual
    resp_edit = cliente.put(
        f"/api/analisis/{clave}/entrega/elementos/{manual_id}",
        json={"descripcion": "Manual de operación y garantía", "unidad": "DOC", "cantidad_contratada": "2"},
    )
    assert resp_edit.status_code == 200
    assert resp_edit.json()["verificacion"]["elementos"][-1]["descripcion"] == "Manual de operación y garantía"

    # 4. Chulear elemento 1 desde supervisor y subir foto RGBA grande (debe optimizarse a JPEG <= 1600 px)
    elem1_id = elementos[0]["identificador"]
    resp_check = cliente.patch(
        f"/api/analisis/{clave}/entrega/elementos/{elem1_id}/verificar",
        json={"estado": "recibido", "observacion": "Recibido en laboratorio"},
    )
    assert resp_check.status_code == 200
    assert resp_check.json()["resumen"]["recibidos"] == 1

    foto_bytes = _imagen_png_bytes(2200, 1400, "RGBA")
    resp_foto = cliente.post(
        f"/api/analisis/{clave}/entrega/elementos/{elem1_id}/evidencias",
        files=[("archivos", ("camara.png", foto_bytes, "image/png"))],
    )
    assert resp_foto.status_code == 200
    ev1 = resp_foto.json()["verificacion"]["elementos"][0]["evidencias"][0]
    assert ev1["tipo_mime"] == "image/jpeg"
    assert ev1["tamano_bytes"] < len(foto_bytes)

    # 5. Activar enlace público
    resp_link = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace",
        json={"activo": True},
    )
    assert resp_link.status_code == 200
    token = resp_link.json()["verificacion"]["token_publico"]
    assert token

    # 6. Acceder por ruta pública sin sesión incluso con auth_obligatoria=True
    main_mod.CONFIGURACION.auth_obligatoria = True
    try:
        resp_html = cliente.get(f"/verificar/{token}")
        assert resp_html.status_code == 200
        assert "Verificación de entrega" in resp_html.text

        resp_pub = cliente.get(f"/api/publico/entregas/{token}")
        assert resp_pub.status_code == 200
        assert "token_publico" not in resp_pub.json()["verificacion"]

        # Sin nombre falla con 400
        elem2_id = elementos[1]["identificador"]
        resp_sin_nombre = cliente.patch(
            f"/api/publico/entregas/{token}/elementos/{elem2_id}/verificar",
            json={"estado": "recibido", "verificado_por": ""},
        )
        assert resp_sin_nombre.status_code == 400

        # Con nombre registra verificación pública y foto pública
        resp_pub_ok = cliente.patch(
            f"/api/publico/entregas/{token}/elementos/{elem2_id}/verificar",
            json={"cantidad_recibida": "1", "observacion": "Balanza calibrada", "verificado_por": "Laura Almacén"},
        )
        assert resp_pub_ok.status_code == 200
        elem2_actual = resp_pub_ok.json()["verificacion"]["elementos"][1]
        assert elem2_actual["estado"] == "recibido"
        assert elem2_actual["via_publica"] is True
        assert elem2_actual["verificado_por"] == "Laura Almacén"

        resp_pub_foto = cliente.post(
            f"/api/publico/entregas/{token}/elementos/{elem2_id}/evidencias",
            data={"subido_por": "Laura Almacén"},
            files=[("archivos", ("balanza.png", _imagen_png_bytes(800, 600, "RGB"), "image/png"))],
        )
        assert resp_pub_foto.status_code == 200
        archivo_ev2 = resp_pub_foto.json()["verificacion"]["elementos"][1]["evidencias"][0]["archivo"]

        resp_img_pub = cliente.get(f"/api/publico/entregas/{token}/evidencias/{archivo_ev2}")
        assert resp_img_pub.status_code == 200
        assert resp_img_pub.headers["content-type"] == "image/jpeg"
    finally:
        main_mod.CONFIGURACION.auth_obligatoria = False

    # 7. Regenerar enlace invalida el anterior
    resp_regen = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace",
        json={"activo": True, "regenerar": True},
    )
    assert resp_regen.status_code == 200
    nuevo_token = resp_regen.json()["verificacion"]["token_publico"]
    assert nuevo_token != token
    assert cliente.get(f"/api/publico/entregas/{token}").status_code == 404
    assert cliente.get(f"/api/publico/entregas/{nuevo_token}").status_code == 200

    # 8. Descargar ZIP de evidencias y Acta Word
    resp_zip = cliente.get(f"/api/analisis/{clave}/entrega/evidencias.zip")
    assert resp_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp_zip.content)) as zf:
        nombres = zf.namelist()
        assert "resumen_entrega.json" in nombres
        assert any(n.startswith("evidencias/01_") for n in nombres)
        assert any(n.startswith("evidencias/02_") for n in nombres)

    resp_docx = cliente.get(f"/api/analisis/{clave}/entrega/acta.docx")
    assert resp_docx.status_code == 200
    doc = Document(io.BytesIO(resp_docx.content))
    texto_doc = "\n".join(p.text for p in doc.paragraphs)
    assert "Acta de verificación de entrega" in texto_doc
    assert len(doc.inline_shapes) == 2

    # 9. Cerrar recepción bloquea ediciones y reabrir las permite
    resp_cerrar = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace",
        json={"cerrada": True},
    )
    assert resp_cerrar.status_code == 200
    assert resp_cerrar.json()["verificacion"]["cerrada"] is True
    assert (
        cliente.patch(
            f"/api/publico/entregas/{nuevo_token}/elementos/{elem1_id}/verificar",
            json={"estado": "pendiente", "verificado_por": "Intruso"},
        ).status_code
        == 409
    )

    cliente.post(f"/api/analisis/{clave}/entrega/enlace", json={"cerrada": False})
    resp_del_ev = cliente.delete(
        f"/api/analisis/{clave}/entrega/elementos/{elem1_id}/evidencias/{ev1['identificador']}"
    )
    assert resp_del_ev.status_code == 200
    assert len(resp_del_ev.json()["verificacion"]["elementos"][0]["evidencias"]) == 0

    resp_del_elem = cliente.delete(f"/api/analisis/{clave}/entrega/elementos/{manual_id}")
    assert resp_del_elem.status_code == 200
    assert len(resp_del_elem.json()["verificacion"]["elementos"]) == 2


def test_persistencia_sqlite_memoria_y_respaldos_con_entrega(tmp_path) -> None:
    ruta_db = tmp_path / "datos" / "test.db"
    sqlite_repo = RepositorioSqlite(str(ruta_db))
    sqlite_repo.preparar()
    mem_repo = RepositorioMemoria()

    ahora = datetime.now(timezone.utc)
    exp = Expediente(
        numero_proceso="PROC-ENT-001",
        items=(ItemPrecio(numero=1, descripcion="Teclado USB", unidad="UND", cantidad=Decimal("5")),),
    )
    verif = sincronizar_elementos_desde_expediente(VerificacionEntrega(), exp, ahora=ahora)
    verif = verif.__class__(
        elementos=verif.elementos,
        token_publico="token-respaldo-123",
        enlace_publico_activo=True,
    )
    analisis = AnalisisGuardado(
        identificador="",
        numero_proceso=exp.numero_proceso,
        objeto="Compra periféricos",
        creado=ahora,
        actualizado=ahora,
        expediente=exp,
        informe=InformeSupervision(),
        verificacion_entrega=verif,
        metadatos={"carpeta": "proc-ent"},
    )

    clave_sql = sqlite_repo.guardar(analisis)
    recuperado_sql = sqlite_repo.obtener_por_token_entrega("token-respaldo-123")
    assert recuperado_sql is not None
    assert recuperado_sql.identificador == clave_sql
    assert recuperado_sql.verificacion_entrega.elementos[0].descripcion == "Teclado USB"

    mem_repo.guardar(analisis)
    recuperado_mem = mem_repo.obtener_por_token_entrega("token-respaldo-123")
    assert recuperado_mem is not None

    exps = Expedientes(raiz=str(tmp_path / "almacen"))
    carpeta = exps.crear()
    os.makedirs(os.path.join(exps.ruta(carpeta), "entregas"), exist_ok=True)
    with open(os.path.join(exps.ruta(carpeta), "entregas", "foto.jpg"), "wb") as f:
        f.write(b"jpg-falso")
    analisis.metadatos["carpeta"] = carpeta
    sqlite_repo.guardar(analisis)

    respaldos = ServicioRespaldos(raiz=str(tmp_path / "respaldos"))
    paquete = respaldos.exportar_zip_contrato(analisis, exps.ruta(carpeta))
    assert isinstance(paquete, bytes)
    with zipfile.ZipFile(io.BytesIO(paquete)) as zf:
        assert "entregas/foto.jpg" in zf.namelist()

    # Restauración en repositorio y almacén limpios
    repo_restaurado = RepositorioSqlite(str(tmp_path / "datos" / "restaurado.db"))
    repo_restaurado.preparar()
    exps_restaurado = Expedientes(raiz=str(tmp_path / "almacen_restaurado"))
    res_rest = respaldos.restaurar_zip(paquete, repo_restaurado, exps_restaurado)
    assert res_rest["tipo"] == "contrato"
    restaurado = repo_restaurado.obtener_por_token_entrega("token-respaldo-123")
    assert restaurado is not None
    assert restaurado.verificacion_entrega.elementos[0].descripcion == "Teclado USB"
    assert os.path.isfile(os.path.join(exps_restaurado.ruta(res_rest["carpeta"]), "entregas", "foto.jpg"))


def _firma_png_data_url() -> str:
    import base64

    buf = io.BytesIO()
    Image.new("RGBA", (240, 90), (255, 255, 255, 0)).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def test_recibidas_parciales_qr_firmas_y_reportes_imprimibles(entorno_api) -> None:
    cliente, main_mod = entorno_api
    clave = _sembrar_contrato(main_mod)

    # 1. Activar enlace público y validar código QR SVG sin conexión externa
    resp_qr_antes = cliente.get(f"/api/analisis/{clave}/entrega/qr.svg")
    assert resp_qr_antes.status_code == 404

    resp_link = cliente.post(f"/api/analisis/{clave}/entrega/enlace", json={"activo": True})
    assert resp_link.status_code == 200
    token = resp_link.json()["verificacion"]["token_publico"]

    resp_qr = cliente.get(f"/api/analisis/{clave}/entrega/qr.svg")
    assert resp_qr.status_code == 200
    assert "image/svg+xml" in resp_qr.headers["content-type"]
    assert "<svg" in resp_qr.text

    # 2. Cargar elementos y registrar Recibida #1 parcial desde el enlace público (con auth_obligatoria=True)
    main_mod.CONFIGURACION.auth_obligatoria = True
    try:
        datos_pub = cliente.get(f"/api/publico/entregas/{token}").json()
        elem1_id = datos_pub["verificacion"]["elementos"][0]["identificador"]  # Microscopio x2
        elem2_id = datos_pub["verificacion"]["elementos"][1]["identificador"]  # Balanza x1

        # Guardar cabecera opcional de recibida #1
        resp_cab = cliente.post(
            f"/api/publico/entregas/{token}/recibidas",
            json={
                "recibido_por": "Laura Almacén",
                "entregado_por": "Pedro Transportador",
                "numero_remision": "REM-001",
                "observacion": "Entrega parcial inicial",
            },
        )
        assert resp_cab.status_code == 200
        rec1_id = resp_cab.json()["recibida_activa_id"]
        assert rec1_id

        # Recibir 1 de 2 microscopios
        resp_p1 = cliente.patch(
            f"/api/publico/entregas/{token}/recibidas/partida",
            json={
                "elemento_id": elem1_id,
                "cantidad": "1",
                "observacion": "Primer microscopio",
                "verificado_por": "Laura Almacén",
            },
        )
        assert resp_p1.status_code == 200
        assert resp_p1.json()["verificacion"]["elementos"][0]["estado"] == "parcial"

        # Subir dos fotos al elemento 1 dentro de Recibida #1 y borrar una borrosa
        resp_f1 = cliente.post(
            f"/api/publico/entregas/{token}/elementos/{elem1_id}/evidencias",
            data={"subido_por": "Laura Almacén"},
            files=[
                ("archivos", ("toma1.png", _imagen_png_bytes(800, 600, "RGB"), "image/png")),
                ("archivos", ("toma2.png", _imagen_png_bytes(800, 600, "RGB"), "image/png")),
            ],
        )
        assert resp_f1.status_code == 200
        evs_elem1 = resp_f1.json()["verificacion"]["elementos"][0]["evidencias"]
        assert len(evs_elem1) == 2

        resp_del_borrosa = cliente.delete(
            f"/api/publico/entregas/{token}/elementos/{elem1_id}/evidencias/{evs_elem1[0]['identificador']}"
        )
        assert resp_del_borrosa.status_code == 200
        assert len(resp_del_borrosa.json()["verificacion"]["elementos"][0]["evidencias"]) == 1
        ev_conservada_id = resp_del_borrosa.json()["verificacion"]["elementos"][0]["evidencias"][0]["identificador"]

        # Finalizar Recibida #1 con firmas táctiles PNG
        firma_url = _firma_png_data_url()
        resp_fin1 = cliente.post(
            f"/api/publico/entregas/{token}/recibidas/finalizar",
            json={
                "recibido_por": "Laura Almacén",
                "entregado_por": "Pedro Transportador",
                "numero_remision": "REM-001",
                "firma_recibe_data_url": firma_url,
                "firma_entrega_data_url": firma_url,
            },
        )
        assert resp_fin1.status_code == 200
        assert resp_fin1.json()["resumen"]["total_recibidas"] == 1
        rec1_fin = resp_fin1.json()["verificacion"]["recibidas"][0]
        assert rec1_fin["firma_recibe_archivo"].endswith(".png")
        assert rec1_fin["firma_entrega_archivo"].endswith(".png")

        # Ya finalizada, no se puede borrar la foto desde el enlace público
        assert (
            cliente.delete(
                f"/api/publico/entregas/{token}/elementos/{elem1_id}/evidencias/{ev_conservada_id}"
            ).status_code
            == 409
        )

        # La firma es accesible por el endpoint público de evidencias
        assert (
            cliente.get(
                f"/api/publico/entregas/{token}/evidencias/{rec1_fin['firma_recibe_archivo']}"
            ).status_code
            == 200
        )

        # Reporte HTML imprimible público (por recibida y acumulado)
        rep_pub_r1 = cliente.get(f"/verificar/{token}/reporte?recibida_id={rec1_id}")
        assert rep_pub_r1.status_code == 200
        assert "Reporte de recibida #1" in rep_pub_r1.text
        assert rec1_fin["firma_recibe_archivo"] in rep_pub_r1.text

        # 3. Recibida #2 completando el microscopio restante + balanza
        # Intentar exceder sin confirmar devuelve 409
        assert (
            cliente.patch(
                f"/api/publico/entregas/{token}/recibidas/partida",
                json={"elemento_id": elem1_id, "cantidad": "2", "verificado_por": "Laura Almacén"},
            ).status_code
            == 409
        )
        assert (
            cliente.patch(
                f"/api/publico/entregas/{token}/recibidas/partida",
                json={"elemento_id": elem1_id, "cantidad": "1", "verificado_por": "Laura Almacén"},
            ).status_code
            == 200
        )
        assert (
            cliente.patch(
                f"/api/publico/entregas/{token}/recibidas/partida",
                json={"elemento_id": elem2_id, "cantidad": "1", "verificado_por": "Laura Almacén"},
            ).status_code
            == 200
        )
        resp_fin2 = cliente.post(
            f"/api/publico/entregas/{token}/recibidas/finalizar",
            json={"recibido_por": "Laura Almacén"},
        )
        assert resp_fin2.status_code == 200
        assert resp_fin2.json()["resumen"]["recibidos"] == 2
        assert resp_fin2.json()["resumen"]["porcentaje"] == 100
        rec2_id = resp_fin2.json()["verificacion"]["recibidas"][1]["identificador"]
    finally:
        main_mod.CONFIGURACION.auth_obligatoria = False

    # 4. Reporte HTML y Acta Word del supervisor (por recibida, acumulada y sin fotos)
    rep_sup = cliente.get(f"/api/analisis/{clave}/entrega/reporte")
    assert rep_sup.status_code == 200
    assert "Reporte acumulado de verificación de entrega" in rep_sup.text
    assert "Recibida #1" in rep_sup.text
    assert "Recibida #2" in rep_sup.text

    docx_r1 = cliente.get(
        f"/api/analisis/{clave}/entrega/acta.docx?recibida_id={rec1_id}&incluir_fotos=true"
    )
    assert docx_r1.status_code == 200
    doc_r1 = Document(io.BytesIO(docx_r1.content))
    assert any("Acta de recibida #1" in p.text for p in doc_r1.paragraphs)
    assert len(doc_r1.inline_shapes) >= 3  # 1 foto + 2 firmas incrustadas

    docx_sin_fotos = cliente.get(
        f"/api/analisis/{clave}/entrega/acta.docx?incluir_fotos=false"
    )
    assert docx_sin_fotos.status_code == 200

    # 5. Supervisor reabre y anula Recibida #2 -> acumulado vuelve a 1/2 parcial
    assert (
        cliente.post(f"/api/analisis/{clave}/entrega/recibidas/{rec2_id}/reabrir").status_code
        == 200
    )
    resp_anular = cliente.post(
        f"/api/analisis/{clave}/entrega/recibidas/{rec2_id}/anular",
        json={"motivo": "Ingreso duplicado"},
    )
    assert resp_anular.status_code == 200
    assert resp_anular.json()["verificacion"]["elementos"][0]["cantidad_recibida"] == "1"
    assert resp_anular.json()["verificacion"]["elementos"][0]["estado"] == "parcial"


def test_evidencia_imagen_sin_extension_y_rechazo_heic_invalido(entorno_api) -> None:
    cliente, main_mod = entorno_api
    clave = _sembrar_contrato(main_mod)

    assert cliente.get(f"/api/analisis/{clave}/entrega").status_code == 200
    resp_enlace = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace",
        json={"activo": True},
    )
    assert resp_enlace.status_code == 200
    token = resp_enlace.json()["verificacion"]["token_publico"]
    elem_id = resp_enlace.json()["verificacion"]["elementos"][0]["identificador"]

    # Imagen PNG válida enviada sin extensión ni Content-Type de imagen
    png_crudo = _imagen_png_bytes(800, 600, "RGB")
    resp_ok = cliente.post(
        f"/api/publico/entregas/{token}/elementos/{elem_id}/evidencias",
        data={"subido_por": "Marta Almacén"},
        files={"archivos": ("captura", png_crudo, "application/octet-stream")},
    )
    assert resp_ok.status_code == 200
    ev = resp_ok.json()["verificacion"]["elementos"][0]["evidencias"][0]
    assert ev["tipo_mime"] == "image/jpeg"
    assert ev["archivo"].endswith(".jpg")

    # Archivo HEIC no decodificable entrega un mensaje claro en español de Colombia
    heic_falso = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
    resp_heic = cliente.post(
        f"/api/publico/entregas/{token}/elementos/{elem_id}/evidencias",
        data={"subido_por": "Marta Almacén"},
        files={"archivos": ("foto_iphone.heic", heic_falso, "image/heic")},
    )
    assert resp_heic.status_code == 400
    assert "HEIC/HEIF" in resp_heic.json()["detail"]

    # Archivo binario no reconocido es rechazado
    resp_bad = cliente.post(
        f"/api/publico/entregas/{token}/elementos/{elem_id}/evidencias",
        data={"subido_por": "Marta Almacén"},
        files={"archivos": ("desconocido.bin", b"NO_ES_IMAGEN_NI_PDF", "application/octet-stream")},
    )
    assert resp_bad.status_code == 400
    assert "Formato no admitido" in resp_bad.json()["detail"]


def _aplicar_adicion(cliente, clave: str, items: list[dict]) -> None:
    """Aplica una modificación al informe tal como lo hace la Sección 7 de la interfaz."""
    respuesta = cliente.post(
        f"/api/analisis/{clave}/modificacion/aplicar",
        json={
            "detalle": {
                "activa": True,
                "tipo": "adicion_valor",
                "estado_tramite": "formalizada",
                "area_solicitante": "Coordinación de Deportes",
                "necesidad_tecnica": "Ampliar la dotación entregada al Centro.",
                "items": items,
            },
            "fecha_corte": "2026-12-05",
        },
    )
    assert respuesta.status_code == 200, respuesta.text


def test_la_entrega_suma_las_adiciones_sin_sincronizacion_manual(entorno_api) -> None:
    cliente, main_mod = entorno_api
    clave = _sembrar_contrato(main_mod)

    # La lista de entrega se abre antes de que exista la adición.
    inicial = cliente.get(f"/api/analisis/{clave}/entrega").json()
    microscopio = inicial["verificacion"]["elementos"][0]
    assert microscopio["cantidad_contratada"] == "2"

    # Adición: 3 microscopios más (ítem del contrato) y 4 pipetas nuevas.
    _aplicar_adicion(
        cliente,
        clave,
        [
            {
                "numero": 1,
                "descripcion": "Microscopio óptico",
                "unidad": "UND",
                "cantidad_modificada": "3",
                "valor_unitario": "1000000",
            },
            {
                "numero": 0,
                "descripcion": "Pipetas automáticas",
                "unidad": "UND",
                "cantidad_modificada": "4",
                "valor_unitario": "200000",
            },
        ],
    )

    # Sin pulsar «Sincronizar del contrato», la entrega ya refleja el alcance consolidado.
    datos = cliente.get(f"/api/analisis/{clave}/entrega").json()
    elementos = {e["descripcion"]: e for e in datos["verificacion"]["elementos"]}
    micro = elementos["Microscopio óptico"]
    assert micro["cantidad_base"] == "2"
    assert micro["cantidad_adicionada"] == "3"
    assert micro["cantidad_contratada"] == "5"
    assert [a["cantidad"] for a in micro["aportes"]] == ["3"]
    assert micro["origen_item"] == "contrato"

    pipetas = elementos["Pipetas automáticas"]
    assert pipetas["origen_item"] == "adicion"
    assert pipetas["cantidad_contratada"] == "4"
    # Un ítem del contrato no se duplica como fila de adición.
    assert len(datos["verificacion"]["elementos"]) == 3

    # La cantidad consolidada es la que limita lo que se puede recibir.
    respuesta = cliente.patch(
        f"/api/analisis/{clave}/entrega/recibidas/partida",
        json={"elemento_id": micro["identificador"], "cantidad": "5"},
    )
    assert respuesta.status_code == 200, respuesta.text
    recibido = next(
        e
        for e in respuesta.json()["verificacion"]["elementos"]
        if e["identificador"] == micro["identificador"]
    )
    assert recibido["estado"] == "recibido"

    # El reporte imprimible trae la sección de alcance y el total consolidado. El desglose
    # del contrato inicial y de las adiciones vive allí; en la tabla de detalle solo entra
    # cuando se pide, porque tres columnas más volvían ilegible el acta impresa.
    reporte = cliente.get(f"/api/analisis/{clave}/entrega/reporte")
    assert reporte.status_code == 200
    pagina = reporte.text
    assert "Alcance contratado y sus adiciones" in pagina
    assert "Total contratado" in pagina
    assert "Ítem nuevo de adición" in pagina
    assert "Contrato inicial" not in pagina

    con_desglose = cliente.get(f"/api/analisis/{clave}/entrega/reporte?columnas=completo")
    assert con_desglose.status_code == 200
    assert "Contrato inicial" in con_desglose.text


def test_el_enlace_publico_tambien_ve_el_alcance_consolidado(entorno_api) -> None:
    cliente, main_mod = entorno_api
    clave = _sembrar_contrato(main_mod)
    cliente.get(f"/api/analisis/{clave}/entrega")
    _aplicar_adicion(
        cliente,
        clave,
        [
            {
                "numero": 2,
                "descripcion": "Balanza analítica",
                "unidad": "UND",
                "cantidad_modificada": "2",
                "valor_unitario": "500000",
            }
        ],
    )
    enlace = cliente.post(f"/api/analisis/{clave}/entrega/enlace", json={"activo": True})
    assert enlace.status_code == 200, enlace.text
    token = enlace.json()["url_publica"].rsplit("/", 1)[-1]

    publico = cliente.get(f"/api/publico/entregas/{token}")
    assert publico.status_code == 200
    balanza = next(
        e
        for e in publico.json()["verificacion"]["elementos"]
        if e["descripcion"] == "Balanza analítica"
    )
    assert balanza["cantidad_base"] == "1"
    assert balanza["cantidad_adicionada"] == "2"
    assert balanza["cantidad_contratada"] == "3"


def test_recepcion_cerrada_no_cambia_y_avisa_de_la_adicion_pendiente(entorno_api) -> None:
    cliente, main_mod = entorno_api
    clave = _sembrar_contrato(main_mod)
    cliente.get(f"/api/analisis/{clave}/entrega")
    cerrada = cliente.post(f"/api/analisis/{clave}/entrega/enlace", json={"cerrada": True})
    assert cerrada.status_code == 200, cerrada.text

    _aplicar_adicion(
        cliente,
        clave,
        [
            {
                "numero": 1,
                "descripcion": "Microscopio óptico",
                "unidad": "UND",
                "cantidad_modificada": "3",
                "valor_unitario": "1000000",
            }
        ],
    )

    datos = cliente.get(f"/api/analisis/{clave}/entrega").json()
    micro = datos["verificacion"]["elementos"][0]
    assert micro["cantidad_contratada"] == "2"
    assert "Reabre la recepción" in datos["aviso_persistencia"]


def _sembrar_contrato_con_adicion(main_mod, *, proceso: str, cantidad: str) -> str:
    """Siembra un análisis del proceso dado con una adición ya incorporada al alcance."""
    from app.dominio.modelos import DetalleJustificacionModificacion, ItemModificacion

    ahora = datetime.now(timezone.utc)
    exp = Expediente(
        numero_proceso=proceso,
        numero_contrato="CO1.PCCNTR.777777",
        objeto="Adquisición de elementos deportivos",
        adjudicatario="Proveedor CGAO S.A.S.",
        items=(
            ItemPrecio(numero=1, descripcion="Balón de voleibol", unidad="UND", cantidad=Decimal("2")),
        ),
    )
    informe = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            items=(
                ItemModificacion(
                    numero=1,
                    descripcion="Balón de voleibol",
                    unidad="UND",
                    cantidad_modificada=Decimal(cantidad),
                ),
            ),
        )
    )
    # Se imita el flujo real: primero se registra el borrador de la carga, cuando todavía no
    # se conoce el número de proceso, y solo después el análisis lo completa. Por eso el
    # repositorio no puede fusionar las filas y el mismo proceso termina repetido en la lista.
    repo, _ = main_mod._repositorio()
    borrador = AnalisisGuardado(
        identificador="",
        numero_proceso="",
        objeto="",
        creado=ahora,
        actualizado=ahora,
        expediente=Expediente(),
        informe=InformeSupervision(),
        metadatos={"carpeta": main_mod.expedientes.crear(), "estado": "cargado"},
    )
    clave = repo.guardar(borrador)
    analisis = AnalisisGuardado(
        identificador=clave,
        numero_proceso=exp.numero_proceso,
        objeto=exp.objeto,
        creado=ahora,
        actualizado=ahora,
        expediente=exp,
        informe=informe,
        metadatos={"carpeta": borrador.metadatos["carpeta"], "estado": "analizado"},
    )
    return repo.guardar(analisis)


def test_el_listado_marca_cual_analisis_del_mismo_proceso_tiene_la_adicion(entorno_api) -> None:
    """Dos análisis del mismo proceso se ven iguales en la lista; el conteo los separa."""
    cliente, main_mod = entorno_api
    proceso = "MC-RS-CGAO-777-2026"
    con_adicion = _sembrar_contrato_con_adicion(main_mod, proceso=proceso, cantidad="10")
    sin_adicion = _sembrar_contrato_con_adicion(main_mod, proceso=proceso, cantidad="0")

    filas = cliente.get("/api/analisis?limite=500").json()["analisis"]
    por_clave = {fila["identificador"]: fila for fila in filas}
    assert por_clave[con_adicion]["elementos_con_adicion"] == 1
    assert por_clave[sin_adicion]["elementos_con_adicion"] == 0
    # La carpeta viaja al cliente: es lo único que distingue las dos filas en pantalla.
    assert por_clave[con_adicion]["carpeta"] != por_clave[sin_adicion]["carpeta"]


def test_el_listado_no_calcula_adiciones_cuando_el_proceso_no_se_repite(entorno_api) -> None:
    """El conteo cuesta una lectura por fila, así que solo se hace donde hay ambigüedad."""
    cliente, main_mod = entorno_api
    solitario = _sembrar_contrato_con_adicion(
        main_mod, proceso="MC-RS-CGAO-778-2026", cantidad="5"
    )
    filas = cliente.get("/api/analisis?limite=500").json()["analisis"]
    fila = next(f for f in filas if f["identificador"] == solitario)
    assert "elementos_con_adicion" not in fila


def test_el_aviso_de_proceso_duplicado_solo_aparece_cuando_hay_otro_analisis(entorno_api) -> None:
    _, main_mod = entorno_api
    proceso = "MC-RS-CGAO-779-2026"
    primero = _sembrar_contrato_con_adicion(main_mod, proceso=proceso, cantidad="1")

    assert main_mod._aviso_proceso_duplicado(primero, "") == ""
    assert main_mod._aviso_proceso_duplicado(primero, proceso) == ""

    segundo = _sembrar_contrato_con_adicion(main_mod, proceso=proceso, cantidad="2")
    aviso = main_mod._aviso_proceso_duplicado(segundo, proceso)
    assert proceso in aviso
    assert "2 análisis guardados" in aviso


def test_el_conteo_de_adiciones_devuelve_cero_cuando_el_analisis_no_existe(entorno_api) -> None:
    """El listado es una vista de apoyo: un análisis ilegible no puede tumbarla."""
    _, main_mod = entorno_api
    assert main_mod._conteo_adiciones_de("no-existe") == 0


# --------------------------------------------------------------------------------------
# El reporte imprimible y el acta Word comparten una sola proyección
# --------------------------------------------------------------------------------------


def _celdas(fragmento: str) -> list[str]:
    """Texto de cada celda de una fila HTML, sin etiquetas."""
    celdas = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", fragmento, re.S)
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", celda)).strip() for celda in celdas]


def _tabla_detalle_html(pagina: str) -> tuple[list[str], list[list[str]]]:
    """Encabezados y filas de todas las tablas de detalle del reporte imprimible."""
    tablas = re.findall(r'<table class="tabla-detalle">(.*?)</table>', pagina, re.S)
    assert tablas, "el reporte no trae la tabla de detalle"
    encabezados = _celdas(re.search(r"<thead>(.*?)</thead>", tablas[0], re.S).group(1))
    filas: list[list[str]] = []
    for cuerpo in tablas:
        filas.extend(
            _celdas(fila)
            for fila in re.findall(
                r"<tr>(.*?)</tr>", re.search(r"<tbody>(.*?)</tbody>", cuerpo, re.S).group(1), re.S
            )
        )
    return encabezados, filas


def _tabla_detalle_docx(contenido: bytes) -> tuple[list[str], list[list[str]]]:
    """Encabezados y filas de todas las tablas de detalle del acta Word."""
    doc = Document(io.BytesIO(contenido))
    tablas = [t for t in doc.tables if t.rows[0].cells[0].text.strip() == "#"]
    assert tablas, "el acta Word no trae la tabla de detalle"
    encabezados = [celda.text.strip() for celda in tablas[0].rows[0].cells]
    filas: list[list[str]] = []
    for tabla in tablas:
        filas.extend(
            [celda.text.strip() for celda in fila.cells] for fila in tabla.rows[1:]
        )
    return encabezados, filas


def _columna(encabezados: list[str], titulo: str) -> int:
    assert titulo in encabezados, f"falta la columna {titulo} en {encabezados}"
    return encabezados.index(titulo)


def _contrato_con_recibida_firmada(cliente, main_mod) -> tuple[str, str, str]:
    """Siembra un contrato con una recibida finalizada, una foto y una nota.

    Devuelve la clave del análisis, el identificador del elemento fotografiado y el de la
    recibida, que es el material mínimo para comparar el reporte con el acta.
    """
    clave = _sembrar_contrato(main_mod)
    elementos = cliente.get(f"/api/analisis/{clave}/entrega").json()["verificacion"]["elementos"]
    elem1 = elementos[0]["identificador"]

    assert (
        cliente.patch(
            f"/api/analisis/{clave}/entrega/recibidas/partida",
            json={
                "elemento_id": elem1,
                "cantidad": "1",
                "observacion": "Llegó una sola unidad",
                "verificado_por": "Ana Supervisora",
            },
        ).status_code
        == 200
    )
    assert (
        cliente.post(
            f"/api/analisis/{clave}/entrega/elementos/{elem1}/evidencias",
            files=[("archivos", ("acta.png", _imagen_png_bytes(800, 600, "RGB"), "image/png"))],
        ).status_code
        == 200
    )
    finalizada = cliente.post(
        f"/api/analisis/{clave}/entrega/recibidas/finalizar",
        json={
            "recibido_por": "Beto Almacenista",
            "entregado_por": "Proveedor CGAO S.A.S.",
            "numero_remision": "REM-77",
        },
    )
    assert finalizada.status_code == 200, finalizada.text
    recibida_id = finalizada.json()["verificacion"]["recibidas"][0]["identificador"]
    return clave, elem1, recibida_id


def test_el_reporte_y_el_acta_coinciden_en_el_pendiente_de_cada_elemento(entorno_api) -> None:
    """El reporte y el acta calculaban las cantidades por separado y ya habían divergido."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)

    enc_html, filas_html = _tabla_detalle_html(
        cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    )
    enc_docx, filas_docx = _tabla_detalle_docx(
        cliente.get(f"/api/analisis/{clave}/entrega/acta.docx").content
    )

    for titulo in ("Pendiente", "Acumulado"):
        col_html, col_docx = _columna(enc_html, titulo), _columna(enc_docx, titulo)
        del_html = {fila[0]: fila[col_html] for fila in filas_html}
        del_docx = {fila[0]: fila[col_docx] for fila in filas_docx}
        assert del_html == del_docx, titulo
    assert len(filas_html) == len(filas_docx) == 2


def test_el_reporte_y_el_acta_muestran_la_misma_huella_de_dieciseis_caracteres(
    entorno_api,
) -> None:
    """La misma evidencia tenía dos huellas distintas según el documento que se abriera."""
    cliente, main_mod = entorno_api
    clave, elem1, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    elemento = next(
        e
        for e in cliente.get(f"/api/analisis/{clave}/entrega").json()["verificacion"]["elementos"]
        if e["identificador"] == elem1
    )
    huella = elemento["evidencias"][0]["sha256"]

    pagina = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    acta = Document(io.BytesIO(cliente.get(f"/api/analisis/{clave}/entrega/acta.docx").content))
    texto_acta = "\n".join(
        [p.text for p in acta.paragraphs]
        + [c.text for t in acta.tables for r in t.rows for c in r.cells]
    )

    assert huella[:16] in pagina
    assert huella[:16] in texto_acta
    # Doce caracteres no alcanzan para verificar nada y ya no se usan en ningún documento.
    assert huella[:12] not in pagina.replace(huella[:16], "")


def test_el_reporte_rotula_el_canal_por_el_que_se_registro_cada_dato(entorno_api) -> None:
    """El acta Word escribía el canal y el reporte lo ocultaba: faltaba trazabilidad."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    pagina = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    assert "(aplicación)" in pagina


def test_el_reporte_acumulado_rotula_de_cual_recibida_salio_cada_soporte(entorno_api) -> None:
    """En el consolidado se mezclaban las fotos de todas las jornadas sin distinguirlas."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    pagina = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    assert "Recibida #1" in pagina
    assert "Registró: Ana Supervisora" in pagina or "Registró:" in pagina


def test_el_reporte_sin_registro_fotografico_no_trae_ninguna_imagen_de_evidencia(
    entorno_api,
) -> None:
    """Antes solo se ocultaban con CSS: el celular en sitio descargaba los megabytes igual."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    sin_fotos = cliente.get(
        f"/api/analisis/{clave}/entrega/reporte?incluir_fotos=false"
    ).text
    assert "/entrega/evidencias/" not in sin_fotos
    assert "El registro fotográfico se excluyó de este reporte." in sin_fotos

    con_fotos = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    assert "/entrega/evidencias/" in con_fotos


def test_el_reporte_lleva_el_sello_de_generacion_con_fecha_version_y_huella(
    entorno_api,
) -> None:
    """Un acta impresa sin fecha de emisión ni versión no se puede archivar ni reproducir."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    pagina = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    pie = re.search(r'<footer class="pie-impresion">(.*?)</footer>', pagina, re.S)
    assert pie is not None
    texto = pie.group(1)
    assert "Generado el" in texto
    assert "Versión" in texto
    assert main_mod.version_de_recursos() in texto


def test_las_fechas_del_reporte_se_escriben_en_hora_de_colombia(entorno_api) -> None:
    """El acta decía 19:40 cuando en Bogotá eran las 14:40: los instantes se guardan en UTC."""
    cliente, main_mod = entorno_api
    clave, elem1, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    elemento = next(
        e
        for e in cliente.get(f"/api/analisis/{clave}/entrega").json()["verificacion"]["elementos"]
        if e["identificador"] == elem1
    )
    subido_en = datetime.fromisoformat(elemento["evidencias"][0]["subido_en"])
    esperado = subido_en.astimezone(timezone(timedelta(hours=-5))).strftime("%d/%m/%Y %H:%M")

    pagina = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    assert f"Fecha: {esperado}" in pagina


def test_un_alcance_inexistente_en_el_reporte_responde_404(entorno_api) -> None:
    """Un identificador inventado en la dirección no puede devolver un acta en blanco."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    token = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace", json={"activo": True}
    ).json()["verificacion"]["token_publico"]

    assert (
        cliente.get(
            f"/api/analisis/{clave}/entrega/reporte?recibida_id=inventado"
        ).status_code
        == 404
    )
    assert cliente.get(f"/verificar/{token}/reporte?recibida_id=inventado").status_code == 404
    assert (
        cliente.get(f"/api/analisis/{clave}/entrega/acta.docx?recibida_id=inventado").status_code
        == 404
    )


def test_el_reporte_publico_y_el_del_supervisor_solo_difieren_en_sus_direcciones(
    entorno_api,
) -> None:
    """Toda mejora del reporte tiene que llegar a las dos rutas, y antes nada lo vigilaba."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    # `_sembrar_contrato` devuelve el identificador que el repositorio asignó, que es el que
    # las dos rutas usan para construir las direcciones de evidencias y del propio reporte.
    identificador = clave
    token = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace", json={"activo": True}
    ).json()["verificacion"]["token_publico"]

    def _normalizar(pagina: str) -> str:
        for direccion in (
            f"/api/analisis/{identificador}/entrega/evidencias",
            f"/api/publico/entregas/{token}/evidencias",
            f"/api/analisis/{identificador}/entrega/reporte",
            f"/verificar/{token}/reporte",
            f"/verificar/{token}",
            "/#/entrega",
        ):
            pagina = pagina.replace(direccion, "ALCANCE")
        # El sello de generación cambia de minuto entre las dos peticiones.
        return re.sub(r"Generado el [^·]+·", "Generado el SELLO ·", pagina)

    del_supervisor = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    del_publico = cliente.get(f"/verificar/{token}/reporte").text
    assert _normalizar(del_supervisor) == _normalizar(del_publico)


def test_el_enlace_de_volver_del_reporte_apunta_a_una_direccion_real(entorno_api) -> None:
    """El botón llamaba `window.close()` y además volvía atrás: hacía dos cosas opuestas."""
    cliente, main_mod = entorno_api
    clave, _, _ = _contrato_con_recibida_firmada(cliente, main_mod)
    token = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace", json={"activo": True}
    ).json()["verificacion"]["token_publico"]

    pagina = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    assert '<a class="btn" id="enlace-volver-reporte" href="/#/entrega">' in pagina
    assert "window.close()" not in pagina

    publico = cliente.get(f"/verificar/{token}/reporte").text
    assert f'href="/verificar/{token}"' in publico


def _sembrar_contrato_tres_estados_y_multifoto(cliente, main_mod) -> tuple[str, str]:
    """Siembra 3 ítems (entregado, parcial con 3 fotos, pendiente) para probar grupos y fotos."""
    ahora = datetime.now(timezone.utc)
    exp = Expediente(
        numero_proceso="MC-RS-CGAO-300-2026",
        numero_contrato="CO1.PCCNTR.300300",
        objeto="Dotación de laboratorio con entregas por grupo",
        adjudicatario="Dotaciones CGAO S.A.S.",
        items=(
            ItemPrecio(numero=1, descripcion="Silla ergonómica", unidad="UND", cantidad=Decimal("2")),
            ItemPrecio(numero=2, descripcion="Escritorio modular", unidad="UND", cantidad=Decimal("4")),
            ItemPrecio(numero=3, descripcion="Estantería metálica", unidad="UND", cantidad=Decimal("3")),
        ),
    )
    analisis = AnalisisGuardado(
        identificador="",
        numero_proceso=exp.numero_proceso,
        objeto=exp.objeto,
        creado=ahora,
        actualizado=ahora,
        expediente=exp,
        informe=InformeSupervision(),
        metadatos={"carpeta": main_mod.expedientes.crear(), "estado": "analizado"},
    )
    repo, _ = main_mod._repositorio()
    clave = repo.guardar(analisis)

    elementos = cliente.get(f"/api/analisis/{clave}/entrega").json()["verificacion"]["elementos"]
    silla_id, escritorio_id, _estanteria_id = [e["identificador"] for e in elementos]

    # Silla: recibido completo (2/2)
    assert cliente.patch(
        f"/api/analisis/{clave}/entrega/recibidas/partida",
        json={"elemento_id": silla_id, "cantidad": "2", "verificado_por": "Ana"},
    ).status_code == 200
    # Escritorio: parcial (1/4) con 3 fotos (2 en fila + 1 excedente en anexo)
    assert cliente.patch(
        f"/api/analisis/{clave}/entrega/recibidas/partida",
        json={"elemento_id": escritorio_id, "cantidad": "1", "verificado_por": "Ana"},
    ).status_code == 200
    assert cliente.post(
        f"/api/analisis/{clave}/entrega/elementos/{escritorio_id}/evidencias",
        files=[
            ("archivos", ("f1.png", _imagen_png_bytes(600, 400, "RGB"), "image/png")),
            ("archivos", ("f2.png", _imagen_png_bytes(600, 400, "RGB"), "image/png")),
            ("archivos", ("f3.png", _imagen_png_bytes(600, 400, "RGB"), "image/png")),
        ],
    ).status_code == 200
    assert cliente.post(
        f"/api/analisis/{clave}/entrega/recibidas/finalizar",
        json={"recibido_por": "Beto", "entregado_por": "Dotaciones CGAO S.A.S."},
    ).status_code == 200

    token = cliente.post(
        f"/api/analisis/{clave}/entrega/enlace", json={"activo": True}
    ).json()["verificacion"]["token_publico"]
    return clave, token


def test_reporte_html_agrupa_por_defecto_filtra_grupos_y_pone_fotos_en_la_fila(entorno_api) -> None:
    cliente, main_mod = entorno_api
    clave, token = _sembrar_contrato_tres_estados_y_multifoto(cliente, main_mod)

    # Por defecto: agrupado en orden Por entregar -> Parciales -> Entregados
    html_def = cliente.get(f"/api/analisis/{clave}/entrega/reporte").text
    assert 'name="grupo"' in html_def
    pos_pend = html_def.index("Estantería metálica")
    pos_parc = html_def.index("Escritorio modular")
    pos_entr = html_def.index("Silla ergonómica")
    assert pos_pend < pos_parc < pos_entr

    # La fila de Escritorio tiene 2 miniaturas en fila + insignia +1 y el excedente E2-3 va al anexo
    assert "evidencia-celda" in html_def
    assert "E2-1" in html_def and "E2-2" in html_def and "E2-3" in html_def
    assert "+1" in html_def
    assert "Firmas de recepción" in html_def or 'class="firmas"' in html_def

    # Filtro por_entregar: incluye pendiente y parcial, excluye entregado y oculta firmas
    html_pend = cliente.get(f"/api/analisis/{clave}/entrega/reporte?grupo=por_entregar").text
    assert "Estantería metálica" in html_pend
    assert "Escritorio modular" in html_pend
    assert "Silla ergonómica" not in html_pend
    assert 'class="firmas"' not in html_pend
    assert "Ítems en este grupo" in html_pend

    # Filtro entregados: solo silla y conserva firmas
    html_entr = cliente.get(f"/api/analisis/{clave}/entrega/reporte?grupo=entregados").text
    assert "Silla ergonómica" in html_entr
    assert "Escritorio modular" not in html_entr
    assert "Estantería metálica" not in html_entr
    assert 'class="firmas"' in html_entr

    # Enlace público respeta el mismo filtro
    html_pub = cliente.get(f"/verificar/{token}/reporte?grupo=por_entregar").text
    assert "Estantería metálica" in html_pub
    assert "Silla ergonómica" not in html_pub
    assert 'class="firmas"' not in html_pub


def test_acta_docx_filtra_grupos_oculta_firmas_en_por_entregar_y_pone_fotos_en_fila(
    entorno_api,
) -> None:
    cliente, main_mod = entorno_api
    clave, _ = _sembrar_contrato_tres_estados_y_multifoto(cliente, main_mod)

    # Por entregar: sufijo en nombre, incluye pendiente y parcial, sin silla ni firmas
    resp_pend = cliente.get(f"/api/analisis/{clave}/entrega/acta.docx?grupo=por_entregar")
    assert resp_pend.status_code == 200
    assert "por_entregar" in resp_pend.headers["content-disposition"]
    doc_pend = Document(io.BytesIO(resp_pend.content))
    texto_pend = "\n".join(p.text for p in doc_pend.paragraphs)
    assert "Estantería metálica" in "\n".join(
        c.text for t in doc_pend.tables for r in t.rows for c in r.cells
    )
    assert "Silla ergonómica" not in "\n".join(
        c.text for t in doc_pend.tables for r in t.rows for c in r.cells
    )
    assert "Firmas de constancia" not in texto_pend
    # 2 miniaturas incrustadas dentro de la fila del escritorio + 1 foto excedente en anexo = 3
    assert len(doc_pend.inline_shapes) == 3

    # Verifica que al menos una tabla de detalle contiene inline shapes en la columna Evidencia
    tablas_detalle = [t for t in doc_pend.tables if t.rows[0].cells[0].text.strip() == "#"]
    assert tablas_detalle
    xml_celda_fotos = tablas_detalle[0].rows[1].cells[-1]._tc.xml
    assert "w:drawing" in xml_celda_fotos or "E2-1" in tablas_detalle[0].rows[1].cells[-1].text

    # Entregados: solo silla y conserva firmas
    resp_entr = cliente.get(f"/api/analisis/{clave}/entrega/acta.docx?grupo=entregados")
    assert resp_entr.status_code == 200
    assert "entregados" in resp_entr.headers["content-disposition"]
    doc_entr = Document(io.BytesIO(resp_entr.content))
    texto_entr = "\n".join(p.text for p in doc_entr.paragraphs)
    assert "Silla ergonómica" in "\n".join(
        c.text for t in doc_entr.tables for r in t.rows for c in r.cells
    )
    assert "Estantería metálica" not in "\n".join(
        c.text for t in doc_entr.tables for r in t.rows for c in r.cells
    )
    assert "Firmas de constancia" in texto_entr
