$ErrorActionPreference = 'Stop'
$frontend = Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend'
Push-Location $frontend
try {
    $index = Get-Item -LiteralPath 'dist/index.html' -ErrorAction SilentlyContinue
    if ($index -and (Test-Path -LiteralPath 'dist/assets')) {
        $inputs = Get-ChildItem -Path src, public -Recurse -File
        $inputs += Get-ChildItem -File -Path *.config.*, index.html, package.json, pnpm-lock.yaml, tsconfig.json
        if (-not ($inputs | Where-Object { $_.LastWriteTimeUtc -gt $index.LastWriteTimeUtc } | Select-Object -First 1)) {
            return
        }
    }
    Write-Host '[AutoForge] 正在构建工作台和移动工作台…' -ForegroundColor Cyan
    if (-not (Get-Command pnpm.cmd -ErrorAction SilentlyContinue)) {
        throw '首次构建或更新前端需要 Node.js 和 pnpm，请安装后重新启动。'
    }
    & pnpm.cmd install --frozen-lockfile
    if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败' }
    & pnpm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw '前端构建失败，已停止启动以避免打开旧版页面' }
} finally {
    Pop-Location
}
