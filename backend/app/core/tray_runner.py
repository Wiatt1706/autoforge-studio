"""
AutoForge Studio — Native Windows System Tray Silent Runner
Runs FastAPI/Uvicorn cleanly in the background with NO ugly black command prompt,
and provides a native Windows notification tray icon with quick right-click actions.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading
import time
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import httpx
import uvicorn
from app.config import SERVER_HOST, SERVER_PORT

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32
kernel32 = ctypes.windll.kernel32

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
IDI_APPLICATION = 32512

ID_OPEN_STUDIO = 1001
ID_OPEN_TOOLBOX = 1002
ID_OPEN_MOBILE = 1003
ID_STOP_ALL = 1004
ID_EXIT = 1005

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
    ]


def main() -> None:
    url = f"http://127.0.0.1:{SERVER_PORT}"
    config = uvicorn.Config("main:app", host=SERVER_HOST, port=SERVER_PORT, log_level="warning")
    server = uvicorn.Server(config)

    srv_thread = threading.Thread(target=server.run, daemon=True, name="AutoForgeUvicorn")
    srv_thread.start()

    # Wait briefly then open browser automatically
    def _auto_open():
        with httpx.Client(trust_env=False, timeout=1.0) as _hc:
            for _ in range(30):
                try:
                    if _hc.get(f"{url}/api/health").status_code == 200:
                        webbrowser.open(url)
                        return
                except Exception:
                    time.sleep(0.3)

    threading.Thread(target=_auto_open, daemon=True).start()

    hinst = kernel32.GetModuleHandleW(None)
    cls_name = "AutoForgeStudioTrayClass"

    def _call_bg(path: str):
        def _go():
            try:
                with httpx.Client(trust_env=False, timeout=5.0) as _hc:
                    _hc.post(f"{url}{path}", json={})
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    def wnd_proc(hwnd, msg, wparam, lparam):
        if msg == WM_TRAYICON:
            if lparam == WM_LBUTTONDBLCLK:
                webbrowser.open(url)
            elif lparam == WM_RBUTTONUP:
                menu = user32.CreatePopupMenu()
                user32.AppendMenuW(menu, MF_STRING, ID_OPEN_STUDIO, "打开 AutoForge 控制台")
                user32.AppendMenuW(menu, MF_STRING, ID_OPEN_TOOLBOX, "弹出桌面悬浮调试小工具")
                user32.AppendMenuW(menu, MF_STRING, ID_OPEN_MOBILE, "预览手机伴侣端")
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, MF_STRING, ID_STOP_ALL, "紧急停止全部任务 (F12)")
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "退出 AutoForge 后台服务")
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetForegroundWindow(hwnd)
                user32.TrackPopupMenu(menu, TPM_LEFTALIGN | TPM_BOTTOMALIGN, pt.x, pt.y, 0, hwnd, None)
                user32.DestroyMenu(menu)
            return 0
        elif msg == WM_COMMAND:
            cmd = wparam & 0xFFFF
            if cmd == ID_OPEN_STUDIO:
                webbrowser.open(url)
            elif cmd == ID_OPEN_TOOLBOX:
                _call_bg("/api/tools/toolbox/open")
            elif cmd == ID_OPEN_MOBILE:
                webbrowser.open(f"{url}/mobile")
            elif cmd == ID_STOP_ALL:
                _call_bg("/api/runs/stop-all")
            elif cmd == ID_EXIT:
                server.should_exit = True
                user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc_ref = WNDPROC(wnd_proc)
    wc = WNDCLASSW()
    wc.lpfnWndProc = proc_ref
    wc.hInstance = hinst
    wc.lpszClassName = cls_name
    user32.RegisterClassW(ctypes.byref(wc))

    hwnd = user32.CreateWindowExW(0, cls_name, "AutoForge Studio", 0, 0, 0, 0, 0, None, None, hinst, None)

    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
    nid.uCallbackMessage = WM_TRAYICON
    nid.hIcon = user32.LoadIconW(None, ctypes.c_wchar_p(IDI_APPLICATION))
    nid.szTip = f"AutoForge Studio 数字员工运行中 (:{SERVER_PORT})"
    shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        server.should_exit = True


if __name__ == "__main__":
    main()
