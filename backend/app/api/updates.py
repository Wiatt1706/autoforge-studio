from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import APP_VERSION, DATA_DIR, IS_FROZEN, RELEASE_REPO
from app.core.updater import desktop_updater

router = APIRouter(prefix="/api/updates", tags=["updates"])


class InstallUpdateReq(BaseModel):
    download_url: str = ""
    filename: str = ""
    sha256: str = ""
    auto_launch: bool = True


@router.get("/info")
def update_info():
    return {
        "current_version": APP_VERSION,
        "release_repo": RELEASE_REPO,
        "is_frozen": IS_FROZEN,
        "data_dir": str(DATA_DIR),
    }


@router.get("/check")
def check_update(force: bool = False):
    return desktop_updater.check_update(force=force)


@router.get("/progress")
def update_progress():
    return desktop_updater.get_progress()


@router.post("/download-and-install")
def download_and_install(req: InstallUpdateReq):
    url = req.download_url.strip()
    fname = req.filename.strip()
    sha = req.sha256.strip()
    if not url:
        chk = desktop_updater.check_update(force=True)
        url = str(chk.get("download_url") or "")
        fname = fname or str(chk.get("filename") or "")
        sha = sha or str(chk.get("sha256") or "")
    if not url:
        raise HTTPException(status_code=400, detail="未找到可下载的 Windows 更新包链接")
    try:
        return desktop_updater.start_download_and_install(
            download_url=url,
            filename=fname,
            expected_sha256=sha,
            auto_launch=req.auto_launch,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
