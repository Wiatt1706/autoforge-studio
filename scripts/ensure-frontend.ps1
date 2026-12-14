param([string]$NodeExe, [switch]$Development, [switch]$Force)
$ErrorActionPreference = 'Stop'
$frontend = Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend'
Push-Location $frontend
try {
    $index = Get-Item -LiteralPath 'dist/index.html' -ErrorAction SilentlyContinue
    if (!$Force -and $index -and (Test-Path -LiteralPath 'dist/assets')) {
        $inputs = @(Get-ChildItem -Path src, public -Recurse -File)
        $inputs += Get-ChildItem -File -Path *.config.*, index.html, package.json, pnpm-lock.yaml, tsconfig.json
        if (-not ($inputs | Where-Object { $_.LastWriteTimeUtc -gt $index.LastWriteTimeUtc } | Select-Object -First 1)) {
            return
        }
    }
    if ($Force -and (Test-Path -LiteralPath 'dist')) {
        Remove-Item -LiteralPath 'dist' -Recurse -Force -ErrorAction SilentlyContinue
    }
    Write-Host '[Runfold] 正在构建工作台和移动工作台…' -ForegroundColor Cyan
    if (!$NodeExe) { $NodeExe = (Get-Command node.exe -ErrorAction SilentlyContinue).Source }
    if (!$Development) {
        . (Join-Path $PSScriptRoot 'frontend-deps.ps1')
        Initialize-FrontendDependencies $NodeExe
        & $NodeExe node_modules/typescript/bin/tsc -b
        if ($LASTEXITCODE -ne 0) { throw '前端类型检查失败' }
    }
    & $NodeExe node_modules/vite/bin/vite.js build
    if ($LASTEXITCODE -ne 0) { throw '前端构建失败，已停止启动以避免打开旧版页面' }
} finally {
    Pop-Location
}
