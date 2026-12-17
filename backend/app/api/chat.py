"""Shared NDJSON channel for direct clients and whole-body HTTP relays."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
import secrets

import anyio
from fastapi import HTTPException
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.core.chat_stream import ChatStream

_HEADERS = {"Cache-Control": "private, no-store, no-transform", "X-Accel-Buffering": "no"}
_NDJSON = "application/x-ndjson"
_RELAY_IDLE_SECONDS = 45
_FAILURE = {"type": "error", "status": 502, "detail": "模型响应中断。请检查连接及已完成的操作后再决定是否重试。"}
RunChat = Callable[[ChatStream | None], dict]


class _Turn:
    def __init__(self, run: RunChat):
        # Bounded backpressure keeps slow or disconnected phones from buffering the whole answer.
        self.send, self.receive = anyio.create_memory_object_stream(64)
        self.stream = ChatStream(lambda event: anyio.from_thread.run(self.send.send, event))
        self.worker = asyncio.create_task(self._start(run))
        self.idle: asyncio.TimerHandle | None = None
        self.polling = False

    def _produce(self, run: RunChat) -> None:
        try:
            final = {"type": "result", "result": run(self.stream)}
        except HTTPException as exc:
            # Prior tools may have committed. Do not forward provider bodies, URLs or keys.
            final = {"type": "error", "status": exc.status_code, "detail": exc.detail} if exc.status_code < 500 else _FAILURE
        except Exception:
            final = _FAILURE
        finally:
            self.stream.close()
        anyio.from_thread.run(self.send.send, final)

    async def _start(self, run: RunChat) -> None:
        async with self.send:
            await anyio.to_thread.run_sync(self._produce, run, abandon_on_cancel=True)

    async def next_event(self, timeout: float = 10) -> dict | None:
        try:
            return await asyncio.wait_for(self.receive.receive(), timeout)
        except asyncio.TimeoutError:
            return None
        except (anyio.EndOfStream, anyio.ClosedResourceError):
            return _FAILURE

    def close(self) -> None:
        if self.idle:
            self.idle.cancel()
        self.stream.cancel()
        self.receive.close()
        self.worker.cancel()

    def renew(self, key: str) -> None:
        if self.idle:
            self.idle.cancel()
        self.idle = asyncio.get_running_loop().call_later(_RELAY_IDLE_SECONDS, _release, key)


# Only relayed turns need a short-lived lookup. Runfold has one local ASGI server.
_relay: dict[str, _Turn] = {}


def _release(key: str) -> None:
    turn = _relay.pop(key, None)
    if turn:
        turn.close()


def _line(event: dict | None) -> bytes:
    return JSONResponse(event).body + b"\n" if event else b"\n"


async def _events(run: RunChat):
    turn = _Turn(run)
    try:
        while True:
            event = await turn.next_event()
            yield _line(event)
            if event and event["type"] in ("result", "error"):
                return
    finally:
        turn.close()


async def chat_response(run: RunChat, streaming: bool, relay: bool = False):
    if not streaming:
        return await anyio.to_thread.run_sync(run, None)
    if not relay:
        return StreamingResponse(_events(run), media_type=_NDJSON, headers=_HEADERS)
    if len(_relay) >= 8:
        raise HTTPException(429, "等待接收的对话过多，请稍后再试")
    key = secrets.token_urlsafe(32)
    turn = _relay[key] = _Turn(run)
    turn.renew(key)
    return JSONResponse({"stream_id": key}, headers=_HEADERS)


class ChatPoll(BaseModel):
    stream_id: str = Field(min_length=1, max_length=128)
    cancel: bool = False


async def poll_chat(req: ChatPoll):
    key = req.stream_id
    if req.cancel:
        _release(key)
        return Response(b"\n", media_type=_NDJSON, headers=_HEADERS)
    turn = _relay.get(key)
    if not turn:
        raise HTTPException(404, "对话已结束或过期，请核对已完成的操作")
    if turn.polling:
        raise HTTPException(409, "本次回答已经在接收中")
    turn.polling = True
    turn.renew(key)
    try:
        # The relay buffers an entire HTTP response. Long-poll for the first token,
        # then coalesce a short batch. A poll never starts or repeats a model turn.
        event = await turn.next_event()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + .1
        batch = bytearray()
        while event:
            batch.extend(_line(event))
            if event["type"] in ("result", "error"):
                _release(key)
                break
            remaining = deadline - loop.time()
            if remaining <= 0 or len(batch) >= 64 * 1024:
                break
            event = await turn.next_event(remaining)
        return Response(bytes(batch) or b"\n", media_type=_NDJSON, headers=_HEADERS)
    except BaseException:
        _release(key)
        raise
    finally:
        turn.polling = False
