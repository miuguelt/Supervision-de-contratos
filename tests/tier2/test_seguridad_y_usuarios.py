"""Tier 2 — Aislamiento por usuario, Google OAuth, anti-IDOR y auditoría."""

from __future__ import annotations

import importlib
import os
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.adaptadores.repositorio_memoria import RepositorioMemoria
from app.adaptadores.repositorio_sqlite import RepositorioSqlite
from app.dominio.modelos import Expediente, InformeSupervision
from app.puertos.autenticacion import IdentidadGoogle
from app.puertos.repositorio import AnalisisGuardado

pytestmark = pytest.mark.tier2

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CARPETA_MUESTRA = os.path.join(RAIZ, "doc")


class FakeProveedorGoogleOAuth:
    """Doble tipado del proveedor Google OAuth para pruebas sin red."""

    def __init__(self, identidades_por_codigo: dict[str, IdentidadGoogle]) -> None:
        self._identidades = identidades_por_codigo

    def construir_url_autorizacion(
        self,
        *,
        state: str,
        code_challenge: str,
        redirect_uri: str,
    ) -> str:
        return (
            f"https://accounts.google.com/o/oauth2/v2/auth"
            f"?state={state}&code_challenge={code_challenge}&redirect_uri={redirect_uri}"
        )

    def intercambiar_codigo(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> IdentidadGoogle:
        assert code_verifier
        assert redirect_uri
        return self._identidades[code]


@pytest.fixture()
def entorno_seguro(tmp_path):
    almacen = tmp_path / "almacen"
    datos = tmp_path / "datos"
    respaldos = tmp_path / "respaldos"
    almacen.mkdir()
    datos.mkdir()
    respaldos.mkdir()

    claves = (
        "SUPERVISION_ALMACEN",
        "SUPERVISION_SQLITE_RUTA",
        "SUPERVISION_RESPALDOS",
        "SUPERVISION_MOTOR_BD",
        "SUPERVISION_FUENTES_HABILITADAS",
        "SUPERVISION_IA_PROVEEDOR",
        "SUPERVISION_PG_PUERTO",
        "SUPERVISION_AUTH_OBLIGATORIA",
        "SUPERVISION_GOOGLE_CLIENT_ID",
        "SUPERVISION_GOOGLE_CLIENT_SECRET",
        "SUPERVISION_SESION_SECRETO",
        "SUPERVISION_CORREOS_COORDINACION",
    )
    anteriores = {c: os.environ.get(c) for c in claves}

    os.environ["SUPERVISION_ALMACEN"] = str(almacen)
    os.environ["SUPERVISION_SQLITE_RUTA"] = str(datos / "supervision.db")
    os.environ["SUPERVISION_RESPALDOS"] = str(respaldos)
    os.environ["SUPERVISION_MOTOR_BD"] = "sqlite"
    os.environ["SUPERVISION_FUENTES_HABILITADAS"] = ""
    os.environ["SUPERVISION_IA_PROVEEDOR"] = "ninguno"
    os.environ["SUPERVISION_PG_PUERTO"] = "1"
    os.environ["SUPERVISION_AUTH_OBLIGATORIA"] = "true"
    os.environ["SUPERVISION_GOOGLE_CLIENT_ID"] = "cliente-pruebas.apps.googleusercontent.com"
    os.environ["SUPERVISION_GOOGLE_CLIENT_SECRET"] = "secreto-pruebas"
    os.environ["SUPERVISION_SESION_SECRETO"] = "clave-firma-solo-pruebas-2026"
    os.environ["SUPERVISION_CORREOS_COORDINACION"] = "coordinador.cgao@gmail.com"

    from app import config, main

    importlib.reload(config)
    importlib.reload(main)

    main._PROVEEDOR_OAUTH = FakeProveedorGoogleOAuth(
        {
            "code_sup_a": IdentidadGoogle(
                sub="google-sub-a",
                correo="supervisor.a@gmail.com",
                nombre="Supervisor A",
                correo_verificado=True,
            ),
            "code_sup_b": IdentidadGoogle(
                sub="google-sub-b",
                correo="supervisor.b@gmail.com",
                nombre="Supervisor B",
                correo_verificado=True,
            ),
            "code_coord": IdentidadGoogle(
                sub="google-sub-coord",
                correo="coordinador.cgao@gmail.com",
                nombre="Coordinación CGAO",
                correo_verificado=True,
            ),
        }
    )

    yield main

    for clave, valor in anteriores.items():
        if valor is None:
            os.environ.pop(clave, None)
        else:
            os.environ[clave] = valor
    importlib.reload(config)
    importlib.reload(main)


def _iniciar_sesion(cliente: TestClient, codigo_google: str) -> None:
    resp_inicio = cliente.get("/api/auth/google/iniciar", follow_redirects=False)
    assert resp_inicio.status_code == 302
    ubicacion = resp_inicio.headers["location"]
    estado = parse_qs(urlparse(ubicacion).query)["state"][0]

    resp_cb = cliente.get(
        f"/api/auth/google/callback?code={codigo_google}&state={estado}",
        follow_redirects=False,
    )
    assert resp_cb.status_code == 302


def _subir_expediente_simple(cliente: TestClient) -> dict:
    ruta_pdf = os.path.join(CARPETA_MUESTRA, "10. CDP_8526.pdf")
    if not os.path.exists(ruta_pdf):
        pytest.skip("Requiere carpeta local doc/ no versionada.")
    with open(ruta_pdf, "rb") as archivo:
        respuesta = cliente.post(
            "/api/expedientes",
            files=[("archivos", ("10. CDP_8526.pdf", archivo.read(), "application/pdf"))],
        )
    assert respuesta.status_code == 200
    return respuesta.json()


def test_rutas_protegidas_exigen_sesion(entorno_seguro) -> None:
    with TestClient(entorno_seguro.aplicacion) as cliente:
        assert cliente.get("/api/analisis").status_code == 401
        assert cliente.get("/api/auditoria").status_code == 401
        assert cliente.get("/api/respaldos").status_code == 401
        estado = cliente.get("/api/auth/estado").json()
        assert estado["auth_obligatoria"] is True
        assert estado["autenticado"] is False


def test_callback_rechaza_state_invalido(entorno_seguro) -> None:
    with TestClient(entorno_seguro.aplicacion) as cliente:
        cliente.get("/api/auth/google/iniciar", follow_redirects=False)
        resp = cliente.get(
            "/api/auth/google/callback?code=code_sup_a&state=estado-manipulado",
            follow_redirects=False,
        )
        assert resp.status_code == 400


def test_aislamiento_entre_supervisores_y_auditoria_coordinacion(entorno_seguro) -> None:
    app = entorno_seguro.aplicacion

    with TestClient(app) as cliente_a, TestClient(app) as cliente_b, TestClient(app) as cliente_c:
        # 1. Supervisor A inicia sesión y acepta política de tratamiento de datos (Ley 1581)
        _iniciar_sesion(cliente_a, "code_sup_a")
        estado_a = cliente_a.get("/api/auth/estado").json()
        assert estado_a["usuario"]["rol"] == "supervisor"
        assert estado_a["usuario"]["acepto_datos"] is False

        resp_pol = cliente_a.post("/api/auth/aceptar-politica")
        assert resp_pol.status_code == 200
        assert resp_pol.json()["usuario"]["acepto_datos"] is True

        # Supervisor A no puede acceder a rutas administrativas de coordinación
        assert cliente_a.get("/api/auditoria").status_code == 403
        assert cliente_a.get("/api/respaldos").status_code == 403

        # 2. Supervisor A carga un expediente
        carga = _subir_expediente_simple(cliente_a)
        exp_id = carga["expediente"]
        analisis_id = carga["analisis"]

        lista_a = cliente_a.get("/api/analisis").json()
        assert lista_a["total"] == 1
        assert lista_a["analisis"][0]["identificador"] == analisis_id

        # 3. Supervisor B inicia sesión: no debe ver ni tocar nada de A (Anti-IDOR)
        _iniciar_sesion(cliente_b, "code_sup_b")
        lista_b = cliente_b.get("/api/analisis").json()
        assert lista_b["total"] == 0
        assert lista_b["analisis"] == []

        assert cliente_b.get(f"/api/analisis/{analisis_id}").status_code == 403
        assert cliente_b.delete(f"/api/analisis/{analisis_id}").status_code == 403
        assert (
            cliente_b.post(f"/api/expedientes/{exp_id}/analizar").status_code == 403
        )
        lote = cliente_b.post(
            "/api/analisis/eliminar-lote", json={"claves": [analisis_id]}
        ).json()
        assert lote["total_eliminados"] == 0
        assert lote["errores"]

        # 4. Coordinación inicia sesión: ve todo y deja huella en auditoría al consultar ajeno
        _iniciar_sesion(cliente_c, "code_coord")
        estado_c = cliente_c.get("/api/auth/estado").json()
        assert estado_c["usuario"]["rol"] == "coordinacion"

        lista_c = cliente_c.get("/api/analisis").json()
        assert lista_c["total"] == 1
        assert cliente_c.get(f"/api/analisis/{analisis_id}").status_code == 200

        auditoria = cliente_c.get("/api/auditoria").json()["eventos"]
        acciones = [e["accion"] for e in auditoria]
        assert "inicio_sesion" in acciones
        assert "aceptar_politica_datos" in acciones
        assert "consultar_analisis_ajeno" in acciones

        # 5. Cerrar sesión invalida el acceso siguiente
        assert cliente_a.post("/api/auth/cerrar").status_code == 200
        assert cliente_a.get("/api/analisis").status_code == 401


@pytest.mark.parametrize("motor", ["memoria", "sqlite"])
def test_mismo_numero_proceso_no_colisiona_entre_usuarios(tmp_path, motor: str) -> None:
    if motor == "memoria":
        repo = RepositorioMemoria()
    else:
        repo = RepositorioSqlite(str(tmp_path / "aislado.db"))
    repo.preparar()

    ahora = datetime.now(timezone.utc)
    analisis_a = AnalisisGuardado(
        identificador="",
        numero_proceso="MC-RS-CGAO-032-2026",
        objeto="Proceso del supervisor A",
        creado=ahora,
        actualizado=ahora,
        expediente=Expediente(numero_proceso="MC-RS-CGAO-032-2026"),
        informe=InformeSupervision(),
        usuario_id="user-a",
    )
    analisis_b = AnalisisGuardado(
        identificador="",
        numero_proceso="MC-RS-CGAO-032-2026",
        objeto="Proceso del supervisor B",
        creado=ahora,
        actualizado=ahora,
        expediente=Expediente(numero_proceso="MC-RS-CGAO-032-2026"),
        informe=InformeSupervision(),
        usuario_id="user-b",
    )

    id_a = repo.guardar(analisis_a)
    id_b = repo.guardar(analisis_b)

    assert id_a != id_b
    assert len(repo.listar(usuario_id="user-a")) == 1
    assert len(repo.listar(usuario_id="user-b")) == 1
    assert repo.obtener(id_a).objeto == "Proceso del supervisor A"
    assert repo.obtener(id_b).objeto == "Proceso del supervisor B"


def test_registro_ingreso_local_y_gestion_usuarios(entorno_seguro) -> None:
    app = entorno_seguro.aplicacion
    with TestClient(app) as cliente_sup, TestClient(app) as cliente_sup2, TestClient(app) as cliente_coord:
        # Sin política de datos o con contraseña débil se rechaza
        resp_sin_pol = cliente_sup.post(
            "/api/auth/registro",
            json={
                "nombre": "Ana Supervisora",
                "correo": "ana.sup@sena.edu.co",
                "clave": "ClaveSegura2026",
                "acepta_politica": False,
            },
        )
        assert resp_sin_pol.status_code == 400

        resp_debil = cliente_sup.post(
            "/api/auth/registro",
            json={
                "nombre": "Ana Supervisora",
                "correo": "ana.sup@sena.edu.co",
                "clave": "corta",
                "acepta_politica": True,
            },
        )
        assert resp_debil.status_code == 400

        # Registro válido emite cookie de sesión con rol supervisor
        resp_ok = cliente_sup.post(
            "/api/auth/registro",
            json={
                "nombre": "Ana Supervisora",
                "correo": "ana.sup@sena.edu.co",
                "clave": "ClaveSegura2026",
                "acepta_politica": True,
            },
        )
        assert resp_ok.status_code == 201
        datos_ok = resp_ok.json()
        assert datos_ok["usuario"]["rol"] == "supervisor"
        assert datos_ok["usuario"]["origen"] == "local"
        assert datos_ok["usuario"]["acepto_datos"] is True

        # Correo duplicado retorna 409
        resp_dup = cliente_sup2.post(
            "/api/auth/registro",
            json={
                "nombre": "Otra Persona",
                "correo": "ana.sup@sena.edu.co",
                "clave": "ClaveSegura2026",
                "acepta_politica": True,
            },
        )
        assert resp_dup.status_code == 409

        # Supervisor no puede listar ni crear usuarios en coordinación
        assert cliente_sup.get("/api/usuarios").status_code == 403
        assert (
            cliente_sup.post(
                "/api/usuarios",
                json={
                    "nombre": "Otro",
                    "correo": "otro@sena.edu.co",
                    "clave": "ClaveSegura2026",
                    "rol": "supervisor",
                },
            ).status_code
            == 403
        )

        # Inicio de sesión con clave incorrecta y correcta
        assert (
            cliente_sup2.post(
                "/api/auth/ingresar",
                json={"correo": "ana.sup@sena.edu.co", "clave": "Incorrecta123"},
            ).status_code
            == 401
        )
        resp_login = cliente_sup2.post(
            "/api/auth/ingresar",
            json={"correo": "ana.sup@sena.edu.co", "clave": "ClaveSegura2026"},
        )
        assert resp_login.status_code == 200
        assert resp_login.json()["usuario"]["correo"] == "ana.sup@sena.edu.co"

        # Correo incluido en SUPERVISION_CORREOS_COORDINACION recibe rol coordinacion
        resp_coord = cliente_coord.post(
            "/api/auth/registro",
            json={
                "nombre": "Coordinación CGAO",
                "correo": "coordinador.cgao@gmail.com",
                "clave": "CoordSegura2026",
                "acepta_politica": True,
            },
        )
        assert resp_coord.status_code == 201
        assert resp_coord.json()["usuario"]["rol"] == "coordinacion"

        # Coordinación lista usuarios, crea uno nuevo y cambia rol
        lista = cliente_coord.get("/api/usuarios").json()["usuarios"]
        assert len(lista) >= 2
        creado = cliente_coord.post(
            "/api/usuarios",
            json={
                "nombre": "Carlos Supervisor",
                "correo": "carlos.sup@sena.edu.co",
                "clave": "Carlos2026!",
                "rol": "supervisor",
            },
        )
        assert creado.status_code == 201
        nuevo_id = creado.json()["usuario"]["identificador"]
        cambio = cliente_coord.patch(
            f"/api/usuarios/{nuevo_id}/rol",
            json={"rol": "coordinacion"},
        )
        assert cambio.status_code == 200
        assert cambio.json()["usuario"]["rol"] == "coordinacion"


def test_vinculacion_automatica_cuenta_local_con_google(entorno_seguro) -> None:
    app = entorno_seguro.aplicacion
    entorno_seguro._PROVEEDOR_OAUTH._identidades["code_sup_a_solo_correo"] = IdentidadGoogle(
        sub="google-sub-a",
        correo="supervisor.a@gmail.com",
        nombre="supervisor.a@gmail.com",
        correo_verificado=True,
    )
    with TestClient(app) as cliente:
        resp_reg = cliente.post(
            "/api/auth/registro",
            json={
                "nombre": "Supervisor A Local",
                "correo": "supervisor.a@gmail.com",
                "clave": "ClaveSegura2026",
                "acepta_politica": True,
            },
        )
        assert resp_reg.status_code == 201
        usuario_local = resp_reg.json()["usuario"]
        assert usuario_local["origen"] == "local"
        assert usuario_local["acepto_datos"] is True

        cliente.post("/api/auth/cerrar")
        _iniciar_sesion(cliente, "code_sup_a_solo_correo")

        estado = cliente.get("/api/auth/estado").json()
        usuario_vinculado = estado["usuario"]
        assert usuario_vinculado["identificador"] == usuario_local["identificador"]
        assert usuario_vinculado["origen"] == "google"
        assert usuario_vinculado["rol"] == usuario_local["rol"]
        assert usuario_vinculado["acepto_datos"] is True

        # Vincular cuenta local con Google sin profile conserva el nombre local
        assert usuario_vinculado["nombre"] == "Supervisor A Local"

    with TestClient(app) as cliente_coord:
        _iniciar_sesion(cliente_coord, "code_coord")
        auditoria = cliente_coord.get("/api/auditoria").json()["eventos"]
        acciones = [e["accion"] for e in auditoria]
        assert "vincular_google" in acciones
        assert "inicio_sesion" in acciones


def test_conflicto_correo_con_otro_google_sub_se_rechaza(entorno_seguro) -> None:
    entorno_seguro._PROVEEDOR_OAUTH._identidades["code_conflicto"] = IdentidadGoogle(
        sub="google-sub-distinto",
        correo="supervisor.a@gmail.com",
        nombre="Otro Usuario",
        correo_verificado=True,
    )
    with TestClient(entorno_seguro.aplicacion) as cliente_a, TestClient(
        entorno_seguro.aplicacion
    ) as cliente_b:
        _iniciar_sesion(cliente_a, "code_sup_a")
        resp_inicio = cliente_b.get("/api/auth/google/iniciar", follow_redirects=False)
        estado = parse_qs(urlparse(resp_inicio.headers["location"]).query)["state"][0]
        resp_cb = cliente_b.get(
            f"/api/auth/google/callback?code=code_conflicto&state={estado}",
            follow_redirects=False,
        )
        assert resp_cb.status_code == 302
        assert resp_cb.headers["location"] == "/?auth_error=cuenta_conflicto"
        assert cliente_b.get("/api/auth/estado").json()["autenticado"] is False


def test_callback_google_cancelado_redirige_con_aviso(entorno_seguro) -> None:
    with TestClient(entorno_seguro.aplicacion) as cliente:
        resp = cliente.get(
            "/api/auth/google/callback?error=access_denied",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert resp.headers["location"] == "/?auth_error=google_cancelado"


@pytest.mark.parametrize("motor", ["memoria", "sqlite"])
def test_vinculacion_repositorios_memoria_y_sqlite(tmp_path, motor: str) -> None:
    if motor == "memoria":
        repo = RepositorioMemoria()
    else:
        repo = RepositorioSqlite(str(tmp_path / "vinculacion.db"))
    repo.preparar()

    ahora = datetime.now(timezone.utc)
    local = repo.crear_usuario_local(
        correo="persona@gmail.com",
        nombre="Persona Local",
        clave_hash="hash-simulado",
        rol="coordinacion",
        acepto_datos_en=ahora,
        version_politica="2026-12",
    )
    assert local.origen == "local"
    assert local.google_sub.startswith("local:")

    vinculado = repo.registrar_o_actualizar_usuario(
        google_sub="sub-real-123",
        correo="PERSONA@gmail.com",
        nombre="Persona Google",
        rol_predeterminado="supervisor",
    )
    assert vinculado.identificador == local.identificador
    assert vinculado.google_sub == "sub-real-123"
    assert vinculado.correo == "persona@gmail.com"
    assert vinculado.origen == "google"
    assert vinculado.rol == "coordinacion"
    assert vinculado.acepto_datos_en is not None

    with pytest.raises(ValueError, match="asociado a otra cuenta"):
        repo.registrar_o_actualizar_usuario(
            google_sub="sub-distinto-999",
            correo="persona@gmail.com",
            nombre="Intruso",
            rol_predeterminado="supervisor",
        )


def test_dev_auth_deshabilitado_devuelve_404(entorno_seguro) -> None:
    with TestClient(entorno_seguro.aplicacion) as cliente:
        estado = cliente.get("/api/auth/estado").json()
        assert estado["dev_auth_habilitado"] is False
        assert estado["perfiles_dev"] == []
        resp = cliente.post("/api/auth/dev/ingresar", json={"perfil": "coordinacion"})
        assert resp.status_code == 404


def test_dev_auth_cambia_roles_y_mantiene_anti_idor(entorno_seguro, monkeypatch) -> None:
    from app import config

    monkeypatch.setenv("SUPERVISION_DEV_AUTH", "true")
    monkeypatch.setattr(entorno_seguro, "CONFIGURACION", config.cargar())

    with TestClient(entorno_seguro.aplicacion) as cliente_a, TestClient(
        entorno_seguro.aplicacion
    ) as cliente_b:
        estado = cliente_a.get("/api/auth/estado").json()
        assert estado["dev_auth_habilitado"] is True
        claves = [p["clave"] for p in estado["perfiles_dev"]]
        assert claves == ["supervisor_a", "supervisor_b", "coordinacion"]

        # Petición con X-Forwarded-For externo se rechaza con 404 incluso con dev_auth activo
        resp_externo = cliente_a.post(
            "/api/auth/dev/ingresar",
            json={"perfil": "coordinacion"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert resp_externo.status_code == 404

        # Perfil desconocido devuelve 400
        assert (
            cliente_a.post(
                "/api/auth/dev/ingresar", json={"perfil": "inexistente"}
            ).status_code
            == 400
        )

        # Supervisor A entra en 1 clic y no tiene acceso a rutas de coordinación
        resp_a = cliente_a.post("/api/auth/dev/ingresar", json={"perfil": "supervisor_a"})
        assert resp_a.status_code == 200
        assert resp_a.json()["usuario"]["rol"] == "supervisor"
        assert resp_a.json()["usuario"]["acepto_datos"] is True
        assert cliente_a.get("/api/auditoria").status_code == 403

        # Supervisor A guarda un análisis aislado y Supervisor B no lo ve
        analisis_a = AnalisisGuardado(
            identificador="",
            numero_proceso="MC-DEV-001-2026",
            objeto="Proceso de prueba Supervisor A",
            creado=datetime.now(timezone.utc),
            actualizado=datetime.now(timezone.utc),
            expediente=Expediente(numero_proceso="MC-DEV-001-2026"),
            informe=InformeSupervision(),
            usuario_id=resp_a.json()["usuario"]["identificador"],
        )
        repo, _ = entorno_seguro._repositorio()
        id_a = repo.guardar(analisis_a)

        resp_b = cliente_b.post("/api/auth/dev/ingresar", json={"perfil": "supervisor_b"})
        assert resp_b.status_code == 200
        assert cliente_b.get("/api/analisis").json()["total"] == 0
        assert cliente_b.get(f"/api/analisis/{id_a}").status_code == 403

        # Cambio directo a Coordinación en la misma sesión: ve todo y queda en auditoría
        resp_coord = cliente_b.post("/api/auth/dev/ingresar", json={"perfil": "coordinacion"})
        assert resp_coord.status_code == 200
        assert resp_coord.json()["usuario"]["rol"] == "coordinacion"
        assert cliente_b.get("/api/analisis").json()["total"] == 1
        acciones = [e["accion"] for e in cliente_b.get("/api/auditoria").json()["eventos"]]
        assert "inicio_sesion_dev" in acciones


def test_dev_auth_fail_fast_en_entorno_productivo(monkeypatch) -> None:
    from app.config import Configuracion

    with pytest.raises(RuntimeError, match="SUPERVISION_COOKIE_SEGURA"):
        Configuracion(dev_auth=True, cookie_segura=True)

    with pytest.raises(RuntimeError, match="URL pública"):
        Configuracion(dev_auth=True, cookie_segura=False, url_publica="https://app.ejemplo.co")

    monkeypatch.setenv("COOLIFY_APP_ID", "app-123")
    with pytest.raises(RuntimeError, match="Coolify"):
        Configuracion(dev_auth=True, cookie_segura=False, url_publica="")


def test_admin_email_promueve_en_google_y_local_y_autoderiva_callback(
    entorno_seguro, monkeypatch
) -> None:
    from app import config

    monkeypatch.setenv("ADMIN_EMAIL", "admin.solo.correo@gmail.com, local.jefe@sena.edu.co")
    monkeypatch.setenv("SUPERVISION_GOOGLE_REDIRECT_URI", "")
    monkeypatch.setenv("SUPERVISION_URL_PUBLICA", "")
    monkeypatch.setattr(entorno_seguro, "CONFIGURACION", config.cargar())

    entorno_seguro._PROVEEDOR_OAUTH._identidades["code_admin_solo"] = IdentidadGoogle(
        sub="google-sub-admin-solo",
        correo="admin.solo.correo@gmail.com",
        nombre="admin.solo.correo@gmail.com",
        correo_verificado=True,
    )

    with TestClient(entorno_seguro.aplicacion) as cliente_g, TestClient(
        entorno_seguro.aplicacion
    ) as cliente_local:
        # 1. Autoderivación detrás de Coolify/Traefik usando X-Forwarded-Proto y X-Forwarded-Host
        resp_inicio = cliente_g.get(
            "/api/auth/google/iniciar",
            headers={
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "super.artnati.org",
            },
            follow_redirects=False,
        )
        assert resp_inicio.status_code == 302
        qs = parse_qs(urlparse(resp_inicio.headers["location"]).query)
        assert qs["redirect_uri"][0] == "https://super.artnati.org/api/auth/google/callback"

        # 2. Al crear cuenta con Google usando solo correo incluido en ADMIN_EMAIL, recibe coordinación
        _iniciar_sesion(cliente_g, "code_admin_solo")
        usuario_g = cliente_g.get("/api/auth/estado").json()["usuario"]
        assert usuario_g["correo"] == "admin.solo.correo@gmail.com"
        assert usuario_g["rol"] == "coordinacion"
        assert cliente_g.get("/api/usuarios").status_code == 200

        # 3. Si un usuario local se registró antes y luego se incluye en ADMIN_EMAIL, asciende al ingresar
        monkeypatch.setenv("ADMIN_EMAIL", "admin.solo.correo@gmail.com")
        monkeypatch.setattr(entorno_seguro, "CONFIGURACION", config.cargar())
        resp_reg = cliente_local.post(
            "/api/auth/registro",
            json={
                "nombre": "Jefe Local",
                "correo": "local.jefe@sena.edu.co",
                "clave": "ClaveSegura2026",
                "acepta_politica": True,
            },
        )
        assert resp_reg.status_code == 201
        assert resp_reg.json()["usuario"]["rol"] == "supervisor"

        monkeypatch.setenv("ADMIN_EMAIL", "admin.solo.correo@gmail.com, local.jefe@sena.edu.co")
        monkeypatch.setattr(entorno_seguro, "CONFIGURACION", config.cargar())
        resp_login = cliente_local.post(
            "/api/auth/ingresar",
            json={"correo": "local.jefe@sena.edu.co", "clave": "ClaveSegura2026"},
        )
        assert resp_login.status_code == 200
        assert resp_login.json()["usuario"]["rol"] == "coordinacion"

