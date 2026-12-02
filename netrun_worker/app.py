# -*- coding: utf-8 -*-
"""
Netrun worker: выдаёт подписку только клиентам с действительным токеном.

Маршруты:
    GET /sub/auto.json?token=<token>          — Xray JSON для Happ/INCY
    GET /sub/whitelist.json?token=<token>     — Xray JSON с RU relay-цепочкой
    GET /sub/auto.txt?token=<token>           — share-ссылки для INCY
    GET /sub/auto_happ.txt?token=<token>      — share-ссылки для Happ
    GET /sub/whitelist.txt?token=<token>      — whitelist-ссылки для INCY
    GET /sub/whitelist_happ.txt?token=<token> — whitelist-ссылки для Happ
    GET /sub/incy.txt?token=<license>         — iOS INCY: один Auto-сервер
    GET /sub/happ_auto.txt?token=<license>    — iOS Happ: один Auto-сервер
    GET /sub/mobile.txt?token=<license>       — один Auto для мобильного интернета
    GET /sub/webrtc.txt?token=<token>         — ручная инструкция WebRTC
    GET /api/plans                            — тарифы в рублях и Stars
    GET /api/version                          — версия APK для обновления по воздуху
    GET /api/license?token=<license>           — проверка лицензии
    POST /api/activate                        — активация по ссылке/коду
    POST /api/trial                           — пробный период на устройство
    GET /activate/<license>                   — короткая ссылка активации

Авторизация: подписанная лицензия `?token=SVS1…` (или персональный `token` из
clients.json). Срок действия и тариф зашиты в токен; в приложении нет аккаунтов,
e-mail и Firebase. `?user=` — выключенный по умолчанию миграционный путь
(`ALLOW_USER_AUTH=1`), в проде не используется.

Файлы данных:
    clients.json              — база клиентов (файл или CLIENTS_JSON)
    auto.json                 — собранная JSON-подписка
    whitelist.json            — подписка с цепочкой RU relay
    auto_all.txt              — share-ссылки INCY
    auto_all_happ.txt         — share-ссылки Happ
    whitelist_all.txt         — whitelist-ссылки INCY
    whitelist_all_happ.txt    — whitelist-ссылки Happ

Сервис не является VPN/прокси-сервером: он только отдаёт подписку.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import hmac
import html
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit, urlunsplit

import sys

for _root in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if (_root / "shared" / "constants.py").is_file() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
from shared.constants import FRAGMENT_KEYS, INCY_FRAGMENT_PARAMS, VISION_FLOW
from shared.site_auth import verify_site_auth

import requests
from flask import Flask, Response, g, jsonify, redirect, request, send_file, send_from_directory

try:  # запуск как пакет: python -m netrun_worker.app
    from .geoip import country_code
    from .operator_asn import resolve_operator
    from .licensing import (
        LicenseError,
        PLAN_TRIAL,
        issue_license,
        lookalike,
        verify_license,
    )
    from . import free_nodes
    from .ru_bypass import harden_vless_link, harden_feed, harden_operator_feed, pick_mobile_auto
    from .operator_whitelist import (
        normalize_plmn,
        operator_for_plmn,
        operator_feed,
        pick_operator_links,
    )
    from .speed_limit import apply_speed_limit_to_bytes, policy_headers
    from .naming import country_name, flag_code, flag_emoji, prettify_subscription
    from .plans import plan_by_id, plans_payload, trial_days
    from .trials import TrialLedger
    from .revocations import ledger_from_env
    from .hwid_ledger import (
        daily_client_ledger_from_env,
        ledger_from_env as hwid_ledger_from_env,
    )
except ImportError:  # запуск как скрипт: python netrun_worker/app.py
    from geoip import country_code  # type: ignore[no-redef]
    from operator_asn import resolve_operator  # type: ignore[no-redef]
    from licensing import (  # type: ignore[no-redef]
        LicenseError,
        PLAN_TRIAL,
        issue_license,
        lookalike,
        verify_license,
    )
    import free_nodes  # type: ignore[no-redef]
    from ru_bypass import harden_vless_link, harden_feed, harden_operator_feed, pick_mobile_auto  # type: ignore[no-redef]
    from operator_whitelist import (  # type: ignore[no-redef]
        normalize_plmn,
        operator_for_plmn,
        operator_feed,
        pick_operator_links,
    )
    from speed_limit import apply_speed_limit_to_bytes, policy_headers  # type: ignore[no-redef]
    from naming import country_name, flag_code, flag_emoji, prettify_subscription  # type: ignore[no-redef]
    from plans import plan_by_id, plans_payload, trial_days  # type: ignore[no-redef]
    from trials import TrialLedger  # type: ignore[no-redef]
    from revocations import ledger_from_env  # type: ignore[no-redef]
    from hwid_ledger import (  # type: ignore[no-redef]
        daily_client_ledger_from_env,
        ledger_from_env as hwid_ledger_from_env,
    )

# ---------------------------------------------------------------------------
# Настройки
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent


def runtime_data_dir() -> Path:
    """Единый каталог состояния воркера и бота (попадает в автобэкап)."""
    configured = os.getenv("DATA_DIR", "").strip()
    return Path(configured).resolve() if configured else BASE_DIR / "data"


DATA_DIR_PATH = runtime_data_dir()

# Сайт и APK лежат рядом с воркером в архиве Netrun; локально — в корне репо.
SITE_DIR = Path(os.getenv("SITE_DIR", "")).resolve() if os.getenv("SITE_DIR", "").strip() else (
    BASE_DIR / "site" if (BASE_DIR / "site").is_dir() else BASE_DIR.parent / "site"
)
APK_SITE_FILE = Path(os.getenv("APK_FILE", str(BASE_DIR / "assets" / "TaskoVPN.apk")))
if not APK_SITE_FILE.is_absolute():
    APK_SITE_FILE = (BASE_DIR.parent / APK_SITE_FILE).resolve()

PORT = int(os.getenv("PORT", "8080"))
CACHE_TTL = max(0, int(os.getenv("CACHE_TTL", "60")))
REQUEST_TIMEOUT = max(1, int(os.getenv("REQUEST_TIMEOUT", "8")))
MAX_CONFIG_BYTES = max(1024, int(os.getenv("MAX_CONFIG_BYTES", str(10 * 1024 * 1024))))

CLIENTS_FILE = Path(os.getenv("CLIENTS_FILE", str(BASE_DIR / "clients.json")))

CLIENTS_JSON = os.getenv("CLIENTS_JSON", "").strip()
GITHUB_REPO = os.getenv("GITHUB_REPO", "").strip()
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main").strip() or "main"
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

CONFIG_PATH = os.getenv("CONFIG_PATH", "web/subscriptions/auto.json").strip() or "web/subscriptions/auto.json"
_default_subscriptions_dir = str(Path(CONFIG_PATH).parent).replace("\\", "/")
SUBSCRIPTIONS_DIR = os.getenv("SUBSCRIPTIONS_DIR", "").strip() or _default_subscriptions_dir
if SUBSCRIPTIONS_DIR in ("", "."):
    SUBSCRIPTIONS_DIR = "web/subscriptions"
SUBSCRIPTIONS_DIR = SUBSCRIPTIONS_DIR.strip("/")

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USER_MAX_LENGTH = 254
# Аккаунт не имеет срока действия: доступом управляет Firebase. Дата нужна
# только для заголовка subscription-userinfo, поэтому берём далёкое будущее.
ACCOUNT_EXPIRES_AT = "2099-12-31"
HTTP_USER_AGENT = "vpn-constructor-netrun-worker/2.0"

# Заголовки подписки. Значения можно переопределить в кабинете Netrun.
PROFILE_TITLE_DEFAULT = "TASKO VPN"
PROFILE_TITLE_MAX_LENGTH = 25
PROFILE_UPDATE_INTERVAL_DEFAULT = 1
SUBSCRIPTION_TOTAL_DEFAULT = 107374182400  # 100 GiB
SUB_EXPIRE_DAYS_DEFAULT = 3
SUB_EXPIRE_MESSAGE_DEFAULT = "Подписка истекает {date}. Продлите вовремя."


@dataclass(frozen=True)
class Asset:
    """Один файл подписки: локальный fallback + путь в GitHub."""

    name: str
    kind: str  # "json" | "text"
    local_path: Path
    remote_path: str
    direct_url: str = ""


def _env_or(key: str, default: str) -> str:
    value = os.getenv(key, "").strip()
    return value or default


def _remote_path(env_key: str, default_name: str) -> str:
    value = os.getenv(env_key, "").strip()
    if value:
        return value.strip("/")
    return f"{SUBSCRIPTIONS_DIR}/{default_name}"


def _local_path(env_key: str, default_name: str) -> Path:
    configured = os.getenv(env_key, "").strip()
    if configured:
        return Path(configured)
    # Локально удобнее читать web/subscriptions, а в ZIP-архиве Netrun
    # остаётся резервная копия рядом с app.py.
    repo_copy = BASE_DIR.parent / "web" / "subscriptions" / default_name
    if repo_copy.exists():
        return repo_copy
    return BASE_DIR / default_name


ASSETS: dict[str, Asset] = {
    "auto.json": Asset(
        name="auto.json",
        kind="json",
        local_path=_local_path("AUTO_FILE", "auto.json"),
        remote_path=_remote_path("CONFIG_PATH", "auto.json"),
        direct_url=_env_or("CONFIG_URL", ""),
    ),
    "whitelist.json": Asset(
        name="whitelist.json",
        kind="json",
        local_path=_local_path("WHITELIST_FILE", "whitelist.json"),
        remote_path=_remote_path("WHITELIST_JSON_PATH", "whitelist.json"),
        direct_url=_env_or("WHITELIST_JSON_URL", ""),
    ),
    "auto_all.txt": Asset(
        name="auto_all.txt",
        kind="text",
        local_path=_local_path("AUTO_TXT_FILE", "auto_all.txt"),
        remote_path=_remote_path("AUTO_TXT_PATH", "auto_all.txt"),
        direct_url=_env_or("AUTO_TXT_URL", ""),
    ),
    "auto_all_happ.txt": Asset(
        name="auto_all_happ.txt",
        kind="text",
        local_path=_local_path("AUTO_HAPP_TXT_FILE", "auto_all_happ.txt"),
        remote_path=_remote_path("AUTO_HAPP_TXT_PATH", "auto_all_happ.txt"),
        direct_url=_env_or("AUTO_HAPP_TXT_URL", ""),
    ),
    "whitelist_all.txt": Asset(
        name="whitelist_all.txt",
        kind="text",
        local_path=_local_path("WHITELIST_TXT_FILE", "whitelist_all.txt"),
        remote_path=_remote_path("WHITELIST_TXT_PATH", "whitelist_all.txt"),
        direct_url=_env_or("WHITELIST_TXT_URL", ""),
    ),
    "whitelist_all_happ.txt": Asset(
        name="whitelist_all_happ.txt",
        kind="text",
        local_path=_local_path("WHITELIST_HAPP_TXT_FILE", "whitelist_all_happ.txt"),
        remote_path=_remote_path("WHITELIST_HAPP_TXT_PATH", "whitelist_all_happ.txt"),
        direct_url=_env_or("WHITELIST_HAPP_TXT_URL", ""),
    ),
    # Односерверные фиды для iOS: агрегатор кладёт туда сервер с минимальной
    # задержкой TCP, клиент видит только одну кнопку «Auto».
    "auto_ios.txt": Asset(
        name="auto_ios.txt",
        kind="text",
        local_path=_local_path("AUTO_IOS_TXT_FILE", "auto_ios.txt"),
        remote_path=_remote_path("AUTO_IOS_TXT_PATH", "auto_ios.txt"),
        direct_url=_env_or("AUTO_IOS_TXT_URL", ""),
    ),
    "auto_ios_happ.txt": Asset(
        name="auto_ios_happ.txt",
        kind="text",
        local_path=_local_path("AUTO_IOS_HAPP_TXT_FILE", "auto_ios_happ.txt"),
        remote_path=_remote_path("AUTO_IOS_HAPP_TXT_PATH", "auto_ios_happ.txt"),
        direct_url=_env_or("AUTO_IOS_HAPP_TXT_URL", ""),
    ),
    # Все iOS-совместимые серверы в порядке убывания качества (от агрегатора).
    # Из него строятся кнопка Auto и список стран в /sub/incy.txt.
    "auto_ios_all.txt": Asset(
        name="auto_ios_all.txt",
        kind="text",
        local_path=_local_path("AUTO_IOS_ALL_TXT_FILE", "auto_ios_all.txt"),
        remote_path=_remote_path("AUTO_IOS_ALL_TXT_PATH", "auto_ios_all.txt"),
        direct_url=_env_or("AUTO_IOS_ALL_TXT_URL", ""),
    ),
}

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("netrun-worker")

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

# Бот продаж живёт в том же процессе: отдельный проект на Free-тарифе Netrun
# создать нельзя. Импорт необязателен — воркер остаётся рабочим без billing_bot.
try:  # запуск как пакет
    from . import telegram_bot
except ImportError:  # запуск как скрипт
    try:
        import telegram_bot  # type: ignore[no-redef]
    except ImportError:
        telegram_bot = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Загрузка clients.json
# ---------------------------------------------------------------------------

_clients_lock = threading.Lock()
_clients_cache: dict[str, Any] = {
    "key": None,
    "clients": [],
}
_env_clients_cache: list[dict[str, Any]] | None = None


def _extract_clients(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        raw_clients = raw.get("clients", [])
    elif isinstance(raw, list):
        raw_clients = raw
    else:
        raise ValueError("clients.json: ожидался объект или массив")

    if not isinstance(raw_clients, list):
        raise ValueError("clients.json: поле 'clients' должно быть массивом")

    result: list[dict[str, Any]] = []
    for item in raw_clients:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        token = str(item.get("token", "")).strip()
        expires_at = str(item.get("expires_at", "")).strip()
        if not token or not expires_at:
            continue
        result.append(
            {
                "name": name,
                "token": token,
                "expires_at": expires_at,
            }
        )
    return result


def _parse_env_clients() -> list[dict[str, Any]]:
    """CLIENTS_JSON может содержать JSON или base64(JSON)."""
    global _env_clients_cache
    if _env_clients_cache is not None:
        return _env_clients_cache

    if not CLIENTS_JSON:
        _env_clients_cache = []
        return _env_clients_cache

    raw_text = CLIENTS_JSON
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError:
        try:
            decoded = base64.b64decode(raw_text, validate=True).decode("utf-8")
            raw = json.loads(decoded)
        except Exception as exc:
            logger.error("CLIENTS_JSON не является JSON или base64(JSON): %s", exc)
            _env_clients_cache = []
            return _env_clients_cache

    try:
        _env_clients_cache = _extract_clients(raw)
        logger.info("Загружено %d клиентов из CLIENTS_JSON", len(_env_clients_cache))
    except ValueError as exc:
        logger.error("%s", exc)
        _env_clients_cache = []
    return _env_clients_cache


def load_clients(force: bool = False) -> list[dict[str, Any]]:
    """Читает клиентов из CLIENTS_JSON или локального clients.json."""
    if CLIENTS_JSON:
        return _parse_env_clients()

    try:
        stat = CLIENTS_FILE.stat()
        cache_key = (str(CLIENTS_FILE), stat.st_mtime_ns, stat.st_size)
    except OSError:
        cache_key = None

    with _clients_lock:
        if not force and cache_key is not None and _clients_cache["key"] == cache_key:
            return _clients_cache["clients"]

        if cache_key is None:
            _clients_cache["key"] = None
            _clients_cache["clients"] = []
            logger.warning("Файл клиентов не найден: %s", CLIENTS_FILE)
            return []

        try:
            raw = json.loads(CLIENTS_FILE.read_text(encoding="utf-8"))
            clients = _extract_clients(raw)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.error("Не удалось прочитать %s: %s", CLIENTS_FILE, exc)
            clients = []

        _clients_cache["key"] = cache_key
        _clients_cache["clients"] = clients
        logger.info("Загружено %d клиентов из %s", len(clients), CLIENTS_FILE)
        return clients


def _not_expired(expires_at: str) -> bool:
    try:
        return date.fromisoformat(expires_at) >= date.today()
    except (TypeError, ValueError):
        return False


def authorize_token(token: str) -> dict[str, Any] | None:
    """Возвращает клиента, если токен существует и не истёк. Иначе None."""
    if not token or not TOKEN_RE.fullmatch(token):
        return None

    matched_active: dict[str, Any] | None = None
    # Сравниваем все токены, чтобы не давать подсказок по времени ответа.
    for client in load_clients():
        candidate = client.get("token", "")
        if candidate and secrets.compare_digest(token, candidate):
            if _not_expired(str(client.get("expires_at", ""))):
                matched_active = client

    return matched_active


def is_valid_account(user: str) -> bool:
    """UID Firebase (28 символов) или обычный e-mail."""
    user = (user or "").strip()
    if not user or len(user) > USER_MAX_LENGTH:
        return False
    if EMAIL_RE.fullmatch(user):
        return True
    return bool(TOKEN_RE.fullmatch(user))


def authorize_account(user: str) -> dict[str, Any] | None:
    """
    Авторизация по аккаунту приложения TASKO VPN.

    URL подписки в APK больше не содержит общего токена: после входа клиент
    присылает `?user=<uid>` (или e-mail в локальном режиме). Валидный
    идентификатор получает подписку без срока действия, невалидный — 403.
    """
    user = (user or "").strip()
    if not is_valid_account(user):
        return None
    return {
        "name": "TASKO VPN account",
        "token": user,
        "expires_at": ACCOUNT_EXPIRES_AT,
    }


# ---------------------------------------------------------------------------
# iOS: только TCP + Reality + Vision
# ---------------------------------------------------------------------------

# VISION_FLOW / INCY_FRAGMENT_PARAMS / FRAGMENT_KEYS приходят из
# shared.constants — один источник для воркера, бота и агрегатора.


def _query_pairs(query: str) -> list[str]:
    return [item for item in (query or "").split("&") if item]


def _query_value(pairs: list[str], key: str) -> str:
    key = key.lower()
    for item in pairs:
        name, _, value = item.partition("=")
        if name.lower() == key:
            return unquote(value)
    return ""


def _requested_plmn() -> str:
    """PLMN из query-параметра ``operator`` или ``plmn`` (для авто-White List)."""
    raw = request.args.get("operator") or request.args.get("plmn") or ""
    return normalize_plmn(raw)


def _requested_pin_node() -> str:
    """Ручной выбор узла: ?node=<имя или хост> (также принимаем ?pin=)."""
    return (request.args.get("node") or request.args.get("pin") or "").strip()


def _is_tcp_reality_vision(pairs: list[str]) -> bool:
    """TCP (raw тоже считается), Reality и Vision — всё остальное iOS не берёт."""
    network = (
        _query_value(pairs, "type") or _query_value(pairs, "network") or "tcp"
    ).strip().lower()
    if network == "raw":
        network = "tcp"
    if network != "tcp":
        return False
    if _query_value(pairs, "security").strip().lower() != "reality":
        return False
    return _query_value(pairs, "flow").strip().lower() == VISION_FLOW


def incy_link(link: str) -> str | None:
    """
    Приводит VLESS-ссылку к формату INCY iOS или отбрасывает её.

    XHTTP/WS/gRPC не поддерживаются сетевым расширением iOS в Happ/INCY,
    поэтому в `/sub/incy.txt` попадают только TCP+Reality+Vision. Параметры
    фрагментации всегда перезаписываются каноническими для INCY.
    """
    parsed = urlsplit(link.strip())
    if parsed.scheme.lower() != "vless":
        return None
    pairs = _query_pairs(parsed.query)
    if not _is_tcp_reality_vision(pairs):
        return None

    kept = []
    for item in pairs:
        name, _, value = item.partition("=")
        key = name.strip().lower()
        if key in FRAGMENT_KEYS:
            continue
        if key in ("type", "network") and unquote(value).strip().lower() == "raw":
            kept.append(f"{name}=tcp")
            continue
        kept.append(item)
    kept.extend(f"{key}={value}" for key, value in INCY_FRAGMENT_PARAMS)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, "&".join(kept), parsed.fragment)
    )


def build_auto_subscription(data: bytes, client: str = "incy") -> str:
    """
    Возвращает ровно одну ссылку с именем ``Auto``.

    ``client="incy"`` перезаписывает параметры фрагментации по правилам INCY;
    ``client="happ"`` сохраняет уже готовые Happ-параметры из фида агрегатора.
    """
    for raw in data.decode("utf-8", errors="replace").splitlines():
        link = (raw or "").strip()
        if not link or link.startswith("#"):
            continue
        if client == "incy":
            prepared = incy_link(link)
        else:
            parsed = urlsplit(link)
            if parsed.scheme.lower() != "vless":
                continue
            if not _is_tcp_reality_vision(_query_pairs(parsed.query)):
                continue
            prepared = link
        if not prepared:
            continue
        # Единый uTLS-отпечаток снижает риск блокировки по «дефолтному»
        # ClientHello в сетях с фильтрацией; остальные параметры не трогаем.
        prepared = harden_vless_link(prepared)
        parsed = urlsplit(prepared)
        return urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, parsed.query, "Auto")
        ) + "\n"
    return ""


def _ios_auto_data(client: str) -> tuple[bytes, str, bool]:
    """
    Берём curated-фид с минимальным пингом; если его ещё нет — fallback на
    общий список, где берём первую совместимую ссылку.
    """
    curated = "auto_ios.txt" if client == "incy" else "auto_ios_happ.txt"
    fallback = "auto_all.txt" if client == "incy" else "auto_all_happ.txt"
    try:
        data, source, stale = get_asset(curated)
    except (RuntimeError, KeyError):
        logger.warning("curated %s недоступен, использую %s", curated, fallback)
        data, source, stale = get_asset(fallback)
    extra = free_nodes.ios_links()
    if extra:
        data = ("\n".join(extra) + "\n" + data.decode("utf-8", errors="replace")).encode("utf-8")
    return data, source, stale


# Порядок стран в INCY-фиде: популярные направления сверху, остальные внизу.
INCY_COUNTRY_ORDER = (
    "US", "DE", "NL", "GB", "FR", "JP", "SG", "PL", "CZ", "UA", "RU",
    "HK", "TW", "KR",
)


def _ios_grouped_data() -> tuple[bytes, str, bool]:
    """
    Все iOS-совместимые ссылки в порядке качества: сначала curated-победитель
    агрегатора, затем полный ранжированный фид, в конце резервные узлы.
    """
    try:
        data, source, stale = get_asset("auto_ios_all.txt")
    except (RuntimeError, KeyError):
        logger.warning("auto_ios_all.txt недоступен, использую auto_all.txt")
        data, source, stale = get_asset("auto_all.txt")
    lines: list[str] = []
    try:
        curated, _, _ = get_asset("auto_ios.txt")
        for raw in curated.decode("utf-8", errors="replace").splitlines():
            if incy_link((raw or "").strip()):
                lines.append(raw.strip())
                break
    except (RuntimeError, KeyError):
        pass
    lines.extend(
        raw.strip() for raw in data.decode("utf-8", errors="replace").splitlines()
        if (raw or "").strip() and not raw.strip().startswith("#")
    )
    lines.extend(free_nodes.ios_links())
    return "\n".join(lines).encode("utf-8"), source, stale


def _incy_country_code(link: str) -> str:
    parsed = urlsplit(link)
    # GeoIP — основной способ: реальное расположение сервера по IP/домену.
    code = (country_code(parsed.hostname or "") or "").upper()
    if code:
        return code if len(code) == 2 and code.isalpha() else ""
    # Фрагмент — только резерв, если GeoIP не справился.
    code = (flag_code(unquote(parsed.fragment)) or "").upper()
    return code if len(code) == 2 and code.isalpha() else ""


def _rename_subscription(link: str, name: str) -> str:
    parsed = urlsplit(link)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, name))


def _valid_emergency_vless(link: str) -> str:
    """Проверяет валидную vless:// ссылку аварийного CF Worker."""
    link = (link or "").strip()
    if not link:
        return ""
    try:
        parsed = urlsplit(link)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "vless" or not parsed.hostname or not link.startswith("vless://"):
        return ""
    return link


