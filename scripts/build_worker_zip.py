# -*- coding: utf-8 -*-
"""Собирает `netrun-worker.zip` для деплоя воркера в Netrun.

В архиве файлы лежат в корне (Netrun ждёт `app.py` и `Dockerfile` сверху), а не
в папке `netrun_worker/`. Вместе с воркером уезжает Telegram-бот: Netrun Free
не позволяет держать отдельный long-polling процесс, поэтому бот принимает
апдейты через `/telegram/webhook` внутри того же приложения.

Состояние (`data/trials.json`, `clients.json`, `auto.json`) в архив не попадает:
это данные конкретной установки. APK для выдачи кладётся отдельно в
`assets/TaskoVPN.apk` — если файл есть, он тоже включается в архив.
Картинки для экранов бота лежат в `assets/bot/*.png` и уезжают вместе с ним.
Сайт лежит в `site/` (файлы в корне архива, как и expects воркер).

Запуск: C:\\Python315\\python.exe scripts\\build_worker_zip.py
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "netrun_worker"
TARGET = ROOT / "netrun-worker.zip"
BOT_SOURCE = ROOT / "billing_bot"

INCLUDE = [
    "app.py",
    "telegram_bot.py",
    "licensing.py",
    "plans.py",
    "trials.py",
    "revocations.py",
    "hwid_ledger.py",
    "speed_limit.py",
    "speed_policy.json",
    "operator_whitelist.py",
    "operator_data.json",
    "naming.py",
    "countries.py",
    "geoip.py",
    "free_nodes.py",
    "ru_bypass.py",
    "free_sources.txt",
    "requirements.txt",
    "Dockerfile",
    ".dockerignore",
    "data/ip2country.bin.z",
    # Резервный источник подписки, если GitHub недоступен (см. DEPLOY_NETRUN.md).
    "auto.json",
    "auto_all.txt",
    "auto_all_happ.txt",
    "auto_ios.txt",
    "auto_ios_happ.txt",
    "auto_ios_all.txt",
    "whitelist.json",
    "whitelist_all.txt",
    "whitelist_all_happ.txt",
]

# Бот в деплое — пакет, а не Set/app: telegram_bot.py импортирует
# `billing_bot.handler`, поэтому нужен `__init__.py` и все модули.
BOT_INCLUDE = [
    "__init__.py",
    "main.py",
    "handler.py",
    "core.py",
    "payments.py",
    "worker_client.py",
    "logging_safety.py",
    "validators.py",
    "legal_texts.py",
    "requirements.txt",
    ".env.example",
    "README.md",
]

SITE_SOURCE = ROOT / "site"
SITE_INCLUDE = [
    "index.html",
    "styles.css",
    "app.js",
    "vendor/qrcode.min.js",
    "icon.png",
    "og.png",
    "robots.txt",
    "sitemap.xml",
    "legal/privacy.html",
    "legal/terms.html",
    "legal/support.html",
    "legal/tariffs.html",
]

APK = ROOT / "assets" / "TaskoVPN.apk"
BOT_PHOTOS = [
    "welcome.png",
    "plans.png",
    "android.png",
    "iphone.png",
    "subscription.png",
    "support.png",
    "payment.png",
]


def build_free_snapshot() -> str:
    """Готовит снимок резервных узлов заранее, чтобы выдача отвечала сразу."""
    sys.path.insert(0, str(ROOT))
    from netrun_worker import free_nodes

    snap = free_nodes.snapshot(force=True)
    print(f"reserve nodes snapshot: {snap['count']} узлов из {len(snap['sources'])} источников")
    return json.dumps(snap, ensure_ascii=False)


def main() -> None:
    snapshot_json = build_free_snapshot()
    missing = [name for name in INCLUDE if not (SOURCE / name).exists()]
    missing += [name for name in BOT_INCLUDE if not (BOT_SOURCE / name).exists()]
    SHARED_FILES = ("__init__.py", "constants.py", "site_auth.py", "node_filter.py")
    missing += [
        f"shared/{name}" for name in SHARED_FILES
        if not (ROOT / "shared" / name).is_file()
    ]
    missing += [f"site/{name}" for name in SITE_INCLUDE if not (SITE_SOURCE / name).is_file()]
    missing += [
        f"assets/bot/{name}" for name in BOT_PHOTOS
        if not (ROOT / "assets" / "bot" / name).is_file()
    ]
    if missing:
        raise SystemExit(f"нет файлов: {', '.join(missing)}")
    with zipfile.ZipFile(TARGET, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in INCLUDE:
            archive.write(SOURCE / name, name)
        archive.writestr("free_snapshot.json", snapshot_json)
        for name in BOT_INCLUDE:
            archive.write(BOT_SOURCE / name, f"billing_bot/{name}")
        for name in SHARED_FILES:
            archive.write(ROOT / "shared" / name, f"shared/{name}")
        for name in SITE_INCLUDE:
            archive.write(SITE_SOURCE / name, f"site/{name}")
        for name in BOT_PHOTOS:
            archive.write(ROOT / "assets" / "bot" / name, f"assets/bot/{name}")
        if APK.is_file():
            archive.write(APK, "assets/TaskoVPN.apk")
    count = (
        len(INCLUDE) + 1 + len(BOT_INCLUDE) + len(SITE_INCLUDE)
        + len(BOT_PHOTOS) + int(APK.is_file())
    )
    size = TARGET.stat().st_size
    print(f"{TARGET.name}: {count} файлов, {size / 1024:.0f} КБ")


if __name__ == "__main__":
    main()
