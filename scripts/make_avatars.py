from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "avatars"
OUT.mkdir(parents=True, exist_ok=True)

BG = (9, 13, 22)
SURFACE = (17, 24, 39)
GREEN = (16, 185, 129)
GREEN2 = (52, 211, 153)
CYAN = (56, 189, 248)
WHITE = (232, 237, 246)
MUTED = (140, 152, 170)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def radial_bg(size=1024):
    img = Image.new("RGBA", (size, size), BG + (255,))
    px = img.load()
    cx = cy = size / 2
    maxd = math.sqrt(cx * cx + cy * cy)
    for y in range(size):
        for x in range(size):
            d = math.sqrt((x - cx) ** 2 + (y - cy) ** 2) / maxd
            t = min(1.0, d)
            c = lerp((14, 22, 38), BG, t)
            px[x, y] = c + (255,)
    return img


def add_grid(img, step=64, alpha=18):
    draw = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    for x in range(0, w, step):
        draw.line([(x, 0), (x, h)], fill=(255, 255, 255, alpha), width=1)
    for y in range(0, h, step):
        draw.line([(0, y), (w, y)], fill=(255, 255, 255, alpha), width=1)
    # fade edges for circle crop safety
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((40, 40, w - 40, h - 40), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(60))
    grid = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid, "RGBA")
    for x in range(0, w, step):
        gd.line([(x, 0), (x, h)], fill=(255, 255, 255, alpha), width=1)
    for y in range(0, h, step):
        gd.line([(0, y), (w, y)], fill=(255, 255, 255, alpha), width=1)
    img.alpha_composite(grid, (0, 0))
    return img


def glow_circle(img, center, radius, color, blur=60, alpha=90):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")
    cx, cy = center
    d.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=color + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    img.alpha_composite(layer)
    return img


def ring(img, center, radius, width, color, alpha=255):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")
    cx, cy = center
    bbox = (cx - radius, cy - radius, cx + radius, cy + radius)
    d.ellipse(bbox, outline=color + (alpha,), width=width)
    img.alpha_composite(layer)
    return img


def rounded_rect(draw, bbox, radius, fill=None, outline=None, width=1):
    draw.rounded_rectangle(bbox, radius=radius, fill=fill, outline=outline, width=width)


def draw_shield(draw, cx, cy, size, fill, outline, outline_w=4):
    # Shield path approximated by polygon
    top = cy - size * 0.62
    bottom = cy + size * 0.72
    left = cx - size * 0.52
    right = cx + size * 0.52
    mid_y = cy + size * 0.15
    pts = [
        (cx, top),
        (right, top + size * 0.18),
        (right, mid_y),
        (cx, bottom),
        (left, mid_y),
        (left, top + size * 0.18),
    ]
    draw.polygon(pts, fill=fill, outline=outline)
    # redraw outline thicker
    if outline and outline_w > 0:
        # draw lines
        for i in range(len(pts)):
            a = pts[i]
            b = pts[(i + 1) % len(pts)]
            draw.line([a, b], fill=outline, width=outline_w, joint="curve")
    return pts


def draw_check(draw, cx, cy, size, color, width=10):
    pts = [(cx - size * 0.28, cy + size * 0.02), (cx - size * 0.05, cy + size * 0.24), (cx + size * 0.34, cy - size * 0.22)]
    draw.line(pts, fill=color, width=width, joint="curve")


def draw_bolt(draw, cx, cy, size, color):
    pts = [
        (cx + size * 0.05, cy - size * 0.42),
        (cx - size * 0.18, cy + size * 0.02),
        (cx + size * 0.02, cy + size * 0.02),
        (cx - size * 0.08, cy + size * 0.42),
        (cx + size * 0.22, cy - size * 0.06),
        (cx + size * 0.00, cy - size * 0.06),
    ]
    draw.polygon(pts, fill=color)


def draw_chat_bubble(draw, cx, cy, size, fill, outline, width=4):
    w = size * 0.72
    h = size * 0.52
    bbox = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    draw.rounded_rectangle(bbox, radius=size * 0.12, fill=fill, outline=outline, width=width)
    tail = [(cx - w * 0.15, cy + h / 2 - 2), (cx - w * 0.35, cy + h / 2 + size * 0.18), (cx + w * 0.05, cy + h / 2 - 2)]
    draw.polygon(tail, fill=fill)
    draw.line(tail, fill=outline, width=width, joint="curve")


def draw_orbit(draw, cx, cy, r, color, width=3, alpha=180, arc=None):
    bbox = (cx - r, cy - r, cx + r, cy + r)
    if arc is None:
        draw.arc(bbox, 0, 360, fill=color + (alpha,), width=width)
    else:
        draw.arc(bbox, arc[0], arc[1], fill=color + (alpha,), width=width)


