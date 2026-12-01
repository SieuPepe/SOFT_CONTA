# Prepara un PC con Windows para usar y probar SOFT_CONTA.
#
# Uso (desde la carpeta del proyecto, en PowerShell):
#   powershell -ExecutionPolicy Bypass -File installer\preparar_pc.ps1
#   powershell -ExecutionPolicy Bypass -File installer\preparar_pc.ps1 -Pruebas   (además, pasa las pruebas)
#
# Qué hace (solo instala lo que falte; se puede repetir sin problema):
#   1. Python 3.11 o superior y Git (con winget, el instalador de Windows).
#   2. Las bibliotecas de Python: pypdf (facturas PDF), pillow (fotos) y pytest (pruebas).
#   3. Tesseract OCR (lectura de fotos y PDF escaneados) y sus idiomas español, euskera e inglés,
#      en una carpeta del usuario (no hace falta ser administrador para los idiomas).
#   4. Comprueba el equipo con «python -m app comprobar».
# No envía ningún dato: solo descarga programas e idiomas de sus sitios oficiales.

param([switch]$Pruebas)
$ErrorActionPreference = "Stop"
$proyecto = Split-Path -Parent $PSScriptRoot
Set-Location $proyecto

function Paso($texto) { Write-Host "`n== $texto" -ForegroundColor Cyan }
function Recargar-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Instalar-Winget($id, $nombre) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "No está winget (Instalador de aplicaciones de Microsoft Store). Instala $nombre a mano y repite."
    }
    Write-Host "Instalando $nombre con winget (puede pedir permiso de administrador)..."
    winget install -e --id $id --accept-package-agreements --accept-source-agreements
    Recargar-Path
}
function Buscar-Python {
    foreach ($c in @(@("py", "-3"), @("python"))) {
        if (Get-Command $c[0] -ErrorAction SilentlyContinue) {
            $args_ = @($c | Select-Object -Skip 1) + @("-c", "import sys; print(int(sys.version_info >= (3, 11)))")
            $ok = try { & $c[0] @args_ 2>$null } catch { $null }
            if ($ok -eq "1") { return ,$c }
        }
    }
    return $null
}

Paso "1. Python y Git"
$py = Buscar-Python
if (-not $py) { Instalar-Winget "Python.Python.3.13" "Python 3.13"; $py = Buscar-Python }
if (-not $py) { throw "Python instalado, pero esta ventana no lo ve: cierra PowerShell, ábrelo de nuevo y repite." }
$pyExe = $py[0]; $pyArgs = @($py | Select-Object -Skip 1)
Write-Host ("Python: " + (& $pyExe @pyArgs --version))
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Instalar-Winget "Git.Git" "Git" }
Write-Host ("Git: " + (git --version))

Paso "2. Bibliotecas de Python"
& $pyExe @pyArgs -m pip install --upgrade --user pypdf pillow pytest
if ($LASTEXITCODE -ne 0) { throw "No se han podido instalar las bibliotecas de Python." }

Paso "3. Tesseract OCR e idiomas"
$tess = @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe", "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $tess) {
    Instalar-Winget "UB-Mannheim.TesseractOCR" "Tesseract OCR"
    $tess = @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe", "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if ($tess) {
    Write-Host "Tesseract: $tess"
    $idiomas = Join-Path $env:LOCALAPPDATA "SOFT_CONTA\tessdata"
    New-Item -ItemType Directory -Force -Path $idiomas | Out-Null
    foreach ($i in @("spa", "eus", "eng")) {
        $destino = Join-Path $idiomas "$i.traineddata"
        if (-not (Test-Path $destino)) {
            Write-Host "Descargando el idioma $i (repositorio oficial de Tesseract)..."
            Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/tesseract-ocr/tessdata/raw/main/$i.traineddata" -OutFile $destino
        }
    }
    [Environment]::SetEnvironmentVariable("SOFT_CONTA_TESSDATA", $idiomas, "User")
    $env:SOFT_CONTA_TESSDATA = $idiomas
    Write-Host "Idiomas en $idiomas"
} else {
    Write-Host "AVISO: no se ha podido instalar Tesseract. El programa funciona, pero no leerá fotos ni PDF escaneados." -ForegroundColor Yellow
}

Paso "4. Comprobación del equipo"
& $pyExe @pyArgs -m app comprobar
$codigo = $LASTEXITCODE

if ($Pruebas) {
    Paso "5. Pruebas del programa (unos minutos)"
    & $pyExe @pyArgs -m pytest -q
    if ($LASTEXITCODE -ne 0) { Write-Host "Alguna prueba ha fallado: copia el resultado y envíalo." -ForegroundColor Red; exit 1 }
}
if ($codigo -eq 2) { exit 2 }
Write-Host "`nEquipo preparado." -ForegroundColor Green
