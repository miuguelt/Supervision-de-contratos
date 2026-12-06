"""Mide la latencia del servidor mientras el archivo de respaldos crece.

Uso: ``python herramientas/medir_cadencia_respaldos.py <intervalo_segundos> <vueltas>``.
Con ``0`` en el intervalo se reproduce el comportamiento anterior a ADR-008, una
instantánea comprimida por cada análisis.

Reproduce lo que hace la suite de interfaz: cargar el expediente de ejemplo y analizarlo,
una vez por iteración, contra un servidor real con su propio almacén temporal. Tras cada
iteración mide cuánto tarda el endpoint más barato que existe.
"""

from __future__ import annotations

import os
import subprocess
import sys
import socket
import time
import shutil
import tempfile

import httpx

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VUELTAS = int(sys.argv[2]) if len(sys.argv) > 2 else 12
INTERVALO = sys.argv[1] if len(sys.argv) > 1 else "900"


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> int:
    base_tmp = tempfile.mkdtemp(prefix="medir-cadencia-")
    entorno = dict(os.environ)
    entorno.update(
        {
            "SUPERVISION_ALMACEN": os.path.join(base_tmp, "almacen"),
            "SUPERVISION_SQLITE_RUTA": os.path.join(base_tmp, "supervision.db"),
            "SUPERVISION_RESPALDOS": os.path.join(base_tmp, "respaldos"),
            "SUPERVISION_MOTOR_BD": "sqlite",
            "SUPERVISION_FUENTES_HABILITADAS": "",
            "SUPERVISION_IA_PROVEEDOR": "ninguno",
            "SUPERVISION_INTERVALO_INSTANTANEAS": INTERVALO,
            "PYTHONPATH": RAIZ,
            "PYTHONIOENCODING": "utf-8",
        }
    )
    puerto = puerto_libre()
    registro = open(os.path.join(base_tmp, "servidor.log"), "w", encoding="utf-8")
    proceso = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:aplicacion",
         "--host", "127.0.0.1", "--port", str(puerto), "--log-level", "warning"],
        cwd=RAIZ, env=entorno, stdout=registro, stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{puerto}"
    limite = time.time() + 90
    while time.time() < limite:
        try:
            if httpx.get(f"{base}/salud", timeout=15).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.3)
    else:
        proceso.terminate()
        print("el servidor no arrancó")
        return 1

    print(f"intervalo={INTERVALO} s, {VUELTAS} vueltas")
    print("vuelta  respaldos(MB)  zips  latencia /salud (s)")
    try:
        for vuelta in range(1, VUELTAS + 1):
            ejemplo = httpx.post(f"{base}/api/expedientes/ejemplo", timeout=300).json()
            httpx.post(
                f"{base}/api/expedientes/{ejemplo['expediente']}/analizar", timeout=300
            )
            peor = 0.0
            for _ in range(5):
                inicio = time.monotonic()
                httpx.get(f"{base}/salud", timeout=120)
                peor = max(peor, time.monotonic() - inicio)
            carpeta = os.path.join(base_tmp, "respaldos")
            total = sum(
                os.path.getsize(os.path.join(r, n))
                for r, _, ns in os.walk(carpeta)
                for n in ns
            )
            inst = os.path.join(carpeta, "instantaneas")
            zips = len([n for n in os.listdir(inst)]) if os.path.isdir(inst) else 0
            print(f"{vuelta:>6}  {total / 1e6:>13.0f}  {zips:>4}  {peor:>18.3f}")
    finally:
        proceso.terminate()
        try:
            proceso.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proceso.kill()
        registro.close()
        shutil.rmtree(base_tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
