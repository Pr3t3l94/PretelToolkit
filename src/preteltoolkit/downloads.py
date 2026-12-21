"""Descargas: archivo temporal, validación, caché con índice y verificación."""
from __future__ import annotations

import hashlib
import json
import os
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import logs, nvidia, runtime, winutil
from .models import Program

_cache_lock = threading.RLock()


def _looks_like_installer(path: Path, suffix: str | None = None) -> bool:
    suffix = (suffix or path.suffix).lower()
    try:
        with path.open("rb") as f:
            head = f.read(8)
    except OSError:
        return False
    if suffix == ".exe":
        return head.startswith(b"MZ")
    if suffix == ".msi":
        return head.startswith(b"\xd0\xcf\x11\xe0")
    return True


def manual_download_state(destination: Path) -> str:
    """Estado de una descarga manual: 'missing' (no está), 'invalid' (no parece
    instalador) o 'ready' (existe y parece un instalador; falta verificarlo)."""
    if not destination.exists():
        return "missing"
    if not _looks_like_installer(destination, destination.suffix):
        return "invalid"
    return "ready"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest().lower()


def _cache_index_path(directory: Path) -> Path:
    return directory / ".cache.json"


def _load_cache_index(directory: Path) -> dict:
    try:
        with _cache_index_path(directory).open(encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache_index(directory: Path, index: dict) -> None:
    tmp = directory / ".cache.json.tmp"
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(index, fh, indent=2)
        os.replace(tmp, _cache_index_path(directory))
    except OSError:
        _remove_quietly(tmp)


def _cache_record(destination: Path, url: str, sha256: str | None = None) -> None:
    directory = destination.parent
    try:
        size = destination.stat().st_size
    except OSError:
        return
    digest = sha256 or _file_sha256(destination)
    with _cache_lock:
        index = _load_cache_index(directory)
        index[destination.name] = {"url": url, "size": size, "sha256": digest}
        _save_cache_index(directory, index)


def _cache_forget(destination: Path) -> None:
    directory = destination.parent
    with _cache_lock:
        index = _load_cache_index(directory)
        if index.pop(destination.name, None) is not None:
            _save_cache_index(directory, index)


def cached_download_is_usable(destination: Path, url: str) -> bool:
    """Una descarga previa solo se reutiliza si se hizo desde la misma URL, tiene el
    mismo tamaño, el mismo SHA-256 que cuando se completó, parece un instalador y no
    es muy antigua. Las entradas antiguas sin SHA-256 no se reutilizan."""
    entry = _load_cache_index(destination.parent).get(destination.name)
    if not isinstance(entry, dict) or entry.get("url") != url:
        return False
    expected_sha = entry.get("sha256")
    if not isinstance(expected_sha, str) or len(expected_sha) != 64:
        return False
    try:
        stat = destination.stat()
    except OSError:
        return False
    if stat.st_size <= 1024 or stat.st_size != entry.get("size"):
        return False
    if time.time() - stat.st_mtime > runtime.CACHE_MAX_AGE_DAYS * 86400:
        return False
    if not _looks_like_installer(destination):
        return False
    try:
        return _file_sha256(destination) == expected_sha.lower()
    except OSError:
        return False


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _authenticode_status(path: Path) -> tuple[str, str]:
    env = dict(os.environ, PT_FILE=str(path))
    script = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:PT_FILE; "
        "$subj = if ($s.SignerCertificate) { $s.SignerCertificate.Subject } else { '' }; "
        "'{0}|{1}' -f $s.Status, $subj"
    )
    try:
        out = winutil._run_powershell(script, timeout=60, env=env).strip().splitlines()
        if out:
            status, _, subject = out[-1].partition("|")
            return status.strip(), subject.strip()
    except Exception:
        pass
    return "Unknown", ""


def verify_download(
    path: Path,
    expected_sha256: str | None = None,
    *,
    require_signature: bool = False,
    expected_signer: str | None = None,
    cache_target: Path | None = None,
) -> str:
    """Comprueba SHA-256 (si el JSON lo trae) y la firma digital (Authenticode).

    - SHA-256 incorrecto, firma alterada (HashMismatch) o certificado no confiable
      (NotTrusted): se borra el archivo y se lanza error.
    - Si require_signature=True (instaladores que se ejecutan como administrador) y
      no hay SHA-256 fijado en software.json, se exige una firma válida.
    - Si expected_signer está definido, el firmante debe contener ese texto.
    Devuelve el estado de Authenticode."""
    target = cache_target or path
    hash_ok = False
    if expected_sha256:
        try:
            actual = _file_sha256(path)
        except OSError as exc:
            raise RuntimeError(f"No se pudo leer {path.name} para verificar su SHA-256: {exc}") from exc
        if actual.lower() != expected_sha256.strip().lower():
            _remove_quietly(path)
            _cache_forget(target)
            raise RuntimeError(
                "La descarga no coincide con el SHA-256 esperado de software.json "
                "(archivo corrupto o modificado). Se ha borrado."
            )
        hash_ok = True
        logs.log_message(f"SHA-256 verificado: {path.name}")

    status, subject = _authenticode_status(path)
    if status == "Valid":
        if expected_signer and expected_signer.strip().lower() not in subject.lower():
            _remove_quietly(path)
            _cache_forget(target)
            raise RuntimeError(
                "La firma digital es válida pero el emisor no es el esperado "
                f"('{expected_signer}'). Se ha borrado."
            )
        logs.log_message(f"Firma digital válida: {subject or path.name}")
        return status
    if status in ("HashMismatch", "NotTrusted"):
        _remove_quietly(path)
        _cache_forget(target)
        raise RuntimeError(
            "La firma digital del instalador no es válida "
            f"({status}: archivo modificado o certificado no confiable). Se ha borrado."
        )
    if require_signature and not hash_ok:
        _remove_quietly(path)
        _cache_forget(target)
        raise RuntimeError(
            "El instalador requiere permisos de administrador y no tiene una firma "
            f"digital válida ({status}). Se ha borrado."
        )
    logs.log_message(f"AVISO: {path.name} sin firma digital verificable ({status}).")
    return status