def center_text(draw, text, cx, cy, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    w = bbox[2] - bbox[0]
    h = bbox[3] - bbox[1]
    draw.text((cx - w / 2, cy - h / 2 - bbox[1]), text, font=font, fill=fill)


def load_font(size, bold=False):
    candidates = [
        "C:/Windows/Fonts/Manrope-Bold.ttf" if bold else "C:/Windows/Fonts/Manrope-SemiBold.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/Inter-Bold.ttf" if bold else "C:/Windows/Fonts/Inter-Regular.ttf",
    ]
    for p in candidates:
        try:
            return ImageFont.truetype(p, size=size)
        except Exception:
            pass
    return ImageFont.load_default()


from PIL import ImageFont


def base_canvas():
    img = radial_bg(1024)
    # subtle vignette
    vignette = Image.new("RGBA", img.size, (0, 0, 0, 0))
    vd = ImageDraw.Draw(vignette, "RGBA")
    vd.ellipse((-120, -120, 1144, 1144), outline=(16, 185, 129, 35), width=2)
    vd.ellipse((-60, -60, 1084, 1084), outline=(255, 255, 255, 10), width=1)
    img.alpha_composite(vignette)

    # grid
    grid = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid, "RGBA")
    for x in range(0, 1024, 64):
        gd.line([(x, 0), (x, 1024)], fill=(255, 255, 255, 12), width=1)
    for y in range(0, 1024, 64):
        gd.line([(0, y), (1024, y)], fill=(255, 255, 255, 12), width=1)
    # radial fade mask for grid
    mask = Image.new("L", (1024, 1024), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((80, 80, 944, 944), fill=170)
    mask = mask.filter(ImageFilter.GaussianBlur(80))
    img.paste(Image.alpha_composite(Image.new("RGBA", img.size, (0, 0, 0, 0)), grid), (0, 0), mask)

    # glows
    glow_circle(img, (512, 430), 240, GREEN, blur=90, alpha=70)
    glow_circle(img, (512, 430), 120, GREEN2, blur=50, alpha=55)
    glow_circle(img, (760, 720), 140, CYAN, blur=80, alpha=25)
    return img


def finalize(img, name):
    # circular-safe vignette darken corners
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay, "RGBA")
    od.ellipse((0, 0, 1024, 1024), outline=(255, 255, 255, 18), width=3)
    img.alpha_composite(overlay)
    out = OUT / name
    img.convert("RGB").save(out, format="PNG", optimize=True)
    print("saved", out, out.stat().st_size)


def make_main():
    img = base_canvas()
    d = ImageDraw.Draw(img, "RGBA")
    cx, cy = 512, 450
    # outer ring
    ring(img, (cx, cy), 300, 2, (255, 255, 255), 28)
    ring(img, (cx, cy), 300, 6, GREEN, 45)
    # shield
    shield_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shield_layer, "RGBA")
    draw_shield(sd, cx, cy, 250, fill=(17, 24, 39, 235), outline=GREEN + (220,), outline_w=8)
    img.alpha_composite(shield_layer)
    # inner shield border
    shield2 = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd2 = ImageDraw.Draw(shield2, "RGBA")
    draw_shield(sd2, cx, cy, 210, fill=(13, 20, 32, 180), outline=(255, 255, 255, 30), outline_w=2)
    img.alpha_composite(shield2)
    # bolt
    bolt = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(bolt, "RGBA")
    draw_bolt(bd, cx + 2, cy + 10, 210, GREEN)
    img.alpha_composite(bolt)
    # small spark dots
    for (x, y, r, col, a) in [(760, 280, 5, GREEN2, 220), (290, 680, 4, CYAN, 160), (730, 700, 3, WHITE, 120)]:
        dd = ImageDraw.Draw(img, "RGBA")
        dd.ellipse((x - r, y - r, x + r, y + r), fill=col + (a,))
    # label
    font = load_font(64, bold=True)
    small = load_font(28, bold=False)
    center_text(ImageDraw.Draw(img, "RGBA"), "TASKO VPN", cx, 800, font, WHITE + (235,))
    center_text(ImageDraw.Draw(img, "RGBA"), "ЗАЩИЩЁННОЕ ПОДКЛЮЧЕНИЕ", cx, 860, small, (160, 175, 195, 220))
    # top accent line
    d2 = ImageDraw.Draw(img, "RGBA")
    d2.rounded_rectangle((cx - 90, 760, cx + 90, 766), radius=3, fill=GREEN + (200,))
    finalize(img, "avatar_main_channel.png")


