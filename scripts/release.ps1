<#
.SYNOPSIS
  Runfold Studio — One-Command Version Bump, Pre-Flight Verification & GitHub Release Trigger
.EXAMPLE
  .\scripts\release.ps1 -Version 2.2.1 -Notes "- 优化录制体验`n- 修复若干已知问题" -Push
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
    throw "版本号格式必须为 X.Y.Z（例如 2.2.1），当前收到: $Version"
}

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
Write-Host "=== Preparing Runfold Studio Release v$Ver ===" -ForegroundColor Cyan

# 1. Sync version across all 5 source files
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

# 2. Pre-flight verification (frontend build + backend regression suite)
if (-not $SkipChecks) {
    Write-Host "[1/2] Running frontend build check..." -ForegroundColor Yellow
    Push-Location "frontend"
    pnpm run build
    Pop-Location

    Write-Host "[2/2] Running backend verify_all regression suite..." -ForegroundColor Yellow
    Push-Location "backend"
    & ".\.venv\Scripts\python.exe" verify_all.py
    Pop-Location
}

# 3. Git commit, annotated tag, and optional push
if (-not (Test-Path ".git")) {
    Write-Host "`n版本文件已同步并校验通过！当前目录尚未初始化主代码 Git 仓库。" -ForegroundColor Yellow
    Write-Host "请按 RELEASE_GUIDE.md 绑定你的 GitHub 主仓库（如 Wiatt1706/autoforge-studio）后再推送标签 v$Ver。" -ForegroundColor Yellow
    exit 0
}

git add backend/app/config.py frontend/src/constants/release.ts frontend/package.json mobile-app/package.json packaging/AutoForgeSetup.iss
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