def _download_to(
    url: str,
    part: Path,
    progress_cb,
    cancel_event: threading.Event,
    user_agent: str,
    referer: str | None,
) -> None:
    headers = {"User-Agent": user_agent}
    if referer:
        headers["Referer"] = referer
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, context=ctx, timeout=120) as response:
            total = int(response.headers.get("Content-Length", 0))
            done = 0
            with part.open("wb") as out:
                while True:
                    if cancel_event.is_set():
                        raise RuntimeError("Descarga cancelada por el usuario.")
                    chunk = response.read(262144)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if total:
                        progress_cb(int(done * 100 / total), done, total)
                    else:
                        progress_cb(-1, done, 0)
            if total and done != total:
                raise RuntimeError(
                    f"Descarga incompleta ({done} de {total} bytes). Vuelve a intentarlo."
                )
    except (urllib.error.URLError, ssl.SSLError) as exc:
        reason = getattr(exc, "reason", exc)
        if not isinstance(reason, ssl.SSLCertVerificationError):
            raise
        curl = winutil._curl_path()
        if not curl:
            raise
        logs.log_message("Certificado no reconocido por Python; reintentando con curl.exe de Windows...")
        cmd = [curl, "-L", "--fail", "-s", "-S", "-A", user_agent]
        if referer:
            cmd += ["-e", referer]
        cmd += ["-o", str(part), url]
        proc = subprocess.Popen(
            cmd,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        while True:
            try:
                proc.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if cancel_event.is_set():
                    proc.kill()
                    proc.wait()
                    raise RuntimeError("Descarga cancelada por el usuario.")
                size = part.stat().st_size if part.exists() else 0
                progress_cb(-1, size, 0)
        if proc.returncode != 0:
            err = proc.stderr.read().decode("utf-8", "ignore").strip()
            raise RuntimeError(f"curl.exe falló (código {proc.returncode}): {err}")


def download_file(
    url: str,
    destination: Path,
    progress_cb,
    cancel_event: threading.Event,
    user_agent: str | None = None,
    referer: str | None = None,
    sha256: str | None = None,
    require_signature: bool = False,
    expected_signer: str | None = None,
) -> None:
    if not user_agent:
        user_agent = runtime.CURL_USER_AGENT if "sourceforge.net" in url else runtime.DEFAULT_USER_AGENT
    # Se descarga a un .part y solo se renombra cuando está completo y validado: así
    # una descarga cancelada o cortada nunca se confunde con un instalador válido.
    part = destination.with_name(destination.name + ".part")
    try:
        _download_to(url, part, progress_cb, cancel_event, user_agent, referer)
        if not _looks_like_installer(part, destination.suffix):
            raise RuntimeError(
                "El enlace no ha devuelto un instalador (parece una página web). "
                "Revisa la 'url' de este programa en software.json."
            )
        os.replace(part, destination)
    except BaseException:
        _remove_quietly(part)
        raise
    try:
        verify_download(
            destination,
            sha256,
            require_signature=require_signature,
            expected_signer=expected_signer,
        )
    except BaseException:
        _remove_quietly(destination)
        _cache_forget(destination)
        raise
    _cache_record(destination, url, _file_sha256(destination))


def resolve_download_url(program: Program, gpu_names: list[str] | None = None) -> str:
    if program.url_type == "nvidia_lookup":
        try:
            url, version = nvidia.resolve_nvidia_driver(gpu_names or [])
            logs.log_message(f"NVIDIA: driver más reciente compatible con tu GPU: {version}")
            return url
        except Exception as exc:
            logs.log_message(
                f"NVIDIA: no se pudo consultar la web de NVIDIA ({exc}); "
                "se usa el driver incluido en software.json."
            )
            return program.url
    if program.url_type == "manual_download":
        raise RuntimeError(f"{program.name}: descarga manual requerida.")
    return program.url
