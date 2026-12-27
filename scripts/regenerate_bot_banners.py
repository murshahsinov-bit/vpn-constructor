from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import math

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

FONT_CANDIDATES_BOLD = [
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\calibrib.ttf",
]
FONT_CANDIDATES_REG = [
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
]

def pick_font(candidates, size):
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size=size)
    raise RuntimeError("No Cyrillic-capable TTF font found")

def draw_glow(base, cx, cy, r, color, alpha):
    glow = Image.new("RGBA", (W,H), (0,0,0,0))
    g = ImageDraw.Draw(glow)
    g.ellipse([cx-r,cy-r,cx+r,cy+r], fill=(*color,alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=r*0.35))
    base.alpha_composite(glow)

def make_banner(filename: str, badge: str, title: str, subtitle: str, accent=EMERALD):
    img = Image.new("RGBA", (W,H), (*BG,255))
    draw = ImageDraw.Draw(img)

    # background gradient / glows
    for y in range(H):
        t = y / (H-1)
        r = int(BG[0]*(1-t) + 16*t)
        g = int(BG[1]*(1-t) + 20*t)
        b = int(BG[2]*(1-t) + 38*t)
        draw.line([(0,y),(W,y)], fill=(r,g,b,255))

    draw_glow(img, 980, 180, 260, VIOLET, 90)
    draw_glow(img, 860, 420, 240, BLUE, 70)
    draw_glow(img, 320, 320, 220, accent, 70)

    # subtle grid
    grid = ImageDraw.Draw(img)
    for x in range(0, W, 64):
        grid.line([(x,0),(x,H)], fill=(255,255,255,10))
    for y in range(0, H, 64):
        grid.line([(0,y),(W,y)], fill=(255,255,255,10))

    # main card
    card = Image.new("RGBA", (W,H), (0,0,0,0))
    cd = ImageDraw.Draw(card)
    x0,y0,x1,y1 = 64, 72, W-64, H-72
    cd.rounded_rectangle([x0,y0,x1,y1], radius=36, fill=(17,24,39,210), outline=(255,255,255,28), width=2)
    img.alpha_composite(card)
    draw = ImageDraw.Draw(img)

    # accent line
    draw.rounded_rectangle([x0, y0, x1, y0+8], radius=8, fill=(*accent,255))

    # badge
    font_badge = pick_font(FONT_CANDIDATES_BOLD, 28)
    font_title = pick_font(FONT_CANDIDATES_BOLD, 72)
    font_sub = pick_font(FONT_CANDIDATES_REG, 36)
    font_brand = pick_font(FONT_CANDIDATES_BOLD, 30)

    bx, by = 120, 132
    bpadx, bpady = 18, 10
    bb = draw.textbbox((0,0), badge, font=font_badge)
    bw, bh = bb[2]-bb[0], bb[3]-bb[1]
    draw.rounded_rectangle([bx,by,bx+bw+bpadx*2,by+bh+bpady*2], radius=16, fill=(accent[0],accent[1],accent[2],40), outline=(accent[0],accent[1],accent[2],160), width=2)
    draw.text((bx+bpadx, by+bpady-2), badge, font=font_badge, fill=(*CYAN,255))

    # title/subtitle
    draw.text((120, 240), title, font=font_title, fill=(*WHITE,255))
    draw.text((120, 340), subtitle, font=font_sub, fill=(*MUTED,255))

    # brand + decorative shield circle
    draw.text((120, 470), "TASKO VPN", font=font_brand, fill=(*WHITE,255))
    draw.text((320, 476), "•  безопасно  •  быстро  •  стабильно", font=pick_font(FONT_CANDIDATES_REG, 24), fill=(140,200,180,255))

    # right-side decorative emblem
    cx, cy = 980, 335
    for i,rad in enumerate([170,130,95]):
        a = 40 - i*8
        draw.ellipse([cx-rad,cy-rad,cx+rad,cy+rad], outline=(accent[0],accent[1],accent[2],a), width=3)
    draw.ellipse([cx-70,cy-70,cx+70,cy+70], fill=(accent[0],accent[1],accent[2],30), outline=(accent[0],accent[1],accent[2],180), width=3)
    # shield icon
    shield = [(cx,cy-62),(cx+52,cy-36),(cx+46,cy+20),(cx,cy+66),(cx-46,cy+20),(cx-52,cy-36)]
    draw.polygon(shield, fill=(10,30,40,220), outline=(*CYAN,220))
    # check
    draw.line([(cx-20,cy+2),(cx-4,cy+20),(cx+28,cy-18)], fill=(*CYAN,255), width=6, joint='curve')
    # sparkles
    for sx,sy,sr in [(850,170,5),(1120,500,4),(1080,170,3),(820,500,3)]:
        draw.ellipse([sx-sr,sy-sr,sx+sr,sy+sr], fill=(*WHITE,180))

    out = OUT / filename
    img.convert('RGB').save(out, format='PNG', optimize=True)
    print('saved', out)

BANNERS = [
    ("menu_main.png", "ГЛАВНОЕ МЕНЮ", "Подключение в один тап", "Быстрый и защищённый доступ к интернету"),
    ("menu_sub.png", "ПОДПИСКА", "Моя подписка", "Статус, срок действия и ваша ссылка доступа"),
    ("menu_trial.png", "ПРОБНЫЙ ПЕРИОД", "3 дня бесплатно", "Активируйте пробный доступ без лишних шагов"),
    ("menu_tariffs.png", "ТАРИФЫ", "Выберите свой план", "Гибкие тарифы TASKO VPN для любого сценария"),
    ("menu_ref.png", "РЕФЕРАЛЫ", "Приглашайте друзей", "Делитесь ссылкой и получайте бонусы"),
    ("menu_faq.png", "ПОМОЩЬ", "Вопросы и ответы", "Инструкции по подключению и частые вопросы"),
    ("menu_promo.png", "АКЦИИ", "Бонусы и предложения", "Специальные условия и полезные новости TASKO VPN"),
    ("menu_subcheck.png", "ПРОВЕРКА", "Проверка подписки", "Подпишитесь на каналы, чтобы получить доступ"),
]

for args in BANNERS:
    make_banner(*args)
print('ok')
