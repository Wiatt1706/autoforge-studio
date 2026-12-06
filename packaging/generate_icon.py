"""Generate crisp brand icons & commercial Inno Setup installer bitmaps using Pillow."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def draw_brand_icon(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.04)
    radius = int(size * 0.22)
    draw.rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=(10, 15, 28, 255))

    for step in range(28, 0, -1):
        ratio = step / 28.0
        r = int(size * 0.44 * ratio)
        cx, cy = int(size * 0.50), int(size * 0.48)
        alpha = int(12 * (1.0 - ratio) + 4)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(56, 189, 248, alpha))

    border_w = max(2, int(size * 0.018))
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        outline=(56, 189, 248, 140),
        width=border_w,
    )

    s = size / 512.0
    bolt = [
        (286 * s, 92 * s),
        (146 * s, 282 * s),
        (246 * s, 282 * s),
        (222 * s, 420 * s),
        (368 * s, 224 * s),
        (268 * s, 224 * s),
    ]
    draw.polygon(bolt, fill=(56, 189, 248, 255))
    inner_bolt = [
        (276 * s, 128 * s),
        (178 * s, 264 * s),
        (264 * s, 264 * s),
        (244 * s, 382 * s),
        (338 * s, 242 * s),
        (252 * s, 242 * s),
    ]
    draw.polygon(inner_bolt, fill=(224, 242, 254, 255))

    dot_r = int(22 * s)
    dx, dy = int(388 * s), int(124 * s)
    draw.ellipse([dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r], fill=(52, 211, 153, 255))
    return img


def draw_wizard_banner(icon_512: Image.Image) -> Image.Image:
    """164x314 sleek dark obsidian vertical banner for Inno Setup modern wizard."""
    w, h = 164, 314
    bg = Image.new("RGBA", (w, h), (9, 14, 26, 255))
    draw = ImageDraw.Draw(bg)

    # Subtle vertical ambient gradient glow
    for y in range(h):
        t = y / float(h)
        r = int(9 + 10 * (1 - t))
        g = int(14 + 22 * (1 - t) * (1 - t))
        b = int(26 + 38 * (1 - t))
        draw.line([(0, y), (w, y)], fill=(r, g, b, 255))

    # Subtle geometric grid lines
    for gx in range(0, w, 24):
        draw.line([(gx, 0), (gx, h)], fill=(56, 189, 248, 16))
    for gy in range(0, h, 24):
        draw.line([(0, gy), (w, gy)], fill=(56, 189, 248, 16))

    # Right hairline accent
    draw.line([(w - 1, 0), (w - 1, h)], fill=(56, 189, 248, 90))

    # Centered brand emblem
    emblem = icon_512.resize((84, 84), Image.Resampling.LANCZOS)
    bg.alpha_composite(emblem, ((w - 84) // 2, 72))

    # Decorative minimal pill bars below logo
    draw.rounded_rectangle([32, 180, w - 32, 186], radius=3, fill=(56, 189, 248, 200))
    draw.rounded_rectangle([46, 198, w - 46, 202], radius=2, fill=(148, 163, 184, 130))
    draw.rounded_rectangle([54, 210, w - 54, 214], radius=2, fill=(148, 163, 184, 80))

    return bg.convert("RGB")


def draw_wizard_small(icon_512: Image.Image) -> Image.Image:
    """55x58 crisp small header icon replacing Inno Setup's default blue box."""
    w, h = 55, 58
    bg = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    emblem = icon_512.resize((52, 52), Image.Resampling.LANCZOS)
    bg.alpha_composite(emblem, (1, 3))
    return bg.convert("RGB")


def write_pe_version_info(pkg_dir: Path, version: str) -> None:
    parts = [int(p) for p in (version.lstrip("vV").split(".") + ["0", "0", "0"])[:3]]
    v_tuple = f"({parts[0]}, {parts[1]}, {parts[2]}, 0)"
    v_str = f"{parts[0]}.{parts[1]}.{parts[2]}.0"
    content = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v_tuple},
    prodvers={v_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404B0',
        [
          StringStruct('CompanyName', 'AutoForge Studio'),
          StringStruct('FileDescription', 'AutoForge Studio Desktop Automation Engine'),
          StringStruct('FileVersion', '{v_str}'),
          StringStruct('InternalName', 'AutoForgeStudio'),
          StringStruct('LegalCopyright', 'Copyright (c) 2026 AutoForge Studio. All rights reserved.'),
          StringStruct('OriginalFilename', 'AutoForgeStudio.exe'),
          StringStruct('ProductName', 'AutoForge Studio'),
          StringStruct('ProductVersion', '{version}')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""
    (pkg_dir / "version_info.txt").write_text(content, encoding="utf-8")


def main() -> None:
    import re

    root = Path(__file__).resolve().parent.parent
    pkg_dir = root / "packaging"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    mobile_assets = root / "mobile-app" / "assets"
    mobile_assets.mkdir(parents=True, exist_ok=True)

    cfg_text = (root / "backend" / "app" / "config.py").read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', cfg_text)
    version = m.group(1) if m else "2.2.1"

    icon_512 = draw_brand_icon(512)
    ico_path = pkg_dir / "autoforge.ico"
    icon_512.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    png_path = mobile_assets / "ic_launcher.png"
    icon_512.save(png_path, format="PNG")

    banner_path = pkg_dir / "wizard_banner.bmp"
    draw_wizard_banner(icon_512).save(banner_path, format="BMP")
    small_path = pkg_dir / "wizard_small.bmp"
    draw_wizard_small(icon_512).save(small_path, format="BMP")
    write_pe_version_info(pkg_dir, version)

    print(f"Generated brand assets & version_info.txt for v{version}")


if __name__ == "__main__":
    main()
