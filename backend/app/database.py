from __future__ import annotations
import json
import random
import sqlite3
import threading
import secrets
from datetime import datetime
from typing import Any, Optional
from cryptography.fernet import Fernet

from app.config import DB_PATH, SECRET_KEY_PATH
from app.models import (
    Workflow, WorkflowCreate, WorkflowUpdate, WorkflowSettings, WorkflowStep,
    WorkflowInput, WorkflowOutput, ParamPreset, ParamPresetCreate, ParamPresetUpdate,
    Schedule, ScheduleCreate, ScheduleUpdate, GlobalConfig,
    DataPoolCreate, DataPoolUpdate, DataFieldCreate, DataFieldUpdate,
    DataViewCreate, DataViewUpdate, new_id
)
from app.core.data_tables import (
    PoolRowDict,
    build_starter_templates,
    create_field as dt_create_field,
    create_view as dt_create_view,
    delete_field as dt_delete_field,
    delete_view as dt_delete_view,
    ensure_table_schema,
    infer_fields_from_dicts,
    list_fields as dt_list_fields,
    list_views as dt_list_views,
    match_row_filters,
    resolve_pool_rows,
    sort_resolved_rows,
    sync_item_links,
    update_field as dt_update_field,
    update_view as dt_update_view,
    _field_by_identifier,
    _item_display_label,
    _normalize_link_ids,
)


def utc_now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class VaultCipher:
    def __init__(self) -> None:
        if SECRET_KEY_PATH.exists():
            key = SECRET_KEY_PATH.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            SECRET_KEY_PATH.write_bytes(key)
        self._fernet = Fernet(key)

    def encrypt(self, text: str) -> str:
        return self._fernet.encrypt(text.encode("utf-8")).decode("utf-8")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("utf-8")).decode("utf-8")
        except Exception:
            return ""


NETWORK_SECRETS = ("cloudflare_tunnel_token", "cloud_relay_secret")


