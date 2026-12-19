<#
.SYNOPSIS
  Runfold — One-Command Version Bump, Pre-Flight Verification & GitHub Release Trigger
.EXAMPLE
  .\scripts\release.ps1 -Version 2.16.0 -Notes "- AI 语音指令与录制自动抽象`n- 量化瓶颈分析与零成本缓存重放" -Push
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$Version,
    [string]$Notes = "功能优化与稳定性提升",
    [switch]$SkipChecks,
    [switch]$Push
)

$ErrorActionPreference = "Stop"
$Ver = $Version.Trim().TrimStart("v", "V")
if ($Ver -notmatch '^\d+\.\d+\.\d+$') {
    throw "版本号格式必须为 X.Y.Z（例如 2.16.0），当前收到: $Version"
}
$CommaVer = ($Ver -replace '\.', ',') + ',0'

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
Write-Host "=== Preparing Runfold Release v$Ver ===" -ForegroundColor Cyan

# 1. Sync version across all 6 source & packaging metadata files
function Replace-InFile($Path, $Pattern, $Replacement) {
    $raw = Get-Content $Path -Raw -Encoding UTF8
    $next = [regex]::Replace($raw, $Pattern, $Replacement)
    # Inno Setup needs one UTF-8 BOM. JSON and TS sources use plain UTF-8.
    $encoding = [System.Text.UTF8Encoding]::new($Path.EndsWith(".iss"))
    [System.IO.File]::WriteAllText((Resolve-Path $Path).Path, $next.TrimStart([char]0xFEFF), $encoding)
    Write-Host "  Updated version in $Path" -ForegroundColor DarkGray
}

Replace-InFile "backend\app\config.py" 'APP_VERSION\s*=\s*"[^"]+"' "APP_VERSION = `"$Ver`""
Replace-InFile "frontend\src\constants\release.ts" "APP_VERSION\s*=\s*'[^']+'" "APP_VERSION = '$Ver'"
Replace-InFile "frontend\package.json" '"version"\s*:\s*"[^"]+"' "`"version`": `"$Ver`""
Replace-InFile "mobile-app\package.json" '"version"\s*:\s*"[^"]+"' "`"version`": `"$Ver`""
Replace-InFile "packaging\AutoForgeSetup.iss" '#define MyAppVersion "[^"]+"' "#define MyAppVersion `"$Ver`""
Replace-InFile "packaging\version_info.txt" 'filevers=\([^)]+\)' "filevers=($CommaVer)"
Replace-InFile "packaging\version_info.txt" 'prodvers=\([^)]+\)' "prodvers=($CommaVer)"
Replace-InFile "packaging\version_info.txt" "StringStruct\('FileVersion',\s*'[^']+'\)" "StringStruct('FileVersion', '$Ver.0')"
Replace-InFile "packaging\version_info.txt" "StringStruct\('ProductVersion',\s*'[^']+'\)" "StringStruct('ProductVersion', '$Ver')"

# 2. Isolated Pre-flight verification (frontend checks + build, backend unit tests + verify_all + self-test)
if (-not $SkipChecks) {
    Write-Host "[1/4] Running frontend unit tests, strict TypeScript check & Vite build..." -ForegroundColor Yellow
    Push-Location "frontend"
    try {
        node --test --test-concurrency=1 tests/runtime.test.mjs tests/stepTree.test.mjs tests/chatStream.test.mjs tests/wakeVoice.test.mjs
        if ($LASTEXITCODE -ne 0) { throw "Frontend unit tests failed" }
        node node_modules/typescript/bin/tsc --noEmit --noUnusedLocals --noUnusedParameters
        if ($LASTEXITCODE -ne 0) { throw "TypeScript strict check failed" }
        pnpm run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend production build failed" }
    } finally {
        Pop-Location
    }

    $previousDataDir = $env:AUTOFORGE_DATA_DIR
    $tempDataDir = Join-Path $env:TEMP ("runfold-release-gate-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Force -Path $tempDataDir | Out-Null
    if ((Test-Path "native-core\Cargo.toml") -and (Test-Path "backend\.venv\Scripts\maturin.exe")) {
        Write-Host "[1.5/4] Checking & rebuilding native-core Rust extension..." -ForegroundColor Yellow
        Push-Location "native-core"
        try {
            $env:PYO3_PYTHON = (Resolve-Path "..\backend\.venv\Scripts\python.exe").Path
            cargo fmt --check
            if ($LASTEXITCODE -ne 0) { throw "Rust formatting check failed" }
            cargo clippy --workspace --all-targets -- -D warnings
            if ($LASTEXITCODE -ne 0) { throw "Rust clippy check failed" }
            cargo test -p runfold-win32
            if ($LASTEXITCODE -ne 0) { throw "Rust native-core tests failed" }
            & "..\backend\.venv\Scripts\maturin.exe" develop --release
            if ($LASTEXITCODE -ne 0) { throw "maturin develop --release failed" }
        } finally {
            Pop-Location
        }
    }
    Push-Location "backend"
    try {
        $env:AUTOFORGE_DATA_DIR = $tempDataDir

        Write-Host "[2/4] Running full backend unit test suite..." -ForegroundColor Yellow
        & ".\.venv\Scripts\python.exe" -m unittest discover -s . -p "test_*.py"
        if ($LASTEXITCODE -ne 0) { throw "Backend unit test suite failed" }

        Write-Host "[3/4] Running backend verify_all E2E suite..." -ForegroundColor Yellow
        & ".\.venv\Scripts\python.exe" verify_all.py
        if ($LASTEXITCODE -ne 0) { throw "Backend verify_all.py failed" }

        Write-Host "[4/4] Running desktop_entry --self-test gate..." -ForegroundColor Yellow
        & ".\.venv\Scripts\python.exe" desktop_entry.py --self-test
        if ($LASTEXITCODE -ne 0) { throw "desktop_entry.py --self-test failed" }
    } finally {
        $env:AUTOFORGE_DATA_DIR = $previousDataDir
        Pop-Location
        Remove-Item -Recurse -Force $tempDataDir -ErrorAction SilentlyContinue
    }
}

# 3. Git commit, annotated tag, and optional push
if (-not (Test-Path ".git")) {
    Write-Host "`n版本文件已同步并校验通过！当前目录尚未初始化主代码 Git 仓库。" -ForegroundColor Yellow
    Write-Host "请按 RELEASE_GUIDE.md 绑定你的 GitHub 主仓库（如 Wiatt1706/runfold）后再推送标签 v$Ver。" -ForegroundColor Yellow
    exit 0
}

git add backend/app/config.py frontend/src/constants/release.ts frontend/package.json mobile-app/package.json packaging/AutoForgeSetup.iss packaging/version_info.txt
git commit -m "chore(release): v$Ver"
git tag -a "v$Ver" -m "$Notes"

if ($Push) {
    Write-Host "Pushing branch and tag v$Ver to origin..." -ForegroundColor Cyan
    git push origin HEAD
    git push origin "v$Ver"
    Write-Host "`n已推送 v$Ver！GitHub Actions 正在云端自动打包 Windows .exe 与 Android .apk，约 6~10 分钟后官网与客户端将自动检测到新版本！" -ForegroundColor Green
} else {
    Write-Host "`n已提交版本并打好本地标签 v$Ver！确认无误后执行以下命令即可触发云端自动构建与全端更新：" -ForegroundColor Green
    Write-Host "  git push origin HEAD; git push origin v$Ver" -ForegroundColor White
}
