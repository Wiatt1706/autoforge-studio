param(
    [int]$Port = 18765,
    [switch]$NoBrowser,
    [switch]$AppWindow = $true
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[AutoForge] 未检测到 Python 虚拟环境，正在初始化..." -ForegroundColor Yellow
    py -m venv (Join-Path $Root "backend\.venv")
    & $VenvPython -m pip install -r (Join-Path $Root "backend\requirements.txt")
}

$env:AUTOFORGE_PORT = "$Port"
$Url = "http://127.0.0.1:$Port"

# 自动清理旧端口占用，避免端口冲突导致仍然连到旧后台会话
$oldConns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
foreach ($c in $oldConns) {
    if ($c.OwningProcess -gt 0) {
        Write-Host "[AutoForge] 检测到端口 $Port 已被旧进程 (PID $($c.OwningProcess)) 占用，正在清理..." -ForegroundColor Yellow
        Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 400
    }
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  AutoForge Studio — 桌面与网页自动化数字员工引擎" -ForegroundColor Cyan
Write-Host "  PC 控制台地址: $Url" -ForegroundColor Green
Write-Host "  手机伴侣端: 在控制台右上角点击「手机客户端」扫码直连" -ForegroundColor Magenta
Write-Host "  全局紧急停止热键: F12 (或 Ctrl+Shift+F12)" -ForegroundColor Yellow
Write-Host "=====================================================" -ForegroundColor Cyan

if (-not $NoBrowser) {
    Start-Job -ScriptBlock {
        param($u, $useApp)
        for ($i = 0; $i -lt 40; $i++) {
            try {
                $r = Invoke-WebRequest -Uri "$u/api/health" -UseBasicParsing -TimeoutSec 1
                if ($r.StatusCode -eq 200) { break }
            } catch {}
            Start-Sleep -Milliseconds 300
        }
        $chrome = @(
            "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1

        if ($useApp -and $chrome) {
            Start-Process $chrome -ArgumentList "--app=$u", "--window-size=1480,920"
        } else {
            Start-Process $u
        }
    } -ArgumentList $Url, $AppWindow.IsPresent | Out-Null
}

Set-Location (Join-Path $Root "backend")
& $VenvPython -m uvicorn main:app --host 0.0.0.0 --port $Port
