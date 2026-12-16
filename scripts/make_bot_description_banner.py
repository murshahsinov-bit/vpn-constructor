#!/usr/bin/env python3
"""Generate TASKO VPN Telegram bot description banner (640x360).

Style: dark cyber-minimalism, emerald accent #00E5A8, neon shield/grid.
Output: assets/bot_description_banner.png
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "bot_description_banner.png"
W, H = 640, 360

BG = (9, 13, 22)
BG2 = (14, 20, 34)
CARD = (17, 24, 39)
EMERALD = (0, 229, 168)
EMERALD_SOFT = (16, 185, 129)
WHITE = (236, 244, 255)
MUTED = (154, 170, 194)
LINE = (60, 90, 120)


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/seguibl.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/DejaVuSans-Bold.ttf" if bold else "C:/Windows/Fonts/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for p in candidates:
        try:
            return ImageFont.truetype(p, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def lerp(a: int, b: int, t: float) -> int:
    return int(a + (b - a) * t)


def draw_background(img: Image.Image) -> None:
    px = img.load()
    for y in range(H):
        t = y / max(1, H - 1)
        r = lerp(BG[0], BG2[0], t)
        g = lerp(BG[1], BG2[1], t)
        b = lerp(BG[2], BG2[2], t)
        for x in range(W):
            # subtle horizontal vignette
            dx = abs(x - W * 0.35) / (W * 0.65)
            dark = 1.0 - 0.18 * min(1.0, dx * dx)
            px[x, y] = (int(r * dark), int(g * dark), int(b * dark))


def draw_grid(draw: ImageDraw.ImageDraw) -> None:
    step = 40
    for x in range(0, W, step):
        draw.line([(x, 0), (x, H)], fill=(35, 52, 72), width=1)
    for y in range(0, H, step):
        draw.line([(0, y), (W, y)], fill=(35, 52, 72), width=1)
    # accent lines
    for x in range(0, W, step * 4):
        draw.line([(x, 0), (x, H)], fill=(0, 120, 90), width=1)
    for y in range(0, H, step * 4):
        draw.line([(0, y), (W, y)], fill=(0, 120, 90), width=1)


def glow_ellipse(img: Image.Image, box: tuple[int, int, int, int], color: tuple[int, int, int], alpha: int) -> None:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse(box, fill=(*color, alpha))
    img.alpha_composite(layer)


def draw_shield(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int) -> None:
    # Outer shield shape (simple polygonal shield)
    w = size
    h = int(size * 1.18)
    top = cy - h // 2
    left = cx - w // 2
    right = cx + w // 2
    mid_y = cy + h // 8
    bottom = cy + h // 2
    pts = [
        (left, top + int(h * 0.08)),
        (cx, top),
        (right, top + int(h * 0.08)),
        (right, mid_y),
        (cx, bottom),
        (left, mid_y),
    ]
    # outer glow border
    draw.polygon(pts, outline=EMERALD, fill=(12, 28, 36))
    # inner shield
    inset = 10
    pts2 = [
        (left + inset, top + int(h * 0.10)),
        (cx, top + inset),
        (right - inset, top + int(h * 0.10)),
        (right - inset, mid_y - 2),
        (cx, bottom - inset),
        (left + inset, mid_y - 2),
    ]
    draw.polygon(pts2, outline=(60, 200, 150), fill=(16, 34, 40))
    # inner circuit lines
    draw.line([(cx, top + 26), (cx, bottom - 26)], fill=EMERALD, width=2)
    draw.line([(left + 28, cy - 10), (right - 28, cy - 10)], fill=(0, 180, 130), width=2)
    draw.line([(left + 36, cy + 24), (right - 36, cy + 24)], fill=(0, 140, 105), width=1)
    # check mark
    draw.line([(cx - 26, cy + 2), (cx - 6, cy + 24)], fill=EMERALD, width=4)
    draw.line([(cx - 6, cy + 24), (cx + 34, cy - 22)], fill=EMERALD, width=4)
    # corner nodes
    for (px, py) in [(cx, top + 10), (right - 12, top + int(h * 0.10)), (left + 12, top + int(h * 0.10)), (cx, bottom - 12)]:
        r = 3
        draw.ellipse([px - r, py - r, px + r, py + r], fill=EMERALD)


def center_text(draw: ImageDraw.ImageDraw, y: int, text: str, font: ImageFont.ImageFont, fill: tuple[int, int, int]) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    w = bbox[2] - bbox[0]
    x = (W - w) // 2
    draw.text((x, y), text, font=font, fill=fill)


def draw_plaque(draw: ImageDraw.ImageDraw, cx: int, y: int, text: str, font: ImageFont.ImageFont) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 22, 10
    x0 = cx - tw // 2 - pad_x
    y0 = y - pad_y
    x1 = cx + tw // 2 + pad_x
    y1 = y + th + pad_y
    radius = 18
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=(10, 45, 38), outline=EMERALD, width=2)
    draw.text((cx - tw // 2, y - bbox[1]), text, font=font, fill=EMERALD)


def main() -> None:
    img = Image.new("RGBA", (W, H), (*BG, 255))
    draw_background(img)
    draw = ImageDraw.Draw(img)

    # Grid on a separate layer for subtlety
    grid_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    grid_draw = ImageDraw.Draw(grid_layer)
    draw_grid(grid_draw)
    img.alpha_composite(Image.blend(Image.new("RGBA", (W, H), (0, 0, 0, 0)), grid_layer, 0.22))
    draw = ImageDraw.Draw(img)

    # Glows
    glow_ellipse(img, (W // 2 - 220, -40, W // 2 + 220, 260), EMERALD, 28)
    glow_ellipse(img, (W // 2 - 120, 30, W // 2 + 120, 240), EMERALD_SOFT, 22)
    glow_ellipse(img, (-80, 180, 260, 420), (0, 120, 180), 18)
    glow_ellipse(img, (420, 180, 760, 420), (0, 120, 180), 14)
    draw = ImageDraw.Draw(img)

    # Shield emblem
    draw_shield(draw, W // 2, 108, 118)

    # Text
    title_font = load_font(54, bold=True)
    sub_font = load_font(20, bold=False)
    plaque_font = load_font(20, bold=True)
    small_font = load_font(14, bold=False)

    center_text(draw, 196, "TASKO VPN", title_font, WHITE)
    center_text(draw, 258, "Одно касание · Auto-маршрутизация · Smart-DNS для ИИ", sub_font, MUTED)
    draw_plaque(draw, W // 2, 304, "3 дня бесплатно", plaque_font)

    # Top/bottom accent lines
    draw.line([(0, 0), (W, 0)], fill=EMERALD, width=3)
    draw.line([(0, H - 2), (W, H - 2)], fill=(0, 120, 90), width=2)

    # Small corner label
    draw.text((18, 14), "TASKO", font=small_font, fill=(90, 140, 130))
    draw.text((W - 74, 14), "SECURE", font=small_font, fill=(90, 140, 130))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(OUT, format="PNG", optimize=True)
    print(f"saved:{OUT}")
    print(f"size:{img.size[0]}x{img.size[1]}")


if __name__ == "__main__":
    main()
