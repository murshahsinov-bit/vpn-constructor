# -*- coding: utf-8 -*-
"""Публичные бесплатные узлы как отдельный, явно помеченный источник.

Модуль НЕ заменяет собственные серверы TASKO VPN: он собирает открытые
подписки третьих лиц, убирает дубликаты и отдаёт их по отдельному адресу
`/sub/free.txt`. В пользовательском интерфейсе этот источник помечен как
экспериментальный и ненадёжный.

Url'ы источников жёстко зашиты и используют только https: это исключает
SSRF со стороны клиента (в запросе нет пользовательского URL).
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

logger = logging.getLogger("free-nodes")

HTTP_USER_AGENT = "taskovpn-free-nodes/1.0"
REQUEST_TIMEOUT = max(1, min(20, int(os.getenv("FREE_NODES_TIMEOUT", "8"))))
CACHE_TTL = max(60, int(os.getenv("FREE_NODES_TTL", "900")))
MAX_SOURCE_BYTES = 4 * 1024 * 1024
# Крупные агрегаторы отдают тысячи строк; ограничиваем один источник, чтобы
# подписка оставалась импортируемой на телефоне.
MAX_PER_SOURCE = max(50, int(os.getenv("FREE_NODES_PER_SOURCE", "600")))

# Только проверенные открытые источники. Никаких токенов и ключей в URL.
SOURCES: tuple[dict[str, str], ...] = (
    {"name": "NodesRadar", "url": "https://radarhub.top/v2ray.txt"},
    {
        "name": "FreeServers",
        "url": "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/static/sub_en",
    },
    {
        "name": "V2Ray Aggregator",
        "url": "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/master/sub/sub_merge.txt",
    },
)

_SUPPORTED = "vless|vmess|trojan|ss|ssr|hysteria2|hy2|tuic"
_LINK_RE = re.compile(
    r"\b((?:" + _SUPPORTED + r")://[^\s<>\"'`\)\]]+)",
    re.IGNORECASE,
)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

DISCLAIMER = (
    "Публичные узлы поддерживаются третьими лицами. Они подходят только для "
    "проверки подключения: нет гарантии доступности, скорости или приватности. "
    "Основная подписка TASKO VPN выдаётся в боте и использует собственные серверы."
)

_lock = threading.Lock()
_cache: dict[str, Any] = {"ts": 0.0, "snapshot": None}


def _decode_body(raw: str) -> str:
    """Возвращает текст подписки: как есть или после base64-декодирования."""
    if _LINK_RE.search(raw):
        return raw
    cleaned = "".join(raw.split())
    if not cleaned:
        return raw
    for candidate in (cleaned, cleaned.replace("-", "+").replace("_", "/")):
        try:
            padded = candidate + "=" * (-len(candidate) % 4)
            decoded = base64.b64decode(padded, validate=True).decode("utf-8", "ignore")
        except (binascii.Error, ValueError):
            continue
        if _LINK_RE.search(decoded):
            return decoded
    return raw


def parse_links(text: str) -> list[str]:
    """Извлекает поддерживаемые share-ссылки из текста или base64-подписки."""
    body = _decode_body(text or "")
    links: list[str] = []
    seen: set[tuple[str, str]] = set()
    for match in _LINK_RE.finditer(body):
        link = _CONTROL_RE.sub("", match.group(1)).rstrip(".,;")
        try:
            split = urlsplit(link)
        except ValueError:
            continue
        scheme = split.scheme.lower()
        if scheme not in _SUPPORTED or not split.netloc:
            continue
        # vmess:// несёт base64 JSON прямо в netloc, это нормально.
        key = (scheme, split.netloc.lower())
        if key in seen:
            continue
        seen.add(key)
        links.append(link)
    return links


def _fetch_source(source: dict[str, str]) -> tuple[list[str], str]:
    response = requests.get(
        source["url"],
        timeout=REQUEST_TIMEOUT,
        headers={"User-Agent": HTTP_USER_AGENT},
    )
    response.raise_for_status()
    if len(response.content) > MAX_SOURCE_BYTES:
        raise ValueError("источник слишком большой")
    return parse_links(response.text)[:MAX_PER_SOURCE], "ok"


def snapshot(force: bool = False) -> dict[str, Any]:
    """Собирает (или возвращает из кэша) снимок публичных узлов."""
    with _lock:
        cached = _cache.get("snapshot")
        fresh = (
            cached is not None
            and not force
            and time.time() - float(_cache.get("ts") or 0) < CACHE_TTL
        )
        if fresh:
            return dict(cached)

        nodes: list[str] = []
        seen: set[tuple[str, str]] = set()
        sources: list[dict[str, Any]] = []
        for source in SOURCES:
            try:
                found, status = _fetch_source(source)
            except Exception as exc:  # сеть/формат источника — не фатально
                logger.warning("источник %s недоступен: %s", source["name"], type(exc).__name__)
                found, status = [], "error"
            added = 0
            for link in found:
                split = urlsplit(link)
                key = (split.scheme.lower(), split.netloc.lower())
                if key in seen:
                    continue
                seen.add(key)
                nodes.append(link)
                added += 1
            sources.append({"name": source["name"], "status": status, "count": added})

        if not nodes and cached is not None:
            stale = dict(cached)
            stale["stale"] = True
            stale["sources"] = sources
            return stale

        protocols: dict[str, int] = {}
        for link in nodes:
            scheme = urlsplit(link).scheme.lower()
            protocols[scheme] = protocols.get(scheme, 0) + 1

        result: dict[str, Any] = {
            "nodes": nodes,
            "count": len(nodes),
            "protocols": dict(sorted(protocols.items())),
            "sources": sources,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "stale": False,
        }
        _cache["ts"] = time.time()
        _cache["snapshot"] = result
        return dict(result)


def metadata() -> dict[str, Any]:
    """Метаданные для сайта: без самих ключей и без адресов источников."""
    snap = snapshot()
    return {
        "count": snap["count"],
        "protocols": snap["protocols"],
        "sources": snap["sources"],
        "updated_at": snap["updated_at"],
        "stale": bool(snap["stale"]),
        "disclaimer": DISCLAIMER,
    }


def subscription(snap: dict[str, Any] | None = None) -> str:
    """Готовая base64-подписка в формате v2rayN для импорта в клиент."""
    current = snap or snapshot()
    header = (
        "# TASKO VPN — публичные узлы (эксперимент)\n"
        "# Узлы поддерживаются третьими лицами: без гарантии доступности и приватности.\n"
        "# Для постоянного использования оформите подписку в @taskovpnbot.\n"
    )
    body = header + "\n".join(current["nodes"]) + "\n"
    return base64.b64encode(body.encode("utf-8")).decode("ascii")
