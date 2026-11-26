# -*- coding: utf-8 -*-
"""Валидаторы пользовательского ввода для бота (только stdlib).

Мини-версия `app/utils/validators.py` из remnawave-bedolaga: нам нужны
промокод, ограниченные целые числа и безопасный HTML, но не нужны email,
UUID и трафик из того проекта.
"""

from __future__ import annotations

import html
import re

PROMO_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")


def promo_code(value: object) -> str:
    code = str(value or "").strip().upper()
    return code if PROMO_RE.fullmatch(code) else ""


def bounded_int(value: object, low: int, high: int, default: int = 0) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def safe_html(value: object) -> str:
    return html.escape(str(value or ""))
