from __future__ import annotations
from typing import Any
from fastapi import APIRouter, HTTPException

from app.database import db
from app.models import DataPoolCreate, WorkflowCreate, WorkflowSettings, WorkflowStep

router = APIRouter(prefix="/api/blueprints", tags=["blueprints"])


STANDARD_BLUEPRINTS: list[dict[str, Any]] = [
    {
        "id": "bp_web_login_remote_assist",
        "name": "网页自动登录 + 区域截图手机反馈反写",
        "category": "网页自动化",
        "difficulty": "入门推荐",
        "mode": "steps",
        "icon": "globe",
        "summary": "通过 CDP 接管本机 Chrome 保留登录态，自动填写加密凭据，遇到图形验证或风控画面时截取局部区域推送到手机客户端，收到反馈后精准反写并继续。",
        "capabilities": ["CDP 网页接管", "加密凭据库", "远程截图反馈", "DOM 校验"],
        "highlights": [
            "零明文密码：登录凭据直接引用 {{secret.demo_web_password}} 本地 Fernet 加密库",
            "远程人机闭环：截图仅发送关键局部区域到移动工作台，回复后自动反写输入框",
            "断点容错：登录完成后自动提取页面元素文本校验结果，失败自动截屏留证",
        ],
        "usage_tips": [
            "运行前点击「一键启动可接管 Chrome」打开 9222 调试端口",
            "将示例 URL 与 CSS 选择器替换成你的目标后台（可用「网页拾取」一键捕获）",
            "如需手机 4G/5G 接收截图，点击右上角「手机客户端」开启公网穿透并扫码",
        ],
        "companion_pool": None,
        "workflow": {
            "name": "案例01 · 网页登录与手机远程协助",
            "description": "标准范例：CDP 接管浏览器 + 加密凭据填表 + 手机截图反馈反写 + 登录态校验",
            "category": "标准案例",
            "tags": ["标准案例", "网页自动化", "远程协助"],
            "mode": "steps",
            "variables": {
                "target_url": "https://example.com/login",
                "username": "admin@company.com",
            },
            "settings": {
                "human_like": True,
                "mouse_speed": 1.1,
                "default_delay_ms": 180,
                "screenshot_on_error": True,
                "show_hud": True,
                "failsafe_corner": True,
                "timeout_sec": 300,
                "browser_mode": "cdp",
                "cdp_url": "http://127.0.0.1:9222",
                "browser_channel": "chrome",
                "headless": False,
            },
            "steps": [
                {
                    "id": "bp1_s1",
                    "name": "连接本机 Chrome (CDP 9222)",
                    "type": "web_connect",
                    "comment": "优先复用你已经登录或配置好代理的真实 Chrome 浏览器",
                    "params": {
                        "mode": "cdp",
                        "cdp_url": "http://127.0.0.1:9222",
                        "channel": "chrome",
                        "headless": False,
                        "profile_name": "default",
                    },
                },
                {
                    "id": "bp1_s2",
                    "name": "打开目标登录页面",
                    "type": "web_goto",
                    "comment": "URL 使用流程变量 {{target_url}}，便于多环境复用",
                    "params": {
                        "url": "{{target_url}}",
                        "wait_until": "domcontentloaded",
                        "timeout_ms": 30000,
                    },
                },
                {
                    "id": "bp1_s3",
                    "name": "填写登录账号",
                    "type": "web_input",
                    "comment": "请使用右侧「拾取网页元素」替换为目标站点的账号框选择器",
                    "params": {
                        "selector": "input[name='username']",
                        "text": "{{username}}",
                        "input_mode": "fill",
                        "clear_before": True,
                        "press_enter": False,
                        "delay_ms": 30,
                        "timeout_ms": 10000,
                    },
                },
                {
                    "id": "bp1_s4",
                    "name": "填写本地加密密码",
                    "type": "web_input",
                    "comment": "在「系统配置 → 加密凭据库」添加 demo_web_password 即可安全注入",
                    "params": {
                        "selector": "input[type='password']",
                        "text": "{{secret.demo_web_password}}",
                        "input_mode": "fill",
                        "clear_before": True,
                        "press_enter": False,
                        "delay_ms": 30,
                        "timeout_ms": 10000,
                    },
                },
                {
                    "id": "bp1_s5",
                    "name": "📱 截取验证区发手机并自动反写",
                    "type": "human_approval",
                    "comment": "可将截图范围改为网页选择器或框选区域；收到手机回复后自动填入下方输入框",
                    "params": {
                        "title": "请查看登录验证区域并回复",
                        "prompt": "查看截图中的图形校验或风控提示，在手机回复结果后将自动写入输入框",
                        "approval_type": "text_input",
                        "capture_mode": "web_selector",
                        "web_selector": "img.captcha-img",
                        "region": None,
                        "save_to": "client_feedback",
                        "auto_input_selector": "input[name='captcha']",
                        "auto_type_desktop": False,
                        "target_x": None,
                        "target_y": None,
                        "clear_before": False,
                        "press_enter": False,
                        "timeout_sec": 300,
                        "on_reject": "fail",
                    },
                },
                {
                    "id": "bp1_s6",
                    "name": "点击登录按钮",
                    "type": "web_click",
                    "comment": "支持 CSS / XPath / text=登录 等多种定位方式",
                    "params": {
                        "selector": "button[type='submit']",
                        "button": "left",
                        "clicks": 1,
                        "force": False,
                        "timeout_ms": 10000,
                    },
                },
                {
                    "id": "bp1_s7",
                    "name": "等待后台首页加载完成",
                    "type": "web_wait",
                    "comment": "确认关键导航元素出现，避免页面未就绪导致后续误点",
                    "params": {
                        "selector": ".dashboard-header",
                        "state": "visible",
                        "timeout_ms": 15000,
                    },
                },
                {
                    "id": "bp1_s8",
                    "name": "提取当前登录态并记录日志",
                    "type": "log_message",
                    "comment": "验证整个登录闭环完成",
                    "params": {
                        "message": "登录成功，远程反馈值：{{client_feedback}}",
                        "level": "success",
                    },
                },
            ],
        },
    },
    {
        "id": "bp_pool_batch_multi_segment",
        "name": "数据池用完即消 + 多段输入框批量录入",
        "category": "数据池批量",
        "difficulty": "核心实用",
        "mode": "steps",
        "icon": "database",
        "summary": "从「用完即消」JSON 数据池循环取数，精准点击复合多段输入框的每一分段写入数据（关闭 Ctrl+A 误清），池空自动优雅结束，并可在手机端随时远程补料。",
        "capabilities": ["消费型数据池", "多段坐标反写", "JSON 字段映射", "循环自动收尾"],
        "highlights": [
            "导入时自动创建配套 JSON 样本池「案例_批量工单录入队列」（含客户/区号/号码/单号）",
            "多段输入框最佳实践：开启 click_first 精确落点 + 关闭 clear_before 防止跨段误清",
            "pool_pop 设置 on_empty=skip_remaining，全部消费完自动安全停机不报错",
        ],
        "usage_tips": [
            "导入后可在「审批与数据池」查看自动生成的样本池，并可在手机端随时粘贴新行",
            "将步骤中「激活窗口」标题及三个输入框坐标用十字准星取点替换为你的业务软件",
            "建议先开启「断点调试」跑第一条数据核对落点，再放开全量自动消费",
        ],
        "companion_pool": {
            "name": "案例_批量工单录入队列",
            "description": "标准案例配套数据池：JSON 多字段结构，支持用完即消与手机端实时补充",
            "mode": "consume_once",
            "items": [
                {"customer": "星辰科技有限公司", "phone_prefix": "138", "phone_body": "00138001", "order_no": "ORD-2026-001"},
                {"customer": "极光智造工坊", "phone_prefix": "139", "phone_body": "00139002", "order_no": "ORD-2026-002"},
                {"customer": "云帆数字贸易", "phone_prefix": "186", "phone_body": "00186003", "order_no": "ORD-2026-003"},
            ],
        },
        "workflow": {
            "name": "案例02 · 数据池多段输入框批量录入",
            "description": "标准范例：循环消费 JSON 数据池 + 多段输入框精准定点反写 + 拟真节奏控制",
            "category": "标准案例",
            "tags": ["标准案例", "数据池", "多段输入"],
            "mode": "steps",
            "variables": {},
            "settings": {
                "human_like": True,
                "mouse_speed": 1.15,
                "default_delay_ms": 150,
                "screenshot_on_error": True,
                "show_hud": True,
                "failsafe_corner": True,
                "timeout_sec": 600,
                "browser_mode": "cdp",
                "cdp_url": "http://127.0.0.1:9222",
                "browser_channel": "chrome",
                "headless": False,
            },
            "steps": [
                {
                    "id": "bp2_s1",
                    "name": "置顶目标录入软件窗口",
                    "type": "window_activate",
                    "comment": "请修改为你的目标客户端窗口标题正则（如 ERP|工单|Chrome）",
                    "params": {
                        "title_pattern": "记事本|Notepad",
                        "process_pattern": "",
                        "timeout_sec": 5,
                        "maximize": False,
                    },
                },
                {
                    "id": "bp2_s2",
                    "name": "循环消费数据池直至清空",
                    "type": "loop",
                    "comment": "上限设为 100，池空后由 pool_pop 自动优雅结束循环",
                    "params": {
                        "loop_mode": "times",
                        "times": 100,
                        "expression": "",
                        "items": "",
                        "item_var": "item",
                        "max_iterations": 100,
                    },
                    "children": [
                        {
                            "id": "bp2_c1",
                            "name": "📦 取出下一条客户工单数据",
                            "type": "pool_pop",
                            "comment": "consume_once 模式取出后立即标记已消费，避免重复录入",
                            "params": {
                                "pool_name": "案例_批量工单录入队列",
                                "save_to": "row",
                                "on_empty": "skip_remaining",
                            },
                        },
                        {
                            "id": "bp2_c2",
                            "name": "输入客户名称（Unicode 防乱码）",
                            "type": "text_input",
                            "comment": "用右侧「取输入框坐标」定位客户框；中文输入绝不受输入法干扰",
                            "params": {
                                "text": "{{row.customer}}",
                                "mode": "human_unicode",
                                "click_first": True,
                                "x": 420,
                                "y": 260,
                                "clear_before": True,
                                "press_enter": False,
                                "char_delay_ms": 20,
                                "restore_clipboard": True,
                            },
                        },
                        {
                            "id": "bp2_c3",
                            "name": "写入多段输入框 · 第 1 段（号段前3位）",
                            "type": "text_input",
                            "comment": "复合输入框务必开启 click_first 定点并关闭 clear_before 避免误清其他段",
                            "params": {
                                "text": "{{row.phone_prefix}}",
                                "mode": "unicode",
                                "click_first": True,
                                "x": 420,
                                "y": 320,
                                "clear_before": False,
                                "press_enter": False,
                                "char_delay_ms": 15,
                                "restore_clipboard": True,
                            },
                        },
                        {
                            "id": "bp2_c4",
                            "name": "写入多段输入框 · 第 2 段（号段后8位）",
                            "type": "text_input",
                            "comment": "精准点击第二段独立坐标，彻底解决焦点回跳第一段的问题",
                            "params": {
                                "text": "{{row.phone_body}}",
                                "mode": "unicode",
                                "click_first": True,
                                "x": 540,
                                "y": 320,
                                "clear_before": False,
                                "press_enter": False,
                                "char_delay_ms": 15,
                                "restore_clipboard": True,
                            },
                        },
                        {
                            "id": "bp2_c5",
                            "name": "回车提交本条工单",
                            "type": "key_press",
                            "comment": "也可替换为点击「提交」按钮或 UIA 控件",
                            "params": {"key": "enter", "count": 1, "hold_ms": 0},
                        },
                        {
                            "id": "bp2_c6",
                            "name": "拟真随机节流停顿",
                            "type": "wait",
                            "comment": "随机 600~1200ms 停顿，降低高频提交触发风控概率",
                            "params": {"ms": 800, "min_ms": 600, "max_ms": 1200},
                        },
                        {
                            "id": "bp2_c7",
                            "name": "记录单条录入回执",
                            "type": "log_message",
                            "params": {
                                "message": "已完成工单 {{row.order_no}} · 客户 {{row.customer}}",
                                "level": "success",
                            },
                        },
                    ],
                },
            ],
        },
    },
    {
        "id": "bp_vision_ocr_patrol_alert",
        "name": "桌面视觉巡检 + RapidOCR 识字 + 异常手机决策",
        "category": "视觉与巡检",
        "difficulty": "进阶实用",
        "mode": "steps",
        "icon": "eye",
        "summary": "定时激活监控/ERP/客户端窗口，通过离线 RapidOCR 读取全窗口文字并用 IF 分支判断异常；发现异常立即截屏推手机端多选处置，正常则自动点击刷新。",
        "capabilities": ["RapidOCR 离线识字", "IF 条件分支", "手机多选决策", "Webhook 告警"],
        "highlights": [
            "100% 本地离线 RapidOCR 识别中英文界面，无需依赖控件树也能读懂老旧/自绘软件",
            "条件分支 (THEN / ELSE) 实现「异常上报人工处置 / 正常自动续巡」双通路",
            "配合「定时触发」设置每 15 分钟巡检一次，防重入锁避免任务堆叠",
        ],
        "usage_tips": [
            "在「视觉与拾取 → RapidOCR 实验室」可先预览目标窗口文字识别效果",
            "修改 IF 表达式中的关键字（如 异常 / 断开 / 失败）以适配你的监控画面",
            "在「定时触发」页绑定此流程即可 7×24 小时无人值守巡检",
        ],
        "companion_pool": None,
        "workflow": {
            "name": "案例03 · 桌面视觉巡检与手机异常决策",
            "description": "标准范例：RapidOCR 窗口巡检 + 条件分支 + 手机多选审批 + Webhook 通知",
            "category": "标准案例",
            "tags": ["标准案例", "OCR", "无人巡检"],
            "mode": "steps",
            "variables": {
                "alert_webhook": "https://open.feishu.cn/open-apis/bot/v2/hook/your-token",
            },
            "settings": {
                "human_like": True,
                "mouse_speed": 1.0,
                "default_delay_ms": 200,
                "screenshot_on_error": True,
                "show_hud": False,
                "failsafe_corner": True,
                "timeout_sec": 300,
                "browser_mode": "cdp",
                "cdp_url": "http://127.0.0.1:9222",
                "browser_channel": "chrome",
                "headless": False,
            },
            "steps": [
                {
                    "id": "bp3_s1",
                    "name": "激活待巡检桌面窗口",
                    "type": "window_activate",
                    "comment": "留空则直接巡检当前主屏幕",
                    "params": {
                        "title_pattern": "",
                        "process_pattern": "",
                        "timeout_sec": 5,
                        "maximize": False,
                    },
                },
                {
                    "id": "bp3_s2",
                    "name": "RapidOCR 提取画面全部文字",
                    "type": "ocr_read",
                    "comment": "离线识别中英文文字并写入 {{screen_text}}",
                    "params": {"window_title": "", "save_to": "screen_text"},
                },
                {
                    "id": "bp3_s3",
                    "name": "判断是否出现异常/告警关键字",
                    "type": "condition_if",
                    "comment": "可自由修改为任意 Python 布尔表达式",
                    "params": {
                        "expression": "any(k in str(vars.get('screen_text', '')) for k in ['异常', '失败', '断开', 'Error', 'Timeout'])"
                    },
                    "children": [
                        {
                            "id": "bp3_t1",
                            "name": "截取异常现场留档",
                            "type": "screenshot",
                            "params": {"window_title": "", "filename": "", "save_to": "alert_shot"},
                        },
                        {
                            "id": "bp3_t2",
                            "name": "📱 推送异常截图至手机端选择处置方案",
                            "type": "human_approval",
                            "comment": "使用 choice 多选模式，在手机上一键决定后续动作",
                            "params": {
                                "title": "⚠ 巡检发现界面异常，请指示处置",
                                "prompt": "OCR 检测到异常关键字，请查看现场截图并选择处理方式",
                                "approval_type": "choice",
                                "capture_mode": "full_screen",
                                "options": ["重新尝试刷新", "人工已接管", "忽略本次"],
                                "save_to": "patrol_decision",
                                "timeout_sec": 300,
                                "on_reject": "skip_remaining",
                            },
                        },
                        {
                            "id": "bp3_t3",
                            "name": "记录手机人工决策结果",
                            "type": "log_message",
                            "params": {
                                "message": "异常已由手机端决策处理：{{patrol_decision}}（截图：{{alert_shot}}）",
                                "level": "warn",
                            },
                        },
                    ],
                    "else_children": [
                        {
                            "id": "bp3_e1",
                            "name": "状态正常 · 记录巡检健康日志",
                            "type": "log_message",
                            "params": {"message": "界面巡检正常，未检测到异常关键字", "level": "success"},
                        }
                    ],
                },
            ],
        },
    },
    {
        "id": "bp_desktop_uia_sync",
        "name": "跨应用桌面 UIA 精准操控（防窗口位移）",
        "category": "桌面 UIA",
        "difficulty": "开箱即跑",
        "mode": "steps",
        "icon": "monitor",
        "summary": "零外部依赖、可直接本机实跑的标准桌面示例：启动 Windows 记事本，等待窗口出现，通过 UIA 控件定位与防乱码 Unicode 引擎自动撰写日报模板并保存。",
        "capabilities": ["程序启动", "窗口等待", "UIA 控件树", "防乱码中文输入"],
        "highlights": [
            "开箱即可点击「运行」在本机记事本直观体验全套桌面引擎能力",
            "演示 app_launch → window_wait → set_var 表达式 → text_input 中文输入标准链路",
            "支持在「视觉与拾取 → UIA 控件树」探测任意桌面软件的 Name / AutomationId",
        ],
        "usage_tips": [
            "直接点击「运行」即可在你的 Windows 桌面上看到记事本自动打开并流利输入中文报告",
            "学会此链路后，可将 Notepad 替换为企业微信、ERP、SAP、财税客户端等原生桌面软件",
        ],
        "companion_pool": None,
        "workflow": {
            "name": "案例04 · 桌面软件自动撰写日报（开箱可跑）",
            "description": "标准范例：启动记事本 + 窗口等待 + Python 表达式生成时间戳 + Unicode 中文拟真写入",
            "category": "标准案例",
            "tags": ["标准案例", "桌面UIA", "开箱即跑"],
            "mode": "steps",
            "variables": {
                "author": "Runfold",
                "department": "运营自动化组",
            },
            "settings": {
                "human_like": True,
                "mouse_speed": 1.2,
                "default_delay_ms": 150,
                "screenshot_on_error": True,
                "show_hud": True,
                "failsafe_corner": True,
                "timeout_sec": 120,
                "browser_mode": "cdp",
                "cdp_url": "http://127.0.0.1:9222",
                "browser_channel": "chrome",
                "headless": False,
            },
            "steps": [
                {
                    "id": "bp4_s1",
                    "name": "生成当日时间戳变量",
                    "type": "set_var",
                    "comment": "勾选 Python 表达式即可动态计算日期、拼接字符串或处理数据",
                    "params": {
                        "key": "today_str",
                        "value": "__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')",
                        "is_expression": True,
                    },
                },
                {
                    "id": "bp4_s2",
                    "name": "启动 Windows 记事本",
                    "type": "app_launch",
                    "comment": "支持任意 exe 绝对路径或系统命令",
                    "params": {"target": "notepad.exe", "args": "", "wait_ms": 900},
                },
                {
                    "id": "bp4_s3",
                    "name": "等待记事本窗口就绪并置顶",
                    "type": "window_activate",
                    "comment": "同时兼容中英文系统标题",
                    "params": {
                        "title_pattern": "记事本|Notepad",
                        "process_pattern": "Notepad",
                        "timeout_sec": 8,
                        "maximize": False,
                    },
                },
                {
                    "id": "bp4_s4",
                    "name": "防输入法乱码写入中文日报内容",
                    "type": "text_input",
                    "comment": "使用 Win32 KEYEVENTF_UNICODE 引擎，无论当前中英文输入法都 100% 精准",
                    "params": {
                        "text": "【Runfold 数字员工自动日报】\n生成时间：{{today_str}}\n执行角色：{{author}} ({{department}})\n\n1. 今日自动巡检与数据核对全部完成。\n2. 零输入法乱码测试通过，支持随时扩展至 ERP / CRM / 办公软件。\n",
                        "mode": "human_unicode",
                        "click_first": False,
                        "x": 0,
                        "y": 0,
                        "clear_before": False,
                        "press_enter": False,
                        "char_delay_ms": 18,
                        "restore_clipboard": True,
                    },
                },
                {
                    "id": "bp4_s5",
                    "name": "输出完成日志",
                    "type": "log_message",
                    "params": {"message": "记事本自动化演示执行完毕 ({{today_str}})", "level": "success"},
                },
            ],
        },
    },
    {
        "id": "bp_python_sdk_collector",
        "name": "Python 动态脚本：网页采集 → 数据池回灌 → 手机审批",
        "category": "Python 脚本",
        "difficulty": "开发者推荐",
        "mode": "script",
        "icon": "code",
        "summary": "纯 Python 动态脚本数字员工范本：完整展示 ctx.web 网页数据抽取、数据清洗去重、ctx.pool.push 批量入池供下游消费、以及 ctx.approval.request 手机端确认闭环。",
        "capabilities": ["全功能 ctx SDK", "JS 注入抽取", "动态写数据池", "代码内手机审批"],
        "highlights": [
            "IDE 级 Monaco 编辑器自带 ctx.* 智能补全与 SDK 速查面板",
            "一条脚本打通「采集 → 清洗 → 写入数据池 → 推送手机审阅」全流程",
            "任意可视化步骤流也可点击顶部「转代码」无损升级为同类 Python 脚本",
        ],
        "usage_tips": [
            "在流程工坊中可直接编辑代码，支持取点、框选找图、网页拾取一键插入代码片段",
            "如需跳过手机确认环节直接测试采集逻辑，将 NEED_MOBILE_CONFIRM 改为 False 即可",
        ],
        "companion_pool": {
            "name": "案例_脚本采集结果池",
            "description": "由 Python 脚本自动采集并写入的结果队列，可供其他录入流程消费",
            "mode": "consume_once",
            "items": [],
        },
        "workflow": {
            "name": "案例05 · Python SDK 网页采集与回灌",
            "description": "标准范例：使用 ctx.web + ctx.pool + ctx.approval 编写高可扩展数字员工脚本",
            "category": "标准案例",
            "tags": ["标准案例", "Python脚本", "数据回灌"],
            "mode": "script",
            "variables": {
                "target_url": "https://example.com",
                "output_pool": "案例_脚本采集结果池",
            },
            "settings": {
                "human_like": True,
                "mouse_speed": 1.0,
                "default_delay_ms": 100,
                "screenshot_on_error": True,
                "show_hud": True,
                "failsafe_corner": True,
                "timeout_sec": 300,
                "browser_mode": "persistent",
                "cdp_url": "http://127.0.0.1:9222",
                "browser_channel": "chrome",
                "headless": True,
            },
            "steps": [],
            "script_code": '''# Runfold Studio 标准动态 Python 数字员工脚本
# 可用核心 SDK: ctx.web / ctx.pool / ctx.approval / ctx.mouse / ctx.input / ctx.ocr / ctx.ai / ctx.http

import datetime

TARGET_URL = ctx.vars.get("target_url", "https://example.com")
OUTPUT_POOL = ctx.vars.get("output_pool", "案例_脚本采集结果池")
NEED_MOBILE_CONFIRM = False  # 设为 True 可体验采集后推送手机端确认再入池

ctx.log(f"🚀 启动数字员工采集任务：{TARGET_URL}")

# 1. 连接浏览器（headless 独立模式可直接运行，也可改为 mode='cdp' 接管已登录 Chrome）
ctx.web.connect(mode="persistent", channel="chrome", headless=True, profile_name="collector_demo")
ctx.web.goto(TARGET_URL, wait_until="domcontentloaded")

# 2. 在真实页面上下文执行 JS 一次性结构化抽取信息
page_info = ctx.web.eval_js("""
() => ({
    title: document.title,
    url: location.href,
    headings: Array.from(document.querySelectorAll('h1, h2')).map(e => e.innerText.trim()).filter(Boolean).slice(0, 5),
    links_count: document.querySelectorAll('a').length
})
""")
ctx.log(f"📄 采集结果：{page_info}")

# 3. 构造标准结构化记录
record = {
    "title": page_info.get("title", ""),
    "url": page_info.get("url", TARGET_URL),
    "links_count": page_info.get("links_count", 0),
    "captured_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
}
ctx.vars["collected_record"] = record

# 4. 可选：推送到移动工作台人工复核后再写入数据池
approved = True
if NEED_MOBILE_CONFIRM:
    ctx.log("📱 挂起等待手机客户端复核确认...")
    res = ctx.approval.request(
        title="确认将采集数据写入消费池？",
        prompt=f"标题：{record['title']}（链接数 {record['links_count']}）",
        approval_type="confirm",
        capture_mode="none",
        timeout_sec=180,
    )
    approved = bool(res.get("approved"))

# 5. 回灌写入下游数据池，供其他录入/发布流程自动消费
if approved:
    ctx.pool.push(OUTPUT_POOL, record)
    left = ctx.pool.remaining(OUTPUT_POOL)
    ctx.log(f"✅ 已成功写入数据池「{OUTPUT_POOL}」，当前池内可用 {left} 条", level="success")
else:
    ctx.log("⚠ 手机端已拒绝本次入池", level="warn")
''',
        },
    },
    {
        "id": "bp_ai_vision_orchestrator",
        "name": "AI 视觉定位 + 大模型结构化提取闭环",
        "category": "AI 智能体",
        "difficulty": "高阶扩展",
        "mode": "steps",
        "icon": "sparkles",
        "summary": "结合 RapidOCR 与多模态大模型：读取复杂非标界面文字，让 AI 按严格 JSON 结构抽取关键字段并回灌数据池，同时支持 AI 视觉自动识别动态按钮坐标并点击。",
        "capabilities": ["AI 结构化 JSON", "AI 视觉识图点击", "RapidOCR 辅助", "数据池自动归档"],
        "highlights": [
            "OpenAI / DeepSeek / Gemini / 本地 Ollama 全协议兼容，一套流程随心切换底座模型",
            "ai_ask 开启 expect_json=true，直接产出可供后续步骤点号引用的字典对象",
            "ai_vision 在传统坐标和模板失效的动态页面上提供兜底视觉点击能力",
        ],
        "usage_tips": [
            "先在「数字员工配置 → AI 大模型接口」填入 API Key 并点击「测试连通性」",
            "根据你的场景调整 AI Prompt 与需要抽取的字段名（如客户名、金额、单号）",
        ],
        "companion_pool": {
            "name": "案例_AI结构化提取库",
            "description": "存放 AI 大模型从屏幕非标文本中自动提取的 JSON 结构化记录",
            "mode": "consume_once",
            "items": [],
        },
        "workflow": {
            "name": "案例06 · AI 视觉定位与结构化提取",
            "description": "标准范例：OCR 读屏 + 大模型 JSON 结构化解析 + 写入数据池 + AI 视觉兜底定位",
            "category": "标准案例",
            "tags": ["标准案例", "AI决策", "视觉识图"],
            "mode": "steps",
            "variables": {},
            "settings": {
                "human_like": True,
                "mouse_speed": 1.0,
                "default_delay_ms": 200,
                "screenshot_on_error": True,
                "show_hud": True,
                "failsafe_corner": True,
                "timeout_sec": 300,
                "browser_mode": "cdp",
                "cdp_url": "http://127.0.0.1:9222",
                "browser_channel": "chrome",
                "headless": False,
            },
            "steps": [
                {
                    "id": "bp6_s1",
                    "name": "OCR 提取当前屏幕非标业务文本",
                    "type": "ocr_read",
                    "comment": "先离线提取画面全部文字，减少多模态 Token 消耗并提升精准度",
                    "params": {"window_title": "", "save_to": "raw_screen_text"},
                },
                {
                    "id": "bp6_s2",
                    "name": "AI 大模型抽取结构化 JSON 摘要",
                    "type": "ai_ask",
                    "comment": "开启 expect_json 后，返回值自动解析为 dict 存入 {{ai_summary}}",
                    "params": {
                        "prompt": "请从以下屏幕 OCR 文本中提取核心主题、关键数字与待办事项，返回 JSON：{\"topic\": \"...\", \"key_values\": [], \"action_needed\": false}\n\n原始文本：\n{{raw_screen_text}}",
                        "system": "你是严谨的桌面信息结构化抽取助手，只返回合法 JSON。",
                        "model": "",
                        "expect_json": True,
                        "save_to": "ai_summary",
                    },
                },
                {
                    "id": "bp6_s3",
                    "name": "将结构化结果写入下游数据池",
                    "type": "pool_push",
                    "comment": "将 AI 产出的结果沉淀到数据池，供其他流程或手机端审阅",
                    "params": {
                        "pool_name": "案例_AI结构化提取库",
                        "value": "{{ai_summary}}",
                    },
                },
                {
                    "id": "bp6_s4",
                    "name": "AI 视觉识图定位关键按钮（默认禁用，按需启用）",
                    "type": "ai_vision",
                    "enabled": False,
                    "comment": "启用后将截屏交给多模态视觉模型查找按钮坐标并自动拟真点击",
                    "params": {
                        "prompt": "请定位当前界面上的「确定」或「提交」按钮中心位置",
                        "window_title": "",
                        "model": "",
                        "auto_click": True,
                        "save_to": "ai_btn_pos",
                    },
                },
                {
                    "id": "bp6_s5",
                    "name": "输出 AI 解析与归档日志",
                    "type": "log_message",
                    "params": {"message": "AI 已提取并入池：{{ai_summary}}", "level": "success"},
                },
            ],
        },
    },
    {
        "id": "bp_vm_list_collection",
        "name": "桌面列表 · 虚拟机随机入口与条件采集",
        "category": "桌面自动化",
        "difficulty": "进阶",
        "mode": "steps",
        "icon": "monitor",
        "summary": "检索并打开应用，逐项等待虚拟机就绪。随机选一个入口，读取结果，符合条件时保存到数据池。",
        "capabilities": ["文件检索", "桌面列表", "随机入口", "条件入池"],
        "highlights": ["按界面文字判断虚拟机是否就绪", "记录来源、入口和识别结果", "等待超时停止，避免误点"],
        "usage_tips": [
            "填写可信目录和应用文件名，替换管理应用窗口标题并拾取列表。在流程设置的默认变量中填写 vm_window。初次只处理一项。",
            "替换就绪文字、入口和返回按钮，框选虚拟机内的识别区域。请保持虚拟机可见且未锁屏。",
            "根据真实结果修改判断规则。先单项验证返回列表的操作，再增加处理上限。",
        ],
        "companion_pool": {"name": "虚拟机采集结果", "description": "符合条件的列表项及入口和结果文本", "items": []},
        "workflow": {
            "name": "案例07 · 虚拟机入口与条件采集",
            "variables": {"vm_window": "虚拟机窗口"},
            "description": "按实际应用修改检索目录、窗口、列表、就绪文字和入口，验证后再批量运行。",
            "tags": ["标准案例", "桌面自动化", "条件采集"],
            "steps": [
                {"id": "bp7_find", "type": "file_search", "name": "检索并打开管理应用",
                 "params": {"directory": "", "pattern": "", "recursive": True, "mode": "unique",
                            "open_result": True, "timeout_sec": 30, "save_to": "file_path"}},
                {"id": "bp7_app", "type": "window_activate", "name": "等待管理应用并置顶",
                 "params": {"title_pattern": "管理应用窗口", "timeout_sec": 30}},
                {
                    "id": "bp7_list", "type": "loop_list", "name": "逐项打开虚拟机",
                    "comment": "请拾取目标列表，在处理规则中设置虚拟机加载后出现的文字及区域。",
                    "params": {"source_mode": "uia_items", "item_var": "source_row", "click_before_children": True,
                               "initial_wait_sec": 10, "after_click_mode": "smart", "ready_text": "选择入口",
                               "ready_window_title": "{{vm_window}}", "ready_exact": True,
                               "max_wait_ms": 120000, "max_items": 1, "dedupe": True, "auto_scroll": True, "on_item_error": "fail"},
                    "children": [
                        {"id": "bp7_choice", "type": "random_choice", "name": "选择业务入口",
                         "params": {"avoid_repeat": True, "save_to": "entry"},
                         "children": [
                             {"id": "bp7_a", "type": "ocr_click", "name": "入口一",
                              "params": {"query": "入口一", "window_title": "{{vm_window}}", "exact": True, "timeout_sec": 10}},
                             {"id": "bp7_b", "type": "ocr_click", "name": "入口二",
                              "params": {"query": "入口二", "window_title": "{{vm_window}}", "exact": True, "timeout_sec": 10}},
                         ]},
                        {"id": "bp7_wait", "type": "wait", "name": "等待结果页就绪",
                         "params": {"smart_wait": True, "ready_text": "处理完成", "ready_window_title": "{{vm_window}}",
                                    "ready_exact": True, "max_wait_ms": 60000}},
                        {"id": "bp7_read", "type": "ocr_read", "name": "识别本轮结果",
                         "comment": "建议框选结果区域，避免读入其他窗口或浮窗文字。",
                         "params": {"window_title": "{{vm_window}}", "save_to": "result_text", "clean_mode": "trim"}},
                        {"id": "bp7_if", "type": "condition_if", "name": "检查结果状态",
                         "params": {"cond_type": "var_check", "var_name": "result_text", "op": "regex", "target": r"状态\s*[:：]\s*合格"},
                         "children": [
                             {"id": "bp7_push", "type": "pool_push", "name": "保存符合条件的记录",
                              "params": {"pool_name": "虚拟机采集结果",
                                         "value": '{"来源":"{{source_row}}","入口":"{{entry.name}}","结果":"{{result_text}}"}'}},
                         ]},
                        {"id": "bp7_back", "type": "ocr_click", "name": "回到管理应用",
                         "comment": "替换为实际退出详情、返回列表的步骤。",
                         "params": {"query": "返回列表", "window_title": "{{vm_window}}", "exact": True, "timeout_sec": 10}},
                    ],
                },
            ],
        },
    },
]


