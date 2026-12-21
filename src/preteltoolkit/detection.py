"""Detección del equipo y lógica de GPU."""
from __future__ import annotations

import json
import platform
import re
import sys
import threading

from . import winutil
from .models import Program, SystemInfo

_PS_DETECT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$os  = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$cs  = Get-CimInstance Win32_ComputerSystem
$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object {
    [pscustomobject]@{ name = [string]$_.Name; pnp = [string]$_.PNPDeviceID } })
$disks = @(Get-PhysicalDisk | Where-Object { $_.BusType -ne 'USB' } | ForEach-Object {
    [pscustomobject]@{ media = [string]$_.MediaType; bus = [string]$_.BusType } })
[pscustomobject]@{
    os    = if ($os) { '{0} (Build {1})' -f $os.Caption.Trim(), $os.BuildNumber } else { '' }
    cpu   = if ($cpu) { ([string]$cpu.Name).Trim() } else { '' }
    ram   = if ($cs) { [double]$cs.TotalPhysicalMemory } else { 0 }
    gpus  = $gpus
    disks = $disks
} | ConvertTo-Json -Compress -Depth 4
"""

_PCI_VENDORS = {
    "10DE": "NVIDIA",
    "1002": "AMD Radeon",
    "1022": "AMD",
    "8086": "Intel",
}


def _gpu_label(name: str, pnp: str) -> str:
    """En un PC recién formateado Windows llama a la GPU 'Microsoft Basic Display
    Adapter'. El identificador PCI (VEN_xxxx) delata el fabricante real."""
    name = (name or "").strip()
    match = re.search(r"VEN_([0-9A-F]{4})", pnp or "", re.IGNORECASE)
    vendor = _PCI_VENDORS.get(match.group(1).upper()) if match else None
    lowered = name.lower()
    if vendor and not any(v in lowered for v in ("nvidia", "amd", "radeon", "intel")):
        return f"{vendor} (sin driver: {name or 'adaptador básico'})"
    return name


def _disk_summary_from(disks: list[dict]) -> str:
    kinds: set[str] = set()
    for disk in disks:
        media = str(disk.get("media", "")).upper()
        bus = str(disk.get("bus", "")).upper()
        if media == "SSD" or bus == "NVME":
            kinds.add("SSD")
        else:
            kinds.add("HDD")
    order = ["SSD", "HDD"]
    return " · ".join(k for k in order if k in kinds)


def _detect_via_powershell() -> dict | None:
    """Una sola llamada a PowerShell para todo (antes eran 5-6 procesos, con wmic
    que ya no existe en Windows 11 24H2)."""
    try:
        out = winutil._run_powershell(_PS_DETECT, timeout=60).strip()
        start = out.find("{")
        if start < 0:
            return None
        data = json.loads(out[start:])
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    for key in ("gpus", "disks"):
        value = data.get(key)
        if isinstance(value, dict):
            data[key] = [value]
        elif not isinstance(value, list):
            data[key] = []
    return data


def detect_gpu_names() -> list[str]:
    names: list[str] = []
    try:
        result = winutil._run_hidden(["wmic", "path", "win32_VideoController", "get", "name"])
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line or line.lower() == "name":
                continue
            names.append(line)
    except Exception:
        pass
    if names:
        return names
    try:
        ps_cmd = (
            "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"
        )
        result = winutil._run_hidden(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=30)
        for line in result.stdout.splitlines():
            line = line.strip()
            if line:
                names.append(line)
        return names
    except Exception:
        return names


def detect_disks() -> str:
    """Devuelve resumen tipo 'SSD · HDD' o 'SSD'."""
    kinds: set[str] = set()
    try:
        ps = (
            "$disks = Get-PhysicalDisk -ErrorAction SilentlyContinue; "
            "if ($disks) { $disks | ForEach-Object { "
            "if ($_.MediaType -eq 'SSD' -or $_.BusType -eq 'NVMe') {'SSD'} "
            "elseif ($_.MediaType -eq 'HDD') {'HDD'} else {'UNSPECIFIED'} } } "
            "else { Get-CimInstance Win32_DiskDrive | ForEach-Object { "
            "if ($_.Model -match 'SSD|NVMe') {'SSD'} else {'HDD'} } }"
        )
        result = winutil._run_hidden(["powershell", "-NoProfile", "-Command", ps], timeout=40)
        for line in result.stdout.splitlines():
            t = line.strip().upper()
            if "SSD" in t or "NVME" in t or t == "4":
                kinds.add("SSD")
            elif "HDD" in t or "UNSPECIFIED" in t or t == "3":
                kinds.add("HDD")
    except Exception:
        pass
    try:
        if not kinds:
            result = winutil._run_hidden(["wmic", "diskdrive", "get", "model,mediatype"])
            text = result.stdout.lower()
            if "ssd" in text or "nvme" in text:
                kinds.add("SSD")
            if "hdd" in text or "fixed hard disk" in text:
                kinds.add("HDD")
            if not kinds and "model" in text:
                kinds.add("Disco")
        if not kinds:
            return "Desconocido"
        order = ["SSD", "HDD", "Disco"]
        return " · ".join(k for k in order if k in kinds)
    except Exception:
        return "Desconocido"


