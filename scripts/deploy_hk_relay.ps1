param(
    [string]$Server = "ubuntu@119.28.20.139",
    [switch]$SkipGenKeys
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  Runfold 香港中继一键更新 & 发卡脚本" -ForegroundColor Cyan
Write-Host "  目标服务器: $Server" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "[1/3] 正在上传新版 Go 中继与部署配置（不会覆盖你的 .env）..." -ForegroundColor Yellow

# 分别上传，绝不覆盖服务器上的 .env
scp -r (Join-Path $Root "cloud-relay\go-relay") "${Server}:~/runfold-relay/"
if ($LASTEXITCODE -ne 0) { throw "上传 go-relay 失败" }

scp (Join-Path $Root "cloud-relay\deploy\docker-compose.cn.yml") (Join-Path $Root "cloud-relay\deploy\gen_keys.sh") "${Server}:~/runfold-relay/deploy/"
if ($LASTEXITCODE -ne 0) { throw "上传 deploy 配置失败" }

Write-Host ""
Write-Host "[2/3] 正在香港服务器重新编译并重启中继容器..." -ForegroundColor Yellow
$remoteCmd = "cd ~/runfold-relay/deploy && sed -i 's/\r$//' gen_keys.sh && chmod +x gen_keys.sh && sudo docker compose -f docker-compose.cn.yml up -d --build"
if (-not $SkipGenKeys) {
    $remoteCmd += " && sleep 2 && echo '--- 新生成的 5 张 30 天 Pro 测试卡密 ---' && ./gen_keys.sh 5 pro 30 3 '首批测试月卡'"
}
ssh -t $Server $remoteCmd
if ($LASTEXITCODE -ne 0) { throw "远程部署执行失败" }

Write-Host ""
Write-Host "[3/3] 正在验证 https://hk.runfold.top/health ..." -ForegroundColor Yellow
try {
    $health = Invoke-RestMethod -Uri "https://hk.runfold.top/health" -TimeoutSec 8
    Write-Host ("健康检查通过: " + ($health | ConvertTo-Json -Compress)) -ForegroundColor Green
} catch {
    Write-Host "健康检查暂时未响应，请稍等 5 秒刷新再试: $_" -ForegroundColor DarkYellow
}
Write-Host ""
Write-Host "全部完成！复制上方任意一张 RF-PRO-xxxx 卡密，在电脑端「连接手机 → 输入卡密激活」测试即可。" -ForegroundColor Green
