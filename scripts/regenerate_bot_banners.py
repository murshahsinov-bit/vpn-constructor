from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "assets" / "bot"
OUT.mkdir(parents=True, exist_ok=True)

W, H = 1280, 640
BG = (9, 13, 22)
CARD = (17, 24, 39)
EMERALD = (16, 185, 129)
CYAN = (0, 229, 168)
VIOLET = (124, 92, 255)
BLUE = (37, 99, 235)
WHITE = (244, 247, 251)
MUTED = (170, 180, 198)

BOLD_FONT_PATH = Path(r"C:\Windows\Fonts\segoeuib.ttf")
REG_FONT_PATH = Path(r"C:\Windows\Fonts\segoeui.ttf")


def load_font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    if not path.exists():
        raise RuntimeError(f"Required font not found: {path}")
    return ImageFont.truetype(str(path), size=size)


def assert_renderable_text(font: ImageFont.FreeTypeFont, text: str) -> None:
    if "?" in text:
        raise AssertionError(f"Text contains question mark: {text!r}")
    # Must contain Cyrillic (real Russian text)
    if not any("\u0400" <= ch <= "\u04FF" for ch in text):
        raise AssertionError(f"Text has no Cyrillic characters: {text!r}")
    # Verify glyphs are actually renderable by this font (non-empty bbox/mask)
    bbox = font.getbbox(text)
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    if width <= 0 or height <= 0:
        raise AssertionError(f"Font rendered empty bbox for text: {text!r}")
    mask = font.getmask(text)
    if mask.size[0] <= 0 or mask.size[1] <= 0:
        raise AssertionError(f"Font produced empty mask for text: {text!r}")


def draw_glow(base: Image.Image, cx: int, cy: int, r: int, color: tuple[int, int, int], alpha: int) -> None:
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*color, alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=r * 0.35))
    base.alpha_composite(glow)


