"""Serve the one Studio build, or send local development navigation to Vite."""
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles


def mount_frontend(app: FastAPI, directory: Path, *, frozen: bool) -> None:
    dev_port = None if frozen else os.getenv("AUTOFORGE_VITE_PORT")
    index = directory / "index.html"

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    @app.get("/mobile", include_in_schema=False)
    @app.get("/mobile/", include_in_schema=False)
    async def studio(request: Request):
        path = request.url.path.rstrip("/") or "/"
        query = f"?{request.url.query}" if request.url.query else ""
        local = {"localhost", "127.0.0.1", "::1"}
        if (dev_port and request.client and request.client.host in local
                and request.url.hostname in local
                and not request.headers.get("x-forwarded-for")
                and not request.headers.get("cf-connecting-ip")):
            return RedirectResponse(f"http://127.0.0.1:{int(dev_port)}{path}{query}")
        if request.url.path == "/mobile/":
            return RedirectResponse(f"/mobile{query}")
        if not index.is_file():
            raise HTTPException(503, "前端尚未构建，请在 frontend 目录运行 pnpm run build")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    # StaticFiles confines file lookups to dist and gives missing chunks a real 404.
    if directory.is_dir():
        app.mount("/", StaticFiles(directory=directory), name="studio_static")
