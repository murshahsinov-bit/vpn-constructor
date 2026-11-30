# -*- coding: utf-8 -*-
"""Регрессия сборки бота из env: WATA-готовность не должна падать."""

from __future__ import annotations

from pathlib import Path

import pytest

from billing_bot import handler

EDGE = "https://taskovpn-edge.tabasaranbusinessman.workers.dev"


def test_build_bot_from_env_uses_edge_and_survives_wata_check(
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