def make_banner(filename: str, badge: str, title: str, subtitle: str, accent: tuple[int, int, int] = EMERALD) -> Path:
    font_badge = load_font(BOLD_FONT_PATH, 28)
    font_title = load_font(BOLD_FONT_PATH, 72)
    font_sub = load_font(REG_FONT_PATH, 36)
    font_brand = load_font(BOLD_FONT_PATH, 30)
    font_small = load_font(REG_FONT_PATH, 24)

    # Hard checks before rendering
    brand = "TASKO VPN"
    for label, font, text in [
        ("badge", font_badge, badge),
        ("title", font_title, title),
        ("subtitle", font_sub, subtitle),
        ("brand", font_brand, brand),
    ]:
        if "?" in text:
            raise AssertionError(f"Text contains question mark: {text!r}")
        bbox = font.getbbox(text)
        if (bbox[2] - bbox[0]) <= 0 or (bbox[3] - bbox[1]) <= 0:
            raise AssertionError(f"Font rendered empty bbox for {label}: {text!r}")
    # Russian text fields must contain Cyrillic
    for label, text in [("badge", badge), ("title", title), ("subtitle", subtitle)]:
        if not any("\u0400" <= ch <= "\u04FF" for ch in text):
            raise AssertionError(f"Text has no Cyrillic characters for {label}: {text!r}")
    footer = "\u2022  \u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u043e  \u2022  \u0431\u044b\u0441\u0442\u0440\u043e  \u2022  \u0441\u0442\u0430\u0431\u0438\u043b\u044c\u043d\u043e"
    assert "?" not in footer
    assert any("\u0400" <= ch <= "\u04FF" for ch in footer)
    fb = font_small.getbbox(footer)
    if (fb[2] - fb[0]) <= 0 or (fb[3] - fb[1]) <= 0:
        raise AssertionError("Footer rendered empty")

    img = Image.new("RGBA", (W, H), (*BG, 255))
    draw = ImageDraw.Draw(img)

    # Background gradient
    for y in range(H):
        t = y / (H - 1)
        r = int(BG[0] * (1 - t) + 16 * t)
        g = int(BG[1] * (1 - t) + 20 * t)
        b = int(BG[2] * (1 - t) + 38 * t)
        draw.line([(0, y), (W, y)], fill=(r, g, b, 255))

    draw_glow(img, 980, 180, 260, VIOLET, 90)
    draw_glow(img, 860, 420, 240, BLUE, 70)
    draw_glow(img, 320, 320, 220, accent, 70)

    # Subtle grid
    grid = ImageDraw.Draw(img)
    for x in range(0, W, 64):
        grid.line([(x, 0), (x, H)], fill=(255, 255, 255, 10))
    for y in range(0, H, 64):
        grid.line([(0, y), (W, y)], fill=(255, 255, 255, 10))

    # Main card
    card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    x0, y0, x1, y1 = 64, 72, W - 64, H - 72
    cd.rounded_rectangle([x0, y0, x1, y1], radius=36, fill=(17, 24, 39, 210), outline=(255, 255, 255, 28), width=2)
    img.alpha_composite(card)
    draw = ImageDraw.Draw(img)

    # Accent line
    draw.rounded_rectangle([x0, y0, x1, y0 + 8], radius=8, fill=(*accent, 255))

    # Badge
    bx, by = 120, 132
    bpadx, bpady = 18, 10
    bb = draw.textbbox((0, 0), badge, font=font_badge)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    draw.rounded_rectangle(
        [bx, by, bx + bw + bpadx * 2, by + bh + bpady * 2],
        radius=16,
        fill=(accent[0], accent[1], accent[2], 40),
        outline=(accent[0], accent[1], accent[2], 160),
        width=2,
    )
    draw.text((bx + bpadx, by + bpady - 2), badge, font=font_badge, fill=(*CYAN, 255))

    # Title/subtitle
    draw.text((120, 240), title, font=font_title, fill=(*WHITE, 255))
    draw.text((120, 340), subtitle, font=font_sub, fill=(*MUTED, 255))

    # Brand
    draw.text((120, 470), "TASKO VPN", font=font_brand, fill=(*WHITE, 255))
    draw.text(
        (320, 476),
        "\u2022  \u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u043e  \u2022  \u0431\u044b\u0441\u0442\u0440\u043e  \u2022  \u0441\u0442\u0430\u0431\u0438\u043b\u044c\u043d\u043e",
        font=font_small,
        fill=(140, 200, 180, 255),
    )

    # Decorative emblem
    cx, cy = 980, 335
    for i, rad in enumerate([170, 130, 95]):
        a = 40 - i * 8
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=(accent[0], accent[1], accent[2], a), width=3)
    draw.ellipse([cx - 70, cy - 70, cx + 70, cy + 70], fill=(accent[0], accent[1], accent[2], 30), outline=(accent[0], accent[1], accent[2], 180), width=3)
    shield = [(cx, cy - 62), (cx + 52, cy - 36), (cx + 46, cy + 20), (cx, cy + 66), (cx - 46, cy + 20), (cx - 52, cy - 36)]
    draw.polygon(shield, fill=(10, 30, 40, 220), outline=(*CYAN, 220))
    draw.line([(cx - 20, cy + 2), (cx - 4, cy + 20), (cx + 28, cy - 18)], fill=(*CYAN, 255), width=6, joint="curve")
    for sx, sy, sr in [(850, 170, 5), (1120, 500, 4), (1080, 170, 3), (820, 500, 3)]:
        draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(*WHITE, 180))

    out = OUT / filename
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out


