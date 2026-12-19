param(
    [string]$Version = "",
    [string]$RelayUrl = "",
    [string]$RelaySecret = "",
    [switch]$CompileCore
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

# Optional local untracked release config (packaging/.release.env)
$ReleaseEnvPath = Join-Path $Root "packaging\.release.env"
if (Test-Path $ReleaseEnvPath) {
    Get-Content $ReleaseEnvPath -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line -match '^([A-Za-z0-9_]+)\s*=\s*(.*)$') {
            $k = $Matches[1].Trim()
            $v = $Matches[2].Trim().Trim('"').Trim("'")
            if ($k -eq "OFFICIAL_RELAY_URL" -and -not $RelayUrl) { $RelayUrl = $v }
            if ($k -eq "OFFICIAL_RELAY_SECRET" -and -not $RelaySecret) { $RelaySecret = $v }
        }
    }
}

if (-not $Version) {
    $cfgText = Get-Content (Join-Path $Root "backend\app\config.py") -Raw -Encoding UTF8
    if ($cfgText -match 'APP_VERSION\s*=\s*"([^"]+)"') {
        $Version = $Matches[1]
    } else {
        $Version = "2.2.0"
    }
}

Write-Host "=== Building Runfold Commercial Windows Package v$Version ===" -ForegroundColor Cyan
if ($RelayUrl) {
    Write-Host "  Built-in Official Relay: $RelayUrl (zero-config enabled)" -ForegroundColor Green
} else {
    Write-Host "  Built-in Official Relay: none (set packaging/.release.env to enable zero-config)" -ForegroundColor DarkYellow
}

$CommercialDefaults = Join-Path $Root "backend\app\core\commercial_defaults.py"
$OriginalDefaults = Get-Content $CommercialDefaults -Raw -Encoding UTF8
$CompiledPyds = @()
$PreviousRunoDir = $env:RUNFOLD_RUNO_DIR

