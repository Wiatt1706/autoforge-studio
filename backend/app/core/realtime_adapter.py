"""Bidirectional Realtime Multimodal WebSocket adapters (OpenAI Realtime & Gemini Live) with throttled DXGI frame streaming."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlparse

from app.core.live_session import (
    PragmaticLiveSession,
    RealtimeBridgeConfig,
    match_voice_control_command,
    register_realtime_adapter,
)
from app.core.mcp_server import MCP_TOOLS, RunfoldMCPServer
from app.database import db

logger = logging.getLogger(__name__)

_SYSTEM_INSTRUCTION = (
    "You are Runfold Jarvis, a practical desktop and browser assistant. "
    "Use Runfold's registered tools cleanly: inspect active UI controls first with "
    "`runfold_observe_desktop` or `runfold_context_snapshot`, execute safe direct tasks via "
    "`runfold_execute_now`, and keep replies concise in the user's language."
)


_GEMINI_ALLOWED_SCHEMA_KEYS = frozenset({
    "anyOf",
    "default",
    "description",
    "enum",
    "example",
    "format",
    "items",
    "maxItems",
    "maxLength",
    "maxProperties",
    "maximum",
    "minItems",
    "minLength",
    "minProperties",
    "minimum",
    "nullable",
    "pattern",
    "properties",
    "propertyOrdering",
    "required",
    "title",
    "type",
})


def sanitize_gemini_schema(node: Any) -> Any:
    """Strip JSON Schema keywords rejected by Gemini FunctionDeclaration.parameters."""
    if not isinstance(node, dict):
        return node
    cleaned: dict[str, Any] = {}
    for key, val in node.items():
        if key == "oneOf" and "anyOf" not in node and isinstance(val, list):
            cleaned["anyOf"] = [sanitize_gemini_schema(item) for item in val]
            continue
        if key not in _GEMINI_ALLOWED_SCHEMA_KEYS:
            continue
        if key == "type" and isinstance(val, list):
            non_null = [str(item) for item in val if item != "null"]
            if len(non_null) == 1:
                cleaned["type"] = non_null[0]
            if "null" in val:
                cleaned["nullable"] = True
        elif key == "properties" and isinstance(val, dict):
            cleaned["properties"] = {
                str(prop_name): sanitize_gemini_schema(prop_schema)
                for prop_name, prop_schema in val.items()
            }
        elif key == "items":
            if isinstance(val, list):
                cleaned["items"] = [sanitize_gemini_schema(item) for item in val]
            else:
                cleaned["items"] = sanitize_gemini_schema(val)
        elif key == "anyOf" and isinstance(val, list):
            cleaned["anyOf"] = [sanitize_gemini_schema(item) for item in val]
        else:
            cleaned[key] = val
    if not cleaned:
        return {"type": "object", "properties": {}}
    return cleaned


def mcp_tools_to_gemini_live(tools: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    decls = []
    for t in (tools or MCP_TOOLS):
        raw_schema = dict(t.get("inputSchema") or {"type": "object", "properties": {}})
        decls.append({
            "name": t["name"],
            "description": t.get("description", ""),
            "parameters": sanitize_gemini_schema(raw_schema),
        })
    return [{"functionDeclarations": decls}]


def mcp_tools_to_openai_realtime(tools: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    out = []
    for t in (tools or MCP_TOOLS):
        out.append({
            "type": "function",
            "name": t["name"],
            "description": t.get("description", ""),
            "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
        })
    return out


def build_gemini_setup(model: str, tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    norm_model = model if model.startswith("models/") else f"models/{model}"
    return {
        "setup": {
            "model": norm_model,
            "generationConfig": {
                "responseModalities": ["TEXT"],
            },
            "systemInstruction": {"parts": [{"text": _SYSTEM_INSTRUCTION}]},
            "inputAudioTranscription": {},
            "tools": mcp_tools_to_gemini_live(tools),
        }
    }


def build_gemini_audio_chunk(pcm16_le: bytes, sample_rate: int = 16000) -> dict[str, Any]:
    return {
        "realtimeInput": {
            "audio": {
                "mimeType": f"audio/pcm;rate={sample_rate}",
                "data": base64.b64encode(pcm16_le).decode("ascii"),
            }
        }
    }


def build_gemini_video_chunk(jpeg_data_url_or_b64: str) -> dict[str, Any]:
    raw_b64 = (
        jpeg_data_url_or_b64.split(",", 1)[1]
        if jpeg_data_url_or_b64.startswith("data:") and "," in jpeg_data_url_or_b64
        else jpeg_data_url_or_b64
    )
    return {
        "realtimeInput": {
            "video": {
                "mimeType": "image/jpeg",
                "data": raw_b64,
            }
        }
    }


def build_gemini_text_chunk(text: str) -> dict[str, Any]:
    return {"realtimeInput": {"text": text}}


def build_openai_session_update(tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "type": "session.update",
        "session": {
            "modalities": ["text"],
            "instructions": _SYSTEM_INSTRUCTION,
            "input_audio_format": "pcm16",
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.5,
                "prefix_padding_ms": 200,
                "silence_duration_ms": 480,
            },
            "tools": mcp_tools_to_openai_realtime(tools),
            "tool_choice": "auto",
        },
    }


def build_openai_audio_chunk(pcm16_le: bytes) -> dict[str, Any]:
    return {
        "type": "input_audio_buffer.append",
        "audio": base64.b64encode(pcm16_le).decode("ascii"),
    }


def build_openai_image_item(data_url: str) -> dict[str, Any]:
    return {
        "type": "conversation.item.create",
        "item": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_image", "image_url": data_url}],
        },
    }


def resolve_realtime_ws_endpoint(cfg: Any, provider: str, model: str) -> tuple[str, dict[str, str]]:
    api_key = (getattr(cfg, "ai_api_key", "") or "").strip()
    base_url = (getattr(cfg, "ai_base_url", "") or "https://api.openai.com/v1").strip()
    if provider == "gemini_live":
        chosen = model or "gemini-2.5-flash-native-audio-preview-12-2025"
        ws_url = (
            "wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        )
        headers = {"x-goog-api-key": api_key} if api_key else {}
        return f"{ws_url}?key={api_key}" if api_key else ws_url, headers

    chosen = model or getattr(cfg, "ai_model", "") or "gpt-realtime"
    parsed = urlparse(base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    netloc = parsed.netloc or "api.openai.com"
    base_path = parsed.path.rstrip("/")
    if not base_path.endswith("/v1"):
        base_path = f"{base_path}/v1"
    ws_url = f"{scheme}://{netloc}{base_path}/realtime?model={chosen}"
    headers = {"Authorization": f"Bearer {api_key}", "OpenAI-Beta": "realtime=v1"} if api_key else {}
    return ws_url, headers


def capture_throttled_dirty_frame(last_dhash: Optional[int], min_hamming: int = 2, max_width: int = 1024, quality: int = 65) -> tuple[bool, int, Optional[str]]:
    """Capture screen only when desktop perceptual dHash shifts cleanly."""
    if os.environ.get("RUNFOLD_DISABLE_NATIVE") != "1":
        try:
            import runfold_native

            fn = getattr(runfold_native, "capture_dirty_jpeg", None)
            if fn is not None:
                return fn(last_dhash if last_dhash is None else int(last_dhash), int(min_hamming), int(max_width), int(quality))
        except Exception as exc:
            logger.debug("Rust dirty frame capture fallback to Python: %s", exc)
    from app.core.vision_engine import capture_to_base64_jpeg

    shot = capture_to_base64_jpeg(max_width=max_width, quality=quality)
    next_hash = 1 if last_dhash is None else (last_dhash + 1)
    return True, next_hash, shot.get("data_url")


class BidirectionalRealtimeSession:
    """Full-duplex Realtime WebSocket session with automatic graceful downgrade to Pragmatic mode."""

    def __init__(
        self,
        bridge_cfg: RealtimeBridgeConfig,
        *,
        fallback: Optional[PragmaticLiveSession] = None,
        mcp_server: Optional[RunfoldMCPServer] = None,
        ws_connector: Optional[Any] = None,
    ) -> None:
        self._cfg = bridge_cfg
        self._provider = bridge_cfg.provider
        self._fallback = fallback or PragmaticLiveSession()
        self._mcp = mcp_server or RunfoldMCPServer(read_only=False)
        self._ws_connector = ws_connector
        self._ws: Any = None
        self._recv_task: Optional[asyncio.Task[Any]] = None
        self._frame_task: Optional[asyncio.Task[Any]] = None
        self._emit_fn: Optional[Callable[[dict[str, Any]], Awaitable[None]]] = None
        self._connected = False
        self._downgraded = False
        self._last_dhash: Optional[int] = None
        self._reply_acc: list[str] = []
        self._tool_trace: list[dict[str, Any]] = []
        self.context = self._fallback.context

    @property
    def mode(self) -> str:
        return "pragmatic" if self._downgraded else self._provider

    @property
    def vad_backend(self) -> str:
        return self._fallback.vad_backend

    def update_context(self, **kwargs: Any) -> None:
        self._fallback.update_context(**kwargs)
        self.context = self._fallback.context

    def configure_vad(self, **kwargs: Any) -> None:
        self._fallback.configure_vad(**kwargs)

    def push_pcm16(self, pcm16_le: bytes) -> list[dict[str, Any]]:
        return self._fallback.push_pcm16(pcm16_le)

    async def push_pcm16_streaming(self, pcm16_le: bytes) -> list[dict[str, Any]]:
        if self._connected and self._ws is not None and not self._downgraded:
            try:
                payload = (
                    build_gemini_audio_chunk(pcm16_le)
                    if self._provider == "gemini_live"
                    else build_openai_audio_chunk(pcm16_le)
                )
                await self._ws.send(json.dumps(payload))
                return []
            except Exception as exc:
                await self._downgrade(f"实时音频推送中断，已自动切换至务实模式：{str(exc)[:100]}")
        return await self._fallback.push_pcm16_streaming(pcm16_le)

    def flush_audio(self) -> list[dict[str, Any]]:
        return self._fallback.flush_audio()

    async def process_utterance_wav(self, wav_bytes: bytes, *, duration_ms: int = 0) -> list[dict[str, Any]]:
        return await self._fallback.process_utterance_wav(wav_bytes, duration_ms=duration_ms)

    async def process_text(self, text: str) -> list[dict[str, Any]]:
        cmd = match_voice_control_command(text)
        if cmd == "stop":
            return [self._fallback._execute_control("stop")]
        if self._connected and self._ws is not None and not self._downgraded:
            try:
                self._reply_acc.clear()
                self._tool_trace.clear()
                if self._provider == "gemini_live":
                    await self._ws.send(json.dumps(build_gemini_text_chunk(text)))
                else:
                    await self._ws.send(json.dumps({
                        "type": "conversation.item.create",
                        "item": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": text}],
                        },
                    }))
                    await self._ws.send(json.dumps({"type": "response.create"}))
                return []
            except Exception as exc:
                await self._downgrade(f"实时通道发送失败，已自动降级至务实模式：{str(exc)[:100]}")
        return await self._fallback.process_text(text)

    async def interrupt(self) -> dict[str, Any]:
        if self._connected and self._ws is not None and not self._downgraded and self._provider == "openai_realtime":
            with contextlib.suppress(Exception):
                await self._ws.send(json.dumps({"type": "response.cancel"}))
        return await self._fallback.interrupt()

    async def start(self, emit_fn: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._emit_fn = emit_fn
        cfg = db.get_global_config()
        api_key = (getattr(cfg, "ai_api_key", "") or "").strip()
        if not api_key and self._ws_connector is None:
            await self._downgrade("尚未配置 API Key，已平滑使用低成本务实语音模式。")
            return
        model = self._cfg.model or getattr(cfg, "ai_realtime_model", "") or ""
        ws_url, headers = resolve_realtime_ws_endpoint(cfg, self._provider, model)
        try:
            if self._ws_connector is not None:
                self._ws = await self._ws_connector(ws_url, headers)
            else:
                import websockets

                self._ws = await websockets.connect(ws_url, additional_headers=headers, open_timeout=8)
            self._connected = True
            if self._provider == "gemini_live":
                chosen = model or "gemini-2.5-flash-native-audio-preview-12-2025"
                await self._ws.send(json.dumps(build_gemini_setup(chosen)))
            else:
                await self._ws.send(json.dumps(build_openai_session_update()))

            self._recv_task = asyncio.create_task(self._receive_loop())
            fps = max(0, min(10, int(self._cfg.send_screen_fps or getattr(cfg, "ai_realtime_fps", 0) or 0)))
            if fps > 0:
                self._frame_task = asyncio.create_task(self._screen_frame_loop(fps))
        except Exception as exc:
            await self._downgrade(f"实时多模态握手未成功，已自动回退至务实模式：{str(exc)[:100]}")

    async def _downgrade(self, notice: str) -> None:
        self._downgraded = True
        self._connected = False
        if self._emit_fn is not None:
            with contextlib.suppress(Exception):
                await self._emit_fn({"type": "notice", "message": notice, **self.snapshot()})

    async def _emit(self, payload: dict[str, Any]) -> None:
        if self._emit_fn is not None:
            await self._emit_fn(payload)

    async def _screen_frame_loop(self, fps: int) -> None:
        interval = 1.0 / float(max(1, min(10, fps)))
        while self._connected and self._ws is not None and not self._downgraded:
            await asyncio.sleep(interval)
            if not self._connected or self._downgraded:
                break
            try:
                changed, cur_hash, data_url = await asyncio.to_thread(
                    capture_throttled_dirty_frame, self._last_dhash, 2, 1024, 65
                )
                self._last_dhash = cur_hash
                if changed and data_url:
                    payload = (
                        build_gemini_video_chunk(data_url)
                        if self._provider == "gemini_live"
                        else build_openai_image_item(data_url)
                    )
                    await self._ws.send(json.dumps(payload))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Dirty screen stream skipped frame: %s", exc)

    async def _execute_mcp_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        out, is_err = await asyncio.to_thread(self._mcp.call_tool, name, arguments)
        self._tool_trace.append({"tool": name, "ok": not is_err})
        if not out:
            return {"ok": not is_err, "error": "empty tool response"} if is_err else {"ok": True}
        return out

    async def _emit_turn_result(self) -> None:
        reply = "".join(self._reply_acc).strip()
        self._reply_acc.clear()
        trace = list(self._tool_trace)
        self._tool_trace.clear()
        await self._emit({
            "type": "result",
            "source": "ai",
            "reply": reply,
            "workflow": None,
            "tool_trace": trace,
            "artifacts": {
                "created_tables": [],
                "updated_tables": [],
                "created_workflows": [],
                "created_schedules": [],
                "planned_schedules": [],
            },
        })

    async def _handle_upstream_message(self, raw: str) -> None:
        msg = json.loads(raw)
        if not isinstance(msg, dict):
            return
        if self._provider == "gemini_live":
            await self._handle_gemini_message(msg)
        else:
            await self._handle_openai_message(msg)

    async def _handle_gemini_message(self, msg: dict[str, Any]) -> None:
        err = msg.get("error")
        if isinstance(err, dict) and err.get("message"):
            await self._emit({"type": "notice", "message": f"Gemini Live 提示：{str(err['message'])[:140]}"})
        sc = msg.get("serverContent")
        if isinstance(sc, dict):
            if sc.get("interrupted"):
                self._reply_acc.clear()
                await self._emit({"type": "speech_start", "rms": 0.1})
            it = sc.get("inputTranscription")
            if isinstance(it, dict) and it.get("text"):
                txt = str(it["text"]).strip()
                await self._emit({"type": "partial_transcript", "text": txt})
                if match_voice_control_command(txt) == "stop":
                    ctrl = self._fallback._execute_control("stop")
                    await self._emit(ctrl)
            mt = sc.get("modelTurn")
            saw_text_part = False
            if isinstance(mt, dict):
                for part in (mt.get("parts") or []):
                    if not isinstance(part, dict):
                        continue
                    if part.get("text") and not part.get("thought"):
                        saw_text_part = True
                        delta = str(part["text"])
                        self._reply_acc.append(delta)
                        await self._emit({"type": "partial_reply", "text": "".join(self._reply_acc)})
                    inline = part.get("inlineData")
                    if isinstance(inline, dict):
                        mime = str(inline.get("mimeType") or "")
                        data = str(inline.get("data") or "")
                        if mime.startswith("audio/") and data:
                            await self._emit({"type": "audio_delta", "mime_type": mime, "data": data})
            ot = sc.get("outputTranscription")
            if not saw_text_part and isinstance(ot, dict) and ot.get("text"):
                delta = str(ot["text"])
                self._reply_acc.append(delta)
                await self._emit({"type": "partial_reply", "text": "".join(self._reply_acc)})
            if sc.get("turnComplete") and self._reply_acc:
                await self._emit_turn_result()
        tc = msg.get("toolCall")
        if isinstance(tc, dict):
            responses = []
            for fc in (tc.get("functionCalls") or []):
                if not isinstance(fc, dict):
                    continue
                fc_id = str(fc.get("id") or "")
                fc_name = str(fc.get("name") or "")
                fc_args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                out = await self._execute_mcp_tool(fc_name, fc_args)
                responses.append({"id": fc_id, "name": fc_name, "response": out})
            if responses and self._ws is not None:
                await self._ws.send(json.dumps({"toolResponse": {"functionResponses": responses}}))

    async def _handle_openai_message(self, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("type") or "")
        if mtype == "error":
            err = msg.get("error") if isinstance(msg.get("error"), dict) else {}
            if err.get("message"):
                await self._emit({"type": "notice", "message": f"Realtime 提示：{str(err['message'])[:140]}"})
        elif mtype == "input_audio_buffer.speech_started":
            self._reply_acc.clear()
            await self._emit({"type": "speech_start", "rms": 0.1})
        elif mtype == "conversation.item.input_audio_transcription.completed":
            txt = str(msg.get("transcript") or "").strip()
            if txt:
                await self._emit({"type": "transcript", "text": txt})
                if match_voice_control_command(txt) == "stop":
                    await self._emit(self._fallback._execute_control("stop"))
        elif mtype in ("response.text.delta", "response.audio_transcript.delta"):
            delta = str(msg.get("delta") or "")
            if delta:
                self._reply_acc.append(delta)
                await self._emit({"type": "partial_reply", "text": "".join(self._reply_acc)})
        elif mtype == "response.audio.delta":
            delta = str(msg.get("delta") or "")
            if delta:
                await self._emit({
                    "type": "audio_delta",
                    "mime_type": "audio/pcm;rate=24000",
                    "data": delta,
                })
        elif mtype == "response.function_call_arguments.done":
            call_id = str(msg.get("call_id") or "")
            name = str(msg.get("name") or "")
            try:
                args = json.loads(str(msg.get("arguments") or "{}"))
            except ValueError:
                args = {}
            out = await self._execute_mcp_tool(name, args if isinstance(args, dict) else {})
            if self._ws is not None:
                await self._ws.send(json.dumps({
                    "type": "conversation.item.create",
                    "item": {
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": json.dumps(out, ensure_ascii=False, default=str),
                    },
                }))
                await self._ws.send(json.dumps({"type": "response.create"}))
        elif mtype == "response.done" and self._reply_acc:
            await self._emit_turn_result()

    async def _receive_loop(self) -> None:
        try:
            async for raw in self._ws:
                await self._handle_upstream_message(str(raw))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._downgrade(f"实时多模态连接已关闭：{str(exc)[:100]}")

    async def close(self) -> None:
        self._connected = False
        for task in (self._frame_task, self._recv_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._ws = None

    def snapshot(self) -> dict[str, Any]:
        snap = self._fallback.snapshot()
        snap.update({
            "mode": self.mode,
            "provider": self._provider,
            "connected": self._connected,
            "downgraded": self._downgraded,
        })
        return snap


def register_builtin_realtime_adapters() -> None:
    for name in ("openai_realtime", "gemini_live"):
        register_realtime_adapter(
            name,
            lambda cfg, kwargs: BidirectionalRealtimeSession(
                cfg,
                fallback=PragmaticLiveSession(**kwargs),
            ),
        )


register_builtin_realtime_adapters()
