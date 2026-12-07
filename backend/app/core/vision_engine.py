from __future__ import annotations
import base64
import io
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import cv2
import mss
import numpy as np
from PIL import Image

from app.config import TEMPLATES_DIR, SCREENSHOTS_DIR
from app.core.input_engine import InputEngine, ensure_dpi_aware
from app.core.window_engine import find_window

ensure_dpi_aware()

_ocr_lock = threading.Lock()
_ocr_instance: Any = None
_ocr_backend: str = ""  # "rapidocr" | "rapidocr_onnxruntime" | "winrt"


def _get_ocr():
    global _ocr_instance, _ocr_backend
    if _ocr_instance is None:
        with _ocr_lock:
            if _ocr_instance is None:
                # 1. Modern unified `rapidocr` (supports Python 3.10 ~ 3.14+)
                try:
                    from rapidocr import RapidOCR  # type: ignore
                    _ocr_instance = RapidOCR()
                    _ocr_backend = "rapidocr"
                    return _ocr_instance
                except Exception:
                    pass
                # 2. Legacy `rapidocr_onnxruntime` (existing Python <=3.12 environments)
                try:
                    from rapidocr_onnxruntime import RapidOCR  # type: ignore
                    _ocr_instance = RapidOCR()
                    _ocr_backend = "rapidocr_onnxruntime"
                    return _ocr_instance
                except Exception:
                    pass
                # 3. Zero-dependency Windows 10/11 built-in WinRT OCR fallback
                _ocr_instance = "winrt"
                _ocr_backend = "winrt"
    return _ocr_instance


def _parse_ocr_entries(raw_out: Any) -> list[tuple[Any, str, float]]:
    """Normalize outputs from both modern `rapidocr` (RapidOCROutput) and legacy `(result, elapse)`."""
    if raw_out is None:
        return []
    # Modern rapidocr v2/v3 returns a RapidOCROutput object with .boxes / .txts / .scores
    if hasattr(raw_out, "txts") and hasattr(raw_out, "boxes"):
        boxes = getattr(raw_out, "boxes", None)
        txts = getattr(raw_out, "txts", None)
        scores = getattr(raw_out, "scores", None)
        if txts is None or boxes is None:
            return []
        out: list[tuple[Any, str, float]] = []
        n = min(len(boxes), len(txts))
        for i in range(n):
            sc = float(scores[i]) if scores is not None and i < len(scores) else 0.9
            out.append((boxes[i], str(txts[i]), sc))
        return out
    # Legacy rapidocr_onnxruntime returns (list_of_entries, elapse)
    result = raw_out[0] if isinstance(raw_out, tuple) and len(raw_out) >= 1 else raw_out
    if not result:
        return []
    out2: list[tuple[Any, str, float]] = []
    for entry in result:
        if isinstance(entry, (list, tuple)) and len(entry) >= 3:
            out2.append((entry[0], str(entry[1]), float(entry[2])))
    return out2


