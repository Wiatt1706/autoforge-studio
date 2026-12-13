"""Text cleanup shared by the recorder preview and the vision engine."""
import re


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
