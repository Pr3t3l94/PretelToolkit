# PretelToolkit

**Prepara un PC recién formateado en menos tiempo.**

PretelToolkit es una herramienta gratuita para técnicos y usuarios avanzados que automatiza la instalación de programas habituales y drivers de gráficos en equipos Windows. Elige un perfil, personaliza la selección y deja que la aplicación gestione las descargas y los instaladores.

- **Sistema:** Windows 10 y Windows 11
- **Interfaz:** español, creada con Python y Tkinter
- **Versión:** 3.2.1
- **Catálogo:** editable; añadir o quitar programas no requiere recompilar
- **Licencia:** MIT

## Funciones

- Instala programas desde un catálogo de configuración JSON, usando `winget` cuando está disponible y la descarga configurada como alternativa.
- Incluye perfiles para PC Básico, Oficina, Gaming, Técnico, solo drivers de gráficos y selección personalizada.
- Detecta la GPU mediante su identificador PCI y ayuda a obtener el controlador adecuado para NVIDIA, AMD o Intel.
- Comprueba las descargas antes de usarlas: archivo temporal `.part`, detección de páginas HTML, caché con SHA-256, validación de firma Authenticode y SHA-256 opcional.
- Gestiona instaladores elevados, espera a que terminen, interpreta los códigos de salida y avisa si hace falta reiniciar.
- Flujo claro para programas de descarga manual: reutiliza el instalador si ya está en `downloads/` o abre la web del fabricante indicando el nombre y la carpeta exactos.
- Muestra información del equipo: procesador, memoria, GPU, discos, versión de Windows y conexión a Internet.
- Guarda registros e informes en `logs/` y limpia los de más de 90 días.

## Programas

El catálogo incluye utilidades de ofimática, navegadores, compresión, reproducción multimedia, diagnóstico, redes y seguridad, además de aplicaciones de comunicación y juegos. Entre otras: LibreOffice, Chrome, Firefox, 7-Zip, VLC, Notepad++, CPU-Z, GPU-Z, HWiNFO, CrystalDiskInfo, Rufus, Malwarebytes, Steam y Discord.

La lista completa y los perfiles están en [`config/software.json`](config/software.json). Puedes modificar los programas, sus parámetros de instalación y los perfiles desde ese archivo; todos los campos están documentados en [`docs/software-json.md`](docs/software-json.md).

### Licencia de WinRAR (opcional)

Si tienes una licencia de WinRAR, guarda el archivo como `assets/rarreg.key`. Al instalar WinRAR, PretelToolkit copiará la licencia junto al instalador y WinRAR la aplicará automáticamente. Esa ruta está ignorada por git y el ZIP de Release la excluye, así que tu licencia no se publica.

## Uso

### Paquete portable

Descarga el ZIP desde la sección **Releases** (o genera uno con `src\compilar.ps1 -Release`) y descomprímelo. La carpeta debe conservar `PretelToolkit.exe` junto a `config/` y `assets/`. Ejecuta la aplicación y selecciona un perfil o marca los programas que quieras instalar. Windows puede solicitar permisos de administrador para algunos instaladores.

Si aparece el mensaje *“Could not create temporary directory!”*, copia la carpeta a una ruta local sin etiquetas de integridad baja (por ejemplo, el Escritorio) e inténtalo de nuevo.

### Ejecutar desde el código fuente

Necesitas Windows 10/11 y Python 3.12. Desde la carpeta del proyecto, ejecuta:

```powershell
python src\setup_pc.pyw
```

## Desarrollo

Pruebas offline (sin Internet ni hardware real; son las que ejecuta CI):

```powershell
python -m unittest discover -s src/tests -p "test_offline.py" -v
```

Pruebas de integración (necesitan Internet: descargas locales, firmas de Windows y la API de NVIDIA):

```powershell
python src\tests\test_fixes.py
```

Compilar el ejecutable con PyInstaller (versión fijada en `requirements-dev.txt`):

```powershell
powershell -ExecutionPolicy Bypass -File src\compilar.ps1
powershell -ExecutionPolicy Bypass -File src\compilar.ps1 -Release
```

Opciones de compilación:

- `-NoDeploy`: compila sin sustituir el `PretelToolkit.exe` de la raíz.
- `-Consola`: genera el `.exe` con consola para ver errores.
- `-Release`: crea `dist\PretelToolkit-v3.2.1.zip` con el ejecutable, `config/`, `assets/`, `README.md` y `LICENSE` (sin `rarreg.key`).
- `-CertThumbprint <huella>` (o variable `PRETELTOOLKIT_CERT_THUMBPRINT`): firma el ejecutable con `signtool.exe` si hay un certificado instalado.

## Estructura del proyecto

```text
src/setup_pc.pyw              lanzador de la aplicación
src/preteltoolkit/            código de la aplicación
  runtime.py                  versión, rutas y códigos de salida
  models.py                   modelos de datos
  config.py                   carga y validación de software.json
  detection.py                detección del equipo y lógica de GPU
  nvidia.py                   consulta del driver NVIDIA
  downloads.py                descargas, caché y verificación
  installer.py                instaladores, winget y Windows Update
  logs.py                     registro de sesión e informes
  theme.py                    tema visual
  winutil.py                  utilidades de Windows
  app.py                      interfaz Tkinter
src/compilar.ps1              script de compilación
src/version_info.txt          metadatos de versión del .exe
src/tests/                    pruebas offline y de integración
src/CAMBIOS.md                historial de cambios
config/software.json          catálogo y perfiles
docs/software-json.md         referencia del catálogo
assets/                       recursos gráficos
.github/workflows/ci.yml      integración continua
```

## Historial

La versión 3.2.1 añade la licencia automática de WinRAR. La 3.2.0 modularizó la aplicación, corrigió el flujo de descargas manuales y varios fallos del catálogo, reforzó la verificación de descargas y añadió pruebas offline, CI y documentación. La versión 3.1.0 reconstruyó la aplicación a partir del ejecutable 3.0.0. Consulta [`src/CAMBIOS.md`](src/CAMBIOS.md) para ver todos los detalles.