def _parse_emergency_vless_links(raw: str | None = None) -> list[str]:
    """Список аварийных VLESS-ссылок из CF_VLESS_EMERGENCY_LINKS/LINK."""
    source = CF_VLESS_EMERGENCY_LINKS if raw is None else str(raw or "")
    parts = [p.strip() for p in re.split(r"[,\s;]+", source) if p.strip()]
    if not parts and raw is None:
        single = _valid_emergency_vless(CF_VLESS_EMERGENCY_LINK)
        return [single] if single else []
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        link = _valid_emergency_vless(part)
        if not link:
            continue
        key = link.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        out.append(link)
    if raw is None:
        single = _valid_emergency_vless(CF_VLESS_EMERGENCY_LINK)
        if single:
            key = single.split("#", 1)[0]
            if key not in seen:
                out.append(single)
    return out


def _pick_emergency_vless(token: str = "", raw: str | None = None) -> str:
    """Детерминированный выбор аварийного VLESS по sha256(token) % len."""
    links = _parse_emergency_vless_links(raw)
    if not links:
        return ""
    if len(links) == 1:
        return links[0]
    key = (token or "").strip().encode("utf-8", errors="ignore")
    if not key:
        return links[0]
    digest = hashlib.sha256(key).hexdigest()
    return links[int(digest, 16) % len(links)]


def _valid_wireguard_link(link: str) -> str:
    """Принимаем только нативный `wireguard://` URI для Xray-core."""
    link = (link or "").strip()
    if not link:
        return ""
    try:
        parsed = urlsplit(link)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "wireguard" or not parsed.hostname or not link.startswith("wireguard://"):
        return ""
    return link


_PROXY_PROTOCOLS = {
    "vless", "vmess", "trojan", "hysteria2", "hy2",
    "shadowsocks", "ss", "wireguard", "tuic", "socks", "http",
}


def _token_order_key(token: str | None, index: int, salt: str) -> bytes:
    """Стабильный ключ сортировки: один токен даёт один и тот же порядок."""
    payload = f"{salt}|{token or ''}|{index}".encode("utf-8")
    return hashlib.sha256(payload).digest()


def _reorder_top(items: list[Any], token: str | None, salt: str, top: int = 30) -> list[Any]:
    """Детерминированно перемешиваем первые ``top`` элементов по токену."""
    head = items[:top]
    tail = items[top:]
    order = sorted(
        range(len(head)),
        key=lambda index: (_token_order_key(token, index, salt), index),
    )
    return [head[index] for index in order] + tail


