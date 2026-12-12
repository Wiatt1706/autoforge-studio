from __future__ import annotations
import json
import re
from typing import Any, Optional
import httpx

from app.core.vision_engine import capture_to_base64_jpeg
from app.database import db


def _extract_json(text: str) -> Any:
    raw = text.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if m:
        raw = m.group(1).strip()
    try:
        return json.loads(raw)
    except Exception:
        # Try finding first { ... } or [ ... ]
        for open_c, close_c in (("{", "}"), ("[", "]")):
            i = raw.find(open_c)
            j = raw.rfind(close_c)
            if i != -1 and j > i:
                try:
                    return json.loads(raw[i : j + 1])
                except Exception:
                    pass
    return raw


class MissingModelConfig(RuntimeError):
    pass


class AIBridge:
    """OpenAI-compatible LLM & Vision bridge for Digital Employee reasoning and visual locating."""

    def __init__(self, base_url: str = "", api_key: str = "", model: str = "", vision_model: str = "") -> None:
        cfg = db.get_global_config()
        self.base_url = (base_url or cfg.ai_base_url or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key or cfg.ai_api_key or ""
        self.model = model or cfg.ai_model or "gpt-4o"
        self.vision_model = vision_model or cfg.ai_vision_model or self.model

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def ask(
        self,
        prompt: str,
        system: str = "你是精准高效的自动化数字员工决策助手，请简洁、准确地回答。",
        model: str = "",
        expect_json: bool = False,
        temperature: float = 0.2,
        timeout_sec: float = 60.0,
        max_tokens: Optional[int] = None,
    ) -> Any:
        if not self.api_key and "localhost" not in self.base_url and "127.0.0.1" not in self.base_url:
            raise MissingModelConfig("尚未配置 AI API Key，请前往「数字员工配置」中填写大模型 Base URL 与 API Key。")

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if expect_json:
            payload["response_format"] = {"type": "json_object"}

        with httpx.Client(timeout=timeout_sec) as client:
            resp = client.post(f"{self.base_url}/chat/completions", headers=self._headers(), json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"AI 接口请求失败 ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return _extract_json(content) if expect_json else content

    def see(
        self,
        prompt: str,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        model: str = "",
        expect_json: bool = False,
        timeout_sec: float = 90.0,
    ) -> dict[str, Any]:
        """Capture current screen/window and ask a Vision LLM to analyze or return target [x, y] coordinates."""
        if not self.api_key and "localhost" not in self.base_url and "127.0.0.1" not in self.base_url:
            raise MissingModelConfig("尚未配置 AI API Key，请前往「数字员工配置」中填写视觉大模型接口。")

        snap = capture_to_base64_jpeg(region=region, window_title=window_title, max_width=1600, quality=85)
        img_w = int(snap["orig_width"] * snap["scale"])
        img_h = int(snap["orig_height"] * snap["scale"])

        sys_hint = (
            f"你正在查看一张尺寸为 {img_w}x{img_h} 像素的桌面截图。"
            "如果用户要求定位某个界面元素以便点击，请返回严格 JSON："
            '{"found": true, "x": 像素X, "y": 像素Y, "reason": "简短说明"}；'
            '如果找不到则返回 {"found": false, "reason": "..."}。'
        )
        messages = [
            {"role": "system", "content": sys_hint},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": snap["data_url"]}},
                ],
            },
        ]

        payload: dict[str, Any] = {
            "model": model or self.vision_model,
            "messages": messages,
            "temperature": 0.1,
        }
        with httpx.Client(timeout=timeout_sec) as client:
            resp = client.post(f"{self.base_url}/chat/completions", headers=self._headers(), json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"视觉大模型请求失败 ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            raw_text = data["choices"][0]["message"]["content"]
            parsed = _extract_json(raw_text)

        result: dict[str, Any] = {"raw": raw_text, "parsed": parsed}
        # Map returned image coordinates back to absolute physical desktop coordinates!
        if isinstance(parsed, dict) and parsed.get("found") and "x" in parsed and "y" in parsed:
            scale = snap["scale"] or 1.0
            abs_x = int(round(float(parsed["x"]) / scale)) + snap["offset_x"]
            abs_y = int(round(float(parsed["y"]) / scale)) + snap["offset_y"]
            result["found"] = True
            result["x"] = abs_x
            result["y"] = abs_y
        else:
            result["found"] = False
        return result
