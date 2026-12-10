"""子流程输入/输出契约语义（单一事实来源）。

运行时（runner）与静态体检（diagnostics）共用本模块，保证「编辑器里提示的」
与「实际执行的」是同一套规则：

- 输入契约：子流程声明 inputs 后，只接收自己声明过的参数（隔离父流程变量），
  未声明的传参会被忽略并告警；必填缺失直接报错；类型按声明做安全转换。
- 输出契约：子流程声明 outputs 后，只有声明过的变量才回写父流程，避免污染父作用域。
- 未声明契约的子流程保持历史行为（全量继承 + 全量回写），保证老流程零改动可用。
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Optional

INPUT_TYPES = ("string", "number", "boolean", "json", "any")

_TYPE_LABELS = {
    "string": "文本",
    "number": "数字",
    "boolean": "布尔",
    "json": "JSON",
    "any": "任意",
}

_TRUE_WORDS = {"true", "1", "yes", "y", "on", "是", "真", "开"}
_FALSE_WORDS = {"false", "0", "no", "n", "off", "否", "假", "关"}


def type_label(type_: str) -> str:
    return _TYPE_LABELS.get((type_ or "any").strip().lower(), "任意")


def is_missing(value: Any) -> bool:
    """None / 空白字符串 视为「未提供」。"""
    return value is None or (isinstance(value, str) and not value.strip())


def _looks_like_template(value: Any) -> bool:
    return isinstance(value, str) and "{{" in value


def coerce_value(key: str, value: Any, type_: str, static: bool = False) -> tuple[Any, str]:
    """按声明类型转换值。返回 (转换后的值, 错误信息)；错误信息为空表示成功。

    static=True 时（编辑器静态体检）跳过含 {{模板}} 的值，因为运行期才能解析。
    """
    t = (type_ or "any").strip().lower()
    if t in ("", "any"):
        return value, ""
    if static and _looks_like_template(value):
        return value, ""

    if t == "string":
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False), ""
        return str(value), ""

    if t == "number":
        if isinstance(value, bool):
            return None, f"参数「{key}」需要数字，收到布尔值 {value!r}"
        if isinstance(value, (int, float)):
            return value, ""
        raw = str(value).strip().replace(",", "")
        try:
            num = float(raw) if ("." in raw or "e" in raw.lower()) else int(raw)
            return num, ""
        except Exception:
            return None, f"参数「{key}」需要数字，收到：{value!r}"

    if t == "boolean":
        if isinstance(value, bool):
            return value, ""
        raw = str(value).strip().lower()
        if raw in _TRUE_WORDS:
            return True, ""
        if raw in _FALSE_WORDS:
            return False, ""
        return None, f"参数「{key}」需要布尔值（是/否），收到：{value!r}"

    if t == "json":
        if isinstance(value, (dict, list)):
            return value, ""
        raw = str(value).strip()
        try:
            return json.loads(raw), ""
        except Exception:
            return None, f"参数「{key}」需要合法 JSON，收到：{value!r}"

    return value, ""


def _iter_specs(declared: Optional[Iterable[Any]]) -> list[Any]:
    return [s for s in (declared or []) if str(getattr(s, "key", "") or "").strip()]


def resolve_inputs(
    declared: Optional[Iterable[Any]],
    provided: Optional[dict[str, Any]],
    static: bool = False,
) -> tuple[dict[str, Any], list[str], list[str]]:
    """按输入契约解析传参。

    返回 (values, errors, extras)：
    - values：已按类型转换的入参（未提供的使用默认值 / None）
    - errors：必填缺失或类型不符的说明（运行时抛错，体检时报错）
    - extras：传了但子流程没声明的参数名（运行时告警并忽略）
    """
    provided = provided if isinstance(provided, dict) else {}
    values: dict[str, Any] = {}
    errors: list[str] = []
    declared_keys: set[str] = set()

    for spec in _iter_specs(declared):
        key = str(spec.key).strip()
        declared_keys.add(key)
        has_default = getattr(spec, "default", None) is not None
        required = bool(getattr(spec, "required", False))

        raw = provided.get(key)
        if is_missing(raw):
            if has_default:
                raw = getattr(spec, "default")
            elif required:
                errors.append(f"缺少必填参数「{key}」")
                continue
            else:
                values[key] = None
                continue

        val, err = coerce_value(key, raw, getattr(spec, "type", "any"), static=static)
        if err:
            errors.append(err)
            continue
        values[key] = val

    extras = [str(k) for k in provided.keys() if str(k) not in declared_keys]
    return values, errors, extras


def collect_outputs(declared: Optional[Iterable[Any]], sub_vars: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """按输出契约收集子流程返回值。

    优先取子流程顶层变量，其次取 `out` 命名空间（子流程可用 set_var 写 out.xxx）。
    返回 (values, missing_keys)。
    """
    values: dict[str, Any] = {}
    missing: list[str] = []
    out_ns = sub_vars.get("out") if isinstance(sub_vars.get("out"), dict) else {}

    for spec in _iter_specs(declared):
        key = str(spec.key).strip()
        if key in sub_vars:
            values[key] = sub_vars[key]
        elif key in out_ns:
            values[key] = out_ns[key]
        else:
            missing.append(key)
    return values, missing


def parse_args(raw: Any) -> tuple[Optional[dict[str, Any]], str]:
    """把步骤里的传参（JSON 字符串或对象）解析成 dict。返回 (dict 或 None, 错误信息)。"""
    if raw is None:
        return {}, ""
    if isinstance(raw, dict):
        return dict(raw), ""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}, ""
        try:
            parsed = json.loads(text)
        except Exception as e:
            return None, f"传参 JSON 解析失败：{e}"
        if not isinstance(parsed, dict):
            return None, "传参必须是 JSON 对象（形如 {\"key\": \"值\"}）"
        return parsed, ""
    return None, "传参格式不支持（应为 JSON 对象）"
