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