def _reorder_feed(data: bytes, token: str | None, salt: str = "text") -> bytes:
    """Переставляем ссылки text-фида, сохраняя комментарии сверху."""
    lines = data.decode("utf-8", errors="replace").splitlines()
    comments = [line for line in lines if line.strip().startswith("#")]
    links = [
        line for line in lines
        if line.strip() and not line.strip().startswith("#")
    ]
    result = comments + _reorder_top(links, token, salt)
    return ("\n".join(result) + "\n").encode("utf-8") if result else data


def _find_feed_node(data: bytes, needle: str) -> str | None:
    """Найти ссылку узла по подстроке имени/хоста (для ручного выбора).\n\n    Возвращает исходную строку фида, чтобы её можно было поставить первой\n    или оставить единственной. При отсутствии совпадения — None.\n    """
    needle = (needle or "").strip().lower()
    if not needle:
        return None
    for line in data.decode("utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and needle in stripped.lower():
            return stripped
    return None


def _pin_feed_node(data: bytes, needle: str) -> bytes:
    """Оставить только выбранный вручную узел в текстовом фиде."""
    found = _find_feed_node(data, needle)
    if not found:
        return data
    comments = [
        line for line in data.decode("utf-8", errors="replace").splitlines()
        if line.strip().startswith("#")
    ]
    return ("\n".join(comments + [found]) + "\n").encode("utf-8")


def _is_proxy_outbound(outbound: Any) -> bool:
    if not isinstance(outbound, dict):
        return False
    tag = str(outbound.get("tag") or "").lower()
    if tag.startswith("proxy"):
        return True
    return str(outbound.get("protocol") or "").lower() in _PROXY_PROTOCOLS


def _reorder_json_outbounds(data: bytes, token: str | None) -> bytes:
    """Переставляем только proxy-outbounds, не трогая direct/block/dns."""
    try:
        config = json.loads(data)
    except (TypeError, ValueError):
        return data
    if not isinstance(config, dict):
        return data
    outbounds = config.get("outbounds")
    if not isinstance(outbounds, list):
        return data
    positions = [
        index for index, outbound in enumerate(outbounds)
        if _is_proxy_outbound(outbound)
    ]
    if not positions:
        return data
    proxies = [outbounds[index] for index in positions]
    for index, outbound in zip(positions, _reorder_top(proxies, token, "json")):
        outbounds[index] = outbound
    return json.dumps(config, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _is_server_reachable(host: str, port: int, timeout: float = 4.0) -> bool:
    """
    Проверяет, что сервер реально принимает TCP-соединение.
    Мёртвые и заблокированные узлы отсеиваются — в INCY попадают только рабочие.
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _incy_candidates(data: bytes) -> list[tuple[str, str, int, str]]:
    """Уникальные TCP+Reality+Vision-кандидаты в исходном порядке фида."""
    candidates: list[tuple[str, str, int, str]] = []
    seen: set[tuple[str, int | str, str]] = set()
    for raw in data.decode("utf-8", errors="replace").splitlines():
        link = incy_link((raw or "").strip())
        if not link:
            continue
        prepared = harden_vless_link(link)
        parsed = urlsplit(prepared)
        pairs = _query_pairs(parsed.query)
        identity = (
            _query_value(pairs, "host") or parsed.hostname or "",
            parsed.port or 443,
            _query_value(pairs, "path") or parsed.path or "",
        )
        if identity in seen:
            continue
        seen.add(identity)
        host = _query_value(pairs, "host") or parsed.hostname or ""
        port = parsed.port or 443
        code = _incy_country_code(link)
        candidates.append((prepared, host, port, code))
    return candidates


def _reachable_incy_candidates(
    candidates: list[tuple[str, str, int, str]],
) -> list[tuple[str, str, int, str]]:
    """Доступные кандидаты в порядке входного списка, а не в порядке завершения."""
    with ThreadPoolExecutor(max_workers=20) as executor:
        future_to_index = {
            executor.submit(_is_server_reachable, host, port): index
            for index, (_prepared, host, port, _code) in enumerate(candidates)
        }
        alive: set[int] = set()
        for future in as_completed(future_to_index):
            index = future_to_index[future]
            try:
                if future.result(timeout=6):
                    alive.add(index)
            except Exception:
                continue
    return [
        candidate for index, candidate in enumerate(candidates)
        if index in alive
    ]


def _prepared_preferred_link(preferred_link: str | None) -> str:
    """Приводим операторскую ссылку к тому же каноническому виду, что и кандидаты."""
    if not preferred_link:
        return ""
    link = incy_link(preferred_link.strip())
    return harden_vless_link(link) if link else ""


def build_grouped_incy_subscription(data: bytes, preferred_link: str | None = None) -> str:
    """
    Строит фид INCY: первая строка ``Auto`` (лучший рабочий сервер из всех
    стран), затем по одной лучшей рабочей ссылке на страну.

    Перед включением каждый сервер проверяется на TCP-доступность — нерабочие
    и заблокированные узлы отсеиваются, поэтому в фиде не остаётся «н/а».
    """
    candidates = _incy_candidates(data)
    if not candidates:
        return ""
    reachable = _reachable_incy_candidates(candidates)
    active = reachable or candidates

    best_global = active[0][0]
    preferred = _prepared_preferred_link(preferred_link)
    if preferred:
        candidate_links = {entry[0] for entry in candidates}
        if preferred in candidate_links:
            best_global = preferred
    best_by_country: dict[str, str] = {}
    for prepared, _host, _port, code in active:
        if code and code not in best_by_country:
            best_by_country[code] = prepared

    result = [_rename_subscription(best_global, "Auto")]
    ordered = [code for code in INCY_COUNTRY_ORDER if code in best_by_country]
    ordered.extend(sorted(
        (code for code in best_by_country if code not in INCY_COUNTRY_ORDER),
        key=lambda code: country_name(code) or code,
    ))
    for code in ordered:
        name = f"{flag_emoji(code)} {country_name(code) or code}"
        result.append(_rename_subscription(best_by_country[code], name))
    return "\n".join(result) + "\n"


def build_top5_incy_subscription(
    data: bytes,
    token: str | None = None,
    preferred_link: str | None = None,
    limit: int = 5,
    emergency_link: str | None = None,
) -> str:
    """Ровно топ-5 рабочих узлов с именами ``Auto 1 … Auto 5``.

    Аварийный Cloudflare VLESS добавляется только после обычных узлов и только
    на последнюю позицию. Никогда не ставится на Auto 1: лимит бесплатного
    Workers 100 000 запросов/сутки легко съедает видеопоток.
    """
    candidates = _reorder_top(_incy_candidates(data), token, "incy")
    if not candidates:
        return ""
    active = _reachable_incy_candidates(candidates) or candidates

    preferred = _prepared_preferred_link(preferred_link)
    if preferred:
        for entry in candidates:
            if entry[0] == preferred:
                active = [entry] + [item for item in active if item[0] != preferred]
                break

    # Резервный CF-узел может занять только последнюю позицию. Если обычных
    # кандидатов меньше limit, он не «поднимается» выше: Auto 1 остаётся
    # основным TCP+Reality+Vision узлом.
    regular_limit = max(1, limit)
    emergency = _valid_emergency_vless(emergency_link) if emergency_link else _pick_emergency_vless(token)
    if emergency and regular_limit > 1:
        regular_limit -= 1
    selected = active[:regular_limit]
    profiles = [
        _rename_subscription(entry[0], f"Auto {number}")
        for number, entry in enumerate(selected, start=1)
    ]
    if emergency:
        profiles.append(
            _rename_subscription(emergency, f"Auto {len(profiles) + 1}")
        )
    return "\n".join(profiles) + "\n"


# ---------------------------------------------------------------------------
# Загрузка файлов подписки (JSON и TXT)
# ---------------------------------------------------------------------------

_asset_locks: dict[str, threading.Lock] = {
    name: threading.Lock() for name in ASSETS
}
_asset_caches: dict[str, dict[str, Any]] = {
    name: {"data": None, "timestamp": 0.0, "source": None}
    for name in ASSETS
}


def _github_api_url(remote_path: str) -> str | None:
    if not GITHUB_REPO:
        return None
    path = quote(remote_path, safe="/")
    return f"https://api.github.com/repos/{GITHUB_REPO}/contents/{path}?ref={quote(GITHUB_BRANCH, safe='')}"


def _github_raw_url(remote_path: str) -> str | None:
    if not GITHUB_REPO:
        return None
    return (
        f"https://raw.githubusercontent.com/{GITHUB_REPO}/"
        f"{quote(GITHUB_BRANCH, safe='')}/{quote(remote_path, safe='/')}"
    )


def _jsdelivr_url(remote_path: str) -> str | None:
    if not GITHUB_REPO:
        return None
    return (
        f"https://cdn.jsdelivr.net/gh/{GITHUB_REPO}@"
        f"{quote(GITHUB_BRANCH, safe='')}/{quote(remote_path, safe='/')}"
    )


def _mirror_for_raw_url(url: str) -> str | None:
    """Для raw.githubusercontent.com возвращает зеркало jsDelivr."""
    parsed = urlsplit(url)
    if parsed.netloc != "raw.githubusercontent.com":
        return None
    parts = parsed.path.strip("/").split("/")
    if len(parts) < 4:
        return None
    user, repo, branch = parts[0], parts[1], parts[2]
    file_path = "/".join(parts[3:])
    return f"https://cdn.jsdelivr.net/gh/{user}/{repo}@{branch}/{file_path}"


def _remote_candidates(asset: Asset) -> list[tuple[str, dict[str, str]]]:
    """URL-кандидаты и заголовки. GitHub API идёт первым для приватных репозиториев."""
    candidates: list[tuple[str, dict[str, str]]] = []
    seen: set[str] = set()

    def add(url: str | None, headers: dict[str, str] | None = None) -> None:
        if not url or url in seen:
            return
        seen.add(url)
        candidates.append((url, headers or {}))

    api_url = _github_api_url(asset.remote_path)
    if api_url:
        headers = {
            "Accept": "application/vnd.github.raw",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": HTTP_USER_AGENT,
        }
        if GITHUB_TOKEN:
            headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
        add(api_url, headers)

    if asset.direct_url:
        add(asset.direct_url, {"User-Agent": HTTP_USER_AGENT})
        add(_mirror_for_raw_url(asset.direct_url), {"User-Agent": HTTP_USER_AGENT})

    add(_github_raw_url(asset.remote_path), {"User-Agent": HTTP_USER_AGENT})
    add(_jsdelivr_url(asset.remote_path), {"User-Agent": HTTP_USER_AGENT})

    return candidates


def _validate_payload(asset: Asset, data: bytes) -> None:
    """Проверяет, что JSON — это JSON, а TXT — не HTML и не пустота."""
    if not data:
        raise ValueError("пустой ответ")
    if len(data) > MAX_CONFIG_BYTES:
        raise ValueError(f"ответ больше {MAX_CONFIG_BYTES} байт")

    if asset.kind == "json":
        try:
            json.loads(data)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("ответ не является JSON") from exc
        return

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("TXT не является UTF-8") from exc
    stripped = text.lstrip()
    if not stripped:
        raise ValueError("пустой TXT")
    if stripped.startswith("<"):
        raise ValueError("ответ похож на HTML")


def _download_asset(asset: Asset, url: str, headers: dict[str, str]) -> bytes:
    response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    data = response.content
    _validate_payload(asset, data)
    return data


def _read_local_asset(asset: Asset) -> bytes | None:
    try:
        data = asset.local_path.read_bytes()
    except OSError:
        return None
    try:
        _validate_payload(asset, data)
    except ValueError as exc:
        logger.error("Локальный %s не прошёл проверку: %s", asset.local_path, exc)
        return None
    return data


def get_asset(name: str) -> tuple[bytes, str, bool]:
    """
    Возвращает (data, source, stale) для файла подписки.

    Порядок: свежий кэш -> удалённый источник -> локальный файл -> устаревший кэш.
    """
    asset = ASSETS.get(name)
    if asset is None:
        raise KeyError(f"Неизвестный файл подписки: {name}")

    cache = _asset_caches[name]
    lock = _asset_locks[name]
    now = time.monotonic()

    with lock:
        cached = cache["data"]
        cached_at = float(cache["timestamp"] or 0.0)
        cached_source = cache["source"]
        if cached and CACHE_TTL > 0 and now - cached_at < CACHE_TTL:
            return cached, str(cached_source or "cache"), False

    errors: list[str] = []
    for url, headers in _remote_candidates(asset):
        try:
            data = _download_asset(asset, url, headers)
            with lock:
                cache.update(data=data, timestamp=now, source=url)
            logger.info("%s обновлён из %s (%d байт)", name, url, len(data))
            return data, url, False
        except (requests.RequestException, ValueError) as exc:
            errors.append(f"{url}: {exc}")
            logger.warning("Не удалось получить %s из %s: %s", name, url, exc)

    local = _read_local_asset(asset)
    if local is not None:
        with lock:
            cache.update(data=local, timestamp=now, source=str(asset.local_path))
        logger.info("Используется локальный %s (%d байт)", asset.local_path, len(local))
        return local, str(asset.local_path), False

    with lock:
        stale = cache["data"]
        stale_source = cache["source"]
    if stale:
        logger.warning("Все источники %s недоступны, отдаю устаревший кэш", name)
        return stale, str(stale_source or "stale-cache"), True

    raise RuntimeError("; ".join(errors) or f"нет доступного источника {name}")


# ---------------------------------------------------------------------------
# HTTP-заголовки подписки (Happ + INCY)
# ---------------------------------------------------------------------------


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return raw.lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.getenv(name, "").strip() or default))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Лицензии, триалы и продажи
# ---------------------------------------------------------------------------

#: Секрет подписи лицензий. Общий с ботом продаж; без него платные ручки
#: отвечают 503, а `?user=` остаётся единственным способом получить подписку.
LICENSE_SECRET = os.getenv("LICENSE_SECRET", "").strip()

#: Публичный edge-адрес (Cloudflare Worker). Он проксирует только публичные
#: роуты и закрывает /api/admin/* и /telegram/webhook. Используется в ссылках
#: для клиентов, чтобы трафик и подписки шли через кэш/фильтр, а не напрямую
#: на origin (прямой доступ из РФ часто падает по Read timed out).
DEFAULT_EDGE_BASE_URL = "https://taskovpn-edge.tabasaranbusinessman.workers.dev"
EDGE_BASE_URL = (
    os.getenv("EDGE_BASE_URL", DEFAULT_EDGE_BASE_URL).strip().rstrip("/")
    or DEFAULT_EDGE_BASE_URL
)

#: Адрес сервиса — из него строятся ссылки активации. По умолчанию совпадает
#: с edge; origin нужен только как `origin_base_url` и для внутренних вызовов.
PUBLIC_BASE_URL = (
    os.getenv(
        "PUBLIC_BASE_URL",
        EDGE_BASE_URL,
    )
    .strip()
    .rstrip("/")
)

#: Аварийный VLESS-over-WebSocket узел на отдельном Cloudflare Worker.
#: Worker разворачивается отдельно от taskovpn-edge. Ссылка вписывается сюда
#: только после деплоя; узел добавляется строго последним и используется
#: вручную: бесплатный Workers имеет лимит 100 000 запросов/сутки, поэтому
#: видеопотоки через него недопустимы.
CF_VLESS_EMERGENCY_LINK = os.getenv("CF_VLESS_EMERGENCY_LINK", "").strip()
CF_VLESS_EMERGENCY_LINKS = os.getenv("CF_VLESS_EMERGENCY_LINKS", "").strip()
#: Опциональный WARP fallback для Android в нативном Xray `wireguard://` URI.
#: Никаких AmneziaWG и отдельных .conf; в `/sub/incy.txt` не добавляется.
CF_WARP_WIREGUARD_LINK = os.getenv("CF_WARP_WIREGUARD_LINK", "").strip()

#: Старое `?user=`-поведение. По умолчанию выключено: подписка только по
#: лицензии. Включайте на переходный период, пока не все клиенты обновились.
ALLOW_USER_AUTH = _env_bool("ALLOW_USER_AUTH", False)

#: Ссылки для лендинга и сообщений бота.
GITHUB_RELEASE_APK_URL = os.getenv(
    "GITHUB_RELEASE_APK_URL",
    "https://github.com/murshahsinov-bit/vpn-constructor/releases/latest/download/TaskoVPN.apk",
).strip()
# Default empty: serve local APK if present, else fallback to GitHub Release.
# Set APK_REDIRECT_URL to force redirect (e.g. to CDN/GitHub) and keep Netrun zip small.
APK_REDIRECT_URL = os.getenv("APK_REDIRECT_URL", "").strip()
APK_URL = os.getenv(
    "APK_URL",
    f"{EDGE_BASE_URL}/download",
).strip()
#: Прямая ссылка на APK нужна приложению для обновления «по воздуху».
#: По умолчанию ведёт на /download, который редиректит на GitHub Release asset,
#: чтобы не раздувать Netrun zip и не отдавать 34MB из воркера.
APK_DIRECT_URL = os.getenv(
    "APK_DIRECT_URL",
    f"{EDGE_BASE_URL}/download",
).strip()
APP_VERSION_NAME = os.getenv("APP_VERSION_NAME", "1.1.0").strip()
try:
    APP_VERSION_CODE = max(0, int(os.getenv("APP_VERSION_CODE", "3")))
except ValueError:
    APP_VERSION_CODE = 3
APP_UPDATE_NOTES = os.getenv(
    "APP_UPDATE_NOTES",
    "Обновление оформления и улучшения подключения.",
).strip()
# Legacy Happ envs kept ignored for compatibility with old deployments.
INCY_URL = os.getenv("INCY_URL", "https://incy.app").strip()
# Strict client matrix: Android = TASKO APK + INCY, iOS/iPad = INCY only.
BOT_URL = os.getenv("BOT_URL", "https://t.me/taskovpnbot").strip()
SUPPORT_URL_DEFAULT = os.getenv("SUPPORT_URL", "https://t.me/taskovpnbot").strip()

#: IndexNow-ключ публичный: файл /<key>.txt подтверждает права на сайт.
INDEXNOW_KEY = os.getenv(
    "INDEXNOW_KEY", "672f1e9d75b1491491a2f662ae2cfe49"
).strip()
ALLOWED_ORIGINS = {
    "https://vpn-auth.de1.netrun.io",
    "https://taskovpn-edge.tabasaranbusinessman.workers.dev",
    "https://taskovpn.duckdns.org",
    "https://taskovpn.212-193-3-178.nip.io",
    "https://tasko.212-193-3-178.nip.io",
    "https://taskovpn.212.193.3.178.sslip.io",
    "http://murshab0.beget.tech",
    "https://murshab0.beget.tech",
}

#: Ручная выдача лицензий для тестов и поддержки (заголовок X-Admin-Token).
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "").strip()

#: Токен бота. Платформы хостинга (Netrun, Bothost) сами кладут `BOT_TOKEN` в
#: окружение контейнера, поэтому боту не нужен отдельный секрет во внешнем
#: репозитории: он подтверждает себя этим же токеном (заголовок X-Bot-Token).
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

#: Открытые каталоги MTProto-прокси для карточки «Не работает Telegram?».
#: Файлы не копируются в репозиторий: воркер читает публичные raw-источники и
#: кэширует результат. Сначала идут источники с собственной проверкой живых
#: узлов, затем дополнительные списки; дубли убираются по server/port/secret.
TELEGRAM_PROXY_DEFAULT_SOURCES = (
    "https://tgmtproxy.github.io/mtproxy/proxies.json",
    "https://raw.githubusercontent.com/0xRadikal/Free-Telegram-Proxy/main/top100.txt",
    "https://raw.githubusercontent.com/0xRadikal/Free-Telegram-Proxy/main/resilient/proxies.json",
    "https://raw.githubusercontent.com/ALIILAPRO/MTProtoProxy/main/proxies.json",
    "https://raw.githubusercontent.com/SoliSpirit/mtproto/master/verified.txt",
)
_telegram_sources_env = os.getenv("TELEGRAM_PROXY_SOURCES", "").strip()
TELEGRAM_PROXY_SOURCES = [
    source.strip()
    for source in (
        _telegram_sources_env.split(",")
        if _telegram_sources_env
        else TELEGRAM_PROXY_DEFAULT_SOURCES
    )
    if source.strip()
]
_telegram_legacy_source = os.getenv("TELEGRAM_PROXY_SOURCE", "").strip()
if _telegram_legacy_source and _telegram_legacy_source not in TELEGRAM_PROXY_SOURCES:
    TELEGRAM_PROXY_SOURCES.insert(0, _telegram_legacy_source)
TELEGRAM_PROXY_TTL = _env_int("TELEGRAM_PROXY_TTL", 1800)
TELEGRAM_PROXY_LIMIT = 16

#: Если каталог недоступен, приложение всё равно получает проверенные записи.
TELEGRAM_PROXY_FALLBACK: list[dict[str, Any]] = [
    {
        "server": "haven.tealbriar.xyz",
        "port": 8443,
        "secret": "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275",
        "ours": True,
    },
    {
        "server": "phoenix.tealbriar.xyz",
        "port": 8443,
        "secret": "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275",
        "ours": True,
    },
    {
        "server": "pine.tealbriar.xyz",
        "port": 8443,
        "secret": "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275",
        "ours": True,
    },
    {
        "server": "saturn.tealbriar.xyz",
        "port": 8443,
        "secret": "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275",
        "ours": True,
    },
]
_TELEGRAM_PROXY_LOCK = threading.Lock()
_TELEGRAM_PROXY_CACHE: dict[str, Any] = {"at": 0.0, "items": []}

#: Учёт выданных триалов. Путь можно переопределить в Netrun.
TRIAL_LEDGER = TrialLedger(os.getenv("TRIAL_STORE", str(DATA_DIR_PATH / "trials.json")))
TRIAL_IP_DAILY_LIMIT = _env_int("TRIAL_IP_DAILY_LIMIT", 2, 1)

#: Отозванные лицензии: храним только fingerprint токена.
REVOCATIONS = ledger_from_env()

#: Необязательная привязка лицензии к устройству (только хэши).
HWIDS = hwid_ledger_from_env()
DAILY_CLIENTS = daily_client_ledger_from_env()
HWID_ENFORCE_SUBS = os.getenv("HWID_ENFORCE_SUBS", "true").lower() in {"1", "true", "yes", "on"}

#: Ограничение трафика по тарифам (байты). Пробный период — 10 ГиБ.
TRIAL_TOTAL_BYTES = _env_int("TRIAL_TOTAL_BYTES", 10 * 1024**3)
PAID_TOTAL_BYTES = _env_int("PAID_TOTAL_BYTES", 250 * 1024**3)

DEVICE_ANDROID = "android"
DEVICE_IOS = "ios"
DEVICE_ANY = "any"
VALID_DEVICES = {DEVICE_ANDROID, DEVICE_IOS, DEVICE_ANY}

DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
LICENSE_IN_TEXT_RE = re.compile(r"SVS1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def _header_value(value: Any) -> str:
    """Убирает переводы строк, чтобы исключить header injection."""
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split()).strip()


def _title_header(value: str) -> str:
    """
    profile-title: не длиннее 25 символов.

    Happ/INCY понимают base64-вариант, поэтому кириллицу не отправляем
    сырыми байтами в HTTP-заголовке (там допустим только latin-1).
    """
    title = _header_value(value)[:PROFILE_TITLE_MAX_LENGTH]
    try:
        title.encode("latin-1")
        return title
    except UnicodeEncodeError:
        encoded = base64.b64encode(title.encode("utf-8")).decode("ascii")
        return f"base64:{encoded}"


def _plain_header(value: str, fallback: str = "-") -> str:
    """ASCII-безопасное значение для обычных HTTP-заголовков.

    Gunicorn отклоняет кириллицу в заголовках (`Invalid HTTP Header`),
    из-за чего ответ с уже сгенерированным фидом превращается в 502.
    """
    text = _header_value(value)
    try:
        text.encode("latin-1")
        return text
    except UnicodeEncodeError:
        ascii_text = text.encode("ascii", "ignore").decode("ascii").strip()
        return ascii_text or fallback


def _expire_unix(expires_at: str) -> int | None:
    """Конец дня expires_at по UTC в Unix timestamp."""
    try:
        expires = date.fromisoformat(str(expires_at).strip())
    except (TypeError, ValueError):
        return None
    return int(
        datetime.combine(expires, dt_time.max, tzinfo=timezone.utc).timestamp()
    )


def _days_left(expires_at: str) -> int | None:
    try:
        expires = date.fromisoformat(str(expires_at).strip())
    except (TypeError, ValueError):
        return None
    return (expires - date.today()).days


def build_subscription_headers(client: dict[str, Any]) -> dict[str, str]:
    """
    Заголовки, которые Happ и INCY читают при обновлении подписки.

    profile-title              — имя подписки (<=25 символов);
    profile-update-interval    — автообновление в часах;
    subscription-userinfo      — трафик и срок действия;
    hide-url                   — скрыть URL в «Поделиться» (Happ);
    subscription-always-hwid-enable — HWID нельзя отключить (Happ);
    no-limit-xhttp-enabled     — снять лимит RAM для XHTTP (Happ iOS);
    sub-expire                 — включить баннер окончания (Happ);
    sub-expire-button-link     — кнопка «Продлить»;
    announce                   — текст сообщения в base64 (Happ + INCY).
    """
    expires_at = str(client.get("expires_at", "")).strip()
    expire_unix = _expire_unix(expires_at)
    days_left = _days_left(expires_at)

    headers: dict[str, str] = {
        "profile-title": _title_header(
            _env_or("PROFILE_TITLE", PROFILE_TITLE_DEFAULT)
        ),
        "profile-update-interval": str(
            _env_int(
                "PROFILE_UPDATE_INTERVAL",
                PROFILE_UPDATE_INTERVAL_DEFAULT,
                minimum=1,
            )
        ),
    }

    total = _env_int("SUBSCRIPTION_TOTAL_BYTES", SUBSCRIPTION_TOTAL_DEFAULT)
    override = client.get("total_bytes")
    if isinstance(override, int) and override > 0:
        total = override
    upload = _env_int("SUBSCRIPTION_UPLOAD_BYTES", 0)
    download = _env_int("SUBSCRIPTION_DOWNLOAD_BYTES", 0)
    userinfo = [
        f"upload={upload}",
        f"download={download}",
        f"total={total}",
    ]
    if expire_unix is not None:
        userinfo.append(f"expire={expire_unix}")
    headers["subscription-userinfo"] = "; ".join(userinfo)

    # Необязательные ссылки: отправляем только если заданы.
    for header, env_name in (
        ("profile-web-page-url", "PROFILE_WEB_PAGE_URL"),
        ("support-url", "SUPPORT_URL"),
    ):
        value = _header_value(os.getenv(env_name, ""))
        if value:
            headers[header] = value

    # Happ-специфичные переключатели. По умолчанию включены.
    if _env_bool("HIDE_URL", True):
        headers["hide-url"] = "1"
    if HWID_ENFORCE_SUBS and _env_bool("SUBSCRIPTION_ALWAYS_HWID_ENABLE", True):
        headers["subscription-always-hwid-enable"] = "1"
    if _env_bool("NO_LIMIT_XHTTP_ENABLED", True):
        headers["no-limit-xhttp-enabled"] = "1"

    # Баннер окончания подписки. В документации Happ sub-expire — это
    # boolean-включатель, а не текст. Текст передаём через announce
    # (base64), который понимают и Happ, и INCY.
    expire_days = _env_int("SUB_EXPIRE_DAYS", SUB_EXPIRE_DAYS_DEFAULT)
    if (
        _env_bool("SUB_EXPIRE_ENABLED", True)
        and days_left is not None
        and 0 <= days_left <= expire_days
    ):
        headers["sub-expire"] = "1"
        button_link = _header_value(os.getenv("SUB_EXPIRE_BUTTON_LINK", ""))
        if button_link:
            headers["sub-expire-button-link"] = button_link

        template = _env_or("SUB_EXPIRE_TEXT", SUB_EXPIRE_MESSAGE_DEFAULT)
        try:
            message = template.format(date=expires_at, days=days_left)
        except (KeyError, ValueError):
            message = template
        message = _header_value(message)[:200]
        if message and _env_bool("SUB_EXPIRE_ANNOUNCE", True):
            encoded = base64.b64encode(message.encode("utf-8")).decode("ascii")
            headers["announce"] = f"base64:{encoded}"

    return headers


def _apply_subscription_headers(
    response: Response,
    client: dict[str, Any],
    title: str | None = None,
) -> Response:
    headers = build_subscription_headers(client)
    if title is not None:
        headers["profile-title"] = _title_header(title)
    for key, value in headers.items():
        response.headers[key] = value
    return response


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def _token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:10] if token else "-"


def _allowed_request_origin() -> str:
    """Разрешаем CORS только известным доменам; неизвестный origin не получает доступ."""
    origin = request.headers.get("Origin", "").strip()
    if origin in ALLOWED_ORIGINS:
        return origin
    try:
        host = urlsplit(origin).hostname or ""
    except Exception:
        host = ""
    if host == "murshab0.beget.tech" or host.endswith(".beget.tech"):
        if origin.startswith("https://") or origin.startswith("http://"):
            return origin
    return ""


@app.after_request
def add_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
    # The landing page reads /api/plans and posts /api/activate from another
    # origin. Subscription URLs are deliberately outside /api/ and stay private.
    if request.path.startswith("/api/"):
        response.headers["Vary"] = "Origin"
        origin = _allowed_request_origin()
        if request.method == "OPTIONS":
            if request.headers.get("Origin", "").strip() and not origin:
                return Response(status=403)
            response.status_code = 204
        if origin:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response


@app.route("/api/<path:_any>", methods=["OPTIONS"])
def api_preflight(_any: str) -> Response:
    origin = request.headers.get("Origin", "").strip()
    if origin and not _allowed_request_origin():
        return Response(status=403)
    return Response(status=204)


def _verify_license_or_none(token: str, device_id: str = "") -> dict[str, Any] | None:
    if not LICENSE_SECRET:
        logger.warning("LICENSE_SECRET не задан: лицензии не проверяются")
        return None
    try:
        payload = verify_license(LICENSE_SECRET, token)
    except LicenseError as exc:
        logger.info("лицензия отклонена: %s", exc)
        return None
    if REVOCATIONS.is_revoked(token):
        logger.info("лицензия отозвана")
        return None
    if device_id and HWID_ENFORCE_SUBS:
        if not DEVICE_ID_RE.fullmatch(device_id):
            return None
        signed = str(payload.get("hwid") or "")
        if signed:
            return payload if signed == device_id else None
        return payload if HWIDS.claim(device_id, token) else None
    return payload


def _verify_activation_or_none(token: str, device_id: str) -> dict[str, Any] | None:
    """Активация всегда проверяет HWID, даже если подписки не привязаны."""
    payload = _verify_license_or_none(token)
    if payload is None or not device_id:
        return payload
    if not DEVICE_ID_RE.fullmatch(device_id):
        return None
    signed = str(payload.get("hwid") or "")
    if signed:
        return payload if signed == device_id else None
    return payload if HWIDS.claim(device_id, token) else None


def _license_client(payload: dict[str, Any]) -> dict[str, Any]:
    """Превращает payload лицензии в «клиента» для заголовков подписки."""
    expires_at = datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc).date()
    plan = str(payload.get("plan") or "")
    is_trial = plan == PLAN_TRIAL
    return {
        "name": "TASKO VPN license",
        "token": str(payload.get("sub") or ""),
        "expires_at": expires_at.isoformat(),
        "plan": plan,
        "device": str(payload.get("dev") or DEVICE_ANY),
        "license": payload,
        "total_bytes": TRIAL_TOTAL_BYTES if is_trial else PAID_TOTAL_BYTES,
    }


def _days_left_unix(expires: int) -> int:
    seconds = expires - int(time.time())
    return max(0, (seconds + 86_399) // 86_400)


def _activation_payload(
    token: str, payload: dict[str, Any], device_id: str = ""
) -> dict[str, Any]:
    expires = int(payload["exp"])
    quoted = quote(token, safe="")
    device_id = device_id.strip()
    suffix = ""
    if device_id and DEVICE_ID_RE.fullmatch(device_id):
        suffix = f"&device_id={quote(device_id, safe='')}"
    else:
        device_id = str(payload.get("hwid") or "")
    return {
        "valid": True,
        "token": token,
        "plan": str(payload.get("plan") or ""),
        "device": str(payload.get("dev") or DEVICE_ANY),
        "device_id": device_id,
        "issued_at": int(payload.get("iat") or 0),
        "expires_at": expires,
        "expires_on": datetime.fromtimestamp(expires, tz=timezone.utc).date().isoformat(),
        "days_left": _days_left_unix(expires),
        "trial": str(payload.get("plan") or "") == PLAN_TRIAL,
        "subscription_url": (
            f"{EDGE_BASE_URL}/sub/auto_happ.txt?token={quoted}{suffix}"
        ),
        "ios_url": f"{EDGE_BASE_URL}/sub/incy.txt?token={quoted}{suffix}",
    }


def _extract_license(value: str) -> str:
    """Достаёт лицензию из чистого кода, deep link или URL активации."""
    text = (value or "").strip()
    match = LICENSE_IN_TEXT_RE.search(text)
    return match.group(0) if match else ""


def _trusted_proxy_address(address: str) -> bool:
    """X-Forwarded-For имеет смысл только от локального/внутреннего прокси."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def _payment_webhook_headers() -> dict[str, str]:
    """Заменяем подменяемые клиентом заголовки на адрес из самого запроса."""
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in {"x-shield-client-ip", "x-forwarded-for"}
    }
    address = (request.remote_addr or "").strip()
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded and address and _trusted_proxy_address(address):
        first = forwarded.split(",")[0].strip()
        try:
            ipaddress.ip_address(first)
        except ValueError:
            pass
        else:
            address = first
    if address:
        headers["X-Shield-Client-IP"] = address
    return headers


def _remote_client_address() -> str:
    """IP клиента с учётом доверенного прокси (только для проверок, не для логов)."""
    remote = (request.remote_addr or "").strip()
    forwarded = request.headers.get("X-Forwarded-For", "")
    address = remote
    if forwarded and _trusted_proxy_address(remote):
        first = forwarded.split(",")[0].strip()
        try:
            ipaddress.ip_address(first)
        except ValueError:
            pass
        else:
            address = first
    return address


def _remote_ip_key() -> str:
    """Короткий хэш подсети: нужен только для анти-абьюза триала, не для логов.

    pm clear меняет device_id, а смена IP внутри той же мобильной подсети
    раньше обходила дневной лимит. Хэшируем IPv4 /24 и IPv6 /64, чтобы такой
    перебор упирался в один и тот же ключ. ::ffff:IPv4 приводим к IPv4, иначе
    все mapped-адреса попали бы в одну /64.
    """
    address = _remote_client_address()
    if not address:
        return ""
    try:
        ip = ipaddress.ip_address(address)
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        if isinstance(ip, ipaddress.IPv4Address):
            scope = ipaddress.ip_network(f"{ip}/24", strict=False)
        else:
            scope = ipaddress.ip_network(f"{ip}/64", strict=False)
        address = str(scope.network_address)
    except ValueError:
        pass
    return hashlib.sha256(address.encode("utf-8")).hexdigest()[:16]


def _request_device_id() -> str:
    """Устройство из query/заголовка подписки; старые клиенты его не шлют."""
    for key in ("device_id", "deviceId", "did", "hwid"):
        value = (request.args.get(key) or "").strip()
        if value:
            return value
    for header in ("X-Device-Id", "X-Shield-Device-Id", "X-HWID"):
        value = (request.headers.get(header) or "").strip()
        if value:
            return value
    return ""


def _request_payload() -> dict[str, Any]:
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data
    return request.form.to_dict()


def _authorize_request() -> tuple[str, dict[str, Any] | None]:
    """token — для старых клиентов, license — для платных, user — если включён."""
    token = (request.args.get("token") or "").strip()
    if token:
        if lookalike(token):
            payload = _verify_license_or_none(token, _request_device_id())
            if payload and HWID_ENFORCE_SUBS:
                allowed = DAILY_CLIENTS.allow(
                    token,
                    _remote_client_address(),
                    request.headers.get("User-Agent", ""),
                )
                if not allowed:
                    logger.info(
                        "дневной лимит клиентов исчерпан fp=%s",
                        _token_fingerprint(token),
                    )
                    g.hwid_daily_limit = True
                    return token, None
            return token, _license_client(payload) if payload else None
        return token, authorize_token(token)
    if ALLOW_USER_AUTH:
        user = (request.args.get("user") or "").strip()
        if user:
            return user, authorize_account(user)
    return "", None


def _forbidden(credential: str) -> tuple[Response, int]:
    if getattr(g, "hwid_daily_limit", False):
        logger.warning(
            "429: дневной лимит устройств исчерпан fp=%s",
            _token_fingerprint(credential),
        )
        return (
            jsonify(
                {
                    "error": "hwid_daily_limit_exceeded",
                    "message": "Превышен дневной лимит устройств для этой лицензии (не более 2 устройств в сутки).",
                }
            ),
            429,
        )
    logger.warning(
        "403: недействительный токен или аккаунт fp=%s",
        _token_fingerprint(credential),
    )
    return jsonify({"error": "forbidden"}), 403


def _with_reserve_nodes(data: bytes) -> bytes:
    """Добавляет резервные узлы в обычный платный фид до форматирования имён."""
    links = free_nodes.feed_links()
    if not links:
        return data
    text = data.decode("utf-8", errors="replace")
    return (text.rstrip("\n") + "\n" + "\n".join(links) + "\n").encode("utf-8")


def _add_emergency_nodes(data: bytes, token: str = "") -> bytes:
    """Добавляет аварийные узлы в конец Android-фида, после reorder/prettify."""
    extra: list[str] = []
    warp = _valid_wireguard_link(CF_WARP_WIREGUARD_LINK)
    if warp:
        extra.append(_rename_subscription(warp, "Резерв · WARP"))
    emergency = _pick_emergency_vless(token)
    if emergency:
        extra.append(_rename_subscription(emergency, "Резерв · Текст/Telegram"))
    if not extra:
        return data
    text = data.decode("utf-8", errors="replace")
    return (text.rstrip("\n") + "\n" + "\n".join(extra) + "\n").encode("utf-8")


def _serve_asset(
    asset_name: str, client: dict[str, Any], token: str, pin_node: str = ""
) -> Response:
    asset = ASSETS[asset_name]
    try:
        data, source, stale = get_asset(asset_name)
    except RuntimeError as exc:
        logger.error("503: %s недоступен: %s", asset_name, exc)
        return jsonify({"error": "subscription source unavailable"}), 503

    mimetype = "application/json" if asset.kind == "json" else "text/plain"
    if asset.kind == "json":
        # Все JSON-подписки получают единый измеренный лимит скорости.
        data = apply_speed_limit_to_bytes(data)
        # Порядок прокси зависит от лицензии, но служебные outbounds не двигаем.
        data = _reorder_json_outbounds(data, token)
    else:
        data = _with_reserve_nodes(data)
        if pin_node:
            data = _pin_feed_node(data, pin_node)
        data = _reorder_feed(data, token)
        data = harden_feed(data)
        # Названия узлов приводятся к единому формату «🇩🇪 Германия · XHTTP».
        data = prettify_subscription(data, country_code).encode("utf-8")
        # Ручные резервы добавляются последними, чтобы не попасть в shuffled
        # head `_reorder_feed()` и не потерять пометку в `prettify_subscription()`.
        data = _add_emergency_nodes(data, token)
    response = Response(data, mimetype=mimetype)
    if asset.kind == "json":
        response.headers["Content-Type"] = "application/json"
    else:
        response.headers["Content-Type"] = "text/plain; charset=utf-8"

    _apply_subscription_headers(response, client)
    for name, value in policy_headers().items():
        response.headers[name] = value
    if stale:
        response.headers["X-Config-Stale"] = "1"

    logger.info(
        "200: %s выдан fp=%s source=%s",
        asset_name,
        _token_fingerprint(token),
        source,
    )
    return response


@app.get("/")
def index() -> Response:
    """Сайт TASKO VPN; без статики остаётся JSON-диагностика."""
    page = SITE_DIR / "index.html"
    if page.is_file():
        return send_from_directory(SITE_DIR, "index.html")
    return jsonify({"service": "taskovpn-gateway", "status": "ok"})


@app.get("/styles.css")
def site_styles() -> Response:
    return send_from_directory(SITE_DIR, "styles.css")


@app.get("/app.js")
def site_script() -> Response:
    return send_from_directory(SITE_DIR, "app.js")


@app.get("/vendor/<path:filename>")
def site_vendor(filename: str) -> Response:
    """Локальные библиотеки сайта (QR-код без внешних CDN)."""
    return send_from_directory(SITE_DIR / "vendor", filename)


@app.get("/icon.png")
def site_icon() -> Response:
    return send_from_directory(SITE_DIR, "icon.png")


@app.get("/og.png")
def site_og_image() -> Response:
    """OpenGraph-картинка для соцсетей и поисковиков."""
    return send_from_directory(SITE_DIR, "og.png")


@app.get("/robots.txt")
def site_robots() -> Response:
    """Правила обхода и ссылка на карту сайта."""
    path = SITE_DIR / "robots.txt"
    return Response(path.read_text(encoding="utf-8"), mimetype="text/plain")


@app.get("/sitemap.xml")
def site_sitemap() -> Response:
    """Карта сайта для поисковиков."""
    path = SITE_DIR / "sitemap.xml"
    return Response(path.read_text(encoding="utf-8"), mimetype="application/xml")

@app.get("/legal/<path:filename>")
def site_legal(filename: str) -> Response:
    if not filename.endswith(".html"):
        return Response("Not found", status=404)
    legal_dir = SITE_DIR / "legal"
    target = (legal_dir / filename).resolve()
    if not str(target).startswith(str(legal_dir.resolve())):
        return Response("Not found", status=404)
    return send_from_directory(legal_dir, filename)


@app.get(f"/{INDEXNOW_KEY}.txt")
def site_indexnow_key() -> Response:
    """Публичный ключ IndexNow для Bing, Яндекса и Seznam."""
    return Response(INDEXNOW_KEY, mimetype="text/plain")


@app.get("/google<string:token>.html")
def site_google_verification(token: str) -> Response:
    """Подтверждение домена в Search Console без правки файлов сайта.

    Google выдаёт имя файла с уникальным токеном. Сайт отвечает нужным
    содержимым для любого корректного имени, поэтому после регистрации
    достаточно просто подтвердить файл в кабинете — повторный деплой не нужен.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        return Response("not found", status=404)
    name = f"google{token}.html"
    return Response(f"google-site-verification: {name}", mimetype="text/html")


@app.get("/yandex<string:token>.html")
def site_yandex_verification(token: str) -> Response:
    """Подтверждение домена в Яндекс.Вебмастере через HTML-файл."""
    if not re.fullmatch(r"_?[A-Za-z0-9_-]+", token):
        return Response("not found", status=404)
    verification = token[1:] if token.startswith("_") else token
    body = (
        "<html>\n"
        "    <head>\n"
        '        <meta http-equiv="Content-Type" content="text/html; charset=UTF-8">\n'
        "    </head>\n"
        f"    <body>Verification: {verification}</body>\n"
        "</html>\n"
    )
    return Response(body, mimetype="text/html")


@app.get("/download")
def site_download() -> Response:
    redirect_url = os.getenv("APK_REDIRECT_URL", APK_REDIRECT_URL).strip()
    if redirect_url and redirect_url != request.url:
        return redirect(redirect_url, code=302)
    if not APK_SITE_FILE.is_file():
        if GITHUB_RELEASE_APK_URL:
            return redirect(GITHUB_RELEASE_APK_URL, code=302)
        return jsonify({"error": "apk_not_available"}), 404
    return send_file(
        APK_SITE_FILE,
        as_attachment=True,
        download_name="TaskoVPN.apk",
        mimetype="application/vnd.android.package-archive",
    )


def _site_secret() -> str:
    secret = (
        os.getenv("LICENSE_SECRET", "").strip()
        or os.getenv("BOT_TOKEN", "").strip()
    )
    if secret or telegram_bot is None:
        return secret
    # Локальный запуск без BOT_TOKEN в environ: используем токен самого бота.
    bot = telegram_bot.get_bot()
    return str(getattr(bot, "token", "") or "") if bot else ""


def _verify_site_auth(auth: str) -> int:
    """Проверяет подписанную ссылку кабинета из бота (TTL 30 дней)."""
    return verify_site_auth(_site_secret(), auth)


def _site_session(user_id: int) -> dict[str, Any]:
    """Данные кабинета только для владельца подписанной ссылки."""
    payload: dict[str, Any] = {
        "user_id": user_id,
        "license": None,
        "history": [],
        "payments_count": 0,
        "promo": "",
        "referrals": 0,
        "bot_url": BOT_URL,
    }
    if telegram_bot is None:
        return payload
    bot = telegram_bot.get_bot()
    if bot is None:
        return payload

    with telegram_bot._lock:
        stored = dict(bot._licenses.get(str(user_id)) or {})
        store = bot.store
        rows = store.recent_for_user(user_id, 10)
        payload["payments_count"] = store.paid_count_for_user(user_id)
        payload["promo"] = store.get_user_promo(user_id)
        payload["referrals"] = store.referrals_count(user_id)

    payload["history"] = [
        {
            "plan_id": str(row["plan_id"] or ""),
            "amount": row["amount"],
            "currency": str(row["currency"] or ""),
            "status": str(row["status"] or ""),
            "created_at": row["created_at"],
        }
        for row in rows
    ]

    token = str(stored.get("token") or "")
    if token:
        verified = _verify_license_or_none(token)
        if verified is not None:
            info = _activation_payload(
                token, verified, str(stored.get("device_id") or "")
            )
            payload["license"] = {
                "token_masked": token[:9] + "…" + token[-4:],
                "plan": info["plan"],
                "device": info["device"],
                "expires_on": info["expires_on"],
                "days_left": info["days_left"],
                "activation_url": f"{PUBLIC_BASE_URL}/activate/{quote(token, safe='')}",
                "subscription_url": info["subscription_url"],
            }
    return payload


@app.get("/api/site/session")
def api_site_session() -> tuple[Response, int] | Response:
    user_id = _verify_site_auth(request.args.get("auth", ""))
    if not user_id:
        return jsonify({"error": "ссылка кабинета недействительна или истекла"}), 403
    return jsonify(_site_session(user_id))


@app.post("/api/site/promo")
def api_site_promo() -> tuple[Response, int] | Response:
    user_id = _verify_site_auth(str(_request_payload().get("auth") or ""))
    if not user_id:
        return jsonify({"error": "ссылка кабинета недействительна или истекла"}), 403
    if telegram_bot is None:
        return jsonify({"error": "bot is not configured"}), 503
    bot = telegram_bot.get_bot()
    if bot is None:
        return jsonify({"error": "bot is not configured"}), 503
    from billing_bot.validators import promo_code

    try:
        code = promo_code(_request_payload().get("code"))
    except ValueError:
        return jsonify({"error": "некорректный промокод"}), 400
    with telegram_bot._lock:
        if bot.store.get_promo(code, user_id) is None:
            return jsonify({"error": "промокод не найден"}), 404
        bot.store.set_user_promo(user_id, code)
    return jsonify({"ok": True, "promo": code})


@app.get("/healthz")
def healthz() -> Response:
    # Keep-alive дёргает эту ручку каждые 10 минут: в webhook-режиме это
    # единственный надёжный повод проверить, не пора ли бэкапить DATA_DIR.
    if telegram_bot is not None:
        try:
            telegram_bot.maybe_backup()
        except Exception:
            logger.exception("фоновый бэкап при health-check не выполнен")
    return jsonify({"status": "ok"})


# ---------------------------------------------------------------------------
# Telegram-бот и платёжные вебхуки
# ---------------------------------------------------------------------------


@app.post("/telegram/webhook")
def telegram_webhook() -> tuple[Response, int] | Response:
    """
    Апдейты Telegram. Секрет передаётся в заголовке secret_token из
    setWebhook: без него ручку не сможет дёрнуть посторонний.
    """
    if telegram_bot is None or not telegram_bot.configured():
        return jsonify({"error": "bot is not configured"}), 503
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not telegram_bot.valid_secret(supplied):
        logger.warning("Telegram webhook: неверный secret_token")
        return jsonify({"error": "forbidden"}), 403
    update = request.get_json(silent=True)
    if not isinstance(update, dict):
        return jsonify({"error": "invalid update"}), 400
    if not telegram_bot.process_update(update):
        return jsonify({"error": "bot is not available"}), 503
    # Telegram считает доставку успешной при любом 2xx; ответить быстро.
    return jsonify({"ok": True})


@app.post("/telegram/setup/<setup_key>")
def telegram_setup(setup_key: str) -> tuple[Response, int] | Response:
    """Одноразовая установка webhook-а: локальная машина не видит Telegram API."""
    if telegram_bot is None or not telegram_bot.valid_setup_key(setup_key):
        return jsonify({"error": "forbidden"}), 403
    status, body = telegram_bot.set_webhook()
    return jsonify(body), status


@app.post("/webhook/platega")
@app.post("/webhook/platega/card")
@app.post("/webhook/platega/sbp")
@app.post("/webhook/yookassa")
@app.post("/webhook/sbp")
@app.post("/webhook/cryptobot/<path:_suffix>")
def payment_webhook(_suffix: str = "") -> Response:
    """Вебхуки платёжных провайдеров проверяются внутри провайдеров."""
    if telegram_bot is None:
        return Response('{"error":"bot not configured"}', status=503, mimetype="application/json")
    status, body = telegram_bot.process_payment_webhook(
        request.path, _payment_webhook_headers(), request.get_data()
    )
    return Response(body, status=status, mimetype="application/json")


@app.get("/sub/auto.json")
def subscription_auto_json() -> Response:
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)
    return _serve_asset("auto.json", client, token)


@app.get("/sub/whitelist.json")
def subscription_whitelist_json() -> Response:
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)
    return _serve_asset("whitelist.json", client, token)


@app.get("/sub/auto.txt")
def subscription_auto_txt() -> Response:
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)
    return _serve_asset("auto_all.txt", client, token)


def _serve_operator_feed(client: Any, token: str | None, plmn: str) -> Response:
    """Общий авто-фид под оператора: Auto первым + запасные из его WL."""
    try:
        data, _source, stale = _ios_grouped_data()
    except RuntimeError as exc:
        logger.error("503: operator feed недоступен: %s", exc)
        return jsonify({"error": "subscription source unavailable"}), 503

    data = _reorder_feed(data, token, "operator")
    body, name = operator_feed(data, plmn, limit=8)
    if not body:
        logger.error("503: нет ссылок для операторского фида plmn=%s", plmn or "-")
        return jsonify({"error": "no compatible profiles"}), 503
    body = harden_operator_feed(body.encode("utf-8")).decode("utf-8", errors="replace")

    response = Response(body, mimetype="text/plain")
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    _apply_subscription_headers(response, client, title=f"TASKO VPN Auto · {name}")
    if plmn:
        response.headers["X-Operator-PLMN"] = plmn
    response.headers["X-Operator-Name"] = _plain_header(name, plmn or "-")
    if stale:
        response.headers["X-Config-Stale"] = "1"
    logger.info(
        "200: operator feed выдан fp=%s plmn=%s profiles=%d",
        _token_fingerprint(token),
        plmn or "-",
        body.count("\n"),
    )
    return response


@app.get("/sub/auto_happ.txt")
@app.get("/sub/auto-happ.txt")
def subscription_auto_happ_txt() -> Response:
    """Deprecated legacy Android feed alias. Kept as silent redirect/compat; not in public API."""
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)
    plmn = _requested_plmn()
    if plmn:
        return _serve_operator_feed(client, token, plmn)
    return _serve_asset("auto_all_happ.txt", client, token, _requested_pin_node())


@app.get("/sub/operator.txt")
def subscription_operator_txt() -> Response:
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)
    return _serve_operator_feed(client, token, _requested_plmn())


@app.get("/sub/whitelist.txt")
def subscription_whitelist_txt() -> Response:
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)
    return _serve_asset("whitelist_all.txt", client, token)


@app.get("/sub/whitelist_happ.txt")
@app.get("/sub/whitelist-happ.txt")
def subscription_whitelist_happ_txt() -> Response:
    """Deprecated legacy alias. Kept silent for compatibility; not in public API."""
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)
    return _serve_asset("whitelist_all_happ.txt", client, token)


@app.get("/sub/incy.txt")
def subscription_incy_txt() -> Response:
    """
    Подписка для INCY (iOS и Android): топ-5 рабочих TCP+Reality+Vision узлов
    с именами ``Auto 1 … Auto 5``. Порядок детерминированно зависит от токена.
    """
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)

    try:
        data, source, stale = _ios_grouped_data()
    except RuntimeError as exc:
        logger.error("503: incy.txt недоступен: %s", exc)
        return jsonify({"error": "subscription source unavailable"}), 503

    plmn = _requested_plmn()
    pinned = _requested_pin_node()
    preferred_link = _find_feed_node(data, pinned) if pinned else None
    if not preferred_link and plmn:
        preferred_links = pick_operator_links(
            [line.strip() for line in data.decode("utf-8", errors="replace").splitlines() if line.strip()],
            plmn,
            limit=1,
        )
        preferred_link = preferred_links[0] if preferred_links else None
    body = build_top5_incy_subscription(
        data,
        token=token,
        preferred_link=preferred_link,
        # В INCY добавляем отдельно: общий фильтр допускает только
        # TCP+Reality+Vision, а CF VLESS работает через WebSocket.
        emergency_link=_pick_emergency_vless(token),
    )
    if not body:
        logger.error("503: нет TCP+Reality+Vision ссылок для Auto")
        return jsonify({"error": "no compatible profiles"}), 503

    response = Response(body, mimetype="text/plain")
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    operator = operator_for_plmn(plmn)
    _apply_subscription_headers(
        response,
        client,
        title=f"TASKO VPN Auto · {operator['name']}" if plmn else "TASKO VPN Auto",
    )
    if plmn:
        response.headers["X-Operator-PLMN"] = plmn
        response.headers["X-Operator-Name"] = _plain_header(operator["name"], plmn or "-")
    if stale:
        response.headers["X-Config-Stale"] = "1"

    logger.info(
        "200: incy.txt выдан fp=%s source=%s profiles=%d operator=%s",
        _token_fingerprint(token),
        source,
        body.count("\n"),
        plmn or "-",
    )
    return response


@app.get("/sub/happ_auto.txt")
@app.get("/sub/happ-auto.txt")
def subscription_happ_auto_txt() -> Response:
    """Deprecated Happ alias: single Auto node for legacy Happ clients."""
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)

    try:
        data, source, stale = get_asset("auto_all_happ.txt")
    except RuntimeError as exc:
        logger.error("503: happ_auto.txt недоступен: %s", exc)
        return jsonify({"error": "subscription source unavailable"}), 503

    links = data.decode("utf-8", errors="replace").splitlines()
    links.extend(free_nodes.feed_links())
    chosen = pick_mobile_auto(links)
    if not chosen:
        logger.error("503: нет совместимых профилей для happ_auto.txt")
        return jsonify({"error": "no compatible profiles"}), 503

    parsed = urlsplit(chosen)
    body = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.query, "Auto")
    ) + "\n"
    response = Response(body, mimetype="text/plain")
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    _apply_subscription_headers(response, client, title="TASKO VPN Auto")
    if stale:
        response.headers["X-Config-Stale"] = "1"
    logger.info(
        "200: happ_auto.txt выдан fp=%s source=%s",
        _token_fingerprint(token),
        source,
    )
    return response


@app.get("/sub/mobile.txt")
def subscription_mobile_txt() -> Response:
    """Один Auto-узел, оптимизированный для мобильного интернета и РФ.

    Выбирает XHTTP+Reality, если он есть (меньше TLS-рукопожатий), иначе
    TCP+Reality+Vision. Все выдаваемые ссылки получают `fp=firefox`.
    """
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)

    try:
        data, source, stale = get_asset("auto_all_happ.txt")
    except RuntimeError as exc:
        logger.error("503: mobile.txt недоступен: %s", exc)
        return jsonify({"error": "subscription source unavailable"}), 503

    links = data.decode("utf-8", errors="replace").splitlines()
    links.extend(free_nodes.feed_links())
    chosen = pick_mobile_auto(links)
    if not chosen:
        logger.error("503: нет совместимых профилей для mobile.txt")
        return jsonify({"error": "no compatible profiles"}), 503

    parsed = urlsplit(chosen)
    body = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.query, "Auto")
    ) + "\n"
    response = Response(body, mimetype="text/plain")
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    _apply_subscription_headers(response, client, title="TASKO VPN Auto")
    if stale:
        response.headers["X-Config-Stale"] = "1"

    logger.info(
        "200: mobile.txt выдан fp=%s source=%s",
        _token_fingerprint(token),
        source,
    )
    return response


def _webrtc_text() -> str:
    socks = _header_value(os.getenv("WEBRTC_SOCKS5", ""))
    lines = [
        "# TASKO VPN — WebRTC-туннель (экспериментально)",
        "#",
        "# Это не автоматическая подписка, а инструкция для ручной настройки.",
        "# Схема: телефон → WebRTC DataChannel (Телемост/VK Calls) → зарубежный бридж.",
        "#",
        "# 1. Поднимите WebRTC-бридж на зарубежном VPS (TURN/STUN + DataChannel).",
        "# 2. Запустите WebRTC-клиент, который отдаёт локальный SOCKS5-прокси.",
        "# 3. Создайте комнату в разрешённом медиа-сервисе и подключите клиент и бридж.",
        "# 4. В Happ/INCY добавьте SOCKS5-профиль вручную (не через подписку).",
        "# 5. Проверьте выход: curl https://ipinfo.io/ip должен показать зарубежный IP.",
        "# 6. Не используйте как постоянный VPN: нет health-check и автопереключения.",
        "#",
    ]
    if socks:
        lines.append("# SOCKS5-адрес для ручного профиля:")
        lines.append(socks)
    else:
        lines.append(
            "# SOCKS5-адрес не задан. Владелец сервиса должен указать WEBRTC_SOCKS5."
        )
    return "\n".join(lines) + "\n"


@app.get("/sub/webrtc.txt")
def subscription_webrtc_txt() -> Response:
    token, client = _authorize_request()
    if client is None:
        return _forbidden(token)

    response = Response(_webrtc_text(), mimetype="text/plain")
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    _apply_subscription_headers(
        response,
        client,
        title="TASKO VPN WebRTC",
    )
    logger.info("200: webrtc.txt выдан fp=%s", _token_fingerprint(token))
    return response


APP_ERROR_TEXT = {
    "no_license": "Ссылка не распознана. Скопируйте её целиком из сообщения бота.",
    "invalid": "Лицензия недействительна или истекла. Оформите подписку заново.",
}


def _activate_html(token: str, info: dict[str, Any]) -> str:
    """Простая страница по короткой ссылке активации из бота."""
    deep_link = f"taskovpn://activate?token={quote(token, safe='')}"
    expires = html.escape(str(info["expires_on"]))
    days = int(info["days_left"])
    device = html.escape(str(info["device"]))
    subscription = html.escape(str(info["subscription_url"]))
    instructions = (
        "Откройте приложение TASKO VPN, вставьте эту ссылку на экране активации "
        "и нажмите «Активировать»."
        if device != DEVICE_IOS
        else "Откройте INCY и добавьте ссылку подписки, указанную ниже."
    )
    legacy_link = f"shieldvpn://activate?token={quote(token, safe='')}"
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#090D16">
<title>Активация TASKO VPN</title>
<style>
body{{margin:0;background:#090D16;color:#e8edf6;font:16px/1.5 system-ui,sans-serif}}
main{{max-width:560px;margin:0 auto;padding:32px 20px}}
h1{{font-size:24px;margin:0 0 8px}}
.card{{background:#111827;border:1px solid rgba(255,255,255,.08);border-radius:20px;padding:18px;margin:18px 0}}
code{{display:block;word-break:break-all;background:#090D16;border:1px solid rgba(255,255,255,.08);border-radius:12px;padding:10px;font-size:13px}}
a.btn{{display:block;text-align:center;background:#10B981;color:#042F2E;font-weight:700;
padding:14px;border-radius:14px;text-decoration:none;margin-top:16px}}
small{{color:rgba(232,237,246,.6)}}
</style></head><body><main>
<h1>Подписка TASKO VPN</h1>
<p>Действует до <b>{expires}</b> (осталось {days} дн.).</p>
<div class="card"><p>{instructions}</p>
<p><a class="btn" href="{html.escape(deep_link)}">Открыть TASKO VPN</a></p>
<p><small>Если приложение не открылось, скопируйте ссылку:</small></p>
<code>{subscription}</code>
<p><small>Старые ссылки <code>{html.escape(legacy_link)}</code> тоже работают.</small></p></div>
<p><small>Код лицензии: {html.escape(token)}</small></p>
</main></body></html>"""


def _activate_error_html(message: str) -> str:
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#090D16">
<title>Активация TASKO VPN</title></head>
<body style="font:16px/1.5 system-ui,sans-serif;background:#090D16;color:#e8edf6;padding:32px">
<h1>Ссылка не сработала</h1><p>{html.escape(message)}</p></body></html>"""


@app.get("/api/plans")
def api_plans() -> Response:
    payload = plans_payload()
    payload.update(
        {
            "license_enabled": bool(LICENSE_SECRET),
            "public_base_url": EDGE_BASE_URL,
            "origin_base_url": PUBLIC_BASE_URL,
            "links": {
                "android_apk": APK_URL,
                "ios_incy": INCY_URL,
                "bot": BOT_URL,
                "support": SUPPORT_URL_DEFAULT,
            },
        }
    )
    return jsonify(payload)


@app.get("/api/version")
def api_version() -> Response:
    """Метаданные актуальной сборки для проверки обновлений внутри приложения.

    Ответ публичный и не содержит токенов, лицензий и локальных путей. Приложение
    сравнивает `version_code` со своим и показывает уведомление только если
    на сервере версия новее.
    """
    return jsonify(
        {
            "version_name": APP_VERSION_NAME,
            "version_code": APP_VERSION_CODE,
            "apk_url": APK_DIRECT_URL,
            "notes": APP_UPDATE_NOTES,
        }
    )


@app.get("/api/operator")
def api_operator() -> Response:
    """Best-effort operator hint from the client IP. Public, no license required."""
    ip = (
        request.args.get("ip")
        or request.headers.get("X-Forwarded-For", "")
        or request.remote_addr
        or ""
    )
    return jsonify(resolve_operator(ip))


@app.get("/api/license")
def api_license() -> tuple[Response, int] | Response:
    token = (request.args.get("token") or "").strip()
    device_id = (request.args.get("device_id") or "").strip()
    if not token:
        return jsonify({"error": "нужна ссылка или код лицензии"}), 400
    if not LICENSE_SECRET:
        return jsonify({"error": "проверка лицензий не настроена"}), 503
    payload = _verify_activation_or_none(token, device_id)
    if payload is None:
        return jsonify({"valid": False, "error": "лицензия недействительна или истекла"}), 403
    return jsonify(_activation_payload(token, payload, device_id))


@app.post("/api/activate")
def api_activate() -> tuple[Response, int] | Response:
    if not LICENSE_SECRET:
        return jsonify({"error": "проверка лицензий не настроена"}), 503
    data = _request_payload()
    raw = str(data.get("token") or data.get("link") or data.get("code") or "")
    token = _extract_license(raw)
    if not token:
        return jsonify({"valid": False, "error": "нужна ссылка или код активации"}), 400
    device_id = str(data.get("device_id") or "").strip()
    payload = _verify_activation_or_none(token, device_id)
    if payload is None:
        return jsonify({"valid": False, "error": "лицензия недействительна или истекла"}), 403
    return jsonify(_activation_payload(token, payload, device_id))


@app.post("/api/trial")
def api_trial() -> tuple[Response, int] | Response:
    if not LICENSE_SECRET:
        return jsonify({"error": "проверка лицензий не настроена"}), 503
    data = _request_payload()
    device = str(data.get("device") or DEVICE_ANDROID).strip().lower()
    if device not in VALID_DEVICES or device == DEVICE_ANY:
        return jsonify({"error": "unsupported device"}), 400
    device_id = str(data.get("device_id") or "").strip()
    if not DEVICE_ID_RE.fullmatch(device_id):
        return jsonify({"error": "device_id is invalid"}), 400

    ttl = trial_days()
    if not TRIAL_LEDGER.claim(device_id, _remote_ip_key(), ttl, TRIAL_IP_DAILY_LIMIT):
        return (
            jsonify(
                {
                    "error": "trial_already_used",
                    "message": "Пробный период уже использован на этом устройстве или в этой сети.",
                }
            ),
            409,
        )

    token = issue_license(
        LICENSE_SECRET,
        sub=secrets.token_hex(8),
        plan=PLAN_TRIAL,
        device=device,
        days=ttl,
        hwid=device_id,
    )
    HWIDS.claim(device_id, token)
    payload = verify_license(LICENSE_SECRET, token)
    body = _activation_payload(token, payload, device_id)
    body["trial_days"] = ttl
    logger.info("trial: выдан на %d дн., device=%s", ttl, device)
    return jsonify(body)


@app.post("/api/admin/issue")
def api_admin_issue() -> tuple[Response, int] | Response:
    """Ручная выдача лицензии: поддержка, бот и тесты без админки."""
    if not ADMIN_TOKEN and not BOT_TOKEN:
        return jsonify({"error": "not found"}), 404
    if not _staff_authorized():
        return jsonify({"error": "forbidden"}), 403
    return _issue_license_response()


@app.post("/api/bot/issue")
def api_bot_issue() -> tuple[Response, int] | Response:
    """Тот же выпуск лицензии, но только по токену бота (X-Bot-Token)."""
    if not BOT_TOKEN:
        return jsonify({"error": "not found"}), 404
    if not secrets.compare_digest(
        request.headers.get("X-Bot-Token", ""), BOT_TOKEN
    ):
        return jsonify({"error": "forbidden"}), 403
    return _issue_license_response()


def _revoke_license_response() -> tuple[Response, int] | Response:
    data = request.get_json(silent=True) or {}
    token = str(data.get("token") or data.get("license") or "").strip()
    if not lookalike(token):
        return jsonify({"error": "invalid token"}), 400
    try:
        expires_at = int(data.get("exp") or 0)
    except (TypeError, ValueError):
        expires_at = 0
    REVOCATIONS.revoke(token, expires_at=expires_at)
    # В ответе и логах нет ни токена, ни его префикса.
    return jsonify({"status": "revoked"})


@app.post("/api/admin/revoke")
def api_admin_revoke() -> tuple[Response, int] | Response:
    """Отзыв лицензии (возврат, кража, ручная блокировка поддержкой)."""
    if not ADMIN_TOKEN and not BOT_TOKEN:
        return jsonify({"error": "not found"}), 404
    if not _staff_authorized():
        return jsonify({"error": "forbidden"}), 403
    return _revoke_license_response()


@app.post("/api/bot/revoke")
def api_bot_revoke() -> tuple[Response, int] | Response:
    """Тот же отзыв по токену бота — используется платёжным воркером."""
    if not BOT_TOKEN:
        return jsonify({"error": "not found"}), 404
    if not secrets.compare_digest(request.headers.get("X-Bot-Token", ""), BOT_TOKEN):
        return jsonify({"error": "forbidden"}), 403
    return _revoke_license_response()


@app.post("/api/admin/channel-pin")
def api_admin_channel_pin() -> tuple[Response, int] | Response:
    """Закрепить пост официального канала (только для администраторов).

    Нужен для случаев, когда закрепить сообщение нельзя из мобильного
    приложения. Пробуем несколько message_id: служебные сообщения Telegram
    закреплять не даёт, поэтому первый успешный вызов — нужный пост.
    """
    if not BOT_TOKEN:
        return jsonify({"error": "not found"}), 404
    if not _staff_authorized():
        return jsonify({"error": "forbidden"}), 403

    data = _request_payload() or {}
    chat_id = str(
        data.get("chat_id")
        or os.getenv("REQUIRED_CHANNEL_ID", "").strip()
        or "@taskovpn_official"
    )
    raw_ids = data.get("message_ids") or [4, 5, 6, 3, 2, 1]
    if isinstance(raw_ids, (int, str)):
        raw_ids = [raw_ids]
    tried: list[int] = []
    for raw in raw_ids:
        try:
            message_id = int(raw)
        except (TypeError, ValueError):
            continue
        tried.append(message_id)
        response = _telegram_call(
            "pinChatMessage",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "disable_notification": True,
            },
        )
        if response is not None and response.get("ok"):
            logger.info("канал закреплён: message_id=%s", message_id)
            return jsonify({"ok": True, "message_id": message_id})
    return jsonify({"ok": False, "tried": tried}), 404


#: Методы Bot API, доступные локальному MCP-серверу через воркер.
TELEGRAM_ADMIN_METHODS = frozenset(
    {
        "getChat",
        "getChatMember",
        "getChatMemberCount",
        "getChatAdministrators",
        "sendMessage",
        "sendPhoto",
        "sendDocument",
        "editMessageText",
        "deleteMessage",
        "pinChatMessage",
        "unpinChatMessage",
        "setChatTitle",
        "setChatDescription",
        "answerCallbackQuery",
    }
)


@app.post("/api/admin/telegram")
def api_admin_telegram() -> tuple[Response, int] | Response:
    """Управление каналом и ботом через Bot API с компьютера (только админы).

    Прямые запросы к api.telegram.org с рабочего ПК недоступны, поэтому вызовы
    идут со стороны воркера. Список методов ограничен, токен и ответ не
    логируются. Используется локальным MCP-сервером `scripts/telegram_bot_mcp.py`.
    """
    if not BOT_TOKEN:
        return jsonify({"error": "not found"}), 404
    if not _staff_authorized():
        return jsonify({"error": "forbidden"}), 403

    data = _request_payload() or {}
    method = str(data.get("method") or "").strip()
    if method not in TELEGRAM_ADMIN_METHODS:
        return jsonify({"error": "method not allowed"}), 400
    params = data.get("params") or {}
    if not isinstance(params, dict):
        return jsonify({"error": "invalid params"}), 400
    if not params.get("chat_id"):
        params["chat_id"] = (
            os.getenv("REQUIRED_CHANNEL_ID", "").strip() or "@taskovpn_official"
        )

    result = _telegram_call(method, params)
    if result is None:
        return jsonify({"error": "telegram call failed"}), 502
    payload = result.get("result")
    if not isinstance(payload, (dict, list, str, int, bool)) or payload is None:
        payload = {"ok": True}
    return jsonify({"ok": True, "method": method, "result": payload})


def _telegram_call(method: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Вызов Bot API из воркера. Токен и URL никуда не логируются."""
    if not BOT_TOKEN:
        return None
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
            json=payload,
            timeout=30,
        )
        body = response.json()
    except Exception as exc:
        logger.warning("Telegram %s недоступен: %s", method, type(exc).__name__)
        return None
    if not isinstance(body, dict) or not body.get("ok"):
        logger.info("Telegram %s вернул ошибку", method)
        return None
    return body


