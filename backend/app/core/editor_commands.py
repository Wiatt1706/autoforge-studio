"""Translate requests into bounded, side-effect-free editor commands."""
from decimal import Decimal
import json
import re
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


class EditorContext(BaseModel):
    types: list[Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_]{1,64}$")]] = Field(max_length=10000)
    selected: int = Field(default=0, ge=0, strict=True)


SIMPLE = {
    "定位": "select", "跳到": "select", "跳转到": "select", "切换到": "select", "选中": "select", "查看": "select",
    "展开": "expand", "折叠": "collapse", "收起": "collapse",
    "启用": "enable", "禁用": "disable", "停用": "disable",
    "删除": "delete", "移除": "delete", "复制": "duplicate",
    "设置断点": "break", "打断点": "break", "加断点": "break", "添加断点": "break", "去掉断点": "unbreak", "取消断点": "unbreak", "清除断点": "unbreak",
}
LIMITS = {"wait": 60000, "times": 500, "retry": 20, "insertWait": 60000}
TEXT = {"rename": 100, "text": 1000, "log": 1000, "insertLog": 1000}
MOVES = {"before", "after"}
GLOBAL = {"undo", "redo", "expandAll", "collapseAll", "unbreakAll", "listBreaks", "listDisabled", "listWaits"}
TARGET = r"(?:第?\s*\d+\s*(?:行|步)|当前(?:步骤|步|行)?|选中(?:的步骤|行)?|这(?:一)?步|它|上一步|下一步|最后一步)"
SYSTEM = (
    '将编辑请求转换为JSON {"commands":[["break",2],["wait",3,1500]]}。行号从1开始，'
    '所有行号按操作前的顺序。selected=0表示未选中。禁止执行、编写代码、猜测。'
    '只允许以下命令。无参数：' + ','.join(sorted(GLOBAL)) +
    '。仅行号：' + ','.join(sorted(set(SIMPLE.values()))) +
    '。行号及整数：wait固定等待毫秒,times循环次数,retry重试次数,insertWait在其后加等待毫秒,'
    'before移至目标行之前,after移至目标行之后。行号及字符串：rename改名,text修改输入内容,'
    'log修改日志,insertLog在其后加日志。操作不明确、目标不存在或不支持时只返回{"question":"问题"}。'
)


def _line(ref: str, ctx: EditorContext) -> int:
    digits = re.search(r"\d+", ref)
    if digits:
        return int(digits[0])
    if ref == "最后一步":
        return len(ctx.types)
    if not ctx.selected:
        raise ValueError("请先选中步骤，或在指令中指定行号")
    return ctx.selected + {"上一步": -1, "下一步": 1}.get(ref, 0)


def _local(part: str, ctx: EditorContext):
    part = {
        "go to step 1": "定位第1行", "collapse all": "全部折叠", "list breakpoints": "列出所有断点",
        "add breakpoint": "当前步骤设置断点", "insert a 2 second wait": "当前步骤后插入等待2秒",
    }.get(part.lower(), part)
    part = re.sub(r"^(?:(?:请|帮我|麻烦|再|然后|并且|并)\s*)+", "", part.strip().rstrip("。"))
    part = re.sub(r"^(?:把|将|在|给|对|为)\s*", "", part)
    global_op = {"撤销": "undo", "重做": "redo", "全部折叠": "collapseAll", "折叠全部": "collapseAll",
                 "全部展开": "expandAll", "展开全部": "expandAll"}.get(part)
    if global_op:
        return [[global_op]]
    listing = re.fullmatch(r"(?:查看|列出|显示|有哪些|查找)(?:全部|所有)?(断点|禁用|等待)(?:的步骤|步骤)?[？?]?", part)
    if listing:
        return [[{"断点": "listBreaks", "禁用": "listDisabled", "等待": "listWaits"}[listing[1]]]]
    if part in ("清除所有断点", "取消全部断点", "清除全部断点"):
        return [["unbreakAll"]]
    bp = re.fullmatch(rf"(设置|添加|取消|清除|去掉)\s*({TARGET})\s*的?断点", part)
    if bp:
        return [["break" if bp[1] in ("设置", "添加") else "unbreak", _line(bp[2], ctx)]]
    rename = re.fullmatch(rf"(?:重命名|改名)\s*({TARGET})\s*为\s*(.+)", part)
    if rename:
        return [["rename", _line(rename[1], ctx), rename[2]]]
    match = re.fullmatch(rf"({TARGET})\s*(?:移动|移|挪)到\s*({TARGET})\s*(之?前|之?后)(?:面)?", part)
    if match:
        return [["before" if "前" in match[3] else "after", _line(match[1], ctx), _line(match[2], ctx)]]
    match = re.fullmatch(rf"({TARGET})\s*(?:的)?\s*(.*)", part)
    if match:
        line, tail = _line(match[1], ctx), match[2]
        if tail in SIMPLE:
            return [[SIMPLE[tail], line]]
        delay = re.fullmatch(
            r"(后面?(?:插入|加上?|添加)\s*等待|(?:等待(?:时间)?)?(?:修改为|改为|改成|设置为|设为)\s*(?:等待)?)"
            r"\s*(\d{1,6}(?:\.\d{1,3})?)\s*(毫秒|秒|ms|s)", tail)
        if delay:
            ms = Decimal(delay[2]) * (1000 if delay[3] in ("秒", "s") else 1)
            if ms != int(ms):
                raise ValueError("请使用整数毫秒")
            return [["insertWait" if delay[1].startswith("后") else "wait", line, int(ms)]]
        number = re.fullmatch(r"(循环|重复|重试)(?:次数)?(?:改为|改成|设为|设置为)?\s*(\d+)\s*次?", tail)
        if number:
            return [["retry" if number[1] == "重试" else "times", line, int(number[2])]]
        value = re.fullmatch(r"(重命名为?|改名为?|名称改为|输入内容改为|文本改为|日志改为|后(?:插入|添加)日志)[：:]?\s*(.+)", tail)
        if value:
            op = "insertLog" if value[1].startswith("后") else "log" if "日志" in value[1] else "rename" if "名" in value[1] else "text"
            return [[op, line, value[2].strip()]]
    for prefix, op in SIMPLE.items():
        if not part.startswith(prefix):
            continue
        ref = part[len(prefix):].strip()
        span = re.fullmatch(r"第?(\d+)(?:行|步)?\s*[-到至]\s*第?(\d+)(?:行|步)", ref)
        if span:
            start, end = int(span[1]), int(span[2])
            if not 0 <= end - start < 40:
                raise ValueError("请按升序指定最多 40 行")
            return [[op, i] for i in range(start, end + 1)]
        if not ref or re.fullmatch(TARGET, ref):
            return [[op, _line(ref, ctx)]]
    return None


