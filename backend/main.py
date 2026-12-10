from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import approvals, blueprints, pools, presets, runs, schedules, tools, updates, vault, webhooks, workflows
from app.config import (
    APP_VERSION,
    APPROVALS_DIR,
    ENV_MODE,
    FRONTEND_DIST_DIR,
    IS_FROZEN,
    RELEASE_REPO,
    SCREENSHOTS_DIR,
    SERVER_HOST,
    SERVER_PORT,
    TEMPLATES_DIR,
    THUMBNAILS_DIR,
)
from app.core.hotkey_manager import hotkey_manager
from app.core.input_engine import ensure_dpi_aware
from app.core.overlay_tools import toolbox_manager
from app.core.recorder import recorder
from app.core.relay_client import ensure_device_identity, relay_client
from app.core.runner import broadcaster
from app.core.scheduler import schedule_manager
from app.core.tunnel_engine import tunnel_manager
from app.database import db
from app.models import WorkflowStep, WorkflowUpdate

ensure_dpi_aware()


def _on_recorder_change(status_payload: dict) -> None:
    broadcaster.emit("recorder_status", status_payload)


def _on_recorder_finish(finish_payload: dict) -> None:
    toolbox_manager.close_recorder_pill()
    if finish_payload.get("discarded"):
        broadcaster.emit("recorder_finished", {**finish_payload, "stitched": False})
        return
    wf_id = finish_payload.get("target_workflow_id")
    after_id = finish_payload.get("insert_after_step_id")
    new_raw = finish_payload.get("steps") or []
    stitched = False

    if wf_id and new_raw:
        wf = db.get_workflow(wf_id)
        if wf:
            new_steps = [WorkflowStep(**s) for s in new_raw]
            merged = list(wf.steps)
            if after_id:
                idx = next((i for i, s in enumerate(merged) if s.id == after_id), -1)
                if idx >= 0:
                    merged = merged[: idx + 1] + new_steps + merged[idx + 1 :]
                else:
                    merged.extend(new_steps)
            else:
                merged.extend(new_steps)
            from app.core.code_sync import steps_to_python
            db.update_workflow(wf_id, WorkflowUpdate(steps=merged, script_code=steps_to_python(merged)))
            stitched = True

    broadcaster.emit("recorder_finished", {**finish_payload, "stitched": stitched})


@asynccontextmanager
async def lifespan(_app: FastAPI):
    broadcaster.set_loop(asyncio.get_running_loop())
    broadcaster.add_hook(relay_client.forward_event)
    ensure_device_identity()
    recorder.set_callbacks(on_change=_on_recorder_change, on_finish=_on_recorder_finish)
    schedule_manager.start()
    hotkey_manager.start()
    # Auto-connect Cloud Relay & persisted 4G/5G Tunnel across PC reboots (non-blocking watchdog!)
    try:
        cfg = db.get_global_config()
        if (cfg.cloud_relay_url or "").strip():
            relay_client.start()
        tunnel_manager.restore_on_boot(port=SERVER_PORT)
    except Exception:
        pass
    yield
    relay_client.stop()
    hotkey_manager.stop()
    schedule_manager.shutdown()
    tunnel_manager.stop(persist=False)
    toolbox_manager.close_recorder_pill()
    toolbox_manager.close_toolbox()


app = FastAPI(
    title="AutoForge Studio — 桌面与网页自动化数字员工引擎",
    version=APP_VERSION,
    lifespan=lifespan,
)


@app.middleware("http")
async def lan_pin_guard(request: Request, call_next):
    """Protect LAN & Public Tunnel (Cloudflare/FRP) API and sensitive media endpoints with PIN while keeping localhost & CORS preflight frictionless."""
    if request.method == "OPTIONS":
        return await call_next(request)
    path = request.url.path
    is_protected = (
        (path.startswith("/api/") and not path.startswith(("/api/health", "/api/webhooks/")))
        or path.startswith("/media/approvals/")
        or path.startswith("/media/screenshots/")
    )
    if is_protected:
        client_host = request.client.host if request.client else "127.0.0.1"
        is_proxied_remote = bool(request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for"))
        is_remote = is_proxied_remote or (client_host not in ("127.0.0.1", "::1", "localhost", "testclient"))
        if is_remote:
            pin = (db.get_global_config().mobile_pin or "").strip()
            if pin:
                provided = request.headers.get("X-AutoForge-Pin") or request.query_params.get("pin") or ""
                if provided != pin:
                    return JSONResponse(status_code=401, content={"detail": "需要访问口令 (PIN)", "pin_required": True})
    return await call_next(request)


# Register CORSMiddleware AFTER lan_pin_guard so it wraps outermost (even 401 responses carry CORS headers for Android APK!)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(workflows.router)
app.include_router(schedules.router)
app.include_router(tools.router)
app.include_router(updates.router)
app.include_router(vault.router)
app.include_router(runs.router)
app.include_router(webhooks.router)
app.include_router(approvals.router)
app.include_router(blueprints.router)
app.include_router(pools.router)
app.include_router(presets.router)

app.mount("/media/templates", StaticFiles(directory=str(TEMPLATES_DIR)), name="templates")
app.mount("/media/screenshots", StaticFiles(directory=str(SCREENSHOTS_DIR)), name="screenshots")
app.mount("/media/approvals", StaticFiles(directory=str(APPROVALS_DIR)), name="approvals")
app.mount("/media/thumbnails", StaticFiles(directory=str(THUMBNAILS_DIR)), name="thumbnails")


@app.get("/api/health")
def health():
    from app.core.input_engine import is_running_as_admin
    from app.core.window_engine import list_windows
    win_count = len(list_windows())
    return {
        "status": "ok",
        "engine": "AutoForge Studio",
        "version": APP_VERSION,
        "env_mode": ENV_MODE,
        "port": SERVER_PORT,
        "is_frozen": IS_FROZEN,
        "release_repo": RELEASE_REPO,
        "desktop_interactive": win_count > 0,
        "visible_windows": win_count,
        "is_admin": is_running_as_admin(),
    }


@app.websocket("/ws/events")
async def ws_events(websocket: WebSocket):
    client_host = websocket.client.host if websocket.client else "127.0.0.1"
    is_proxied_remote = bool(websocket.headers.get("cf-connecting-ip") or websocket.headers.get("x-forwarded-for"))
    is_remote = is_proxied_remote or (client_host not in ("127.0.0.1", "::1", "localhost", "testclient"))
    if is_remote:
        pin = (db.get_global_config().mobile_pin or "").strip()
        if pin and (websocket.query_params.get("pin") or "") != pin:
            await websocket.close(code=4401)
            return
    await websocket.accept()
    broadcaster.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        broadcaster.remove(websocket)
    except Exception:
        broadcaster.remove(websocket)


# Serve built React SPA (both Desktop Studio `/` and Mobile Companion PWA `/mobile`)
if FRONTEND_DIST_DIR.is_dir():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa_assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith(("api/", "ws/")):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = FRONTEND_DIST_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=SERVER_HOST, port=SERVER_PORT, reload=False)
