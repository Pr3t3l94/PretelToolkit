"""Constantes globales y rutas de PretelToolkit."""
from __future__ import annotations

import sys
from pathlib import Path

APP_TITLE = "PretelToolkit"
APP_VERSION = "3.2.1"

DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PretelToolkit/3.2.1"
# SourceForge sirve una página HTML a los navegadores y el instalador real a curl/wget.
CURL_USER_AGENT = "curl/8.4.0"

# Códigos de salida que cuentan como instalación correcta.
INSTALL_OK_CODES = {
    0: "instalado",
    1638: "ya había una versión igual o más reciente instalada",
    1641: "instalado (el instalador ha iniciado un reinicio)",
    3010: "instalado (requiere reiniciar Windows)",
}

# Ayudas para los códigos de error más habituales de Windows Installer, AnyDesk y otros.
EXIT_CODE_HINTS = {
    2: "archivo no encontrado",
    3: "ruta no encontrada",
    5: "acceso denegado (prueba como administrador)",
    32: "archivo en uso por otro proceso (antivirus o instalación en curso)",
    8000: "la operación requiere permisos de administrador",
    1603: "error fatal durante la instalación (permisos, disco o instalador dañado)",
    1618: "otra instalación en curso; espera a que termine y reintenta",
    1619: "no se pudo abrir el paquete MSI",
    1620: "paquete MSI no válido",
    1625: "la directiva de seguridad de Windows bloqueó la instalación",
    1633: "plataforma no compatible con este instalador",
    1639: "argumento de instalación no válido",
    2359: "error interno de Windows Installer",
    # AnyDesk (documentación oficial de códigos de salida)
    11341824: "AnyDesk: no se pudo quitar la versión anterior",
    11341825: "AnyDesk: no se pudo detener el servicio anterior",
    11341826: "AnyDesk: no se pudieron cerrar los procesos anteriores",
    11341827: "AnyDesk: no se pudo instalar el servicio (cierra el Panel de control y reintenta)",
    11341828: "AnyDesk: error inesperado durante la instalación",
    11341829: "AnyDesk: parámetros de instalación no válidos",
    11341830: "AnyDesk: instalación de cliente personalizado no permitida",
}

# winget: ya instalado / sin actualización aplicable (se tratan como éxito).
WINGET_OK_CODES = {
    0x8A15002B: "ya estaba instalado y actualizado",
    0x8A150061: "el paquete ya estaba instalado",
    0x8A15010D: "el paquete ya estaba instalado",
}

# Traducciones de errores frecuentes de winget (AppInstallerErrors.h).
WINGET_ERROR_HINTS = {
    0x8A150001: "error interno de winget",
    0x8A150002: "argumentos de winget no válidos",
    0x8A150008: "falló la descarga",
    0x8A15000B: "fuentes de winget no válidas (prueba 'winget source update')",
    0x8A150010: "no hay un instalador aplicable",
    0x8A150011: "el hash del instalador no coincide",
    0x8A150014: "no se encontró el paquete",
    0x8A150016: "se encontraron varios paquetes",
    0x8A150019: "requiere permisos de administrador",
    0x8A15001A: "la fuente no es segura",
    0x8A15001E: "falló la instalación desde Microsoft Store",
    0x8A15002D: "falló la comprobación de seguridad del instalador",
    0x8A15003A: "bloqueado por la directiva del sistema",
    0x8A150101: "el programa está en ejecución; ciérralo y reintenta",
    0x8A150102: "hay otra instalación en curso",
    0x8A150103: "un archivo está en uso",
    0x8A150105: "no hay espacio en disco",
    0x8A150107: "sin conexión a Internet",
    0x8A150109: "hay que reiniciar el equipo para terminar",
    0x8A15010C: "instalación cancelada por el usuario",
}

CACHE_MAX_AGE_DAYS = 14
INSTALLER_TIMEOUT = 3600
LOG_RETENTION_DAYS = 90
SUPPORTED_CONFIG_VERSION = 6

# Tipos de URL especiales admitidos en software.json.
ALLOWED_URL_TYPES = (None, "manual_download", "nvidia_lookup")


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    # En desarrollo este módulo vive en src/preteltoolkit/runtime.py; la carpeta
    # del programa (donde están config/ y assets/) es la raíz del proyecto.
    return Path(__file__).resolve().parents[2]


BASE_DIR = get_base_dir()
CONFIG_PATH = BASE_DIR / "config" / "software.json"
LOGS_DIR = BASE_DIR / "logs"
