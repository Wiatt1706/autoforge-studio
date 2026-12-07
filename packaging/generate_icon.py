"""Generate Apple/Google-grade flagship brand icons, Android adaptive icons & Inno Setup bitmaps."""
from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter


def _make_squircle_mask(sz: int, pad: int, power: float = 4.8) -> Image.Image:
    """True Apple-style continuous superellipse (squircle) alpha mask with razor-crisp AA edge."""
    mask = Image.new("L", (sz, sz), 0)
    cx = cy = (sz - 1) / 2.0
    rx = ry = (sz / 2.0) - pad
    px = mask.load()
    inv_rx = 1.0 / max(1.0, rx)
    inv_ry = 1.0 / max(1.0, ry)
    for y in range(sz):
        dy = abs((y - cy) * inv_ry)
        dy_p = dy ** power
        for x in range(sz):
            dx = abs((x - cx) * inv_rx)
            val = (dx ** power) + dy_p
            if val <= 0.985:
                px[x, y] = 255
            elif val < 1.015:
                t = max(0.0, min(1.0, (1.015 - val) / 0.030))
                px[x, y] = int(round(255 * t))
    return mask


def _draw_prism_a_glyph(canvas: Image.Image, scale_box: float = 1.0) -> None:
    """
    Draw the sculpted AutoForge Prism 'A' emblem:
    - Seamless unified pure porcelain-white geometric 'A' chevron (Apple precision symmetry)
    - Luminous sky-blue -> royal-cobalt kinetic forward prism nestled cleanly inside
    """
    sz = canvas.width
    s = (sz / 1024.0) * scale_box
    ox = (sz - 1024.0 * s) / 2.0
    oy = (sz - 1024.0 * s) / 2.0

    def pt(x: float, y: float) -> tuple[float, float]:
        return (ox + x * s, oy + y * s)

    # Single unified symmetric 'A' arch polygon with tangent circular crown
    # Crown center (512, 236), radius 46 -> left tangent ~(469, 218), right tangent ~(555, 218)
    crown_cx, crown_cy = pt(512, 240)
    crown_r = 45 * s
    arch_poly = [
        pt(470, 224),
        pt(554, 224),
        pt(786, 788),
        pt(676, 788),
        pt(512, 376),
        pt(348, 788),
        pt(238, 788),
    ]

    # Soft ambient Apple depth drop shadow
    sh_layer = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(sh_layer)
    sh_off = 18 * s
    sh_draw.polygon([(x, y + sh_off) for x, y in arch_poly], fill=(4, 10, 28, 120))
    sh_draw.ellipse(
        [crown_cx - crown_r, crown_cy - crown_r + sh_off, crown_cx + crown_r, crown_cy + crown_r + sh_off],
        fill=(4, 10, 28, 120),
    )
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=max(2, int(24 * s))))
    canvas.alpha_composite(sh_layer)

    # Unified seamless crisp porcelain-white 'A' chevron
    fg = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(fg)
    d.polygon(arch_poly, fill=(255, 255, 255, 255))
    d.ellipse([crown_cx - crown_r, crown_cy - crown_r, crown_cx + crown_r, crown_cy + crown_r], fill=(255, 255, 255, 255))

    # Subtle ambient glow behind the kinetic cobalt-sky automation prism
    prism_glow = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    pg = ImageDraw.Draw(prism_glow)
    prism_pts = [
        pt(424, 594),
        pt(568, 594),
        pt(622, 654),
        pt(568, 714),
        pt(424, 714),
        pt(468, 654),
    ]
    pg.polygon(prism_pts, fill=(56, 189, 248, 130))
    prism_glow = prism_glow.filter(ImageFilter.GaussianBlur(radius=max(2, int(28 * s))))
    canvas.alpha_composite(prism_glow)
    canvas.alpha_composite(fg)

    # Crisp dual-facet jewel kinetic arrow-bar (Sky Highlight top / Royal Blue base)
    d2 = ImageDraw.Draw(canvas)
    upper_facet = [
        pt(424, 596),
        pt(566, 596),
        pt(618, 654),
        pt(466, 654),
    ]
    lower_facet = [
        pt(466, 654),
        pt(618, 654),
        pt(566, 712),
        pt(424, 712),
    ]
    d2.polygon(upper_facet, fill=(125, 211, 252, 255))  # Luminous Sky Highlight
    d2.polygon(lower_facet, fill=(37, 99, 235, 255))    # Precision Royal Blue


