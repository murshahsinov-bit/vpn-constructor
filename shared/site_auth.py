# -*- coding: utf-8 -*-
"""Подписанный вход в веб-кабинет: одна формула для бота и воркера."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

TTL_SECONDS = 30 * 86400
_PREFIX = "taskovpn-site|"


def _signature(secret: str, payload: str) -> str:
    return hmac.new(
        f"{_PREFIX}{secret}".encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def make_site_auth(secret: str, user_id: int, now: int | None = None) -> str:
    expires = (now if now is not None else int(time.time())) + TTL_SECONDS
    payload = f"{int(user_id)}|{expires}"
    return f"{payload}|{_signature(secret, payload)}"


def verify_site_auth(secret: str, auth: str, now: int | None = None) -> int:
    """Возвращает user_id для корректной непросроченной ссылки, иначе 0."""
    if not secret or auth.count("|") != 2:
        return 0
    uid_raw, exp_raw, signature = auth.split("|", 2)
    try:
        uid, exp = int(uid_raw), int(exp_raw)
    except (TypeError, ValueError):
        return 0
    if uid <= 0 or exp < (now if now is not None else int(time.time())):
        return 0
    expected = _signature(secret, f"{uid}|{exp}")
    return uid if secrets.compare_digest(signature, expected) else 0