def _windows_display_from_platform() -> str:
    ver = platform.version()
    try:
        build = int(ver.split(".")[2]) if ver.count(".") >= 2 else 0
        name = "Windows 11" if build >= 22000 else "Windows 10"
        return f"{name} (Build {build or '?'})"
    except Exception:
        return f"Windows {ver}"


def detect_windows_display() -> str:
    ver = platform.version()
    try:
        ps = (
            "$o = Get-CimInstance Win32_OperatingSystem; "
            "'{0} (Build {1})' -f $o.Caption.Trim(), $o.BuildNumber"
        )
        result = winutil._run_hidden(["powershell", "-NoProfile", "-Command", ps], timeout=25)
        line = result.stdout.strip().splitlines()
        if line:
            return line[0].strip()
    except Exception:
        pass
    return _windows_display_from_platform()


def detect_system_info() -> SystemInfo:
    net: dict[str, bool] = {}

    def _net() -> None:
        net["ok"] = winutil.check_internet()

    net_thread = threading.Thread(target=_net, daemon=True)
    net_thread.start()

    info = SystemInfo(
        os_name=platform.system(),
        arch=platform.machine() or ("AMD64" if sys.maxsize > 2**32 else "x86"),
        admin=winutil.is_admin(),
    )

    data = _detect_via_powershell()
    if data:
        info.os_display = str(data.get("os") or "")
        info.cpu = str(data.get("cpu") or "")
        try:
            ram = float(data.get("ram") or 0)
            if ram > 0:
                info.ram_gb = round(ram / (1024**3), 1)
        except (TypeError, ValueError):
            pass
        info.gpus = [
            label
            for label in (
                _gpu_label(g.get("name", ""), g.get("pnp", ""))
                for g in data["gpus"]
                if isinstance(g, dict)
            )
            if label
        ]
        info.disk_summary = _disk_summary_from(
            [d for d in data["disks"] if isinstance(d, dict)]
        )

    # Alternativas por si PowerShell/CIM no respondió (equipos antiguos o restringidos).
    if not info.os_display:
        info.os_display = (
            _windows_display_from_platform() if data else detect_windows_display()
        )
    if not info.cpu:
        try:
            result = winutil._run_hidden(["wmic", "cpu", "get", "name"])
            for line in result.stdout.splitlines():
                line = line.strip()
                if line and line.lower() != "name":
                    info.cpu = line
                    break
        except Exception:
            pass
        info.cpu = info.cpu or platform.processor() or "Desconocido"
    if not info.ram_gb:
        try:
            result = winutil._run_hidden(["wmic", "computersystem", "get", "totalphysicalmemory"])
            for line in result.stdout.splitlines():
                line = line.strip()
                if line.isdigit():
                    info.ram_gb = round(int(line) / (1024**3), 1)
                    break
        except Exception:
            pass
    if not info.gpus:
        info.gpus = detect_gpu_names()
    if not info.disk_summary:
        info.disk_summary = detect_disks()

    net_thread.join(timeout=20)
    info.internet = net.get("ok", False)
    return info


def fallback_system_info() -> SystemInfo:
    """Información mínima si la detección completa falla."""
    return SystemInfo(
        os_display=_windows_display_from_platform(),
        arch=platform.machine() or ("AMD64" if sys.maxsize > 2**32 else "x86"),
        cpu=platform.processor() or "Desconocido",
        admin=winutil.is_admin(),
    )


def gpu_vendor_label(gpus: list[str]) -> str:
    text = " ".join(gpus).lower()
    found: list[str] = []
    if "nvidia" in text:
        found.append("NVIDIA")
    if "amd" in text or "radeon" in text:
        found.append("AMD")
    if "intel" in text:
        found.append("Intel")
    if found:
        return " / ".join(found)
    if gpus:
        return gpus[0]
    return "No detectada"


def gpu_matches_filter(gpu_filter: list[str] | None, gpu_names: list[str]) -> bool:
    if not gpu_filter:
        return True
    combined = " ".join(gpu_names).lower()
    return any(token.lower() in combined for token in gpu_filter)


def gpu_is_legacy(program: Program, gpu_names: list[str]) -> bool:
    """True si TODAS las GPU del fabricante son demasiado antiguas para el instalador
    fijo que trae el programa (regex 'unsupported_gpu_regex' de software.json)."""
    if not program.gpu_filter or not program.unsupported_gpu_regex:
        return False
    matching = [g for g in gpu_names if gpu_matches_filter(program.gpu_filter, [g])]
    if not matching:
        return False
    try:
        pattern = re.compile(program.unsupported_gpu_regex, re.IGNORECASE)
    except re.error:
        return False
    return all(pattern.search(g) for g in matching)


def gpu_status(program: Program, gpu_names: list[str]) -> str:
    """Estado de un programa con filtro de GPU:
    'any' (sin filtro), 'ok', 'other' (otra marca), 'legacy' (GPU demasiado antigua
    para el instalador fijo) o 'manual' (el driver requiere descarga manual, así que
    no se marca automáticamente en los perfiles)."""
    if not program.gpu_filter:
        return "any"
    if not any(gpu_matches_filter(program.gpu_filter, [g]) for g in gpu_names):
        return "other"
    if program.url_type != "nvidia_lookup" and gpu_is_legacy(program, gpu_names):
        return "legacy"
    if program.url_type == "manual_download":
        return "manual"
    return "ok"
