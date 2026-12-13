"""Session-specific HTTPS signaling through the existing LAN / relay HTTP route."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.remote import access, signature
from app.core.runner import broadcaster, runner
from app.database import db

router = APIRouter(prefix="/api/remote", tags=["remote"])
log = logging.getLogger(__name__)


def local_only(request: Request):
    # Require an actual same-origin loopback UI. A relay uses a loopback HTTP
    # client too, so the transport peer alone is insufficient.
    local = ("localhost", "127.0.0.1", "::1")
    origin = request.headers.get("origin", "")
    if (not request.client or request.client.host not in local or request.url.hostname not in local
            or any(k in request.headers for k in ("x-forwarded-for", "cf-connecting-ip", "forwarded", "x-runfold-relayed"))
            or request.headers.get("x-runfold-local") != "studio"
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
            or (origin and (urlsplit(origin).netloc != request.headers.get("host")
                            or urlsplit(origin).scheme not in ("http", "https")))):
        raise HTTPException(403, "仅允许在电脑本机工作台管理远程授权")


def pin_required(request: Request) -> str:
    pin = db.get_global_config().mobile_pin.strip()
    provided = request.headers.get("x-autoforge-pin", "")
    if not pin or not hmac.compare_digest(pin.encode(), provided.encode()):
        raise HTTPException(403, "请先设置并验证手机访问口令")
    return pin


@router.get("/local", dependencies=[Depends(local_only)])
def status():
    cfg = db.get_global_config()
    return {**access.status(), "turn": any("credential" in s for s in ice_servers()),
            "hotkey": getattr(cfg, "emergency_stop_hotkey", "")}


class Grant(BaseModel):
    action: Literal["pair", "disconnect", "revoke"]
    direct: bool = True
    keyboard: bool = False
    shortcuts: bool = False


@router.post("/local", dependencies=[Depends(local_only)])
def grant(req: Grant):
    if req.action != "pair":
        try:
            access.revoke() if req.action == "revoke" else access.disconnect()
        except OSError:
            raise HTTPException(500, "已断开，无法删除本机绑定文件。请检查数据目录写入权限并再次撤销")
        return status()
    if not db.get_global_config().mobile_pin.strip():
        raise HTTPException(400, "请先在设置中配置手机访问口令")
    try:
        from app.core import remote_media  # noqa: F401
        code = access.enable(keyboard=req.keyboard, direct=req.direct, shortcuts=req.shortcuts)
    except ImportError:
        raise HTTPException(503, "请更新电脑端依赖并重启，缺少 WebRTC 组件")
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {**status(), "code": code}


@router.get("/device", dependencies=[Depends(pin_required)])
def device():
    state = status()
    return {k: state[k] for k in ("binding", "direct", "turn", "pairing")}


@router.post("/challenge", dependencies=[Depends(pin_required)])
def challenge():
    try:
        with access.lock:
            return {"nonce": access.challenge(), "binding": access.binding}
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except RuntimeError as exc:
        raise HTTPException(429, str(exc))


def ice_servers() -> list[dict]:
    servers = []
    stun = os.getenv("RUNFOLD_STUN_URL", "").strip()
    if stun.startswith("stun:"):
        servers.append({"urls": stun})
    secret = os.getenv("RUNFOLD_TURN_SECRET", "")
    urls = [url.strip() for url in os.getenv("RUNFOLD_TURN_URLS", "").split(",")
            if url.strip().startswith(("turn:", "turns:"))]
    if urls and secret:
        username = f"{int(time.time()) + 600}:runfold"
        digest = hmac.new(secret.encode(), username.encode(), hashlib.sha1).digest()
        servers.append({"urls": urls, "username": username, "credential": base64.b64encode(digest).decode()})
    else:
        from app.core.relay_client import relay_client
        if turn := relay_client.media_server():
            servers.append(turn)
    return servers


class Proof(BaseModel):
    nonce: str = Field(min_length=32, max_length=32)
    proof: str = Field(pattern="^[a-f0-9]{64}$")

    def validate_proof(self, *parts: str, consume: bool = True) -> str:
        try:
            return access.verify(self.nonce, self.proof, *parts, consume=consume)
        except PermissionError as exc:
            raise HTTPException(403, str(exc))


class Pair(Proof):
    client: str = Field(pattern="^[a-f0-9]{64}$")


@router.post("/pair", dependencies=[Depends(pin_required)])
def pair(req: Pair):
    try:
        binding, proof = access.pair(req.nonce, req.client, req.proof)
        return {"binding": binding, "proof": proof}
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except OSError:
        raise HTTPException(503, "电脑无法保存绑定，请检查数据目录写入权限")


@router.post("/ice", dependencies=[Depends(pin_required)])
def ice(req: Proof):
    key = req.validate_proof("ice", consume=False)
    payload = json.dumps(ice_servers())
    return {"payload": payload, "proof": signature(key, req.nonce, "servers", payload)}


class Offer(Proof):
    sdp: str = Field(min_length=1, max_length=65536)
    run_id: str = Field(default="", pattern="^[a-zA-Z0-9_-]{0,80}$")
    ticket: str = Field(default="", pattern="^[a-zA-Z0-9_-]{0,80}$")


@router.post("/offer")
async def offer(req: Offer, pin: str = Depends(pin_required)):
    from app.core.remote_media import Session
    key = req.validate_proof("offer", req.run_id, req.ticket, req.sdp)
    if req.sdp.count("m=video ") != 1 or req.sdp.count("m=application ") != 1 or "m=audio " in req.sdp:
        raise HTTPException(400, "仅支持单路桌面视频与控制通道")
    with access.lock:
        if access.busy or not access.valid(key):
            raise HTTPException(409, "已有控制者或授权已撤销")
        if not req.run_id and not access.direct:
            raise HTTPException(403, "这台电脑仅允许响应流程协助")
        session = Session(key, pin, ice_servers())
        session.nonce = req.nonce
        access.session = session
    session.task = asyncio.create_task(session.supervise())
    try:
        runner.claim_remote(req.run_id, req.ticket, session.release, direct=access.direct)
    except RuntimeError as exc:
        session.end()
        raise HTTPException(409, str(exc))
    broadcaster.emit("remote_changed", {"busy": True})
    log.info("已接受远程桌面连接，关联运行 %s", req.run_id or "无")
    try:
        answer = await asyncio.wait_for(session.answer(req.sdp), timeout=12)
        if session.closed.is_set():
            raise RuntimeError("连接已关闭")
        return {"sdp": answer, "proof": signature(key, req.nonce, "answer", answer)}
    except asyncio.CancelledError:
        session.end()
        raise
    except Exception:
        session.end()
        raise HTTPException(503, "桌面连接协商失败，请检查当前会话和网络")


@router.post("/close", dependencies=[Depends(pin_required)])
async def close(req: Proof):
    session = access.session
    if session and session.nonce == req.nonce:
        if not hmac.compare_digest(req.proof, signature(session.key, req.nonce, "close")):
            raise HTTPException(403, "无权断开此连接")
        session.end()
        await asyncio.wait_for(session.done.wait(), timeout=4)
    return {"ok": True}


class Recheck(BaseModel):
    ticket: str = Field(max_length=80)
    retry: bool = False


@router.post("/request/{run_id}", dependencies=[Depends(pin_required)])
def request_assistance(run_id: str, req: Proof):
    key = req.validate_proof("pause", run_id)
    if not access.valid(key) or not access.direct:
        raise HTTPException(403, "这台电脑仅允许响应流程协助")
    if not runner.request_assist(run_id):
        raise HTTPException(409, "任务当前无法接管，请刷新任务状态")
    return {"ok": True}


@router.post("/recheck/{run_id}")
def recheck(run_id: str, req: Recheck, request: Request):
    if request.headers.get("x-runfold-local"):
        local_only(request)
    else:
        pin_required(request)
    if not runner.request_recheck(run_id, req.ticket, req.retry):
        raise HTTPException(409, "请先断开远程控制，或刷新协助状态")
    return {"ok": True}
