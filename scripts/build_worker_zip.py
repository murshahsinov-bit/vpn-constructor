# -*- coding: utf-8 -*-
"""Собирает `netrun-worker.zip` для деплоя воркера в Netrun.

В архиве файлы лежат в корне (Netrun ждёт `app.py` и `Dockerfile` сверху), а не
в папке `netrun_worker/`. Состояние (`data/trials.json`, `clients.json`,
`auto.json`) в архив не попадает: это данные конкретной установки.

Запуск: C:\\Python315\\python.exe scripts\\build_worker_zip.py
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "netrun_worker"
TARGET = ROOT / "netrun-worker.zip"

INCLUDE = [
    "app.py",
    "licensing.py",
    "plans.py",
    "trials.py",
    "naming.py",
    "countries.py",
    "geoip.py",
    "requirements.txt",
    "Dockerfile",
    ".dockerignore",
    "data/ip2country.bin.z",
    # Резервный источник подписки, если GitHub недоступен (см. DEPLOY_NETRUN.md).
    "auto.json",
    "auto_all.txt",
    "auto_all_happ.txt",
    "whitelist.json",
    "whitelist_all.txt",
    "whitelist_all_happ.txt",
]


def main() -> None:
    missing = [name for name in INCLUDE if not (SOURCE / name).exists()]
    if missing:
        raise SystemExit(f"нет файлов: {', '.join(missing)}")
    with zipfile.ZipFile(TARGET, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in INCLUDE:
            archive.write(SOURCE / name, name)
    size = TARGET.stat().st_size
    print(f"{TARGET.name}: {len(INCLUDE)} файлов, {size / 1024:.0f} КБ")


if __name__ == "__main__":
    main()
