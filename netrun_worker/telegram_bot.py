# -*- coding: utf-8 -*-
"""Telegram-бот продаж внутри воркера Netrun.

Отдельный процесс бота на тарифе Free невозможен: Netrun даёт один
проект, Bothost Free временно закрыт, Northflank просит карту. Поэтому бот
работает в том же Flask-процессе, что и воркер, и получает апдейты через
Telegram webhook. Входящий POST будит спящий сайт, поэтому long polling и
постоянно работающий контейнер не нужны.

Все обработчики сериализуются одним lock: Flask здесь запускается с
несколькими потоками, а состояние бота (processed/pending/SQLite) изначально
рассчитано на один поток.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

try:  # запуск как пакет: python -m netrun_worker.app
    from .plans import plans_payload
except ImportError:  # запуск как скрипт: python netrun_worker/app.py
    from plans import plans_payload  # type: ignore[no-redef]

logger = logging.getLogger("netrun-worker.telegram-bot")

_bot: Any | None = None
_lock = threading.RLock()
_last_background = 0.0
BACKGROUND_INTERVAL = 30.0


def configured() -> bool:
    return bool(os.getenv("BOT_TOKEN", "").strip())


def webhook_secret() -> str:
    """
    Секрет webhook-а выводится из BOT_TOKEN: его не надо отдельно хранить в
    переменных окружения и передавать через инструменты. Явное значение из env
    всё равно имеет приоритет (например, при смене токена без смены вебхука).
    """
    explicit = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if explicit:
        return explicit
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        return ""
    return hashlib.sha256(f"shieldvpn-tg-webhook|{token}".encode("utf-8")).hexdigest()[:32]


def valid_secret(value: str) -> bool:
    expected = webhook_secret()
    return bool(expected and value and secrets.compare_digest(value, expected))


def setup_key() -> str:
    """Ключ для одноразовой ручки setWebhook — тоже выводится из токена."""
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        return ""
    return hashlib.sha256(f"shieldvpn-setup|{token}".encode("utf-8")).hexdigest()[:20]


def valid_setup_key(value: str) -> bool:
    expected = setup_key()
    return bool(expected and value and secrets.compare_digest(value, expected))


def set_webhook() -> tuple[int, dict[str, Any]]:
    """Вызывается снаружи через /telegram/setup/<key>: отсюда Telegram доступен."""
    token = os.getenv("BOT_TOKEN", "").strip()
    secret = webhook_secret()
    if not token or not secret:
        return 503, {"error": "bot is not configured"}
    payload = json.dumps(
        {
            "url": "https://vpn-auth.de1.netrun.io/telegram/webhook",
            "secret_token": secret,
            "allowed_updates": ["message", "callback_query", "pre_checkout_query"],
            "drop_pending_updates": True,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/setWebhook",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        # В тексте ошибки может быть URL с токеном — наружу только тип.
        logger.error("setWebhook: сетевая ошибка %s", type(exc).__name__)
        return 502, {"error": "telegram unavailable"}
    if not body.get("ok"):
        logger.error("setWebhook: ошибка %s", body.get("error_code", "?"))
        return 502, {"error": "telegram rejected webhook"}
    logger.info("Telegram webhook установлен")
    return 200, {"ok": True, "description": str(body.get("description") or "")[:200]}


def _adopt_plans(bot: Any) -> None:
    """Тарифы берём напрямую из воркера, без HTTP-запроса к самому себе."""
    try:
        payload = plans_payload()
        plans = [dict(plan) for plan in payload.get("plans", [])]  # type: ignore[union-attr]
        if plans:
            bot.plans = plans
        bot.trial_days = int(payload.get("trial_days") or bot.trial_days)  # type: ignore[union-attr]
        bot._plans_fetched_at = time.time()
    except Exception:
        logger.exception("не удалось загрузить тарифы для бота")


def get_bot() -> Any | None:
    """Ленивый singleton; при отсутствии billing_bot воркер работает без бота."""
    global _bot
    if _bot is not None:
        return _bot
    with _lock:
        if _bot is not None:
            return _bot
        if not configured():
            logger.warning("BOT_TOKEN не задан: Telegram-бот выключен")
            return None
        try:
            from billing_bot.handler import build_bot_from_env
        except ImportError as exc:
            logger.error("billing_bot недоступен: %s", exc)
            return None

        try:
            data_dir = Path(os.getenv("DATA_DIR") or "/app/data")
            data_dir.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("DATA_DIR", str(data_dir))
            bot = build_bot_from_env()
        except Exception:
            logger.exception("не удалось создать Telegram-бота")
            return None
        _adopt_plans(bot)
        _bot = bot
        logger.info("Telegram-бот готов к приёму webhook-апдейтов")
        return _bot


def _run_background(bot: Any) -> None:
    """Напоминания и опрос платёжных провайдеров — не на каждый апдейт."""
    global _last_background
    now = time.time()
    if now - _last_background < BACKGROUND_INTERVAL:
        return
    _last_background = now
    for name, call in (
        ("напоминания", bot.send_expiry_reminders),
        ("очередь платежей", bot._fulfill_pending),
        ("опрос провайдеров", bot.poll_provider_payments),
        ("сверка Stars", bot.reconcile_stars),
        ("бэкап DATA_DIR", bot._auto_backup),
    ):
        try:
            call()
        except Exception:
            logger.exception("фоновая задача бота «%s» не выполнилась", name)


def maybe_backup() -> None:
    """Периодический бэкап в webhook-режиме ( вызывается health-check'ом )."""
    if not configured():
        return
    with _lock:
        bot = get_bot()
        if bot is None:
            return
        try:
            bot._auto_backup()
        except Exception:
            logger.exception("периодический бэкап DATA_DIR не выполнен")


def process_update(update: dict[str, Any]) -> bool:
    with _lock:
        bot = get_bot()
        if bot is None:
            return False
        try:
            bot.handle_update(update)
        except Exception:
            logger.exception("update %s не обработан", update.get("update_id"))
            return False
        try:
            _run_background(bot)
        except Exception:
            logger.exception("фоновые задачи бота не выполнены")
        return True


def process_payment_webhook(path: str, headers: Any, body: bytes) -> tuple[int, str]:
    """Провайдер повторит webhook, но короткий re-try снижает потерю платежа."""
    with _lock:
        bot = get_bot()
        if bot is None:
            return 503, '{"error":"bot not configured"}'
        last: tuple[int, str] = 503, '{"error":"bot busy"}'
        for attempt in range(3):
            try:
                status, payload = bot.handle_webhook(path, headers, body)
                last = int(status), str(payload)
                if last[0] < 500:
                    return last
            except Exception:
                logger.exception("webhook %s не обработан (попытка %s)", path, attempt + 1)
                last = 503, '{"error":"handler failed"}'
            if attempt < 2:
                time.sleep(0.2 * (attempt + 1))
        return last
