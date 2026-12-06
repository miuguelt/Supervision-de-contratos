#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lanzador multiplataforma (Windows y Ubuntu) para Supervisión de contratos."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"
PID_FILE = LOG_DIR / "start.pid"
IS_WIN = os.name == "nt"
LABEL = 'Supervisión de contratos'
PORTS = [8065]


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("npm_") or key in {
            "NPM_CLI_JS",
            "WERKZEUG_RUN_MAIN",
            "WERKZEUG_SERVER_FD",
            "VIRTUAL_ENV",
            "PYTHONHOME",
        }:
            env.pop(key, None)
    env["PYTHONUNBUFFERED"] = "1"
    if extra:
        env.update(extra)
    return env


def _load_dotenv(*paths: Path) -> dict[str, str]:
    loaded: dict[str, str] = {}
    for path in paths:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            if key and value:
                loaded[key] = value
                os.environ.setdefault(key, value)
    return loaded


def _port_open(port: int, timeout: float = 0.25) -> bool:
    for host in ("127.0.0.1", "localhost"):
        try:
            with socket.create_connection((host, int(port)), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def _wait_ports(ports: list[int], timeout: float = 20.0) -> list[int]:
    if not ports:
        return []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ready = [p for p in ports if _port_open(p, timeout=0.2)]
        if len(ready) == len(ports):
            return ready
        time.sleep(0.25)
    return [p for p in ports if _port_open(p, timeout=0.2)]


def _listening_pids_win(port: int) -> set[int]:
    pids: set[int] = set()
    try:
        out = subprocess.check_output(
            ["netstat", "-ano"],
            text=True,
            encoding="utf-8",
            errors="replace",
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return pids
    pattern = re.compile(rf":{int(port)}\s+.*LISTENING\s+(\d+)\s*$", re.I)
    for line in out.splitlines():
        match = pattern.search(line)
        if match:
            pid = int(match.group(1))
            if pid > 4:
                pids.add(pid)
    return pids


def _listening_pids_posix(port: int) -> set[int]:
    pids: set[int] = set()
    ss_exe = shutil.which("ss")
    if ss_exe:
        try:
            out = subprocess.check_output(
                [ss_exe, "-ltnp"],
                text=True,
                encoding="utf-8",
                errors="replace",
                stderr=subprocess.DEVNULL,
            )
            for line in out.splitlines():
                if f":{int(port)} " in line or f":{int(port)}\t" in line:
                    for match in re.finditer(r"pid=(\d+)", line):
                        pids.add(int(match.group(1)))
        except (OSError, subprocess.SubprocessError):
            pass
    if pids:
        return pids
    lsof_exe = shutil.which("lsof")
    if lsof_exe:
        try:
            out = subprocess.check_output(
                [lsof_exe, f"-tiTCP:{int(port)}", "-sTCP:LISTEN"],
                text=True,
                encoding="utf-8",
                errors="replace",
                stderr=subprocess.DEVNULL,
            )
            for tok in out.split():
                if tok.isdigit():
                    pids.add(int(tok))
        except (OSError, subprocess.SubprocessError):
            pass
    if pids:
        return pids
    # Respaldo puro /proc para sistemas Linux mínimos sin ss/lsof
    target_hex = f"{int(port):04X}"
    inodes: set[str] = set()
    for tcp_file in ("/proc/net/tcp", "/proc/net/tcp6"):
        path = Path(tcp_file)
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            cols = line.split()
            if len(cols) >= 10 and cols[3] == "0A" and cols[1].endswith(f":{target_hex}"):
                inodes.add(cols[9])
    if not inodes:
        return pids
    for proc_dir in Path("/proc").iterdir():
        if not proc_dir.name.isdigit():
            continue
        fd_dir = proc_dir / "fd"
        try:
            for link in fd_dir.iterdir():
                try:
                    target = os.readlink(link)
                except OSError:
                    continue
                if target.startswith("socket:[") and target[8:-1] in inodes:
                    pids.add(int(proc_dir.name))
                    break
        except OSError:
            continue
    return pids


def _listening_pids(port: int) -> set[int]:
    return _listening_pids_win(port) if IS_WIN else _listening_pids_posix(port)


def _ancestor_pids() -> set[int]:
    """Return current PID plus ancestor PIDs so cleanup never kills the caller tree."""
    ancestors: set[int] = {os.getpid()}
    if IS_WIN:
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if ps:
            ps_code = (
                "$map = @{}; "
                "Get-CimInstance Win32_Process | ForEach-Object { $map[[int]$_.ProcessId] = [int]$_.ParentProcessId }; "
                "$cur = __ME__; "
                "for ($i=0; $i -lt 16; $i++) { if ($map.ContainsKey($cur)) { $p = $map[$cur]; if ($p -le 4) { break }; Write-Output $p; $cur = $p } else { break } }"
            )
            cmd = ps_code.replace("__ME__", str(os.getpid()))
            try:
                out = subprocess.check_output(
                    [ps, "-NoProfile", "-Command", cmd],
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    stderr=subprocess.DEVNULL,
                )
                for line in out.splitlines():
                    if line.strip().isdigit():
                        ancestors.add(int(line.strip()))
            except (OSError, subprocess.SubprocessError):
                pass
        return ancestors
    cur = os.getpid()
    for _ in range(16):
        stat_path = Path(f"/proc/{cur}/stat")
        if not stat_path.is_file():
            break
        try:
            parts = stat_path.read_text(encoding="utf-8", errors="replace").split()
            if len(parts) < 4 or not parts[3].isdigit():
                break
            ppid = int(parts[3])
            if ppid <= 1 or ppid in ancestors:
                break
            ancestors.add(ppid)
            cur = ppid
        except OSError:
            break
    return ancestors


def _find_pids_by_cmdline(marker: str) -> set[int]:
    needle = marker.lower()
    found: set[int] = set()
    protected = _ancestor_pids()
    if IS_WIN:
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if ps:
            cmd = (
                "Get-CimInstance Win32_Process | "
                "Where-Object { $_.CommandLine } | "
                "ForEach-Object { \"$($_.ProcessId)|$($_.Name)|$($_.CommandLine)\" }"
            )
            try:
                out = subprocess.check_output(
                    [ps, "-NoProfile", "-Command", cmd],
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    stderr=subprocess.DEVNULL,
                )
                for line in out.splitlines():
                    parts = line.split("|", 2)
                    if len(parts) != 3:
                        continue
                    pid_s, pname, cmdline = parts
                    if not pid_s.strip().isdigit():
                        continue
                    pid = int(pid_s.strip())
                    if pid <= 4 or pid in protected:
                        continue
                    if pname.strip().lower() in ("pwsh.exe", "powershell.exe", "cmd.exe", "conhost.exe"):
                        continue
                    if "start.py" in cmdline.lower():
                        continue
                    if needle in cmdline.lower() or needle == pname.strip().lower():
                        found.add(pid)
            except (OSError, subprocess.SubprocessError):
                pass
        return found
    for proc_dir in Path("/proc").iterdir():
        if not proc_dir.name.isdigit():
            continue
        pid = int(proc_dir.name)
        if pid in protected:
            continue
        try:
            raw = (proc_dir / "cmdline").read_bytes()
            cmdline = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").lower()
            if "start.py" in cmdline:
                continue
            if needle in cmdline:
                found.add(pid)
        except OSError:
            continue
    return found


def _kill_pid(pid: int) -> bool:
    if pid <= 4 or pid == os.getpid():
        return False
    if IS_WIN:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            return True
        except OSError:
            return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
            time.sleep(0.1)
        except OSError:
            return True
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    return True


def _parent_reloader_pids(pids: set[int]) -> set[int]:
    """Include parent reloader PIDs (uvicorn/watchfiles/werkzeug/nodemon) owning listening workers."""
    extra: set[int] = set()
    if not pids:
        return extra
    reloader_re = re.compile(r"uvicorn|watchfiles|werkzeug|nodemon|vite|next", re.I)
    me = os.getpid()
    if IS_WIN:
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if ps:
            pid_filter = " -or ".join("$_.ProcessId -eq " + str(int(p)) for p in pids)
            ps_template = (
                "$procs = Get-CimInstance Win32_Process | Where-Object { __FILTER__ }; "
                "foreach ($pr in $procs) { "
                "if ($pr.ParentProcessId -gt 4) { "
                "$pa = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $pr.ParentProcessId) -EA SilentlyContinue; "
                "if ($pa -and $pa.CommandLine) { Write-Output ($pa.ProcessId.ToString() + '|' + $pa.CommandLine) } "
                "} }"
            )
            cmd = ps_template.replace("__FILTER__", pid_filter)
            try:
                out = subprocess.check_output(
                    [ps, "-NoProfile", "-Command", cmd],
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    stderr=subprocess.DEVNULL,
                )
                for line in out.splitlines():
                    if "|" not in line:
                        continue
                    p_s, cline = line.split("|", 1)
                    if p_s.strip().isdigit() and reloader_re.search(cline):
                        p_id = int(p_s.strip())
                        if p_id > 4 and p_id != me:
                            extra.add(p_id)
            except (OSError, subprocess.SubprocessError):
                pass
        return extra
    for pid in pids:
        stat_path = Path(f"/proc/{pid}/stat")
        if not stat_path.is_file():
            continue
        try:
            parts = stat_path.read_text(encoding="utf-8", errors="replace").split()
            if len(parts) >= 4 and parts[3].isdigit():
                ppid = int(parts[3])
                if ppid > 1 and ppid != me:
                    raw = Path(f"/proc/{ppid}/cmdline").read_bytes()
                    cmdline = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace")
                    if reloader_re.search(cmdline):
                        extra.add(ppid)
        except OSError:
            continue
    return extra


def _child_reloader_pids(pids: set[int]) -> set[int]:
    """Encuentra procesos hijos o workers spawn huérfanos vinculados a ``pids``."""
    extra: set[int] = set()
    if not pids:
        return extra
    protected = _ancestor_pids()
    if IS_WIN:
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if ps:
            cmd = (
                "Get-CimInstance Win32_Process | "
                "ForEach-Object { \"$($_.ProcessId)|$($_.ParentProcessId)|$($_.CommandLine)\" }"
            )
            try:
                out = subprocess.check_output(
                    [ps, "-NoProfile", "-Command", cmd],
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    stderr=subprocess.DEVNULL,
                )
                parent_tokens = tuple(f"parent_pid={int(pid)}" for pid in pids)
                for line in out.splitlines():
                    parts = line.split("|", 2)
                    if len(parts) != 3:
                        continue
                    pid_s, ppid_s, cmdline = parts
                    if not pid_s.strip().isdigit():
                        continue
                    pid = int(pid_s.strip())
                    if pid <= 4 or pid in protected:
                        continue
                    ppid = int(ppid_s.strip()) if ppid_s.strip().isdigit() else 0
                    if ppid in pids or any(tok in cmdline for tok in parent_tokens):
                        extra.add(pid)
            except (OSError, subprocess.SubprocessError):
                pass
        return extra
    for proc_dir in Path("/proc").iterdir():
        if not proc_dir.name.isdigit():
            continue
        pid = int(proc_dir.name)
        if pid in protected:
            continue
        try:
            parts = (proc_dir / "stat").read_text(encoding="utf-8", errors="replace").split()
            if len(parts) >= 4 and parts[3].isdigit() and int(parts[3]) in pids:
                extra.add(pid)
        except OSError:
            continue
    return extra


def _stop_targets(ports: list[int], cmdline_marker: str | None = None) -> int:
    victims: set[int] = set()
    legacy_pids = (
        PID_FILE,
        LOG_DIR / "servidor.pid",
        LOG_DIR / "daemon.pid",
        LOG_DIR / "qrgen.pid",
        LOG_DIR / "flask.pid",
        LOG_DIR / "flask-api.pid",
        LOG_DIR / "live-server.pid",
        LOG_DIR / "processes.pid",
        LOG_DIR / "temperatura.pid",
        LOG_DIR / "backend.pid",
        LOG_DIR / "frontend.pid",
    )
    for pf in legacy_pids:
        if pf.is_file():
            txt = pf.read_text(encoding="utf-8", errors="replace")
            for tok in re.split(r"[\s,]+", txt.strip()):
                if tok.isdigit() and int(tok) > 4:
                    victims.add(int(tok))
            try:
                pf.unlink()
            except OSError:
                pass
    port_pids: set[int] = set()
    for port in ports:
        port_pids.update(_listening_pids(port))
    victims.update(port_pids)
    victims.update(_parent_reloader_pids(port_pids))
    if cmdline_marker:
        victims.update(_find_pids_by_cmdline(cmdline_marker))
    victims.update(_child_reloader_pids(victims))
    stopped = 0
    for pid in sorted(victims):
        if _kill_pid(pid):
            stopped += 1
    if ports and stopped:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and any(_port_open(p, timeout=0.1) for p in ports):
            time.sleep(0.15)
    return stopped


def _open_log_stream(path: Path):
    for _ in range(10):
        try:
            return path.open("w", encoding="utf-8", errors="replace")
        except PermissionError:
            time.sleep(0.15)
    alt = path.with_name(f"{path.stem}_{int(time.time())}{path.suffix}")
    return alt.open("w", encoding="utf-8", errors="replace")


def _spawn_detached(
    argv: list[str],
    cwd: Path,
    log_name: str,
    env: dict[str, str] | None = None,
) -> subprocess.Popen:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    out_path = LOG_DIR / f"{log_name}.log"
    err_path = LOG_DIR / f"{log_name}_error.log"
    out_f = _open_log_stream(out_path)
    err_f = _open_log_stream(err_path)
    kwargs: dict = {
        "cwd": str(cwd),
        "stdin": subprocess.DEVNULL,
        "stdout": out_f,
        "stderr": err_f,
        "env": env or _clean_env(),
        "close_fds": True,
    }
    if IS_WIN:
        kwargs["creationflags"] = (
            subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    else:
        kwargs["start_new_session"] = True
    try:
        return subprocess.Popen(argv, **kwargs)
    finally:
        out_f.close()
        err_f.close()


def _save_pids(pids: list[int]) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    clean = [str(p) for p in pids if p and p > 4]
    PID_FILE.write_text("\n".join(clean), encoding="utf-8")


def _manifest_hash(files: list[Path]) -> str:
    h = hashlib.sha256()
    for f in sorted(files):
        if f.is_file():
            h.update(f.name.encode("utf-8"))
            h.update(f.read_bytes())
    return h.hexdigest()


def _find_or_create_venv(base_dir: Path, manifests: list[Path], force_install: bool = False) -> Path:
    if IS_WIN:
        candidates = (base_dir / ".venv", base_dir / "venv_win", base_dir / "venv", base_dir / ".venv-win")
        rel_py = Path("Scripts") / "python.exe"
        os_tag = "win"
    else:
        candidates = (base_dir / ".venv-linux", base_dir / ".venv", base_dir / "venv_linux", base_dir / "venv")
        rel_py = Path("bin") / "python"
        os_tag = "linux"

    for cand in candidates:
        py = cand / rel_py
        if py.is_file():
            venv_dir = cand
            venv_py = py
            break
    else:
        # Si .venv existe para otro SO (por carpeta compartida), crear entorno propio del SO actual.
        default_venv = base_dir / ".venv"
        if default_venv.exists():
            venv_dir = base_dir / (".venv-win" if IS_WIN else ".venv-linux")
        else:
            venv_dir = default_venv
        venv_py = venv_dir / rel_py
        print(f"[{LABEL}] Creando entorno virtual en {venv_dir.name}...")
        subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
        force_install = True

    req_files = [m for m in manifests if m.is_file()]
    if req_files:
        stamp = venv_dir / f".deps_hash_{os_tag}.txt"
        expected = _manifest_hash(req_files)
        current = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else ""
        if force_install or current != expected:
            print(f"[{LABEL}] Instalando dependencias Python ({req_files[0].name})...")
            preferred = next(
                (m for m in req_files if m.name in ("requirements-dev.txt", "requirements.txt")),
                req_files[0],
            )
            if preferred.name == "pyproject.toml":
                cmd = [str(venv_py), "-m", "pip", "install", "-e", str(base_dir), "--quiet"]
            else:
                cmd = [str(venv_py), "-m", "pip", "install", "-r", str(preferred), "--quiet"]
            subprocess.run(cmd, cwd=str(base_dir), env=_clean_env(), check=True)
            stamp.write_text(expected, encoding="utf-8")
    return venv_py


def _node_cmd(name: str) -> str:
    if IS_WIN:
        found = shutil.which(f"{name}.cmd") or shutil.which(name)
        if found:
            return found
        fallback = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / f"{name}.cmd"
        if fallback.is_file():
            return str(fallback)
        return f"{name}.cmd"
    found = shutil.which(name)
    return found or name


def _ensure_node_modules(node_dir: Path, force_install: bool = False) -> None:
    pkg = node_dir / "package.json"
    if not pkg.is_file():
        return
    nm = node_dir / "node_modules"
    os_tag = "win" if IS_WIN else "linux"
    stamp = nm / f".deps_hash_{os_tag}.txt"
    expected = _manifest_hash([node_dir / "package-lock.json", pkg])
    current = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else ""
    if force_install or not nm.is_dir() or (current and current != expected):
        print(f"[{LABEL}] Instalando dependencias Node en {node_dir.name}...")
        subprocess.run([_node_cmd("npm"), "install"], cwd=str(node_dir), env=_clean_env(), check=True)
        if nm.is_dir():
            stamp.write_text(expected, encoding="utf-8")
    elif nm.is_dir() and not stamp.is_file():
        stamp.write_text(expected, encoding="utf-8")


def _print_status(ports: list[int], marker: str | None = None) -> int:
    any_on = False
    for p in ports:
        up = _port_open(p)
        any_on = any_on or up
        print(f"{LABEL} ({p}): {'ONLINE' if up else 'OFFLINE'}")
    if not ports and marker:
        up = bool(_find_pids_by_cmdline(marker))
        any_on = up
        print(f"{LABEL}: {'ONLINE' if up else 'OFFLINE'}")
    return 0 if any_on else 1


def _run_foreground(procs: list[subprocess.Popen]) -> int:
    try:
        while any(p.poll() is None for p in procs):
            time.sleep(0.4)
    except KeyboardInterrupt:
        print(f"\n[{LABEL}] Deteniendo...")
        for p in procs:
            if p.poll() is None:
                p.terminate()
    return 0


SERVICE_DIR = ROOT / '.'
PORT = 8065
HEALTH = '/salud'
MANIFESTS = [ROOT / "requirements-dev.txt", ROOT / "requirements.txt", ROOT / "pyproject.toml"]
# Sin recarga automática por omisión. El vigilante de archivos reinicia el servidor con cada
# guardado en ``app/``, y cada reinicio vacía la memoria de lecturas: el primer documento que
# se abra después vuelve a pagar su extracción completa. Con
# ``SUPERVISION_RECARGA_AUTOMATICA=1`` se activa para desarrollar.
_RECARGA = os.environ.get("SUPERVISION_RECARGA_AUTOMATICA", "").strip() in {"1", "si", "sí"}
LAUNCH_TEMPLATE = ['-m', 'uvicorn', 'app.main:aplicacion', '--host', '127.0.0.1', '--port', '8065']
if _RECARGA:
    LAUNCH_TEMPLATE += ['--reload', '--reload-dir', 'app']
PRE_STEPS = []


def _leer_json(url: str, timeout: float = 1.5) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            datos = json.loads(resp.read().decode("utf-8", errors="replace"))
            return datos if isinstance(datos, dict) else None
    except (OSError, urllib.error.URLError, ValueError):
        return None


def _aplicacion_lista(port: int, timeout: float = 1.5) -> bool:
    """Verifica que el servidor en ``port`` esté sano y exponga la ruta de carga Excel."""
    base = f"http://127.0.0.1:{int(port)}"
    salud = _leer_json(f"{base}{HEALTH}", timeout=timeout)
    if not salud or salud.get("estado") != "listo":
        return False
    esquema = _leer_json(f"{base}/openapi.json", timeout=timeout)
    if not esquema:
        return False
    rutas = esquema.get("paths")
    return isinstance(rutas, dict) and "/api/modificaciones/extraer-excel" in rutas


def _wait_app_ready(port: int, timeout: float = 22.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _aplicacion_lista(port, timeout=1.5):
            return True
        time.sleep(0.35)
    return _aplicacion_lista(port, timeout=1.5)


def main() -> int:
    parser = argparse.ArgumentParser(description=f"Lanzador de {LABEL}")
    parser.add_argument("--daemon", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()

    if args.stop:
        stopped = _stop_targets(PORTS, cmdline_marker="app.main:aplicacion")
        print(f"{LABEL} detenido ({stopped} proceso(s))")
        return 0
    if args.status:
        return _print_status(PORTS)

    _load_dotenv(ROOT / ".env", SERVICE_DIR / ".env")
    venv_py = _find_or_create_venv(ROOT, MANIFESTS, force_install=args.install)
    _stop_targets(PORTS, cmdline_marker="app.main:aplicacion")
    time.sleep(0.25)
    if _port_open(PORT, timeout=0.2):
        print(
            f"ERROR: el puerto {PORT} sigue ocupado después de detener procesos previos.",
            file=sys.stderr,
        )
        return 1

    extra_env = {}
    env = _clean_env(extra_env)
    for step in PRE_STEPS:
        step_argv = [str(venv_py), *step] if step[0] != "__FLASK__" else [str(venv_py), "-m", "flask", *step[1:]]
        subprocess.run(step_argv, cwd=str(SERVICE_DIR), env=env, check=True)

    argv = [str(venv_py), *[part.replace("{PORT}", str(PORT)) for part in LAUNCH_TEMPLATE]]
    if args.daemon:
        proc = _spawn_detached(argv, SERVICE_DIR, "servidor", env=env)
        ready = _wait_ports(PORTS, timeout=22.0) and _wait_app_ready(PORT, timeout=22.0)
        pids = [proc.pid]
        for p in PORTS:
            pids.extend(_listening_pids(p))
        pids.extend(_child_reloader_pids(set(pids)))
        _save_pids(pids)
        if ready:
            print(f"OK {LABEL} en http://127.0.0.1:{PORT}{HEALTH}")
            return 0
        print(
            f"ERROR: la versión actual en el puerto {PORT} no respondió a tiempo. Revise logs/servidor_error.log",
            file=sys.stderr,
        )
        return 1

    print(f"=== {LABEL} | http://127.0.0.1:{PORT} ===")
    proc = subprocess.Popen(argv, cwd=str(SERVICE_DIR), env=env)
    return _run_foreground([proc])


if __name__ == "__main__":
    raise SystemExit(main())
