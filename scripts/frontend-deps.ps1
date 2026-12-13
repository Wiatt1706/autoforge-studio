function Initialize-FrontendDependencies([string]$NodeExe) {
    if (!$NodeExe) { throw '需要 Node.js 18 或更高版本，建议安装带 npm 的 Node.js 20+。' }
    $env:Path = "$(Split-Path $NodeExe);$env:Path"
    $check = Join-Path $PSScriptRoot '_check_frontend.cjs'
    Push-Location (Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend')
    try {
        & $NodeExe $check
        if ($LASTEXITCODE -eq 0) { return }
        Write-Host '[Runfold] 正在根据锁文件补齐前端依赖...' -ForegroundColor Cyan
        if (Get-Command pnpm.cmd -ErrorAction SilentlyContinue) {
            & pnpm.cmd install --frozen-lockfile --prod=false
        } elseif (Get-Command npx.cmd -ErrorAction SilentlyContinue) {
            & npx.cmd --yes pnpm@9.15.9 install --frozen-lockfile --prod=false
        } else {
            throw '找不到 pnpm 或 npx，请安装含 npm 的 Node.js。'
        }
        if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败，请检查上方安装日志和网络连接后重新启动。' }
        & $NodeExe $check --installed
        if ($LASTEXITCODE -ne 0) { throw '前端包仍不完整，请检查上方提示。' }
    } finally { Pop-Location }
}
