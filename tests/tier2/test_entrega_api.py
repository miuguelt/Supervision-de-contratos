"""Tier 2 — API, persistencia, evidencias, ZIP, acta Word y enlace público de entregas."""

from __future__ import annotations

import importlib
import io
import os
import zipfile
from datetime import datetime, timezone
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

    # El reporte imprimible trae las tres cifras y una sección por adición.
    reporte = cliente.get(f"/api/analisis/{clave}/entrega/reporte")
    assert reporte.status_code == 200
    pagina = reporte.text
    assert "Alcance contratado y sus adiciones" in pagina
    assert "Contrato inicial" in pagina
    assert "Total contratado" in pagina
    assert "Ítem nuevo de adición" in pagina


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
