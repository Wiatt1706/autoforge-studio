param(
    [int]$Port = 18766,
    [switch]$NoBrowser,
    [switch]$Tray,
    [switch]$Admin,
    [switch]$AppWindow = $true
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$BackendDir = Join-Path $Root "backend"
$VenvDir = Join-Path $BackendDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvPythonW = Join-Path $VenvDir "Scripts\pythonw.exe"

if ($Admin) {
    $isAdm = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $isAdm) {
        Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Port $Port"
        exit 0
    }
}

function Find-SystemPython {
    # Supports Python 3.10, 3.11, 3.12, 3.13, 3.14+ automatically!
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @("-3.12", "-3.11", "-3.13", "-3.14", "-3.10", "-3")) {
            try {
                $p = (& py $v -c "import sys; print(sys.executable)" 2>$null)
                if ($LASTEXITCODE -eq 0 -and $p -and (Test-Path $p.Trim())) {
                    return $p.Trim()
                }
            } catch {}
        }
    }
    foreach ($cmd in @("python", "python3")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found -and $found.Source -notmatch "WindowsApps\\python\.exe$") {
            return $found.Source
        }
    }
    throw "未检测到可用的 Python 3.10+ 环境。推荐直接下载官网免安装 Windows .exe 安装包，或安装 Python 3.10~3.14 后重试。"
}

if (-not (Test-Path $VenvPython)) {
    $SysPy = Find-SystemPython
    $PyVer = (& $SysPy -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')")
    Write-Host "[Runfold] 使用 Python $PyVer 初始化独立虚拟环境..." -ForegroundColor Cyan
    & $SysPy -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "创建虚拟环境失败" }

    Write-Host "[Runfold] 正在安装核心运行依赖（自动优先预编译轮子，兼容 Python 3.10 ~ 3.14+）..." -ForegroundColor Cyan
    & $VenvPython -m pip install --upgrade pip --quiet
    & $VenvPython -m pip install --prefer-binary -r (Join-Path $BackendDir "requirements.txt")
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[Runfold] 检测到当前 Python 版本部分可选视觉轮子尚未发布，自动切换核心模式安装（OCR 将启用 Windows 原生引擎）..." -ForegroundColor Yellow
        $corePkgs = @(
            "fastapi>=0.115.0", "uvicorn[standard]>=0.32.0", "pydantic>=2.10.0",
            "apscheduler>=3.10.4", "croniter>=3.0.3", "mss>=9.0.1", "pillow>=11.0.0",
            "numpy", "opencv-python>=4.10.0", "uiautomation>=2.0.20", "pynput>=1.7.7",
            "playwright>=1.49.0", "httpx>=0.27.2", "cryptography>=43.0.0",
            "psutil>=6.0.0", "python-multipart>=0.0.12"
        )
        & $VenvPython -m pip install --prefer-binary @corePkgs
        if ($LASTEXITCODE -ne 0) { throw "核心依赖安装失败，请检查网络连接或使用官网 .exe 免配置安装包。" }
        # Best-effort OCR install
        & $VenvPython -m pip install --prefer-binary rapidocr onnxruntime 2>$null
    }
}

$env:AUTOFORGE_VITE_PORT = $null
& (Join-Path $PSScriptRoot "ensure-frontend.ps1")
$env:AUTOFORGE_PORT = "$Port"
$Url = "http://127.0.0.1:$Port"

if ($Tray) {
    $entry = Join-Path $BackendDir "desktop_entry.py"
    $exe = if (Test-Path $VenvPythonW) { $VenvPythonW } else { $VenvPython }
    Start-Process -FilePath $exe -ArgumentList "`"$entry`"" -WorkingDirectory $BackendDir
    exit 0
}

# Reuse a running Studio service. Never terminate an unrelated port owner.
$reuseStudio = $false
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    try {
        $health = Invoke-RestMethod -Uri "$Url/api/health" -TimeoutSec 3 -UseBasicParsing
        $reuseStudio = $health.engine -eq "Runfold Studio"
    } catch {}
    if (-not $reuseStudio) { throw "端口 $Port 已被占用，请使用 -Port 指定其他端口。" }
    Write-Host "[Runfold] 已有工作台运行，复用现有服务。后端代码更新后请重新启动服务。" -ForegroundColor Yellow
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  Runfold Studio [源码启动] · 与正式版 .exe (:18765) 隔离运行" -ForegroundColor Cyan
Write-Host "  控制台地址: $Url" -ForegroundColor Green
Write-Host "  数据目录:   $Root\data" -ForegroundColor Gray
Write-Host "  紧急停止热键: F12 (操控向日葵/管理员窗口请右键「以管理员身份运行」)" -ForegroundColor Yellow
Write-Host "=====================================================" -ForegroundColor Cyan

if (-not $NoBrowser) {
    $openStudio = {
        param($u, $useApp)
        for ($i = 0; $i -lt 50; $i++) {
            try {
                $r = Invoke-WebRequest -Uri "$u/api/health" -UseBasicParsing -TimeoutSec 1
                if ($r.StatusCode -eq 200) { break }
            } catch {}
            Start-Sleep -Milliseconds 250
        }
        $browser = @(
            "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
            "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1

        if ($useApp -and $browser) {
            Start-Process $browser -ArgumentList "--app=$u", "--window-size=1480,920"
        } else {
            Start-Process $u
        }
    }
    if ($reuseStudio) {
        & $openStudio $Url $AppWindow.IsPresent
    } else {
        Start-Job -ScriptBlock $openStudio -ArgumentList $Url, $AppWindow.IsPresent | Out-Null
    }
}
if ($reuseStudio) { return }

Set-Location $BackendDir
& $VenvPython -m uvicorn main:app --host 0.0.0.0 --port $Port
