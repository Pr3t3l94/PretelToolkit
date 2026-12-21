"""Utilidades de Windows: permisos, procesos, PowerShell y descargas simples."""
from __future__ import annotations

import base64
import ctypes
import os
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.request

from . import runtime


def enable_dpi_awareness() -> None:
    """Evita que la interfaz se vea borrosa en pantallas al 125/150 %."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> bool:
    """Relanza el programa con UAC. Devuelve False si el usuario cancela o falla."""
    if getattr(sys, "frozen", False):
        args = sys.argv[1:]
        # Un .exe de PyInstaller relanzado desde sí mismo hereda la carpeta temporal
        # (_MEI...) del padre, que se borra al cerrarse este: hay que reiniciar el entorno
        # para que la nueva instancia extraiga la suya.
        for key in list(os.environ):
            if key.startswith(("_PYI", "_MEI")):
                del os.environ[key]
        os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    else:
        args = sys.argv
    params = " ".join(f'"{arg}"' for arg in args)
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, str(runtime.BASE_DIR), 1
    )
    return result > 32


def _run_hidden(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=timeout,
    )


def _run_powershell(script: str, timeout: int = 45, env: dict | None = None) -> str:
    """Ejecuta PowerShell con salida UTF-8 (evita problemas de codificación OEM)."""
    full = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + script
    encoded = base64.b64encode(full.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=timeout,
        env=env,
    )
    return result.stdout.decode("utf-8-sig", errors="replace")


def _curl_path() -> str | None:
    curl = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "curl.exe")
    return curl if os.path.exists(curl) else None


def _fetch_bytes(url: str, timeout: int = 25) -> bytes:
    """GET sencillo; si Python no reconoce el certificado (Windows recién instalado)
    reintenta con el curl.exe de Windows."""
    req = urllib.request.Request(url, headers={"User-Agent": runtime.DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(
            req, context=ssl.create_default_context(), timeout=timeout
        ) as response:
            return response.read()
    except (urllib.error.URLError, ssl.SSLError) as exc:
        reason = getattr(exc, "reason", exc)
        curl = _curl_path()
        if not isinstance(reason, ssl.SSLCertVerificationError) or not curl:
            raise
        result = subprocess.run(
            [curl, "-L", "--fail", "-s", "-S", "-A", runtime.DEFAULT_USER_AGENT, url],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=timeout,
        )
        if result.returncode != 0:
            raise RuntimeError(f"curl.exe falló (código {result.returncode})")
        return result.stdout


def check_internet(timeout: float = 3.0) -> bool:
    """Prueba varios puertos: algunas redes bloquean el 53 pero dejan pasar HTTPS/HTTP."""
    targets = [
        ("1.1.1.1", 443),
        ("8.8.8.8", 53),
        ("1.1.1.1", 53),
        ("www.msftconnecttest.com", 80),
    ]
    for host, port in targets:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False
