# -*- coding: utf-8 -*-
"""Внутренний резервный пул узлов для платных подписок.

Модуль собирает дополнительные share-ссылки из заранее заданного списка
источников, убирает дубликаты и добавляет их в обычные фиды клиентов.
Отдельных публичных адресов и пользовательских текстов модуль не открывает.

Адреса источников жёстко заданы и используют https: клиент не может передать
свой адрес, поэтому SSRF через этот модуль невозможен.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import re
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit
from urllib.request import urlopen

import requests

# Канонический фильтр живёт в shared/. В деплойном ZIP он может отсутствовать,
# поэтому импорт мягкий: при наличии используется он, иначе старая локальная
# проверка (см. _is_importable_link).
for _root in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if (_root / "shared" / "node_filter.py").is_file() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
try:
    from shared.node_filter import is_supported_link as _shared_is_supported_link
except ImportError:  # pragma: no cover - зависит от состава деплойного архива
    _shared_is_supported_link = None  # type: ignore[assignment]

logger = logging.getLogger("reserve-nodes")

HTTP_USER_AGENT = "taskovpn-node-pool/1.0"
REQUEST_TIMEOUT = max(1, min(20, int(os.getenv("RESERVE_NODES_TIMEOUT", "10"))))
# Бесплатные узлы живут минуты: двухминутный цикл вместо 15 минут снижает
# количество мёртвых ссылок в подписке.
CACHE_TTL = max(60, int(os.getenv("RESERVE_NODES_TTL", "120")))
SNAPSHOT_MAX_AGE = max(CACHE_TTL, int(os.getenv("RESERVE_SNAPSHOT_MAX_AGE", str(CACHE_TTL * 2))))
HEALTH_CHECK = os.getenv("RESERVE_NODES_HEALTH_CHECK", "true").strip().lower() in {"1", "true", "yes"}
HEALTH_TTL = max(30, int(os.getenv("RESERVE_NODES_HEALTH_TTL", "120")))
MAX_SOURCE_BYTES = 16 * 1024 * 1024
# Крупные списки отдают десятки тысяч строк; ограничиваем один источник,
# чтобы суммарная подписка оставалась импортируемой на телефоне.
MAX_PER_SOURCE = max(50, int(os.getenv("RESERVE_NODES_PER_SOURCE", "200")))
SOURCE_WORKERS = max(2, min(24, int(os.getenv("RESERVE_NODES_WORKERS", "16"))))
# Сколько дополнительных ссылок добавлять в одну выдачу. Ноль отключает пул.
FEED_LIMIT = max(0, int(os.getenv("RESERVE_NODES_FEED_LIMIT", "400")))

# Быстрый путь: если задан готовый снимок из CI, воркер скачивает только его.
# Ни sources, ни TCP-health-check в этом режиме не запускаются.
REMOTE_SNAPSHOT_URL = os.getenv(
    "FREE_SNAPSHOT_URL",
    "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/generated/free_snapshot.json",
).strip()
try:
    REMOTE_SNAPSHOT_TIMEOUT = max(
        1.0, min(5.0, float(os.getenv("FREE_SNAPSHOT_TIMEOUT", "2.5")))
    )
except ValueError:
    REMOTE_SNAPSHOT_TIMEOUT = 2.5
REMOTE_SNAPSHOT_TTL = max(30, int(os.getenv("FREE_SNAPSHOT_TTL", "120")))
MAX_REMOTE_BYTES = 4 * 1024 * 1024

SOURCE_FILE = Path(__file__).with_name("free_sources.txt")
# Резерв на случай, если файл со списком источников не попал в сборку.
DEFAULT_SOURCES: tuple[dict[str, str], ...] = (
    {"name": "NodesRadar", "url": "https://radarhub.top/v2ray.txt"},
    {
        "name": "Резерв 1",
        "url": "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/static/sub_en",
    },
    {
        "name": "Резерв 2",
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


# Только фиксированные проверенные источники: клиент не может передать свой URL.
SOURCES: tuple[dict[str, str], ...] = _load_sources()

_SUPPORTED = "vless|vmess|trojan|ss|ssr|hysteria2|hy2|tuic"
_LINK_RE = re.compile(
    r"\b((?:" + _SUPPORTED + r")://[^\s<>\"'`\)\]]+)",
    re.IGNORECASE,
)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

# Xray отклоняет весь конфиг, если у ss указан неизвестный метод шифрования.
# В публичных списках встречаются мусорные "методы" вроде Join_Bedin — их
# нужно отсекать на этапе импорта подписки, а не во время старта ядра.
_SS_METHODS = {
    "aes-256-gcm", "aes-128-gcm", "chacha20-poly1305", "chacha20-ietf-poly1305",
    "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm", "2022-blake3-chacha20-poly1305",
    "aes-256-cfb", "aes-192-cfb", "aes-128-cfb", "aes-256-ctr", "aes-192-ctr", "aes-128-ctr",
    "camellia-256-cfb", "camellia-192-cfb", "camellia-128-cfb",
    "rc4-md5", "salsa20", "chacha20", "bf-cfb", "des-cfb", "none",
}


def _b64_text(value: str) -> str | None:
    """Аккуратно декодирует base64 из userinfo/netloc; None при мусоре."""
    if not value:
        return None
    try:
        padded = value + "=" * (-len(value) % 4)
        return base64.b64decode(padded, validate=True).decode("utf-8", "ignore")
    except (binascii.Error, ValueError):
        return None


def _valid_ss_method(method: str) -> bool:
    return method.strip().lower() in _SS_METHODS


def _has_ss_credentials(split: Any) -> bool:
    """Xray отказывает в запуске всего ядра, если у ss нет пароля/метода."""
    user = split.username or ""
    if user:
        decoded = _b64_text(user)
        if decoded and ":" in decoded:
            method, password = decoded.split(":", 1)
            if _valid_ss_method(method) and password:
                return True
        plain = unquote(user)
        if ":" in plain:
            method, password = plain.split(":", 1)
            if _valid_ss_method(method) and password:
                return True
        query = dict(parse_qsl(split.query, keep_blank_values=True))
        return bool(query.get("password")) and _valid_ss_method(
            query.get("method") or query.get("cipher") or ""
        )
    # Legacy: ss://base64(method:password@host:port)#name
    decoded = _b64_text(split.netloc) or ""
    if decoded.count("@") != 1 or decoded.count(":") < 2:
        return False
    method, _, rest = decoded.partition(":")
    return _valid_ss_method(method) and bool(rest)


def _is_importable_link(link: str) -> bool:
    """Отсекает ссылки, которые ядро Xray не сможет превратить в outbound.

    Основной путь — канонический фильтр; legacy-режим сохраняет старые подписки
    без явного security и обычный VMess. SSR и слабые SS-шифры не проходят.
    """
    if _shared_is_supported_link is not None:
        try:
            return bool(_shared_is_supported_link(link, legacy=True))
        except Exception:
            return False
    try:
        split = urlsplit(link)
    except ValueError:
        return False
    scheme = (split.scheme or "").lower()
    if scheme == "ss":
        return _has_ss_credentials(split)
    if scheme in ("trojan", "vless", "hysteria2", "hy2", "tuic"):
        if unquote(split.username or ""):
            return True
        query = dict(parse_qsl(split.query, keep_blank_values=True))
        return bool(query.get("password") or query.get("auth") or query.get("auth-str"))
    if scheme == "vmess":
        try:
            payload = json.loads(_b64_text(unquote(split.username or "")) or "")
        except (TypeError, ValueError):
            return False
        return bool(isinstance(payload, dict) and payload.get("id") and payload.get("add"))
    if scheme == "ssr":
        decoded = _b64_text(split.netloc) or ""
        parts = decoded.split(":")
        return len(parts) >= 6 and bool(parts[-1])
    return False

_lock = threading.Lock()
_cache: dict[str, Any] = {"ts": 0.0, "snapshot": None, "remote": False}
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


def _snapshot_age_seconds(data: dict[str, Any]) -> float:
    """Возраст снимка по его собственному updated_at, а не по времени старта."""
    raw = str(data.get("updated_at") or "")
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return max(0.0, time.time() - stamp.timestamp())
    except (ValueError, TypeError):
        return float("inf")


def _download_remote_snapshot() -> dict[str, Any] | None:
    """Скачивает один компактный JSON, подготовленный GitHub Actions.

    URL берётся только из окружения сервера; пользовательский запрос не может
    на него повлиять. При любой ошибке возвращается None, чтобы вызывающая
    сторона перешла к обычному локальному сбору.
    """
    if not REMOTE_SNAPSHOT_URL:
        return None
    try:
        response = urlopen(REMOTE_SNAPSHOT_URL, timeout=REMOTE_SNAPSHOT_TIMEOUT)
        try:
            raw = response.read(MAX_REMOTE_BYTES + 1)
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("удалённый снимок узлов недоступен: %s", type(exc).__name__)
        return None

    if isinstance(raw, bytes):
        if len(raw) > MAX_REMOTE_BYTES:
            logger.warning("удалённый снимок слишком большой")
            return None
        text = raw.decode("utf-8", "ignore")
    elif isinstance(raw, str):
        text = raw
    else:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        logger.warning("удалённый снимок не является JSON")
        return None
    if not isinstance(data, dict):
        return None

    raw_links = data.get("links")
    if raw_links is None:
        raw_links = data.get("nodes")
    if not isinstance(raw_links, list):
        return None

    links: list[str] = []
    seen: set[str] = set()
    for link in raw_links:
        if not isinstance(link, str):
            continue
        clean = _CONTROL_RE.sub("", link).strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        links.append(clean)
    if not links:
        return None

    protocols: dict[str, int] = {}
    for link in links:
        try:
            scheme = (urlsplit(link).scheme or "").lower()
        except ValueError:
            continue
        protocols[scheme] = protocols.get(scheme, 0) + 1

    return {
        "nodes": links,
        "count": len(links),
        "protocols": dict(sorted(protocols.items())),
        "sources": [{"name": "remote", "status": "ok", "count": len(links)}],
        "updated_at": str(data.get("updated_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")),
        "stale": False,
        "remote": True,
    }


_prebuilt = _load_prebuilt_snapshot()
if _prebuilt is not None:
    _cache = {
        "ts": time.time() - _snapshot_age_seconds(_prebuilt),
        "snapshot": _prebuilt,
        "remote": False,
    }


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
        if not _is_importable_link(link):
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
        raise ValueError("резервный список слишком большой")
    return parse_links(response.text)[:MAX_PER_SOURCE], "ok"


def _fetch_safe(source: dict[str, str]) -> tuple[list[str], str]:
    try:
        return _fetch_source(source)
    except Exception as exc:  # сеть/формат/source — не фатально для остальных
        logger.warning("резервный список %s недоступен: %s", source["name"], type(exc).__name__)
        return [], "error"


def _local_snapshot(force: bool = False) -> dict[str, Any]:
    """Собирает (или возвращает из кэша) снимок из локального allowlist'а."""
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
                logger.warning("резервный список %s не опрошен", source["name"])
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
        _cache["remote"] = False
        return dict(result)


