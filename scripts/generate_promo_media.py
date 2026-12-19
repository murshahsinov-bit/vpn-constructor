import asyncio
import io
import math
import os
import subprocess
import urllib.parse
import urllib.request
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageEnhance

ROOT = Path(__file__).resolve().parents[1]
PROMO = ROOT / "promo"
FONTS = Path(r"C:\Windows\Fonts")

BG = (11, 18, 21, 255)           # #0B1215
EMERALD = (16, 185, 129, 255)    # #10B981
EMERALD_SOFT = (52, 211, 153, 255)
WHITE = (245, 250, 250, 255)
MUTED = (180, 210, 205, 255)

VOICE = "ru-RU-DmitryNeural"
VOICE_RATE = "+10%"
VOICE_VOLUME = "+10%"
VOICE_TEXT = "ТАСКО ВПН — быстрый интернет без границ. Ссылка в описании!"

W, H = 720, 1280
FPS = 30
DURATION = 5.0
FRAMES = int(FPS * DURATION)  # 150
SR = 44100

AI_PROMPT = (
    "dark emerald obsidian glass 3d shield, glowing neon mint energy waves, "
    "volumetric lighting, cinema 4d octane render, futuristic cyber security, "
    "premium product background, no text, no letters, no logo, no watermark"
)

_FONT_CACHE = {}


def ffmpeg_bin():
    return "ffmpeg"


def font(size, bold=True):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = [
        "segoeuib.ttf" if bold else "segoeui.ttf",
        "arialbd.ttf" if bold else "arial.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
    ]
    for name in candidates:
        p = FONTS / name
        if p.exists():
            _FONT_CACHE[key] = ImageFont.truetype(str(p), size)
            return _FONT_CACHE[key]
    for name in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]:
        if os.path.exists(name):
            _FONT_CACHE[key] = ImageFont.truetype(name, size)
            return _FONT_CACHE[key]
    _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def clamp01(t):
    return max(0.0, min(1.0, t))


def ease_out_cubic(t):
    t = clamp01(t)
    return 1 - (1 - t) ** 3


def ease_out_back(t):
    t = clamp01(t)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * ((t - 1) ** 3) + c1 * ((t - 1) ** 2)


def make_vertical_gradient(size, top, bottom):
    w, h = size
    grad = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    top_arr = np.array(top, dtype=np.float32)
    bot_arr = np.array(bottom, dtype=np.float32)
    arr = (top_arr * (1 - grad) + bot_arr * grad).astype(np.uint8)
    arr = np.repeat(arr[:, None, :], w, axis=1)
    return Image.fromarray(arr, mode="RGBA")


def add_radial_glow(img, center, radius, color, alpha=180):
    w, h = img.size
    cx, cy = center
    y, x = np.ogrid[:h, :w]
    dist = np.sqrt((x - cx) ** 2 + (y - cy) ** 2).astype(np.float32)
    mask = np.clip(1 - dist / float(radius), 0, 1)
    mask = (mask ** 2 * alpha).astype(np.uint8)
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 0] = color[0]
    arr[..., 1] = color[1]
    arr[..., 2] = color[2]
    arr[..., 3] = mask
    img.alpha_composite(Image.fromarray(arr, mode="RGBA"))


def add_noise_texture(img, strength=5, seed=42):
    rng = np.random.default_rng(seed)
    arr = np.array(img).astype(np.int16)
    noise = rng.integers(-strength, strength + 1, size=arr[..., :3].shape, dtype=np.int16)
    arr[..., :3] = np.clip(arr[..., :3] + noise, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), mode="RGBA")


def glow_text(base_rgba, pos, text, fnt, fill, glow_fill, blur=10, anchor="lt"):
    layer = Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)]:
        d.text((pos[0] + dx, pos[1] + dy), text, font=fnt, fill=glow_fill, anchor=anchor)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    base_rgba.alpha_composite(layer)
    ImageDraw.Draw(base_rgba).text(pos, text, font=fnt, fill=fill, anchor=anchor)


def draw_glossy_card(img, box, radius=28, fill=(20, 45, 45, 170), outline=EMERALD, width=2):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
    x0, y0, x1, y1 = box
    gh = max(10, int((y1 - y0) * 0.45))
    gloss = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(gloss).rounded_rectangle((x0 + 2, y0 + 2, x1 - 2, y0 + gh), radius=max(8, radius - 4), fill=(255, 255, 255, 24))
    layer.alpha_composite(gloss)
    img.alpha_composite(layer)


def measure_text(draw, text, fnt):
    bb = draw.textbbox((0, 0), text, font=fnt)
    return bb[2] - bb[0], bb[3] - bb[1]


# ---------------------- AI BACKGROUND ----------------------