def draw_brand_icon(size: int = 512) -> Image.Image:
    """Render flagship 2x-supersampled Apple-squircle + Prism 'A' icon."""
    hi = size * 2
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))

    # Rich deep sapphire-obsidian radial gradient canvas
    bg = Image.new("RGBA", (hi, hi), (12, 18, 34, 255))
    bpx = bg.load()
    cx_g, cy_g = hi * 0.30, hi * 0.16
    cx_b, cy_b = hi * 0.78, hi * 0.88
    max_d = hi * 0.95
    for y in range(hi):
        ty = y / float(hi)
        dy1 = (y - cy_g) / max_d
        dy2 = (y - cy_b) / max_d
        for x in range(hi):
            dx1 = (x - cx_g) / max_d
            dx2 = (x - cx_b) / max_d
            g1 = max(0.0, 1.0 - math.hypot(dx1, dy1) * 1.15) ** 2.1
            g2 = max(0.0, 1.0 - math.hypot(dx2, dy2) * 1.10) ** 2.0
            r = int(min(255, 11 + 14 * (1 - ty) + 28 * g1 + 18 * g2))
            g = int(min(255, 18 + 22 * (1 - ty) + 74 * g1 + 52 * g2))
            b = int(min(255, 38 + 42 * (1 - ty) + 178 * g1 + 128 * g2))
            bpx[x, y] = (r, g, b, 255)

    pad = int(hi * 0.045)
    sq_mask = _make_squircle_mask(hi, pad=pad, power=4.6)

    # Subtle Apple glass inner rim sheen
    inner_mask = _make_squircle_mask(hi, pad=pad + max(3, int(hi * 0.008)), power=4.6)
    rim = Image.new("RGBA", (hi, hi), (255, 255, 255, 0))
    rpx = rim.load()
    sm = sq_mask.load()
    im = inner_mask.load()
    for y in range(hi):
        top_falloff = max(0.18, 1.0 - (y / float(hi)) * 1.2)
        for x in range(hi):
            diff = max(0, sm[x, y] - im[x, y])
            if diff > 0:
                rpx[x, y] = (255, 255, 255, int(diff * 0.26 * top_falloff))

    bg.putalpha(sq_mask)
    img.alpha_composite(bg)
    img.alpha_composite(rim)

    _draw_prism_a_glyph(img, scale_box=0.92)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def draw_android_adaptive_foreground(size: int = 512) -> Image.Image:
    """Android Adaptive Icon foreground with 66% safe-zone centering (never clipped by circle/squircle masks!)."""
    hi = size * 2
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    _draw_prism_a_glyph(img, scale_box=0.68)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def draw_wizard_banner(icon_512: Image.Image) -> Image.Image:
    """164x314 refined Apple/Google minimalist installer sidebar banner."""
    w, h = 164, 314
    bg = Image.new("RGBA", (w, h), (15, 23, 42, 255))
    draw = ImageDraw.Draw(bg)

    for y in range(h):
        t = y / float(h)
        r = int(12 + 12 * (1 - t))
        g = int(20 + 26 * (1 - t) * (1 - t))
        b = int(42 + 56 * (1 - t))
        draw.line([(0, y), (w, y)], fill=(r, g, b, 255))

    # Centered flagship squircle emblem
    emblem = icon_512.resize((88, 88), Image.Resampling.LANCZOS)
    bg.alpha_composite(emblem, ((w - 88) // 2, 82))

    # Minimal refined accent indicator
    draw.rounded_rectangle([54, 192, w - 54, 196], radius=2, fill=(96, 165, 250, 220))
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
    fe_public = root / "frontend" / "public"
    fe_public.mkdir(parents=True, exist_ok=True)

    cfg_text = (root / "backend" / "app" / "config.py").read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', cfg_text)
    version = m.group(1) if m else "2.5.0"

    icon_512 = draw_brand_icon(512)
    ico_path = pkg_dir / "autoforge.ico"
    icon_512.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    icon_512.save(mobile_assets / "ic_launcher.png", format="PNG")
    draw_android_adaptive_foreground(512).save(mobile_assets / "ic_launcher_foreground.png", format="PNG")
    icon_512.save(fe_public / "icon-512.png", format="PNG")
    icon_512.resize((192, 192), Image.Resampling.LANCZOS).save(fe_public / "icon-192.png", format="PNG")
    draw_wizard_banner(icon_512).save(pkg_dir / "wizard_sidebar.bmp", format="BMP")
    draw_wizard_small(icon_512).save(pkg_dir / "wizard_small.bmp", format="BMP")
    write_pe_version_info(pkg_dir, version)
    print(f"Generated Apple/Google flagship icons & version_info.txt for v{version}")


if __name__ == "__main__":
    main()
