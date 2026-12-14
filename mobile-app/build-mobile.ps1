# Runfold Mobile 原生 Android / iOS App 一键同步脚本
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "1/3 正在构建前端移动工作台产物..." -ForegroundColor Cyan
Set-Location "$root\frontend"
pnpm run build

Write-Host "2/3 安装 Capacitor 依赖..." -ForegroundColor Cyan
Set-Location "$PSScriptRoot"
$manifest = Get-Content -Raw -Encoding utf8 "package.json" | ConvertFrom-Json
$packages = $manifest.dependencies.PSObject.Properties.Name + $manifest.devDependencies.PSObject.Properties.Name
if ($packages | Where-Object { -not (Test-Path "node_modules/$_/package.json") }) {
    npm install
    if ($LASTEXITCODE -ne 0) { throw "Capacitor 依赖安装失败" }
}

if (-not (Test-Path "android")) {
    Write-Host "首次初始化 Android 原生工程..." -ForegroundColor Yellow
    npx cap add android
}

Write-Host "3/4 同步前端产物与原生插件到 Android 工程..." -ForegroundColor Cyan
npx cap sync android

Write-Host "4/4 注入局域网网络策略、通知矢量图标、应用图标与签名配置..." -ForegroundColor Cyan
node scripts/prepare-android.mjs
Write-Host "完成！请运行 'npx cap open android' 或执行 './gradlew assembleRelease' 打出可安装 APK！" -ForegroundColor Green
