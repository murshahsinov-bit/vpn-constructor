# -*- coding: utf-8 -*-
"""Тарифы TASKO VPN в рублях и их эквивалент в Telegram Stars."""

from __future__ import annotations

import os
import sys
from pathlib import Path

for _root in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if (_root / "shared" / "constants.py").is_file() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
from shared.constants import PLAN_DEFAULTS, STAR_RUB_RATE_DEFAULT
from shared.constants import stars_for_rub as shared_stars_for_rub

CURRENCY = "RUB"

#: Сколько рублей стоит один Telegram Star при отображении цены.
#: Курс меняется, поэтому вынесен в env.

#: Тарифы заметно ниже среднерыночных: месяц дешевле медианы 901 ₽,
#: год — дешевле средней годовой цены 313 ₽ в месяц (данные на 27.11.2026).
PLANS: tuple[dict[str, object], ...] = tuple(dict(plan) for plan in PLAN_DEFAULTS)

PLAN_IDS = {str(plan["id"]) for plan in PLANS}


def star_rate() -> float:
    raw = os.getenv("STAR_RUB_RATE", "").strip()
    try:
        rate = float(raw)
    except (TypeError, ValueError):
        return STAR_RUB_RATE_DEFAULT
    return rate if rate > 0 else STAR_RUB_RATE_DEFAULT


def stars_for_rub(price_rub: int) -> int:
    """Цена в Stars: округляем вверх, минимум 1 звезда."""
    return shared_stars_for_rub(int(price_rub), star_rate())


def trial_days() -> int:
    raw = os.getenv("TRIAL_DAYS", "").strip()
    try:
        days = int(raw)
    except (TypeError, ValueError):
        return 3
    return min(max(days, 1), 14)


def plan_by_id(plan_id: str) -> dict[str, object] | None:
    for plan in PLANS:
        if plan["id"] == plan_id:
            return plan
    return None


def plans_payload() -> dict[str, object]:
    return {
        "currency": CURRENCY,
        "trial_days": trial_days(),
        "star_rub_rate": star_rate(),
        "plans": [
            {
                **plan,
                "price_stars": stars_for_rub(int(plan["price_rub"])),
            }
            for plan in PLANS
        ],
    }