def _staff_authorized() -> bool:
    admin = request.headers.get("X-Admin-Token", "")
    if ADMIN_TOKEN and secrets.compare_digest(admin, ADMIN_TOKEN):
        return True
    bot = request.headers.get("X-Bot-Token", "")
    return bool(BOT_TOKEN) and secrets.compare_digest(bot, BOT_TOKEN)


def _issue_license_response() -> tuple[Response, int] | Response:
    if not LICENSE_SECRET:
        return jsonify({"error": "проверка лицензий не настроена"}), 503

    data = _request_payload()
    plan_id = str(data.get("plan") or "m1").strip()
    plan = plan_by_id(plan_id)
    if plan is None:
        return jsonify({"error": "unknown plan"}), 400
    device = str(data.get("device") or DEVICE_ANDROID).strip().lower()
    if device not in VALID_DEVICES:
        return jsonify({"error": "unsupported device"}), 400
    # Бонусные дни от промокодов и рефералов выдаёт воркер: бот не имеет
    # LICENSE_SECRET и не может изменить уже подписанную лицензию.
    try:
        extra_days = max(0, min(365, int(data.get("extra_days") or 0)))
    except (TypeError, ValueError):
        extra_days = 0
    device_id = str(data.get("device_id") or "").strip()
    if device_id and not DEVICE_ID_RE.fullmatch(device_id):
        return jsonify({"error": "device_id is invalid"}), 400

    token = issue_license(
        LICENSE_SECRET,
        sub=secrets.token_hex(8),
        plan=str(plan["id"]),
        device=device,
        days=int(plan["days"]) + extra_days,
        hwid=device_id or None,
    )
    if device_id:
        HWIDS.claim(device_id, token)
    payload = verify_license(LICENSE_SECRET, token)
    return jsonify(_activation_payload(token, payload, device_id))


