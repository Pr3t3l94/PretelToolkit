"""Consulta del driver NVIDIA más reciente compatible con la GPU."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

from . import winutil

NVIDIA_PRODUCTS_API = "https://www.nvidia.com/Download/API/lookupValueSearch.aspx"
NVIDIA_DRIVER_API = (
    "https://gfwsl.geforce.com/services_toolkit/services/com/nvidia/services/"
    "AjaxDriverService.php"
)


def _nvidia_values(type_id: int, parent_id: int | None = None) -> list[tuple[str, str]]:
    url = f"{NVIDIA_PRODUCTS_API}?TypeID={type_id}"
    if parent_id is not None:
        url += f"&ParentID={parent_id}"
    root = ET.fromstring(winutil._fetch_bytes(url))
    return [
        (v.findtext("Name") or "", v.findtext("Value") or "")
        for v in root.iter("LookupValue")
    ]


def _norm_gpu(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("nvidia", ""))


def _find_nvidia_product(gpu_name: str) -> tuple[str, str] | None:
    """Localiza (id de serie, id de producto) de una GeForce en la base de NVIDIA."""
    wanted = _norm_gpu(gpu_name)
    number = re.search(r"(\d{3,4})", gpu_name)
    family = ""
    if number:
        digits = number.group(1)
        family = digits[:2] if len(digits) == 4 else digits[0] + "00"
    series = _nvidia_values(2, 1)
    # Primero las series de la misma familia (p. ej. "GeForce 900 Series" para una 970).
    series.sort(key=lambda s: 0 if family and re.search(rf"\b{family}\b", s[0]) else 1)
    for _series_name, series_id in series:
        best: tuple[str, str] | None = None
        for product_name, product_id in _nvidia_values(3, int(series_id)):
            norm = _norm_gpu(product_name)
            if wanted.startswith(norm) and (best is None or len(norm) > len(_norm_gpu(best[0]))):
                best = (product_name, product_id)
        if best:
            return series_id, best[1]
    return None


def resolve_nvidia_driver(gpu_names: list[str]) -> tuple[str, str]:
    """Pregunta a NVIDIA por el driver Game Ready más reciente compatible con la GPU.
    Devuelve (url, version). Para tarjetas antiguas devuelve su último driver soportado."""
    candidates = [
        g
        for g in gpu_names
        if "geforce" in g.lower() and "sin driver" not in g.lower()
    ]
    if not candidates:
        raise RuntimeError("no se conoce el modelo exacto de la GPU NVIDIA")
    last_error: Exception | None = None
    for gpu in candidates:
        try:
            product = _find_nvidia_product(gpu)
            if not product:
                raise RuntimeError(f"'{gpu}' no aparece en la base de NVIDIA")
            series_id, product_id = product
            query = (
                f"?func=DriverManualLookup&psid={series_id}&pfid={product_id}&osID=57"
                "&languageCode=1033&beta=0&isWHQL=1&dltype=-1&dch=1&upCRD=0&qnf=0"
                "&sort1=1&numberOfResults=10"
            )
            data = json.loads(winutil._fetch_bytes(NVIDIA_DRIVER_API + query))
            found: list[tuple[tuple[int, ...], str, str]] = []
            for entry in data.get("IDS", []):
                info = entry.get("downloadInfo", {})
                url, version = info.get("DownloadURL"), info.get("Version")
                if url and version and url.lower().endswith(".exe"):
                    key = tuple(int(p) for p in re.findall(r"\d+", version))
                    found.append((key, url, version))
            if not found:
                raise RuntimeError(f"NVIDIA no ofrece driver para '{gpu}'")
            _key, url, version = max(found)
            return url, version
        except Exception as exc:  # pruebo con la siguiente GPU
            last_error = exc
    raise RuntimeError(str(last_error))
