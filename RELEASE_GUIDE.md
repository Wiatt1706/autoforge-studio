# AutoForge Studio 双端发版与自动更新操作指南

本项目已打通 **「本地开发调试 → 一键推送标签 → GitHub Actions 云端自动打 Windows `.exe` & Android `.apk` → 官网自动更新直链 → PC 端与手机端自动弹窗升级」** 全闭环。

---

## 一、首次初始化主代码仓库（仅需执行一次）

1. 在 GitHub 上新建一个 **Public（公开）** 空仓库：`https://github.com/Wiatt1706/autoforge-studio`
   > 说明：本地的 `data/autoforge.db` 与 `.vault.key` 已被 `.gitignore` 严格排除，**不会**上传你的私人流程、数据池或密码；`website/` 独立部署在官网仓库，也不会重复提交。
2. 在项目根目录 `D:\Projects\open source\autoforge-studio` 打开 PowerShell 执行：
   ```powershell
   git init -b main
   git add .
   git commit -m "feat: AutoForge Studio v2.2.0 dual-platform release & auto-updater"
   git remote add origin https://github.com/Wiatt1706/autoforge-studio.git
   git push -u origin main
   git tag -a v2.2.0 -m "AutoForge Studio v2.2.0 首个双端正式发行版（Windows Setup.exe + Android 伴侣 APK + 双端自动更新）"
   git push origin v2.2.0
   ```
3. 打开 GitHub 仓库的 **Actions** 页面，等待约 6~10 分钟，流水线会自动产出：
   - `AutoForge-Studio-Setup-2.2.0.exe`（Windows 双击安装版）
   - `AutoForge-Companion-2.2.0.apk`（Android 真机可安装伴侣 App）
   - `latest.json`（供官网、电脑端、手机端自动检查更新）

---

## 二、日常开发与一键发版流程

1. **本地开发与调试**：正常修改代码并用本地环境测试；
2. **确认无误后一条命令发版**：
   ```powershell
   .\scripts\release.ps1 -Version 2.2.1 -Notes "- 优化录制条响应速度`n- 修复某某问题" -Push
   ```
   脚本会自动完成：**同步 5 处版本号 → 编译前端校验 → 跑后端回归测试 → 提交并打 tag 推送 GitHub**。
3. **后续全自动生效**：
   - **官网（Vercel）**：自动拉取最新 GitHub Releases，免改官网代码即显示最新版本号与 `.exe`/`.apk` 直链；
   - **已安装电脑端**：打开工作台自动弹窗提示新版本 → 点击「立即下载并升级」→ 自动 SHA256 校验并静默覆盖升级（`%APPDATA%\AutoForgeStudio\data` 中历史流程与凭据 100% 保留）；
   - **已安装手机端 APK**：打开 App 自动弹窗提示新版本 → 点击「立即下载更新 APK」覆盖安装（已绑定的 PC 主机与 PIN 自动保留）。

---

## 三、（可选）配置持久化 Android 签名密钥

如果不配置密钥，GitHub Actions 也能产出可安装的 `.apk`；但为了以后手机端**每次弹窗更新都可以直接覆盖安装而不提示“签名不一致”**，建议花 1 分钟配置一次持久化密钥：

```powershell
keytool -genkey -v -keystore autoforge-release.keystore -alias autoforge -keyalg RSA -keysize 2048 -validity 10000
[Convert]::ToBase64String([IO.File]::ReadAllBytes("autoforge-release.keystore")) | Set-Clipboard
```

然后在 GitHub 主仓库 **Settings → Secrets and variables → Actions** 中新增 4 个 Secret：
- `ANDROID_KEYSTORE_BASE64`（粘贴刚刚复制的 Base64）
- `ANDROID_KEYSTORE_PASSWORD`（你设置的密钥库密码）
- `ANDROID_KEY_ALIAS`（填 `autoforge`）
- `ANDROID_KEY_PASSWORD`（你设置的密钥密码）

## 四、确保手机真机 100% 可用的两种连接方式

1. **局域网模式（免费、零部署）**：手机与电脑连同一个 Wi-Fi → 在电脑端点击右上角「手机伴侣」复制链接（如 `http://192.168.1.3:18765/mobile?pin=xxxxxx`）→ 打开手机 APK 粘贴并点击 **「测试连通并绑定电脑」** 即可。
2. **4G/5G 远程连私有机**：将本仓库 `cloud-relay/` 目录用 Docker 部署到任意带公网地址的服务器或云容器（如 Render / 腾讯云轻量），在桌面端「系统与凭据」填入中继地址即可实现跨网 4G/5G 秒连。