# ------------------------------------------------------------------ Telegram


def _telegram_proxy_url(server: Any, port: Any, secret: Any) -> str:
    return (
        "tg://proxy?server="
        + quote(str(server), safe="")
        + f"&port={int(port)}&secret="
        + quote(str(secret), safe="")
    )


_TG_HEX_SECRET_RE = re.compile(r"^[0-9a-fA-F]{16,128}$")
_TG_B64_SECRET_RE = re.compile(r"^[A-Za-z0-9+/_-]{16,92}={0,2}$")


def _telegram_secret_valid(secret: str) -> bool:
    """Telegram accepts long FakeTLS hex secrets and 16/32-byte base64 secrets."""
    value = secret.strip()
    if _TG_HEX_SECRET_RE.fullmatch(value):
        return True
    if not _TG_B64_SECRET_RE.fullmatch(value):
        return False
    for candidate in (value, value.replace("-", "+").replace("_", "/")):
        padded = candidate + "=" * (-len(candidate) % 4)
        try:
            decoded = base64.b64decode(padded, validate=True)
        except (binascii.Error, ValueError):
            continue
        if len(decoded) in (16, 32):
            return True
    return False


def _parse_telegram_proxy_link(raw: Any) -> dict[str, Any] | None:
    """Parse `tg://proxy?…` and `https://t.me/proxy?…` strings from public lists."""
    text = str(raw or "").strip()
    if not text or text.startswith("#"):
        return None
    parts = urlsplit(text)
    if parts.scheme == "tg":
        if parts.netloc.lower() != "proxy" and parts.path.strip("/").lower() != "proxy":
            return None
    elif parts.scheme in {"http", "https"}:
        if parts.netloc.lower() not in {"t.me", "www.t.me", "telegram.me"}:
            return None
        if parts.path.strip("/").lower() != "proxy":
            return None
    else:
        return None
    query = parse_qs(parts.query, keep_blank_values=False)
    return {
        "server": (query.get("server") or query.get("host") or [""])[0].strip(),
        "port": (query.get("port") or ["0"])[0].strip(),
        "secret": (query.get("secret") or [""])[0].strip(),
    }


