# Catálogo `config/software.json`

`config/software.json` define qué programas ofrece PretelToolkit, cómo se descargan e instalan y qué perfiles se aplican. Se lee en tiempo de ejecución: **no hace falta recompilar** para añadir, quitar o corregir programas.

Si el archivo tiene errores de sintaxis JSON, la aplicación muestra la línea y la columna. Si una entrada individual no es válida, se ignora y se muestra un aviso en el registro al arrancar (el resto del catálogo se carga igualmente).

## Estructura general

```json
{
  "version": 6,
  "download_folder": "downloads",
  "presets": { "...": "..." },
  "programs": [ "...": "..." ]
}
```

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `version` | entero | sí | Versión del formato del catálogo. La soportada actualmente es `6`. Si no coincide se avisa y se intenta cargar igualmente. |
| `download_folder` | texto | no | Carpeta donde se guardan los instaladores, **relativa** a la carpeta de PretelToolkit y sin `..` (por defecto `downloads`). Si es absoluta o apunta fuera, se avisa y se usa `downloads`. |
| `presets` | objeto | no | Perfiles de instalación (ver más abajo). |
| `programs` | lista | sí | Programas y drivers del catálogo. |

## Programas

Cada elemento de `programs` es un objeto. Los campos `id`, `name`, `url` y `filename` son obligatorios.

| Campo | Tipo | Por defecto | Descripción |
|---|---|---|---|
| `id` | texto | — | Identificador único (sin repetidos). Se usa en los perfiles. |
| `name` | texto | — | Nombre visible en la interfaz. |
| `url` | texto | — | URL de descarga. Debe empezar por `https://` (o ser una página de descarga manual si `url_type` es `manual_download`). |
| `filename` | texto | — | Nombre simple del archivo en `download_folder` (sin rutas ni caracteres `\/:*?"<>|`). No puede repetirse entre programas. |
| `category` | texto | `"General"` | Categoría para agrupar en la lista. Se ordenan alfabéticamente; el prefijo numérico (`"1. Imprescindibles"`) fija el orden. |
| `description` | texto | `""` | Descripción bajo el nombre. |
| `install_args` | lista de textos | `[]` | Argumentos que se pasan al instalador (para `.msi` se usa `msiexec /i archivo ...args`). |
| `requires_admin` | booleano | `false` | Si es `true`, el instalador se lanza con UAC (`runas`) y se exige firma digital válida o SHA-256 fijado antes de ejecutarlo. |
| `recommended` | booleano | `false` | Marca el programa como recomendado (se usa como respaldo si no hay perfil profesional). |
| `portable` | booleano | `false` | No se instala: se copia a `download_folder\herramientas\`. |
| `winget_id` | texto | — | Identificador de winget. Si winget está disponible y la casilla está marcada, se instala/actualiza por winget en lugar de la descarga directa. |
| `winget_source` | texto | — | Fuente opcional para winget (`--source`), por ejemplo `msstore`. |
| `gpu_filter` | lista de textos | — | Filtro de GPU (p. ej. `["nvidia"]`, `["amd", "radeon"]`, `["intel"]`). Si está presente, el programa solo se auto-marca en perfiles con `smart_gpu` cuando la GPU detectada coincide. |
| `url_type` | texto | — | Comportamiento especial de la URL. Valores admitidos: `manual_download` (se abre la web del fabricante y se espera el archivo en `download_folder` con el nombre de `filename`) o `nvidia_lookup` (se consulta la API de NVIDIA para bajar el driver más reciente compatible; si falla se usa `url`). Cualquier otro valor se avisa y se trata como descarga directa. |
| `user_agent` | texto | — | User-Agent personalizado para la descarga (p. ej. `curl/8.4.0` en enlaces de SourceForge). |
| `referer` | texto | — | Cabecera `Referer` opcional. |
| `sha256` | texto | — | Hash SHA-256 esperado (64 caracteres hexadecimales). Si no coincide, el archivo se borra y se informa del error. |
| `signer` | texto | — | Texto que debe aparecer en el firmante del certificado Authenticode (p. ej. `AnyDesk`). Si la firma es válida pero de otro emisor, el archivo se borra. |
| `sidecar_files` | lista de textos | — | Archivos auxiliares que se copian junto al instalador antes de ejecutarlo. Las rutas son relativas a la carpeta de PretelToolkit (sin `..`). Se usa para licencias que el instalador detecta en su misma carpeta, como `rarreg.key` de WinRAR. Si el archivo no existe, se avisa y el programa se instala sin él. Los programas con `sidecar_files` usan el instalador directo en lugar de winget para poder aplicar la licencia. |
| `unsupported_gpu_regex` | texto | — | Expresión regular (sobre el nombre de la GPU) que indica que el instalador fijo no sirve para esa tarjeta. Si **todas** las GPU del filtro coinciden, se bloquea la descarga automática y se abre `unsupported_url`. |
| `unsupported_url` | texto | — | Página que se abre en el navegador cuando la GPU es demasiado antigua para el instalador incluido. Debe ser `https://`. |

