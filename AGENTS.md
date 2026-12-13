# Runfold 源码导航

桌面工作台、手机 PWA 和 Capacitor 应用共用 `frontend/src`。业务接口在 `backend/app/api`，执行引擎在 `backend/app/core`。下表中 `编辑器` 指 `frontend/src/components/WorkflowEditor`，`手机端` 指 `frontend/src/components/Mobile`。

## 按任务找代码

| 任务 | 建议先读 | 相关实现 |
| --- | --- | --- |
| 启动、路由 | `scripts/start.ps1`、`backend/main.py` | `backend/desktop_entry.py` 负责打包入口和托盘。前端从 `App.tsx`、`runtime.ts` 选择桌面或手机 |
| 新增步骤 | `frontend/src/constants/actions.ts`、`core/step_executor.py` | 动作默认值和展示类型在同一条定义里。属性编辑见编辑器 `inspector/`，卡片摘要见 `stepRegistry.ts` |
| 步骤表单 | 编辑器 `inspector/useStepFields.tsx`、`parameterFields.tsx` | 单参数字段复用 `form.text/number/select/checkbox`，多字段联动用 `updateParams`。示例流程见 `api/blueprints.py` |
| 编辑与保存 | 编辑器 `WorkflowWorkbench.tsx`、`stepTree.ts` | 分组在 `WorkflowSidebar.tsx`，流程配置在 `WorkflowSettingsModal.tsx`，步骤配置入口在 `StepInspector.tsx` |
| 工作流与 Python 互转 | `core/code_sync.py`、`core/script_sdk.py` | 编辑器 `ScriptModeEditor.tsx`，接口 `api/workflows.py` |
| 队列、暂停、重试 | `api/runs.py`、`core/runner.py` | `_run_steps_list` 管理执行顺序和调试，`_execute_step_core` 在 `step_executor.py` 分派动作，变量解析和控制信号在 `run_context.py` |
| 列表循环与预览 | `core/list_loop.py`、`core/list_filter.py` | 编辑器 `inspector/ListFields.tsx` 和 `api/tools.py` 的 `preview_list_items`。普通循环在 `step_executor.py` |
| 录制、取点与悬浮窗 | `core/recorder.py`、`core/overlay_tools.py` | `overlay_ui.py` 组装工具栏。录制中选区在 `core/overlays/inline.py`，与独立窗口共用 `pickers.py` 的 `bind_crop_drag` 和 `crop_result` |
| 网页与桌面操作 | `core/web_engine.py`、`core/window_engine.py` | 网页拾取和列表脚本在 `web_pickers.py`、`web_lists.py`。桌面输入、识图和等待见 `input_engine.py`、`vision_engine.py`、`readiness.py` |
| 手机远控 | 手机端 `RemoteDesktop.tsx`、`api/remote.py` | 手势、指针和文本分别在 `useDesktopGestures.ts`、`useDesktopPointer.ts`、`useDesktopText.ts`。传输见 [远控说明](docs/REMOTE_DESKTOP.md) |
| 配对、审批与跨网中继 | 手机端 `MobileApp.tsx`、`useMobileSync.ts` | `core/approval_engine.py`、`core/relay_client.py`、`cloud-relay/server.py` |
| 数据与打包 | `backend/app/models.py`、`backend/app/database.py` | 存储路径在 `backend/app/config.py`。构建和发布见 [发布说明](docs/RELEASE_GUIDE.md) |

## 定位与验证

按步骤标识或接口路径搜索能同时定位 UI、API 和执行逻辑。例如在项目根目录运行 `rg -n 'loop_list' frontend/src backend/app`。生成目录 `dist/`、`build/`、`node_modules/`、`.venv/` 和 `*.tsbuildinfo` 通常无需阅读。`data/` 存放本地业务数据和密钥，`website/` 是独立仓库。

在已安装依赖的 PowerShell 环境中，后端测试可用临时目录隔离数据。下面两组命令分别从项目根目录运行。

```powershell
$previousDataDir = $env:AUTOFORGE_DATA_DIR
Push-Location backend
try {
    $env:AUTOFORGE_DATA_DIR = Join-Path $env:TEMP ("runfold-test-" + [guid]::NewGuid())
    ./.venv/Scripts/python.exe -m unittest discover -s . -p "test_*.py"
} finally {
    $env:AUTOFORGE_DATA_DIR = $previousDataDir
    Pop-Location
}
```

```powershell
Push-Location frontend
node --test --test-concurrency=1 tests/runtime.test.mjs tests/stepTree.test.mjs
node node_modules/typescript/bin/tsc --noEmit --noUnusedLocals --noUnusedParameters
node node_modules/vite/bin/vite.js build
Pop-Location
```

浏览器回归使用构建后的 `frontend/dist`。从根目录用 `backend/.venv/Scripts/python.exe` 运行 `frontend/tests/studio_layout.py`、`operations.py` 或 `remote_desktop.py`。本地代理和启动脚本分别有 `frontend/tests/desktop_proxy.py` 和 `scripts/test_launcher.py`。