def _normalise_telegram_proxy(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str):
        raw = _parse_telegram_proxy_link(raw)
    if not isinstance(raw, dict):
        return None
    status = str(raw.get("status") or "up").strip().lower()
    if status in {"down", "dead", "failed", "inactive", "invalid", "unknown"}:
        return None
    server = str(raw.get("server") or raw.get("host") or "").strip()
    secret = str(raw.get("secret") or "").strip()
    if not secret:
        linked = _parse_telegram_proxy_link(raw.get("connect_url"))
        if linked is None:
            return None
        server = server or linked["server"]
        secret = linked["secret"]
        port_value: Any = linked["port"]
    else:
        port_value = raw.get("port") or 0
    if not server or len(server) > 253:
        return None
    if any(ch.isspace() or ord(ch) < 33 for ch in server):
        return None
    try:
        port = int(port_value)
    except (TypeError, ValueError):
        return None
    if not (1 <= port <= 65535) or not _telegram_secret_valid(secret):
        return None
    return {
        "server": server,
        "port": port,
        "secret": secret,
        "ours": bool(raw.get("ours")),
        "url": _telegram_proxy_url(server, port, secret),
    }


def _fetch_telegram_source(source: str) -> list[Any]:
    """Read one public catalogue; only counts are ever logged."""
    response = requests.get(
        source,
        timeout=8,
        headers={
            "User-Agent": "shieldvpn-worker/1.0",
            "Accept": "application/json, text/plain, */*",
        },
    )
    response.raise_for_status()
    text = response.text[:2_000_000]
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        payload = json.loads(stripped)
        if isinstance(payload, dict):
            for key in ("proxies", "items", "data"):
                if isinstance(payload.get(key), list):
                    return payload[key]
            return []
        return payload if isinstance(payload, list) else []
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", "//"))
    ]


