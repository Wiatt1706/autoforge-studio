# Runfold 移动工作台 工程（Capacitor Android / iOS）

本工程复用 `frontend/dist` 的移动工作台，通过 **Capacitor 6** 构建 Android 安装包。当前仓库有 iOS 配置和脚本，尚未包含 iOS 或 HarmonyOS NEXT 原生工程，也未提供这两个平台的安装包。

在 iPhone 或原生鸿蒙设备上可先用浏览器打开电脑提供的 HTTPS 工作台链接。桌面授权需要 Web Crypto 和 IndexedDB。使用「扫一扫」、相册识别或粘贴电脑端的连接链接即可完成绑定。没有可用的 WebRTC 线路时可通过原地址使用加密兼容通道。实际兼容性需要在对应设备上验证。

## 手机端能力

- **远控恢复**。手机切回前台时会尝试回到原画布。电脑锁屏时暂停控制，请在电脑端解锁后等待画面恢复。手机无法代输 Windows 登录密码。
- **电脑剪贴板**。在电脑「连接手机」中开启「读取电脑剪贴板」，再从远控「更多」里选择「复制到手机」或「同步剪贴板」。详见[远程桌面说明](../docs/REMOTE_DESKTOP.md#将电脑复制的文字带到手机)。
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
