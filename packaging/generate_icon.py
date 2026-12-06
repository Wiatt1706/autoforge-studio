"""Generate crisp brand icons for Windows (.ico) and Android (launcher PNG) using Pillow."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def draw_brand_icon(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark-glass obsidian card
    pad = int(size * 0.04)
    radius = int(size * 0.22)
    draw.rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=(10, 15, 28, 255))

    # Subtle radial glow bands (sky -> indigo)
    for step in range(28, 0, -1):
        ratio = step / 28.0
        r = int(size * 0.44 * ratio)
        cx, cy = int(size * 0.50), int(size * 0.48)
        alpha = int(12 * (1.0 - ratio) + 4)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(56, 189, 248, alpha))

    # Outer precision hairline border
    border_w = max(2, int(size * 0.018))
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        outline=(56, 189, 248, 130),
        width=border_w,
    )

    # Geometric "AF" lightning/forge emblem (crisp vector polygon)
    s = size / 512.0
    bolt = [
        (286 * s, 92 * s),
        (146 * s, 282 * s),
        (246 * s, 282 * s),
        (222 * s, 420 * s),
        (368 * s, 224 * s),
        (268 * s, 224 * s),
    ]
    # Soft outer highlight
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

    # Small emerald status dot at top-right (IDEA active telemetry accent)
    dot_r = int(22 * s)
    dx, dy = int(388 * s), int(124 * s)
    draw.ellipse([dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r], fill=(52, 211, 153, 255))

    return img


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    pkg_dir = root / "packaging"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    mobile_assets = root / "mobile-app" / "assets"
    mobile_assets.mkdir(parents=True, exist_ok=True)

    icon_512 = draw_brand_icon(512)
    ico_path = pkg_dir / "autoforge.ico"
    icon_512.save(ico_path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    png_path = mobile_assets / "ic_launcher.png"
    icon_512.save(png_path, format="PNG")
    print(f"Generated: {ico_path}")
    print(f"Generated: {png_path}")


if __name__ == "__main__":
    main()
