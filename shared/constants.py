# -*- coding: utf-8 -*-
"""Единые константы протокола и тарифов для воркера, бота и агрегатора.

Раньше одни и те же параметры фрагментации и цены копировались в три пакета и
расходились при правках.Caller добавляет корень репозитория в sys.path перед импортом.
"""

from __future__ import annotations

import math

VISION_FLOW = "xtls-rprx-vision"
DEFAULT_FINGERPRINT = "firefox"

FRAGMENT_KEYS = {
    "fragment",
    "fragmentpackets",
    "fragmentlength",
    "fragmentinterval",
    "fragmentmaxsplit",
}

# INCY читает фрагментацию из отдельных query-параметров.
INCY_FRAGMENT_PARAMS = (
    ("fragmentPackets", "tlshello"),
    ("fragmentLength", "100-200"),
    ("fragmentInterval", "10-20"),
)

# Happ читает один параметр: length,interval,packets[,maxSplit].
HAPP_FRAGMENT_PARAMS = (
    ("fragment", "100-200,10-20,tlshello"),
)

TCP_FRAGMENT = {
    "packets": "tlshello",
    "length": "100-200",
    "interval": "10-20",
}

PANEL_HOSTS = (
    "taskovpn-edge.tabasaranbusinessman.workers.dev",
    "taskovpn-edge.pages.dev",
    "taskovpn.duckdns.org",
    "185.156.73.23",
    "5.181.86.153",
)

PLAN_DEFAULTS = (
    {"id": "m1", "days": 30, "price_rub": 199, "title": "1 месяц"},
    {"id": "m3", "days": 90, "price_rub": 549, "title": "3 месяца"},
    {"id": "m6", "days": 180, "price_rub": 699, "title": "6 месяцев"},
    {"id": "m12", "days": 365, "price_rub": 1190, "title": "12 месяцев"},
)

STAR_RUB_RATE_DEFAULT = 1.75


def stars_for_rub(price_rub: int, rate: float = STAR_RUB_RATE_DEFAULT) -> int:
    return max(1, math.ceil(int(price_rub) / (rate if rate > 0 else STAR_RUB_RATE_DEFAULT)))


def fallback_plans(rate: float = STAR_RUB_RATE_DEFAULT) -> tuple[dict[str, object], ...]:
    """Тарифы для офлайн-режима бота, с ценами в Stars из одного источника."""
    return tuple(
        {**plan, "price_stars": stars_for_rub(int(plan["price_rub"]), rate)}
        for plan in PLAN_DEFAULTS
    )