BANNERS = [
    ("menu_main.png", "\u0413\u041b\u0410\u0412\u041d\u041e\u0415 \u041c\u0415\u041d\u042e", "\u041f\u043e\u0434\u043a\u043b\u044e\u0447\u0435\u043d\u0438\u0435 \u0432 \u043e\u0434\u0438\u043d \u0442\u0430\u043f", "\u0411\u044b\u0441\u0442\u0440\u044b\u0439 \u0438 \u0437\u0430\u0449\u0438\u0449\u0451\u043d\u043d\u044b\u0439 \u0434\u043e\u0441\u0442\u0443\u043f \u043a \u0438\u043d\u0442\u0435\u0440\u043d\u0435\u0442\u0443"),
    ("menu_sub.png", "\u041f\u041e\u0414\u041f\u0418\u0421\u041a\u0410", "\u041c\u043e\u044f \u043f\u043e\u0434\u043f\u0438\u0441\u043a\u0430", "\u0421\u0442\u0430\u0442\u0443\u0441, \u0441\u0440\u043e\u043a \u0434\u0435\u0439\u0441\u0442\u0432\u0438\u044f \u0438 \u0432\u0430\u0448\u0430 \u0441\u0441\u044b\u043b\u043a\u0430 \u0434\u043e\u0441\u0442\u0443\u043f\u0430"),
    ("menu_trial.png", "\u041f\u0420\u041e\u0411\u041d\u042b\u0419 \u041f\u0415\u0420\u0418\u041e\u0414", "3 \u0434\u043d\u044f \u0431\u0435\u0441\u043f\u043b\u0430\u0442\u043d\u043e", "\u0410\u043a\u0442\u0438\u0432\u0438\u0440\u0443\u0439\u0442\u0435 \u043f\u0440\u043e\u0431\u043d\u044b\u0439 \u0434\u043e\u0441\u0442\u0443\u043f \u0431\u0435\u0437 \u043b\u0438\u0448\u043d\u0438\u0445 \u0448\u0430\u0433\u043e\u0432"),
    ("menu_tariffs.png", "\u0422\u0410\u0420\u0418\u0424\u042b", "\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0441\u0432\u043e\u0439 \u043f\u043b\u0430\u043d", "\u0413\u0438\u0431\u043a\u0438\u0435 \u0442\u0430\u0440\u0438\u0444\u044b TASKO VPN \u0434\u043b\u044f \u043b\u044e\u0431\u043e\u0433\u043e \u0441\u0446\u0435\u043d\u0430\u0440\u0438\u044f"),
    ("menu_ref.png", "\u0420\u0415\u0424\u0415\u0420\u0410\u041b\u042b", "\u041f\u0440\u0438\u0433\u043b\u0430\u0448\u0430\u0439\u0442\u0435 \u0434\u0440\u0443\u0437\u0435\u0439", "\u0414\u0435\u043b\u0438\u0442\u0435\u0441\u044c \u0441\u0441\u044b\u043b\u043a\u043e\u0439 \u0438 \u043f\u043e\u043b\u0443\u0447\u0430\u0439\u0442\u0435 \u0431\u043e\u043d\u0443\u0441\u044b"),
    ("menu_faq.png", "\u041f\u041e\u041c\u041e\u0429\u042c", "\u0412\u043e\u043f\u0440\u043e\u0441\u044b \u0438 \u043e\u0442\u0432\u0435\u0442\u044b", "\u0418\u043d\u0441\u0442\u0440\u0443\u043a\u0446\u0438\u0438 \u043f\u043e \u043f\u043e\u0434\u043a\u043b\u044e\u0447\u0435\u043d\u0438\u044e \u0438 \u0447\u0430\u0441\u0442\u044b\u0435 \u0432\u043e\u043f\u0440\u043e\u0441\u044b"),
    ("menu_promo.png", "\u0410\u041a\u0426\u0418\u0418", "\u0411\u043e\u043d\u0443\u0441\u044b \u0438 \u043f\u0440\u0435\u0434\u043b\u043e\u0436\u0435\u043d\u0438\u044f", "\u0421\u043f\u0435\u0446\u0438\u0430\u043b\u044c\u043d\u044b\u0435 \u0443\u0441\u043b\u043e\u0432\u0438\u044f \u0438 \u043f\u043e\u043b\u0435\u0437\u043d\u044b\u0435 \u043d\u043e\u0432\u043e\u0441\u0442\u0438 TASKO VPN"),
    ("menu_subcheck.png", "\u041f\u0420\u041e\u0412\u0415\u0420\u041a\u0410", "\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u043f\u043e\u0434\u043f\u0438\u0441\u043a\u0438", "\u041f\u043e\u0434\u043f\u0438\u0448\u0438\u0442\u0435\u0441\u044c \u043d\u0430 \u043a\u0430\u043d\u0430\u043b\u044b, \u0447\u0442\u043e\u0431\u044b \u043f\u043e\u043b\u0443\u0447\u0438\u0442\u044c \u0434\u043e\u0441\u0442\u0443\u043f"),
]


def main() -> int:
    # Explicit font load checks (required by task)
    bold = load_font(BOLD_FONT_PATH, 72)
    reg = load_font(REG_FONT_PATH, 36)
    print(f"bold_font={BOLD_FONT_PATH} ok")
    print(f"reg_font={REG_FONT_PATH} ok")

    rendered_probe = "\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0442\u0435\u043a\u0441\u0442\u0430 TASKO VPN"
    assert "?" not in rendered_probe
    assert_renderable_text(bold, rendered_probe)
    assert_renderable_text(reg, rendered_probe)
    print(f"probe_text={rendered_probe}")

    for name, badge, title, subtitle in BANNERS:
        for value in (badge, title, subtitle):
            assert "?" not in value, (name, value)
            assert any("\u0400" <= ch <= "\u04FF" for ch in value), (name, value)
        out = make_banner(name, badge, title, subtitle)
        size = out.stat().st_size
        print(f"saved={out} bytes={size}")

    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
