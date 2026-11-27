"""Создаёт фирменные PNG для экранов Telegram-бота TASKO VPN.

Только стандартная библиотека: компактный растеризатор + PNG-кодер.
Это позволяет воспроизводить картинки без внешних API и зависимостей.

Арт-дирекшн (см. .opencode/skills/bot-visual-assets): матовый обсидиан
#090D16, стеклянные поверхности #111827, один изумрудный акцент #10B981,
мягкое студийное освещение, чистый воздух вокруг объекта. Никакого текста,
букв, матриц, неона и замочков.

Запуск: python scripts/make_bot_art.py
Результат: assets/bot/*.png
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "assets" / "bot"
SIZE = 1024
SS = 2  # суперсэмплинг: рисуем в 2x и усредняем
W = H = SIZE * SS

BG = (9, 13, 22)          # #090D16
SURFACE = (17, 24, 39)    # #111827
SURFACE_LIGHT = (26, 35, 53)
EMERALD = (16, 185, 129)  # #10B981
MINT = (110, 231, 183)
DEEP = (4, 47, 46)
WHITE = (226, 241, 255)
SLATE = (100, 116, 139)


def n(x: float, y: float) -> tuple[float, float]:
    """Нормализованные координаты 0..1 в пиксели суперсэмплированного холста."""
    return x * W, y * H


def write_png(path: Path, width: int, height: int, pixels: bytearray) -> None:
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # фильтр PNG: None
        raw.extend(pixels[y * stride : (y + 1) * stride])

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


class Canvas:
    def __init__(self) -> None:
        self.buf = bytearray()
        for y in range(H):
            # Почти ровный фон: допустим только +/-1 уровень для мягкого света.
            lift = 1 if y < H * 0.45 else 0
            row = bytes(BG[i] + lift for i in range(3))
            self.buf.extend(row * W)

    def blend(self, x: float, y: float, color: tuple[int, int, int], alpha: int = 255) -> None:
        if alpha <= 0 or x < 0 or y < 0 or x >= W or y >= H:
            return
        i = (int(y) * W + int(x)) * 3
        if alpha >= 255:
            self.buf[i : i + 3] = bytes(color)
            return
        a = alpha / 255.0
        for k in range(3):
            self.buf[i + k] = int(self.buf[i + k] * (1 - a) + color[k] * a)

    def rect(self, x0: float, y0: float, x1: float, y1: float,
             color: tuple[int, int, int], alpha: int = 255) -> None:
        for y in range(max(0, int(y0)), min(H, int(y1) + 1)):
            for x in range(max(0, int(x0)), min(W, int(x1) + 1)):
                self.blend(x, y, color, alpha)

    def circle(self, cx: float, cy: float, r: float,
               color: tuple[int, int, int], alpha: int = 255) -> None:
        r2 = r * r
        for y in range(max(0, int(cy - r)), min(H, int(cy + r) + 1)):
            dy = y + 0.5 - cy
            for x in range(max(0, int(cx - r)), min(W, int(cx + r) + 1)):
                dx = x + 0.5 - cx
                if dx * dx + dy * dy <= r2:
                    self.blend(x, y, color, alpha)

    def polygon(self, pts: list[tuple[float, float]],
                color: tuple[int, int, int], alpha: int = 255) -> None:
        y0 = max(0, int(min(p[1] for p in pts)))
        y1 = min(H - 1, int(max(p[1] for p in pts)))
        count = len(pts)
        for y in range(y0, y1 + 1):
            yc = y + 0.5
            xs: list[float] = []
            for i in range(count):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % count]
                if (ay <= yc < by) or (by <= yc < ay):
                    xs.append(ax + (yc - ay) * (bx - ax) / (by - ay))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                xa = max(0, int(xs[k]))
                xb = min(W - 1, int(xs[k + 1]))
                for x in range(xa, xb + 1):
                    self.blend(x, y, color, alpha)

    def rrect(self, x0: float, y0: float, x1: float, y1: float, r: float,
              color: tuple[int, int, int], alpha: int = 255) -> None:
        self.rect(x0 + r, y0, x1 - r, y1, color, alpha)
        self.rect(x0, y0 + r, x1, y1 - r, color, alpha)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.circle(cx, cy, r, color, alpha)

    def line(self, x0: float, y0: float, x1: float, y1: float, width: float,
             color: tuple[int, int, int], alpha: int = 255) -> None:
        length = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(length / max(1.0, width * 0.4)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                        width / 2, color, alpha)

    def ring(self, cx: float, cy: float, radius: float, width: float,
             color: tuple[int, int, int], alpha: int = 255,
             arc: tuple[float, float] | None = None) -> None:
        start, end = arc if arc else (0.0, 2 * math.pi)
        steps = max(24, int((end - start) * radius / max(1.0, width * 0.45)))
        for i in range(steps + 1):
            a = start + (end - start) * i / steps
            self.circle(cx + math.cos(a) * radius, cy + math.sin(a) * radius,
                        width / 2, color, alpha)

    def glow(self, cx: float, cy: float, radius: float,
             color: tuple[int, int, int], strength: int = 40) -> None:
        r2 = radius * radius
        for y in range(max(0, int(cy - radius)), min(H, int(cy + radius) + 1)):
            dy = y + 0.5 - cy
            for x in range(max(0, int(cx - radius)), min(W, int(cx + radius) + 1)):
                dx = x + 0.5 - cx
                d2 = dx * dx + dy * dy
                if d2 < r2:
                    falloff = 1 - math.sqrt(d2) / radius
                    self.blend(x, y, color, int(strength * falloff * falloff))

    def microgrid(self) -> None:
        """Почти невидимая сетка: убирает бандинг на больших тёмных полях."""
        step = 96 * SS
        for p in range(step, W, step):
            self.rect(p, 0, p + SS, H, SLATE, 4)
            self.rect(0, p, W, p + SS, SLATE, 4)

    def finish(self) -> bytearray:
        out = bytearray(SIZE * SIZE * 3)
        for y in range(SIZE):
            row = y * SS
            for x in range(SIZE):
                col = x * SS
                i0 = ((row * W) + col) * 3
                i1 = i0 + W * 3
                j = (y * SIZE + x) * 3
                out[j] = (self.buf[i0] + self.buf[i0 + 3]
                          + self.buf[i1] + self.buf[i1 + 3]) // 4
                out[j + 1] = (self.buf[i0 + 1] + self.buf[i0 + 4]
                              + self.buf[i1 + 1] + self.buf[i1 + 4]) // 4
                out[j + 2] = (self.buf[i0 + 2] + self.buf[i0 + 5]
                              + self.buf[i1 + 2] + self.buf[i1 + 5]) // 4
        # детерминированный шум +/-1 уровень против бандинга
        seed = 0x9E3779B9
        for j in range(0, len(out), 3):
            seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
            delta = ((seed >> 16) & 3) - 1
            for k in range(3):
                v = out[j + k] + delta
                out[j + k] = 0 if v < 0 else 255 if v > 255 else v
        return out


def glass(c: Canvas, x0: float, y0: float, x1: float, y1: float,
          radius: float, alpha: int = 230, border: int = 85) -> None:
    """Стеклянная карточка: тонкая изумрудная кромка + мягкий верхний блик."""
    c.rrect(*n(x0 - 0.004, y0 - 0.004), *n(x1 + 0.004, y1 + 0.004),
            radius * W + SS, EMERALD, border)
    c.rrect(*n(x0, y0), *n(x1, y1), radius * W, SURFACE, alpha)
    c.rrect(*n(x0 + 0.012, y0 + 0.008), *n(x1 - 0.012, y0 + 0.026),
            radius * W * 0.5, WHITE, 14)


def shield(c: Canvas, cx: float, cy: float, w: float, h: float,
           border_alpha: int = 140, fill_alpha: int = 242,
           core_alpha: int = 16) -> None:
    """Матовый стеклянный щит с изумрудной кромкой (не замочек)."""
    cxp, cyp = n(cx, cy)
    wp, hp = w * W, h * H
    pts = [(cxp - wp / 2, cyp - hp * 0.45), (cxp + wp / 2, cyp - hp * 0.45)]
    for i in range(1, 25):
        t = i / 24
        pts.append(((1 - t) ** 2 * (cxp + wp / 2)
                    + 2 * (1 - t) * t * (cxp + wp / 2) + t * t * cxp,
                    (1 - t) ** 2 * (cyp - hp * 0.45)
                    + 2 * (1 - t) * t * (cyp + hp * 0.15) + t * t * (cyp + hp * 0.55)))
    for i in range(1, 25):
        t = i / 24
        pts.append(((1 - t) ** 2 * cxp
                    + 2 * (1 - t) * t * (cxp - wp / 2) + t * t * (cxp - wp / 2),
                    (1 - t) ** 2 * (cyp + hp * 0.55)
                    + 2 * (1 - t) * t * (cyp + hp * 0.15) + t * t * (cyp - hp * 0.45)))
    c.polygon(pts, EMERALD, border_alpha)
    inner = [(cxp + (x - cxp) * 0.94, cyp + (y - cyp) * 0.94) for x, y in pts]
    c.polygon(inner, SURFACE, fill_alpha)
    core = [(cxp + (x - cxp) * 0.78, cyp + (y - cyp) * 0.78) for x, y in pts]
    c.polygon(core, EMERALD, core_alpha)


def wave(c: Canvas, cy: float, x0: float, x1: float, amp: float,
         color: tuple[int, int, int] = EMERALD, alpha: int = 220) -> None:
    prev = None
    for i in range(81):
        t = i / 80
        x = x0 + (x1 - x0) * t
        y = cy + amp * math.sin(t * math.pi * 3)
        point = n(x, y)
        if prev is not None:
            c.line(*prev, *point, SS * 2.4, color, alpha)
        prev = point


def welcome() -> Canvas:
    c = Canvas()
    c.microgrid()
    cx, cy = n(0.5, 0.51)
    c.glow(cx, cy, 0.30 * W, EMERALD, 40)
    c.ring(cx, cy, 0.29 * W, SS * 2, EMERALD, 62)
    c.ring(cx, cy, 0.35 * W, SS, MINT, 26)
    shield(c, 0.5, 0.51, 0.34, 0.40)
    c.line(*n(0.41, 0.40), *n(0.59, 0.36), SS * 2, WHITE, 42)
    return c


def plans() -> Canvas:
    c = Canvas()
    c.microgrid()
    c.glow(*n(0.5, 0.57), 0.34 * W, EMERALD, 26)
    cards = [(0.20, 0.44, 0.38, 0.72), (0.41, 0.32, 0.59, 0.72),
             (0.62, 0.40, 0.80, 0.72)]
    for x0, y0, x1, y1 in cards:
        glass(c, x0, y0, x1, y1, 0.022)
        c.circle(*n((x0 + x1) / 2, y0 + 0.055), SS * 7, EMERALD, 190)
        c.line(*n(x0 + 0.03, y1 - 0.055), *n(x1 - 0.03, y1 - 0.055),
               SS * 2, EMERALD, 110)
    return c


def android() -> Canvas:
    c = Canvas()
    c.microgrid()
    c.glow(*n(0.5, 0.5), 0.32 * W, EMERALD, 30)
    glass(c, 0.35, 0.14, 0.65, 0.86, 0.045, alpha=244, border=65)
    c.rrect(*n(0.37, 0.17), *n(0.63, 0.83), 0.038 * W, BG, 238)
    cx, cy = n(0.5, 0.50)
    c.ring(cx, cy, 0.10 * W, SS * 4, EMERALD, 190)
    c.ring(cx, cy, 0.075 * W, SS, MINT, 80)
    c.circle(cx, cy, SS * 5, EMERALD, 230)
    c.rrect(*n(0.65, 0.34), *n(0.656, 0.43), SS * 4, SLATE, 160)
    return c


def iphone() -> Canvas:
    c = Canvas()
    c.microgrid()
    c.glow(*n(0.5, 0.5), 0.30 * W, EMERALD, 28)
    glass(c, 0.36, 0.14, 0.64, 0.86, 0.05, alpha=240, border=60)
    c.rrect(*n(0.38, 0.17), *n(0.62, 0.83), 0.042 * W, BG, 238)
    c.rrect(*n(0.46, 0.185), *n(0.54, 0.205), SS * 6, SURFACE_LIGHT, 255)
    wave(c, 0.50, 0.41, 0.59, 0.026)
    c.circle(*n(0.5, 0.71), SS * 6, EMERALD, 180)
    return c


def subscription() -> Canvas:
    c = Canvas()
    c.microgrid()
    cx, cy = n(0.5, 0.5)
    c.glow(cx, cy, 0.28 * W, EMERALD, 38)
    c.ring(cx, cy, 0.23 * W, SS * 5, EMERALD, 180)
    c.circle(cx, cy, 0.21 * W, SURFACE, 250)
    c.ring(cx, cy, 0.19 * W, SS, MINT, 75)
    c.line(*n(0.455, 0.505), *n(0.492, 0.545), SS * 8, EMERALD, 240)
    c.line(*n(0.492, 0.545), *n(0.568, 0.455), SS * 8, EMERALD, 240)
    return c


def support() -> Canvas:
    c = Canvas()
    c.microgrid()
    cx, cy = n(0.5, 0.47)
    c.glow(cx, cy, 0.30 * W, EMERALD, 26)
    c.ring(cx, cy, 0.17 * W, SS * 13, SURFACE_LIGHT, 250,
           arc=(math.pi, 2 * math.pi))
    c.ring(cx, cy, 0.17 * W, SS * 2, EMERALD, 95,
           arc=(math.pi, 2 * math.pi))
    glass(c, 0.30, 0.45, 0.38, 0.64, 0.022)
    glass(c, 0.62, 0.45, 0.70, 0.64, 0.022)
    c.circle(*n(0.66, 0.545), SS * 6, EMERALD, 220)
    return c


def payment() -> Canvas:
    c = Canvas()
    c.microgrid()
    c.glow(*n(0.58, 0.5), 0.30 * W, EMERALD, 26)
    glass(c, 0.20, 0.31, 0.80, 0.69, 0.032, alpha=232, border=95)
    c.rrect(*n(0.26, 0.42), *n(0.34, 0.56), 0.010 * W, EMERALD, 95)
    wx, wy = n(0.68, 0.50)
    for radius in (0.035, 0.065, 0.095):
        c.ring(wx, wy, radius * W, SS * 3, EMERALD, 185,
               arc=(-0.9, 0.9))
    c.line(*n(0.26, 0.62), *n(0.42, 0.62), SS * 2, MINT, 85)
    return c


def avatar() -> Canvas:
    """Квадратная аватарка бота: крупный матовый щит, чистый тёмный фон."""
    c = Canvas()
    cx, cy = n(0.5, 0.50)
    c.glow(cx, cy, 0.34 * W, EMERALD, 34)
    c.ring(cx, cy, 0.40 * W, SS * 3, EMERALD, 95)
    shield(c, 0.5, 0.50, 0.40, 0.46,
           border_alpha=240, fill_alpha=248, core_alpha=60)
    c.line(*n(0.40, 0.38), *n(0.60, 0.33), SS * 2, WHITE, 70)
    return c


def downsample_half(pixels: bytearray) -> bytearray:
    """1024 -> 512 без сглаживания: суперсэмплинг уже сделан в finish()."""
    side = SIZE // 2
    out = bytearray(side * side * 3)
    for y in range(side):
        for x in range(side):
            src = ((y * 2 * SIZE) + x * 2) * 3
            dst = (y * side + x) * 3
            out[dst : dst + 3] = pixels[src : src + 3]
    return out


def description_banner(source: Path) -> bytearray:
    """Кадрирует квадратную обложку в 640x360 для description photo BotFather."""
    data = source.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, []
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind = data[pos + 4 : pos + 8]
        if kind == b"IDAT":
            chunks.append(data[pos + 8 : pos + 8 + length])
        pos += length + 12
    raw = zlib.decompress(b"".join(chunks))
    stride = SIZE * 3
    crop_h = SIZE * 9 // 16
    y0 = (SIZE - crop_h) // 2
    out = bytearray(640 * 360 * 3)
    for y in range(360):
        sy = y0 + y * crop_h // 360
        row = sy * (stride + 1) + 1
        for x in range(640):
            sx = x * SIZE // 640
            src, dst = row + sx * 3, (y * 640 + x) * 3
            out[dst : dst + 3] = raw[src : src + 3]
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, draw in (
        ("welcome", welcome), ("plans", plans), ("android", android),
        ("iphone", iphone), ("subscription", subscription),
        ("support", support), ("payment", payment),
    ):
        canvas = draw()
        path = OUT / f"{name}.png"
        write_png(path, SIZE, SIZE, canvas.finish())
        print(f"{path.name}: {path.stat().st_size // 1024} KiB")
    path = OUT / "avatar.png"
    write_png(path, SIZE // 2, SIZE // 2, downsample_half(avatar().finish()))
    print(f"{path.name}: {path.stat().st_size // 1024} KiB")
    path = OUT / "description.png"
    write_png(path, 640, 360, description_banner(OUT / "welcome.png"))
    print(f"{path.name}: {path.stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()
