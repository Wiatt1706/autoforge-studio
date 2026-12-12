param(
    [int]$BackendPort = 18766,
    [int]$FrontendPort = 5173,
    [switch]$NoBrowser,
    [switch]$NoReload,
    [switch]$BackendOnly,
    [switch]$FrontendOnly
)

# Runfold Studio — 开发模式一键启动
#   前端: Vite Dev Server (热更新, 默认 http://127.0.0.1:5173)
#   后端: uvicorn --reload (改 Python 代码自动重载, 默认 http://127.0.0.1:18766)
# 用法:
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -BackendOnly
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -NoReload -NoBrowser

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

function Write-Step([string]$msg) { Write-Host "[Runfold] $msg" -ForegroundColor Cyan }

function Assert-FreePort([int]$port) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw "端口 $port 已被占用，请先关闭现有服务或指定其他端口。"
    }
}

function Resolve-NodeExe {
    # 优先使用 PATH 中可用的、版本 >= 18 的 node；否则扫描 nvm 目录挑选最高版本
    $cmd = Get-Command node -ErrorAction SilentlyContinue
    if ($cmd) {
        $ver = (& $cmd.Source --version) 2>$null
        if ($ver -match '^v(\d+)' -and [int]$Matches[1] -ge 18) { return $cmd.Source }
    }
    $roots = @($env:NVM_HOME, "$env:APPDATA\nvm", "$env:ProgramFiles\nvm", "D:\shenbo\Setup\nvm") |
        Where-Object { $_ -and (Test-Path $_) }
    $best = $null
    $bestMajor = 0
    foreach ($r in $roots) {
        foreach ($d in (Get-ChildItem $r -Directory -ErrorAction SilentlyContinue)) {
            $exe = Join-Path $d.FullName "node.exe"
            if (Test-Path $exe) {
                $v = (& $exe --version) 2>$null
                if ($v -match '^v(\d+)') {
                    $m = [int]$Matches[1]
                    if ($m -ge 18 -and $m -gt $bestMajor) { $best = $exe; $bestMajor = $m }
                }
            }
        }
    }
    return $best
}

function Start-Backend {
    if (-not (Test-Path $VenvPython)) {
        throw "未找到后端虚拟环境: $VenvPython`n请先执行 scripts\start.ps1 完成首次初始化。"
    }
    Assert-FreePort $BackendPort

    $env:AUTOFORGE_PORT = "$BackendPort"
    $env:AUTOFORGE_VITE_PORT = if ($BackendOnly) { $null } else { "$FrontendPort" }
    $uvicornArgs = @("-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "$BackendPort")
    if (-not $NoReload) { $uvicornArgs += "--reload" }

    if ($BackendOnly) {
        Write-Step "后端启动中 (前台, --reload): http://127.0.0.1:$BackendPort"
        Set-Location $BackendDir
        & $VenvPython @uvicornArgs
        return
    }

    Write-Step "正在启动 API 服务"
    $script:BackendProcess = Start-Process -FilePath $VenvPython -ArgumentList $uvicornArgs -WorkingDirectory $BackendDir -WindowStyle Hidden -PassThru

    # 等待后端就绪
    for ($i = 0; $i -lt 120; $i++) {
        if ($script:BackendProcess.HasExited) { throw "后端启动失败，可通过 -BackendOnly 查看日志" }
        try {
            $r = Invoke-RestMethod -Uri "http://127.0.0.1:$BackendPort/api/health" -TimeoutSec 1 -UseBasicParsing
            Write-Step "后端就绪 v$($r.version)"
            return
        } catch { Start-Sleep -Milliseconds 500 }
    }
    throw "后端启动超时，可通过 -BackendOnly 查看日志"
}

function Start-Frontend {
    $nodeExe = Resolve-NodeExe
    if (-not $nodeExe) { throw "未检测到 Node.js 18+，请安装或通过 nvm 切换后再试。" }
    $nodeDir = Split-Path -Parent $nodeExe
    $env:Path = "$nodeDir;$env:Path"
    $env:VITE_BACKEND_PORT = "$BackendPort"

    if (-not (Get-Command pnpm.cmd -ErrorAction SilentlyContinue)) { throw "请安装 pnpm 10。" }
    if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
        Write-Step "首次运行，安装前端依赖..."
        Push-Location $FrontendDir
        & pnpm.cmd install --frozen-lockfile
        Pop-Location
        if ($LASTEXITCODE -ne 0) { throw "前端依赖安装失败" }
    }

    Assert-FreePort $FrontendPort
    $env:Path = "$nodeDir;$env:Path"

    $url = "http://127.0.0.1:$FrontendPort"
    if (-not $NoBrowser) {
        Start-Job -ScriptBlock {
            param($u)
            for ($i = 0; $i -lt 80; $i++) {
                try {
                    $r = Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec 1
                    if ($r.StatusCode -eq 200) { break }
                } catch {}
                Start-Sleep -Milliseconds 250
            }
            Start-Process $u
        } -ArgumentList $url | Out-Null
    }

    Write-Step "前端启动中 (Vite 热更新): $url"
    Write-Step "后端 API 代理目标: http://127.0.0.1:$BackendPort   (Ctrl+C 退出)"
    Set-Location $FrontendDir
    & pnpm.cmd exec vite --port $FrontendPort --strictPort
    if ($LASTEXITCODE -ne 0) { throw "Vite 启动失败" }
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  Runfold Studio · 开发模式" -ForegroundColor Cyan
if (-not $BackendOnly) { Write-Host "  工作台入口     : http://127.0.0.1:$FrontendPort" -ForegroundColor Green }
Write-Host "  API 端口       : $BackendPort" -ForegroundColor Gray
Write-Host "=====================================================" -ForegroundColor Cyan

if ($FrontendOnly) {
    Start-Frontend
} elseif ($BackendOnly) {
    Start-Backend
} else {
    if ($BackendPort -eq $FrontendPort) { throw "前端与 API 端口不能相同" }
    Assert-FreePort $FrontendPort
    try {
        Start-Backend
        Start-Frontend
    } finally {
        if ($script:BackendProcess -and -not $script:BackendProcess.HasExited) {
            Stop-Process -InputObject $script:BackendProcess
        }
    }
}
