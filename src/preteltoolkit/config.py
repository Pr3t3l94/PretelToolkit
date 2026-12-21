"""Carga y validación de config/software.json."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import runtime
from .models import Preset, Program

_config_warnings: list[str] = []
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_PROFESSIONAL_PREFERENCE = ("pc_oficina", "oficina", "pc_basico", "basico")


def config_warnings() -> list[str]:
    return list(_config_warnings)


def _is_https_url(value: object) -> bool:
    return isinstance(value, str) and value.strip().lower().startswith("https://")


def _is_safe_filename(value: object) -> bool:
    if not isinstance(value, str):
        return False
    name = value.strip()
    if not name or name in (".", ".."):
        return False
    if any(ch in name for ch in ('/', '\\', ':', '*', '?', '"', '<', '>', '|')):
        return False
    return Path(name).name == name


def _validate_download_folder(raw: object, base_dir: Path) -> Path:
    folder = raw if isinstance(raw, str) and raw.strip() else "downloads"
    if not isinstance(raw, str) or not raw.strip():
        _config_warnings.append(
            "download_folder vacío o no válido; se usa 'downloads'."
        )
        folder = "downloads"
    candidate = Path(folder)
    if candidate.is_absolute() or candidate.drive or ".." in candidate.parts:
        _config_warnings.append(
            "download_folder debe ser una ruta relativa dentro de la carpeta del "
            "programa (sin '..'); se usa 'downloads'."
        )
        candidate = Path("downloads")
    base_resolved = base_dir.resolve()
    resolved = (base_resolved / candidate).resolve()
    try:
        resolved.relative_to(base_resolved)
    except ValueError:
        _config_warnings.append(
            "download_folder apunta fuera de la carpeta del programa; se usa 'downloads'."
        )
        resolved = base_resolved / "downloads"
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _validate_optional_str(
    item: dict, key: str, program_id: str, warnings: list[str]
) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        warnings.append(f"programa '{program_id}': '{key}' no es texto válido; se ignora.")
        return None
    return value.strip()


def _load_programs(
    raw_programs: object, base_dir: Path
) -> list[Program]:
    warnings = _config_warnings
    programs: list[Program] = []
    seen_ids: set[str] = set()
    seen_filenames: set[str] = set()

    if not isinstance(raw_programs, list):
        warnings.append("'programs' debe ser una lista; no se carga ningún programa.")
        return programs

    for index, item in enumerate(raw_programs, start=1):
        if not isinstance(item, dict):
            warnings.append(f"programa #{index} ignorado: no es un objeto.")
            continue
        missing = [
            k
            for k in ("id", "name", "url", "filename")
            if not isinstance(item.get(k), str) or not item.get(k, "").strip()
        ]
        if missing:
            warnings.append(
                f"programa #{index} ({item.get('id', '?')}) ignorado: "
                f"faltan o no son texto {', '.join(missing)}."
            )
            continue

        program_id = item["id"].strip()
        filename = item["filename"].strip()
        if program_id in seen_ids:
            warnings.append(f"programa '{program_id}' repetido: se ignora el duplicado.")
            continue
        if not _is_safe_filename(filename):
            warnings.append(
                f"programa '{program_id}' ignorado: 'filename' debe ser un nombre de "
                "archivo simple, sin rutas ni caracteres prohibidos."
            )
            continue
        if filename.lower() in seen_filenames:
            warnings.append(
                f"programa '{program_id}' ignorado: el nombre de archivo '{filename}' "
                "ya lo usa otro programa."
            )
            continue
        url = item["url"].strip()
        if not _is_https_url(url):
            warnings.append(
                f"programa '{program_id}' ignorado: la URL debe empezar por https://."
            )
            continue

        category = item.get("category", "General")
        if not isinstance(category, str) or not category.strip():
            warnings.append(f"programa '{program_id}': 'category' no válida; se usa 'General'.")
            category = "General"
        description = item.get("description", "")
        if not isinstance(description, str):
            warnings.append(f"programa '{program_id}': 'description' no es texto; se ignora.")
            description = ""

        install_args_raw = item.get("install_args", [])
        if not isinstance(install_args_raw, list) or not all(
            isinstance(arg, str) for arg in install_args_raw
        ):
            warnings.append(
                f"programa '{program_id}': 'install_args' debe ser una lista de textos; "
                "se ignora."
            )
            install_args: list[str] = []
        else:
            install_args = list(install_args_raw)

        gpu_filter_raw = item.get("gpu_filter")
        gpu_filter: list[str] | None = None
        if gpu_filter_raw is not None:
            if isinstance(gpu_filter_raw, list) and all(
                isinstance(token, str) and token.strip() for token in gpu_filter_raw
            ):
                gpu_filter = [token.strip().lower() for token in gpu_filter_raw]
            else:
                warnings.append(
                    f"programa '{program_id}': 'gpu_filter' debe ser una lista de textos; "
                    "se ignora."
                )

        url_type = item.get("url_type")
        if url_type is not None and url_type not in runtime.ALLOWED_URL_TYPES:
            warnings.append(
                f"programa '{program_id}': url_type '{url_type}' desconocido; "
                "se trata como descarga directa."
            )
            url_type = None

        bool_fields: dict[str, bool] = {}
        for key in ("requires_admin", "recommended", "portable"):
            value = item.get(key, False)
            if not isinstance(value, bool):
                warnings.append(f"programa '{program_id}': '{key}' debe ser true/false; se usa false.")
                value = False
            bool_fields[key] = value

        winget_id = _validate_optional_str(item, "winget_id", program_id, warnings)
        winget_source = _validate_optional_str(item, "winget_source", program_id, warnings)
        user_agent = _validate_optional_str(item, "user_agent", program_id, warnings)
        referer = _validate_optional_str(item, "referer", program_id, warnings)
        signer = _validate_optional_str(item, "signer", program_id, warnings)

        sidecar_files: list[str] | None = None
        sidecar_raw = item.get("sidecar_files")
        if sidecar_raw is not None:
            if not isinstance(sidecar_raw, list) or not all(
                isinstance(path, str) and path.strip() for path in sidecar_raw
            ):
                warnings.append(
                    f"programa '{program_id}': 'sidecar_files' debe ser una lista de rutas "
                    "de archivo; se ignora."
                )
            else:
                cleaned: list[str] = []
                for raw_path in sidecar_raw:
                    relative = raw_path.strip().replace("\\", "/")
                    candidate = Path(relative)
                    if candidate.is_absolute() or candidate.drive or ".." in candidate.parts:
                        warnings.append(
                            f"programa '{program_id}': la ruta auxiliar '{raw_path}' debe ser "
                            "relativa a la carpeta del programa y sin '..'; se ignora."
                        )
                        continue
                    cleaned.append(relative)
                sidecar_files = cleaned or None

        sha256 = item.get("sha256")
        if sha256 is not None:
            if not isinstance(sha256, str) or not _SHA256_RE.match(sha256.strip()):
                warnings.append(
                    f"programa '{program_id}': 'sha256' no es un hash SHA-256 válido "
                    "(64 caracteres hexadecimales); se ignora."
                )
                sha256 = None
            else:
                sha256 = sha256.strip().lower()

        unsupported_regex = _validate_optional_str(
            item, "unsupported_gpu_regex", program_id, warnings
        )
        if unsupported_regex:
            try:
                re.compile(unsupported_regex)
            except re.error as exc:
                warnings.append(
                    f"programa '{program_id}': 'unsupported_gpu_regex' no es una expresión "
                    f"regular válida ({exc}); se ignora."
                )
                unsupported_regex = None

        unsupported_url = _validate_optional_str(
            item, "unsupported_url", program_id, warnings
        )
        if unsupported_url and not _is_https_url(unsupported_url):
            warnings.append(
                f"programa '{program_id}': 'unsupported_url' debe empezar por https://; "
                "se ignora."
            )
            unsupported_url = None

        seen_ids.add(program_id)
        seen_filenames.add(filename.lower())
        programs.append(
            Program(
                id=program_id,
                name=item["name"].strip(),
                category=category.strip(),
                description=description,
                url=url,
                filename=filename,
                install_args=install_args,
                requires_admin=bool_fields["requires_admin"],
                gpu_filter=gpu_filter,
                url_type=url_type,
                recommended=bool_fields["recommended"],
                portable=bool_fields["portable"],
                winget_id=winget_id,
                winget_source=winget_source,
                user_agent=user_agent,
                referer=referer,
                sha256=sha256,
                signer=signer,
                sidecar_files=sidecar_files,
                unsupported_gpu_regex=unsupported_regex,
                unsupported_url=unsupported_url,
            )
        )
    return programs


def _load_presets(raw_presets: object, program_ids: set[str]) -> list[Preset]:
    warnings = _config_warnings
    presets: list[Preset] = []
    if raw_presets is None:
        return presets
    if not isinstance(raw_presets, dict):
        warnings.append("'presets' debe ser un objeto; no se carga ningún perfil.")
        return presets
    for key, preset in raw_presets.items():
        if not isinstance(preset, dict):
            warnings.append(f"perfil '{key}' ignorado: no es un objeto.")
            continue
        name = preset.get("name", key)
        description = preset.get("description", "")
        if not isinstance(name, str) or not name.strip():
            warnings.append(f"perfil '{key}': 'name' no válido; se usa la clave.")
            name = key
        if not isinstance(description, str):
            description = ""
        smart_gpu = preset.get("smart_gpu", False)
        if not isinstance(smart_gpu, bool):
            warnings.append(f"perfil '{key}': 'smart_gpu' debe ser true/false; se usa false.")
            smart_gpu = False
        programs_raw = preset.get("programs", [])
        if not isinstance(programs_raw, list) or not all(
            isinstance(pid, str) for pid in programs_raw
        ):
            warnings.append(
                f"perfil '{key}': 'programs' debe ser una lista de identificadores; se ignora."
            )
            programs_raw = []
        valid_ids: list[str] = []
        for pid in programs_raw:
            if pid in program_ids:
                valid_ids.append(pid)
            else:
                warnings.append(
                    f"perfil '{key}': el programa '{pid}' no existe en el catálogo; se ignora."
                )
        presets.append(
            Preset(
                key=str(key),
                name=name.strip(),
                description=description,
                program_ids=valid_ids,
                smart_gpu=smart_gpu,
            )
        )
    return presets


def load_config(config_path: Path | None = None) -> tuple[list[Program], list[Preset], Path]:
    path = Path(config_path) if config_path is not None else runtime.CONFIG_PATH
    base_dir = Path(runtime.BASE_DIR)
    if not path.exists():
        raise FileNotFoundError(f"No se encuentra la configuración: {path}")

    _config_warnings.clear()
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "El archivo software.json tiene un error de formato "
            f"(línea {exc.lineno}, columna {exc.colno}): {exc.msg}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError("El archivo software.json debe contener un objeto JSON.")

    version = data.get("version")
    if version != runtime.SUPPORTED_CONFIG_VERSION:
        _config_warnings.append(
            f"versión de configuración {version!r} no reconocida "
            f"(se esperaba {runtime.SUPPORTED_CONFIG_VERSION}); se intenta cargar igualmente."
        )

    download_dir = _validate_download_folder(data.get("download_folder", "downloads"), base_dir)
    programs = _load_programs(data.get("programs", []), base_dir)
    presets = _load_presets(data.get("presets", {}), {p.id for p in programs})
    return programs, presets, download_dir


def default_professional_preset(presets: list[Preset]) -> Preset | None:
    """Perfil que se aplica en 'Instalación profesional' si no hay nada marcado.
    Se prefiere Oficina sobre Básico, independientemente del orden del JSON."""
    by_key = {preset.key.lower(): preset for preset in presets}
    for key in _PROFESSIONAL_PREFERENCE:
        if key in by_key:
            return by_key[key]
    for preset in presets:
        if "oficina" in preset.name.lower():
            return preset
    return None
