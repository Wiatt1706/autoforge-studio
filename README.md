# 序岚 Orlume Studio — 桌面与网页自动化 · 数字员工工作台

Orlume Studio（原 AutoForge Studio）是一款面向 Windows 的现代化桌面 + 网页自动化工作台与手机伴侣系统。主打**高保真所见即所得录制、录制中实时提取结果与数据复用、分支感知视觉巡检、零依赖远程手机协同与断点热重载调试**。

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

## 工作台入口与开发模式

桌面工作台和手机伴侣共用 `frontend/index.html`。React 在 `src/main.tsx` 挂载一次，由 `src/App.tsx` 按路由加载桌面或手机模块。手机端的设备选择、访问口令和中继地址由 `src/api/connection.ts` 管理。桌面使用当前服务。

| 运行方式 | 工作台 | 手机伴侣 |
| --- | --- | --- |
| 双击启动脚本 | http://127.0.0.1:18766/ | 同端口的 `/mobile` |
| Windows 安装版 | http://127.0.0.1:18765/ | 同端口的 `/mobile` |
| `powershell -ExecutionPolicy Bypass -File scripts/dev.ps1` | http://127.0.0.1:5173/ | 本机预览 `/mobile` |

源码首次启动或更新前端需要 Node.js 18+ 和 pnpm 10。启动脚本会检查并构建 `frontend/dist`。开发时先关闭占用相同端口的服务，再运行开发脚本。开发模式下本机访问后端页面会跳转到 Vite，API、WebSocket 和媒体仍由后端处理。局域网手机和中继沿用后端的构建产物，修改前端后可在 `frontend` 运行 `pnpm run build` 更新。手机扫码请使用工作台生成的地址。

## 目录结构（精简清晰）

```text
autoforge-studio/
├── 启动_AutoForge.bat    # 唯一一键启动入口（自动适配 Python 3.10 ~ 3.14+）
├── backend/              # FastAPI 引擎、Win32 录制/回放、OCR/视觉、Playwright
├── frontend/             # React + shadcn/ui + Tailwind 桌面控制台与手机 PWA
├── mobile-app/           # Capacitor 手机原生外壳，复用 frontend/dist
├── packaging/            # PyInstaller & Inno Setup 商业级打包配置
├── scripts/              # 启动脚本、CDP 浏览器脚本与发布脚本
└── docs/                 # 发布与运维文档
```