def _validate(commands, size):
    if not isinstance(commands, list) or not 1 <= len(commands) <= 40:
        raise ValueError("一次可处理 1 至 40 个操作")
    for row in commands:
        if not isinstance(row, list) or not row or not isinstance(row[0], str):
            raise ValueError("操作格式错误")
        op = row[0]
        if op in GLOBAL:
            if len(commands) != 1 or len(row) != 1:
                raise ValueError("全局操作请单独提交")
            continue
        if len(row) < 2 or type(row[1]) is not int or not 1 <= row[1] <= size:
            raise ValueError(f"行号超出范围，当前流程有 {size} 步")
        if op in SIMPLE.values() and len(row) == 2:
            continue
        if len(row) == 3:
            arg = row[2]
            if op in TEXT and isinstance(arg, str) and 0 < len(arg.strip()) <= TEXT[op]:
                if "\n" not in arg and "\r" not in arg and "{{" not in arg:
                    continue
            if type(arg) is int:
                if op in LIMITS and (0 if op == "retry" else 1) <= arg <= LIMITS[op]:
                    continue
                if op in MOVES and 1 <= arg <= size and arg != row[1]:
                    continue
        raise ValueError("操作或参数不受支持，请检查时长、次数和文本内容")


def try_local_edits(prompt: str, ctx: EditorContext):
    """Attempt deterministic local command parsing without calling an LLM; returns None if AI is needed."""
    if ctx.selected > len(ctx.types):
        raise ValueError("选中步骤已改变")
    if re.fullmatch(r"(?:请|帮我)?(?:运行|启动|执行)(?:当前|这个|此)?(?:工作流|流程)?[。！]?", prompt):
        raise ValueError("助手只能编辑流程，执行请使用工具栏的运行按钮")
    commands = []
    for part in re.split(r"[；;\n]|[，,](?=\s*(?:然后|再|并|把|将|第|禁用|启用|删除|复制|定位|折叠|展开))", prompt):
        if not part.strip():
            continue
        rows = _local(part, ctx)
        if rows is None:
            return None
        commands.extend(rows)
        if len(commands) > 40:
            raise ValueError("一次最多处理 40 个操作")
    if not commands:
        return None
    _validate(commands, len(ctx.types))
    return {"commands": commands, "source": "local"}


def plan_edits(prompt: str, ctx: EditorContext, ask):
    local_res = try_local_edits(prompt, ctx)
    if local_res is not None:
        return local_res
    if len(ctx.types) > 200:
        raise ValueError("长流程请使用明确行号和操作，例如「禁用第 3 行」")
    payload = json.dumps({"request": prompt, "selected": ctx.selected, "types": ctx.types},
                         ensure_ascii=False, separators=(",", ":"))
    if len(payload) > 6000:
        raise ValueError("流程较长，请使用明确的行号和操作")
    result = ask(payload, system=SYSTEM, expect_json=True, temperature=0, timeout_sec=25, max_tokens=600)
    if not isinstance(result, dict):
        raise ValueError("模型没有返回有效操作")
    if isinstance(result.get("question"), str) and result["question"].strip():
        return {"question": result["question"][:240]}
    commands = result.get("commands")
    _validate(commands, len(ctx.types))
    return {"commands": commands, "source": "ai"}
