from __future__ import annotations
import io
import time
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image

from app.config import TEMPLATES_DIR
from app.core.ai_bridge import AIBridge
from app.core.hotkey_manager import hotkey_manager
from app.database import NETWORK_SECRETS, db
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


_MASK = "••••••••"


def _config_response(cfg: GlobalConfig) -> dict:
    d = cfg.model_dump()
    if d.get("ai_api_key"):
        d["ai_api_key"] = "••••" + d["ai_api_key"][-4:] if len(d["ai_api_key"]) > 6 else "••••••"
    for name in NETWORK_SECRETS:
        if d[name]:
            d[name] = _MASK
    return d


@router.get("/config")
def get_config():
    return _config_response(db.get_global_config())


@router.put("/config")
def save_config(cfg: GlobalConfig):
    prior = db.get_global_config()
    # An explicit empty string clears the key. Missing or masked values retain it.
    for name in NETWORK_SECRETS:
        if name not in cfg.model_fields_set or getattr(cfg, name) == _MASK:
            setattr(cfg, name, getattr(prior, name))
    if prior.mobile_pin != cfg.mobile_pin:
        from app.core.remote import access
        try:
            access.revoke()
        except OSError as exc:
            raise HTTPException(500, "无法撤销原绑定，请检查电脑数据目录写入权限") from exc
    saved = db.save_global_config(cfg)
    hotkey_manager.reload()
    # Apply network persistence immediately when user saves relay / fixed tunnel settings
    try:
        from app.core.relay_client import relay_client
        from app.core.tunnel_engine import tunnel_manager
        from app.config import SERVER_PORT

        from app.core.commercial_defaults import official_relay_config
        official_url, _ = official_relay_config()
        pin_rotated = prior.mobile_pin != saved.mobile_pin and relay_client.status()["running"]
        if pin_rotated or not saved.mobile_pin or (prior.cloud_relay_url, prior.cloud_relay_secret, prior.device_id, prior.device_name) != (
                saved.cloud_relay_url, saved.cloud_relay_secret, saved.device_id, saved.device_name):
            if saved.cloud_relay_url.strip() or official_url:
                relay_client.start()
            else:
                relay_client.stop()
        if (prior.cloudflare_tunnel_token, prior.public_base_url) != (
                saved.cloudflare_tunnel_token, saved.public_base_url) or not saved.auto_start_tunnel:
            tunnel_manager.stop(persist=False)
        if saved.auto_start_tunnel:
            tunnel_manager.restore_on_boot(port=SERVER_PORT)
        saved = db.get_global_config()
    except Exception as exc:
        raise HTTPException(500, "设置已保存，远程连接更新失败，请在「连接手机」查看状态") from exc
    return _config_response(saved)


@router.post("/config/test-ai")
def test_ai_connection():
    try:
        bridge = AIBridge()
        reply = bridge.ask("请仅回复：OK", timeout_sec=20.0)
        supports_tools = False
        try:
            probe = bridge.chat_with_tools(
                [{"role": "user", "content": "请调用 ping_tool 工具"}],
                tools=[{
                    "type": "function",
                    "function": {
                        "name": "ping_tool",
                        "description": "Connectivity probe",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }],
                timeout_sec=15.0,
                max_tokens=120,
            )
            supports_tools = bool(probe.get("tool_calls"))
        except Exception:
            supports_tools = False
        return {"ok": True, "reply": str(reply)[:120], "supports_tools": supports_tools}
    except Exception as e:
        return {"ok": False, "error": str(e)}
