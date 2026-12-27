"""Tier 2 — Regresiones de la auditoría del 23 de diciembre de 2026.

Cada prueba nace de un defecto reproducido: cambios simultáneos que se pisaban, archivos ajenos
que se podían borrar, respaldos sin pagos ni propietario y descargas que respondían 500.
"""

from __future__ import annotations

import io
import itertools
import json
import os
import threading
import time
import zipfile
from datetime import datetime, timezone
from decimal import Decimal

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.adaptadores.serializacion import a_dict
from app.dominio.modelos import (
    Expediente,
    Garantia,
    InformeSupervision,
    ItemPrecio,
    RegistroPresupuestal,
)
from app.puertos.repositorio import AnalisisGuardado
from tests.tier2.test_seguridad_y_usuarios import (  # noqa: F401 - fixture compartida
    _iniciar_sesion,
    entorno_seguro,
)

pytestmark = pytest.mark.tier2

CLAVE_VALIDA = "ClaveSegura2026"


@pytest.fixture()
def servidor(entorno_seguro, monkeypatch):  # noqa: F811
    """Aplicación real sobre SQLite temporal, sin exigir sesión."""
    monkeypatch.setattr(entorno_seguro.CONFIGURACION, "auth_obligatoria", False)
    return entorno_seguro


def _contrato(proceso: str = "MC-CGAO-001-2026", usuario_id: str = "") -> AnalisisGuardado:
    ahora = datetime.now(timezone.utc)
    return AnalisisGuardado(
        identificador="",
        numero_proceso=proceso,
        objeto="Compra de señalización",
        creado=ahora,
        actualizado=ahora,
        expediente=Expediente(
            numero_proceso=proceso,
            numero_contrato="CO1.PCCNTR.1234",
            objeto="Compra de señalización",
            adjudicatario="ACME SAS",
            nit_adjudicatario="900123456-7",
            valor_adjudicado=Decimal("2000000"),
            registro_presupuestal=RegistroPresupuestal(numero="79020"),
            items=(
                ItemPrecio(numero=1, descripcion="Señal", unidad="Unidad", cantidad=Decimal(5)),
            ),
        ),
        informe=InformeSupervision(garantias=(Garantia(titulo="Póliza de cumplimiento", numero_poliza="P-1"),)),
        usuario_id=usuario_id,
    )


def _guardar(main, analisis: AnalisisGuardado) -> str:
    repositorio, _ = main._repositorio()
    return repositorio.guardar(analisis)


def _leer(main, clave: str) -> AnalisisGuardado:
    repositorio, _ = main._repositorio()
    guardado = repositorio.obtener(clave)
    assert guardado is not None
    return guardado


def _en_paralelo(main, monkeypatch, primera, segunda, lectura: int = 1) -> None:
    """Cruza dos peticiones: la primera lee el contrato y solo sigue cuando la segunda acaba.

    ``lectura`` dice en cuál de sus lecturas se detiene la primera.

    Si las rutas comparten candado, la segunda espera su turno y la pausa vence sola.
    """
    repositorio, _ = main._repositorio()
    original = repositorio.obtener
    leyo, termino = threading.Event(), threading.Event()
    errores: list[BaseException] = []
    lecturas = itertools.count(1)

    def obtener(identificador):
        resultado = original(identificador)
        if next(lecturas) == lectura:
            leyo.set()
            termino.wait(1.5)
        return resultado

    monkeypatch.setattr(repositorio, "obtener", obtener)

    def correr(accion, al_final=None):
        try:
            respuesta = accion()
            assert respuesta.status_code < 300, respuesta.text
        except BaseException as error:  # noqa: BLE001 - se relanza en el hilo principal
            errores.append(error)
        finally:
            if al_final is not None:
                al_final.set()

    uno = threading.Thread(target=correr, args=(primera,))
    dos = threading.Thread(target=correr, args=(segunda, termino))
    uno.start()
    assert leyo.wait(20)
    dos.start()
    uno.join(60)
    dos.join(60)
    monkeypatch.setattr(repositorio, "obtener", original)
    assert not errores, errores


def _activar_enlace(cliente: TestClient, clave: str) -> tuple[str, str]:
    r = cliente.post(f"/api/analisis/{clave}/entrega/enlace", json={"activo": True})
    assert r.status_code == 200, r.text
    r = cliente.post(f"/api/analisis/{clave}/entrega/sincronizar")
    verificacion = r.json()["verificacion"]
    return verificacion["token_publico"], verificacion["elementos"][0]["identificador"]


# ------------------------------------------------------------------ cambios simultáneos