try {
    Write-Host "Building the Runo desktop client..." -ForegroundColor Yellow
    $RunoExe = & (Join-Path $Root "scripts/build-runo.ps1") -Force
    $env:RUNFOLD_RUNO_DIR = Split-Path -Parent $RunoExe

    # Inject build-time official relay URL & secret (never left behind in git!)
    if ($RelayUrl -or $RelaySecret) {
        $safeUrl = $RelayUrl.Replace('\', '\\').Replace('"', '\"')
        $safeSec = $RelaySecret.Replace('\', '\\').Replace('"', '\"')
        $injected = $OriginalDefaults `
            -replace 'OFFICIAL_RELAY_URL:\s*str\s*=\s*"[^"]*"', "OFFICIAL_RELAY_URL: str = `"$safeUrl`"" `
            -replace 'OFFICIAL_RELAY_SECRET:\s*str\s*=\s*"[^"]*"', "OFFICIAL_RELAY_SECRET: str = `"$safeSec`""
        Set-Content -Path $CommercialDefaults -Value $injected -Encoding UTF8 -NoNewline
    }

    # 1. Build Frontend SPA
    Write-Host "[1/5] Building Frontend (frontend/dist)..." -ForegroundColor Yellow
    Push-Location (Join-Path $Root "frontend")
    try {
        pnpm install --frozen-lockfile
        if ($LASTEXITCODE -ne 0) { throw "Frontend dependency install failed" }
        pnpm run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
    } finally {
        Pop-Location
    }

    # 2. Generate brand icons
    $PyExe = Join-Path $Root "backend\.venv\Scripts\python.exe"
    if (-not (Test-Path $PyExe)) {
        $PyExe = "python"
    }
    Write-Host "[2/5] Generating brand icons (.ico & .png)..." -ForegroundColor Yellow
    & $PyExe (Join-Path $Root "packaging\generate_icon.py")

    # 3. Optional Nuitka closed-source compilation of core commercial modules -> native .pyd
    if ($CompileCore) {
        Write-Host "[3/5] Compiling core commercial modules with Nuitka (.pyd native code)..." -ForegroundColor Yellow
        $hasNuitka = & $PyExe -c "import importlib.util; print(int(bool(importlib.util.find_spec('nuitka'))))"
        if ($hasNuitka -ne "1") {
            & $PyExe -m pip install "nuitka>=2.5.0"
        }
        $coreTargets = @(
            "backend\app\core\commercial_defaults.py",
            "backend\app\core\relay_client.py",
            "backend\app\core\remote_media.py",
            "backend\app\core\remote_stream.py"
        )
        foreach ($rel in $coreTargets) {
            $full = Join-Path $Root $rel
            $dir = Split-Path -Parent $full
            & $PyExe -m nuitka --module --remove-output --output-dir=$dir $full
            if ($LASTEXITCODE -ne 0) { throw "Nuitka failed compiling $rel" }
            $stem = [System.IO.Path]::GetFileNameWithoutExtension($full)
            $CompiledPyds += Get-ChildItem -Path $dir -Filter "$stem*.pyd"
        }
    } else {
        Write-Host "[3/5] Skipping Nuitka native compilation (pass -CompileCore to compile core .pyd)..." -ForegroundColor DarkGray
    }

    # 3b. Build & install runfold_native Rust PyO3 extension if Cargo & native-core are available
    $NativeDir = Join-Path $Root "native-core"
    $CargoCmd = (Get-Command cargo -ErrorAction SilentlyContinue)
    if ((Test-Path (Join-Path $NativeDir "Cargo.toml")) -and $CargoCmd) {
        Write-Host "[3b/5] Building Rust runfold_native PyO3 extension..." -ForegroundColor Yellow
        $hasMaturin = & $PyExe -c "import importlib.util; print(int(bool(importlib.util.find_spec('maturin'))))"
        if ($hasMaturin -ne "1") {
            & $PyExe -m pip install maturin
        }
        Push-Location $NativeDir
        try {
            $ResolvedPy = Resolve-Path $PyExe -ErrorAction SilentlyContinue
            if ($ResolvedPy) { $env:PYO3_PYTHON = $ResolvedPy.Path } else { $env:PYO3_PYTHON = $PyExe }
            $WheelOut = Join-Path $env:TEMP ("runfold-wheel-" + [guid]::NewGuid())
            & $PyExe -m maturin build --release --out $WheelOut
            if ($LASTEXITCODE -ne 0) { throw "maturin build failed for native-core" }
            $whl = Get-ChildItem -Path $WheelOut -Filter "*.whl" | Select-Object -First 1 -ExpandProperty FullName
            & $PyExe -m pip install --force-reinstall $whl
            Remove-Item -Recurse -Force $WheelOut -ErrorAction SilentlyContinue
        } finally {
            Pop-Location
        }
    }

    # 4. PyInstaller onedir build (includes dxcam DXGI capture)
    Write-Host "[4/5] Running PyInstaller (packaging/autoforge.spec)..." -ForegroundColor Yellow
    $hasPyI = & $PyExe -c "import importlib.util; print(int(bool(importlib.util.find_spec('PyInstaller'))))"
    if ($hasPyI -ne "1") {
        & $PyExe -m pip install "pyinstaller>=6.10.0"
    }
    & $PyExe -m PyInstaller --clean --noconfirm (Join-Path $Root "packaging\autoforge.spec")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }
    & $PyExe (Join-Path $Root "frontend/tests/runo.py") --native (Join-Path $Root "dist/AutoForgeStudio/_internal/bin/runo/runfold-runo.exe")
    if ($LASTEXITCODE -ne 0) { throw "Bundled Runo smoke test failed" }

    Write-Host "[4b/5] Running frozen executable --self-test..." -ForegroundColor Yellow
    $FrozenExe = Join-Path $Root "dist\AutoForgeStudio\AutoForgeStudio.exe"
    $SelfTestReport = Join-Path $env:TEMP ("runfold-selftest-" + [guid]::NewGuid() + ".txt")
    $SelfTestProc = Start-Process -FilePath $FrozenExe -ArgumentList "--self-test", "--self-test-out", $SelfTestReport -WindowStyle Hidden -Wait -PassThru
    if (Test-Path $SelfTestReport) { Get-Content $SelfTestReport -Raw | Write-Host }
    Remove-Item $SelfTestReport -Force -ErrorAction SilentlyContinue
    if ($SelfTestProc.ExitCode -ne 0) { throw "Frozen AutoForgeStudio.exe --self-test failed with code $($SelfTestProc.ExitCode)" }

    # 5. Compile Inno Setup installer (or fallback ZIP)
    $OutDir = Join-Path $Root "dist-release"
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

    $Iscc = (Get-Command iscc -ErrorAction SilentlyContinue)
    $IsccPath = if ($Iscc) { $Iscc.Source } elseif (Test-Path "C:\Program Files (x86)\Inno Setup 6\ISCC.exe") { "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" } else { $null }

    if ($IsccPath) {
        Write-Host "[5/5] Building Inno Setup installer via $IsccPath..." -ForegroundColor Yellow
        & $IsccPath "/DMyAppVersion=$Version" (Join-Path $Root "packaging\AutoForgeSetup.iss")
        $SetupExe = Join-Path $OutDir "Runfold-Setup-$Version.exe"
        $Hash = (Get-FileHash $SetupExe -Algorithm SHA256).Hash.ToLower()
        Write-Host "OK! Built: $SetupExe" -ForegroundColor Green
        Write-Host "SHA256: $Hash" -ForegroundColor Green
    } else {
        Write-Host "[5/5] Inno Setup (ISCC.exe) not found locally -> creating portable ZIP..." -ForegroundColor Yellow
        $ZipOut = Join-Path $OutDir "Runfold-Windows-$Version.zip"
        if (Test-Path $ZipOut) { Remove-Item $ZipOut -Force }
        Compress-Archive -Path (Join-Path $Root "dist\AutoForgeStudio\*") -DestinationPath $ZipOut -CompressionLevel Optimal
        Write-Host "OK! Built portable archive: $ZipOut" -ForegroundColor Green
    }
} finally {
    $env:RUNFOLD_RUNO_DIR = $PreviousRunoDir
    # Always restore clean source file so secrets are never left in working tree
    Set-Content -Path $CommercialDefaults -Value $OriginalDefaults -Encoding UTF8 -NoNewline
    foreach ($pyd in $CompiledPyds) {
        if (Test-Path $pyd.FullName) { Remove-Item $pyd.FullName -Force -ErrorAction SilentlyContinue }
    }
}
