"""Modelos de datos de PretelToolkit."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Preset:
    key: str
    name: str
    description: str
    program_ids: list[str]
    smart_gpu: bool = False


@dataclass
class Program:
    id: str
    name: str
    category: str
    description: str
    url: str
    filename: str
    install_args: list[str]
    requires_admin: bool = False
    gpu_filter: list[str] | None = None
    url_type: str | None = None
    recommended: bool = False
    portable: bool = False
    winget_id: str | None = None
    winget_source: str | None = None
    user_agent: str | None = None
    referer: str | None = None
    sha256: str | None = None
    signer: str | None = None
    sidecar_files: list[str] | None = None
    unsupported_gpu_regex: str | None = None
    unsupported_url: str | None = None


@dataclass
class SystemInfo:
    os_name: str = "Windows"
    os_display: str = ""
    arch: str = ""
    cpu: str = ""
    ram_gb: float = 0.0
    gpus: list[str] = field(default_factory=list)
    disk_summary: str = ""
    internet: bool = False
    admin: bool = False


@dataclass
class InstallResult:
    name: str
    ok: bool
    detail: str = ""
