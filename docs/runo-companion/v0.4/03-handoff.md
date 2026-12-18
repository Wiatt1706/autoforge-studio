# 工程交接与验收

本次交付仅含设计稿。以下是源码定位与分工建议，未改启动路径、业务接口、应用图标或打包行为。路径相对于项目根目录。

| 负责人 | 已有能力与文件 | 后续要验证的增量 |
| --- | --- | --- |
| 桌面端 | `backend/desktop_entry.py` 的托盘与 Alt+Space，使用浏览器 app 模式打开 660 × 500 窗口 | 验证透明窗口、置顶、鼠标穿透、焦点归还、多屏缩放和单实例，保留托盘打开工作台 |
| 前端入口 | `frontend/src/App.tsx`、`runtime.ts`、`components/SpotlightCapsule.tsx` | 让新入口与旧工作台共存，统一草稿、会话和浮窗状态。桌面浏览器内的模拟拖动无法证明跨应用拖动可行 |
| 品牌与动效 | `design/Runfold-Studies/Pleat-05/` | 采用随包 CUT 原图，避免复制旧胶囊的小尺寸符号。系统指针与助手指针分层评估 |
| 文字与对话 | `frontend/src/api/client.ts` 的 architectWorkspace、`backend/app/api/workflows.py` | 复用 /api/workflows/architect，明确对话、编辑、执行意图和确认边界。现有独立胶囊提交时传入空历史，需处理上下文 |
| 模型 | `frontend/src/components/SettingsModal.tsx` | 沿用供应商和文本、视觉、路由模型配置。会话切换与全局默认分开，验证配置缺失、不可用和回退提示 |
| 语音 | `frontend/src/hooks/useLiveVoice.ts`、`backend/app/api/voice.py` | /ws/voice 已处理语音起止、转写及控制事件。新增独立唤醒词检测与麦克风状态，处理拒绝授权、误唤醒、设备变更。主人识别留待后续 |
| 流程与数据 | `backend/app/api/workflows.py`、`pools.py`、`schedules.py`，前端 WorkflowEditor | 卡片读取真实对象与状态，编辑按 ID 跳转已有工作台。保留未保存草稿、权限校验和原有调试 |
| 运行反馈 | `backend/main.py` 的 /ws/events、`backend/app/api/runs.py`、`core/runner.py`、`frontend/src/components/RuntimeHudView.tsx` | 以 run_id 关联步骤、暂停、恢复、停止及最终结果。验证断线重连和多任务归属。界面收回不得中断后台队列 |
| 鼠标与接管 | `backend/app/core/input_engine.py`、`overlay_tools.py`、`approval_engine.py`、手机端 RemoteDesktop | 仅真实桌面动作显示助手指针。校准热点与缩放，验证接管和异常退出后恢复。保留手机审批和现有 F12 紧急停止 |

## 建议顺序

1. **验证桌面窗口与光标**。先验证跨应用置顶、空白区域可点击下层窗口、拖动跨屏、缩放切换、输入法、焦点和紧急停止。品牌指针优先试验非拦截式覆盖层，实际点击目标与装饰轨迹分开。
2. **接回现有业务**。打通文字、当前会话、流程运行、数据预览、定时启停与工作台跳转。先验证正式事件和错误反馈，再决定是否合并 HUD。
3. **接入语音与个性化**。先点按收音和转写，再评估后台唤醒与功耗。唤醒名用于启动会话，执行权限仍由现有审批和确认机制决定。
4. **另行评审声纹**。明确录入、保存范围、撤销与识别失败后的操作路径，再决定是否开发。

## 离线稿检查

在项目根目录运行下面命令。需要项目已有的 Python、Playwright 和 Chrome。脚本只打开本目录的 HTML，更新 preview 下的截图，不启动 Runfold 服务。

```powershell
backend/.venv/Scripts/python.exe -u docs/runo-companion/v0.4/verify.py
```

| 场景 | 验收点 |
| --- | --- |
| 启动与空闲 | 停在胶囊，空闲后回到 48 px 球，保持模拟唤醒设置 |
| 左右开合 | 左侧球的中间位置介于起终点，右侧横坐标误差小于 1 px，两种方向都可回到原位 |
| 卡片与编辑 | 能进流程编辑，改示例运单号、暂停计划，返回后可见改变 |
| 输入与模型 | 模型标签变化，模拟转写可发送，输入含尖括号的文字按普通文本展示 |
| 执行与中断 | 自动演示保存并回球，另一次执行用 Esc 中止后隐藏表格和光标 |
| 边界与网络 | 在 1280×720、920×680、390×740、360×590 拖向右上，检查面板、球、工作台在舞台内。捕获页面脚本错误与 HTTP 请求 |

**后续实机验收**还需要多显示器负坐标、125% 至 200% 缩放、全屏应用、系统权限弹窗、断网、模型超时、麦克风权限、误唤醒、双击发送、自动化异常中断、未保存编辑和手机接管。网页原型没有验证这些系统级行为。
