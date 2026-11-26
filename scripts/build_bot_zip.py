#!/usr/bin/env python3
r"""Собирает архив бота для Bothost (файлы в корне архива).

    C:\Python315\python.exe scripts\build_bot_zip.py

Bothost запускает `main.py` из корня, поэтому `billing_bot/` пакуется без
вложенной папки. Секреты не попадают в архив: только `.env.example`.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "billing_bot"
OUT = ROOT / "shieldvpn-bothost-bot.zip"

FILES = [
    "main.py",
    "handler.py",
    "core.py",
    "worker_client.py",
    "payments.py",
    "requirements.txt",
    ".env.example",
    "README.md",
]


def main() -> int:
    missing = [name for name in FILES if not (SRC / name).exists()]
    if missing:
        print("нет файлов:", ", ".join(missing))
        return 1
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.write(SRC / name, name)
        archive.writestr("data/.gitkeep", "")
    size = OUT.stat().st_size
    print(f"{OUT.name}: {len(FILES) + 1} файлов, {size} байт")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
