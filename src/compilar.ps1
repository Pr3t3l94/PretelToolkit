<#
  Compila PretelToolkit.exe a partir de src\setup_pc.pyw (paquete src\preteltoolkit).

  Uso (desde cualquier carpeta):
    powershell -ExecutionPolicy Bypass -File src\compilar.ps1
    powershell -ExecutionPolicy Bypass -File src\compilar.ps1 -NoDeploy   # compila pero no sustituye el .exe
    powershell -ExecutionPolicy Bypass -File src\compilar.ps1 -Consola    # .exe con consola (ver errores)
    powershell -ExecutionPolicy Bypass -File src\compilar.ps1 -Release    # genera ademas dist\PretelToolkit-vX.Y.Z.zip
    powershell -ExecutionPolicy Bypass -File src\compilar.ps1 -CertThumbprint <huella>  # firma con signtool

  La huella del certificado tambien se puede pasar en la variable de entorno
  PRETELTOOLKIT_CERT_THUMBPRINT. Si no hay huella, el .exe queda sin firmar (se avisa).

  Requisitos: Python 3.10+ con tkinter (el instalador de python.org lo trae) e Internet
  la primera vez (descarga PyInstaller en un entorno virtual en
  %LOCALAPPDATA%\PretelToolkit-build; se puede borrar esa carpeta cuando quieras).
  Prueba los Python que encuentre hasta dar con uno que genere un .exe con tkinter
  (algunos Python "portables" hacen que PyInstaller lo deje fuera).
  Antes de sustituir el .exe guarda la version anterior como PretelToolkit.exe.bak
  (una sola copia, se renueva en cada despliegue).
#>
param(
    [switch]$NoDeploy,
    [switch]$Consola,
    [switch]$Release,
    [string]$CertThumbprint = $env:PRETELTOOLKIT_CERT_THUMBPRINT
)

$ErrorActionPreference = 'Stop'
$src  = $PSScriptRoot
$root = Split-Path $src -Parent
$pyinstallerVersion = '6.22.3'
# Entorno y carpeta de trabajo FUERA del kit y en una ruta sin espacios: con un espacio en
# la ruta del entorno virtual, PyInstaller deja tkinter fuera del .exe.
$buildRoot = Join-Path $env:LOCALAPPDATA 'PretelToolkit-build'
$venv = Join-Path $buildRoot 'venv'
$work = Join-Path $buildRoot 'work'
$dist = Join-Path $work 'dist'
$mode = if ($Consola) { '--console' } else { '--windowed' }

$versionMatch = Select-String -Path (Join-Path $src 'preteltoolkit\runtime.py') -Pattern '^APP_VERSION\s*=\s*"([^"]+)"'
if ($versionMatch) { $appVersion = $versionMatch.Matches[0].Groups[1].Value } else { $appVersion = '0.0.0' }
Write-Host "Version de la aplicacion: $appVersion"

# 1) Candidatos: Python del PATH (sin el atajo de la Microsoft Store), los registrados
#    en el lanzador py y los de uso habitual. No se usa py.exe directamente como
#    interprete porque puede apuntar a un Python de la Store con redirecciones.
$candidates = @()
foreach ($name in 'python', 'python3') {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*\WindowsApps\*') { $candidates += $cmd.Source }
}
$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    foreach ($line in (& $pyLauncher.Source -0p 2>$null)) {
        if ($line -match '([A-Za-z]:\\.*?python\.exe)\s*$') {
            $pyPath = $Matches[1]
            if ($pyPath -notlike '*\WindowsApps\*' -and (Test-Path $pyPath)) { $candidates += $pyPath }
        }
    }
}
$candidates += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python", "$env:APPDATA\uv\python", "$env:USERPROFILE\.local\bin" `
    -Include 'python.exe', 'python3*.exe' -Recurse -Depth 3 -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -notmatch 't\.exe$|w\.exe$' -and $_.FullName -notmatch '\\Lib\\|\\Scripts\\|\\venv\\' } |
    ForEach-Object FullName
$candidates = $candidates | Select-Object -Unique

function Test-Candidate($python) {
    # cmd evita que el stderr de Python se convierta en error de PowerShell
    cmd /c "`"$python`" -c `"import tkinter, venv`" >nul 2>nul"
    return ($LASTEXITCODE -eq 0)
}

