from __future__ import annotations
import io
import time
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image

from app.config import TEMPLATES_DIR
from app.core.ai_bridge import AIBridge
from app.core.hotkey_manager import hotkey_manager
from app.database import db
from app.models import GlobalConfig, VariableItem

router = APIRouter(prefix="/api/vault", tags=["vault"])


@router.get("/variables")
def list_variables():
    return db.list_variables(reveal_secrets=False)


@router.post("/variables")
def upsert_variable(item: VariableItem):
    if not item.key.strip():
        raise HTTPException(status_code=400, detail="变量名不能为空")
    return db.upsert_variable(item.key.strip(), item.value, item.description, item.is_secret)


@router.delete("/variables/{key}")
def delete_variable(key: str):
    if not db.delete_variable(key):
        raise HTTPException(status_code=404, detail="变量不存在")
    return {"ok": True}


@router.get("/templates")
def list_templates():
    return db.list_templates()


@router.post("/templates/upload")
async def upload_template(file: UploadFile = File(...), name: str = Form("")):
    content = await file.read()
    try:
        img = Image.open(io.BytesIO(content))
        w, h = img.size
    except Exception:
        raise HTTPException(status_code=400, detail="上传文件不是有效的图像")
    fname = f"tpl_{int(time.time() * 1000)}.png"
    out = TEMPLATES_DIR / fname
    img.convert("RGB").save(str(out), format="PNG")
    tpl = db.create_template(
        name=name.strip() or (file.filename or fname),
        filename=fname,
        width=w,
        height=h,
    )
    return tpl


@router.delete("/templates/{template_id}")
def delete_template(template_id: str):
    fname = db.delete_template(template_id)
    if not fname:
        raise HTTPException(status_code=404, detail="模板不存在")
    fp = TEMPLATES_DIR / fname
    if fp.is_file():
        try:
            fp.unlink()
        except Exception:
            pass
    return {"ok": True}


@router.get("/config")
def get_config():
    cfg = db.get_global_config()
    d = cfg.model_dump()
    if d.get("ai_api_key"):
        d["ai_api_key"] = "••••" + d["ai_api_key"][-4:] if len(d["ai_api_key"]) > 6 else "••••••"
    return d


@router.put("/config")
def save_config(cfg: GlobalConfig):
    saved = db.save_global_config(cfg)
    hotkey_manager.reload()
    # Apply network persistence immediately when user saves relay / fixed tunnel settings
    try:
        from app.core.relay_client import relay_client
        from app.core.tunnel_engine import tunnel_manager
        from app.config import SERVER_PORT

        if (saved.cloud_relay_url or "").strip():
            relay_client.start()
        if (saved.cloudflare_tunnel_token or "").strip() or saved.auto_start_tunnel:
            tunnel_manager.restore_on_boot(port=SERVER_PORT)
    except Exception:
        pass
    d = saved.model_dump()
    if d.get("ai_api_key"):
        d["ai_api_key"] = "••••" + d["ai_api_key"][-4:] if len(d["ai_api_key"]) > 6 else "••••••"
    return d


@router.post("/config/test-ai")
def test_ai_connection():
    try:
        bridge = AIBridge()
        reply = bridge.ask("请仅回复：OK", timeout_sec=20.0)
        return {"ok": True, "reply": str(reply)[:120]}
    except Exception as e:
        return {"ok": False, "error": str(e)}
