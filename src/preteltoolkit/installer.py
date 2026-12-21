"""Ejecución de instaladores, winget y Windows Update."""
from __future__ import annotations

import ctypes
import functools
import os
import shutil
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from . import logs, runtime, winutil
from .models import Program


@functools.lru_cache(maxsize=1)
def winget_available() -> bool:
    try:
        r = winutil._run_hidden(["winget", "--version"], timeout=10)
        return r.returncode == 0
    except Exception:
        return False


def describe_exit_code(code: int | None) -> str:
    if code is None:
        return ""
    masked = code & 0xFFFFFFFF
    if masked in runtime.EXIT_CODE_HINTS:
        return runtime.EXIT_CODE_HINTS[masked]
    if masked in runtime.WINGET_ERROR_HINTS:
        return runtime.WINGET_ERROR_HINTS[masked]
    return ""


def install_via_winget(winget_id: str, source: str | None = None) -> int:
    cmd = [
        "winget",
        "install",
        "--id",
        winget_id,
        "-e",
        "--accept-package-agreements",
        "--accept-source-agreements",
        "--silent",
        "--disable-interactivity",
    ]
    if source:
        cmd += ["--source", source]
    logs.log_message(f"winget: {' '.join(cmd)}")
    # TimeoutExpired se propaga para que quien llama pueda caer a la descarga directa.
    completed = subprocess.run(
        cmd, creationflags=subprocess.CREATE_NO_WINDOW, timeout=runtime.INSTALLER_TIMEOUT
    )
    code = completed.returncode & 0xFFFFFFFF
    if code in runtime.WINGET_OK_CODES:
        logs.log_message(f"winget: {runtime.WINGET_OK_CODES[code]}.")
        return 0
    return code


def build_install_command(installer: Path, args: list[str]) -> list[str]:
    if installer.suffix.lower() == ".msi":
        return ["msiexec", "/i", str(installer), *args]
    return [str(installer), *args]


def prepare_sidecar_files(program: Program, target_dir: Path) -> list[str]:
    """Copia junto al instalador los archivos auxiliares del programa (por ejemplo,
    la licencia rarreg.key de WinRAR). Devuelve los mensajes para mostrar en la interfaz.

    Las rutas de software.json son relativas a la carpeta de PretelToolkit y no pueden
    salir de ella. Si el archivo no existe se avisa y el programa se instala igualmente.
    """
    notes: list[str] = []
    base = runtime.BASE_DIR.resolve()
    for relative in program.sidecar_files or []:
        source = (base / relative).resolve()
        try:
            source.relative_to(base)
        except ValueError:
            notes.append(
                f"AVISO: el archivo auxiliar '{relative}' apunta fuera de la carpeta "
                "de PretelToolkit; se ignora."
            )
            continue
        target = (target_dir / source.name).resolve()
        if source == target:
            notes.append(f"Archivo auxiliar ya presente: {target.name}")
            continue
        if not source.is_file():
            if target.is_file():
                notes.append(f"Archivo auxiliar ya presente: {target.name}")
            else:
                notes.append(
                    f"AVISO: no se encontró '{relative}'; {program.name} se instalará "
                    f"sin ese archivo. Guárdalo en {target_dir} como '{target.name}'."
                )
            continue
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        except OSError as exc:
            notes.append(f"AVISO: no se pudo copiar '{relative}': {exc}")
            continue
        notes.append(f"Archivo auxiliar preparado: {target.name}")
    return notes


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


SEE_MASK_NOCLOSEPROCESS = 0x00000040
SEE_MASK_NOASYNC = 0x00000100
SEE_MASK_FLAG_NO_UI = 0x00000400  # sin cuadros de error de Windows (el UAC sí se muestra)
ERROR_CANCELLED = 1223
WAIT_TIMEOUT = 0x00000102


def _shell_execute_wait(
    exe: str,
    params: str,
    directory: str | None,
    verb: str = "runas",
    timeout: int = runtime.INSTALLER_TIMEOUT,
) -> int:
    """Lanza un proceso (con UAC si verb='runas'), ESPERA a que termine y devuelve su
    código de salida. ShellExecuteW no espera: antes se daba por instalado un
    programa que solo acababa de empezar."""
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    info = _SHELLEXECUTEINFOW()
    for attempt in range(3):
        info = _SHELLEXECUTEINFOW()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI
        info.lpVerb = verb
        info.lpFile = exe
        info.lpParameters = params or None
        info.lpDirectory = directory
        info.nShow = 1
        if shell32.ShellExecuteExW(ctypes.byref(info)):
            break
        error = ctypes.get_last_error()
        if error == ERROR_CANCELLED:
            raise RuntimeError(
                "Se canceló la ventana de permisos (UAC): no se concedieron "
                "permisos de administrador."
            )
        # 2/3/32: archivo recién descargado todavía bloqueado (antivirus/SmartScreen).
        if error in (2, 3, 32) and attempt < 2:
            time.sleep(2)
            continue
        raise RuntimeError(
            f"No se pudo lanzar el instalador con permisos de administrador (error {error})."
        )

    handle = info.hProcess
    if not handle:
        raise RuntimeError("Windows no devolvió el proceso del instalador; no se puede confirmar.")
    try:
        if kernel32.WaitForSingleObject(handle, timeout * 1000) == WAIT_TIMEOUT:
            kernel32.TerminateProcess(handle, 1)
            raise RuntimeError(
                f"El instalador no terminó en {timeout // 60} minutos y se ha cancelado."
            )
        code = wintypes.DWORD(0)
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise RuntimeError("No se pudo leer el código de salida del instalador.")
        return int(code.value)
    finally:
        kernel32.CloseHandle(handle)


def run_installer(installer: Path, args: list[str], requires_admin: bool) -> int:
    command = build_install_command(installer, args)
    logs.log_message(f"Ejecutando: {' '.join(command)}")
    workdir = str(installer.parent)

    if requires_admin and not winutil.is_admin():
        if installer.suffix.lower() == ".msi":
            exe = "msiexec"
            params = " ".join(f'"{arg}"' for arg in command[1:])
        else:
            exe = str(installer)
            params = " ".join(f'"{arg}"' for arg in args)
        return _shell_execute_wait(exe, params, workdir)

    last_exc: OSError | None = None
    for attempt in range(3):
        try:
            completed = subprocess.run(
                command,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=runtime.INSTALLER_TIMEOUT,
                cwd=workdir,
            )
            return completed.returncode
        except OSError as exc:  # archivo aún bloqueado por el antivirus
            last_exc = exc
            time.sleep(2)
    raise RuntimeError(f"No se pudo ejecutar el instalador: {last_exc}")


def trigger_windows_update() -> str:
    """Abre Windows Update y pide un escaneo (UsoClient), informando de verdad."""
    parts: list[str] = []
    try:
        os.startfile("ms-settings:windowsupdate")
        parts.append("pantalla de Windows Update abierta")
    except OSError as exc:
        parts.append(f"no se pudo abrir Windows Update ({exc})")
    try:
        result = winutil._run_hidden(["UsoClient.exe", "StartInteractiveScan"], timeout=30)
        if result.returncode == 0:
            parts.append("escaneo solicitado")
        else:
            parts.append(f"UsoClient devolvió {result.returncode}")
    except Exception:
        parts.append("UsoClient no disponible")
    return "Windows Update: " + "; ".join(parts)
