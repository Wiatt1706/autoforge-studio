"""Streamable HTTP JSON-RPC 2.0 endpoint for Runfold's built-in MCP Server."""
from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.core.mcp_server import RunfoldMCPServer

router = APIRouter(prefix="/api", tags=["mcp"])
_server = RunfoldMCPServer(read_only=False)


@router.post("/mcp")
async def mcp_http_endpoint(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content=_server._error(None, -32700, "Parse error"))

    resp = _server.handle_message(payload)
    if resp is None:
        return Response(status_code=204)
    return JSONResponse(status_code=200, content=resp)
