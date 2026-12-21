# PretelToolkit — historial de cambios

## v3.2.1 (2026-12-21)

### Licencia automática de WinRAR
- Nuevo campo opcional `sidecar_files` en `software.json`: copia archivos auxiliares junto al instalador antes de ejecutarlo.
- WinRAR incluye `"sidecar_files": ["assets/rarreg.key"]`. Si guardas tu licencia como `assets/rarreg.key`, se copia a `downloads/rarreg.key` junto a `winrar.exe` y el instalador la aplica automáticamente.
- Si el archivo de licencia no existe, se avisa en el registro y WinRAR se instala igualmente sin licencia.
- Los programas con `sidecar_files` usan el instalador directo en lugar de winget, porque winget no copiaría la licencia.
- `assets/rarreg.key` está en `.gitignore` y el ZIP de Release lo excluye para no distribuir licencias privadas.

---

## v3.2.0 (2026-12-21)

### Estructura y calidad
- **Código modularizado** en el paquete `src/preteltoolkit/`: `runtime`, `models`, `logs`, `winutil`, `detection`, `config`, `nvidia`, `downloads`, `installer`, `theme` y `app`. `src/setup_pc.pyw` queda como lanzador fino.
- **Pruebas offline** (`src/tests/test_offline.py`, `unittest`, sin Internet ni hardware real) y batería de integración actualizada (`src/tests/test_fixes.py`).
- **Integración continua** en `.github/workflows/ci.yml` (Windows, Python 3.12, sintaxis + pruebas offline).
- Documentación del catálogo en `docs/software-json.md`; licencia MIT (`LICENSE`), `.gitignore`, `requirements-dev.txt` con PyInstaller fijado y `src/version_info.txt` con metadatos de versión.
- `src/compilar.ps1`: `--version-file`, `--paths`, PyInstaller fijado (6.22.3), firma opcional con `signtool.exe` (`-CertThumbprint`) y paquete ZIP de Release (`-Release`).
- El binario `PretelToolkit.exe` deja de versionarse en git (se genera con el script de compilación).

### Fallos corregidos
1. **Descargas manuales sin salida.** Los seis programas de descarga manual (Adobe Reader, HWiNFO, GPU-Z, FileZilla, AMD Adrenalin y WhatsApp) ahora: reutilizan el instalador si ya existe en `downloads/`, lo validan (cabecera de instalador, SHA-256 y firma), o abren la web del fabricante explicando el nombre exacto y la carpeta donde guardarlo.
2. **AMD Adrenalin se auto-marcaba** en perfiles con `smart_gpu` pese a requerir descarga manual. Nuevo estado de GPU `manual`: no se marca solo y se avisa en el registro.
3. **Instalación profesional** elegía el perfil `pc_basico` en lugar de `pc_oficina` por el orden del JSON. Ahora prefiere `pc_oficina` > `oficina` > `pc_basico` > `basico`.
4. **Catálogo `software.json`:**
   - AnyDesk: argumentos corregidos a `--install "C:\Program Files (x86)\AnyDesk" --silent` (el código `0xAD1005` era de parámetros inválidos) y `winget_id` `AnyDesk.AnyDesk`.
   - WhatsApp: `winget_source: "msstore"` para el id `9NKSQGP7F2NH`.
   - GPU-Z: `winget_id` `TechPowerUp.GPU-Z`.
   - FileZilla: eliminado `winget_id` inexistente (`TimKosse.FileZilla.Client`); queda como descarga manual.
   - Malwarebytes: eliminado `url_type: "malwarebytes"` (código muerto).
   - Perfil `pc_oficina`: sin `winrar` ni `sumatra_pdf` (se mantienen Chrome, Firefox, LibreOffice, 7-Zip, Adobe Reader, Notepad++, Everything, VLC y Visual C++).
5. **Caché de descargas manipulable.** El índice `.cache.json` guarda ahora el SHA-256 del archivo; una copia truncada, modificada o sin hash no se reutiliza. Si la verificación de una copia cacheada falla, se borra y se vuelve a descargar.
6. **Verificación de descargas** sobre el `.part` antes de renombrar y política de firma clara: SHA-256 incorrecto, firma alterada (`HashMismatch`) o certificado no confiable (`NotTrusted`) borran el archivo; `requires_admin` exige firma válida o SHA-256 fijado; `signer` opcional comprueba el emisor.
7. **winget:** un tiempo de espera agotado (`TimeoutExpired`) ya no detiene el programa: se registra y se cae a la descarga directa. Se reconoce `0x8A15010D` (ya instalado) y se añaden ayudas para códigos de error de winget y AnyDesk.
8. **Descargas con certificados TLS no reconocidos** (Windows recién instalado): además de `_fetch_bytes`, la descarga de archivos reintenta con `curl.exe` de Windows.
9. **Logs:** retención de 90 días para registros e informes de sesión, `setup.log` con fecha completa y rotación a 1 MB, y protección con bloqueos para escrituras concurrentes.

