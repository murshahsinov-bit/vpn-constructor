# -*- coding: utf-8 -*-
"""Отправить IndexNow-уведомление об обновлении сайта TASKO VPN.

Ключ публичный: он лежит в корне сайта в файле ``<key>.txt``. Скрипт
использует только stdlib и не читает локальные секреты.

Примеры:

    python scripts/notify_indexnow.py --dry-run
    python scripts/notify_indexnow.py --send
"""

from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

SITE_URL = "https://murshahsinov-bit.github.io/vpn-constructor/site/"
INDEXNOW_KEY = "672f1e9d75b1491491a2f662ae2cfe49"
INDEXNOW_ENDPOINTS = (
    "https://www.bing.com/indexnow",
    "https://yandex.com/indexnow",
    "https://search.seznam.cz/indexnow",
)


def payload(urls: list[str]) -> bytes:
    body = {
        "host": urlparse(SITE_URL).netloc,
        "key": INDEXNOW_KEY,
        "keyLocation": f"{SITE_URL}{INDEXNOW_KEY}.txt",
        "urlList": urls,
    }
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def notify(endpoint: str, urls: list[str], timeout: float) -> tuple[int, str]:
    request = Request(
        endpoint,
        data=payload(urls),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, (response.read(256).decode("utf-8", "replace") or "ok").strip()
    except HTTPError as exc:
        return exc.code, (exc.read(256).decode("utf-8", "replace") or "").strip()
    except (URLError, TimeoutError, OSError) as exc:
        return 0, str(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="IndexNow для GitHub Pages TASKO VPN")
    parser.add_argument("--url", action="append", dest="urls", help="URL сайта (можно несколько)")
    parser.add_argument("--send", action="store_true", help="фактически отправить запросы")
    parser.add_argument("--dry-run", action="store_true", help="только показать запросы (по умолчанию)")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()

    urls = args.urls or [SITE_URL, f"{SITE_URL}sitemap.xml", f"{SITE_URL}robots.txt"]
    body = payload(urls).decode("utf-8")
    print("payload:", body)
    if not args.send or args.dry_run:
        print("dry-run: запросы не отправлены")
        return 0

    failed = False
    for endpoint in INDEXNOW_ENDPOINTS:
        status, response = notify(endpoint, urls, args.timeout)
        print(f"{endpoint}: {status} {response[:120]}")
                                                                               
                                                         
        if status not in (200, 202, 204):
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
