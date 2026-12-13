from __future__ import annotations
import csv
import io
import json
from fastapi import Body
from typing import Any
from fastapi import APIRouter, HTTPException

from app.core.runner import broadcaster
from app.database import db
from app.models import DataPoolCreate, DataPoolPushRequest, DataPoolUpdate

router = APIRouter(prefix="/api/pools", tags=["pools"])


def _parse_bulk_text(bulk_text: str, parse_json_lines: bool = True) -> list[Any]:
    items: list[Any] = []
    txt = bulk_text.strip()
    if not txt:
        return items
    # 1. Try decoding whole text as JSON array, single multi-line JSON object, or concatenated JSON objects!
    if parse_json_lines and (txt.startswith("{") or txt.startswith("[")):
        decoder = json.JSONDecoder()
        pos = 0
        decoded_objs: list[Any] = []
        ok_all = True
        while pos < len(txt):
            while pos < len(txt) and txt[pos] in " \t\r\n,":
                pos += 1
            if pos >= len(txt):
                break
            try:
                obj, end = decoder.raw_decode(txt, pos)
                if isinstance(obj, list) and len(decoded_objs) == 0 and end == len(txt.rstrip()):
                    return obj
                decoded_objs.append(obj)
                pos = end
            except Exception:
                ok_all = False
                break
        if ok_all and decoded_objs:
            return decoded_objs

    # 2. Fallback: line-by-line parsing (supports mixed plain text & single-line JSON)
    for line in txt.splitlines():
        ln = line.strip()
        if not ln:
            continue
        if parse_json_lines and (ln.startswith("{") or ln.startswith("[")):
            try:
                items.append(json.loads(ln))
                continue
            except Exception:
                pass
        items.append(ln)
    return items


@router.post("/preview")
def preview_import(text: str = Body(embed=True), csv_file: bool = Body(False, embed=True)):
    text = text.lstrip("\ufeff")
    if not csv_file:
        return _parse_bulk_text(text)
    try:
        rows = csv.reader(io.StringIO(text, newline=""), strict=True)
        fields = [h.strip() for h in next(rows, [])]
        if not fields or not all(fields) or len(set(fields)) != len(fields):
            raise HTTPException(422, "CSV 需要唯一且非空的列名 / Missing or duplicate CSV headers")
        items = []
        for row in rows:
            if not row:
                continue
            if len(row) != len(fields):
                raise HTTPException(422, f"CSV 列数不匹配 / Column mismatch at line {rows.line_num}")
            items.append(dict(zip(fields, row)))
        return items
    except csv.Error as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("")
def list_pools():
    return db.list_pools()


@router.get("/{pool_id}")
def get_pool(pool_id: str):
    p = db.get_pool(pool_id, include_items=True)
    if not p:
        raise HTTPException(status_code=404, detail="配置数据池不存在")
    return p


@router.post("")
def create_pool(data: DataPoolCreate):
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="数据池名称不能为空")
    try:
        pool = db.create_pool(data)
        broadcaster.emit("pool_updated", {"pool_id": pool["id"], "name": pool["name"]})
        return pool
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"创建失败（可能名称已存在）: {e}")


@router.put("/{pool_id}")
def update_pool(pool_id: str, data: DataPoolUpdate):
    pool = db.update_pool(pool_id, data)
    if not pool:
        raise HTTPException(status_code=404, detail="配置数据池不存在")
    broadcaster.emit("pool_updated", {"pool_id": pool["id"], "name": pool["name"]})
    return pool


@router.delete("/{pool_id}")
def delete_pool(pool_id: str):
    if not db.delete_pool(pool_id):
        raise HTTPException(status_code=404, detail="配置数据池不存在")
    broadcaster.emit("pool_updated", {"pool_id": pool_id})
    return {"ok": True}


@router.post("/{pool_id}/push")
def push_items(pool_id: str, req: DataPoolPushRequest, summary: bool = False):
    items = list(req.items or [])
    if req.bulk_text:
        items.extend(_parse_bulk_text(req.bulk_text, parse_json_lines=req.parse_json_lines))
    try:
        res = db.push_pool_items(pool_id, items, summary=summary)
        broadcaster.emit("pool_updated", {"pool_id": res["pool"]["id"], "name": res["pool"]["name"]})
        return res
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{pool_id}/pop")
def pop_item(pool_id: str):
    try:
        item = db.pop_pool_item(pool_id, run_id="manual_test")
        broadcaster.emit("pool_updated", {"pool_id": pool_id})
        return {"empty": item is None, "item": item}
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{pool_id}/reset")
def reset_pool(pool_id: str, summary: bool = False):
    pool = db.reset_pool_items(pool_id, summary=summary)
    broadcaster.emit("pool_updated", {"pool_id": pool_id})
    return pool


@router.post("/{pool_id}/clear-consumed")
def clear_consumed(pool_id: str):
    pool = db.clear_consumed_items(pool_id)
    broadcaster.emit("pool_updated", {"pool_id": pool_id})
    return pool


@router.delete("/items/{item_id}")
def delete_item(item_id: str):
    if not db.delete_pool_item(item_id):
        raise HTTPException(status_code=404, detail="条目不存在")
    broadcaster.emit("pool_updated", {})
    return {"ok": True}
