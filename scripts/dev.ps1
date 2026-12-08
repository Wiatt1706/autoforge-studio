param(
    [int]$BackendPort = 18766,
    [int]$FrontendPort = 5173,
    [switch]$NoBrowser,
    [switch]$NoReload,
    [switch]$BackendOnly,
    [switch]$FrontendOnly
)

# AutoForge Studio — 开发模式一键启动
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

function Write-Step([string]$msg) { Write-Host "[AutoForge] $msg" -ForegroundColor Cyan }

function Stop-Port([int]$port) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        if ($c.OwningProcess -gt 0) {
            Write-Host "[AutoForge] 释放端口 $port (PID $($c.OwningProcess))" -ForegroundColor Yellow
            Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
        }
    }
    if ($conns) { Start-Sleep -Milliseconds 500 }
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
    Stop-Port $BackendPort

    $env:AUTOFORGE_PORT = "$BackendPort"
    $uvicornArgs = @("-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "$BackendPort")
    if (-not $NoReload) { $uvicornArgs += "--reload" }

    if ($BackendOnly) {
        Write-Step "后端启动中 (前台, --reload): http://127.0.0.1:$BackendPort"
        Set-Location $BackendDir
        & $VenvPython @uvicornArgs
        return
    }

    Write-Step "后端启动中 (独立窗口): http://127.0.0.1:$BackendPort"
    $argLine = ($uvicornArgs | ForEach-Object { if ($_ -match '\s') { "'$_'" } else { $_ } }) -join ' '
    $cmdLine = "`$env:AUTOFORGE_PORT='$BackendPort'; Set-Location '$BackendDir'; & '$VenvPython' $argLine"
    Start-Process powershell -ArgumentList "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $cmdLine | Out-Null

    # 等待后端就绪
    for ($i = 0; $i -lt 120; $i++) {
        try {
            $r = Invoke-RestMethod -Uri "http://127.0.0.1:$BackendPort/api/health" -TimeoutSec 1 -UseBasicParsing
            Write-Step "后端就绪 v$($r.version)"
            return
        } catch { Start-Sleep -Milliseconds 500 }
    }
    Write-Host "[AutoForge] 后端启动超时，请查看独立窗口中的日志" -ForegroundColor Red
}

function Start-Frontend {
    $nodeExe = Resolve-NodeExe
    if (-not $nodeExe) { throw "未检测到 Node.js 18+，请安装或通过 nvm 切换后再试。" }
    $nodeDir = Split-Path -Parent $nodeExe
    $env:Path = "$nodeDir;$env:Path"
    $env:VITE_BACKEND_PORT = "$BackendPort"

    if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
        Write-Step "首次运行，安装前端依赖..."
        Push-Location $FrontendDir
        & npm.cmd install --no-audit --no-fund
        Pop-Location
        if ($LASTEXITCODE -ne 0) { throw "前端依赖安装失败" }
    }

    Stop-Port $FrontendPort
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
    & npm.cmd run dev -- --port $FrontendPort
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  AutoForge Studio · 开发模式" -ForegroundColor Cyan
Write-Host "  前端(Vite/HMR) : http://127.0.0.1:$FrontendPort" -ForegroundColor Green
Write-Host "  后端(uvicorn)  : http://127.0.0.1:$BackendPort" -ForegroundColor Green
Write-Host "=====================================================" -ForegroundColor Cyan

if ($FrontendOnly) {
    Start-Frontend
} elseif ($BackendOnly) {
    Start-Backend
} else {
    Start-Backend
    Start-Frontend
}
