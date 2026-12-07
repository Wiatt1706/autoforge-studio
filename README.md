# AutoForge Studio — 桌面与网页自动化 · 数字员工工作台

AutoForge Studio 是一款面向 Windows 的现代化桌面 + 网页自动化工作台与手机伴侣系统。主打**高保真所见即所得录制、录制中实时提取结果与数据复用、分支感知视觉巡检、零依赖远程手机协同与断点热重载调试**。

## 两种极简启动方式

### 方式 1：普通用户（推荐 · 零配置）
直接前往官网下载 Windows 一键安装包（`.exe`）与 Android 伴侣端（`.apk`），**无需安装 Python 或任何环境**：
- 官方网站：https://autoforge-studio-website.vercel.app
- GitHub Releases：https://github.com/Wiatt1706/autoforge-studio/releases

### 方式 2：源码运行（兼容 Python 3.10 ~ 3.14+）
仓库根目录仅保留唯一启动入口，双击即可自动初始化虚拟环境并打开控制台：
- **直接启动**：双击根目录 [`启动_AutoForge.bat`](./启动_AutoForge.bat)
- **操控向日葵 / 管理员软件**：右键 [`启动_AutoForge.bat`](./启动_AutoForge.bat) →「以管理员身份运行」（或命令行运行 `启动_AutoForge.bat admin`）
- **静默托盘运行**：命令行运行 `启动_AutoForge.bat tray`

> **全局紧急停止热键**：任意任务运行中，按键盘 **`F12`**（或 **`Ctrl+Shift+F12`**）即可毫秒级强停所有操作。

## 目录结构（精简清晰）

```text
autoforge-studio/
├── 启动_AutoForge.bat    # 唯一一键启动入口（自动适配 Python 3.10 ~ 3.14+）
├── backend/              # FastAPI 引擎、Win32 录制/回放、OCR/视觉、Playwright
├── frontend/             # React + shadcn/ui + Tailwind 桌面控制台与手机 PWA
├── mobile-app/           # Capacitor 原生 Android 伴侣客户端
├── packaging/            # PyInstaller & Inno Setup 商业级打包配置
├── scripts/              # 启动脚本、CDP 浏览器脚本与发布脚本
└── docs/                 # 发布与运维文档
```