def _install_one(bp: dict[str, Any]) -> dict[str, Any]:
    pool_created = False
    pool_name = ""
    cp = bp.get("companion_pool")
    if cp:
        pool_name = cp["name"]
        existing_pool = db.get_pool(pool_name, include_items=False)
        if not existing_pool:
            db.create_pool(
                DataPoolCreate(
                    name=pool_name,
                    description=cp.get("description", ""),
                    mode=cp.get("mode", "consume_once"),
                    initial_items=cp.get("items") or [],
                )
            )
            pool_created = True

    wf_spec = bp["workflow"]
    wf_create = WorkflowCreate(
        name=wf_spec["name"],
        description=wf_spec.get("description", ""),
        category=wf_spec.get("category", "标准案例"),
        tags=wf_spec.get("tags", []),
        mode=wf_spec.get("mode", "steps"),
        steps=[WorkflowStep(**s) for s in (wf_spec.get("steps") or [])],
        script_code=wf_spec.get("script_code", ""),
        variables=wf_spec.get("variables") or {},
        settings=WorkflowSettings(**(wf_spec.get("settings") or {})),
    )
    created = db.create_workflow(wf_create)
    return {
        "workflow": created.model_dump(),
        "pool_created": pool_created,
        "pool_name": pool_name,
    }


@router.get("")
def list_blueprints():
    return STANDARD_BLUEPRINTS


@router.post("/install-all")
def install_all_blueprints():
    existing_names = {w.name for w in db.list_workflows()}
    installed = []
    skipped = []
    for bp in STANDARD_BLUEPRINTS:
        if bp["workflow"]["name"] in existing_names:
            skipped.append(bp["workflow"]["name"])
            continue
        installed.append(_install_one(bp))
    return {"installed": installed, "skipped": skipped, "count": len(installed)}


@router.post("/{blueprint_id}/install")
def install_blueprint(blueprint_id: str):
    bp = next((b for b in STANDARD_BLUEPRINTS if b["id"] == blueprint_id), None)
    if not bp:
        raise HTTPException(status_code=404, detail="标准案例不存在")
    return _install_one(bp)
