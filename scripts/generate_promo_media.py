import asyncio
import math
import os
import subprocess
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
PROMO = ROOT / "promo"
FONTS = Path(r"C:\Windows\Fonts")

BG = (11, 18, 21, 255)           # #0B1215
EMERALD = (16, 185, 129, 255)    # #10B981
EMERALD_SOFT = (52, 211, 153, 255)
WHITE = (245, 250, 250, 255)
MUTED = (170, 200, 195, 255)

VOICE = "ru-RU-DmitryNeural"
VOICE_RATE = "+15%"
VOICE_VOLUME = "+10%"
VOICE_TEXT = "ТАСКО ВПН — быстрый интернет без границ. Ссылка в описании!"

W, H = 720, 1280
FPS = 30
DURATION = 4.0
FRAMES = int(FPS * DURATION)
SR = 44100


def ffmpeg_bin():
    return "ffmpeg"


_FONT_CACHE = {}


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


# ---------------------- COVER ----------------------

def make_cover():
    Wc, Hc = 1280, 720
    img = make_vertical_gradient((Wc, Hc), BG, (8, 28, 28, 255))
    add_radial_glow(img, (int(Wc * 0.72), int(Hc * 0.35)), 420, EMERALD, alpha=120)
    add_radial_glow(img, (int(Wc * 0.20), int(Hc * 0.75)), 320, (0, 180, 140), alpha=70)
    add_radial_glow(img, (int(Wc * 0.5), int(Hc * 0.1)), 260, (16, 185, 129), alpha=40)

    grid = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(0, Wc, 80):
        gd.line([(x, 0), (x, Hc)], fill=(16, 185, 129, 16), width=1)
    for y in range(0, Hc, 80):
        gd.line([(0, y), (Wc, y)], fill=(16, 185, 129, 16), width=1)
    img.alpha_composite(grid)

    frame = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rounded_rectangle((24, 24, Wc - 24, Hc - 24), radius=28, outline=(16, 185, 129, 150), width=2)
    fd.rounded_rectangle((30, 30, Wc - 30, Hc - 30), radius=24, outline=(16, 185, 129, 55), width=1)
    img.alpha_composite(frame)

    d = ImageDraw.Draw(img)
    label_f = font(28, True)
    label = "TASKO VPN  •  ПАРТНЁРСКАЯ ПРОГРАММА"
    lw, lh = measure_text(d, label, label_f)
    pill_w = lw + 70
    pill_h = 58
    pill_x0 = (Wc - pill_w) // 2
    pill_y0 = 58
    draw_glossy_card(img, (pill_x0, pill_y0, pill_x0 + pill_w, pill_y0 + pill_h), radius=29,
                     fill=(10, 50, 45, 175), outline=(16, 185, 129, 170), width=2)
    d = ImageDraw.Draw(img)
    dot_x = pill_x0 + 28
    dot_y = pill_y0 + pill_h // 2
    d.ellipse((dot_x - 6, dot_y - 6, dot_x + 6, dot_y + 6), fill=EMERALD_SOFT)
    d.text(((Wc - lw) / 2 + 10, pill_y0 + (pill_h - lh) / 2 - 2), label, font=label_f, fill=EMERALD_SOFT)

    title = "ОПЛАТА ЗА ПРОСМОТРЫ"
    title_f = font(84, True)
    glow_text(img, (Wc // 2, 210), title, title_f, WHITE, (16, 185, 129, 130), blur=18, anchor="mt")
    d = ImageDraw.Draw(img)

    sub = "Снимай Shorts / Reels / TikTok про TASKO VPN"
    sub_f = font(38, False)
    d.text((Wc // 2, 325), sub, font=sub_f, fill=MUTED, anchor="mt")

    rates = [("YouTube", "90 ₽"), ("Reels", "80 ₽"), ("TikTok", "60 ₽"), ("VK", "45 ₽")]
    card_w, card_h, gap = 250, 112, 22
    total_w = len(rates) * card_w + (len(rates) - 1) * gap
    start_x = (Wc - total_w) // 2
    y0 = 400
    for i, (name, price) in enumerate(rates):
        x0 = start_x + i * (card_w + gap)
        box = (x0, y0, x0 + card_w, y0 + card_h)
        draw_glossy_card(img, box, radius=24, fill=(18, 50, 48, 185), outline=(16, 185, 129, 170), width=2)
        d = ImageDraw.Draw(img)
        d.text((x0 + card_w / 2, y0 + 22), name, font=font(30, False), fill=MUTED, anchor="mt")
        d.text((x0 + card_w / 2, y0 + 58), price, font=font(44, True), fill=EMERALD_SOFT, anchor="mt")

    d.line([(Wc // 2 - 220, 555), (Wc // 2 + 220, 555)], fill=(16, 185, 129, 130), width=2)
    d.ellipse((Wc // 2 - 5, 550, Wc // 2 + 5, 560), fill=EMERALD)

    badge = "@taskovpnbot • #taskovpn"
    bf = font(36, True)
    bw, bh = measure_text(d, badge, bf)
    bx0 = (Wc - (bw + 84)) // 2
    by0 = 590
    draw_glossy_card(img, (bx0, by0, bx0 + bw + 84, by0 + 74), radius=37,
                     fill=(10, 55, 48, 205), outline=(52, 211, 153, 190), width=2)
    d = ImageDraw.Draw(img)
    d.text((Wc // 2, by0 + (74 - bh) / 2 - 2), badge, font=bf, fill=WHITE, anchor="mt")
    d.text((Wc // 2, 682), "Быстрый VPN без границ  •  Подключение за минуту", font=font(22, False), fill=(130, 170, 160, 220), anchor="mt")

    img = add_noise_texture(img, strength=4, seed=7)
    out = PROMO / "contest_cover.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, format="PNG", optimize=True)
    print(f"COVER_OK {out} {out.stat().st_size}")
    return out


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
    chime_len = int(1.6 * sr)
    tc = np.arange(chime_len, dtype=np.float32) / sr
    for f, a, d in [(1046.5, 0.16, 3.5), (1568.0, 0.10, 4.2), (2093.0, 0.07, 5.0), (2637.0, 0.04, 5.8)]:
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
    shimmer = (np.sin(2 * np.pi * 2093.0 * ts) * 0.015 + np.sin(2 * np.pi * 2637.0 * ts) * 0.008) * np.exp(-1.8 * ts)
    stereo[shimmer_start:, 0] += shimmer
    stereo[shimmer_start:, 1] += shimmer * 0.9

    peak = np.max(np.abs(stereo))
    if peak > 0:
        stereo = stereo / peak * 0.55
    fade_len = int(0.15 * sr)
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
    """Beautiful neon jingle fallback when TTS is unavailable (no silence)."""
    n = int(duration * sr)
    t = np.arange(n, dtype=np.float32) / sr
    stereo = np.zeros((n, 2), dtype=np.float32)
    notes = [
        (0.10, 523.25, 0.22),
        (0.28, 659.25, 0.22),
        (0.46, 783.99, 0.24),
        (0.72, 1046.5, 0.45),
        (1.10, 783.99, 0.20),
        (1.30, 1046.5, 0.60),
    ]
    for start, freq, dur in notes:
        s0 = int(start * sr)
        ln = int(dur * sr)
        if s0 >= n:
            continue
        end = min(n, s0 + ln)
        ln = end - s0
        tt = np.arange(ln, dtype=np.float32) / sr
        env = np.exp(-3.2 * tt) * np.clip(tt / 0.01, 0, 1)
        sig = (0.55 * np.sin(2 * np.pi * freq * tt)
               + 0.20 * np.sin(2 * np.pi * freq * 2 * tt)
               + 0.08 * np.sin(2 * np.pi * freq * 3 * tt)) * env * 0.22
        stereo[s0:end, 0] += sig
        stereo[s0:end, 1] += sig * 0.96
    pad = (0.04 * np.sin(2 * np.pi * 261.63 * t) + 0.03 * np.sin(2 * np.pi * 392.00 * t)) * np.exp(-0.5 * t)
    pad *= np.clip(t / 0.2, 0, 1)
    stereo[:, 0] += pad
    stereo[:, 1] += pad
    s0 = int(0.02 * sr)
    ln = int(0.5 * sr)
    tt = np.arange(ln, dtype=np.float32) / sr
    noise = np.random.default_rng(99).standard_normal(ln).astype(np.float32)
    kernel = np.ones(60, dtype=np.float32) / 60.0
    whoosh = np.convolve(noise, kernel, mode="same") * np.sin(np.pi * tt / tt[-1]) * 0.10
    stereo[s0:s0+ln, 0] += whoosh
    stereo[s0:s0+ln, 1] += whoosh
    peak = np.max(np.abs(stereo))
    if peak > 0:
        stereo = stereo / peak * 0.7
    fade_len = int(0.2 * sr)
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


async def _generate_tts_edge_async(out_path: Path):
    import edge_tts
    communicate = edge_tts.Communicate(VOICE_TEXT, VOICE, rate=VOICE_RATE, volume=VOICE_VOLUME)
    await communicate.save(str(out_path))


def _generate_tts_sapi(out_path: Path) -> bool:
    wav_path = out_path.with_suffix(".wav")
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate=2; $s.Volume=100; "
        f"$s.SetOutputToWaveFile('{str(wav_path)}'); "
        f"$s.Speak('{VOICE_TEXT}'); "
        "$s.Dispose();"
    )
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=12)
        if r.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 1000:
            cmd = [ffmpeg_bin(), "-y", "-i", str(wav_path), "-ar", "44100", "-ac", "2", str(out_path)]
            rr = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            try:
                wav_path.unlink()
            except Exception:
                pass
            if rr.returncode == 0 and out_path.exists() and out_path.stat().st_size > 1000:
                print(f"TTS_SAPI_OK {out_path} {out_path.stat().st_size}")
                return True
    except Exception as e:
        print(f"TTS_SAPI_FAIL {e}")
    return False


def generate_tts(out_path: Path):
    try:
        asyncio.run(asyncio.wait_for(_generate_tts_edge_async(out_path), timeout=8))
        if out_path.exists() and out_path.stat().st_size > 1000:
            print(f"TTS_EDGE_OK {out_path} {out_path.stat().st_size}")
            return out_path
    except Exception as e:
        print(f"TTS_EDGE_TIMEOUT_OR_FAIL {e}")

    if os.name == "nt" and _generate_tts_sapi(out_path):
        return out_path

    fallback = out_path.with_name("_voice_fallback.wav")
    _synth_voice_fallback_wav(fallback)
    return fallback


def mix_audio(voice_path: Path | None, sfx_path: Path, out_path: Path, duration: float = DURATION):
    if voice_path and voice_path.exists():
        filter_complex = (
            "[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.55[sfx];"
            "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,adelay=200|200,volume=1.0[vox];"
            "[sfx][vox]amix=inputs=2:duration=first:dropout_transition=2,apad,atrim=0:{dur},"
            "afade=t=out:st={fade_start}:d=0.25[aout]"
        ).format(dur=duration, fade_start=duration - 0.25)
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
    label = "⚡ @taskovpnbot"
    f = font(36, True)
    d = ImageDraw.Draw(img)
    bb = d.textbbox((0, 0), label, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = 44, 22
    bw, bh = tw + pad_x * 2, th + pad_y * 2
    pulse = 0.5 + 0.5 * math.sin(t * 3.2)
    scale = 1.0 + 0.035 * pulse
    bw2, bh2 = int(bw * scale), int(bh * scale)
    x0 = int(center_x - bw2 / 2)
    y0 = int(center_y - bh2 / 2)
    x1, y1 = x0 + bw2, y0 + bh2

    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    ga = int((60 + 70 * pulse) * alpha_scale)
    gd.rounded_rectangle((x0 - 10, y0 - 10, x1 + 10, y1 + 10), radius=bh2 // 2 + 10, fill=(16, 185, 129, ga))
    glow = glow.filter(ImageFilter.GaussianBlur(14))
    img.alpha_composite(glow)

    btn = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(btn)
    bd.rounded_rectangle((x0, y0, x1, y1), radius=bh2 // 2, fill=(10, 90, 72, int(230 * alpha_scale)),
                         outline=(52, 211, 153, int((180 + 60 * pulse) * alpha_scale)), width=3)
    bd.rounded_rectangle((x0 + 3, y0 + 3, x1 - 3, y0 + bh2 // 2), radius=max(10, bh2 // 2 - 3), fill=(255, 255, 255, int(28 * alpha_scale)))
    img.alpha_composite(btn)
    d = ImageDraw.Draw(img)
    d.text((center_x - tw / 2 - bb[0], center_y - th / 2 - bb[1]), label, font=f, fill=(245, 255, 250, int(255 * alpha_scale)))


def draw_neon_frame_glare(img, rect, t, alpha_scale=1.0):
    x0, y0, x1, y1 = rect
    w = x1 - x0
    h = y1 - y0
    radius = 36
    perim = 2 * (w + h)
    pos = (t / DURATION) * perim
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((x0, y0, x1, y1), radius=radius, outline=(16, 185, 129, int(90 * alpha_scale)), width=3)
    ld.rounded_rectangle((x0 - 2, y0 - 2, x1 + 2, y1 + 2), radius=radius + 2, outline=(16, 185, 129, int(35 * alpha_scale)), width=5)

    def point_at(s):
        s = s % perim
        if s < w:
            return (x0 + s, y0)
        s -= w
        if s < h:
            return (x1, y0 + s)
        s -= h
        if s < w:
            return (x1 - s, y1)
        s -= w
        return (x0, y1 - s)

    seg_len = 220
    for i in range(40):
        p = (pos - i * (seg_len / 40)) % perim
        x, y = point_at(p)
        fade = 1.0 - (i / 40.0)
        a = int(220 * fade * alpha_scale)
        r = 3 + int(4 * fade)
        ld.ellipse((x - r, y - r, x + r, y + r), fill=(120, 255, 210, a))
    layer = layer.filter(ImageFilter.GaussianBlur(3))
    img.alpha_composite(layer)

    head = point_at(pos)
    hl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    for r, a in [(16, 90), (9, 160), (4, 240)]:
        hd.ellipse((head[0] - r, head[1] - r, head[0] + r, head[1] + r), fill=(180, 255, 230, int(a * alpha_scale)))
    hl = hl.filter(ImageFilter.GaussianBlur(2))
    img.alpha_composite(hl)


def render_banner_frame(t: float, alpha_mode: bool = False, bg_base: Image.Image | None = None):
    if alpha_mode:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    else:
        img = bg_base.copy() if bg_base is not None else make_vertical_gradient((W, H), BG, (6, 24, 24, 255))

    card_p = ease_out_cubic((t - 0.05) / 0.7)
    title_p = ease_out_cubic((t - 0.25) / 0.7)
    sub_p = ease_out_cubic((t - 0.45) / 0.7)
    status_p = ease_out_cubic((t - 0.8) / 0.6)
    btn_p = ease_out_back((t - 1.0) / 0.8)
    foot_p = ease_out_cubic((t - 1.2) / 0.6)

    card_margin_x = 46
    card_top = 200
    card_bottom = 1080
    card = (card_margin_x, card_top, W - card_margin_x, card_bottom)
    card_dy = int((1 - card_p) * 100)
    card_draw = (card[0], card[1] + card_dy, card[2], card[3] + card_dy)
    card_alpha = clamp01(card_p)

    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((card_draw[0] + 8, card_draw[1] + 12, card_draw[2] + 8, card_draw[3] + 12), radius=36, fill=(0, 0, 0, int(90 * card_alpha)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    img.alpha_composite(shadow)

    card_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    cd = ImageDraw.Draw(card_layer)
    cd.rounded_rectangle(card_draw, radius=36, fill=(16, 36, 36, int(235 * card_alpha)), outline=(16, 185, 129, int(160 * card_alpha)), width=2)
    gx0, gy0, gx1, gy1 = card_draw
    cd.rounded_rectangle((gx0 + 3, gy0 + 3, gx1 - 3, gy0 + int((gy1 - gy0) * 0.35)), radius=32, fill=(255, 255, 255, int(18 * card_alpha)))
    cd.rounded_rectangle((gx0 + 3, gy1 - int((gy1 - gy0) * 0.25), gx1 - 3, gy1 - 3), radius=32, fill=(16, 185, 129, int(10 * card_alpha)))
    img.alpha_composite(card_layer)

    if card_alpha > 0.05:
        draw_neon_frame_glare(img, card_draw, t, alpha_scale=card_alpha)

    cx = W // 2
    badge_p = ease_out_cubic((t - 0.15) / 0.6)
    badge_y = 110 + int((1 - badge_p) * 30)
    badge_text = "TASKO VPN"
    bf = font(26, True)
    dtmp = ImageDraw.Draw(img)
    bw, bh = measure_text(dtmp, badge_text, bf)
    pill = (cx - bw // 2 - 34, badge_y - 14, cx + bw // 2 + 34, badge_y + bh + 14)
    draw_glossy_card(img, pill, radius=26, fill=(10, 50, 45, int(180 * badge_p)), outline=(16, 185, 129, int(170 * badge_p)), width=2)
    d = ImageDraw.Draw(img)
    d.ellipse((pill[0] + 18, badge_y + bh // 2 - 4, pill[0] + 28, badge_y + bh // 2 + 6), fill=(52, 211, 153, int(255 * badge_p)))
    d.text((cx - bw / 2 + 8, badge_y), badge_text, font=bf, fill=(52, 211, 153, int(255 * badge_p)))

    title_y = 360 + card_dy + int((1 - title_p) * 50)
    t1, t2, t3 = "БЫСТРЫЙ", "ИНТЕРНЕТ", "БЕЗ ГРАНИЦ"
    f_big = font(86, True)
    f_mid = font(74, True)
    glow_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    for txt, yy, ff in [(t1, title_y, f_big), (t2, title_y + 98, f_big), (t3, title_y + 200, f_mid)]:
        bb = gd.textbbox((0, 0), txt, font=ff)
        tw = bb[2] - bb[0]
        gd.text((cx - tw / 2, yy), txt, font=ff, fill=(16, 185, 129, int(90 * title_p)))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(12))
    img.alpha_composite(glow_layer)
    d = ImageDraw.Draw(img)
    for txt, yy, ff, col in [(t1, title_y, f_big, (245, 250, 250, int(255 * title_p))),
                             (t2, title_y + 98, f_big, (52, 211, 153, int(255 * title_p))),
                             (t3, title_y + 200, f_mid, (245, 250, 250, int(255 * title_p)))]:
        bb = d.textbbox((0, 0), txt, font=ff)
        tw = bb[2] - bb[0]
        d.text((cx - tw / 2, yy), txt, font=ff, fill=col)

    sub_y = title_y + 305 + int((1 - sub_p) * 30)
    sf = font(30, False)
    sub_text = "Защищённое подключение за минуту"
    bb = d.textbbox((0, 0), sub_text, font=sf)
    tw = bb[2] - bb[0]
    d.text((cx - tw / 2, sub_y), sub_text, font=sf, fill=(170, 205, 198, int(230 * sub_p)))

    line_a = int(140 * sub_p)
    d.line([(cx - 140, sub_y + 56), (cx + 140, sub_y + 56)], fill=(16, 185, 129, line_a), width=2)
    d.ellipse((cx - 5, sub_y + 51, cx + 5, sub_y + 61), fill=(16, 185, 129, line_a))

    status_cx = cx - 130
    status_y = sub_y + 118 + int((1 - status_p) * 20)
    if status_p > 0.01:
        draw_status_indicator(img, status_cx, status_y, t, alpha_scale=status_p)

    btn_y = 870 + card_dy + int((1 - min(1.0, btn_p)) * 40)
    if btn_p > 0.01:
        draw_pulsing_button(img, cx, btn_y, t, alpha_scale=clamp01(btn_p))

    foot_y = 970 + card_dy
    foot_f = font(24, False)
    foot_text = "Ссылка в описании  •  @taskovpnbot"
    bb = d.textbbox((0, 0), foot_text, font=foot_f)
    tw = bb[2] - bb[0]
    d.text((cx - tw / 2, foot_y + int((1 - foot_p) * 16)), foot_text, font=foot_f, fill=(140, 185, 175, int(220 * foot_p)))

    rng = np.random.default_rng(77)
    spark_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd2 = ImageDraw.Draw(spark_layer)
    for i in range(14):
        sx = int(rng.integers(90, W - 90))
        base_y = int(rng.integers(260, 1040))
        phase = rng.random() * math.pi * 2
        sy = int(base_y - 24 * math.sin(t * 1.5 + phase))
        sr = 2 + int(2 * (0.5 + 0.5 * math.sin(t * 2 + phase)))
        sa = int((40 + 50 * (0.5 + 0.5 * math.sin(t * 2.2 + phase))) * card_alpha)
        sd2.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(120, 255, 210, sa))
    img.alpha_composite(spark_layer)
    return img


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


def _start_ffmpeg_alpha(out_path: Path, audio_path: Path):
    cmd = [
        ffmpeg_bin(), "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgba",
        "-s", f"{W}x{H}",
        "-r", str(FPS),
        "-i", "-",
        "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libvpx-vp9",
        "-b:v", "0",
        "-crf", "34",
        "-deadline", "realtime",
        "-cpu-used", "8",
        "-row-mt", "1",
        "-pix_fmt", "yuva420p",
        "-auto-alt-ref", "0",
        "-c:a", "libopus",
        "-b:a", "96k",
        "-t", str(DURATION),
        str(out_path),
    ]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_bg_base():
    img = make_vertical_gradient((W, H), BG, (6, 24, 24, 255))
    add_radial_glow(img, (W // 2, int(H * 0.42)), 360, EMERALD, alpha=95)
    add_radial_glow(img, (W // 2, int(H * 0.78)), 260, (0, 160, 120), alpha=55)
    return img


def _render_sequence(pipe_proc, mode: str, bg_base: Image.Image | None = None):
    for i in range(FRAMES):
        t = i / FPS
        frame_rgba = render_banner_frame(t, alpha_mode=True)
        if mode == "alpha":
            payload = frame_rgba.tobytes()
        else:
            bg = bg_base.copy()
            bg.alpha_composite(frame_rgba)
            payload = bg.convert("RGB").tobytes()
        try:
            pipe_proc.stdin.write(payload)
        except BrokenPipeError:
            err = ""
            try:
                if pipe_proc.stderr:
                    err = pipe_proc.stderr.read().decode("utf-8", errors="ignore")[-2000:]
            except Exception:
                pass
            raise RuntimeError(f"ffmpeg {mode} pipe broke: {err}")
        if i % 30 == 0 or i == FRAMES - 1:
            print(f"FRAME_{mode.upper()} {i+1}/{FRAMES}")


def render_videos(audio_path: Path):
    overlay_path = PROMO / "taskovpn_banner_overlay.mp4"
    alpha_path = PROMO / "taskovpn_banner_alpha.webm"
    bg_base = build_bg_base()

    # Sequential encoding to avoid dual-pipe deadlock.
    p_overlay = _start_ffmpeg_overlay(overlay_path, audio_path)
    try:
        _render_sequence(p_overlay, "overlay", bg_base=bg_base)
    finally:
        try:
            if p_overlay.stdin:
                p_overlay.stdin.close()
        except Exception:
            pass
    p_overlay.communicate()
    if p_overlay.returncode != 0:
        raise RuntimeError(f"overlay ffmpeg failed: {p_overlay.returncode}")
    print(f"OVERLAY_OK {overlay_path} {overlay_path.stat().st_size}")

    p_alpha = _start_ffmpeg_alpha(alpha_path, audio_path)
    try:
        _render_sequence(p_alpha, "alpha", bg_base=None)
    finally:
        try:
            if p_alpha.stdin:
                p_alpha.stdin.close()
        except Exception:
            pass
    p_alpha.communicate()
    if p_alpha.returncode != 0:
        raise RuntimeError(f"alpha ffmpeg failed: {p_alpha.returncode}")
    print(f"ALPHA_OK {alpha_path} {alpha_path.stat().st_size}")
    return overlay_path, alpha_path


def main():
    PROMO.mkdir(parents=True, exist_ok=True)
    make_cover()

    sfx_path = PROMO / "_sfx.wav"
    voice_path = PROMO / "_voice.mp3"
    audio_path = PROMO / "_banner_audio.m4a"

    synth_sfx_wav(sfx_path, duration=DURATION, sr=SR)
    voice = generate_tts(voice_path)
    mix_audio(voice, sfx_path, audio_path, duration=DURATION)
    render_videos(audio_path)

    for p in [sfx_path, voice_path, audio_path, PROMO / "_voice_fallback.wav"]:
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass

    print("DONE")


if __name__ == "__main__":
    main()
