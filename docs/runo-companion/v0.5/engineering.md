# 独立工程与验收记录

## 工程结构

- `ui/index.html`、`ui/runo.css`、`ui/runo.js` 共用一份界面。打开 HTML 显示评审场景，进入原生壳时隐藏演示导航与壁纸。
- `src-tauri/tauri.conf.json` 只声明一个 main 窗口。前端使用 ui 作为静态资源目录。无前端打包器或应用后端依赖。
- `src-tauri/src/main.rs` 为 Windows 预览设置当前显示器的工作区和置顶。clip 命令拿到界面的物理矩形，先设置窗口区域再显示。退出走 quit。页面和工作台不调用创建新窗口的接口。
- `src-tauri/build.rs` 仅在发现 MinGW 自动附加默认清单时生成本工程自己的链接参数，避免与 Tauri 提供的系统控件清单冲突。不会调整全局编译器设置。

### 为什么用一块透明区域

Windows 上底层窗口覆盖启动显示器的可用区，显示范围由 SetWindowRgn 约束。动画时只更新同一窗口的可见轮廓和内部布局。此方案与真正逐帧更改系统窗口尺寸的实现有差别。外沿为阴影预留空间。透明像素的点击行为、混合 DPI、全屏应用、多屏负坐标和显卡耗电仍需实机评估。当前限制在启动显示器内。

### 状态与集成

- 单份 textarea 与 #orb 固定在 #capsule，编辑视图在同一个 #dock 内扩展。工作台与输入区的位置、宽度由 draw 统一更新。
- 预览使用 `runfold.runo.preview.05` 存会话，浏览器与原生壳各自独立。真实接入需要确认分用户隔离、存储期限、设备同步与删除策略。
- 后续可沿用 SpotlightCapsule、useLiveVoice、SettingsModal 以及 workflows、runs、pools、schedules 相关接口。现有网页工作台、Alt+Space、任务队列、手机和 F12 急停保持原状。本次没有把预览注册为系统启动项或替换现有客户端。
- 工作台里的示例步骤仅用于评审编辑布局，尚未嵌入完整 WorkflowEditor。正式接入应补充未保存修改提示、失败恢复、接管及运行状态同步。

## 本地验证

Windows 使用 Rust、Cargo、对应的链接工具和 WebView2。首次构建需要获取锁定的依赖。进入解压后的目录执行以下命令。

```powershell
./preview.ps1 -Check
./preview.ps1
```

前一条构建并在隐藏模式下校验，后一条启动交互预览。MinGW 资源工具对带空格的构建输出目录存在兼容问题。脚本将输出设在 TEMP 下的 runfold-runo-05-target，需使用无空格的临时目录。自检在第一条裁剪命令成功并核对 WebView 窗口数为 1 后退出，超时会报错。

从 Runfold 项目根目录运行以下命令可刷新预览图。独立使用需在 Python 环境中提供 Playwright 和本机 Chrome。

```powershell
backend/.venv/Scripts/python.exe docs/runo-companion/v0.5/verify.py
```

浏览器回归覆盖会话、草稿、历史、新建、标签切换、编辑前后的尺寸、发送按钮节点身份、左推右定、语音模拟、停止操作及多种视口。原生自检只覆盖启动、窗口数量及首次裁剪。两者均不验证真实电脑操控。
