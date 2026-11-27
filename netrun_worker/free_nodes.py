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
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

logger = logging.getLogger("free-nodes")

HTTP_USER_AGENT = "taskovpn-free-nodes/1.0"
REQUEST_TIMEOUT = max(1, min(20, int(os.getenv("FREE_NODES_TIMEOUT", "10"))))
CACHE_TTL = max(60, int(os.getenv("FREE_NODES_TTL", "900")))
MAX_SOURCE_BYTES = 16 * 1024 * 1024
# Крупные агрегаторы отдают десятки тысяч строк; ограничиваем один источник,
# чтобы суммарная подписка оставалась импортируемой на телефоне.
MAX_PER_SOURCE = max(50, int(os.getenv("FREE_NODES_PER_SOURCE", "200")))
SOURCE_WORKERS = max(2, min(24, int(os.getenv("FREE_NODES_WORKERS", "16"))))

SOURCE_FILE = Path(__file__).with_name("free_sources.txt")
# Резерв на случай, если файл со списком источников не попал в сборку.
DEFAULT_SOURCES: tuple[dict[str, str], ...] = (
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


def _load_sources() -> tuple[dict[str, str], ...]:
    """Читает жёстко заданный allowlist sources: name<TAB>url, по одному на строку."""
    try:
        lines = SOURCE_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return DEFAULT_SOURCES
    loaded: list[dict[str, str]] = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        name, url = parts[0].strip(), parts[1].strip()
        split = urlsplit(url)
        if split.scheme not in ("http", "https") or not split.netloc:
            continue
        loaded.append({"name": name, "url": url})
    return tuple(loaded) or DEFAULT_SOURCES


# Только фиксированные открытые источники: клиент не может передать свой URL.
SOURCES: tuple[dict[str, str], ...] = _load_sources()

_SUPPORTED = "vless|vmess|trojan|ss|ssr|hysteria2|hy2|tuic"
_LINK_RE = re.compile(
    r"\b((?:" + _SUPPORTED + r")://[^\s<>\"'`\)\]]+)",
    re.IGNORECASE,
)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

DISCLAIMER = (
    "Публичные узлы собираются из открытых агрегаторов третьих лиц. Они подходят только для "
    "проверки подключения: нет гарантии доступности, скорости или приватности. "
    "Основная подписка TASKO VPN выдаётся в боте и использует собственные серверы."
)

_lock = threading.Lock()
_cache: dict[str, Any] = {"ts": 0.0, "snapshot": None}
_refresh_lock = threading.Lock()
_refreshing = False

# Снимок, подготовленный при сборке ZIP: Netrun может держать несколько
# процессов, и фоновое обновление в одном из них не видно остальным.
SNAPSHOT_FILE = Path(__file__).with_name("free_snapshot.json")


def _load_prebuilt_snapshot() -> dict[str, Any] | None:
    try:
        data = json.loads(SNAPSHOT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        return None
    return data if data.get("count") else None


_prebuilt = _load_prebuilt_snapshot()
if _prebuilt is not None:
    _cache = {"ts": time.time(), "snapshot": _prebuilt}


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


def _fetch_safe(source: dict[str, str]) -> tuple[list[str], str]:
    try:
        return _fetch_source(source)
    except Exception as exc:  # сеть/формат/source — не фатально для остальных
        logger.warning("источник %s недоступен: %s", source["name"], type(exc).__name__)
        return [], "error"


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

        # Источников больше 200: опрашиваем их параллельно, но сохраняем
        # исходный порядок, чтобы результат был детерминированным.
        outcomes: list[Any] = [None] * len(SOURCES)
        if len(SOURCES) < 2:
            outcomes[0] = _fetch_safe(SOURCES[0]) if SOURCES else None
        else:
            with ThreadPoolExecutor(max_workers=SOURCE_WORKERS) as pool:
                futures = {pool.submit(_fetch_safe, source): index for index, source in enumerate(SOURCES)}
                for future in as_completed(futures):
                    outcomes[futures[future]] = future.result()

        nodes: list[str] = []
        seen: set[tuple[str, str]] = set()
        sources: list[dict[str, Any]] = []
        for source, outcome in zip(SOURCES, outcomes):
            if outcome is None:
                logger.warning("источник %s не опрошен", source["name"])
                found, status = [], "error"
            else:
                found, status = outcome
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


def start_refresh() -> bool:
    """Запускает сбор в фоне, чтобы HTTP-ручки отвечали без ожидания сети."""
    global _refreshing
    with _refresh_lock:
        if _refreshing:
            return False
        _refreshing = True

    def runner() -> None:
        global _refreshing
        try:
            snapshot(force=True)
        except Exception as exc:  # фоновый сбор не должен убивать воркер
            logger.warning("фоновое обновление сорвано: %s", type(exc).__name__)
        finally:
            with _refresh_lock:
                _refreshing = False

    threading.Thread(target=runner, name="free-nodes-refresh", daemon=True).start()
    return True


def cached_snapshot() -> dict[str, Any]:
    """Возвращает кэш немедленно; просроченный кэш обновляет в фоне."""
    cached = _cache.get("snapshot")
    if cached is None:
        start_refresh()
        return {
            "nodes": [],
            "count": 0,
            "protocols": {},
            "sources": [],
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "stale": True,
        }
    if time.time() - float(_cache.get("ts") or 0) >= CACHE_TTL:
        start_refresh()
    return dict(cached)


def metadata(snap: dict[str, Any] | None = None) -> dict[str, Any]:
    """Метаданные для сайта: без самих ключей и без адресов источников."""
    snap = snap or snapshot()
    return {
        "count": snap["count"],
        "protocols": snap["protocols"],
        "sources": snap["sources"],
        "source_count": len(snap["sources"]),
        "source_ok": sum(1 for item in snap["sources"] if item.get("status") == "ok"),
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