class Database:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cipher = VaultCipher()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    category TEXT DEFAULT '自定义',
                    tags_json TEXT DEFAULT '[]',
                    mode TEXT DEFAULT 'steps',
                    steps_json TEXT DEFAULT '[]',
                    script_code TEXT DEFAULT '',
                    variables_json TEXT DEFAULT '{}',
                    settings_json TEXT DEFAULT '{}',
                    webhook_token TEXT NOT NULL,
                    hotkey TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_run_at TEXT,
                    last_run_status TEXT
                );

                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    enabled INTEGER DEFAULT 1,
                    trigger_type TEXT NOT NULL,
                    cron_expr TEXT,
                    interval_seconds INTEGER,
                    run_at TEXT,
                    variables_json TEXT DEFAULT '{}',
                    prevent_overlap INTEGER DEFAULT 1,
                    max_retries INTEGER DEFAULT 0,
                    last_run_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    workflow_name TEXT NOT NULL,
                    trigger_type TEXT DEFAULT 'manual',
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    duration_ms INTEGER DEFAULT 0,
                    current_step TEXT DEFAULT '',
                    total_steps INTEGER DEFAULT 0,
                    completed_steps INTEGER DEFAULT 0,
                    error_message TEXT,
                    screenshot_path TEXT,
                    variables_json TEXT DEFAULT '{}',
                    result_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS run_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    level TEXT NOT NULL,
                    step_id TEXT,
                    step_name TEXT,
                    message TEXT NOT NULL,
                    extra_json TEXT DEFAULT '{}',
                    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS variables (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    is_secret INTEGER DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS templates (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    source_window TEXT DEFAULT '',
                    tags_json TEXT DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS global_config (
                    key TEXT PRIMARY KEY,
                    value_text TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    workflow_id TEXT NOT NULL,
                    workflow_name TEXT NOT NULL,
                    step_id TEXT DEFAULT '',
                    step_name TEXT DEFAULT '',
                    title TEXT NOT NULL,
                    prompt TEXT DEFAULT '',
                    approval_type TEXT DEFAULT 'text_input',
                    options_json TEXT DEFAULT '[]',
                    screenshot_filename TEXT,
                    image_meta_json TEXT DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending',
                    response_text TEXT DEFAULT '',
                    response_data_json TEXT DEFAULT '{}',
                    timeout_sec INTEGER DEFAULT 300,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS data_pools (
                    id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    description TEXT DEFAULT '',
                    mode TEXT NOT NULL DEFAULT 'consume_once',
                    cycle_cursor INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS data_pool_items (
                    id TEXT PRIMARY KEY,
                    pool_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    value_json TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'available',
                    consumed_at TEXT,
                    consumed_by_run_id TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (pool_id) REFERENCES data_pools(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_pool_items_status_seq
                    ON data_pool_items(pool_id, status, seq);

                CREATE TABLE IF NOT EXISTS param_presets (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    target_workflow_id TEXT DEFAULT '',
                    values_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._ensure_columns(
                conn,
                "workflows",
                {
                    "inputs_json": "TEXT DEFAULT '[]'",
                    "outputs_json": "TEXT DEFAULT '[]'",
                },
            )
            self._seed_defaults_if_empty(conn)
            self._seed_default_pool_if_empty(conn)
            ensure_table_schema(conn, self._ensure_columns, utc_now_iso())
            # Upgrade existing settings in place, retaining unrelated and unknown fields.
            row = conn.execute("SELECT value_text FROM global_config WHERE key = 'settings'").fetchone()
            if row:
                data = json.loads(row["value_text"])
                if any(data.get(name) for name in NETWORK_SECRETS):
                    self._encrypt_network_secrets(data)
                    conn.execute("UPDATE global_config SET value_text = ? WHERE key = 'settings'",
                                 (json.dumps(data, ensure_ascii=False),))

    @staticmethod
    def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
        """Lightweight forward migration: add missing columns to an existing table."""
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, ddl in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")

    def _seed_default_pool_if_empty(self, conn: sqlite3.Connection) -> None:
        c = conn.execute("SELECT COUNT(*) FROM data_pools").fetchone()[0]
        if c > 0:
            return
        now = utc_now_iso()
        pid = new_id("pool")
        conn.execute(
            "INSERT INTO data_pools (id, name, description, mode, cycle_cursor, created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
            (pid, "示例_待处理任务队列", "演示用完即消（consume_once）配置池：每次取一条填入输入框，用完自动标记已消费，可在手机客户端随时补充。", "consume_once", now, now),
        )
        samples = [
            {"account": "demo_user_01", "note": "第一批待录入数据"},
            {"account": "demo_user_02", "note": "第二批待录入数据"},
            {"account": "demo_user_03", "note": "第三批待录入数据"},
        ]
        for idx, item in enumerate(samples, 1):
            conn.execute(
                """
                INSERT INTO data_pool_items (id, pool_id, seq, value_json, raw_text, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'available', ?)
                """,
                (new_id("itm"), pid, idx, json.dumps(item, ensure_ascii=False), json.dumps(item, ensure_ascii=False), now),
            )

    def _seed_defaults_if_empty(self, conn: sqlite3.Connection) -> None:
        count = conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
        if count > 0:
            return
        now = utc_now_iso()
        starters = [
            WorkflowCreate(
                name="示例 1：桌面记事本智能输入演示",
                description="打开 Windows 记事本，激活窗口，用防输入法乱码的 Unicode 引擎自动输入中文与日期变量，演示桌面真实操控。",
                category="桌面办公",
                tags=["入门", "桌面操控", "智能输入"],
                mode="steps",
                variables={"user_name": "数字员工一号", "greeting": "你好！这是由 Runfold 自动输入的中文内容，完全不受输入法中英文切换影响。"},
                steps=[
                    WorkflowStep(
                        id=new_id("step"),
                        name="启动 Windows 记事本",
                        type="app_launch",
                        params={"target": "notepad.exe", "args": "", "wait_ms": 800},
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="等待记事本窗口出现并激活",
                        type="window_activate",
                        params={"title_pattern": "记事本|Notepad", "timeout_sec": 8, "maximize": False},
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="用 Python 动态计算当前时间",
                        type="python_script",
                        params={
                            "code": (
                                "from datetime import datetime\n"
                                "ctx.vars['now_str'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')\n"
                                "ctx.log(f\"已生成时间戳: {ctx.vars['now_str']}\")\n"
                            )
                        },
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="拟真防乱码输入内容",
                        type="text_input",
                        params={
                            "text": "【{{user_name}} 汇报 - {{now_str}}】\n{{greeting}}\n",
                            "mode": "human_unicode",
                            "clear_before": False,
                            "press_enter": True,
                            "char_delay_ms": 22,
                        },
                    ),
                ],
            ),
            WorkflowCreate(
                name="示例 2：网页自动搜索与数据提取",
                description="使用持久化浏览器或接管当前 Chrome 打开必应搜索，脚本化精准控制搜索输入框，等待结果加载并提取前 5 条标题。",
                category="网页自动化",
                tags=["网页", "Playwright", "数据提取"],
                mode="steps",
                variables={"keyword": "RPA 数字员工 自动化"},
                settings=WorkflowSettings(browser_mode="persistent"),
                steps=[
                    WorkflowStep(
                        id=new_id("step"),
                        name="连接/启动浏览器",
                        type="web_connect",
                        params={"mode": "persistent", "channel": "chrome", "cdp_url": "http://127.0.0.1:9222", "headless": False},
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="打开必应搜索",
                        type="web_goto",
                        params={"url": "https://cn.bing.com", "wait_until": "domcontentloaded"},
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="脚本化填入搜索框并回车",
                        type="web_input",
                        params={
                            "selector": "#sb_form_q",
                            "text": "{{keyword}}",
                            "input_mode": "type",
                            "clear_before": True,
                            "press_enter": True,
                            "delay_ms": 45,
                        },
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="等待搜索结果加载",
                        type="web_wait",
                        params={"selector": "#b_results h2 a", "state": "visible", "timeout_ms": 10000},
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="JS 提取前 5 条搜索标题",
                        type="web_eval_js",
                        params={
                            "script": "Array.from(document.querySelectorAll('#b_results h2 a')).slice(0, 5).map(a => ({title: a.innerText.trim(), href: a.href}))",
                            "save_to": "search_results",
                        },
                    ),
                    WorkflowStep(
                        id=new_id("step"),
                        name="打印提取结果",
                        type="python_script",
                        params={
                            "code": (
                                "results = ctx.vars.get('search_results') or []\n"
                                "ctx.log(f'共提取到 {len(results)} 条结果:')\n"
                                "for idx, item in enumerate(results, 1):\n"
                                "    ctx.log(f\"  {idx}. {item['title']} -> {item['href']}\")\n"
                            )
                        },
                    ),
                ],
            ),
            WorkflowCreate(
                name="示例 3：动态 Python 数字员工脚本模板",
                description="完整代码模式模板：展示如何混合调用屏幕 OCR、窗口 UIA、消费型数据池、人工审批验证码与大模型决策接口。",
                category="数字员工",
                tags=["Python脚本", "OCR", "手机审批"],
                mode="script",
                variables={"target_text": "确定"},
                script_code=(
                    "# Runfold 动态数字员工脚本\n"
                    "# 内置 ctx 对象提供全套能力：\n"
                    "#   ctx.mouse / ctx.keyboard / ctx.input  - 拟真键鼠与防输入法乱码输入\n"
                    "#   ctx.window / ctx.uia                  - 窗口控制与 Windows UIA 控件树\n"
                    "#   ctx.vision / ctx.ocr                  - OpenCV 找图与 RapidOCR 中英文找字\n"
                    "#   ctx.web                               - Playwright CDP 接管 / 独立浏览器\n"
                    "#   ctx.approval.request(...)             - 截图推送手机客户端人工识别验证码/审批！\n"
                    "#   ctx.pool.pop('池名') / push(...)      - 消费型配置队列（用完即消 / 循环）\n"
                    "#   ctx.ai / ctx.http / ctx.vars / ctx.secrets\n\n"
                    "ctx.log('数字员工启动，正在扫描当前可见窗口...')\n"
                    "windows = ctx.window.list_windows()\n"
                    "ctx.log(f'当前共有 {len(windows)} 个可见桌面窗口')\n"
                    "for w in windows[:5]:\n"
                    "    ctx.log(f\"  - [{w['process']}] {w['title']} ({w['rect']['width']}x{w['rect']['height']})\")\n"
                    "ctx.vars['window_count'] = len(windows)\n"
                ),
            ),
        ]
        for wf in starters:
            wf_id = new_id("wf")
            conn.execute(
                """
                INSERT INTO workflows (
                    id, name, description, category, tags_json, mode, steps_json,
                    script_code, variables_json, settings_json, webhook_token, hotkey,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wf_id,
                    wf.name,
                    wf.description,
                    wf.category,
                    json.dumps(wf.tags, ensure_ascii=False),
                    wf.mode,
                    json.dumps([s.model_dump() for s in wf.steps], ensure_ascii=False),
                    wf.script_code,
                    json.dumps(wf.variables, ensure_ascii=False),
                    wf.settings.model_dump_json(),
                    secrets.token_urlsafe(18),
                    wf.hotkey,
                    now,
                    now,
                ),
            )

    # ---------- Workflows ----------
    @staticmethod
    def _load_json(row: sqlite3.Row, key: str, default: Any) -> Any:
        try:
            raw = row[key]
        except (IndexError, KeyError):
            return default
        if raw in (None, ""):
            return default
        try:
            return json.loads(raw)
        except Exception:
            return default

    def _row_to_workflow(self, row: sqlite3.Row) -> Workflow:
        return Workflow(
            id=row["id"],
            name=row["name"],
            description=row["description"] or "",
            category=row["category"] or "自定义",
            tags=json.loads(row["tags_json"] or "[]"),
            mode=row["mode"] or "steps",
            steps=[WorkflowStep(**s) for s in json.loads(row["steps_json"] or "[]")],
            script_code=row["script_code"] or "",
            variables=json.loads(row["variables_json"] or "{}"),
            inputs=[WorkflowInput(**i) for i in self._load_json(row, "inputs_json", [])],
            outputs=[WorkflowOutput(**o) for o in self._load_json(row, "outputs_json", [])],
            settings=WorkflowSettings(**json.loads(row["settings_json"] or "{}")),
            webhook_token=row["webhook_token"],
            hotkey=row["hotkey"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_run_at=row["last_run_at"],
            last_run_status=row["last_run_status"],
        )

    def list_workflows(self) -> list[Workflow]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM workflows ORDER BY updated_at DESC").fetchall()
            return [self._row_to_workflow(r) for r in rows]

    def mobile_workflows(self) -> list[dict[str, Any]]:
        # The phone only needs a launcher list. Do not hydrate every WorkflowStep
        # or transfer script bodies, variables, webhook tokens and input defaults.
        with self._lock, self._connect() as conn:
            rows = conn.execute("""
                SELECT id, name, substr(coalesce(description,''), 1, 200) AS description,
                    CASE WHEN json_valid(steps_json) THEN json_array_length(steps_json)
                         ELSE 0 END AS step_count
                FROM workflows ORDER BY updated_at DESC
            """)
            return [dict(row) for row in rows]

    def get_workflow(self, workflow_id: str) -> Optional[Workflow]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
            return self._row_to_workflow(row) if row else None

    def create_workflow(self, data: WorkflowCreate) -> Workflow:
        now = utc_now_iso()
        wf_id = new_id("wf")
        token = secrets.token_urlsafe(18)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflows (
                    id, name, description, category, tags_json, mode, steps_json,
                    script_code, variables_json, inputs_json, outputs_json, settings_json, webhook_token, hotkey,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wf_id,
                    data.name,
                    data.description,
                    data.category,
                    json.dumps(data.tags, ensure_ascii=False),
                    data.mode,
                    json.dumps([s.model_dump() for s in data.steps], ensure_ascii=False),
                    data.script_code,
                    json.dumps(data.variables, ensure_ascii=False),
                    json.dumps([i.model_dump() for i in data.inputs], ensure_ascii=False),
                    json.dumps([o.model_dump() for o in data.outputs], ensure_ascii=False),
                    data.settings.model_dump_json(),
                    token,
                    data.hotkey,
                    now,
                    now,
                ),
            )
        return self.get_workflow(wf_id)  # type: ignore

    def update_workflow(self, workflow_id: str, data: WorkflowUpdate) -> Optional[Workflow]:
        existing = self.get_workflow(workflow_id)
        if not existing:
            return None
        merged = existing.model_dump()
        patch = data.model_dump(exclude_unset=True)
        merged.update(patch)
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE workflows SET
                    name = ?, description = ?, category = ?, tags_json = ?,
                    mode = ?, steps_json = ?, script_code = ?, variables_json = ?,
                    inputs_json = ?, outputs_json = ?,
                    settings_json = ?, hotkey = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    merged["description"],
                    merged["category"],
                    json.dumps(merged["tags"], ensure_ascii=False),
                    merged["mode"],
                    json.dumps(merged["steps"], ensure_ascii=False),
                    merged["script_code"],
                    json.dumps(merged["variables"], ensure_ascii=False),
                    json.dumps(merged.get("inputs") or [], ensure_ascii=False),
                    json.dumps(merged.get("outputs") or [], ensure_ascii=False),
                    json.dumps(merged["settings"], ensure_ascii=False),
                    merged["hotkey"],
                    now,
                    workflow_id,
                ),
            )
        return self.get_workflow(workflow_id)

    def delete_workflow(self, workflow_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
            return cur.rowcount > 0

    def update_workflow_last_run(self, workflow_id: str, status: str) -> None:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE workflows SET last_run_at = ?, last_run_status = ? WHERE id = ?",
                (now, status, workflow_id),
            )

    # ---------- Schedules ----------
    def _row_to_schedule(self, row: sqlite3.Row) -> Schedule:
        return Schedule(
            id=row["id"],
            workflow_id=row["workflow_id"],
            workflow_name=row["workflow_name"] if "workflow_name" in row.keys() and row["workflow_name"] else "",
            name=row["name"],
            enabled=bool(row["enabled"]),
            trigger_type=row["trigger_type"],
            cron_expr=row["cron_expr"],
            interval_seconds=row["interval_seconds"],
            run_at=row["run_at"],
            variables=json.loads(row["variables_json"] or "{}"),
            prevent_overlap=bool(row["prevent_overlap"]),
            max_retries=row["max_retries"] or 0,
            last_run_at=row["last_run_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_schedules(self) -> list[Schedule]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.*, w.name as workflow_name
                FROM schedules s
                LEFT JOIN workflows w ON s.workflow_id = w.id
                ORDER BY s.created_at DESC
                """
            ).fetchall()
            return [self._row_to_schedule(r) for r in rows]

    def get_schedule(self, schedule_id: str) -> Optional[Schedule]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT s.*, w.name as workflow_name
                FROM schedules s
                LEFT JOIN workflows w ON s.workflow_id = w.id
                WHERE s.id = ?
                """,
                (schedule_id,),
            ).fetchone()
            return self._row_to_schedule(row) if row else None

    def create_schedule(self, data: ScheduleCreate) -> Schedule:
        now = utc_now_iso()
        sid = new_id("sch")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedules (
                    id, workflow_id, name, enabled, trigger_type, cron_expr,
                    interval_seconds, run_at, variables_json, prevent_overlap,
                    max_retries, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    data.workflow_id,
                    data.name,
                    1 if data.enabled else 0,
                    data.trigger_type,
                    data.cron_expr,
                    data.interval_seconds,
                    data.run_at,
                    json.dumps(data.variables, ensure_ascii=False),
                    1 if data.prevent_overlap else 0,
                    data.max_retries,
                    now,
                    now,
                ),
            )
        return self.get_schedule(sid)  # type: ignore

    def update_schedule(self, schedule_id: str, data: ScheduleUpdate) -> Optional[Schedule]:
        existing = self.get_schedule(schedule_id)
        if not existing:
            return None
        merged = existing.model_dump()
        merged.update(data.model_dump(exclude_unset=True))
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE schedules SET
                    name = ?, enabled = ?, trigger_type = ?, cron_expr = ?,
                    interval_seconds = ?, run_at = ?, variables_json = ?,
                    prevent_overlap = ?, max_retries = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    1 if merged["enabled"] else 0,
                    merged["trigger_type"],
                    merged["cron_expr"],
                    merged["interval_seconds"],
                    merged["run_at"],
                    json.dumps(merged["variables"], ensure_ascii=False),
                    1 if merged["prevent_overlap"] else 0,
                    merged["max_retries"],
                    now,
                    schedule_id,
                ),
            )
        return self.get_schedule(schedule_id)

    def delete_schedule(self, schedule_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            return cur.rowcount > 0

    def mark_schedule_ran(self, schedule_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE schedules SET last_run_at = ? WHERE id = ?", (utc_now_iso(), schedule_id))

    # ---------- Runs & Logs ----------
    def create_run(self, workflow_id: str, workflow_name: str, trigger_type: str, total_steps: int, variables: dict[str, Any]) -> str:
        run_id = new_id("run")
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    id, workflow_id, workflow_name, trigger_type, status, started_at,
                    total_steps, completed_steps, variables_json
                ) VALUES (?, ?, ?, ?, 'running', ?, ?, 0, ?)
                """,
                (run_id, workflow_id, workflow_name, trigger_type, now, total_steps, json.dumps(variables, ensure_ascii=False, default=str)),
            )
        return run_id

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = []
        vals = []
        for k, v in fields.items():
            if k in ("variables", "result"):
                cols.append(f"{k}_json = ?")
                vals.append(json.dumps(v, ensure_ascii=False, default=str))
            else:
                cols.append(f"{k} = ?")
                vals.append(v)
        vals.append(run_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE runs SET {', '.join(cols)} WHERE id = ?", vals)

    def add_run_log(
        self,
        run_id: str,
        level: str,
        message: str,
        step_id: Optional[str] = None,
        step_name: Optional[str] = None,
        extra: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO run_logs (run_id, timestamp, level, step_id, step_name, message, extra_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, ts, level, step_id, step_name, message, json.dumps(extra or {}, ensure_ascii=False, default=str)),
            )
            log_id = cur.lastrowid
        return {
            "id": log_id,
            "run_id": run_id,
            "timestamp": ts,
            "level": level,
            "step_id": step_id,
            "step_name": step_name,
            "message": message,
            "extra": extra or {},
        }

    def mobile_recent_runs(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("""
                SELECT id, workflow_name, started_at, status, duration_ms
                FROM runs WHERE status IN ('completed', 'stopped', 'failed')
                ORDER BY started_at DESC, rowid DESC LIMIT 5
            """)
            return [dict(row) for row in rows]

    def list_runs(self, limit: int = 50, workflow_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if workflow_id:
                rows = conn.execute(
                    "SELECT * FROM runs WHERE workflow_id = ? ORDER BY started_at DESC LIMIT ?",
                    (workflow_id, limit),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["variables"] = json.loads(d.pop("variables_json", "{}") or "{}")
                d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
                out.append(d)
            return out

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["variables"] = json.loads(d.pop("variables_json", "{}") or "{}")
            d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
            logs = conn.execute("SELECT * FROM run_logs WHERE run_id = ? ORDER BY id ASC", (run_id,)).fetchall()
            d["logs"] = [
                {
                    "id": l["id"],
                    "timestamp": l["timestamp"],
                    "level": l["level"],
                    "step_id": l["step_id"],
                    "step_name": l["step_name"],
                    "message": l["message"],
                    "extra": json.loads(l["extra_json"] or "{}"),
                }
                for l in logs
            ]
            return d

    def delete_run(self, run_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
            return cur.rowcount > 0

    def get_stats(self) -> dict[str, Any]:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            total_workflows = conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
            active_schedules = conn.execute("SELECT COUNT(*) FROM schedules WHERE enabled = 1").fetchone()[0]
            today_runs = conn.execute("SELECT COUNT(*) FROM runs WHERE started_at LIKE ?", (f"{today}%",)).fetchone()[0]
            today_success = conn.execute(
                "SELECT COUNT(*) FROM runs WHERE started_at LIKE ? AND status = 'completed'", (f"{today}%",)
            ).fetchone()[0]
            total_runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            total_success = conn.execute("SELECT COUNT(*) FROM runs WHERE status = 'completed'").fetchone()[0]
            templates_count = conn.execute("SELECT COUNT(*) FROM templates").fetchone()[0]
            pending_approvals = conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'pending'").fetchone()[0]
            pools_count = conn.execute("SELECT COUNT(*) FROM data_pools").fetchone()[0]
            return {
                "total_workflows": total_workflows,
                "active_schedules": active_schedules,
                "today_runs": today_runs,
                "today_success": today_success,
                "total_runs": total_runs,
                "success_rate": round((total_success / total_runs * 100), 1) if total_runs else 100.0,
                "templates_count": templates_count,
                "pending_approvals": pending_approvals,
                "pools_count": pools_count,
            }

    # ---------- Human-in-the-Loop Approvals ----------
    def _row_to_approval(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["options"] = json.loads(d.pop("options_json", "[]") or "[]")
        d["image_meta"] = json.loads(d.pop("image_meta_json", "{}") or "{}")
        d["response_data"] = json.loads(d.pop("response_data_json", "{}") or "{}")
        return d

    def create_approval(
        self,
        run_id: str,
        workflow_id: str,
        workflow_name: str,
        title: str,
        prompt: str = "",
        approval_type: str = "text_input",
        options: Optional[list[str]] = None,
        screenshot_filename: Optional[str] = None,
        image_meta: Optional[dict[str, Any]] = None,
        step_id: str = "",
        step_name: str = "",
        timeout_sec: int = 300,
    ) -> dict[str, Any]:
        aid = new_id("apr")
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (
                    id, run_id, workflow_id, workflow_name, step_id, step_name,
                    title, prompt, approval_type, options_json, screenshot_filename,
                    image_meta_json, status, timeout_sec, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    aid,
                    run_id,
                    workflow_id,
                    workflow_name,
                    step_id,
                    step_name,
                    title,
                    prompt,
                    approval_type,
                    json.dumps(options or [], ensure_ascii=False),
                    screenshot_filename,
                    json.dumps(image_meta or {}, ensure_ascii=False),
                    int(timeout_sec),
                    now,
                ),
            )
        return self.get_approval(aid)  # type: ignore

    def get_approval(self, approval_id: str) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            return self._row_to_approval(row) if row else None

    def list_approvals(self, status: Optional[str] = None, limit: int = 60) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM approvals ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END, created_at DESC LIMIT ?", (limit,)).fetchall()
            return [self._row_to_approval(r) for r in rows]

    def resolve_approval_record(
        self,
        approval_id: str,
        status: str,
        response_text: str = "",
        response_data: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE approvals SET status = ?, response_text = ?, response_data_json = ?, resolved_at = ?
                WHERE id = ?
                """,
                (status, response_text, json.dumps(response_data or {}, ensure_ascii=False), now, approval_id),
            )
        return self.get_approval(approval_id)

    def delete_approval(self, approval_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM approvals WHERE id = ?", (approval_id,))
            return cur.rowcount > 0

    def update_approval_screenshot(
        self,
        approval_id: str,
        screenshot_filename: str,
        image_meta: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE approvals SET screenshot_filename = ?, image_meta_json = ? WHERE id = ?",
                (screenshot_filename, json.dumps(image_meta or {}, ensure_ascii=False), approval_id),
            )
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            return self._row_to_approval(row) if row else None

    # ---------- Consumable & Cycle Data Pools / Multidimensional Tables ----------
    def _pool_summary(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        pid = row["id"]
        total = conn.execute("SELECT COUNT(*) FROM data_pool_items WHERE pool_id = ?", (pid,)).fetchone()[0]
        avail = conn.execute("SELECT COUNT(*) FROM data_pool_items WHERE pool_id = ? AND status = 'available'", (pid,)).fetchone()[0]
        consumed = total - avail
        d = dict(row)
        d.setdefault("primary_field_id", "")
        d.setdefault("default_view_id", "")
        d["total_count"] = total
        d["available_count"] = avail
        d["consumed_count"] = consumed
        d["fields"] = dt_list_fields(conn, pid)
        d["views"] = dt_list_views(conn, pid)
        return d

    def _wrap_runtime_value(self, pool_id: str, row_id: str, raw_val: Any) -> Any:
        if isinstance(raw_val, dict):
            return PoolRowDict(raw_val, pool_id=pool_id, row_id=row_id, resolver=self.resolve_row_member)
        return raw_val

    def _row_to_item_dict(self, it: sqlite3.Row) -> dict[str, Any]:
        keys = it.keys()
        return {
            "id": it["id"],
            "seq": it["seq"],
            "value": json.loads(it["value_json"]),
            "raw_text": it["raw_text"],
            "status": it["status"],
            "consumed_at": it["consumed_at"],
            "consumed_by_run_id": it["consumed_by_run_id"],
            "created_at": it["created_at"],
            "updated_at": it["updated_at"] if "updated_at" in keys else "",
            "last_error": it["last_error"] if "last_error" in keys else "",
        }

    def list_pools(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM data_pools ORDER BY updated_at DESC").fetchall()
            return [self._pool_summary(conn, r) for r in rows]

    def get_pool(self, pool_id_or_name: str, include_items: bool = True, *,
                 mobile_page: int | None = None, page: int | None = None,
                 query: str = "", status: str = "", view_id: str = "") -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM data_pools WHERE id = ? OR name = ?",
                (pool_id_or_name, pool_id_or_name),
            ).fetchone()
            if not row:
                return None
            d = self._pool_summary(conn, row)
            fields = d["fields"]
            if mobile_page is not None:
                size = 40
                pages = max(1, (d["total_count"] + size - 1) // size)
                page = max(1, min(pages, mobile_page))
                # Keep mobile payload bounded: omit full `value` and cap `raw_text` at 200 chars.
                items_rows = conn.execute("""
                    SELECT id, seq, status, substr(raw_text, 1, 200) AS raw_text, value_json
                    FROM data_pool_items WHERE pool_id = ?
                    ORDER BY status, seq
                    LIMIT ? OFFSET ?
                """, (row["id"], size, (page - 1) * size)).fetchall()
                mobile_items = []
                for item in items_rows:
                    entry: dict[str, Any] = {
                        "id": item["id"],
                        "seq": item["seq"],
                        "status": item["status"],
                        "raw_text": item["raw_text"],
                    }
                    if fields:
                        try:
                            parsed = json.loads(item["value_json"])
                        except Exception:
                            parsed = None
                        if isinstance(parsed, dict):
                            temp_resolved = resolve_pool_rows(
                                conn,
                                d,
                                [{"id": item["id"], "seq": item["seq"], "value": parsed, "raw_text": item["raw_text"], "status": item["status"]}],
                                fields,
                            )[0]
                            summary_pairs: list[dict[str, str]] = []
                            for f in fields[:4]:
                                fkey = f["field_key"]
                                rv = (temp_resolved.get("resolved") or {}).get(fkey)
                                if f["field_type"] == "secret_ref":
                                    disp = "••••••" if (rv and rv.get("key")) else ""
                                elif f["field_type"] == "link" and isinstance(rv, list):
                                    disp = ", ".join(x.get("label", "") for x in rv if x.get("label"))
                                elif rv is not None:
                                    disp = str(rv)
                                else:
                                    raw_v = parsed.get(fkey, "")
                                    disp = "" if raw_v is None else str(raw_v)
                                summary_pairs.append({"name": f["name"], "key": fkey, "type": f["field_type"], "text": disp[:80]})
                            entry["summary_fields"] = summary_pairs
                    mobile_items.append(entry)
                return {**d, "items": mobile_items, "page": page, "pages": pages}
            if include_items:
                active_view = next((v for v in d["views"] if v["id"] == view_id or v["name"] == view_id), None) if view_id else None
                where = " WHERE pool_id = ?"
                args: list[Any] = [row["id"]]
                if status:
                    where += " AND status = ?"
                    args.append(status)
                if query.strip():
                    # Literal matching, including %, _ and non-ASCII case pairs.
                    conn.create_function("casefold", 1, str.casefold)
                    where += " AND instr(casefold(raw_text || ' ' || coalesce(consumed_by_run_id, '')), ?) > 0"
                    args.append(query.strip().casefold())

                has_view_logic = bool(active_view and (active_view.get("filters") or active_view.get("sorts")))
                if page is not None and not has_view_logic:
                    size = 50
                    if query.strip():
                        matches = conn.execute("SELECT COUNT(*) FROM data_pool_items" + where, args).fetchone()[0]
                    else:
                        matches = d[(status or "total") + "_count"]
                    pages = max(1, (matches + size - 1) // size)
                    page = max(1, min(page, pages))
                    d.update(page=page, pages=pages, matches=matches)
                    limit = " LIMIT ? OFFSET ?"
                    args.extend([size, (page - 1) * size])
                    rows = conn.execute("SELECT * FROM data_pool_items" + where + " ORDER BY status, seq" + limit, args).fetchall()
                    d["items"] = resolve_pool_rows(conn, d, [self._row_to_item_dict(it) for it in rows], fields)
                else:
                    rows = conn.execute("SELECT * FROM data_pool_items" + where + " ORDER BY status, seq", args).fetchall()
                    resolved_items = resolve_pool_rows(conn, d, [self._row_to_item_dict(it) for it in rows], fields)
                    if active_view:
                        if active_view.get("filters"):
                            resolved_items = [
                                it for it in resolved_items
                                if match_row_filters(it, active_view["filters"], fields)
                            ]
                        if active_view.get("sorts"):
                            resolved_items = sort_resolved_rows(resolved_items, active_view["sorts"], fields)
                    if page is not None:
                        size = 50
                        matches = len(resolved_items)
                        pages = max(1, (matches + size - 1) // size)
                        page = max(1, min(page, pages))
                        d.update(page=page, pages=pages, matches=matches)
                        start = (page - 1) * size
                        resolved_items = resolved_items[start:start + size]
                    d["items"] = resolved_items
            return d

    def create_pool(self, data: DataPoolCreate) -> dict[str, Any]:
        now = utc_now_iso()
        pid = new_id("pool")
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO data_pools (id, name, description, mode, cycle_cursor, created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
                (pid, data.name.strip(), data.description, data.mode, now, now),
            )
            for fdef in (data.fields or []):
                dt_create_field(conn, pid, fdef, now)

            dict_items: list[dict[str, Any]] = []
            inserted: list[tuple[str, Any]] = []
            for idx, item in enumerate(data.initial_items or [], 1):
                raw = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
                iid = new_id("itm")
                conn.execute(
                    """
                    INSERT INTO data_pool_items (id, pool_id, seq, value_json, raw_text, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'available', ?, ?)
                    """,
                    (iid, pid, idx, json.dumps(item, ensure_ascii=False), raw, now, now),
                )
                if isinstance(item, dict):
                    dict_items.append(item)
                    inserted.append((iid, item))
            if dict_items and not data.fields:
                infer_fields_from_dicts(conn, pid, dict_items, now)
            for iid, item in inserted:
                sync_item_links(conn, pid, iid, item, now)
        return self.get_pool(pid)  # type: ignore

    def update_pool(self, pool_id: str, data: DataPoolUpdate, *, summary: bool = False) -> Optional[dict[str, Any]]:
        existing = self.get_pool(pool_id, include_items=False)
        if not existing:
            return None
        name = data.name.strip() if data.name is not None else existing["name"]
        desc = data.description if data.description is not None else existing["description"]
        mode = data.mode if data.mode is not None else existing["mode"]
        primary_fid = data.primary_field_id if data.primary_field_id is not None else existing.get("primary_field_id", "")
        default_vid = data.default_view_id if data.default_view_id is not None else existing.get("default_view_id", "")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE data_pools
                SET name = ?, description = ?, mode = ?, primary_field_id = ?, default_view_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, desc, mode, primary_fid, default_vid, utc_now_iso(), existing["id"]),
            )
        return self.get_pool(existing["id"], include_items=not summary)

    def delete_pool(self, pool_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM data_pools WHERE id = ? OR name = ?", (pool_id, pool_id))
            return cur.rowcount > 0

    def push_pool_items(self, pool_id_or_name: str, items: list[Any], *, summary: bool = False) -> dict[str, Any]:
        now = utc_now_iso()
        created_ids: list[str] = []
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM data_pools WHERE id = ? OR name = ?",
                (pool_id_or_name, pool_id_or_name),
            ).fetchone()
            if not row:
                raise KeyError(f"配置数据池不存在: {pool_id_or_name}")
            pid = row["id"]
            max_seq = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM data_pool_items WHERE pool_id = ?", (pid,)).fetchone()[0]
            added = 0
            dict_items: list[dict[str, Any]] = []
            inserted: list[tuple[str, dict[str, Any]]] = []
            for item in items:
                if item is None or (isinstance(item, str) and not item.strip()):
                    continue
                max_seq += 1
                raw = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
                iid = new_id("itm")
                conn.execute(
                    """
                    INSERT INTO data_pool_items (id, pool_id, seq, value_json, raw_text, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'available', ?, ?)
                    """,
                    (iid, pid, max_seq, json.dumps(item, ensure_ascii=False), raw, now, now),
                )
                created_ids.append(iid)
                if isinstance(item, dict):
                    dict_items.append(item)
                    inserted.append((iid, item))
                added += 1
            if dict_items:
                infer_fields_from_dicts(conn, pid, dict_items, now)
            for iid, item in inserted:
                sync_item_links(conn, pid, iid, item, now)
            conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (now, pid))
        pool = self.get_pool(pool_id_or_name, include_items=not summary)
        return {"added": added, "item_ids": created_ids, "pool": pool}

    def pop_pool_item(
        self,
        pool_id_or_name: str,
        run_id: str = "",
        *,
        view_id: str = "",
        row_id: str = "",
    ) -> Optional[dict[str, Any]]:
        """Atomically fetch next item according to pool mode (consume_once / cycle / random), optional view, or row_id."""
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            pool = conn.execute(
                "SELECT * FROM data_pools WHERE id = ? OR name = ?",
                (pool_id_or_name, pool_id_or_name),
            ).fetchone()
            if not pool:
                raise KeyError(f"配置数据池不存在: {pool_id_or_name}")
            pid = pool["id"]
            mode = pool["mode"]

            def _apply_view(rows_list: list[sqlite3.Row]) -> list[sqlite3.Row]:
                if not view_id:
                    return rows_list
                views = dt_list_views(conn, pid)
                active_view = next((v for v in views if v["id"] == view_id or v["name"] == view_id), None)
                if not active_view:
                    return rows_list
                fields = dt_list_fields(conn, pid)
                resolved = resolve_pool_rows(conn, dict(pool), [self._row_to_item_dict(r) for r in rows_list], fields)
                if active_view.get("filters"):
                    resolved = [it for it in resolved if match_row_filters(it, active_view["filters"], fields)]
                if active_view.get("sorts"):
                    resolved = sort_resolved_rows(resolved, active_view["sorts"], fields)
                by_id = {r["id"]: r for r in rows_list}
                return [by_id[it["id"]] for it in resolved if it["id"] in by_id]

            if row_id:
                item = conn.execute(
                    "SELECT * FROM data_pool_items WHERE pool_id = ? AND id = ?",
                    (pid, row_id),
                ).fetchone()
                if not item:
                    return None
                if mode == "consume_once" and item["status"] == "available":
                    conn.execute(
                        "UPDATE data_pool_items SET status = 'consumed', consumed_at = ?, consumed_by_run_id = ?, updated_at = ? WHERE id = ?",
                        (now, run_id, now, item["id"]),
                    )
                    conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (now, pid))
                remaining = conn.execute("SELECT COUNT(*) FROM data_pool_items WHERE pool_id = ? AND status = 'available'", (pid,)).fetchone()[0]
                return {
                    "id": item["id"],
                    "pool_id": pid,
                    "pool_name": pool["name"],
                    "value": self._wrap_runtime_value(pid, item["id"], json.loads(item["value_json"])),
                    "raw_text": item["raw_text"],
                    "remaining": remaining,
                    "mode": mode,
                }

            if mode == "consume_once":
                if not view_id:
                    item = conn.execute(
                        "SELECT * FROM data_pool_items WHERE pool_id = ? AND status = 'available' ORDER BY seq ASC LIMIT 1",
                        (pid,),
                    ).fetchone()
                else:
                    avail = conn.execute(
                        "SELECT * FROM data_pool_items WHERE pool_id = ? AND status = 'available' ORDER BY seq ASC",
                        (pid,),
                    ).fetchall()
                    filtered = _apply_view(avail)
                    item = filtered[0] if filtered else None
                if not item:
                    return None
                conn.execute(
                    "UPDATE data_pool_items SET status = 'consumed', consumed_at = ?, consumed_by_run_id = ?, updated_at = ? WHERE id = ?",
                    (now, run_id, now, item["id"]),
                )
                conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (now, pid))
                remaining = conn.execute("SELECT COUNT(*) FROM data_pool_items WHERE pool_id = ? AND status = 'available'", (pid,)).fetchone()[0]
                return {
                    "id": item["id"],
                    "pool_id": pid,
                    "pool_name": pool["name"],
                    "value": self._wrap_runtime_value(pid, item["id"], json.loads(item["value_json"])),
                    "raw_text": item["raw_text"],
                    "remaining": remaining,
                    "mode": mode,
                }
            else:
                all_avail = conn.execute(
                    "SELECT * FROM data_pool_items WHERE pool_id = ? AND status = 'available' ORDER BY seq ASC",
                    (pid,),
                ).fetchall()
                all_avail = _apply_view(all_avail)
                if not all_avail:
                    return None
                if mode == "random":
                    chosen = random.choice(all_avail)
                else:
                    cursor = int(pool["cycle_cursor"] or 0) % len(all_avail)
                    chosen = all_avail[cursor]
                    conn.execute(
                        "UPDATE data_pools SET cycle_cursor = ?, updated_at = ? WHERE id = ?",
                        ((cursor + 1) % len(all_avail), now, pid),
                    )
                return {
                    "id": chosen["id"],
                    "pool_id": pid,
                    "pool_name": pool["name"],
                    "value": self._wrap_runtime_value(pid, chosen["id"], json.loads(chosen["value_json"])),
                    "raw_text": chosen["raw_text"],
                    "remaining": len(all_avail),
                    "mode": mode,
                }

    def reset_pool_items(self, pool_id: str, *, summary: bool = False) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE data_pool_items SET status = 'available', consumed_at = NULL, consumed_by_run_id = NULL, updated_at = ? WHERE pool_id = ?",
                (utc_now_iso(), pool_id),
            )
            conn.execute("UPDATE data_pools SET cycle_cursor = 0, updated_at = ? WHERE id = ?", (utc_now_iso(), pool_id))
        return self.get_pool(pool_id, include_items=not summary) or {}

    def clear_consumed_items(self, pool_id: str, *, summary: bool = False) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM data_pool_items WHERE pool_id = ? AND status = 'consumed'", (pool_id,))
            conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (utc_now_iso(), pool_id))
        return self.get_pool(pool_id, include_items=not summary) or {}

    def edit_pool_item(self, pool_id: str, item_id: str, previous: str, value: Any) -> bool:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
        raw = value if isinstance(value, str) else encoded
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute("""
                UPDATE data_pool_items SET value_json = ?, raw_text = ?, updated_at = ?
                WHERE pool_id = ? AND id = ? AND status = 'available' AND raw_text = ?
            """, (encoded, raw, now, pool_id, item_id, previous))
            if not cur.rowcount:
                return False
            if isinstance(value, dict):
                infer_fields_from_dicts(conn, pool_id, [value], now)
                sync_item_links(conn, pool_id, item_id, value, now)
            conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (now, pool_id))
            return True

    def create_pool_row(self, pool_id_or_name: str, cells: dict[str, Any], status: str = "available") -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            pool = conn.execute(
                "SELECT id FROM data_pools WHERE id = ? OR name = ?",
                (pool_id_or_name, pool_id_or_name),
            ).fetchone()
            if not pool:
                raise KeyError(f"数据表不存在: {pool_id_or_name}")
            pid = pool["id"]
            fields = dt_list_fields(conn, pid)
            normalized: dict[str, Any] = {}
            for k, v in (cells or {}).items():
                f = _field_by_identifier(fields, str(k))
                if f and f["field_type"] in ("lookup", "rollup"):
                    continue
                normalized[f["field_key"] if f else str(k)] = v
            max_seq = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM data_pool_items WHERE pool_id = ?", (pid,)).fetchone()[0] + 1
            iid = new_id("itm")
            encoded = json.dumps(normalized, ensure_ascii=False, allow_nan=False)
            conn.execute(
                """
                INSERT INTO data_pool_items (id, pool_id, seq, value_json, raw_text, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (iid, pid, max_seq, encoded, encoded, status if status in ("available", "consumed") else "available", now, now),
            )
            infer_fields_from_dicts(conn, pid, [normalized], now)
            sync_item_links(conn, pid, iid, normalized, now)
            conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (now, pid))
            row = conn.execute("SELECT * FROM data_pool_items WHERE id = ?", (iid,)).fetchone()
            pool_row = dict(conn.execute("SELECT * FROM data_pools WHERE id = ?", (pid,)).fetchone())
            return resolve_pool_rows(conn, pool_row, [self._row_to_item_dict(row)], dt_list_fields(conn, pid))[0]

    def patch_pool_row(
        self,
        pool_id_or_name: str,
        item_id: str,
        *,
        cells: Optional[dict[str, Any]] = None,
        status: Optional[str] = None,
        last_error: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            pool = conn.execute(
                "SELECT * FROM data_pools WHERE id = ? OR name = ?",
                (pool_id_or_name, pool_id_or_name),
            ).fetchone()
            if not pool:
                raise KeyError(f"数据表不存在: {pool_id_or_name}")
            pid = pool["id"]
            item = conn.execute(
                "SELECT * FROM data_pool_items WHERE pool_id = ? AND id = ?",
                (pid, item_id),
            ).fetchone()
            if not item:
                return None

            fields = dt_list_fields(conn, pid)
            cur_val = json.loads(item["value_json"])
            if cells is not None:
                if not isinstance(cur_val, dict):
                    primary = next((f for f in fields if f["id"] == pool["primary_field_id"]), None)
                    cur_val = {primary["field_key"]: cur_val} if primary else {}
                new_keys_dict: dict[str, Any] = {}
                for k, v in cells.items():
                    f = _field_by_identifier(fields, str(k))
                    if f:
                        if f["field_type"] in ("lookup", "rollup"):
                            continue
                        cur_val[f["field_key"]] = v
                    else:
                        cur_val[str(k)] = v
                        new_keys_dict[str(k)] = v
                if new_keys_dict:
                    infer_fields_from_dicts(conn, pid, [new_keys_dict], now)
                encoded = json.dumps(cur_val, ensure_ascii=False, allow_nan=False)
                conn.execute(
                    "UPDATE data_pool_items SET value_json = ?, raw_text = ?, updated_at = ? WHERE id = ?",
                    (encoded, encoded, now, item_id),
                )
                sync_item_links(conn, pid, item_id, cur_val, now)

            if status in ("available", "consumed"):
                if status == "available":
                    conn.execute(
                        "UPDATE data_pool_items SET status = 'available', consumed_at = NULL, consumed_by_run_id = NULL, updated_at = ? WHERE id = ?",
                        (now, item_id),
                    )
                else:
                    conn.execute(
                        "UPDATE data_pool_items SET status = 'consumed', consumed_at = COALESCE(consumed_at, ?), updated_at = ? WHERE id = ?",
                        (now, now, item_id),
                    )

            if last_error is not None:
                conn.execute(
                    "UPDATE data_pool_items SET last_error = ?, updated_at = ? WHERE id = ?",
                    (str(last_error), now, item_id),
                )

            conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (now, pid))
            updated = conn.execute("SELECT * FROM data_pool_items WHERE id = ?", (item_id,)).fetchone()
            return resolve_pool_rows(conn, dict(pool), [self._row_to_item_dict(updated)], dt_list_fields(conn, pid))[0]

    def find_pool_rows(
        self,
        pool_id_or_name: str,
        *,
        field_ident: str = "",
        op: str = "eq",
        value: Any = None,
        status: str = "",
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            pool = conn.execute(
                "SELECT * FROM data_pools WHERE id = ? OR name = ?",
                (pool_id_or_name, pool_id_or_name),
            ).fetchone()
            if not pool:
                raise KeyError(f"数据表不存在: {pool_id_or_name}")
            pid = pool["id"]
            where = " WHERE pool_id = ?"
            args: list[Any] = [pid]
            if status in ("available", "consumed"):
                where += " AND status = ?"
                args.append(status)
            rows = conn.execute("SELECT * FROM data_pool_items" + where + " ORDER BY seq ASC", args).fetchall()
            fields = dt_list_fields(conn, pid)
            resolved = resolve_pool_rows(conn, dict(pool), [self._row_to_item_dict(r) for r in rows], fields)
            filters = [{"field": field_ident, "op": op, "value": value}] if field_ident else []
            matched: list[dict[str, Any]] = []
            for it in resolved:
                if filters and not match_row_filters(it, filters, fields):
                    continue
                it["runtime_value"] = self._wrap_runtime_value(pid, it["id"], it["value"])
                matched.append(it)
                if len(matched) >= limit:
                    break
            return matched

    def resolve_row_member(
        self,
        pool_id: str,
        row_id: str,
        member_name: str,
        secrets_map: Optional[dict[str, str]] = None,
        visited: Optional[set[tuple[str, str]]] = None,
    ) -> tuple[bool, Any]:
        """Lazily resolve a row field, cross-table link, lookup, rollup, or secret_ref."""
        if member_name == "_id":
            return True, row_id
        if member_name == "_pool_id":
            return True, pool_id
        seen = visited or set()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM data_pool_items WHERE pool_id = ? AND id = ?",
                (pool_id, row_id),
            ).fetchone()
            if not row:
                return False, None
            val = json.loads(row["value_json"])
            fields = dt_list_fields(conn, pool_id)
            f = _field_by_identifier(fields, member_name)
            if not f:
                if isinstance(val, dict) and member_name in val:
                    return True, val[member_name]
                return False, None

            guard = (row_id, f["id"])
            if guard in seen or (row_id, f["field_key"]) in seen or (row_id, f["name"]) in seen:
                return True, None
            next_seen = seen | {guard, (row_id, f["field_key"]), (row_id, f["name"])}
            ftype = f["field_type"]
            val_dict = val if isinstance(val, dict) else {}

            if ftype == "secret_ref":
                skey = str(val_dict.get(f["field_key"]) or val_dict.get(f["name"]) or "")
                if not skey:
                    return True, ""
                if secrets_map is not None:
                    return True, secrets_map.get(skey, "")
                srow = conn.execute("SELECT value_json, is_secret FROM variables WHERE key = ?", (skey,)).fetchone()
                if not srow:
                    return True, ""
                return True, self._cipher.decrypt(srow["value_json"]) if srow["is_secret"] else json.loads(srow["value_json"])

            if ftype == "link":
                dst_pool_id = str(f["config"].get("target_pool_id") or "")
                link_ids = [
                    r["dst_item_id"]
                    for r in conn.execute(
                        "SELECT dst_item_id FROM data_links WHERE src_item_id = ? AND src_field_id = ? ORDER BY seq ASC",
                        (row_id, f["id"]),
                    ).fetchall()
                ]
                if not link_ids:
                    link_ids = _normalize_link_ids(val_dict.get(f["field_key"]), allow_multiple=True)
                linked_objs: list[Any] = []
                if link_ids:
                    marks = ",".join("?" for _ in link_ids)
                    dst_rows = {
                        r["id"]: r
                        for r in conn.execute(
                            f"SELECT * FROM data_pool_items WHERE id IN ({marks})",
                            link_ids,
                        ).fetchall()
                    }
                    for did in link_ids:
                        dr = dst_rows.get(did)
                        if not dr:
                            continue
                        dval = json.loads(dr["value_json"])
                        if isinstance(dval, dict):
                            linked_objs.append(
                                PoolRowDict(dval, pool_id=dr["pool_id"], row_id=dr["id"], resolver=self.resolve_row_member)
                            )
                        else:
                            linked_objs.append(dval)
                if f["config"].get("allow_multiple"):
                    return True, linked_objs
                return True, (linked_objs[0] if linked_objs else None)

            if ftype in ("lookup", "rollup"):
                pool_row = conn.execute("SELECT * FROM data_pools WHERE id = ?", (pool_id,)).fetchone()
                if not pool_row:
                    return False, None
                if ftype == "lookup":
                    l_fid = str(f["config"].get("link_field_id") or "")
                    t_fid = str(f["config"].get("target_field_id") or "")
                    lf = next((x for x in fields if x["id"] == l_fid), None)
                    if not lf:
                        return True, None
                    _, linked = self.resolve_row_member(pool_id, row_id, lf["field_key"], secrets_map, next_seen)
                    if linked is None:
                        return True, ([] if lf["config"].get("allow_multiple") else None)
                    targets = linked if isinstance(linked, list) else [linked]
                    out = []
                    for tgt in targets:
                        if isinstance(tgt, PoolRowDict):
                            found_t, tval = self.resolve_row_member(tgt._pool_id, tgt._row_id, t_fid, secrets_map, next_seen)
                            if found_t:
                                out.append(tval)
                    return True, (out if lf["config"].get("allow_multiple") else (out[0] if out else None))
                enriched = resolve_pool_rows(conn, dict(pool_row), [self._row_to_item_dict(row)], fields)
                return True, enriched[0].get("resolved", {}).get(f["field_key"])

            return True, val_dict.get(f["field_key"], val_dict.get(f["name"]))

    def create_pool_field(self, pool_id_or_name: str, data: DataFieldCreate) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not row:
                raise KeyError(f"数据表不存在: {pool_id_or_name}")
            return dt_create_field(conn, row["id"], data, now)

    def update_pool_field(self, pool_id_or_name: str, field_id: str, data: DataFieldUpdate) -> Optional[dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not row:
                return None
            return dt_update_field(conn, row["id"], field_id, data, now)

    def delete_pool_field(self, pool_id_or_name: str, field_id: str) -> bool:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not row:
                return False
            return dt_delete_field(conn, row["id"], field_id, now)

    def reorder_pool_fields(self, pool_id_or_name: str, field_ids: list[str]) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not row:
                raise KeyError(f"数据表不存在: {pool_id_or_name}")
            pid = row["id"]
            for idx, fid in enumerate(field_ids):
                conn.execute(
                    "UPDATE data_fields SET order_index = ?, updated_at = ? WHERE pool_id = ? AND id = ?",
                    (idx, now, pid, fid),
                )
            conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (now, pid))
            return dt_list_fields(conn, pid)

    def create_pool_view(self, pool_id_or_name: str, data: DataViewCreate) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not row:
                raise KeyError(f"数据表不存在: {pool_id_or_name}")
            return dt_create_view(conn, row["id"], data, now)

    def update_pool_view(self, pool_id_or_name: str, view_id: str, data: DataViewUpdate) -> Optional[dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not row:
                return None
            return dt_update_view(conn, row["id"], view_id, data, now)

    def delete_pool_view(self, pool_id_or_name: str, view_id: str) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not row:
                return False
            return dt_delete_view(conn, row["id"], view_id)

    def get_link_options(self, pool_id_or_name: str, query: str = "", limit: int = 40) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            pool = conn.execute("SELECT * FROM data_pools WHERE id = ? OR name = ?", (pool_id_or_name, pool_id_or_name)).fetchone()
            if not pool:
                return []
            pid = pool["id"]
            fields = dt_list_fields(conn, pid)
            rows = conn.execute(
                "SELECT id, seq, value_json, raw_text, status FROM data_pool_items WHERE pool_id = ? ORDER BY status, seq LIMIT 300",
                (pid,),
            ).fetchall()
            q = query.strip().casefold()
            out: list[dict[str, Any]] = []
            for r in rows:
                it = {"id": r["id"], "seq": r["seq"], "value": json.loads(r["value_json"]), "raw_text": r["raw_text"], "status": r["status"]}
                label = _item_display_label(it, pool["primary_field_id"] or "", fields)
                if q and q not in label.casefold() and q not in (r["raw_text"] or "").casefold():
                    continue
                out.append({"id": r["id"], "seq": r["seq"], "label": label, "status": r["status"]})
                if len(out) >= limit:
                    break
            return out

    def create_table_template(self, template_key: str) -> dict[str, Any]:
        return build_starter_templates(self, template_key)

    def delete_pool_items(self, pool_id: str, item_ids: list[str]) -> None:
        with self._lock, self._connect() as conn:
            marks = ",".join("?" for _ in item_ids)
            cur = conn.execute(f"DELETE FROM data_pool_items WHERE pool_id = ? AND id IN ({marks})",
                               [pool_id, *item_ids])
            if cur.rowcount != len(item_ids):
                raise ValueError("记录已变更，请刷新后重试")
            conn.execute("UPDATE data_pools SET updated_at = ? WHERE id = ?", (utc_now_iso(), pool_id))

    def delete_pool_item(self, item_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM data_pool_items WHERE id = ?", (item_id,))
            return cur.rowcount > 0

    # ---------- Variables & Secrets Vault ----------
    def list_variables(self, reveal_secrets: bool = False) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM variables ORDER BY is_secret ASC, key ASC").fetchall()
            result = []
            for r in rows:
                is_sec = bool(r["is_secret"])
                if is_sec:
                    val = self._cipher.decrypt(r["value_json"]) if reveal_secrets else "••••••••"
                else:
                    val = json.loads(r["value_json"])
                result.append(
                    {
                        "key": r["key"],
                        "value": val,
                        "description": r["description"] or "",
                        "is_secret": is_sec,
                        "updated_at": r["updated_at"],
                    }
                )
            return result

    def get_all_vars_and_secrets(self) -> tuple[dict[str, Any], dict[str, str]]:
        plain: dict[str, Any] = {}
        sec: dict[str, str] = {}
        for item in self.list_variables(reveal_secrets=True):
            if item["is_secret"]:
                sec[item["key"]] = str(item["value"])
            else:
                plain[item["key"]] = item["value"]
        return plain, sec

    def upsert_variable(self, key: str, value: Any, description: str = "", is_secret: bool = False) -> dict[str, Any]:
        now = utc_now_iso()
        stored = self._cipher.encrypt(str(value)) if is_secret else json.dumps(value, ensure_ascii=False)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO variables (key, value_json, description, is_secret, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    description = excluded.description,
                    is_secret = excluded.is_secret,
                    updated_at = excluded.updated_at
                """,
                (key, stored, description, 1 if is_secret else 0, now),
            )
        return {"key": key, "value": "••••••••" if is_secret else value, "description": description, "is_secret": is_secret, "updated_at": now}

    def delete_variable(self, key: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM variables WHERE key = ?", (key,))
            return cur.rowcount > 0

    # ---------- Image Templates ----------
    def create_template(self, name: str, filename: str, width: int, height: int, source_window: str = "", tags: Optional[list[str]] = None) -> dict[str, Any]:
        tid = new_id("tpl")
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO templates (id, name, filename, width, height, source_window, tags_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tid, name, filename, width, height, source_window, json.dumps(tags or [], ensure_ascii=False), now),
            )
        return self.get_template(tid)  # type: ignore

    def list_templates(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM templates ORDER BY created_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
                out.append(d)
            return out

    def get_template(self, template_id: str) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM templates WHERE id = ?", (template_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
            return d

    def delete_template(self, template_id: str) -> Optional[str]:
        tpl = self.get_template(template_id)
        if not tpl:
            return None
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM templates WHERE id = ?", (template_id,))
        return tpl["filename"]

    # ---------- Global Config ----------
    def _encrypt_network_secrets(self, data: dict) -> None:
        for name in NETWORK_SECRETS:
            value = data.pop(name, "")
            if value:
                data[name + "_enc"] = self._cipher.encrypt(value)

    def get_global_config(self) -> GlobalConfig:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value_text FROM global_config WHERE key = 'settings'").fetchone()
            if not row:
                return GlobalConfig()
            raw = json.loads(row["value_text"])
            for name in ("ai_api_key", *NETWORK_SECRETS):
                if raw.get(name + "_enc"):
                    raw[name] = self._cipher.decrypt(raw.pop(name + "_enc"))
            return GlobalConfig(**raw)

    def save_global_config(self, cfg: GlobalConfig) -> GlobalConfig:
        data = cfg.model_dump()
        self._encrypt_network_secrets(data)
        api_key = data.pop("ai_api_key", "")
        if api_key and not api_key.startswith("••••"):
            data["ai_api_key_enc"] = self._cipher.encrypt(api_key)
        else:
            existing = self.get_global_config()
            if existing.ai_api_key:
                data["ai_api_key_enc"] = self._cipher.encrypt(existing.ai_api_key)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO global_config (key, value_text) VALUES ('settings', ?)
                ON CONFLICT(key) DO UPDATE SET value_text = excluded.value_text
                """,
                (json.dumps(data, ensure_ascii=False),),
            )
        return self.get_global_config()

    # ---------- Param Presets (子流程传参预设，跨主流程复用) ----------
    @staticmethod
    def _row_to_preset(row: sqlite3.Row) -> ParamPreset:
        return ParamPreset(
            id=row["id"],
            name=row["name"] or "",
            description=row["description"] or "",
            target_workflow_id=row["target_workflow_id"] or "",
            values=json.loads(row["values_json"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_param_presets(self, target_workflow_id: Optional[str] = None) -> list[ParamPreset]:
        with self._lock, self._connect() as conn:
            if target_workflow_id:
                rows = conn.execute(
                    "SELECT * FROM param_presets WHERE target_workflow_id IN ('', ?) ORDER BY updated_at DESC",
                    (target_workflow_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM param_presets ORDER BY updated_at DESC").fetchall()
            return [self._row_to_preset(r) for r in rows]

    def get_param_preset(self, preset_id: str) -> Optional[ParamPreset]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM param_presets WHERE id = ?", (preset_id,)).fetchone()
            return self._row_to_preset(row) if row else None

    def create_param_preset(self, data: ParamPresetCreate) -> ParamPreset:
        now = utc_now_iso()
        pid = new_id("preset")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO param_presets (id, name, description, target_workflow_id, values_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    data.name.strip() or "未命名预设",
                    data.description,
                    data.target_workflow_id,
                    json.dumps(data.values, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_param_preset(pid)  # type: ignore

    def update_param_preset(self, preset_id: str, data: ParamPresetUpdate) -> Optional[ParamPreset]:
        existing = self.get_param_preset(preset_id)
        if not existing:
            return None
        merged = existing.model_dump()
        merged.update(data.model_dump(exclude_unset=True))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE param_presets SET name = ?, description = ?, target_workflow_id = ?, values_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    merged["description"],
                    merged["target_workflow_id"],
                    json.dumps(merged["values"], ensure_ascii=False),
                    utc_now_iso(),
                    preset_id,
                ),
            )
        return self.get_param_preset(preset_id)

    def delete_param_preset(self, preset_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM param_presets WHERE id = ?", (preset_id,))
            return cur.rowcount > 0


db = Database()
