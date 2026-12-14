$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

function Show-Menu {
    Clear-Host
    Write-Host "======================================================" -ForegroundColor Cyan
    Write-Host "            Runfold 傻瓜式运维与发版总控台" -ForegroundColor Cyan
    Write-Host "======================================================" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "  [1] 一键打包发版（Windows 安装包 + 同步 Android App）" -ForegroundColor Green
    Write-Host "  [2] 一键更新香港服务器 & /admin 后台" -ForegroundColor Yellow
    Write-Host "  [3] 打开网页卡密管理后台 (https://hk.runfold.top/admin)" -ForegroundColor Cyan
    Write-Host "  [4] 重启本机 Runfold（测试最新代码）" -ForegroundColor White
    Write-Host "  [0] 退出" -ForegroundColor DarkGray
    Write-Host ""
}

while ($true) {
    Show-Menu
    $choice = (Read-Host "请输入数字后回车 (0-4)").Trim()
    try {
        switch ($choice) {
            "1" {
                $envFile = Join-Path $Root "packaging\.release.env"
                if (-not (Test-Path $envFile)) {
                    Write-Host ""
                    Write-Host "[首次使用提示] 请先复制 packaging\.release.env.example 改名为 packaging\.release.env" -ForegroundColor Yellow
                    Write-Host "并把里面 OFFICIAL_RELAY_SECRET 填成你香港机的 AUTOFORGE_RELAY_SECRET 后再按 1 打包。" -ForegroundColor Yellow
                    break
                }
                Write-Host "`n>>> 第 1/2 步：正在打包 Windows 安装包（内置官方节点 + DXGI）..." -ForegroundColor Cyan
                & (Join-Path $Root "packaging\build-windows.ps1")
                Write-Host "`n>>> 第 2/2 步：正在同步前端产物到 Android App..." -ForegroundColor Cyan
                & (Join-Path $Root "mobile-app\build-mobile.ps1")
                $outDir = Join-Path $Root "dist-release"
                Write-Host "`n全部完成！已为你打开产出目录，把安装包上传到 GitHub Releases，官网 runfold.top 会自动更新。" -ForegroundColor Green
                if (Test-Path $outDir) { Start-Process explorer.exe $outDir }
            }
            "2" {
                Write-Host "`n>>> 正在更新香港中继与 /admin 管理后台（按提示输入服务器密码）..." -ForegroundColor Cyan
                & (Join-Path $Root "scripts\deploy_hk_relay.ps1") -SkipGenKeys
                Write-Host "`n更新完成！请按 [3] 直接打开网页后台管理卡密。" -ForegroundColor Green
            }
            "3" {
                Write-Host "`n>>> 正在打开 https://hk.runfold.top/admin ..." -ForegroundColor Cyan
                Start-Process "https://hk.runfold.top/admin"
            }
            "4" {
                Write-Host "`n>>> 正在重启本机 Runfold..." -ForegroundColor Cyan
                & (Join-Path $Root "启动_Runfold.bat") restart
            }
            "0" {
                exit 0
            }
            default {
                Write-Host "无效选项，请输入 0 到 4 之间的数字。" -ForegroundColor Red
            }
        }
    } catch {
        Write-Host "`n[出错了] $_" -ForegroundColor Red
    }
    Write-Host ""
    Read-Host "按回车键返回主菜单"
}