def snapshot(force: bool = False) -> dict[str, Any]:
    """Публичный API: готовый снимок из CI, при ошибке — локальный сбор."""
    if REMOTE_SNAPSHOT_URL:
        cached = _cache.get("snapshot")
        if (
            cached is not None
            and _cache.get("remote")
            and not force
            and time.time() - float(_cache.get("ts") or 0) < REMOTE_SNAPSHOT_TTL
        ):
            return dict(cached)
        remote = _download_remote_snapshot()
        if remote is not None:
            _cache["ts"] = time.time()
            _cache["snapshot"] = remote
            _cache["remote"] = True
            return dict(remote)
        _cache["remote"] = False
    return _local_snapshot(force=force)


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

    threading.Thread(target=runner, name="reserve-nodes-refresh", daemon=True).start()
    return True


def _local_cached_snapshot() -> dict[str, Any]:
    """Старый путь: кэш немедленно, просроченный обновляется в фоне."""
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
        stale = dict(cached)
        stale["stale"] = True
        return stale
    return dict(cached)


def cached_snapshot() -> dict[str, Any]:
    """Публичный API: быстрый снимок из CI, при ошибке — локальный кэш."""
    if REMOTE_SNAPSHOT_URL:
        cached = _cache.get("snapshot")
        if (
            cached is not None
            and _cache.get("remote")
            and time.time() - float(_cache.get("ts") or 0) < REMOTE_SNAPSHOT_TTL
        ):
            return dict(cached)
        remote = _download_remote_snapshot()
        if remote is not None:
            _cache["ts"] = time.time()
            _cache["snapshot"] = remote
            _cache["remote"] = True
            return dict(remote)
        _cache["remote"] = False
    return _local_cached_snapshot()


