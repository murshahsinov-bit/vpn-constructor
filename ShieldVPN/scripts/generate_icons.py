# -*- coding: utf-8 -*-
"""TASKO VPN launcher/status icons: matte obsidian shield with a thin emerald T.

Run from any directory: python ShieldVPN/scripts/generate_icons.py
No gradients, no glints, no shadows -- flat shapes on #090D16.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RES = Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "res"

DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}

CANVAS = "#090D16"
SURFACE = "#111827"
ACCENT = "#10B981"
WHITE = "#E8EDF6"


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def draw_shield(size: int, *, status: bool = False) -> Image.Image:
    """Flat shield silhouette + emerald outline + letter T."""
    image = Image.new("RGBA", (size, size), CANVAS)
    draw = ImageDraw.Draw(image)

    # Adaptive icon safe zone: keep the mark inside ~66% of the canvas.
    inset = int(size * 0.17)
    top = int(size * 0.20)
    bottom = int(size * 0.82)
    mid_x = size / 2
    outline = max(2, round(size * 0.035))

    body = [
        (mid_x, top),
        (size - inset, top + int(size * 0.08)),
        (size - inset, int(size * 0.56)),
        (mid_x, bottom),
        (inset, int(size * 0.56)),
        (inset, top + int(size * 0.08)),
    ]
    draw.polygon(body, fill=SURFACE, outline=ACCENT, width=outline)
    draw.line(body + [body[0]], fill=ACCENT, width=outline, joint="curve")

    if status:
        # Status-bar glyph is tiny, so the letter carries the identity.
        return image

    label = "T"
    font = _font(int(size * 0.34))
    box = draw.textbbox((0, 0), label, font=font)
    text_w = box[2] - box[0]
    text_h = box[3] - box[1]
    draw.text(
        (mid_x - text_w / 2 - box[0], int(size * 0.40) - text_h / 2 - box[1]),
        label,
        font=font,
        fill=WHITE if not status else ACCENT,
    )
    return image


def _save_png(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGBA").save(path, format="PNG", optimize=True)


def main() -> None:
    for density, scale in DENSITIES.items():
        launcher_size = round(48 * scale)
        foreground_size = round(108 * scale)
        banner_size = round(432 * scale)
        mipmap = RES / f"mipmap-{density}"

        launcher = draw_shield(launcher_size * 4).resize(
            (launcher_size, launcher_size), Image.Resampling.LANCZOS
        )
        _save_png(launcher, mipmap / "ic_launcher.png")
        _save_png(launcher, mipmap / "ic_launcher_round.png")

        foreground = draw_shield(foreground_size * 2).resize(
            (foreground_size, foreground_size), Image.Resampling.LANCZOS
        )
        _save_png(foreground, mipmap / "ic_launcher_foreground.png")
        _save_png(foreground, mipmap / "ic_banner_foreground.png")

        status_size = max(24, round(24 * scale))
        status = draw_shield(status_size * 4, status=True).resize(
            (status_size, status_size), Image.Resampling.LANCZOS
        )
        _save_png(status, RES / f"drawable-{density}" / "ic_stat_name.png")

        banner = draw_shield(banner_size).resize(
            (banner_size, banner_size), Image.Resampling.LANCZOS
        )
        if density == "xhdpi":
            _save_png(banner, RES / "mipmap-xhdpi" / "ic_banner.png")

    web = draw_shield(512)
    web_path = RES.parent / "ic_launcher-web.png"
    _save_png(web, web_path)

    # The public site serves this as /icon.png from the same worker archive.
    site_icon = Path(__file__).resolve().parents[2] / "site" / "icon.png"
    _save_png(web, site_icon)
    print(f" icons written: {RES}")


if __name__ == "__main__":
    main()