def _winrt_ocr_fallback(bgr: np.ndarray, ox: int, oy: int) -> list[dict[str, Any]]:
    """Zero-dependency Windows 10/11 native WinRT OCR fallback (used only if rapidocr is unavailable)."""
    import json
    import subprocess
    import tempfile

    tmp = Path(tempfile.gettempdir()) / f"autoforge_winocr_{int(time.time() * 1000)}.png"
    try:
        _save_image_unicode(tmp, bgr)
        ps = (
            "$ErrorActionPreference='Stop';"
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
            "$asTaskGeneric=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0];"
            "function Await($op,$t){$m=$asTaskGeneric.MakeGenericMethod($t);$task=$m.Invoke($null,@($op));$task.Wait();$task.Result}"
            "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]|Out-Null;"
            "[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]|Out-Null;"
            "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]|Out-Null;"
            f"$file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{str(tmp)}')) ([Windows.Storage.StorageFile]);"
            "$stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);"
            "$dec=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);"
            "$bmp=Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);"
            "$eng=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
            "$res=Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]);"
            "$lines=@();foreach($l in $res.Lines){$x1=99999;$y1=99999;$x2=0;$y2=0;foreach($w in $l.Words){$r=$w.BoundingRect;if($r.X -lt $x1){$x1=$r.X};if($r.Y -lt $y1){$y1=$r.Y};if(($r.X+$r.Width) -gt $x2){$x2=$r.X+$r.Width};if(($r.Y+$r.Height) -gt $y2){$y2=$r.Y+$r.Height}};$lines+=@{text=$l.Text;left=[int]$x1;top=[int]$y1;width=[int]([Math]::Max(1,$x2-$x1));height=[int]([Math]::Max(1,$y2-$y1))}};"
            "$lines|ConvertTo-Json -Compress"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        parsed = json.loads(proc.stdout.strip())
        if isinstance(parsed, dict):
            parsed = [parsed]
        items: list[dict[str, Any]] = []
        for it in parsed:
            txt = str(it.get("text", "")).strip()
            if not txt:
                continue
            l = int(it.get("left", 0))
            t = int(it.get("top", 0))
            w = max(1, int(it.get("width", 1)))
            h = max(1, int(it.get("height", 1)))
            items.append(
                {
                    "text": txt,
                    "confidence": 0.9,
                    "left": ox + l,
                    "top": oy + t,
                    "width": w,
                    "height": h,
                    "cx": ox + l + w // 2,
                    "cy": oy + t + h // 2,
                }
            )
        return items
    except Exception:
        return []
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


def clean_extracted_text(text: str, mode: str = "trim") -> str:
    """Apply friendly post-processing to OCR / web / clipboard extracted results."""
    s = str(text or "")
    if mode == "raw":
        return s
    if mode == "single_line":
        return " ".join(s.split()).strip()
    if mode == "digits":
        m = re.findall(r"[-+]?\d+(?:\.\d+)?", s)
        return "".join(m) if len(m) == 1 else " ".join(m)
    if mode == "alnum":
        m = re.findall(r"[A-Za-z0-9_-]+", s)
        return " ".join(m).strip()
    return s.strip()


def _read_image_unicode(path: Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"无法读取模板图像: {path}")
    return img


def _save_image_unicode(path: Path, bgr_img: np.ndarray) -> None:
    ext = path.suffix.lower() or ".png"
    ok, buf = cv2.imencode(ext, bgr_img)
    if not ok:
        raise RuntimeError(f"编码图像失败: {path}")
    buf.tofile(str(path))


def capture_screen(
    region: Optional[dict[str, int]] = None,
    window_title: str = "",
    process_name: str = "",
    monitor_index: int = 0,  # 0 = all monitors virtual screen, 1 = primary
) -> tuple[np.ndarray, int, int]:
    """Capture BGR numpy array along with its absolute desktop (offset_x, offset_y)."""
    with mss.mss() as sct:
        if window_title or process_name:
            win = find_window(title_pattern=window_title, process_pattern=process_name)
            if not win:
                raise RuntimeError(f"截图失败，未找到窗口: {window_title or process_name}")
            r = win["rect"]
            mon = {"left": r["left"], "top": r["top"], "width": max(1, r["width"]), "height": max(1, r["height"])}
        elif region and region.get("width", 0) > 0 and region.get("height", 0) > 0:
            mon = {
                "left": int(region["left"]),
                "top": int(region["top"]),
                "width": int(region["width"]),
                "height": int(region["height"]),
            }
        else:
            idx = monitor_index if 0 <= monitor_index < len(sct.monitors) else 0
            mon = sct.monitors[idx]

        try:
            raw = sct.grab(mon)
        except Exception as e:
            raise RuntimeError(f"无法截取桌面画面（请确认 Windows 未处于锁屏或远程桌面断开状态）: {e}") from e
        arr = np.asarray(raw, dtype=np.uint8)
        bgr = arr[:, :, :3].copy()  # BGRA -> BGR
        return bgr, int(mon["left"]), int(mon["top"])


def capture_to_file(
    filename: Optional[str] = None,
    region: Optional[dict[str, int]] = None,
    window_title: str = "",
    process_name: str = "",
    save_dir: Path = SCREENSHOTS_DIR,
) -> dict[str, Any]:
    bgr, ox, oy = capture_screen(region=region, window_title=window_title, process_name=process_name)
    fname = filename or f"shot_{int(time.time() * 1000)}.png"
    if not fname.lower().endswith((".png", ".jpg", ".jpeg")):
        fname += ".png"
    out_path = save_dir / fname
    _save_image_unicode(out_path, bgr)
    h, w = bgr.shape[:2]
    return {"path": str(out_path), "filename": fname, "width": w, "height": h, "left": ox, "top": oy}


def capture_to_base64_jpeg(
    region: Optional[dict[str, int]] = None,
    window_title: str = "",
    max_width: int = 1600,
    quality: int = 82,
) -> dict[str, Any]:
    bgr, ox, oy = capture_screen(region=region, window_title=window_title)
    h, w = bgr.shape[:2]
    scale = 1.0
    if w > max_width:
        scale = max_width / float(w)
        bgr = cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    img = Image.fromarray(rgb)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {
        "data_url": f"data:image/jpeg;base64,{b64}",
        "orig_width": w,
        "orig_height": h,
        "offset_x": ox,
        "offset_y": oy,
        "scale": scale,
    }


def resolve_template_path(template_ref: str) -> Path:
    p = Path(template_ref)
    if p.is_file():
        return p
    candidate = TEMPLATES_DIR / template_ref
    if candidate.is_file():
        return candidate
    if not template_ref.lower().endswith(".png"):
        candidate2 = TEMPLATES_DIR / f"{template_ref}.png"
        if candidate2.is_file():
            return candidate2
    raise FileNotFoundError(f"模板文件不存在: {template_ref}")


class VisionEngine:
    """OpenCV multi-scale template matching + RapidOCR Chinese/English screen text engine."""

    def __init__(
        self,
        input_engine: Optional[InputEngine] = None,
        stop_checker: Optional[Callable[[], None]] = None,
    ) -> None:
        self.input_engine = input_engine or InputEngine(stop_checker=stop_checker)
        self.stop_checker = stop_checker

    def _check_stop(self) -> None:
        if self.stop_checker:
            self.stop_checker()

    def find_image(
        self,
        template: str,
        confidence: float = 0.82,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        grayscale: bool = False,
        multi_scale: bool = False,
        find_all: bool = False,
    ) -> dict[str, Any] | list[dict[str, Any]] | None:
        self._check_stop()
        tpl_path = resolve_template_path(template)
        tpl_bgr = _read_image_unicode(tpl_path)
        scr_bgr, ox, oy = capture_screen(region=region, window_title=window_title)

        if grayscale:
            tpl_proc = cv2.cvtColor(tpl_bgr, cv2.COLOR_BGR2GRAY)
            scr_proc = cv2.cvtColor(scr_bgr, cv2.COLOR_BGR2GRAY)
        else:
            tpl_proc = tpl_bgr
            scr_proc = scr_bgr

        scales = [0.9, 0.95, 1.0, 1.05, 1.1] if multi_scale else [1.0]
        sh, sw = scr_proc.shape[:2]
        th0, tw0 = tpl_proc.shape[:2]

        matches: list[dict[str, Any]] = []
        best: Optional[dict[str, Any]] = None

        for sc in scales:
            tw, th = int(round(tw0 * sc)), int(round(th0 * sc))
            if tw < 4 or th < 4 or tw > sw or th > sh:
                continue
            resized = tpl_proc if sc == 1.0 else cv2.resize(tpl_proc, (tw, th), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(scr_proc, resized, cv2.TM_CCOEFF_NORMED)

            if find_all:
                ys, xs = np.where(res >= confidence)
                for y, x in zip(ys.tolist(), xs.tolist()):
                    score = float(res[y, x])
                    matches.append(
                        {
                            "found": True,
                            "left": ox + x,
                            "top": oy + y,
                            "width": tw,
                            "height": th,
                            "cx": ox + x + tw // 2,
                            "cy": oy + y + th // 2,
                            "confidence": round(score, 4),
                            "scale": sc,
                        }
                    )
            else:
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                if max_val >= confidence and (best is None or max_val > best["confidence"]):
                    x, y = max_loc
                    best = {
                        "found": True,
                        "left": ox + x,
                        "top": oy + y,
                        "width": tw,
                        "height": th,
                        "cx": ox + x + tw // 2,
                        "cy": oy + y + th // 2,
                        "confidence": round(float(max_val), 4),
                        "scale": sc,
                    }

        if find_all:
            # Simple Non-Maximum Suppression to remove overlapping duplicates
            matches.sort(key=lambda m: m["confidence"], reverse=True)
            kept: list[dict[str, Any]] = []
            for m in matches:
                overlap = False
                for k in kept:
                    if abs(m["cx"] - k["cx"]) < max(10, m["width"] * 0.5) and abs(m["cy"] - k["cy"]) < max(10, m["height"] * 0.5):
                        overlap = True
                        break
                if not overlap:
                    kept.append(m)
            return kept

        return best

    def wait_image(
        self,
        template: str,
        timeout_sec: float = 10.0,
        confidence: float = 0.82,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        grayscale: bool = False,
        multi_scale: bool = False,
        state: str = "appear",  # appear | disappear
        poll_interval: float = 0.3,
    ) -> Optional[dict[str, Any]]:
        deadline = time.time() + max(0.2, timeout_sec)
        while time.time() <= deadline:
            self._check_stop()
            m = self.find_image(
                template=template,
                confidence=confidence,
                region=region,
                window_title=window_title,
                grayscale=grayscale,
                multi_scale=multi_scale,
            )
            if state == "appear" and isinstance(m, dict):
                return m
            if state == "disappear" and m is None:
                return {"found": False, "disappeared": True}
            time.sleep(poll_interval)
        return None

    def click_image(
        self,
        template: str,
        timeout_sec: float = 8.0,
        confidence: float = 0.82,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        grayscale: bool = False,
        multi_scale: bool = False,
        offset_x: int = 0,
        offset_y: int = 0,
        button: str = "left",
        clicks: int = 1,
    ) -> dict[str, Any]:
        found = self.wait_image(
            template=template,
            timeout_sec=timeout_sec,
            confidence=confidence,
            region=region,
            window_title=window_title,
            grayscale=grayscale,
            multi_scale=multi_scale,
            state="appear",
        )
        if not found:
            raise RuntimeError(f"在 {timeout_sec}s 内未在屏幕上匹配到图像: {template} (阈值={confidence})")
        tx = found["cx"] + int(offset_x)
        ty = found["cy"] + int(offset_y)
        self.input_engine.click(tx, ty, button=button, clicks=clicks)
        found["clicked_x"] = tx
        found["clicked_y"] = ty
        return found

    # ---- RapidOCR / Windows Native OCR Text Detection ----
    def scan_ocr(
        self,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        min_confidence: float = 0.45,
    ) -> list[dict[str, Any]]:
        self._check_stop()
        bgr, ox, oy = capture_screen(region=region, window_title=window_title)
        ocr = _get_ocr()
        if ocr == "winrt":
            return _winrt_ocr_fallback(bgr, ox, oy)
        raw_out = ocr(bgr)
        entries = _parse_ocr_entries(raw_out)
        items: list[dict[str, Any]] = []
        if not entries:
            return items
        for box, text, score in entries:
            if score < min_confidence:
                continue
            xs = [int(round(float(p[0]))) for p in box]
            ys = [int(round(float(p[1]))) for p in box]
            left, right = min(xs), max(xs)
            top, bottom = min(ys), max(ys)
            items.append(
                {
                    "text": text,
                    "confidence": round(score, 4),
                    "left": ox + left,
                    "top": oy + top,
                    "width": max(1, right - left),
                    "height": max(1, bottom - top),
                    "cx": ox + (left + right) // 2,
                    "cy": oy + (top + bottom) // 2,
                }
            )
        return items

    def read_text(
        self,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        separator: str = "\n",
        min_confidence: float = 0.45,
        clean_mode: str = "trim",
    ) -> str:
        items = self.scan_ocr(region=region, window_title=window_title, min_confidence=min_confidence)
        raw = separator.join(i["text"] for i in items)
        return clean_extracted_text(raw, clean_mode)

    def find_text(
        self,
        query: str,
        timeout_sec: float = 6.0,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        exact: bool = False,
        use_regex: bool = False,
        index: int = 0,
        min_confidence: float = 0.45,
    ) -> Optional[dict[str, Any]]:
        deadline = time.time() + max(0.2, timeout_sec)
        while time.time() <= deadline:
            self._check_stop()
            items = self.scan_ocr(region=region, window_title=window_title, min_confidence=min_confidence)
            matched = []
            for item in items:
                txt = item["text"]
                if use_regex:
                    ok = bool(re.search(query, txt, re.IGNORECASE))
                elif exact:
                    ok = txt.strip().lower() == query.strip().lower()
                else:
                    ok = query.strip().lower() in txt.lower()
                if ok:
                    matched.append(item)
            if len(matched) > index:
                return matched[index]
            time.sleep(0.35)
        return None

    def click_text(
        self,
        query: str,
        timeout_sec: float = 8.0,
        region: Optional[dict[str, int]] = None,
        window_title: str = "",
        exact: bool = False,
        use_regex: bool = False,
        index: int = 0,
        offset_x: int = 0,
        offset_y: int = 0,
        button: str = "left",
        clicks: int = 1,
        min_confidence: float = 0.45,
    ) -> dict[str, Any]:
        found = self.find_text(
            query=query,
            timeout_sec=timeout_sec,
            region=region,
            window_title=window_title,
            exact=exact,
            use_regex=use_regex,
            index=index,
            min_confidence=min_confidence,
        )
        if not found:
            raise RuntimeError(f"OCR 未在屏幕上找到文字: '{query}'")
        tx = found["cx"] + int(offset_x)
        ty = found["cy"] + int(offset_y)
        self.input_engine.click(tx, ty, button=button, clicks=clicks)
        found["clicked_x"] = tx
        found["clicked_y"] = ty
        return found
