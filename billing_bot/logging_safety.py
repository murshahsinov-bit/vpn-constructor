# -*- coding: utf-8 -*-
"""Безопасное логирование: секреты и лицензии никогда не попадают в логи.

Перенесено из remnawave-bedolaga-telegram-bot-main (`app/logging_safety.py`),
но без aiogram/httpx: здесь только stdlib и рекурсивный обход structurally
простых dict/list, которые приходят от Telegram и платёжных API.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_SECRET_KEY = re.compile(
    r"(authorization|api[_-]?key|token|password|secret|signature|x-bot-token|x-admin-token)",
    re.I,
)
_LICENSE = re.compile(r"SVS1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_TOKEN_QUERY = re.compile(r"([?&](?:token|access_token|secret)=)[^&\s]+", re.I)
_SECRET_WEBHOOK_PATH = re.compile(r"(/webhook/cryptobot/)[^/?#]+", re.I)


def safe_text(value: Any) -> str:
    text = str(value)
    text = _LICENSE.sub("SVS1.<redacted>", text)
    text = _TOKEN_QUERY.sub(r"\1<redacted>", text)
    return text


def safe_webhook_path(value: Any) -> str:
    """Путь вебхука без секретного хвоста CryptoBot."""
    return _SECRET_WEBHOOK_PATH.sub(r"\1<redacted>", safe_text(value))


def safe_value(value: Any, depth: int = 0) -> Any:
    """Рекурсивно заменяет значения секретных полей на `<redacted>`."""
    if depth > 8:
        return "<truncated>"
    if isinstance(value, Mapping):
        return {
            str(key): ("<redacted>" if _SECRET_KEY.search(str(key)) else safe_value(item, depth + 1))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [safe_value(item, depth + 1) for item in value]
    if isinstance(value, str):
        return safe_text(value)
    return value


def safe_exception(exc: BaseException) -> str:
    """Короткая строка для логов: тип + очищенное сообщение."""
    return f"{type(exc).__name__}: {safe_text(exc)}"