@pytest.mark.parametrize("operacion", ["pago", "informe", "garantia", "items"])
def test_una_recepcion_publica_no_se_pierde_por_otro_guardado(
    servidor, monkeypatch, operacion
) -> None:
    clave = _guardar(servidor, _contrato())
    with TestClient(servidor.aplicacion) as supervisor, TestClient(
        servidor.aplicacion
    ) as almacen:
        token, elemento = _activar_enlace(supervisor, clave)
        informe = a_dict(_leer(servidor, clave).informe)
        acciones = {
            "pago": lambda: supervisor.post(
                f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"}
            ),
            "informe": lambda: supervisor.put(
                f"/api/analisis/{clave}/informe", json={"informe": informe}
            ),
            "garantia": lambda: supervisor.post(
                f"/api/analisis/{clave}/garantias/0/aplicar-verificacion",
                json={"texto_portal": "Póliza número P-1 estado VIGENTE expedida"},
            ),
            "items": lambda: supervisor.post(
                "/api/modificaciones/parsear",
                json={
                    "analisis_id": clave,
                    "texto": "Descripción;Unidad;Cantidad;Valor unitario\nSeñal;Unidad;2;1000",
                },
            ),
        }
        _en_paralelo(
            servidor,
            monkeypatch,
            acciones[operacion],
            lambda: almacen.patch(
                f"/api/publico/entregas/{token}/recibidas/partida",
                json={"elemento_id": elemento, "cantidad": "2", "verificado_por": "Almacén"},
            ),
            lectura=2 if operacion == "items" else 1,
        )

    recibidas = _leer(servidor, clave).verificacion_entrega.recibidas
    assert len(recibidas) == 1, "la recepción pública se perdió"
    assert recibidas[0].partidas


