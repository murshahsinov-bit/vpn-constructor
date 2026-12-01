# -*- coding: utf-8 -*-
"""Регрессия сборки бота из env: Platega-готовность не должна падать."""

from __future__ import annotations

from pathlib import Path

import pytest

from billing_bot import handler

EDGE = "https://taskovpn-edge.tabasaranbusinessman.workers.dev"


def test_build_bot_from_env_uses_edge_and_survives_payment_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Фиктивный токен: проверяем только отсутствие NameError и базовый URL."""
    monkeypatch.setenv("BOT_TOKEN", "unit-test-token")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PAYMENTS_FILE", str(tmp_path / "payments.json"))
    monkeypatch.setenv("LICENSES_FILE", str(tmp_path / "licenses.json"))
    monkeypatch.setenv("PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("PAYMENTS_DB", str(tmp_path / "payments.sqlite3"))
    monkeypatch.delenv("SUBSCRIPTION_BASE_URL", raising=False)
    monkeypatch.delenv("BOT_SITE_URL", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)

    bot = handler.build_bot_from_env()

    assert bot.public_base_url == EDGE


def _set_platega_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, merchant_id: str, secret: str
) -> None:
    monkeypatch.setenv("BOT_TOKEN", "unit-test-token")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PAYMENTS_FILE", str(tmp_path / "payments.json"))
    monkeypatch.setenv("LICENSES_FILE", str(tmp_path / "licenses.json"))
    monkeypatch.setenv("PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("PAYMENTS_DB", str(tmp_path / "payments.sqlite3"))
    monkeypatch.setenv("PLATEGA_MERCHANT_ID", merchant_id)
    monkeypatch.setenv("PLATEGA_SECRET", secret)
    for key in ("SUBSCRIPTION_BASE_URL", "BOT_SITE_URL", "PUBLIC_BASE_URL"):
        monkeypatch.delenv(key, raising=False)


def test_platega_ready_requires_merchant_and_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """После выдачи боевых ключей Platega провайдер должен стать готовым."""
    _set_platega_env(monkeypatch, tmp_path, "12345", "unit-secret")

    bot = handler.build_bot_from_env()

    assert bot._webhook_config["platega_merchant_id"] == "12345"
    assert bot._webhook_config["platega_secret"] == "unit-secret"
    assert bot.providers["platega_card"].configured() is True
    assert bot.providers["platega_sbp"].configured() is True


def test_platega_not_ready_without_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _set_platega_env(monkeypatch, tmp_path, "", "")

    bot = handler.build_bot_from_env()

    assert bot.providers["platega_card"].configured() is False
    assert bot.providers["platega_sbp"].configured() is False