def make_reserve():
    img = base_canvas()
    cx, cy = 512, 445
    # double ring to suggest reserve/backup
    ring(img, (cx, cy), 320, 2, CYAN, 40)
    ring(img, (cx, cy), 300, 6, GREEN, 40)
    ring(img, (cx, cy), 272, 2, (255, 255, 255, 22)[0:3], 22)
    # dashed orbit arc (manual)
    arc_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ad = ImageDraw.Draw(arc_layer, "RGBA")
    for start in range(20, 360, 24):
        ad.arc((cx - 300, cy - 300, cx + 300, cy + 300), start, start + 10, fill=CYAN + (120,), width=4)
    img.alpha_composite(arc_layer)
    # shield
    shield_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shield_layer, "RGBA")
    draw_shield(sd, cx, cy, 250, fill=(17, 24, 39, 235), outline=CYAN + (210,), outline_w=8)
    img.alpha_composite(shield_layer)
    shield2 = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd2 = ImageDraw.Draw(shield2, "RGBA")
    draw_shield(sd2, cx, cy, 210, fill=(13, 20, 32, 180), outline=(255, 255, 255, 30), outline_w=2)
    img.alpha_composite(shield2)
    # reserve symbol: two arrows / sync-like
    sym = Image.new("RGBA", img.size, (0, 0, 0, 0))
    s = ImageDraw.Draw(sym, "RGBA")
    # circular arrows simplified
    r = 78
    s.arc((cx - r, cy - r + 10, cx + r, cy + r + 10), 220, 500, fill=GREEN + (240,), width=10)
    s.arc((cx - r, cy - r + 10, cx + r, cy + r + 10), 40, 320, fill=GREEN + (120,), width=10)
    # arrow heads
    s.polygon([(cx + r - 8, cy - 30), (cx + r + 28, cy - 10), (cx + r - 18, cy + 8)], fill=GREEN + (240,))
    s.polygon([(cx - r + 8, cy + 48), (cx - r - 28, cy + 28), (cx - r + 18, cy + 10)], fill=GREEN + (240,))
    # center dot
    s.ellipse((cx - 10, cy, cx + 10, cy + 20), fill=CYAN + (220,))
    img.alpha_composite(sym)
    # labels
    font = load_font(64, bold=True)
    small = load_font(28, bold=False)
    center_text(ImageDraw.Draw(img, "RGBA"), "TASKO VPN", cx, 800, font, WHITE + (235,))
    center_text(ImageDraw.Draw(img, "RGBA"), "РЕЗЕРВНЫЙ КАНАЛ", cx, 860, small, (140, 210, 235, 230))
    d2 = ImageDraw.Draw(img, "RGBA")
    d2.rounded_rectangle((cx - 90, 760, cx + 90, 766), radius=3, fill=CYAN + (200,))
    finalize(img, "avatar_reserve_channel.png")


def make_bot():
    img = base_canvas()
    cx, cy = 512, 445
    ring(img, (cx, cy), 300, 6, GREEN, 45)
    ring(img, (cx, cy), 320, 2, (255, 255, 255), 20)
    # shield
    shield_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shield_layer, "RGBA")
    draw_shield(sd, cx, cy, 250, fill=(17, 24, 39, 235), outline=GREEN + (220,), outline_w=8)
    img.alpha_composite(shield_layer)
    shield2 = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd2 = ImageDraw.Draw(shield2, "RGBA")
    draw_shield(sd2, cx, cy, 210, fill=(13, 20, 32, 180), outline=(255, 255, 255, 30), outline_w=2)
    img.alpha_composite(shield2)
    # chat bubble inside shield
    bub = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(bub, "RGBA")
    draw_chat_bubble(bd, cx, cy + 10, 210, fill=(20, 30, 48, 230), outline=GREEN2 + (220,), width=5)
    # bot eyes/dots
    for dx in (-34, 0, 34):
        r = 10 if dx != 0 else 10
        bd.ellipse((cx + dx - r, cy - 5 - r, cx + dx + r, cy - 5 + r), fill=GREEN + (240,))
    # antenna
    bd.line([(cx, cy - 105), (cx, cy - 145)], fill=GREEN2 + (220,), width=5)
    bd.ellipse((cx - 10, cy - 160, cx + 10, cy - 140), fill=CYAN + (230,))
    img.alpha_composite(bub)
    # labels
    font = load_font(64, bold=True)
    small = load_font(28, bold=False)
    center_text(ImageDraw.Draw(img, "RGBA"), "TASKO VPN", cx, 800, font, WHITE + (235,))
    center_text(ImageDraw.Draw(img, "RGBA"), "БОТ ПОДКЛЮЧЕНИЯ", cx, 860, small, (160, 200, 180, 230))
    d2 = ImageDraw.Draw(img, "RGBA")
    d2.rounded_rectangle((cx - 90, 760, cx + 90, 766), radius=3, fill=GREEN + (200,))
    finalize(img, "avatar_bot.png")


def main():
    make_main()
    make_reserve()
    make_bot()


if __name__ == "__main__":
    main()
