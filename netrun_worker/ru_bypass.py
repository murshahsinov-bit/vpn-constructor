# -*- coding: utf-8 -*-
"""Бесплатные клиентские меры для сетей с фильтрацией и мобильного интернета.

Модуль не поднимает прокси и не меняет сервер: он только нормализует выдаваемые
VLESS-ссылки так, чтобы клиентские реализованные механизмы обхода работали
одинаково во всех приложениях:

* ``fp=firefox`` — uTLS-отпечаток, который не попадает под массовый профиль
  блокировок по «дефолтному» отпечатку браузера;
* XHTTP перед TCP+Vision в мобильном Auto — меньше TLS-рукопожатий на одну
  сессию и, значит, меньше срабатываний правила « burst » на ТСПУ;
* block QUIC (UDP/443) уже включён в маршрутизацию приложения.

Функции чистые: их можно тестировать без сети и без вызова Bot API.
"""

from __future__ import annotations

from html import unescape
from urllib.parse import urlsplit, urlunsplit

# Единый uTLS-отпечаток для всех выдаваемых VLESS-профилей.
RU_TLS_FINGERPRINT = "firefox"


def harden_vless_link(link: str) -> str:
    """Возвращает VLESS-ссылку с каноническим ``fp``; остальное не трогает."""
    # Некоторые резервные источники отдают ссылки с `&amp;` вместо `&`:
    # без нормализации ключ `fp` читается как `amp;fp` и не заменяется.
    raw = unescape((link or "").strip())
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "vless" or not parsed.netloc:
        return raw
    pairs = [item for item in parsed.query.split("&") if item]
    kept = [
        item for item in pairs
        if item.partition("=")[0].strip().lower() != "fp"
    ]
    kept.append(f"fp={RU_TLS_FINGERPRINT}")
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, "&".join(kept), parsed.fragment)
    )


def harden_feed(data: bytes) -> bytes:
    """Применяет ``harden_vless_link`` ко всем ссылкам текстового фида."""
    lines: list[str] = []
    for raw in data.decode("utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "://" not in line:
            lines.append(raw)
            continue
        lines.append(harden_vless_link(line))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _query(link: str, key: str) -> str:
    parsed = urlsplit(link.strip())
    for item in parsed.query.split("&"):
        name, _, value = item.partition("=")
        if name.lower() == key:
            return value.lower()
    return ""


def transport_rank(link: str) -> int:
    """Приоритет транспорта для мобильного Auto: XHTTP, TCP+Vision, остальное."""
    parsed = urlsplit(link.strip())
    if parsed.scheme.lower() != "vless":
        return 3
    network = _query(link, "type") or _query(link, "network") or "tcp"
    if network == "raw":
        network = "tcp"
    security = _query(link, "security")
    if network == "xhttp" and security == "reality":
        return 0
    if network == "tcp" and security == "reality" and "vision" in _query(link, "flow"):
        return 1
    return 2


def pick_mobile_auto(links: list[str]) -> str | None:
    """Выбирает одну лучшую для мобильной сети ссылку и hardening-итог."""
    candidates = [link.strip() for link in links if link.strip()]
    if not candidates:
        return None
    ranked = sorted(
        enumerate(candidates),
        key=lambda pair: (transport_rank(pair[1]), pair[0]),
    )
    return harden_vless_link(ranked[0][1])
