param(
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

if (-not $Version) {
    $cfgText = Get-Content (Join-Path $Root "backend\app\config.py") -Raw -Encoding UTF8
    if ($cfgText -match 'APP_VERSION\s*=\s*"([^"]+)"') {
        $Version = $Matches[1]
    } else {
        $Version = "2.2.0"
    }
}

Write-Host "=== Building AutoForge Studio Windows Package v$Version ===" -ForegroundColor Cyan

# 1. Build Frontend SPA
Write-Host "[1/4] Building Frontend (frontend/dist)..." -ForegroundColor Yellow
Push-Location (Join-Path $Root "frontend")
pnpm install --frozen-lockfile
pnpm run build
Pop-Location

# 2. Generate brand icons
$PyExe = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $PyExe)) {
    $PyExe = "python"
}
Write-Host "[2/4] Generating brand icons (.ico & .png)..." -ForegroundColor Yellow
& $PyExe (Join-Path $Root "packaging\generate_icon.py")

# 3. PyInstaller onedir build
Write-Host "[3/4] Running PyInstaller (packaging/autoforge.spec)..." -ForegroundColor Yellow
$hasPyI = & $PyExe -c "import importlib.util; print(int(bool(importlib.util.find_spec('PyInstaller'))))"
if ($hasPyI -ne "1") {
    & $PyExe -m pip install "pyinstaller>=6.10.0"
}
& $PyExe -m PyInstaller --clean --noconfirm (Join-Path $Root "packaging\autoforge.spec")

# 4. Compile Inno Setup installer (or fallback ZIP)
$OutDir = Join-Path $Root "dist-release"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$Iscc = (Get-Command iscc -ErrorAction SilentlyContinue)
$IsccPath = if ($Iscc) { $Iscc.Source } elseif (Test-Path "C:\Program Files (x86)\Inno Setup 6\ISCC.exe") { "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" } else { $null }

if ($IsccPath) {
    Write-Host "[4/4] Building Inno Setup installer via $IsccPath..." -ForegroundColor Yellow
    & $IsccPath "/DMyAppVersion=$Version" (Join-Path $Root "packaging\AutoForgeSetup.iss")
    $SetupExe = Join-Path $OutDir "AutoForge-Studio-Setup-$Version.exe"
    $Hash = (Get-FileHash $SetupExe -Algorithm SHA256).Hash.ToLower()
    Write-Host "OK! Built: $SetupExe" -ForegroundColor Green
    Write-Host "SHA256: $Hash" -ForegroundColor Green
} else {
    Write-Host "[4/4] Inno Setup (ISCC.exe) not found locally -> creating portable ZIP..." -ForegroundColor Yellow
    $ZipOut = Join-Path $OutDir "AutoForge-Studio-Windows-$Version.zip"
    if (Test-Path $ZipOut) { Remove-Item $ZipOut -Force }
    Compress-Archive -Path (Join-Path $Root "dist\AutoForgeStudio\*") -DestinationPath $ZipOut -CompressionLevel Optimal
    Write-Host "OK! Built portable archive: $ZipOut" -ForegroundColor Green
}
