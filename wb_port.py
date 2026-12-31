"""Resolve the local workbench HTTP port.

Windows reserves large blocks of the TCP port space for Hyper-V/WSL dynamic
reservations, and the range can change across reboots. The preferred port may
therefore sit inside a reserved block and fail to bind with WSAEACCES
(winerror 10013). Resolve a usable port once, share it through
data/server.port, and let every entry point agree on it.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('AICUT_DATA_DIR', ROOT / 'data')).resolve()
PORT_FILE = DATA / 'server.port'
PID_FILE = DATA / 'server.pid'
PREFERRED_PORT = 9297
FALLBACK_PORTS = (PREFERRED_PORT, 9347, 9547, 11447, 13347, 15447, 16547, 19547, 22547, 23547)


def instance_id():
    import hashlib
    # A restored project may use this installation with its own data directory.
    key = os.path.normcase(str(ROOT)) + '\0' + os.path.normcase(str(DATA))
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def port_is_bindable(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


DIRECT=urllib.request.build_opener(urllib.request.ProxyHandler({}))

def service_is_running(port: int) -> bool:
    try:
        with DIRECT.open('http://127.0.0.1:%d/api/health' % port, timeout=1) as resp:
            result=json.load(resp)
            return result.get('app') == 'yingxu-workbench' and result.get('instance') == instance_id()
    except Exception:
        return False


def process_is_alive(pid: int) -> bool:
    """Report whether a local process id is still running, without extra packages."""
    if pid <= 0:
        return False
    if os.name == 'nt':
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def read_pid_file() -> int | None:
    try:
        text = PID_FILE.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def own_instance_is_running() -> bool:
    """True when the instance recorded in data/server.pid is still alive."""
    pid = read_pid_file()
    return pid is not None and process_is_alive(pid)


def read_port_file() -> int | None:
    try:
        text = PORT_FILE.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def write_port_file(port: int) -> None:
    try:
        PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
        PORT_FILE.write_text(str(port), encoding='utf-8')
    except OSError:
        pass


def resolve_port() -> int:
    """Return the port the workbench should use, or raise when none is free."""
    env = os.environ.get('YINGXU_PORT')
    if env:
        try:
            return int(env)
        except ValueError:
            pass
    recorded = read_port_file()
    if recorded:
        if service_is_running(recorded):
            return recorded
        # Keep the recorded port while it is free, and reuse it when it is still
        # held by our own starting instance, instead of starting a rival
        # instance on the next fallback port.
        if port_is_bindable(recorded) or own_instance_is_running():
            return recorded
    for port in FALLBACK_PORTS:
        if port == recorded:
            continue
        if service_is_running(port) or port_is_bindable(port):
            return port
    if recorded:
        return recorded
    raise RuntimeError('No bindable local port is available for the workbench.')


def base_url(port: int | None = None) -> str:
    return 'http://127.0.0.1:%d' % (port if port is not None else resolve_port())