def fetch_ai_background(prompt: str, width: int, height: int, timeout: int = 20, seed: int = 42):
    encoded = urllib.parse.quote(prompt, safe="")
    url = (
        f"https://image.pollinations.ai/prompt/{encoded}"
        f"?model=flux&width={width}&height={height}&nologo=true&seed={seed}&enhance=false"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (TaskoVPN promo generator)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        if img.size != (width, height):
            img = img.resize((width, height), Image.LANCZOS)
        # basic sanity: non-trivial size
        if len(data) < 20_000:
            raise ValueError("image too small")
        print(f"AI_BG_OK {width}x{height} bytes={len(data)}")
        return img
    except Exception as e:
        print(f"AI_BG_FALLBACK {width}x{height} reason={e}")
        return None


def make_procedural_bg(width: int, height: int, seed: int = 7):
    """Fallback 3D-ish procedural background (no text)."""
    img = make_vertical_gradient((width, height), (6, 14, 18, 255), (4, 34, 30, 255))
    cx, cy = width // 2, int(height * 0.45)
    add_radial_glow(img, (cx, cy), int(min(width, height) * 0.55), (16, 185, 129), alpha=150)
    add_radial_glow(img, (int(width * 0.25), int(height * 0.25)), int(min(width, height) * 0.28), (40, 220, 180), alpha=90)
    add_radial_glow(img, (int(width * 0.78), int(height * 0.72)), int(min(width, height) * 0.30), (0, 140, 110), alpha=90)

    # geometric shield-like shape
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # outer shield
    sw, sh = int(width * 0.34), int(height * 0.28)
    top = cy - int(sh * 0.65)
    shield = [
        (cx, top),
        (cx + sw, top + int(sh * 0.28)),
        (cx + int(sw * 0.82), top + int(sh * 0.95)),
        (cx, top + int(sh * 1.25)),
        (cx - int(sw * 0.82), top + int(sh * 0.95)),
        (cx - sw, top + int(sh * 0.28)),
    ]
    d.polygon(shield, fill=(18, 60, 55, 120), outline=(52, 211, 153, 170))
    d.line(shield + [shield[0]], fill=(120, 255, 220, 120), width=3)
    # inner shield
    shrink = 0.72
    inner = [(cx + int((x - cx) * shrink), cy - int(sh * 0.05) + int((y - (cy - int(sh * 0.05))) * shrink)) for x, y in shield]
    d.polygon(inner, fill=(10, 45, 42, 90), outline=(16, 185, 129, 120))
    # energy rings
    for i, r in enumerate([int(min(width, height) * k) for k in (0.18, 0.26, 0.36, 0.48)]):
        a = 70 - i * 10
        bbox = (cx - r, cy - r, cx + r, cy + r)
        d.ellipse(bbox, outline=(52, 211, 153, max(20, a)), width=2)
    # light streaks
    rng = np.random.default_rng(seed)
    for _ in range(18):
        x0 = int(rng.integers(0, width))
        y0 = int(rng.integers(0, height))
        length = int(rng.integers(int(width * 0.15), int(width * 0.45)))
        ang = rng.uniform(-0.5, 0.5)
        x1 = x0 + int(length * math.cos(ang))
        y1 = y0 + int(length * math.sin(ang))
        alpha = int(rng.integers(20, 60))
        d.line([(x0, y0), (x1, y1)], fill=(120, 255, 210, alpha), width=2)
    layer = layer.filter(ImageFilter.GaussianBlur(1))
    img.alpha_composite(layer)

    # subtle vignette
    yy, xx = np.ogrid[:height, :width]
    cxn, cyn = width / 2, height / 2
    dist = np.sqrt(((xx - cxn) / (width * 0.65)) ** 2 + ((yy - cyn) / (height * 0.60)) ** 2)
    mask = np.clip((dist - 0.55) / 0.6, 0, 1)
    mask = (mask * 170).astype(np.uint8)
    arr = np.zeros((height, width, 4), dtype=np.uint8)
    arr[..., 3] = mask
    img.alpha_composite(Image.fromarray(arr, mode="RGBA"))
    img = add_noise_texture(img, strength=4, seed=seed)
    return img


def get_background(width: int, height: int, seed: int = 42):
    ai = fetch_ai_background(AI_PROMPT, width, height, timeout=20, seed=seed)
    if ai is not None:
        # darken/tint slightly for text readability while keeping AI art
        dark = Image.new("RGBA", ai.size, (8, 16, 18, 70))
        ai.alpha_composite(dark)
        # slight contrast/saturation boost
        rgb = ai.convert("RGB")
        rgb = ImageEnhance.Contrast(rgb).enhance(1.08)
        rgb = ImageEnhance.Color(rgb).enhance(1.05)
        out = rgb.convert("RGBA")
        return out, "ai"
    return make_procedural_bg(width, height, seed=seed), "procedural"


# ---------------------- COVER ----------------------

def make_cover():
    Wc, Hc = 1280, 720
    bg, bg_kind = get_background(Wc, Hc, seed=42)

    # darken edges for legibility
    overlay = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle((0, 0, Wc, Hc), fill=(5, 12, 14, 55))
    yy, xx = np.ogrid[:Hc, :Wc]
    dist = np.sqrt(((xx - Wc/2)/(Wc*0.62))**2 + ((yy - Hc/2)/(Hc*0.62))**2)
    mask = np.clip((dist - 0.45) / 0.7, 0, 1)
    arr = np.zeros((Hc, Wc, 4), dtype=np.uint8)
    arr[..., 3] = (mask * 150).astype(np.uint8)
    overlay.alpha_composite(Image.fromarray(arr, mode="RGBA"))
    bg.alpha_composite(overlay)
    img = bg

    # frame
    frame = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rounded_rectangle((20, 20, Wc - 20, Hc - 20), radius=30, outline=(16, 185, 129, 150), width=2)
    fd.rounded_rectangle((26, 26, Wc - 26, Hc - 26), radius=26, outline=(16, 185, 129, 55), width=1)
    img.alpha_composite(frame)

    d = ImageDraw.Draw(img)

    # top label
    label_f = font(28, True)
    label = "TASKO VPN  •  ПАРТНЁРСКАЯ ПРОГРАММА"
    lw, lh = measure_text(d, label, label_f)
    pill_w, pill_h = lw + 70, 58
    pill_x0 = (Wc - pill_w) // 2
    pill_y0 = 52
    draw_glossy_card(img, (pill_x0, pill_y0, pill_x0 + pill_w, pill_y0 + pill_h), radius=29,
                     fill=(10, 35, 34, 175), outline=(16, 185, 129, 180), width=2)
    d = ImageDraw.Draw(img)
    dot_x = pill_x0 + 28
    dot_y = pill_y0 + pill_h // 2
    d.ellipse((dot_x - 6, dot_y - 6, dot_x + 6, dot_y + 6), fill=EMERALD_SOFT)
    d.text(((Wc - lw) / 2 + 10, pill_y0 + (pill_h - lh) / 2 - 2), label, font=label_f, fill=EMERALD_SOFT)

    # main title
    title = "ОПЛАТА ЗА ПРОСМОТРЫ"
    title_f = font(84, True)
    glow_text(img, (Wc // 2, 205), title, title_f, WHITE, (16, 185, 129, 140), blur=18, anchor="mt")
    d = ImageDraw.Draw(img)

    # subtitle
    sub = "Снимай Shorts / Reels / TikTok про TASKO VPN"
    sub_f = font(38, False)
    d.text((Wc // 2, 322), sub, font=sub_f, fill=(225, 240, 236, 245), anchor="mt")

    # glassmorphism rate cards
    rates = [("YouTube", "90 ₽"), ("Reels", "80 ₽"), ("TikTok", "60 ₽"), ("VK", "45 ₽")]
    card_w, card_h, gap = 250, 114, 22
    total_w = len(rates) * card_w + (len(rates) - 1) * gap
    start_x = (Wc - total_w) // 2
    y0 = 400
    for i, (name, price) in enumerate(rates):
        x0 = start_x + i * (card_w + gap)
        box = (x0, y0, x0 + card_w, y0 + card_h)
        draw_glossy_card(img, box, radius=24, fill=(18, 45, 44, 155), outline=(16, 185, 129, 180), width=2)
        d = ImageDraw.Draw(img)
        d.text((x0 + card_w / 2, y0 + 22), name, font=font(30, False), fill=(200, 225, 220, 235), anchor="mt")
        d.text((x0 + card_w / 2, y0 + 58), price, font=font(44, True), fill=EMERALD_SOFT, anchor="mt")

    d.line([(Wc // 2 - 220, 555), (Wc // 2 + 220, 555)], fill=(16, 185, 129, 140), width=2)
    d.ellipse((Wc // 2 - 5, 550, Wc // 2 + 5, 560), fill=EMERALD)

    # bottom badge
    badge = "@taskovpnbot • #taskovpn"
    bf = font(36, True)
    bw, bh = measure_text(d, badge, bf)
    bx0 = (Wc - (bw + 84)) // 2
    by0 = 590
    draw_glossy_card(img, (bx0, by0, bx0 + bw + 84, by0 + 74), radius=37,
                     fill=(10, 48, 44, 190), outline=(52, 211, 153, 200), width=2)
    d = ImageDraw.Draw(img)
    d.text((Wc // 2, by0 + (74 - bh) / 2 - 2), badge, font=bf, fill=WHITE, anchor="mt")
    d.text((Wc // 2, 682), "Быстрый VPN без границ  •  Подключение за минуту", font=font(22, False), fill=(170, 210, 200, 230), anchor="mt")

    out = PROMO / "contest_cover.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, format="PNG", optimize=True)
    print(f"COVER_OK {out} {out.stat().st_size} bg={bg_kind}")
    return out, bg_kind


# ---------------------- AUDIO ----------------------

def synth_sfx_wav(path: Path, duration: float = DURATION, sr: int = SR):
    n = int(duration * sr)
    t = np.arange(n, dtype=np.float32) / sr
    stereo = np.zeros((n, 2), dtype=np.float32)

    swoosh_len = int(0.55 * sr)
    tt = np.arange(swoosh_len, dtype=np.float32) / sr
    freq = 200 + (2200 - 200) * (tt / 0.55)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    sweep = np.sin(phase) * 0.18
    rng = np.random.default_rng(123)
    noise = rng.standard_normal(swoosh_len).astype(np.float32)
    kernel = np.ones(80, dtype=np.float32) / 80.0
    noise_lp = np.convolve(noise, kernel, mode="same")
    env = np.sin(np.clip(tt / 0.55, 0, 1) * np.pi) ** 1.4
    swoosh = (sweep * 0.55 + noise_lp * 0.45) * env * 0.28
    stereo[:swoosh_len, 0] += swoosh
    stereo[:swoosh_len, 1] += swoosh * 0.95

    chime_start = int(0.40 * sr)
    chime_len = int(1.8 * sr)
    tc = np.arange(chime_len, dtype=np.float32) / sr
    for f, a, d in [(1046.5, 0.16, 3.2), (1568.0, 0.10, 3.8), (2093.0, 0.07, 4.5), (2637.0, 0.04, 5.2)]:
        chime = a * np.sin(2 * np.pi * f * tc) * np.exp(-d * tc)
        attack = np.clip(tc / 0.01, 0, 1)
        chime *= attack
        end = min(n, chime_start + chime_len)
        ln = end - chime_start
        stereo[chime_start:end, 0] += chime[:ln]
        stereo[chime_start:end, 1] += chime[:ln] * 0.98

    w_start = int(0.05 * sr)
    w_len = int(0.5 * sr)
    tw = np.arange(w_len, dtype=np.float32) / sr
    whoomph = np.sin(2 * np.pi * 90 * tw) * np.exp(-6 * tw) * 0.12
    end = min(n, w_start + w_len)
    ln = end - w_start
    stereo[w_start:end, 0] += whoomph[:ln]
    stereo[w_start:end, 1] += whoomph[:ln]

    shimmer_start = int(0.45 * sr)
    ts = np.arange(n - shimmer_start, dtype=np.float32) / sr
    shimmer = (np.sin(2 * np.pi * 2093.0 * ts) * 0.012 + np.sin(2 * np.pi * 2637.0 * ts) * 0.007) * np.exp(-1.2 * ts)
    stereo[shimmer_start:, 0] += shimmer
    stereo[shimmer_start:, 1] += shimmer * 0.9

    peak = np.max(np.abs(stereo))
    if peak > 0:
        stereo = stereo / peak * 0.55
    fade_len = int(0.20 * sr)
    fade = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)[:, None]
    stereo[-fade_len:] *= fade

    audio_int16 = np.clip(stereo * 32767, -32768, 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(audio_int16.tobytes())
    print(f"SFX_OK {path} {path.stat().st_size}")
    return path


def _synth_voice_fallback_wav(path: Path, duration: float = DURATION, sr: int = SR):
    n = int(duration * sr)
    t = np.arange(n, dtype=np.float32) / sr
    stereo = np.zeros((n, 2), dtype=np.float32)
    notes = [
        (0.10, 523.25, 0.22), (0.28, 659.25, 0.22), (0.46, 783.99, 0.24),
        (0.72, 1046.5, 0.45), (1.10, 783.99, 0.20), (1.30, 1046.5, 0.70),
        (2.10, 1318.5, 0.35),
    ]
    for start, freq, dur in notes:
        s0 = int(start * sr)
        ln = int(dur * sr)
        if s0 >= n:
            continue
        end = min(n, s0 + ln)
        ln = end - s0
        tt = np.arange(ln, dtype=np.float32) / sr
        env = np.exp(-3.0 * tt) * np.clip(tt / 0.01, 0, 1)
        sig = (0.55 * np.sin(2 * np.pi * freq * tt)
               + 0.20 * np.sin(2 * np.pi * freq * 2 * tt)
               + 0.08 * np.sin(2 * np.pi * freq * 3 * tt)) * env * 0.22
        stereo[s0:end, 0] += sig
        stereo[s0:end, 1] += sig * 0.96
    pad = (0.04 * np.sin(2 * np.pi * 261.63 * t) + 0.03 * np.sin(2 * np.pi * 392.00 * t)) * np.exp(-0.4 * t)
    pad *= np.clip(t / 0.2, 0, 1)
    stereo[:, 0] += pad
    stereo[:, 1] += pad
    peak = np.max(np.abs(stereo))
    if peak > 0:
        stereo = stereo / peak * 0.7
    fade_len = int(0.25 * sr)
    stereo[-fade_len:] *= np.linspace(1.0, 0.0, fade_len, dtype=np.float32)[:, None]
    audio_int16 = np.clip(stereo * 32767, -32768, 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(audio_int16.tobytes())
    print(f"VOICE_FALLBACK_SYNTH_OK {path} {path.stat().st_size}")
    return path


async def _generate_tts_edge_async(out_path: Path, proxy: str | None = None):
    import edge_tts
    kwargs = {"rate": VOICE_RATE, "volume": VOICE_VOLUME}
    if proxy:
        kwargs["proxy"] = proxy
    communicate = edge_tts.Communicate(VOICE_TEXT, VOICE, **kwargs)
    await communicate.save(str(out_path))


def _ffprobe_duration_seconds(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            return float((r.stdout or "0").strip() or 0)
    except Exception:
        pass
    return 0.0


def _is_valid_tts_audio(path: Path, min_seconds: float = 1.5, min_bytes: int = 2000) -> bool:
    if not path.exists() or path.stat().st_size < min_bytes:
        return False
    dur = _ffprobe_duration_seconds(path)
    if dur < min_seconds:
        print(f"TTS_INVALID duration={dur:.3f}s bytes={path.stat().st_size} path={path}")
        return False
    return True


def _generate_tts_sapi(out_path: Path) -> bool:
    wav_path = out_path.with_suffix(".wav")
    txt_path = PROMO / "_tts_text.txt"
    ps1 = PROMO / "_tts.ps1"
    try:
        # UTF-8 with BOM to avoid Windows codepage misread of Cyrillic
        txt_path.write_text(VOICE_TEXT, encoding="utf-8-sig")
        ps1.write_text(
            "Add-Type -AssemblyName System.Speech; "
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate=1; $s.Volume=100; "
            f"$text = Get-Content -Raw -Encoding UTF8 '{str(txt_path)}'; "
            f"$s.SetOutputToWaveFile('{str(wav_path)}'); "
            "$s.Speak($text); "
            "$s.Dispose();",
            encoding="utf-8",
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 1000:
            cmd = [ffmpeg_bin(), "-y", "-i", str(wav_path), "-ar", "44100", "-ac", "2", str(out_path)]
            rr = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if rr.returncode == 0 and _is_valid_tts_audio(out_path, min_seconds=1.5):
                print(f"TTS_SAPI_OK {out_path} {out_path.stat().st_size} dur={_ffprobe_duration_seconds(out_path):.2f}s")
                return True
            print(f"TTS_SAPI_CONVERT_FAIL rc={rr.returncode} stderr={(rr.stderr or '')[-400:]}")
        else:
            print(f"TTS_SAPI_PS_FAIL rc={r.returncode} stderr={(r.stderr or '')[-400:]}")
    except Exception as e:
        print(f"TTS_SAPI_FAIL {e}")
    finally:
        for tmp in (ps1, txt_path, wav_path):
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass
    return False


def generate_tts(out_path: Path):
    # Try edge-tts with 20s timeout (optionally via local SOCKS proxy if present).
    proxy_candidates = [None]
    for env_name in ("TASKO_SOCKS_PROXY", "ALL_PROXY", "HTTPS_PROXY", "HTTP_PROXY"):
        val = os.environ.get(env_name)
        if val and val not in proxy_candidates:
            proxy_candidates.append(val)
    for local in ("socks5://127.0.0.1:10808", "socks5://127.0.0.1:1080"):
        if local not in proxy_candidates:
            proxy_candidates.append(local)

    for proxy in proxy_candidates:
        try:
            if out_path.exists():
                out_path.unlink()
        except Exception:
            pass
        try:
            asyncio.run(asyncio.wait_for(_generate_tts_edge_async(out_path, proxy=proxy), timeout=20))
            if _is_valid_tts_audio(out_path, min_seconds=1.5):
                print(f"TTS_EDGE_OK {out_path} {out_path.stat().st_size} dur={_ffprobe_duration_seconds(out_path):.2f}s proxy={proxy}")
                return out_path
            print(f"TTS_EDGE_BAD_OUTPUT proxy={proxy}")
        except Exception as e:
            print(f"TTS_EDGE_TIMEOUT_OR_FAIL proxy={proxy} err={e}")

    if os.name == "nt" and _generate_tts_sapi(out_path):
        return out_path

    fallback = out_path.with_name("_voice_fallback.wav")
    _synth_voice_fallback_wav(fallback)
    return fallback


def mix_audio(voice_path: Path | None, sfx_path: Path, out_path: Path, duration: float = DURATION):
    if voice_path and voice_path.exists():
        filter_complex = (
            "[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.50[sfx];"
            "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,adelay=150|150,volume=1.0[vox];"
            "[sfx][vox]amix=inputs=2:duration=first:dropout_transition=2,apad,atrim=0:{dur},"
            "afade=t=in:st=0:d=0.05,afade=t=out:st={fade_start}:d=0.30[aout]"
        ).format(dur=duration, fade_start=duration - 0.30)
        cmd = [ffmpeg_bin(), "-y", "-i", str(sfx_path), "-i", str(voice_path), "-filter_complex", filter_complex,
               "-map", "[aout]", "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(out_path)]
    else:
        filter_complex = (
            "[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.95,apad,atrim=0:{dur},"
            "afade=t=out:st={fade_start}:d=0.25[aout]"
        ).format(dur=duration, fade_start=duration - 0.25)
        cmd = [ffmpeg_bin(), "-y", "-i", str(sfx_path), "-filter_complex", filter_complex,
               "-map", "[aout]", "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(out_path)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        print(r.stdout[-1000:])
        print(r.stderr[-2000:])
        raise RuntimeError(f"ffmpeg audio mix failed: {r.returncode}")
    print(f"AUDIO_OK {out_path} {out_path.stat().st_size}")
    return out_path


# ---------------------- VIDEO ----------------------

def _zoom_crop(bg: Image.Image, t: float, out_size=(W, H)):
    # Smooth 3D-like zoom/parallax
    ow, oh = out_size
    # zoom 1.03 -> 1.10 over duration
    z = 1.03 + 0.07 * (t / DURATION)
    # gentle pan
    px = 0.5 + 0.03 * math.sin(t * 0.7)
    py = 0.48 + 0.02 * math.cos(t * 0.5)
    sw = int(ow / z)
    sh = int(oh / z)
    sw = max(1, min(bg.size[0], sw))
    sh = max(1, min(bg.size[1], sh))
    cx = int(px * bg.size[0])
    cy = int(py * bg.size[1])
    x0 = max(0, min(bg.size[0] - sw, cx - sw // 2))
    y0 = max(0, min(bg.size[1] - sh, cy - sh // 2))
    crop = bg.crop((x0, y0, x0 + sw, y0 + sh))
    return crop.resize((ow, oh), Image.LANCZOS)


def draw_status_indicator(img, cx, cy, t, alpha_scale=1.0):
    d = ImageDraw.Draw(img)
    pulse = 0.5 + 0.5 * math.sin(t * 4.0)
    dot_r = int(8 + 3 * pulse)
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gr = dot_r + 10
    ga = int((90 + 80 * pulse) * alpha_scale)
    gd.ellipse((cx - gr, cy - gr, cx + gr, cy + gr), fill=(16, 185, 129, ga))
    glow = glow.filter(ImageFilter.GaussianBlur(6))
    img.alpha_composite(glow)
    d = ImageDraw.Draw(img)
    d.ellipse((cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r), fill=(52, 211, 153, int(255 * alpha_scale)))
    txt = "ONLINE • 10 Гбит/с"
    f = font(28, True)
    bb = d.textbbox((0, 0), txt, font=f)
    th = bb[3] - bb[1]
    d.text((cx + 22, cy - th / 2 - 2), txt, font=f, fill=(160, 240, 210, int(255 * alpha_scale)))


def draw_pulsing_button(img, center_x, center_y, t, alpha_scale=1.0):
    label = "@taskovpnbot"
    f = font(38, True)
    d = ImageDraw.Draw(img)
    bb = d.textbbox((0, 0), label, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = 48, 24
    bw, bh = tw + pad_x * 2, th + pad_y * 2
    pulse = 0.5 + 0.5 * math.sin(t * 3.2)
    scale = 1.0 + 0.035 * pulse
    bw2, bh2 = int(bw * scale), int(bh * scale)
    x0 = int(center_x - bw2 / 2)
    y0 = int(center_y - bh2 / 2)
    x1, y1 = x0 + bw2, y0 + bh2

    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    ga = int((60 + 80 * pulse) * alpha_scale)
    gd.rounded_rectangle((x0 - 12, y0 - 12, x1 + 12, y1 + 12), radius=bh2 // 2 + 12, fill=(16, 185, 129, ga))
    glow = glow.filter(ImageFilter.GaussianBlur(16))
    img.alpha_composite(glow)

    btn = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(btn)
    bd.rounded_rectangle((x0, y0, x1, y1), radius=bh2 // 2, fill=(10, 90, 72, int(235 * alpha_scale)),
                         outline=(52, 211, 153, int((180 + 60 * pulse) * alpha_scale)), width=3)
    bd.rounded_rectangle((x0 + 3, y0 + 3, x1 - 3, y0 + bh2 // 2), radius=max(10, bh2 // 2 - 3), fill=(255, 255, 255, int(28 * alpha_scale)))
    img.alpha_composite(btn)
    d = ImageDraw.Draw(img)
    d.text((center_x - tw / 2 - bb[0], center_y - th / 2 - bb[1]), label, font=f, fill=(245, 255, 250, int(255 * alpha_scale)))


def draw_card_glare(img, rect, t, alpha_scale=1.0):
    # Moving light glare across the glass card
    x0, y0, x1, y1 = rect
    cw = x1 - x0
    # glare position sweeps left->right over the 5s
    gx = x0 - int(cw * 0.3) + int((cw * 1.6) * ((t % DURATION) / DURATION))
    glare = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glare)
    # diagonal stripe
    stripe_w = int(cw * 0.18)
    points = [(gx, y0), (gx + stripe_w, y0), (gx + stripe_w - 120, y1), (gx - 120, y1)]
    gd.polygon(points, fill=(180, 255, 230, int(28 * alpha_scale)))
    points2 = [(gx + stripe_w*0.35, y0), (gx + stripe_w*0.65, y0), (gx + stripe_w*0.65 - 120, y1), (gx + stripe_w*0.35 - 120, y1)]
    gd.polygon(points2, fill=(220, 255, 245, int(22 * alpha_scale)))
    glare = glare.filter(ImageFilter.GaussianBlur(6))
    # clip to card area by masking
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle(rect, radius=36, fill=255)
    masked = Image.composite(glare, Image.new("RGBA", img.size, (0, 0, 0, 0)), mask)
    img.alpha_composite(masked)


def render_frame(t: float, bg_source: Image.Image):
    frame = _zoom_crop(bg_source, t, (W, H)).convert("RGBA")

    # darken for text readability
    dark = Image.new("RGBA", (W, H), (5, 12, 14, 85))
    frame.alpha_composite(dark)

    # vignette
    yy, xx = np.ogrid[:H, :W]
    dist = np.sqrt(((xx - W/2)/(W*0.62))**2 + ((yy - H/2)/(H*0.60))**2)
    mask = np.clip((dist - 0.45) / 0.7, 0, 1)
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[..., 3] = (mask * 160).astype(np.uint8)
    frame.alpha_composite(Image.fromarray(arr, mode="RGBA"))

    card_p = ease_out_cubic((t - 0.05) / 0.7)
    title_p = ease_out_cubic((t - 0.25) / 0.7)
    sub_p = ease_out_cubic((t - 0.45) / 0.7)
    status_p = ease_out_cubic((t - 0.9) / 0.6)
    btn_p = ease_out_back((t - 1.1) / 0.8)
    foot_p = ease_out_cubic((t - 1.3) / 0.6)

    card = (46, 210, W - 46, 1090)
    card_dy = int((1 - card_p) * 90)
    card_draw = (card[0], card[1] + card_dy, card[2], card[3] + card_dy)
    card_alpha = clamp01(card_p)

    # shadow
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((card_draw[0] + 8, card_draw[1] + 14, card_draw[2] + 8, card_draw[3] + 14), radius=36, fill=(0, 0, 0, int(100 * card_alpha)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    frame.alpha_composite(shadow)

    # glass card
    card_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card_layer)
    cd.rounded_rectangle(card_draw, radius=36, fill=(14, 34, 34, int(155 * card_alpha)), outline=(16, 185, 129, int(175 * card_alpha)), width=2)
    gx0, gy0, gx1, gy1 = card_draw
    cd.rounded_rectangle((gx0 + 3, gy0 + 3, gx1 - 3, gy0 + int((gy1 - gy0) * 0.35)), radius=32, fill=(255, 255, 255, int(20 * card_alpha)))
    cd.rounded_rectangle((gx0 + 3, gy1 - int((gy1 - gy0) * 0.22), gx1 - 3, gy1 - 3), radius=32, fill=(16, 185, 129, int(12 * card_alpha)))
    frame.alpha_composite(card_layer)

    # light glare on glass card
    if card_alpha > 0.05:
        draw_card_glare(frame, card_draw, t, alpha_scale=card_alpha)

    cx = W // 2
    # badge
    badge_p = ease_out_cubic((t - 0.15) / 0.6)
    badge_y = 118 + int((1 - badge_p) * 30)
    badge_text = "TASKO VPN"
    bf = font(26, True)
    dtmp = ImageDraw.Draw(frame)
    bw, bh = measure_text(dtmp, badge_text, bf)
    pill = (cx - bw // 2 - 34, badge_y - 14, cx + bw // 2 + 34, badge_y + bh + 14)
    draw_glossy_card(frame, pill, radius=26, fill=(10, 45, 43, int(185 * badge_p)), outline=(16, 185, 129, int(180 * badge_p)), width=2)
    d = ImageDraw.Draw(frame)
    d.ellipse((pill[0] + 18, badge_y + bh // 2 - 4, pill[0] + 28, badge_y + bh // 2 + 6), fill=(52, 211, 153, int(255 * badge_p)))
    d.text((cx - bw / 2 + 8, badge_y), badge_text, font=bf, fill=(52, 211, 153, int(255 * badge_p)))

    # title
    title_y = 360 + card_dy + int((1 - title_p) * 50)
    t1, t2, t3 = "БЫСТРЫЙ", "ИНТЕРНЕТ", "БЕЗ ГРАНИЦ"
    f_big = font(86, True)
    f_mid = font(74, True)
    glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    for txt, yy, ff in [(t1, title_y, f_big), (t2, title_y + 98, f_big), (t3, title_y + 200, f_mid)]:
        bb = gd.textbbox((0, 0), txt, font=ff)
        tw = bb[2] - bb[0]
        gd.text((cx - tw / 2, yy), txt, font=ff, fill=(16, 185, 129, int(95 * title_p)))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(12))
    frame.alpha_composite(glow_layer)
    d = ImageDraw.Draw(frame)
    for txt, yy, ff, col in [(t1, title_y, f_big, (245, 250, 250, int(255 * title_p))),
                             (t2, title_y + 98, f_big, (52, 211, 153, int(255 * title_p))),
                             (t3, title_y + 200, f_mid, (245, 250, 250, int(255 * title_p)))]:
        bb = d.textbbox((0, 0), txt, font=ff)
        tw = bb[2] - bb[0]
        d.text((cx - tw / 2, yy), txt, font=ff, fill=col)

    # subtitle
    sub_y = title_y + 305 + int((1 - sub_p) * 30)
    sf = font(30, False)
    sub_text = "Защищённое подключение за минуту"
    bb = d.textbbox((0, 0), sub_text, font=sf)
    tw = bb[2] - bb[0]
    d.text((cx - tw / 2, sub_y), sub_text, font=sf, fill=(185, 220, 212, int(235 * sub_p)))

    line_a = int(150 * sub_p)
    d.line([(cx - 140, sub_y + 56), (cx + 140, sub_y + 56)], fill=(16, 185, 129, line_a), width=2)
    d.ellipse((cx - 5, sub_y + 51, cx + 5, sub_y + 61), fill=(16, 185, 129, line_a))

    # status
    status_cx = cx - 130
    status_y = sub_y + 118 + int((1 - status_p) * 20)
    if status_p > 0.01:
        draw_status_indicator(frame, status_cx, status_y, t, alpha_scale=status_p)

    # button
    btn_y = 875 + card_dy + int((1 - min(1.0, btn_p)) * 40)
    if btn_p > 0.01:
        draw_pulsing_button(frame, cx, btn_y, t, alpha_scale=clamp01(btn_p))

    # footer
    foot_y = 975 + card_dy
    foot_f = font(24, False)
    foot_text = "Ссылка в описании  •  @taskovpnbot"
    bb = d.textbbox((0, 0), foot_text, font=foot_f)
    tw = bb[2] - bb[0]
    d.text((cx - tw / 2, foot_y + int((1 - foot_p) * 16)), foot_text, font=foot_f, fill=(155, 195, 185, int(225 * foot_p)))

    # floating sparkles
    rng = np.random.default_rng(77)
    spark_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd2 = ImageDraw.Draw(spark_layer)
    for i in range(16):
        sx = int(rng.integers(90, W - 90))
        base_y = int(rng.integers(260, 1040))
        phase = rng.random() * math.pi * 2
        sy = int(base_y - 24 * math.sin(t * 1.5 + phase))
        sr = 2 + int(2 * (0.5 + 0.5 * math.sin(t * 2 + phase)))
        sa = int((35 + 55 * (0.5 + 0.5 * math.sin(t * 2.2 + phase))) * card_alpha)
        sd2.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(120, 255, 210, sa))
    frame.alpha_composite(spark_layer)

    return frame.convert("RGB")


def _start_ffmpeg_overlay(out_path: Path, audio_path: Path):
    cmd = [
        ffmpeg_bin(), "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}",
        "-r", str(FPS),
        "-i", "-",
        "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        "-t", str(DURATION),
        str(out_path),
    ]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def render_overlay_video(audio_path: Path, bg_source: Image.Image):
    overlay_path = PROMO / "taskovpn_banner_overlay.mp4"
    proc = _start_ffmpeg_overlay(overlay_path, audio_path)
    try:
        for i in range(FRAMES):
            t = i / FPS
            frame = render_frame(t, bg_source)
            try:
                proc.stdin.write(frame.tobytes())
            except BrokenPipeError:
                raise RuntimeError("ffmpeg overlay pipe broke")
            if i % 30 == 0 or i == FRAMES - 1:
                print(f"FRAME_OVERLAY {i+1}/{FRAMES}")
    finally:
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
    proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"overlay ffmpeg failed: {proc.returncode}")
    print(f"OVERLAY_OK {overlay_path} {overlay_path.stat().st_size}")
    return overlay_path


def main():
    PROMO.mkdir(parents=True, exist_ok=True)

    # 1) Cover: keep existing AI cover, do not overwrite.
    cover_path = PROMO / "contest_cover.png"
    if cover_path.exists():
        print(f"COVER_KEEP {cover_path} {cover_path.stat().st_size}")
    else:
        cover_path, cover_bg_kind = make_cover()
        print(f"COVER_GENERATED {cover_path}")

    # 2) Audio: SFX + TTS (full voice, no cut) mixed to 5s
    sfx_path = PROMO / "_sfx.wav"
    voice_path = PROMO / "_voice.mp3"
    audio_path = PROMO / "_banner_audio.m4a"
    synth_sfx_wav(sfx_path, duration=DURATION, sr=SR)
    voice = generate_tts(voice_path)
    mix_audio(voice, sfx_path, audio_path, duration=DURATION)

    # 3) Video: AI vertical background + parallax/zoom + glass card + glare + pulsing button
    bg_vertical, bg_kind = get_background(W, H, seed=77)
    # make it slightly larger for zoom/parallax headroom
    bg_vertical_big = bg_vertical.resize((int(W * 1.12), int(H * 1.12)), Image.LANCZOS)
    print(f"VIDEO_BG_KIND={bg_kind}")

    render_overlay_video(audio_path, bg_vertical_big)

    # cleanup temps
    for tmp in [sfx_path, voice_path, audio_path, PROMO / "_voice_fallback.wav", PROMO / "_tts.ps1", PROMO / "_tts_text.txt"]:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass

    print("DONE")


if __name__ == "__main__":
    main()
