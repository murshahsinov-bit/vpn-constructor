"""Создаёт фирменные PNG для экранов Telegram-бота ShieldVPN.

Только стандартная библиотека: крошечный растеризатор + PNG-кодер.
Это позволяет воспроизводить картинки без внешних API и без зависимостей.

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

TOP = (7, 11, 24)
BOTTOM = (13, 25, 54)
BLUE = (47, 107, 255)
CYAN = (56, 214, 255)
LIGHT = (226, 241, 255)
CARD = (11, 22, 50)
NAVY = (8, 15, 34)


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
            t = y / max(1, H - 1)
            row = bytes(int(TOP[i] + (BOTTOM[i] - TOP[i]) * t) for i in range(3))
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
             color: tuple[int, int, int], strength: int = 90) -> None:
        r2 = radius * radius
        for y in range(max(0, int(cy - radius)), min(H, int(cy + radius) + 1)):
            dy = y + 0.5 - cy
            for x in range(max(0, int(cx - radius)), min(W, int(cx + radius) + 1)):
                dx = x + 0.5 - cx
                d2 = dx * dx + dy * dy
                if d2 < r2:
                    falloff = 1 - math.sqrt(d2) / radius
                    self.blend(x, y, color, int(strength * falloff * falloff))

    def dots(self) -> None:
        for gy in range(1, 8):
            for gx in range(1, 8):
                x, y = n(gx / 8, gy / 8)
                self.circle(x, y, SS * 2, CYAN, 26)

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
        return out


def shield(c: Canvas, cx: float, cy: float, w: float, h: float,
           outer: tuple[int, int, int], inner: tuple[int, int, int]) -> None:
    cxp, cyp = n(cx, cy)
    wp, hp = w * W, h * H
    pts = [(cxp - wp / 2, cyp - hp * 0.45), (cxp + wp / 2, cyp - hp * 0.45)]
    for i in range(1, 25):
        t = i / 24
        pts.append(((1 - t) ** 2 * (cxp + wp / 2) + 2 * (1 - t) * t * (cxp + wp / 2) + t * t * cxp,
                    (1 - t) ** 2 * (cyp - hp * 0.45) + 2 * (1 - t) * t * (cyp + hp * 0.15) + t * t * (cyp + hp * 0.55)))
    for i in range(1, 25):
        t = i / 24
        pts.append(((1 - t) ** 2 * cxp + 2 * (1 - t) * t * (cxp - wp / 2) + t * t * (cxp - wp / 2),
                    (1 - t) ** 2 * (cyp + hp * 0.55) + 2 * (1 - t) * t * (cyp + hp * 0.15) + t * t * (cyp - hp * 0.45)))
    c.polygon(pts, outer)
    inner_pts = [(cxp + (x - cxp) * 0.86, cyp + (y - cyp) * 0.86) for x, y in pts]
    c.polygon(inner_pts, inner)


def star(c: Canvas, cx: float, cy: float, outer: float, inner: float,
         color: tuple[int, int, int]) -> None:
    cxp, cyp = n(cx, cy)
    pts = []
    for i in range(10):
        radius = outer * W if i % 2 == 0 else inner * W
        a = -math.pi / 2 + math.pi * i / 5
        pts.append((cxp + math.cos(a) * radius, cyp + math.sin(a) * radius))
    c.polygon(pts, color)


def welcome() -> Canvas:
    c = Canvas()
    c.dots()
    cx, cy = n(0.5, 0.5)
    c.glow(cx, cy, 0.36 * W, CYAN, 55)
    for radius, alpha in ((0.30, 70), (0.38, 45), (0.46, 25)):
        c.ring(cx, cy, radius * W, SS * 3, BLUE if radius < 0.4 else CYAN, alpha)
    shield(c, 0.5, 0.49, 0.42, 0.50, BLUE, NAVY)
    c.polygon([n(0.36, 0.47), n(0.64, 0.40), n(0.53, 0.64), n(0.49, 0.54)], LIGHT)
    c.polygon([n(0.49, 0.54), n(0.53, 0.64), n(0.47, 0.57)], BLUE)
    c.line(*n(0.40, 0.49), *n(0.58, 0.44), SS * 2, CYAN, 180)
    return c


def plans() -> Canvas:
    c = Canvas()
    c.dots()
    c.glow(*n(0.5, 0.62), 0.42 * W, BLUE, 45)
    cards = [(0.11, 0.42, 0.33, 0.74), (0.38, 0.30, 0.62, 0.74), (0.67, 0.21, 0.89, 0.74)]
    for x0, y0, x1, y1 in cards:
        c.rrect(*n(x0 - 0.007, y0 - 0.007), *n(x1 + 0.007, y1 + 0.007), SS * 12, BLUE, 210)
        c.rrect(*n(x0, y0), *n(x1, y1), SS * 10, CARD)
    star(c, 0.22, 0.50, 0.045, 0.020, CYAN)
    c.rrect(*n(0.44, 0.47), *n(0.56, 0.57), SS * 7, CYAN)
    c.rect(*n(0.44, 0.50), *n(0.56, 0.515), BLUE)
    c.rrect(*n(0.44, 0.545), *n(0.49, 0.558), SS * 2, LIGHT)
    shield(c, 0.78, 0.49, 0.10, 0.12, CYAN, CARD)
    c.line(*n(0.14, 0.64), *n(0.30, 0.64), SS * 4, BLUE, 150)
    c.line(*n(0.42, 0.64), *n(0.58, 0.64), SS * 4, CYAN, 180)
    c.line(*n(0.70, 0.64), *n(0.86, 0.64), SS * 4, CYAN, 220)
    return c


def android() -> Canvas:
    c = Canvas()
    c.dots()
    c.glow(*n(0.46, 0.52), 0.40 * W, BLUE, 50)
    c.rrect(*n(0.28, 0.14), *n(0.60, 0.88), SS * 24, BLUE)
    c.rrect(*n(0.30, 0.17), *n(0.58, 0.85), SS * 20, CARD)
    c.rrect(*n(0.42, 0.18), *n(0.46, 0.19), SS * 4, NAVY)
    shield(c, 0.44, 0.44, 0.16, 0.20, CYAN, NAVY)
    c.rrect(*n(0.34, 0.68), *n(0.54, 0.73), SS * 5, BLUE, 200)
    c.rrect(*n(0.34, 0.76), *n(0.49, 0.79), SS * 4, CYAN, 150)
    c.rrect(*n(0.64, 0.34), *n(0.86, 0.62), SS * 8, LIGHT)
    c.polygon([n(0.78, 0.34), n(0.86, 0.42), n(0.78, 0.42)], BLUE)
    for y in (0.48, 0.53, 0.58):
        c.rect(*n(0.68, y), *n(0.82, y + 0.012), BLUE, 150)
    c.line(*n(0.75, 0.22), *n(0.75, 0.46), SS * 9, CYAN)
    c.polygon([n(0.75, 0.52), n(0.70, 0.43), n(0.80, 0.43)], CYAN)
    return c


def iphone() -> Canvas:
    c = Canvas()
    c.dots()
    c.glow(*n(0.5, 0.5), 0.38 * W, CYAN, 50)
    c.rrect(*n(0.34, 0.13), *n(0.66, 0.89), SS * 26, BLUE)
    c.rrect(*n(0.36, 0.15), *n(0.64, 0.87), SS * 22, CARD)
    c.rrect(*n(0.46, 0.16), *n(0.54, 0.185), SS * 6, NAVY)
    c.rrect(*n(0.40, 0.26), *n(0.48, 0.33), SS * 6, BLUE)
    c.rrect(*n(0.52, 0.26), *n(0.60, 0.33), SS * 6, CYAN)
    c.rrect(*n(0.42, 0.46), *n(0.58, 0.56), SS * 10, BLUE)
    c.circle(*n(0.54, 0.51), SS * 17, LIGHT)
    c.rrect(*n(0.40, 0.66), *n(0.60, 0.70), SS * 4, CYAN, 170)
    c.rrect(*n(0.40, 0.75), *n(0.55, 0.78), SS * 4, BLUE, 170)
    return c


def subscription() -> Canvas:
    c = Canvas()
    c.dots()
    cx, cy = n(0.5, 0.5)
    c.glow(cx, cy, 0.40 * W, BLUE, 50)
    c.ring(cx, cy, 0.40 * W, SS * 5, CYAN, 160)
    for i in range(12):
        a = 2 * math.pi * i / 12
        c.circle(cx + math.cos(a) * 0.40 * W, cy + math.sin(a) * 0.40 * W,
                 SS * 6, LIGHT, 170)
    shield(c, 0.5, 0.50, 0.32, 0.38, BLUE, NAVY)
    c.circle(*n(0.5, 0.47), SS * 25, LIGHT)
    c.polygon([n(0.487, 0.49), n(0.513, 0.49), n(0.525, 0.59), n(0.475, 0.59)], LIGHT)
    c.line(*n(0.5, 0.5), *n(0.5, 0.31), SS * 4, CYAN, 190)
    c.line(*n(0.5, 0.5), *n(0.64, 0.55), SS * 4, CYAN, 190)
    return c


def support() -> Canvas:
    c = Canvas()
    c.dots()
    c.glow(*n(0.5, 0.48), 0.40 * W, CYAN, 48)
    c.rrect(*n(0.18, 0.30), *n(0.78, 0.68), SS * 14, BLUE)
    c.rrect(*n(0.19, 0.31), *n(0.77, 0.67), SS * 11, CARD)
    c.polygon([n(0.24, 0.66), n(0.24, 0.78), n(0.36, 0.66)], BLUE)
    cx, cy = n(0.48, 0.48)
    c.ring(cx, cy, 0.20 * W, SS * 14, LIGHT, 230,
           arc=(math.radians(195), math.radians(345)))
    c.rrect(*n(0.26, 0.45), *n(0.33, 0.59), SS * 9, CYAN)
    c.rrect(*n(0.63, 0.45), *n(0.70, 0.59), SS * 9, CYAN)
    c.circle(*n(0.48, 0.66), SS * 13, LIGHT)
    shield(c, 0.75, 0.19, 0.14, 0.17, CYAN, NAVY)
    return c


def payment() -> Canvas:
    c = Canvas()
    c.dots()
    cx, cy = n(0.5, 0.5)
    c.glow(cx, cy, 0.34 * W, BLUE, 48)
    shield(c, 0.5, 0.50, 0.24, 0.30, BLUE, NAVY)
    c.circle(*n(0.5, 0.48), SS * 12, CYAN)
    c.rrect(*n(0.14, 0.17), *n(0.36, 0.32), SS * 8, CYAN)
    c.rect(*n(0.14, 0.215), *n(0.36, 0.245), BLUE)
    c.circle(*n(0.73, 0.26), SS * 46, CYAN)
    c.polygon([n(0.73, 0.19), n(0.79, 0.26), n(0.73, 0.33), n(0.67, 0.26)], NAVY)
    star(c, 0.26, 0.75, 0.085, 0.038, LIGHT)
    wx, wy = n(0.74, 0.74)
    for radius in (0.045, 0.085, 0.125):
        c.ring(wx, wy, radius * W, SS * 6, CYAN, 210,
               arc=(math.radians(210), math.radians(330)))
    return c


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


if __name__ == "__main__":
    main()