def test_guardar_el_informe_no_borra_un_pago_creado_al_tiempo(servidor, monkeypatch) -> None:
    clave = _guardar(servidor, _contrato())
    informe = a_dict(_leer(servidor, clave).informe)
    with TestClient(servidor.aplicacion) as uno, TestClient(servidor.aplicacion) as dos:
        _en_paralelo(
            servidor,
            monkeypatch,
            lambda: uno.put(f"/api/analisis/{clave}/informe", json={"informe": informe}),
            lambda: dos.post(f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"}),
        )
    assert len(_leer(servidor, clave).gestion_pagos.tramites) == 1


# ------------------------------------------------------------------ acceso


def _registrar(cliente: TestClient, correo: str):
    return cliente.post(
        "/api/auth/registro",
        json={
            "nombre": "Persona Local",
            "correo": correo,
            "clave": CLAVE_VALIDA,
            "acepta_politica": True,
        },
    )


def test_registrar_un_correo_de_coordinacion_no_otorga_el_rol(entorno_seguro) -> None:  # noqa: F811
    correo = "coordinador.cgao@gmail.com"
    with TestClient(entorno_seguro.aplicacion) as cliente:
        assert _registrar(cliente, correo).json()["usuario"]["rol"] == "supervisor"
        r = cliente.post("/api/auth/ingresar", json={"correo": correo, "clave": CLAVE_VALIDA})
        assert r.json()["usuario"]["rol"] == "supervisor"
        assert cliente.get("/api/usuarios").status_code == 403


def test_vincular_con_google_invalida_la_contrasena_y_la_sesion_previas(entorno_seguro) -> None:  # noqa: F811
    """Quien registró antes un correo ajeno no conserva la entrada cuando llega su dueño."""
    correo = "coordinador.cgao@gmail.com"
    with TestClient(entorno_seguro.aplicacion) as intruso, TestClient(
        entorno_seguro.aplicacion
    ) as duena:
        assert _registrar(intruso, correo).status_code == 201
        assert intruso.get("/api/analisis").status_code == 200

        _iniciar_sesion(duena, "code_coord")
        assert duena.get("/api/auth/estado").json()["usuario"]["rol"] == "coordinacion"

        assert intruso.get("/api/analisis").status_code == 401
        r = intruso.post("/api/auth/ingresar", json={"correo": correo, "clave": CLAVE_VALIDA})
        assert r.status_code == 401


def test_no_se_borra_un_archivo_del_expediente_de_otra_persona(entorno_seguro) -> None:  # noqa: F811
    with TestClient(entorno_seguro.aplicacion) as a, TestClient(entorno_seguro.aplicacion) as b:
        _iniciar_sesion(a, "code_sup_a")
        _iniciar_sesion(b, "code_sup_b")
        r = a.post(
            "/api/expedientes", files=[("archivos", ("nota.xml", b"<nota/>", "text/xml"))]
        )
        assert r.status_code == 200, r.text
        carpeta = r.json()["expediente"]
        nombre = r.json()["documentos"][0]["nombre"]

        assert b.delete(f"/api/expedientes/{carpeta}/archivos/{nombre}").status_code == 403
        assert a.get(f"/api/expedientes/{carpeta}/archivos/{nombre}").status_code == 200
        assert a.delete(f"/api/expedientes/{carpeta}/archivos/{nombre}").status_code == 200


def test_analizar_no_reemplaza_el_contrato_de_otra_persona(entorno_seguro) -> None:  # noqa: F811
    with TestClient(entorno_seguro.aplicacion) as a, TestClient(entorno_seguro.aplicacion) as b:
        _iniciar_sesion(a, "code_sup_a")
        _iniciar_sesion(b, "code_sup_b")
        archivo_a = [("archivos", ("nota.xml", b"<nota/>", "text/xml"))]
        archivo_b = [("archivos", ("otra.xml", b"<otra/>", "text/xml"))]
        ajeno = a.post("/api/expedientes", files=archivo_a).json()["analisis"]
        propia = b.post("/api/expedientes", files=archivo_b).json()["expediente"]
        antes = _leer(entorno_seguro, ajeno).metadatos["carpeta"]

        r = b.post(f"/api/expedientes/{propia}/analizar", json={"analisis_id": ajeno})
        assert r.status_code == 403
        assert _leer(entorno_seguro, ajeno).metadatos["carpeta"] == antes


# ------------------------------------------------------------------ respaldos


def test_el_respaldo_de_un_contrato_conserva_pagos_y_propietario(servidor) -> None:
    clave = _guardar(servidor, _contrato(usuario_id="usuario-9"))
    with TestClient(servidor.aplicacion) as cliente:
        cliente.post(f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"})
        paquete = cliente.get(f"/api/analisis/{clave}/respaldo.zip").content
        repositorio, _ = servidor._repositorio()
        assert repositorio.eliminar(clave)
        r = cliente.post(
            "/api/respaldos/restaurar",
            files={"archivo": ("respaldo.zip", paquete, "application/zip")},
        )
        assert r.status_code == 200, r.text
    restaurado = _leer(servidor, r.json()["analisis"])
    assert len(restaurado.gestion_pagos.tramites) == 1
    assert restaurado.usuario_id == "usuario-9"


def test_un_respaldo_antiguo_sin_pagos_no_borra_los_actuales(servidor) -> None:
    clave = _guardar(servidor, _contrato())
    with TestClient(servidor.aplicacion) as cliente:
        cliente.post(f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"})
        datos = servidor.respaldos._serializar_analisis(_leer(servidor, clave))
        datos.pop("gestion_pagos", None)
        datos.pop("usuario_id", None)
        bufer = io.BytesIO()
        with zipfile.ZipFile(bufer, "w") as zf:
            zf.writestr("contrato.json", json.dumps(datos))
        r = cliente.post(
            "/api/respaldos/restaurar",
            files={"archivo": ("viejo.zip", bufer.getvalue(), "application/zip")},
        )
        assert r.status_code == 200, r.text
    assert len(_leer(servidor, clave).gestion_pagos.tramites) == 1


def test_un_respaldo_que_falla_queda_a_la_vista(servidor, monkeypatch, caplog) -> None:
    repositorio, _ = servidor._repositorio()

    def reventar(_ruta):
        raise OSError("disco lleno")

    with TestClient(servidor.aplicacion) as cliente:
        with monkeypatch.context() as parche:
            parche.setattr(repositorio, "copia_seguridad_en", reventar)
            servidor._respaldar_ahora(repositorio)
        estado = cliente.get("/api/respaldos").json()
        assert "disco lleno" in estado["ultimo_error"]
        assert estado["ultimo_error_utc"]
        assert "disco lleno" in caplog.text

        servidor._respaldar_ahora(repositorio)
        assert cliente.get("/api/respaldos").json()["ultimo_error"] == ""


def test_al_arrancar_se_pone_al_dia_un_respaldo_atrasado(servidor) -> None:
    """Cerrar el proceso a la fuerza puede dejar la última mutación sin respaldar."""
    clave = _guardar(servidor, _contrato("MC-UNO-2026"))
    repositorio, _ = servidor._repositorio()
    servidor._respaldar_ahora(repositorio)
    assert servidor.respaldos.estado()["total_contratos"] == 1
    time.sleep(0.05)
    _guardar(servidor, _contrato("MC-DOS-2026"))

    with TestClient(servidor.aplicacion) as cliente:
        assert servidor._respaldo_en_segundo_plano.esperar(30)
        assert cliente.get("/api/respaldos").json()["total_contratos"] == 2
    assert clave


def test_una_instantanea_con_fecha_apenas_futura_cuenta_como_reciente(servidor) -> None:
    """El reloj del disco puede ir unos milisegundos por delante del reloj del proceso."""
    from app.servicios.respaldos import ServicioRespaldos

    carpeta = servidor.respaldos.carpeta_instantaneas
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, "respaldo_x.zip")
    with open(ruta, "wb") as archivo:
        archivo.write(b"zip")

    futuro = time.time() + 0.5
    os.utime(ruta, (futuro, futuro))
    assert ServicioRespaldos(raiz=servidor.respaldos.raiz).instantanea_vencida(900) is False

    lejano = time.time() + 86400
    os.utime(ruta, (lejano, lejano))
    assert ServicioRespaldos(raiz=servidor.respaldos.raiz).instantanea_vencida(900) is True


# ------------------------------------------------------------------ descargas y entradas


@pytest.mark.parametrize("acta", ["001/2026", "3 – A", "..\\..\\fuera", 'a"b\r\nX: 1'])
def test_los_formatos_descargan_con_cualquier_numero_de_acta(servidor, acta) -> None:
    clave = _guardar(servidor, _contrato("MC/CGAO – 7"))
    with TestClient(servidor.aplicacion, raise_server_exceptions=False) as cliente:
        r = cliente.post(f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"}).json()
        pago = r["tramite_creado_id"]
        datos = {**r["tramites"][0]["tramite"]["acta_recibo"], "acta_numero": acta}
        r = cliente.put(f"/api/analisis/{clave}/pagos/{pago}", json={"acta_recibo": datos})
        assert r.status_code == 200, r.text

        suelto = cliente.get(f"/api/analisis/{clave}/pagos/{pago}/formato/gil-f-010")
        assert suelto.status_code == 200, suelto.text
        hoja = openpyxl.load_workbook(io.BytesIO(suelto.content))
        assert hoja.worksheets
        assert "x" not in {k.lower() for k in suelto.headers}

        juntos = cliente.get(f"/api/analisis/{clave}/pagos/{pago}/formatos.zip")
        assert juntos.status_code == 200, juntos.text
        nombres = zipfile.ZipFile(io.BytesIO(juntos.content)).namelist()
        assert len(nombres) == 3
        assert not any("/" in n or "\\" in n for n in nombres)

        assert cliente.get(f"/api/analisis/{clave}/respaldo.zip").status_code == 200


def test_los_instructivos_ausentes_no_se_ofrecen(servidor, monkeypatch) -> None:
    from app.servicios import rutas_pagos

    clave = _guardar(servidor, _contrato())
    monkeypatch.setitem(
        rutas_pagos._INSTRUCTIVOS_PERMITIDOS, "registro-siif", ("no-existe.pdf", "x.pdf", "SIIF")
    )
    monkeypatch.setitem(
        rutas_pagos._INSTRUCTIVOS_PERMITIDOS, "tramite-pagos-2026", (__file__, "y.pdf", "Pagos")
    )
    with TestClient(servidor.aplicacion) as cliente:
        ofrecidos = cliente.get(f"/api/analisis/{clave}/pagos").json()["instructivos"]
        pagina = cliente.get("/").text
        assert "/api/instructivos/registro-siif" not in pagina
        assert "/api/instructivos/tramite-pagos-2026" in pagina
        monkeypatch.setitem(
            rutas_pagos._INSTRUCTIVOS_PERMITIDOS, "tramite-pagos-2026", ("no-existe.pdf", "y.pdf", "P")
        )
        assert "titulo-instructivos-2026" not in cliente.get("/").text
    assert [i["slug"] for i in ofrecidos] == ["tramite-pagos-2026"]


@pytest.mark.parametrize("cuerpo", ["{mal", "[]", '"texto"', "\xff"])
@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [
        ("PUT", "/api/perfil-supervisor"),
        ("PUT", "/api/analisis/{clave}/informe"),
        ("POST", "/api/analisis/{clave}/pagos"),
        ("POST", "/api/analisis/{clave}/entrega/enlace"),
        ("POST", "/api/modificaciones/parsear"),
        ("POST", "/api/auth/ingresar"),
    ],
)
def test_un_cuerpo_mal_formado_responde_400(servidor, metodo, ruta, cuerpo) -> None:
    clave = _guardar(servidor, _contrato())
    with TestClient(servidor.aplicacion, raise_server_exceptions=False) as cliente:
        r = cliente.request(
            metodo,
            ruta.format(clave=clave),
            content=cuerpo.encode("latin-1"),
            headers={"Content-Type": "application/json"},
        )
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str)


def test_un_anio_de_cobro_no_numerico_responde_400(servidor) -> None:
    clave = _guardar(servidor, _contrato())
    with TestClient(servidor.aplicacion, raise_server_exceptions=False) as cliente:
        r = cliente.post(f"/api/analisis/{clave}/pagos", json={"naturaleza": "bienes"}).json()
        pago = r["tramite_creado_id"]
        r = cliente.put(f"/api/analisis/{clave}/pagos/{pago}", json={"anio_cobro": "dos mil"})
    assert r.status_code == 400