def _fetch_telegram_proxies() -> list[dict[str, Any]]:
    raw_by_source: dict[str, list[Any]] = {}
    workers = min(4, max(1, len(TELEGRAM_PROXY_SOURCES)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_fetch_telegram_source, source): source
            for source in TELEGRAM_PROXY_SOURCES
        }
        for future in as_completed(futures):
            source = futures[future]
            try:
                raw_by_source[source] = future.result() or []
            except Exception as exc:  # один упавший каталог не роняет остальные
                logger.warning(
                    "telegram proxy source unavailable (%s): %s",
                    urlsplit(source).netloc,
                    type(exc).__name__,
                )
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    # Порядок источников стабилен: проверенные каталоги идут раньше остальных.
    for source in TELEGRAM_PROXY_SOURCES:
        for entry in raw_by_source.get(source, []):
            item = _normalise_telegram_proxy(entry)
            if item is None:
                continue
            key = (item["server"].lower(), item["port"], item["secret"])
            if key in seen:
                continue
            seen.add(key)
            items.append(item)
    # Свои домены первыми, но оставляем место для внешних каталогов.
    items.sort(
        key=lambda item: (
            0 if item["ours"] else 1,
            0 if item["port"] in (443, 8443) else 1,
            item["server"].lower(),
        )
    )
    ours = [item for item in items if item["ours"]]
    external = [item for item in items if not item["ours"]]
    return (ours[:4] + external)[:TELEGRAM_PROXY_LIMIT]