_health_cache: dict[str, tuple[float, bool]] = {}
_health_lock = threading.Lock()


def _tcp_alive(link: str) -> bool:
    """Короткий TCP-check с кэшем; DNS/порт недоступны → узел мёртв."""
    try:
        split = urlsplit(link)
        host = (split.hostname or "").lower()
        port = split.port or (443 if split.scheme.lower() != "http" else 80)
    except ValueError:
        return False
    if not host:
        return False
    key = f"{host}:{port}"
    now = time.time()
    with _health_lock:
        hit = _health_cache.get(key)
        if hit and now - hit[0] < HEALTH_TTL:
            return hit[1]
    try:
        with socket.create_connection((host, port), timeout=1.2):
            alive = True
    except OSError:
        alive = False
    with _health_lock:
        _health_cache[key] = (time.time(), alive)
    return alive


def _has_usable_host(link: str) -> bool:
    """Отсекает ссылки с невалидным хостом: преттификатор делает DNS-запрос."""
    try:
        host = (urlsplit(link).hostname or "").lower()
    except ValueError:
        return False
    if not host or len(host) > 253:
        return False
    return all(0 < len(label) <= 63 for label in host.split("."))


def feed_links(limit: int | None = None) -> list[str]:
    """Ссылки для внутреннего добавления в платные TXT-фиды."""
    amount = FEED_LIMIT if limit is None else max(0, limit)
    if not amount:
        return []
    candidates: list[str] = []
    for link in cached_snapshot().get("nodes") or []:
        if not _has_usable_host(link) or not _is_importable_link(link):
            continue
        candidates.append(link)
        # Проверяем только то, что реально может попасть в выдачу.
        if len(candidates) >= max(amount * 3, 20):
            break
    if HEALTH_CHECK and not _cache.get("remote") and candidates:
        with ThreadPoolExecutor(max_workers=min(32, SOURCE_WORKERS * 2)) as pool:
            alive = list(pool.map(_tcp_alive, candidates))
        checked = [link for link, ok in zip(candidates, alive) if ok]
        if checked:
            candidates = checked
        else:
            # Полная недоступность проверяющего — не повод отдать пустую подписку.
            logger.warning("health-check не нашёл ни одного живого узла, выдаём кэш")
    return candidates[:amount]


def ios_links(limit: int | None = None) -> list[str]:
    """Ссылки, совместимые с TCP+Reality+Vision на iOS."""
    amount = FEED_LIMIT if limit is None else max(0, limit)
    if not amount:
        return []
    result: list[str] = []
    for link in feed_links(amount):
        parsed = urlsplit(link)
        if parsed.scheme.lower() != "vless":
            continue
        pairs = dict(parse_qsl(parsed.query, keep_blank_values=True))
        network = (pairs.get("type") or pairs.get("network") or "tcp").strip().lower()
        if network == "raw":
            network = "tcp"
        if network != "tcp":
            continue
        if pairs.get("security", "").strip().lower() != "reality":
            continue
        if pairs.get("flow", "").strip().lower() != "xtls-rprx-vision":
            continue
        result.append(link)
        if len(result) >= amount:
            break
    return result
