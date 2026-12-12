param(
    [int]$BackendPort = 18766,
    [int]$FrontendPort = 5173,
    [switch]$NoBrowser,
    [switch]$NoReload,
    [switch]$BackendOnly,
    [switch]$FrontendOnly,
    [switch]$Restart,
    [switch]$Stop
)

# Runfold Studio — 开发模式一键启动
#   前端: Vite Dev Server (热更新, 默认 http://127.0.0.1:5173)
#   后端: uvicorn --reload (改 Python 代码自动重载, 默认 http://127.0.0.1:18766)
# 用法:
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -BackendOnly
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -NoReload -NoBrowser
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Restart -NoBrowser
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Stop
# 也可双击/运行: 启动_AutoForge.bat dev | dev-stop

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

function Write-Step([string]$msg) { Write-Host "[Runfold] $msg" -ForegroundColor Cyan }

function Stop-ProcessTree([int]$ProcessId) {
    if ($ProcessId -le 0) { return }
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$ProcessId" -ErrorAction SilentlyContinue
    foreach ($child in $children) { Stop-ProcessTree $child.ProcessId }
    $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if ($proc) {
        Write-Step "停止进程 PID $ProcessId ($($proc.ProcessName))"
        Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
    }
}

function Stop-DevServices {
    $ports = @()
    if (-not $FrontendOnly) { $ports += $BackendPort }
    if (-not $BackendOnly) { $ports += $FrontendPort }
    foreach ($port in ($ports | Sort-Object -Unique)) {
        $conns = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
        if ($conns.Count -eq 0) {
            Write-Step "端口 $port 无监听"
            continue
        }
        foreach ($procId in ($conns.OwningProcess | Sort-Object -Unique)) {
            # 若监听者是 reload 工作进程，先结束 uvicorn 父进程，防止它自动拉起新实例
            $procInfo = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
            if ($procInfo) {
                $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($procInfo.ParentProcessId)" -ErrorAction SilentlyContinue
                if ($parent -and $parent.Name -match 'python' -and $parent.CommandLine -match 'uvicorn\s+main:app') {
                    Stop-ProcessTree $parent.ProcessId
                }
            }
            # 父进程可能已退出，仍需清理继承监听 socket 的残留工作子进程
            $workers = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$procId" -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match 'python|node' })
            foreach ($worker in $workers) { Stop-ProcessTree $worker.ProcessId }
            Stop-ProcessTree $procId
        }
    }

    for ($i = 0; $i -lt 30; $i++) {
        $busy = $false
        foreach ($port in $ports) {
            if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { $busy = $true }
        }
        if (-not $busy) {
            Write-Step "开发端口已释放"
            return
        }
        Start-Sleep -Milliseconds 300
    }
    throw "部分开发端口仍被占用；若旧服务以管理员身份运行，请用管理员终端执行 -Restart/-Stop。"
}

function Assert-FreePort([int]$port) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw "端口 $port 已被占用，可执行 scripts\dev.ps1 -Restart 自动清理后重启。"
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

if ($Stop -and $Restart) { throw "-Stop 与 -Restart 不能同时使用" }

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  Runfold Studio · 开发模式" -ForegroundColor Cyan
if (-not $BackendOnly) { Write-Host "  工作台入口     : http://127.0.0.1:$FrontendPort" -ForegroundColor Green }
Write-Host "  API 端口       : $BackendPort" -ForegroundColor Gray
Write-Host "=====================================================" -ForegroundColor Cyan

if ($Stop) {
    Stop-DevServices
    exit 0
}
if ($Restart) { Stop-DevServices }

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
