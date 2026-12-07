param(
    [int]$Port = 9222,
    [string]$StartUrl = "https://cn.bing.com"
)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProfileDir = Join-Path $Root "data\cdp_profile_chrome_$Port"
New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null

$Chrome = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $Chrome) {
    Write-Error "未在本机找到 Chrome 浏览器"
    exit 1
}

Write-Host "正在启动可被 AutoForge 接管的 Chrome (CDP 端口: $Port)..." -ForegroundColor Cyan
Write-Host "持久化登录配置目录: $ProfileDir" -ForegroundColor Gray
Start-Process $Chrome -ArgumentList "--remote-debugging-port=$Port", "--user-data-dir=$ProfileDir", "--no-first-run", $StartUrl
