# -*- coding: utf-8 -*-
"""Маршруты Telegram-бота внутри воркера."""

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker
from netrun_worker import telegram_bot as tb


class FakeTelegramBot:
    def __init__(self):
        self.configured_value = True
        self.secret = "webhook-secret"
        self.updates = []
        self.webhooks = []

    def configured(self):
        return self.configured_value

    def valid_secret(self, value):
        return value == self.secret

    def process_update(self, update):
        self.updates.append(update)
        return True

    def process_payment_webhook(self, path, headers, body):
        self.webhooks.append((path, body))
        return (200, '{"status":"ok"}')

    def valid_setup_key(self, value):
        return value == "setup-key"

    def set_webhook(self):
        return (200, {"ok": True, "description": "Webhook was set"})


@pytest.fixture
def client(monkeypatch):
    fake = FakeTelegramBot()
    monkeypatch.setattr(worker, "telegram_bot", fake)
    return worker.app.test_client(), fake


def test_payment_webhook_retries_failed_handler(monkeypatch):
    class FlakyBot:
        def __init__(self):
            self.calls = 0

        def handle_webhook(self, path, headers, body):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporary")
            return (200, '{"status":"ok"}')

    flaky = FlakyBot()
    monkeypatch.setattr(tb, "get_bot", lambda: flaky)
    monkeypatch.setattr(tb.time, "sleep", lambda seconds: None)

    status, body = tb.process_payment_webhook("/webhook/platega/card", {}, b"{}")

    assert status == 200
    assert flaky.calls == 2


def test_telegram_webhook_requires_secret(client):
    http, _ = client
    response = http.post("/telegram/webhook", json={"update_id": 1})

    assert response.status_code == 403
    assert response.get_json()["error"] == "forbidden"


def test_telegram_webhook_accepts_update(client):
    http, fake = client
    payload = {"update_id": 42, "message": {"text": "/start"}}

    response = http.post(
        "/telegram/webhook",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": fake.secret},
    )

    assert response.status_code == 200
    assert response.get_json() == {"ok": True}
    assert fake.updates == [payload]


def test_telegram_webhook_rejects_non_json(client):
    http, fake = client
    response = http.post(
        "/telegram/webhook",
        data="not json",
        content_type="text/plain",
        headers={"X-Telegram-Bot-Api-Secret-Token": fake.secret},
    )

    assert response.status_code == 400


def test_telegram_webhook_reports_missing_bot(monkeypatch):
    monkeypatch.setattr(worker, "telegram_bot", None)
    http = worker.app.test_client()

    response = http.post("/telegram/webhook", json={"update_id": 1})

    assert response.status_code == 503


def test_setup_webhook_requires_key(client):
    http, _ = client
    response = http.post("/telegram/setup/wrong")

    assert response.status_code == 403


def test_setup_webhook_uses_worker_for_telegram_api(client):
    http, _ = client
    response = http.post("/telegram/setup/setup-key")

    assert response.status_code == 200
    assert response.get_json()["ok"] is True


@pytest.mark.parametrize(
    "path",
    (
        "/webhook/platega/card",
        "/webhook/platega/sbp",
        "/webhook/yookassa",
        "/webhook/sbp",
        "/webhook/cryptobot/abc",
    ),
)
def test_provider_webhooks_are_forwarded(client, path):
    http, fake = client
    response = http.post(path, data=b"raw-body", content_type="application/json")

    assert response.status_code == 200
    assert fake.webhooks[-1] == (path, b"raw-body")
