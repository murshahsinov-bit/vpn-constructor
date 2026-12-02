#!/usr/bin/env python3
r"""Собирает архив бота для Bothost (файлы в корне архива).

    C:\Python315\python.exe scripts\build_bot_zip.py

Bothost запускает `main.py` из корня, поэтому `billing_bot/` пакуется без
вложенной папки. Секреты не попадают в архив: только `.env.example`.
Картинки для экранов бота кладутся в `assets/bot/`.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "billing_bot"
OUT = ROOT / "taskovpn-bothost-bot.zip"

FILES = [
    "main.py",
    "handler.py",
    "core.py",
    "worker_client.py",
    "payments.py",
    "logging_safety.py",
    "validators.py",
    "legal_texts.py",
    "requirements.txt",
    ".env.example",
    "README.md",
]
PHOTOS = [
    "welcome.png", "plans.png", "android.png", "iphone.png",
    "subscription.png", "support.png", "payment.png",
]


def main() -> int:
    missing = [name for name in FILES if not (SRC / name).exists()]
    missing += [
        f"assets/bot/{name}" for name in PHOTOS
        if not (ROOT / "assets" / "bot" / name).is_file()
    ]
    if missing:
        print("нет файлов:", ", ".join(missing))
        return 1
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.write(SRC / name, name)
        for name in PHOTOS:
            archive.write(ROOT / "assets" / "bot" / name, f"assets/bot/{name}")
        archive.writestr("data/.gitkeep", "")
    size = OUT.stat().st_size
    print(f"{OUT.name}: {len(FILES) + len(PHOTOS) + 1} файлов, {size} байт")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
