"""Presentation-only formatting. Never rewrite a saved step or its parameters."""
import re
import unicodedata
from typing import Any


_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2066-\u2069\ud800-\udfff\ufeff]")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_WESTERN = re.compile(r"[\xe4-\xef][\x80-\xbf\u2000-\u2122]")


def display_text(value: Any) -> str:
    text = str(value or "")
    # Only accept a strict, reversible decode of the entire label. Reading
    # valid UTF-8 Chinese as GB18030 typically yields 3 characters for every 2.
    if not text.isascii():
        encodings = ("latin1", "cp1252") if _WESTERN.search(text) else ("gb18030",)
        for encoding in encodings:
            try:
                fixed = text.encode(encoding).decode("utf-8")
                if (len(fixed) < len(text) and _HAN.search(fixed)
                        and fixed.encode().decode(encoding) == text):
                    text = fixed
                    break
            except UnicodeError:
                continue
    return unicodedata.normalize("NFC", " ".join(_UNSAFE.sub("", text).split()))
