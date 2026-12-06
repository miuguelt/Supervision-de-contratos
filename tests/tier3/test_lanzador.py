from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

import pytest

import start


@pytest.fixture
def servidor_estado():
    rutas = {"/api/modificaciones/extraer-excel": {"post": {}}}
    salud = {"estado": "listo"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/salud":
                cuerpo = salud
            elif self.path == "/openapi.json":
                cuerpo = {"paths": rutas}
            else:
                self.send_error(404)
                return
            contenido = json.dumps(cuerpo).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(contenido)))
            self.end_headers()
            self.wfile.write(contenido)

        def log_message(self, _formato, *_args):
            return

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    hilo = Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        yield servidor, rutas, salud
    finally:
        servidor.shutdown()
        hilo.join(timeout=2)
        servidor.server_close()


def test_lanzador_reconoce_servidor_con_ruta_de_carga_excel(servidor_estado) -> None:
    servidor, _rutas, _salud = servidor_estado

    assert start._aplicacion_lista(servidor.server_address[1]) is True


def test_lanzador_detecta_servidor_antiguo_sin_ruta_de_carga(servidor_estado) -> None:
    servidor, rutas, _salud = servidor_estado
    rutas.pop("/api/modificaciones/extraer-excel")

    assert start._aplicacion_lista(servidor.server_address[1]) is False


def test_lanzador_no_confunde_un_servicio_sin_salud_con_la_aplicacion(servidor_estado) -> None:
    servidor, _rutas, salud = servidor_estado
    salud["estado"] = "cargando"

    assert start._aplicacion_lista(servidor.server_address[1]) is False


def test_lanzador_detecta_worker_spawn_huerfano_en_windows(monkeypatch) -> None:
    assert start._child_reloader_pids(set()) == set()
    monkeypatch.setattr(start, "IS_WIN", True)
    monkeypatch.setattr(start, "_ancestor_pids", lambda: {9999})
    monkeypatch.setattr(start.shutil, "which", lambda _cmd: "pwsh.exe")
    salida_simulada = (
        '29416|16624|"C:\\python.exe" "-c" "spawn_main(parent_pid=16624, pipe_handle=664)"\n'
        '9999|1|"pwsh.exe"\n'
        '5555|1234|"otro.exe"\n'
    )
    monkeypatch.setattr(start.subprocess, "check_output", lambda *args, **kwargs: salida_simulada)

    assert start._child_reloader_pids({16624}) == {29416}