### Descargas manuales

Con `"url_type": "manual_download"`, PretelToolkit:

1. Si el archivo `download_folder/filename` ya existe y parece un instalador, lo verifica (SHA-256 y/o firma) y lo usa para instalar o contar como descargado.
2. Si no existe, abre `url` en el navegador y muestra un error indicando el nombre exacto y la carpeta donde hay que guardarlo.
3. Si existe pero no parece un instalador (por ejemplo, una página HTML guardada por error), avisa y pide borrarlo y descargarlo de nuevo.

### Verificación de descargas

- Las descargas directas se escriben primero en `archivo.part`; solo se renombran cuando están completas, parecen un instalador (cabecera `MZ` en `.exe`, firma OLE en `.msi`) y superan la verificación.
- Si la descarga falla, se corta o se cancela, no quedan restos `.part` ni archivos finales.
- La caché (`download_folder/.cache.json`) guarda URL, tamaño y SHA-256. Una descarga previa solo se reutiliza si coincide la URL, el tamaño, el SHA-256, tiene menos de 14 días y parece un instalador.
- Firma digital (Authenticode): un archivo con firma alterada o certificado no confiable se borra. Si el programa requiere administrador y no tiene SHA-256 fijado, se exige firma válida. Sin firma y sin `requires_admin`, solo se muestra un aviso.
- Si Python no reconoce el certificado TLS (habitual en Windows recién instalado), se reintenta automáticamente con `curl.exe` de Windows.

## Perfiles (`presets`)

Cada perfil es una entrada de `presets` con clave libre (por ejemplo `pc_oficina`):

| Campo | Tipo | Por defecto | Descripción |
|---|---|---|---|
| `name` | texto | clave | Nombre del botón. |
| `description` | texto | `""` | Descripción del perfil. |
| `smart_gpu` | booleano | `false` | Añade automáticamente los programas con `gpu_filter` cuyo estado de GPU sea `ok`. Los de descarga manual (`manual`) no se marcan solos: se avisa de ellos en el registro. |
| `programs` | lista de textos | `[]` | IDs de programas que marca el perfil. Los IDs inexistentes se avisan y se ignoran. |

El botón **INSTALACIÓN PROFESIONAL** usa el perfil `pc_oficina` si existe (o `oficina`, `pc_basico`, `basico`, por ese orden), independientemente del orden en el JSON. Si no hay ninguno, marca los programas `recommended`.

### Licencia de WinRAR (`rarreg.key`)

WinRAR aplica automáticamente la licencia si `rarreg.key` está en la misma carpeta que el instalador. El catálogo lo configura con `"sidecar_files": ["assets/rarreg.key"]`.

Guarda tu licencia como `assets/rarreg.key` (esa ruta está en `.gitignore` y el ZIP de Release la excluye). Al instalar WinRAR, PretelToolkit copia `rarreg.key` junto al instalador y WinRAR la aplica sola. Si el archivo no existe, se avisa en el registro y WinRAR se instala sin licencia.

## Añadir un programa: ejemplo

```json
{
  "id": "mi_programa",
  "name": "Mi Programa",
  "category": "6. Lo que piden clientes",
  "description": "Descripción breve.",
  "url": "https://example.com/MiProgramaSetup.exe",
  "filename": "MiProgramaSetup.exe",
  "install_args": ["/S"],
  "winget_id": "Fabricante.MiPrograma",
  "requires_admin": true
}
```

Después añade `"mi_programa"` a los perfiles que corresponda y reinicia PretelToolkit. Si algo no es válido, el registro de arranque mostrará el aviso concreto (`AVISO software.json: ...`).
