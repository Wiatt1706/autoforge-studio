"""Tiny offline nearest-example classifier for selecting a single, reviewed coaching hint.

The fitted index contains only synthetic examples. User instructions, screenshots and
tool results are never retained here. A match cannot execute or authorize a tool.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from math import log, sqrt
import re
import unicodedata


@dataclass(frozen=True)
class Lesson:
    intent: str
    examples: tuple[str, ...]
    planning: str
    action: str = ""


LESSONS = (
    Lesson("preview", (
        "只演练操作流程看看效果", "模拟预演不要执行", "检查工作流有没有风险", "preview workflow without running",
        "先模拟检查流程步骤", "试跑一下有哪些步骤会改数据", "让我看看自动化会做哪些事", "正式跑之前先模拟一遍",
        "dry run this automation", "show what would change",
    ),
        "仅预演时，找到对应流程后用 run_workflow_dry_run 检查并区分潜在影响与实际结果。不要启动录制或产生写入。"),
    Lesson("record", (
        "教你录制我的操作", "录制一次后反复运行", "开始记录我操作电脑的过程", "record my desktop actions",
        "我来做一遍你跟着学", "把我接下来点的那些步骤录下来", "记下我的鼠标和键盘动作", "开始捕捉操作步骤",
        "learn from my demonstration", "capture my clicks",
    ),
        "先区分询问方法与明确录制指令。仅在明确要求时开始或停止录制，停止后检查可变输入和验证条件。"),
    Lesson("schedule", (
        "每天定时执行报表流程", "设置工作日自动运行", "每周一早上重复执行", "schedule a daily report",
        "到点自动跑一次", "周一到周五定时启动", "隔两个小时帮我跑一遍", "每天下班前自动同步",
        "run each morning", "repeat every two hours",
    ),
        "先识别目标流程、时区与频次，缺少关键条件时询问。区分计划草案、已启用计划和立即运行，勿重复创建。"),
    Lesson("diagnose", (
        "分析失败原因", "优化运行速度和耗时", "为什么工作流一直出错", "diagnose slow workflow failures",
        "上次为什么没跑完", "找出最慢的那一步", "查一下报错的原因", "排查最近几次执行超时",
        "what went wrong last time", "find the bottleneck",
    ),
        "先用 get_run_report 或 analyze_workflow_metrics 核对样本，指出具体失败步骤。没有证据时保留假设，先提修改建议。"),
    Lesson("lookup", (
        "搜索商品并筛选结果", "在网页搜索订单号", "查找订单并读取状态", "search and filter the results",
        "按编号把那条数据找出来", "筛出符合条件的记录", "到网站里查快递单号", "检索客户资料",
        "look up a tracking number", "find the matching row",
    ),
        "优先复用现有页面的可见搜索框，用变量表示查询值。区分未加载、空列表和唯一匹配。",
        "确认搜索框及当前值，输入一次后重新观察。按目标编号核对结果，避免把同名的第一行当成目标。"),
    Lesson("deduplicate", (
        "多维表去重后写入", "同步订单到数据池避免重复", "按唯一编号判重", "deduplicate records before inserting",
        "相同的订单只保留一条", "已经有的行就跳过", "导入之前先查重", "只追加原表没有的编号",
        "ignore existing entries", "remove duplicate rows",
    ),
        "把唯一业务编号作为查询条件，写前判重。先验证字段映射，已有记录不要再次追加。",
        "对有权访问的目标表先按唯一编号核对，已存在则跳过。结果不明确时暂停核对，禁止重复追加。"),
    Lesson("submit", (
        "填写表单并提交", "提交后确认成功回执", "保存记录后核对结果", "verify submission receipt",
        "填好以后点确定再看回执", "保存完确认是不是真的写入了", "核对表单再点发送", "确认操作是否生效",
        "check whether the form was saved", "verify the confirmation message",
    ),
        "将填写、提交和验证回执拆开，明确成功条件。提交后状态不明应由人工核对，不应自动从头重试。",
        "执行前核对对象和已填值。提交后查找与本次对象对应的成功回执，缺少确认时如实报告，勿再次提交。"),
    Lesson("handoff", (
        "需要人工接管登录", "手机协助处理弹窗", "等待人工确认后继续", "request human assistance",
        "这一步留给我操作", "碰到验证码就喊我", "先暂停等我来接手", "发到手机上让我确认",
        "pause for my approval", "let me take over",
    ),
        "遇到需要用户操作的步骤，明确说明等待条件和交还后需复查的状态。",
        "只在有权限时请求人工协助，交还后重新观察。无法确认时停止，不能将发出协助请求当作完成。"),
)

# Articles and connectors must not count as independent evidence for an intent.
_STOP_WORDS = frozenset(("a", "and", "before", "for", "from", "in", "me", "my", "the", "this", "to", "without"))
_FILLERS = re.compile(r"帮我|给我|一下|请你|能不能|麻烦你|可不可以")
_NEGATION = re.compile(
    r"不要|不想|不需要|不用|请勿|禁止|(?:^|[\s，。请你先])别|取消|停止"
    r"|\b(?:no|not|don['’]t|never|skip|cancel|stop|without)\b", re.IGNORECASE
)
_MIN_SCORE = .34


def _features(text: str) -> set[str]:
    # Chinese bigrams work without a word-segmentation dependency.
    words = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", _FILLERS.sub(" ", text.lower()))
    return {unit for word in words if word not in _STOP_WORDS for unit in (
        (word,) if word.isascii() else (word[i:i + 2] for i in range(len(word) - 1))
    )}


def _normalize(tokens: set[str], weights: dict[str, float]) -> dict[str, float]:
    norm = sqrt(sum(weights.get(token, 1.0) ** 2 for token in tokens)) or 1
    return {token: weights[token] / norm for token in tokens if token in weights}


@lru_cache(maxsize=1)
def _fit():
    samples = [(lesson, _features(unicodedata.normalize("NFKC", example)))
               for lesson in LESSONS for example in lesson.examples]
    counts = Counter(term for _, terms in samples for term in terms)
    weights = {term: 1 + log((len(samples) + 1) / (count + 1)) for term, count in counts.items()}
    return weights, [(lesson, _normalize(tokens, weights)) for lesson, tokens in samples]


def classify(text: str) -> Lesson | None:
    if not text or len(text) > 1024:
        return None  # A truncated instruction could omit a correction or refusal.
    # Preserve "preview ... without running", but never use the negated part
    # as positive evidence. A hint is optional, even for explicit stop requests.
    text = unicodedata.normalize("NFKC", text)
    negation = _NEGATION.search(text)
    if negation:
        text = text[:negation.start()]
        if not text:
            return None
    weights, samples = _fit()
    query = _normalize(_features(text), weights)
    scores: dict[Lesson, float] = {}
    for lesson, vector in samples:
        overlap = query.keys() & vector.keys()
        if len(overlap) >= 2:
            score = sum(query[token] * vector[token] for token in overlap)
            scores[lesson] = max(scores.get(lesson, 0.0), score)
    ranked = sorted(scores, key=scores.get, reverse=True)
    if not ranked or scores[ranked[0]] < _MIN_SCORE:
        return None
    if negation and ranked[0].intent != "preview":
        return None
    if len(ranked) > 1:
        second = scores[ranked[1]]
        if second >= _MIN_SCORE or scores[ranked[0]] - second < .06:
            return None
    return ranked[0]


def coach_prompt(text: str, scope: str) -> str:
    if scope not in ("architect", "web", "desktop"):
        return ""
    lesson = classify(text)
    if not lesson:
        return ""
    hint = lesson.planning if scope == "architect" else lesson.action
    return "\n操作参考（以用户明确请求、当前观察和现有工具权限为准）：" + hint if hint else ""
