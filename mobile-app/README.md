# AutoForge 伴侣原生 App 工程（Capacitor Android / iOS）

本工程直接复用 `frontend/dist` 的毛玻璃伴侣端界面，通过 **Capacitor 6** 封装为可公开分发安装的原生 **Android `.apk` / iOS `.ipa`**。

## 原生解锁能力
- **原生系统强提醒通知**：集成 `@capacitor/local-notifications` 与 `@capacitor/push-notifications`，PC 端触发区域截图协助时支持锁屏横幅弹窗 + 铃声震动；
- **多 PC 主机管理与一键切换**：支持在 App 内绑定多台电脑（如“公司主机”“家里电脑”），既支持局域网 IP 直连，也支持通过 `cloud-relay` 云中继 4G/5G 全球直连；
- **零维护双端同步**：桌面端前端升级后，只需运行 `.\build-mobile.ps1` 即可自动同步到原生 App 工程。

## 打包 Android APK 步骤
1. 确保本机已安装 Node.js 20+ 与 Android Studio（含 Android SDK & JDK 17）。
2. 在本目录执行：
   ```powershell
   .\build-mobile.ps1
   npx cap open android
   ```
3. 在 Android Studio 菜单选择 **Build → Build Bundle(s) / APK(s) → Build APK(s)** 即可输出可分发安装包。

> **国内安卓离线推送提示**：如需 App 被系统完全杀后台后仍可唤醒弹窗，可在 Android 工程中叠加接入 **UniPush 2.0 / 极光推送（JPush）厂商通道（华为/小米/OPPO/vivo）** 并在 `cloud-relay/server.py` 的 `approval_created` 事件处触发推送接口。