function Build-With($python) {
    if (Test-Path $venv) { Remove-Item $venv -Recurse -Force }
    if (Test-Path $work) { Remove-Item $work -Recurse -Force }
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) { return "no se pudo crear el entorno virtual" }
    $venvPy = Join-Path $venv 'Scripts\python.exe'
    & $venvPy -m pip install --quiet --upgrade "pyinstaller==$pyinstallerVersion"
    if ($LASTEXITCODE -ne 0) { return "no se pudo instalar PyInstaller (se necesita Internet)" }
    & $venvPy -m PyInstaller --noconfirm --clean --onefile $mode --name PretelToolkit `
        --icon (Join-Path $root 'assets\icon.ico') `
        --version-file (Join-Path $src 'version_info.txt') `
        --paths $src `
        --distpath $dist --workpath (Join-Path $work 'build') --specpath $work `
        (Join-Path $src 'setup_pc.pyw') | Out-Null
    if ($LASTEXITCODE -ne 0) { return "PyInstaller fallo" }
    $warn = Join-Path $work 'build\PretelToolkit\warn-PretelToolkit.txt'
    if ((Test-Path $warn) -and (Select-String -Path $warn -Pattern 'missing module named tkinter' -Quiet)) {
        return "el .exe habria quedado sin tkinter"
    }
    if (-not (Test-Path (Join-Path $dist 'PretelToolkit.exe'))) { return "no se genero el .exe" }
    return $null
}

function Find-SignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $kits = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin" -Filter signtool.exe -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match '\\x64\\' } | Sort-Object FullName -Descending
    if ($kits) { return $kits[0].FullName }
    return $null
}

function Sign-Executable($exe) {
    $signtool = Find-SignTool
    if (-not $signtool) {
        throw 'No se encontro signtool.exe. Instala el Windows SDK o ejecuta sin -CertThumbprint.'
    }
    Write-Host "Firmando con certificado $CertThumbprint ..."
    & $signtool sign /sha1 $CertThumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $exe
    if ($LASTEXITCODE -ne 0) { throw 'signtool fallo al firmar el ejecutable.' }
    Write-Host 'Firma aplicada.'
}

$built = $null
foreach ($python in $candidates) {
    if (-not (Test-Candidate $python)) { continue }
    Write-Host "Probando Python: $python"
    $problem = Build-With $python
    if (-not $problem) { $built = Join-Path $dist 'PretelToolkit.exe'; break }
    Write-Host "  descartado: $problem"
}
if (-not $built) { throw 'No se pudo compilar con ningun Python. Instala Python desde python.org (con tcl/tk) y reintenta.' }
Write-Host ("Compilado: {0} ({1:N1} MB)" -f $built, ((Get-Item $built).Length / 1MB))

# Firma de codigo opcional (Authenticode)
if ($CertThumbprint) {
    Sign-Executable $built
} else {
    Write-Host 'Firma de codigo omitida (usa -CertThumbprint <huella> o PRETELTOOLKIT_CERT_THUMBPRINT para firmar).'
}

# 2) Paquete portable para Release (ZIP con el .exe, config, assets y documentacion)
if ($Release) {
    $releaseDir = Join-Path $root 'dist'
    New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null
    $stage = Join-Path $buildRoot 'release'
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    Copy-Item $built (Join-Path $stage 'PretelToolkit.exe')
    Copy-Item (Join-Path $root 'config') (Join-Path $stage 'config') -Recurse
    # La licencia de WinRAR es privada: nunca se mete en el ZIP de Release.
    $assetsStage = Join-Path $stage 'assets'
    New-Item -ItemType Directory -Path $assetsStage -Force | Out-Null
    Get-ChildItem (Join-Path $root 'assets') -File |
        Where-Object { $_.Name -ne 'rarreg.key' } |
        Copy-Item -Destination $assetsStage
    if (Test-Path (Join-Path $root 'assets\rarreg.key')) {
        Write-Host 'Aviso: assets\rarreg.key no se incluye en el ZIP de Release (licencia privada).'
    }
    Copy-Item (Join-Path $root 'README.md') $stage
    Copy-Item (Join-Path $root 'LICENSE') $stage
    $zip = Join-Path $releaseDir "PretelToolkit-v$appVersion.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip
    Write-Host "Release portable: $zip"
}

# 3) Desplegar
if ($NoDeploy) { Write-Host 'Modo -NoDeploy: no se ha sustituido el .exe.'; return }
$target = Join-Path $root 'PretelToolkit.exe'
if (Get-Process -Name PretelToolkit -ErrorAction SilentlyContinue) {
    throw 'PretelToolkit esta en ejecucion: cierralo y vuelve a lanzar este script.'
}
if (Test-Path $target) { Copy-Item $target "$target.bak" -Force }
Copy-Item $built $target -Force
Write-Host "Desplegado en $target (copia anterior: PretelToolkit.exe.bak)"

# Aviso: si la carpeta lleva una etiqueta de integridad BAJA heredable (la ponen algunos
# entornos aislados, p. ej. el de Claude Code), el .exe nuevo la hereda y Windows lo ejecuta
# como proceso de integridad baja: "Could not create temporary directory!".
$acl = (icacls $target) -join "`n"
if ($acl -match 'Nivel obligatorio bajo|Low Mandatory Level') {
    Write-Warning "El .exe ha heredado una etiqueta de integridad BAJA de la carpeta y no arrancara."
    Write-Warning "Arreglo: copia PretelToolkit.exe con el Explorador a otra carpeta, o ejecuta en tu consola:"
    Write-Warning "  icacls `"$target`" /setintegritylevel M"
}