### Interfaz
- Toda actualización de la interfaz desde el hilo de trabajo pasa por una cola y se ejecuta en el hilo principal de Tk.
- «Detectar de nuevo» es asíncrono, conserva la selección marcada y no congela la ventana.
- La rueda del ratón solo desplaza la lista cuando el cursor está sobre ella.
- Durante una tarea se desactivan también perfiles, casillas y botones de la barra de herramientas.
- Al cerrar con una tarea en curso se pide confirmación y se cancela de forma segura.
- Conciencia de DPI al arrancar (interfaz nítida al 125/150 %).
- Los programas portables se etiquetan como `[PORTABLE]` en la lista.

### Limitaciones conocidas
- La instalación elevada con UAC real no se ha probado de punta a punta (solo la espera y el código de salida con procesos de prueba).
- El ejecutable no va firmado si no se proporciona un certificado de firma de código.
- Si el PC no tiene driver de GPU y Windows no da el modelo («Basic Display Adapter»), NVIDIA usa el driver de respaldo de `software.json`; el bloqueo por GPU antigua sigue aplicándose.
- HWiNFO, FileZilla, GPU-Z, AMD, Adobe Reader y WhatsApp requieren descarga manual si no hay winget.

---

## v3.1.0

Código fuente reconstruido desde el .exe original (`original_reconstruido.pyw` es la versión v3.0.0
tal cual; `original\PretelToolkit_v3.0.0.exe` es el ejecutable original) y corregido en `setup_pc.pyw`.

### Fallos corregidos
1. **Falsos "instalado" sin admin.** `run_installer` espera al instalador elevado
   (`ShellExecuteEx` + espera) y usa su código de salida real; UAC cancelado = error claro.
2. **Códigos de salida.** 0, 3010, 1641 y 1638 cuentan como éxito (avisa si hay que reiniciar).
3. **Caché de descargas.** Se descarga a `.part`, se valida y se renombra; la caché solo se
   reutiliza si es de la misma URL, mismo tamaño, tiene <14 días y parece un instalador.
4. **URLs rotas** (software.json): Epic y Malwarebytes corregidas; CrystalDisk/WinSCP con User-Agent
   de curl (SourceForge); Adobe, HWiNFO, FileZilla, GPU-Z, WhatsApp y AMD pasan a descarga manual.
5. **Drivers GPU.** Detección por identificador PCI (aunque sea "Microsoft Basic Display Adapter").
   NVIDIA: se consulta la API oficial de NVIDIA y se descarga el driver más reciente compatible con
   la GPU; si falla, usa el de software.json y bloquea con aviso si la GPU es demasiado antigua para él.
6. **"Ejecutar como admin"** ya no cierra el programa si cancelas el UAC, y relanza con su propia
   carpeta temporal (antes heredaba la del proceso padre).
7. **CPU/RAM en Windows 11 24H2** (sin `wmic`): una sola llamada a PowerShell/CIM.
8. **Arranque rápido**: la ventana aparece al instante y la detección va en segundo plano.

### Menores
- `check_internet` prueba 443/53/80. `trigger_windows_update` informa de lo que hizo.
- Verificación de firma digital (Authenticode) y SHA-256 opcional (`"sha256"` en software.json).
- `software.json` roto → mensaje con línea/columna; entrada incompleta → se ignora con aviso.
- `setup.log` con fecha completa y rotación a 1 MB. Instaladores se ejecutan desde `downloads`
  (el `debug.log` de Chrome ya no cae en la raíz). Reintentos si el antivirus bloquea el archivo.

### Aspecto (interfaz)
Tema "telemetría táctica": modo oscuro (`#0A0A0A`/`#EAEAEA`), un único acento rojo (`#E61919`), verde solo
en el indicador ONLINE, Consolas en datos y Arial Black en el título, esquinas rectas, líneas de 1 px,
paneles con corchetes `[ ... ]`, categorías con `>>>`, botones planos que se invierten al pasar el ratón
y registro con errores en rojo.

### Campos nuevos opcionales en software.json (v3.1.0)
`user_agent`, `referer`, `sha256`, `unsupported_gpu_regex`, `unsupported_url`,
`url_type: "nvidia_lookup"` (además de `manual_download`).
