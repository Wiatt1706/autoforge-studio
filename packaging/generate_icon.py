"""Generate Apple/Google-grade flagship brand icons, Android adaptive icons & Inno Setup bitmaps."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

# Two folded ridges and the rising sun, shared by SVG and raster targets.
RIDGES = [
    ("#F5FFF9", [(8,46),(27,15),(34,26),(21,46)]),
    ("#74E4BF", [(25,46),(39,25),(56,46)]),
]


def draw_brand_icon(size=512, adaptive=False):
    image = Image.new("RGBA", (2048, 2048))
    draw = ImageDraw.Draw(image)
    scale = 23 if adaptive else 32
    offset = (2048 - 64 * scale) // 2
    if not adaptive:
        draw.rounded_rectangle((0, 0, 2047, 2047), radius=512, fill="#073F39")
    for color, points in RIDGES:
        draw.polygon([(offset+x*scale, offset+y*scale) for x,y in points], fill=color)
    draw.ellipse(tuple(offset+n*scale for n in (38,12,47,21)), fill="#FFD994")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def svg_icon():
    shapes = "".join(f'<polygon fill="{color}" points="' +
                     " ".join(f"{x},{y}" for x,y in points) + '"/>' for color, points in RIDGES)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<rect width="64" height="64" rx="16" fill="#073F39"/>' +
            shapes + '<circle cx="42.5" cy="16.5" r="4.5" fill="#FFD994"/></svg>')


def draw_wizard_banner(icon_512: Image.Image) -> Image.Image:
    """164x314 refined Apple/Google minimalist installer sidebar banner."""
    w, h = 164, 314
    bg = Image.new("RGBA", (w, h), (15, 23, 42, 255))
    draw = ImageDraw.Draw(bg)

    for y in range(h):
        t = y / float(h)
        r = int(12 + 12 * (1 - t))
        g = int(50 + 62 * (1 - t) * (1 - t))
        b = int(48 + 46 * (1 - t))
        draw.line([(0, y), (w, y)], fill=(r, g, b, 255))

    # Centered flagship squircle emblem
    emblem = icon_512.resize((88, 88), Image.Resampling.LANCZOS)
    bg.alpha_composite(emblem, ((w - 88) // 2, 82))

    # Minimal refined accent indicator
    draw.rounded_rectangle([54, 192, w - 54, 196], radius=2, fill=(116, 228, 191, 220))
    draw.rounded_rectangle([64, 206, w - 64, 209], radius=1, fill=(148, 163, 184, 110))
    return bg.convert("RGB")


def draw_wizard_small(icon_512: Image.Image) -> Image.Image:
    """55x58 crisp small header icon for Inno Setup."""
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
          StringStruct('CompanyName', 'Orlume Studio'),
          StringStruct('FileDescription', 'Orlume Studio Desktop Automation Engine'),
          StringStruct('FileVersion', '{v_str}'),
          StringStruct('InternalName', 'AutoForgeStudio'),
          StringStruct('LegalCopyright', 'Copyright (c) 2026 Orlume Studio. All rights reserved.'),
          StringStruct('OriginalFilename', 'AutoForgeStudio.exe'),
          StringStruct('ProductName', 'Orlume Studio'),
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
    fe_public = root / "frontend" / "public"
    fe_public.mkdir(parents=True, exist_ok=True)

    cfg_text = (root / "backend" / "app" / "config.py").read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', cfg_text)
    version = m.group(1) if m else "2.5.0"

    (fe_public / "icon.svg").write_text(svg_icon(), encoding="utf-8")
    icon_512 = draw_brand_icon(512)
    ico_path = pkg_dir / "autoforge.ico"
    icon_512.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    icon_512.save(mobile_assets / "ic_launcher.png", format="PNG")
    draw_brand_icon(512, adaptive=True).save(mobile_assets / "ic_launcher_foreground.png", format="PNG")
    icon_512.save(fe_public / "icon-512.png", format="PNG")
    icon_512.resize((192, 192), Image.Resampling.LANCZOS).save(fe_public / "icon-192.png", format="PNG")
    draw_wizard_banner(icon_512).save(pkg_dir / "wizard_banner.bmp", format="BMP")
    draw_wizard_small(icon_512).save(pkg_dir / "wizard_small.bmp", format="BMP")
    write_pe_version_info(pkg_dir, version)
    print(f"Generated Orlume icons & version_info.txt for v{version}")


if __name__ == "__main__":
    main()
