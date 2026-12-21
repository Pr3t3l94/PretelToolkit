"""Registro de sesión, setup.log e informes finales."""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path

from . import runtime
from .models import InstallResult

_session_log: Path | None = None
_session_results: list[InstallResult] = []
_results_lock = threading.Lock()
_log_lock = threading.Lock()


def ensure_dirs() -> None:
    (runtime.BASE_DIR / "downloads").mkdir(parents=True, exist_ok=True)
    runtime.LOGS_DIR.mkdir(parents=True, exist_ok=True)


def current_session_log() -> Path | None:
    return _session_log


def reset_session_results() -> None:
    with _results_lock:
        _session_results.clear()


def get_results() -> list[InstallResult]:
    with _results_lock:
        return list(_session_results)


def prune_old_logs(max_age_days: int = runtime.LOG_RETENTION_DAYS) -> int:
    """Borra registros e informes de sesiones antiguas (nunca toca setup.log)."""
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    try:
        entries = list(runtime.LOGS_DIR.iterdir())
    except OSError:
        return 0
    for path in entries:
        name = path.name
        is_session_log = name.startswith("PretelToolkit_") and name.endswith(".log")
        is_report = name.startswith("Informe_") and name.endswith(".txt")
        if not (is_session_log or is_report):
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def _create_session_log() -> Path:
    global _session_log
    ensure_dirs()
    removed = prune_old_logs()
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    _session_log = runtime.LOGS_DIR / f"PretelToolkit_{stamp}.log"
    with _session_log.open("w", encoding="utf-8") as fh:
        fh.write(f"=== {runtime.APP_TITLE} v{runtime.APP_VERSION} ===\n")
        fh.write(f"Inicio: {datetime.now().isoformat(timespec='seconds')}\n")
        if removed:
            fh.write(f"Limpieza: {removed} registros antiguos eliminados\n")
        fh.write("\n")
    return _session_log


def start_session_log() -> Path:
    reset_session_results()
    return _create_session_log()


def _append_setup_log(message: str) -> None:
    """setup.log acumula todas las sesiones: lleva fecha completa y se rota a 1 MB."""
    path = runtime.LOGS_DIR / "setup.log"
    try:
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(runtime.LOGS_DIR / "setup.old.log")
    except OSError:
        pass
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"[{stamp}] {message}\n")


def log_message(message: str) -> None:
    global _session_log
    with _log_lock:
        ensure_dirs()
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
        if _session_log is None:
            # Si aún no hay sesión (p. ej. en pruebas) se crea sin borrar resultados.
            _create_session_log()
        assert _session_log is not None
        with _session_log.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        _append_setup_log(message)


def record_result(name: str, ok: bool, detail: str = "") -> None:
    with _results_lock:
        _session_results.append(InstallResult(name=name, ok=ok, detail=detail))
    mark = "OK" if ok else "ERROR"
    log_message(f"RESULTADO [{mark}] {name}" + (f" — {detail}" if detail else ""))


def write_final_report() -> Path:
    ensure_dirs()
    results = get_results()
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    report = runtime.LOGS_DIR / f"Informe_{stamp}.txt"
    ok_n = sum(1 for r in results if r.ok)
    fail_n = sum(1 for r in results if not r.ok)
    lines = [
        f"{runtime.APP_TITLE} — Informe final",
        f"Fecha: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Correctos: {ok_n}  |  Errores: {fail_n}",
        "",
        "Detalle:",
    ]
    for r in results:
        mark = "[OK]" if r.ok else "[ERROR]"
        lines.append(f"  {mark} {r.name}" + (f" — {r.detail}" if r.detail else ""))
    if _session_log:
        lines.extend(["", f"Log completo: {_session_log.name}"])
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log_message(f"Informe guardado: {report.name}")
    return report