def _telegram_proxies() -> list[dict[str, Any]]:
    now = time.monotonic()
    with _TELEGRAM_PROXY_LOCK:
        cached = _TELEGRAM_PROXY_CACHE
        if cached["items"] and now - float(cached["at"]) < TELEGRAM_PROXY_TTL:
            return list(cached["items"])
        try:
            items = _fetch_telegram_proxies()
        except Exception as exc:  # сеть каталога не должна ломать приложение
            logger.warning("telegram proxies unavailable: %s", type(exc).__name__)
            items = []
        if not items:
            items = [
                item
                for item in (
                    _normalise_telegram_proxy(raw)
                    for raw in TELEGRAM_PROXY_FALLBACK
                )
                if item is not None
            ]
        if items:
            _TELEGRAM_PROXY_CACHE.update({"at": now, "items": items})
        else:
            items = list(cached["items"])
        return list(items)


@app.get("/api/telegram/proxies")
def api_telegram_proxies() -> Response:
    items = _telegram_proxies()
    response = jsonify({"count": len(items), "proxies": items})
    response.headers["Cache-Control"] = "public, max-age=300"
    return response



@app.get("/activate/<token>")
def activate_page(token: str) -> Response:
    if not LICENSE_SECRET:
        return Response(
            _activate_error_html("Сервис активации не настроен."),
            status=503,
            mimetype="text/html",
        )
    payload = _verify_license_or_none(token)
    if payload is None:
        return Response(
            _activate_error_html(APP_ERROR_TEXT["invalid"]),
            status=403,
            mimetype="text/html",
        )
    return Response(
        _activate_html(
            token, _activation_payload(token, payload, _request_device_id())
        ),
        mimetype="text/html",
    )


@app.errorhandler(404)
def not_found(_error: Exception) -> tuple[Response, int]:
    return jsonify({"error": "not found"}), 404


@app.errorhandler(405)
def method_not_allowed(_error: Exception) -> tuple[Response, int]:
    return jsonify({"error": "method not allowed"}), 405


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)
