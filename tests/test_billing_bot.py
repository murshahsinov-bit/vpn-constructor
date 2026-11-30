# -*- coding: utf-8 -*-
import base64
import hashlib
import hmac
import json
from types import SimpleNamespace

import pytest

from billing_bot import core, payments
from billing_bot.handler import BillingBot, TelegramError
from billing_bot.worker_client import WorkerError

PLANS = [
    {"id": "m1", "days": 30, "price_rub": 199, "title": "1 месяц", "price_stars": 114},
    {"id": "m3", "days": 90, "price_rub": 549, "title": "3 месяца", "price_stars": 314},
    {"id": "m6", "days": 180, "price_rub": 699, "title": "6 месяцев", "price_stars": 400},
    {"id": "m12", "days": 365, "price_rub": 1190, "title": "12 месяцев", "price_stars": 680},
]

TOKEN = "SVS1.eyJleHAiOjF9.c2ln"


def test_start_text_lists_every_plan_and_trial():
    text = core.start_text(PLANS, 3)

    assert "TASKO VPN" in text
    assert "3 дня" in text
    for plan in PLANS:
        assert plan["title"] in text
        assert f"{plan['price_rub']} ₽" in text


def test_keyboards_route_by_device_and_plan():
    devices = core.device_keyboard("trial")["inline_keyboard"][0]

    assert devices[0]["callback_data"] == "trial:android"
    assert devices[1]["callback_data"] == "trial:ios"

    plans = core.plans_keyboard("ios", PLANS)["inline_keyboard"]
    assert plans[0][0]["callback_data"] == "plan:m1:ios"
    assert "114 ⭐" in plans[0][0]["text"]
    assert plans[-1][0]["callback_data"] == "buy:pick"


def test_callback_parsing_rejects_garbage():
    assert core.parse_callback("trial:android") == ("trial", "android")
    assert core.parse_callback("plan:m1:ios") is None
    assert core.parse_callback("trial") is None
    assert core.parse_plan_callback("plan:m1:ios") == ("m1", "ios")
    assert core.parse_plan_callback("plan:m1:windows") is None
    assert core.parse_callback("unknown:value") is None


def test_payment_payload_roundtrip_and_validation():
    payload = core.payment_payload("m3", "ios", 42)

    assert payload == "v1|m3|ios|42"
    assert core.parse_payment_payload(payload) == ("m3", "ios", 42)
    assert core.parse_payment_payload("v2|m3|ios|42") is None
    assert core.parse_payment_payload("v1|m3|windows|42") is None
    assert core.parse_payment_payload("v1|m3|ios|abc") is None
    assert core.parse_payment_payload("") is None


def test_license_text_differs_for_android_and_ios():
    android = core.license_text(
        "android", TOKEN, "https://example.test", "2026-12-01", 30, "happ", "incy"
    )
    ios = core.license_text(
        "ios", TOKEN, "https://example.test", "2026-12-01", 30, "happ", "incy"
    )

    assert "/activate/" in android
    assert "/sub/incy.txt?token=" in android
    assert "/sub/incy.txt?token=" in ios
    assert "только INCY" in ios
    assert "Auto + список стран" in ios
    assert "Happ" not in ios


def test_incy_subscription_carries_operator_plmn():
    url = core.subscription_url("https://example.test", TOKEN, "ios", "incy", "250 01")

    assert url.endswith("&operator=250-01")
    assert "&operator=" not in core.subscription_url(
        "https://example.test", TOKEN, "ios", "incy", "мусор"
    )
    text = core.license_text(
        "ios", TOKEN, "https://example.test", "2026-12-01", 30, "happ", "incy",
        operator_plmn="250-99",
    )
    assert "&operator=250-99" in text
    assert "Билайн" in text


def test_operator_keyboard_exposes_callbacks():
    keyboard = core.operator_keyboard("250-01")
    callbacks = [
        button["callback_data"]
        for row in keyboard["inline_keyboard"]
        for button in row
    ]

    assert "wl:250-01" in callbacks
    assert "wl:250-02" in callbacks
    assert "wl:off" in callbacks
    assert "✓ МТС" in keyboard["inline_keyboard"][0][0]["text"]


# --------------------------------------------------------------------- handler


class FakeWorker:
    def __init__(self) -> None:
        self.trial_calls: list[tuple[str, str]] = []
        self.issue_calls: list[tuple[str, str]] = []
        self.issue_extras: list[int] = []
        self.revoke_calls: list[str] = []
        self.license_calls: list[str] = []
        self.trial_error: WorkerError | None = None
        self.issue_error: WorkerError | None = None
        self.issue_fail_times = 0
        self.license_days = 30
        self.license_error: WorkerError | None = None

    def plans(self):
        return {"currency": "RUB", "trial_days": 3, "plans": PLANS}

    def trial(self, device, device_id):
        self.trial_calls.append((device, device_id))
        if self.trial_error:
            raise self.trial_error
        return _activation("trial", device)

    def issue(self, plan_id, device, extra_days=0):
        self.issue_calls.append((plan_id, device))
        self.issue_extras.append(int(extra_days or 0))
        if self.issue_error:
            raise self.issue_error
        if self.issue_fail_times:
            self.issue_fail_times -= 1
            raise WorkerError("worker is starting", status=503)
        return _activation(plan_id, device)

    def revoke(self, token):
        self.revoke_calls.append(token)
        return {"revoked": True}

    def license_info(self, token):
        self.license_calls.append(token)
        if self.license_error:
            raise self.license_error
        return {**_activation("m1", "android"), "days_left": self.license_days}


def _activation(plan: str, device: str) -> dict:
    return {
        "valid": True,
        "plan": plan,
        "device": device,
        "expires_on": "2026-12-19",
        "days_left": 30,
        "subscription_url": f"https://example.test/sub/auto_happ.txt?token={TOKEN}",
        "ios_url": f"https://example.test/sub/incy.txt?token={TOKEN}",
    }


class RecordingBot(BillingBot):
    def __init__(self, worker: FakeWorker, tmp_path, **kwargs) -> None:
        apk = tmp_path / "TaskoVPN.apk"
        apk.write_bytes(b"fake-apk")
        super().__init__(
            token="123:abc",
            worker=worker,  # type: ignore[arg-type]
            public_base_url="https://example.test",
            apk_path=apk,
            happ_url="https://happ.su",
            incy_url="https://incy.app",
            processed_path=tmp_path / "payments.json",
            **kwargs,
        )
        self.sent: list[tuple[int, str, dict | None]] = []
        self.documents: list[tuple[int, str, dict | None]] = []
        self.document_types: list[str | None] = []
        self.file_id_sends: list[tuple[int, str, str]] = []
        self.photo_sends: list[tuple[int, str, str, dict | None]] = []
        self.other: list[tuple[str, dict]] = []
        self.member_checks: list[dict] = []
        self.chat_member_status = "member"
        self.chat_member_error: Exception | None = None

    def api(self, method, payload):
        if method == "getChatMember":
            self.member_checks.append(payload)
            if self.chat_member_error is not None:
                raise self.chat_member_error
            return {
                "status": self.chat_member_status,
                "is_member": self.chat_member_status in ("member", "restricted"),
            }
        if method == "sendMessage":
            self.sent.append((payload["chat_id"], payload["text"], payload.get("reply_markup")))
            return {"message_id": 1}
        if method == "editMessageText":
            self.sent.append((payload["chat_id"], payload["text"], payload.get("reply_markup")))
            return True
        self.other.append((method, payload))
        return True

    def api_document(self, chat_id, path, caption, keyboard=None, content_type=None):
        self.documents.append((chat_id, caption, keyboard))
        self.document_types.append(content_type)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        return f"fileid-{digest}"

    def api_document_file_id(self, chat_id, file_id, caption, keyboard=None):
        self.file_id_sends.append((chat_id, file_id, caption))
        return None

    def api_photo(self, chat_id, path, caption, keyboard=None):
        # В тестах фото заменяется записью в историю: caption — тот же текст,
        # что увидит пользователь, поэтому старые проверки bot.sent работают.
        self.photo_sends.append((chat_id, path.name, caption, keyboard))
        self.sent.append((chat_id, caption, keyboard))
        return None

    def texts(self) -> str:
        return "\n".join(text for _chat, text, _kb in self.sent)


def message_update(text: str, chat_id: int = 7, user_id: int = 42) -> dict:
    return {
        "message": {
            "message_id": 10,
            "chat": {"id": chat_id},
            "from": {"id": user_id},
            "text": text,
        }
    }


def callback_update(data: str, chat_id: int = 7, user_id: int = 42) -> dict:
    return {
        "callback_query": {
            "id": "cb-1",
            "from": {"id": user_id},
            "data": data,
            "message": {"message_id": 10, "chat": {"id": chat_id}},
        }
    }


def test_start_shows_menu_without_network(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update("/start"))

    assert "тарифы" in bot.texts().lower() or "Тарифы" in bot.texts()
    assert bot.sent[0][2] is not None


def test_operator_callback_rewrites_license_link(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)
    bot._licenses["42"] = {
        "token": TOKEN,
        "device": "ios",
        "expires_on": "2026-12-19",
        "days_left": 30,
        "plan": "m1",
        "issued_at": 0,
    }

    bot.handle_update(callback_update("wl:250-01"))

    assert bot._licenses["42"]["operator"] == "250-01"
    assert "&operator=250-01" in bot.texts()
    assert "МТС" in bot.texts()


def gated_bot(tmp_path, status: str = "member") -> RecordingBot:
    bot = RecordingBot(FakeWorker(), tmp_path)
    bot.required_channel_id = "@taskovpn_official"
    bot.chat_member_status = status
    return bot


def test_channel_gate_blocks_start_until_subscribed(tmp_path):
    bot = gated_bot(tmp_path, status="left")

    bot.handle_update(message_update("/start"))

    assert "Подпишитесь" in bot.texts()
    markup = bot.sent[0][2]
    buttons = [button for row in markup["inline_keyboard"] for button in row]
    assert any(button.get("callback_data") == "sub:check" for button in buttons)
    assert any(button.get("url") == "https://t.me/taskovpn_official" for button in buttons)

    bot.chat_member_status = "member"
    bot.sent.clear()
    bot.handle_update(message_update("/start"))

    assert "тарифы" in bot.texts().lower()


def test_channel_gate_allows_admin_without_subscription(tmp_path):
    bot = gated_bot(tmp_path, status="left")
    bot.admin_telegram_id = 42

    bot.handle_update(message_update("/start"))

    assert "тарифы" in bot.texts().lower()
    assert not bot.member_checks


def test_channel_gate_fails_open_when_channel_not_configured(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)
    bot.chat_member_status = "left"

    bot.handle_update(message_update("/start"))

    assert "тарифы" in bot.texts().lower()
    assert not bot.member_checks


def test_channel_gate_fails_open_on_telegram_error(tmp_path):
    bot = gated_bot(tmp_path, status="left")
    bot.chat_member_error = TelegramError("getChatMember: HTTP 500")

    bot.handle_update(message_update("/start"))

    assert "тарифы" in bot.texts().lower()


def test_sub_check_confirms_subscription_and_returns_to_menu(tmp_path):
    bot = gated_bot(tmp_path, status="left")

    bot.handle_update(message_update("/start"))
    bot.chat_member_status = "member"
    bot.sent.clear()
    bot.member_checks.clear()
    bot.handle_update(callback_update("sub:check"))

    assert "Подписка подтверждена" in bot.texts()
    assert "тарифы" in bot.texts().lower()
    assert len(bot.member_checks) == 1


def test_trial_issues_license_once_per_telegram_account(tmp_path):
    worker = FakeWorker()
    bot = RecordingBot(worker, tmp_path)

    bot.handle_update(callback_update("trial:android"))

    assert worker.trial_calls == [("android", "tg-42-android")]
    assert "/activate/" in bot.texts()

    worker.trial_error = WorkerError("trial_already_used", status=409)
    bot.handle_update(callback_update("trial:android"))
    assert "уже использован" in bot.texts()


def test_plan_opens_all_payment_methods(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("plan:m3:ios"))

    markup = bot.sent[-1][2]
    callbacks = [button["callback_data"] for row in markup["inline_keyboard"] for button in row]
    assert callbacks == [
        "pay:wata:m3:ios",
        "pay:wata_sbp:m3:ios",
        "pay:stars:m3:ios",
        "pay:crypto:m3:ios",
        "buy:pick",
    ]
    assert not any(method == "sendInvoice" for method, _ in bot.other)


def test_stars_method_sends_invoice(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("pay:stars:m3:ios"))

    invoice = next(payload for method, payload in bot.other if method == "sendInvoice")
    assert invoice["currency"] == "XTR"
    assert invoice["prices"] == [{"label": "3 месяца", "amount": 314}]
    assert invoice["payload"].startswith("v1|m3|ios|7||invoice-7-m3-")


def test_unconfigured_provider_offers_another_method(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("pay:sbp:m1:android"))

    assert "недоступен" in bot.texts()
    markup = bot.sent[-1][2]
    callbacks = [button["callback_data"] for row in markup["inline_keyboard"] for button in row]
    assert "pay:stars:m1:android" in callbacks


def test_pre_checkout_accepts_known_plan_only(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(
        {"pre_checkout_query": {"id": "q1", "invoice_payload": "v1|m1:android|android|7"}}
    )
    bot.handle_update(
        {"pre_checkout_query": {"id": "q2", "invoice_payload": "v1|m1|android|7"}}
    )

    answers = [payload for method, payload in bot.other if method == "answerPreCheckoutQuery"]
    assert answers[0]["ok"] is False
    assert answers[1]["ok"] is True


def test_successful_payment_issues_license_idempotently(tmp_path):
    worker = FakeWorker()
    bot = RecordingBot(worker, tmp_path)
    update = {
        "message": {
            "chat": {"id": 7},
            "successful_payment": {
                "telegram_payment_charge_id": "charge-1",
                "invoice_payload": "v1|m12|android|7",
                "total_amount": 680,
                "currency": "XTR",
            },
        }
    }

    bot.handle_update(update)
    bot.handle_update(update)

    assert worker.issue_calls == [("m12", "android")]
    assert "/activate/" in bot.texts()
    saved = json.loads((tmp_path / "payments.json").read_text(encoding="utf-8"))
    assert saved == ["charge-1"]


def _stars_payment(invoice_id: str, amount: int = 680) -> dict:
    return {
        "message": {
            "chat": {"id": 7},
            "successful_payment": {
                "telegram_payment_charge_id": f"charge-{invoice_id}",
                "invoice_payload": f"v1|m12|android|7||{invoice_id}",
                "total_amount": amount,
                "currency": "XTR",
            },
        }
    }


def test_stars_invoice_must_have_matching_pending_row(tmp_path):
    worker = FakeWorker()
    bot = RecordingBot(worker, tmp_path)
    bot.handle_update(_stars_payment("invoice-7-m12-missing"))
    assert worker.issue_calls == []


def test_stars_invoice_binds_chat_plan_and_amount(tmp_path):
    invoice = "invoice-7-m12-1"
    worker = FakeWorker()
    bot = RecordingBot(worker, tmp_path)
    bot.store.create("stars", invoice, "m12", "android", 7, 42, "680", "XTR")

    bot.handle_update(_stars_payment(invoice))
    assert worker.issue_calls == [("m12", "android")]
    row = bot.store.find_by_external("stars", f"charge-{invoice}")
    assert row["status"] == "paid"
    assert row["license_token"] == TOKEN


def test_stars_rejects_foreign_invoice_and_wrong_amount(tmp_path):
    foreign = RecordingBot(FakeWorker(), tmp_path)
    foreign.store.create("stars", "invoice-42", "m12", "android", 42, 42, "680", "XTR")
    foreign.handle_update(_stars_payment("invoice-42"))
    assert foreign.worker.issue_calls == []

    wrong_dir = tmp_path / "wrong"
    wrong_dir.mkdir()
    wrong = RecordingBot(FakeWorker(), wrong_dir)
    wrong.store.create("stars", "invoice-7-m12-2", "m12", "android", 7, 42, "680", "XTR")
    wrong.handle_update(_stars_payment("invoice-7-m12-2", amount=1))
    assert wrong.worker.issue_calls == []


def test_license_message_lookup(tmp_path):
    worker = FakeWorker()
    bot = RecordingBot(worker, tmp_path)

    bot.handle_update(message_update(f"Вот моя ссылка https://example.test/activate/{TOKEN}"))

    assert worker.license_calls == [TOKEN]
    assert "Подписка активна" in bot.texts()


def test_stale_callback_is_still_executed(tmp_path):
    class StaleAnswerBot(RecordingBot):
        def api(self, method, payload):
            if method == "answerCallbackQuery":
                raise TelegramError("answerCallbackQuery: HTTP 400 QUERY_ID_INVALID")
            return super().api(method, payload)

    bot = StaleAnswerBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("trial:pick"))

    assert "Пробный период" in bot.texts()
    assert "Выберите устройство" in bot.texts()


def test_help_and_unknown_commands(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("help:ios"))
    assert "INCY" in bot.texts()
    assert "Happ" not in bot.texts()

    bot.handle_update(message_update("привет"))
    assert "/buy" in bot.texts()


class StoredBot(RecordingBot):
    def __init__(self, worker: FakeWorker, tmp_path, **kwargs) -> None:
        super().__init__(worker, tmp_path, **kwargs)
        self.licenses_path = tmp_path / "licenses.json"
        self.pending_path = tmp_path / "pending.json"
        self.admin_telegram_id = 42

    def _send_license(self, chat_id, token, info, device, user_id=0):
        self._remember_license(user_id, {**info, "token": token}, device)
        super()._send_license(chat_id, token, info, device, user_id)


def test_my_subscription_replays_saved_license(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(callback_update("trial:android"))
    bot.sent.clear()
    bot.handle_update(callback_update("mine"))

    assert worker.license_calls
    assert "/activate/" in bot.texts()
    saved = json.loads((tmp_path / "licenses.json").read_text(encoding="utf-8"))
    assert str(TOKEN) in saved["42"]["token"]


def test_my_subscription_without_license_offers_trial(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("mine"))

    assert "нет активной подписки" in bot.texts()


def test_admin_issue_is_gated_and_issues_without_payment(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(message_update("/admin issue m3 android", user_id=999))
    assert worker.issue_calls == []
    assert "только администратору" in bot.texts()

    bot.handle_update(message_update("/admin issue m3 android", user_id=42))
    assert worker.issue_calls == [("m3", "android")]
    assert "/activate/" in bot.texts()


def test_admin_help_lists_plan_ids(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update("/admin", user_id=42))

    assert "m1" in bot.texts()
    assert "/admin issue" in bot.texts()
    assert "/admin revoke" in bot.texts()


def test_admin_revoke_by_token_and_telegram_id(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(message_update("/admin revoke " + TOKEN, user_id=999))
    assert worker.revoke_calls == []
    assert "только администратору" in bot.texts()

    bot.handle_update(message_update("/admin issue m3 android", user_id=42))
    bot.handle_update(message_update("/admin revoke 42", user_id=42))

    assert worker.revoke_calls == [TOKEN]
    assert "Лицензия отозвана" in bot.texts()
    saved = json.loads((tmp_path / "licenses.json").read_text(encoding="utf-8"))
    assert "42" not in saved


def test_admin_revoke_accepts_explicit_token(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(message_update("/admin revoke " + TOKEN, user_id=42))

    assert worker.revoke_calls == [TOKEN]


def test_refund_from_poll_revokes_license_once(tmp_path):
    worker = FakeWorker()
    bot = RecordingBot(worker, tmp_path)
    paid = bot.store.create("sbp", "pay-refund", "m1", "android", 7, 42, "199", "RUB")
    bot.store.set_license_token(paid.row_id, TOKEN)
    bot.providers["sbp"] = SimpleNamespace(
        name="sbp",
        configured=lambda: True,
        status_details=lambda _external_id: ("canceled", "refunded"),
    )

    bot.poll_provider_payments()
    assert worker.revoke_calls == [TOKEN]
    assert bot.store.find_by_external("sbp", "pay-refund")["status"] == "canceled"

    bot.poll_provider_payments()
    assert worker.revoke_calls == [TOKEN]


def _callbacks(keyboard: dict) -> list[str]:
    return [
        button["callback_data"]
        for row in keyboard["inline_keyboard"]
        for button in row
        if "callback_data" in button
    ]


def test_android_license_shows_both_clients_without_apk_link(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("trial:android"))

    markup = bot.sent[-1][2]
    assert "platform:apk" in _callbacks(markup)
    assert "platform:incy" in _callbacks(markup)
    assert "APK" in bot.texts()
    assert "app.apk" not in bot.texts()


def test_platform_apk_sends_document_with_activation(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)
    bot.handle_update(callback_update("trial:android"))

    bot.handle_update(callback_update("platform:apk"))

    assert len(bot.documents) == 1
    _chat, caption, keyboard = bot.documents[0]
    assert "TASKO VPN" in caption
    assert "/activate/" in caption
    assert "platform:apk" in _callbacks(keyboard)
    assert "platform:incy" in _callbacks(keyboard)
    assert not any("app.apk" in text for _chat_id, text, _ in bot.sent)


def test_client_buttons_available_without_license_and_in_help(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)
    bot.handle_update(callback_update("mine"))
    assert "platform:apk" in _callbacks(bot.sent[-1][2])

    bot.handle_update(callback_update("help:android"))
    assert "platform:apk" in _callbacks(bot.sent[-1][2])
    assert "platform:incy" in _callbacks(bot.sent[-1][2])


def test_api_document_sends_real_multipart_file(monkeypatch, tmp_path):
    from billing_bot import handler as handler_module

    captured: dict[str, object] = {}

    class FakeResponse:
        def read(self):
            return b'{"ok":true,"result":{}}'

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["type"] = request.headers.get("Content-type") or ""
        captured["body"] = request.data
        return FakeResponse()

    monkeypatch.setattr(handler_module.urllib.request, "urlopen", fake_urlopen)
    apk = tmp_path / "TaskoVPN.apk"
    apk.write_bytes(b"fake-apk")
    bot = BillingBot(
        token="123:abc",
        worker=FakeWorker(),  # type: ignore[arg-type]
        public_base_url="https://example.test",
        apk_path=apk,
        happ_url="https://happ.su",
        incy_url="https://incy.app",
    )

    bot.api_document(7, apk, "APK во вложении", core.client_keyboard())

    body = bytes(captured["body"])
    assert "/sendDocument" in str(captured["url"])
    assert str(captured["type"]).startswith("multipart/form-data; boundary=")
    assert b'name="document"; filename="TaskoVPN.apk"' in body
    assert b"fake-apk" in body
    assert b"platform:incy" in body


def test_api_photo_sends_real_multipart_file(monkeypatch, tmp_path):
    from billing_bot import handler as handler_module

    captured: dict[str, object] = {}

    class FakeResponse:
        def read(self):
            return b'{"ok":true,"result":{}}'

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["type"] = request.headers.get("Content-type") or ""
        captured["body"] = request.data
        return FakeResponse()

    monkeypatch.setattr(handler_module.urllib.request, "urlopen", fake_urlopen)
    png = tmp_path / "welcome.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nfake-png")
    bot = BillingBot(
        token="123:abc",
        worker=FakeWorker(),  # type: ignore[arg-type]
        public_base_url="https://example.test",
        apk_path=tmp_path / "TaskoVPN.apk",
        happ_url="https://happ.su",
        incy_url="https://incy.app",
    )

    bot.api_photo(7, png, "🛡 TASKO VPN", core.main_keyboard("https://t.me/taskovpnbot"))

    body = bytes(captured["body"])
    assert "/sendPhoto" in str(captured["url"])
    assert str(captured["type"]).startswith("multipart/form-data; boundary=")
    assert b'name="photo"; filename="welcome.png"' in body
    assert b"fake-png" in body
    assert b"TASKO VPN" in body


def test_main_screens_attach_photos_without_losing_text(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update("/start"))
    assert any(name == "welcome.png" for _chat, name, _cap, _kb in bot.photo_sends)
    assert "TASKO VPN" in bot.texts()

    bot.sent.clear()
    bot.photo_sends.clear()
    bot.handle_update(callback_update("trial:android"))
    assert any(name == "android.png" for _chat, name, _cap, _kb in bot.photo_sends)
    # Полная лицензия со ссылкой активации доходит даже при длинном тексте.
    assert "/activate/" in bot.texts()


def test_photo_failure_still_delivers_text(tmp_path, monkeypatch):
    bot = StoredBot(FakeWorker(), tmp_path)

    def broken(chat_id, path, caption, keyboard=None):
        raise TelegramError("sendPhoto: HTTP 500")

    monkeypatch.setattr(bot, "api_photo", broken)
    bot._send_visual(7, "Ваша ссылка: https://example.test/activate/SVS1.x.y", None, "welcome")

    assert bot.sent == [(7, "Ваша ссылка: https://example.test/activate/SVS1.x.y", None)]


def test_mine_command_replays_saved_license(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("trial:android"))
    bot.sent.clear()
    bot.handle_update(message_update("/mine"))

    assert "/activate/" in bot.texts()


def test_pasted_license_is_remembered(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update(TOKEN))

    saved = json.loads((tmp_path / "licenses.json").read_text(encoding="utf-8"))
    assert saved["42"]["token"] == TOKEN
    assert "/activate/" in bot.texts()


def test_expiry_reminder_is_sent_once(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)
    bot.handle_update(callback_update("trial:android"))
    bot.sent.clear()

    worker.license_days = 2

    assert bot.send_expiry_reminders(force=True) == 1
    assert "через 2 дн." in bot.texts()
    assert bot.sent[0][2]["inline_keyboard"][0][0]["callback_data"] == "buy:pick"
    assert bot.send_expiry_reminders(force=True) == 0
    assert len(bot.sent) == 1


def test_week_and_three_day_reminders_are_separate(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)
    bot.handle_update(callback_update("trial:android"))
    bot.sent.clear()

    worker.license_days = 7
    assert bot.send_expiry_reminders(force=True) == 1
    assert "через 7 дн." in bot.texts()

    bot.sent.clear()
    worker.license_days = 3
    assert bot.send_expiry_reminders(force=True) == 1
    assert "через 3 дн." in bot.texts()
    assert bot.send_expiry_reminders(force=True) == 0


def test_far_expiry_is_not_reminded(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)
    bot.handle_update(callback_update("trial:android"))
    bot.sent.clear()

    assert bot.send_expiry_reminders(force=True) == 0
    assert bot.sent == []


def test_expired_license_is_reported_once(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)
    bot.handle_update(callback_update("trial:android"))
    bot.sent.clear()

    worker.license_error = WorkerError("license is invalid or expired", status=403)

    assert bot.send_expiry_reminders(force=True) == 1
    assert "закончилась" in bot.texts()
    assert bot.send_expiry_reminders(force=True) == 0


def _payment_update(charge_id: str, payload: str = "v1|m12|android|7") -> dict:
    return {
        "message": {
            "chat": {"id": 7},
            "successful_payment": {
                "telegram_payment_charge_id": charge_id,
                "invoice_payload": payload,
                "total_amount": 680,
                "currency": "XTR",
            },
        }
    }


def test_payment_is_retried_until_sleeping_worker_wakes(tmp_path):
    worker = FakeWorker()
    worker.issue_fail_times = 1
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(_payment_update("charge-2"))

    # Воркер на Free-тарифе засыпает: платёж не теряется, а ждёт в очереди.
    assert "charge-2" in bot._pending
    saved = json.loads((tmp_path / "pending.json").read_text(encoding="utf-8"))
    assert saved["charge-2"]["attempts"] == 1

    bot._fulfill_pending(force=True)

    assert "/activate/" in bot.texts()
    assert bot._pending == {}
    assert json.loads((tmp_path / "pending.json").read_text(encoding="utf-8")) == {}


def test_payment_with_permanent_error_asks_support(tmp_path):
    worker = FakeWorker()
    worker.issue_error = WorkerError("unknown plan", status=400)
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(_payment_update("charge-3", "v1|gone|android|7"))

    assert "поддержку" in bot.texts()
    assert bot._pending == {}


def test_worker_client_uses_admin_token_when_configured(monkeypatch):
    from billing_bot.worker_client import WorkerClient

    calls = []
    client = WorkerClient("https://example", admin_token="ADM", bot_token="BOT")
    monkeypatch.setattr(
        client,
        "_request",
        lambda method, path, body=None, headers=None: calls.append((method, path, headers)) or {},
    )

    client.issue("m1", "android")

    assert calls == [("POST", "/api/admin/issue", {"X-Admin-Token": "ADM"})]


def test_worker_client_falls_back_to_bot_token(monkeypatch):
    from billing_bot.worker_client import WorkerClient

    calls = []
    client = WorkerClient("https://example", bot_token="BOT")
    monkeypatch.setattr(
        client,
        "_request",
        lambda method, path, body=None, headers=None: calls.append((method, path, headers)) or {},
    )

    client.issue("m3", "ios")

    assert calls == [("POST", "/api/bot/issue", {"X-Bot-Token": "BOT"})]


def test_worker_client_retries_fallback_hosts_on_network_error(monkeypatch):
    import urllib.error

    from billing_bot import worker_client
    from billing_bot.worker_client import WorkerClient

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            return b'{"ok": true}'

    urls = []

    def fake_urlopen(request, timeout):
        urls.append(request.full_url)
        if len(urls) == 1:
            raise urllib.error.URLError("primary down")
        return FakeResponse()

    monkeypatch.setattr(worker_client.urllib.request, "urlopen", fake_urlopen)
    client = WorkerClient(
        "https://primary.test",
        fallback_base_urls=("https://fallback.test/", "https://fallback.test"),
    )

    assert client.plans() == {"ok": True}
    assert urls == [
        "https://primary.test/api/plans",
        "https://fallback.test/api/plans",
    ]


def test_download_keyboard_and_text_cover_only_real_free_clients():
    links = {
        "android_apk": "https://apk.test",
        "ios_incy": "https://incy.test",
        "desktop_v2rayn": "https://github.com/2dust/v2rayN/releases/latest",
        "ios_ipa": "https://ipa.test",
        "windows": "https://win.test",
    }
    keyboard = core.download_keyboard(links)["inline_keyboard"]
    text = core.downloads_text(links, "https://support.test")
    urls = [button.get("url", "") for row in keyboard for button in row]

    assert sum(len(row) for row in keyboard) == 5
    assert "https://apk.test" in urls
    assert "https://incy.test" in urls
    assert "https://github.com/2dust/v2rayN/releases/latest" in urls
    assert "https://ipa.test" not in urls
    assert "https://win.test" not in urls
    assert "iPhone и iPad: только INCY" in text
    assert "v2rayN" in text
    assert "https://support.test" in text


# ------------------------------------------------- payments / admin / platform


def test_crypto_invoice_and_secret_webhook_are_idempotent(tmp_path, monkeypatch, caplog):
    from billing_bot import payments

    calls: list[tuple[str, str]] = []

    def fake_request(url, method="GET", body=None, headers=None, timeout=15.0):
        calls.append((url, method))
        if "/getExchangeRate" in url:
            return {"ok": True, "result": {"rate": 100.0}}
        if url.endswith("/createInvoice"):
            return {
                "ok": True,
                "result": {
                    "invoice_id": "inv-1",
                    "bot_invoice_url": "https://pay.test/inv-1",
                },
            }
        if url.endswith("/getInvoices"):
            return {
                "ok": True,
                "result": {
                    "items": [
                        {
                            "invoice_id": "inv-1",
                            "status": "paid",
                            "amount": "1.99",
                            "asset": "USDT",
                        }
                    ]
                },
            }
        return {}

    monkeypatch.setattr(payments, "_json_request", fake_request)
    bot = RecordingBot(FakeWorker(), tmp_path)
    provider = bot.providers["crypto"]
    provider.token = "token"
    provider.secret_path = "secretpath"

    bot.handle_update(callback_update("pay:crypto:m1:android"))

    assert any(url.endswith("/createInvoice") for url, _ in calls)
    markup = bot.sent[-1][2]
    assert markup["inline_keyboard"][0][0]["url"] == "https://pay.test/inv-1"
    row = bot.store.find_by_external("crypto", "inv-1")
    assert row is not None and row["status"] == "pending"

    payload = b'{"update_type":"invoice_paid","payload":{"invoice_id":"inv-1"}}'
    signature = hmac.new(
        hashlib.sha256(b"token").digest(), payload, hashlib.sha256
    ).hexdigest()
    headers = {"crypto-pay-api-signature": signature}
    code, _ = bot.handle_webhook("/webhook/cryptobot/wrong", headers, payload)
    assert code == 401
    assert bot.store.find_by_external("crypto", "inv-1")["status"] == "pending"

    code, _ = bot.handle_webhook("/webhook/cryptobot/secretpath", {}, payload)
    assert code == 401  # без подписи вебхук не принимается

    path = "/webhook/cryptobot/secretpath"
    assert bot.handle_webhook(path, headers, payload)[0] == 200
    assert bot.store.find_by_external("crypto", "inv-1")["status"] == "paid"
    assert "/activate/" in bot.texts()

    bot.sent.clear()
    assert bot.handle_webhook(path, headers, payload)[0] == 200
    assert "/activate/" not in bot.texts()
    assert "secretpath" not in caplog.text
    assert "/webhook/cryptobot/<redacted>" in caplog.text


def test_yookassa_webhook_rejects_wrong_amount(tmp_path, monkeypatch):
    from billing_bot import payments

    bot = RecordingBot(FakeWorker(), tmp_path)
    provider = bot.providers["sbp"]
    provider.shop_id = "shop"
    provider.secret = "secret"
    bot.store.create("sbp", "pay-1", "m1", "android", 7, 42, "199", "RUB")
    fake = {
        "status": "succeeded",
        "amount": {"value": "1.00", "currency": "RUB"},
    }
    monkeypatch.setattr(payments, "_json_request", lambda *a, **kw: dict(fake))
    body = b'{"event":"payment.succeeded","object":{"id":"pay-1"}}'

    assert bot.handle_webhook("/webhook/yookassa", {}, body)[0] == 200
    assert bot.store.find_by_external("sbp", "pay-1")["status"] == "pending"

    fake["amount"]["value"] = "199.00"
    assert bot.handle_webhook("/webhook/yookassa", {}, body)[0] == 200
    assert bot.store.find_by_external("sbp", "pay-1")["status"] == "paid"
    assert "/activate/" in bot.texts()


def test_admin_panel_has_stats_payments_broadcast_and_gate(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)
    bot.admin_telegram_id = 777

    bot.handle_update(message_update("/admin whoami", user_id=777))
    assert "777" in bot.texts()

    bot.handle_update(message_update("/admin stats", user_id=777))
    assert "Сводка" in bot.texts()

    bot.handle_update(callback_update("admin:payments", user_id=777))
    assert "Платеж" in bot.texts()

    bot.handle_update(message_update("/admin broadcast важная новость", user_id=777))
    assert "Рассылка" in bot.texts()

    bot.sent.clear()
    bot.handle_update(callback_update("admin:stats", user_id=999))
    assert "только администратору" in bot.texts()


def test_first_admin_claim_is_disabled_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("ALLOW_FIRST_ADMIN_CLAIM", raising=False)
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update("/admin whoami", user_id=777))

    assert "только администратору" in bot.texts()
    assert not bot.store.admins()
    assert not bot.admin_telegram_id


def test_first_admin_claim_requires_explicit_opt_in(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLOW_FIRST_ADMIN_CLAIM", "1")
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update("/admin whoami", user_id=777))

    assert "777" in bot.texts()
    assert bot.admin_telegram_id == 777
    assert 777 in bot.store.admins()


def test_android_license_offers_apk_or_incy_with_warning(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("trial:android"))
    markup = bot.sent[-1][2]
    callbacks = [button["callback_data"] for row in markup["inline_keyboard"] for button in row]
    assert "platform:apk" in callbacks
    assert "platform:incy" in callbacks
    assert "Auto + список стран" in bot.texts()

    bot.handle_update(callback_update("platform:incy"))
    assert "INCY" in bot.texts()
    assert "Auto + список стран" in bot.texts()


def test_marketing_text_never_mentions_free_servers():
    texts = [
        core.start_text(PLANS, 3),
        core.license_text("android", TOKEN, "https://example.test", "2026-12-01", 30, "happ", "incy"),
        core.license_text("ios", TOKEN, "https://example.test", "2026-12-01", 30, "happ", "incy"),
        core.help_text("android", "happ", "incy"),
        core.no_subscription_text(),
    ]
    joined = "\n".join(texts).lower()

    assert "бесплатные серверы" not in joined
    assert "бесплатный vpn" not in joined
    assert "быстрые узлы с автоподбором по пингу" in texts[0]


def test_ios_delivery_mentions_only_incy():
    license_ios = core.license_text("ios", TOKEN, "https://example.test", "2026-12-01", 30, "happ", "incy")
    help_ios = core.help_text("ios", "happ", "incy")

    assert "INCY" in license_ios
    assert "/sub/incy.txt?token=" in license_ios
    assert "Happ" not in license_ios
    assert "Happ" not in help_ios
    assert "только INCY" in help_ios
    assert "Happ" not in core.FAQ_ITEMS["ios"][1]


# --------------------------------------------------------------- WATA (карты)


def _wata_test_key():
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    return private, public_pem, hashes


def test_wata_card_payment_webhook_signature_and_idempotency(tmp_path, monkeypatch):
    from billing_bot import payments

    private, public_pem, hashes = _wata_test_key()
    from cryptography.hazmat.primitives.asymmetric import padding

    calls: list[tuple[str, str, dict | None]] = []
    state = {"status": "Paid"}

    def fake_request(url, method="GET", body=None, headers=None, timeout=15.0):
        calls.append((method, url, body))
        if url.endswith("/links"):
            order_id = str((body or {}).get("orderId") or "")
            return {"id": "link-1", "url": "https://wata.test/pay/1", "orderId": order_id}
        if "/v2/transactions" in url:
            return {
                "items": [
                    {"status": state["status"], "amount": 199.0, "currency": "RUB"}
                ]
            }
        return {}

    monkeypatch.setattr(payments, "_json_request", fake_request)
    bot = RecordingBot(FakeWorker(), tmp_path)
    provider = bot.providers["wata"]
    provider.token = "token"
    provider.public_key = public_pem

    bot.handle_update(callback_update("pay:wata:m1:android"))
    markup = bot.sent[-1][2]
    assert markup["inline_keyboard"][0][0]["url"] == "https://wata.test/pay/1"
    created = [call for call in calls if call[1].endswith("/links")][0]
    assert created[2]["amount"] == 199.0
    assert created[2]["currency"] == "RUB"
    order_id = str(created[2]["orderId"])
    assert bot.store.find_by_external("wata", order_id)["status"] == "pending"

    def webhook_body(status="Paid", amount=199.0) -> bytes:
        return json.dumps(
            {
                "kind": "Payment",
                "transactionStatus": status,
                "transactionId": "tx-1",
                "orderId": order_id,
                "amount": amount,
                "currency": "RUB",
                "terminalPublicId": "term-1",
            },
            separators=(",", ":"),
        ).encode("utf-8")

    payload = webhook_body()
    assert bot.handle_webhook("/webhook/wata", {"X-Signature": "!!!"}, payload)[0] == 401
    assert bot.store.find_by_external("wata", order_id)["status"] == "pending"

    def sign(data: bytes) -> str:
        return base64.b64encode(
            private.sign(data, padding.PKCS1v15(), hashes.SHA512())
        ).decode("ascii")

    mismatch = webhook_body(amount=1.0)
    assert (
        bot.handle_webhook(
            "/webhook/wata", {"X-Signature": sign(mismatch)}, mismatch
        )[0]
        == 200
    )
    assert bot.store.find_by_external("wata", order_id)["status"] == "pending"

    # Устаревший ответ API не должен откатывать подписанный Paid-вебхук.
    state["status"] = "Declined"
    assert provider.check_status(order_id) == "canceled"
    state["status"] = "Paid"
    headers = {"X-Signature": sign(payload)}
    assert bot.handle_webhook("/webhook/wata", headers, payload)[0] == 200
    assert bot.store.find_by_external("wata", order_id)["status"] == "paid"
    assert "/activate/" in bot.texts()

    bot.sent.clear()
    assert bot.handle_webhook("/webhook/wata", headers, payload)[0] == 200
    assert "/activate/" not in bot.texts()


def test_wata_status_check_maps_statuses_and_respects_rate_limit(tmp_path, monkeypatch):
    from billing_bot import payments

    store = payments.PaymentStore(tmp_path / "wata.sqlite3")
    provider = payments.WataProvider(store, {"wata_token": "token"})
    for index in (1, 2, 3):
        store.create("wata", f"ord-{index}", "m1", "android", 7, 42, "199", "RUB")
    state = {"status": "Paid"}
    calls: list[str] = []

    def fake_request(url, method="GET", body=None, headers=None, timeout=15.0):
        calls.append(url)
        return {
            "items": [{"status": state["status"], "amount": 199.0, "currency": "RUB"}]
        }

    monkeypatch.setattr(payments, "_json_request", fake_request)

    assert provider.check_status("ord-1") == "paid"
    provider._last_status_call = 0.0
    state["status"] = "Declined"
    assert provider.check_status("ord-2") == "canceled"
    assert provider.check_status("ord-3") == "pending"  # 1 запрос / 45 с
    assert len(calls) == 2


# ------------------------------------------------- «франкенштейн» из пяти ботов


def _stars_update(charge_id: str, payload: str, amount: int, chat_id: int) -> dict:
    return {
        "message": {
            "chat": {"id": chat_id},
            "successful_payment": {
                "telegram_payment_charge_id": charge_id,
                "invoice_payload": payload,
                "total_amount": amount,
                "currency": "XTR",
            },
        }
    }


def test_promo_discounts_stars_and_adds_bonus_days(tmp_path):
    worker = FakeWorker()
    bot = RecordingBot(worker, tmp_path)
    bot.store.add_promo("WELCOME", 50, 7, 10)

    bot.handle_update(message_update("/promo WELCOME"))
    assert "50%" in bot.texts()

    bot.handle_update(callback_update("pay:stars:m3:ios"))
    invoice = next(payload for method, payload in bot.other if method == "sendInvoice")
    assert invoice["prices"][0]["amount"] == 157  # 314 ⭐ со скидкой 50%
    assert invoice["payload"].startswith("v1|m3|ios|7|WELCOME|invoice-7-m3-")

    bot.handle_update(_stars_update("charge-promo", invoice["payload"], 157, 7))

    assert worker.issue_calls == [("m3", "ios")]
    assert worker.issue_extras == [7]
    assert bot.store.get_promo("WELCOME", 7) is None  # применение списано
    assert "/activate/" in bot.texts()


def test_referral_bonus_is_credited_to_referrer_and_used_once(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(message_update("/start ref7", chat_id=999, user_id=999))
    assert bot.store.referred_by(999) == 7

    bot.store.create(
        "stars", "charge-ref-1", "m1", "android", 999, 999, "114", "XTR", status="paid"
    )
    bot.handle_update(
        _stars_update("charge-ref-1", "v1|m1|android|999", 114, 999)
    )
    assert bot.store.bounded_referral_bonus(7) == 3
    assert any(chat == 7 and "Ваш друг" in text for chat, text, _ in bot.sent)

    bot.store.create(
        "stars", "charge-ref-2", "m1", "android", 7, 7, "114", "XTR", status="paid"
    )
    bot.handle_update(_stars_update("charge-ref-2", "v1|m1|android|7", 114, 7))

    assert worker.issue_extras == [0, 3]
    assert bot.store.bounded_referral_bonus(7) == 0


def test_cabinet_history_and_referral_screens(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)
    bot.store.create(
        "stars", "c-1", "m1", "android", 7, 42, "114", "XTR", status="paid"
    )
    bot.store.set_user_promo(42, "WELCOME")
    bot._bot_username = "taskovpnbot"

    bot.handle_update(callback_update("cabinet"))
    assert "Кабинет TASKO VPN" in bot.texts()
    assert "WELCOME" in bot.texts()

    bot.handle_update(callback_update("history"))
    assert "История платежей" in bot.texts()
    assert "Звёзды Telegram" in bot.texts()

    bot.handle_update(callback_update("referral"))
    assert "taskovpnbot" in bot.texts()
    assert "referral_keyboard" not in bot.texts()


def test_admin_backup_and_promo_commands(tmp_path, monkeypatch):
    monkeypatch.setenv("LICENSE_SECRET", "test-backup-secret")
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(message_update("/admin promo add WELCOME 25 7 2", user_id=42))
    assert "−25%" in bot.texts()
    row = bot.store.get_promo("WELCOME", 0)
    assert row is not None and int(row["bonus_days"]) == 7

    bot.handle_update(message_update("/admin promo list", user_id=42))
    assert "WELCOME" in bot.texts()

    bot.handle_update(message_update("/admin backup", user_id=42))
    assert len(bot.documents) == 1
    assert "Бэкап" in bot.documents[0][1]
    assert bot.document_types[0] == "application/octet-stream"
    assert bot.store.get_setting("last_backup_at").isdigit()

    bot.handle_update(message_update("/admin promo off WELCOME", user_id=42))
    assert bot.store.get_promo("WELCOME", 0) is None


def test_admin_issue_wizard_uses_buttons_and_id(tmp_path):
    worker = FakeWorker()
    bot = StoredBot(worker, tmp_path)

    bot.handle_update(callback_update("admin:issue", user_id=42))
    callbacks = [b["callback_data"] for row in bot.sent[-1][2]["inline_keyboard"] for b in row]
    assert "admin:issue:m1" in callbacks

    bot.handle_update(callback_update("admin:issue:m1", user_id=42))
    callbacks = [b["callback_data"] for row in bot.sent[-1][2]["inline_keyboard"] for b in row]
    assert "admin:issue:m1:android" in callbacks

    bot.handle_update(callback_update("admin:issue:m1:android", user_id=42))
    bot.handle_update(message_update("999", user_id=42))

    assert worker.issue_calls == [("m1", "android")]
    assert any(chat == 999 and "/activate/" in text for chat, text, _ in bot.sent)


def test_logging_safety_redacts_tokens_and_secrets():
    from billing_bot.logging_safety import (
        safe_exception,
        safe_text,
        safe_value,
        safe_webhook_path,
    )

    assert "SVS1." not in safe_text(f"activate?token={TOKEN}&x=1")
    redacted = safe_value({"X-Bot-Token": "secret", "data": [{"password": "p"}]})
    assert redacted["X-Bot-Token"] == "<redacted>"
    assert redacted["data"][0]["password"] == "<redacted>"
    assert TOKEN not in safe_exception(ValueError(f"bad {TOKEN}"))
    assert safe_webhook_path("/webhook/cryptobot/secretpath") == (
        "/webhook/cryptobot/<redacted>"
    )


def test_all_seven_visuals_are_present_and_wired(tmp_path):
    from billing_bot import handler as handler_module

    expected = {
        "welcome": "welcome.png", "plans": "plans.png", "android": "android.png",
        "iphone": "iphone.png", "subscription": "subscription.png",
        "support": "support.png", "payment": "payment.png",
    }
    assert set(handler_module.PHOTO_KEYS) == set(expected)

    bot = RecordingBot(FakeWorker(), tmp_path)  # type: ignore[arg-type]
    for key, filename in expected.items():
        assert bot.photos[key].is_file(), key
        bot._send_visual(7, "Проверка экрана", None, key)
    assert [name for _chat, name, _cap, _kb in bot.photo_sends] == list(expected.values())


def test_faq_catalog_and_callbacks(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update("/faq"))
    assert "Вопросы и ответы" in bot.texts()
    assert "Как начать?" in bot.texts()

    bot.sent.clear()
    bot.handle_update(callback_update("faq:payment"))
    assert "Данные карты" in bot.texts()

    kb = core.faq_keyboard("payment", "https://t.me/support")
    callbacks = [
        button["callback_data"]
        for row in kb["inline_keyboard"]
        for button in row
        if "callback_data" in button
    ]
    assert "faq:list" in callbacks
    assert "menu" in callbacks


def test_main_menu_has_faq_and_long_plans_are_marked(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(message_update("/start"))
    markup = bot.sent[-1][2]
    callbacks = [button["callback_data"] for row in markup["inline_keyboard"] for button in row]
    assert "faq:list" in callbacks
    assert "trial:pick" in callbacks

    assert "выгодно" in core.plan_button_text(PLANS[1])
    assert "выгодно" not in core.plan_button_text(PLANS[0])


def test_payment_screen_explains_card_data_and_reminder(tmp_path):
    bot = RecordingBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("plan:m1:android"))
    text = bot.texts()
    assert "Данные карты" in text
    assert "Напомним за 3 дня" in text


def test_license_keyboard_label_depends_on_status():
    active = core.license_keyboard("android", 10)["inline_keyboard"][0][0]
    expired = core.license_keyboard("android", 0)["inline_keyboard"][0][0]

    assert active["text"] == "Продлить подписку"
    assert expired["text"] == "Купить подписку"
    assert active["callback_data"] == "buy:pick"


def test_back_to_menu_reuses_status_renderer(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)

    bot.handle_update(callback_update("trial:android"))
    bot.sent.clear()
    bot.handle_update(callback_update("menu"))

    assert "Активна до" in bot.texts()


def test_wata_is_the_primary_payment_method():
    rows = core.payment_method_keyboard("m1", "android")["inline_keyboard"]

    assert rows[0][0]["text"] == "Карта — WATA"
    assert rows[0][0]["callback_data"].startswith("pay:wata:")
    assert rows[1][0]["text"] == "СБП — WATA"
    assert rows[1][0]["callback_data"].startswith("pay:wata_sbp:")
    callbacks = [button["callback_data"] for row in rows for button in row]
    assert any(value.startswith("pay:stars:") for value in callbacks)
    assert any(value.startswith("pay:crypto:") for value in callbacks)


def test_wata_sbp_payment_uses_h2h_endpoint_and_signed_webhook(tmp_path, monkeypatch):
    from billing_bot import payments

    private, public_pem, hashes = _wata_test_key()
    from cryptography.hazmat.primitives.asymmetric import padding

    calls: list[tuple[str, str, dict | None]] = []
    state = {"status": "Paid"}

    def fake_request(url, method="GET", body=None, headers=None, timeout=15.0):
        calls.append((method, url, body))
        if url.endswith("/payments/sbp"):
            return {
                "id": "link-sbp-1",
                "orderId": "ord-sbp-1",
                "sbpLink": "https://wata.test/sbp/1",
            }
        if "/v2/transactions" in url:
            return {
                "items": [
                    {"status": state["status"], "amount": 199.0, "currency": "RUB"}
                ]
            }
        return {}

    monkeypatch.setattr(payments, "_json_request", fake_request)
    bot = RecordingBot(FakeWorker(), tmp_path)
    provider = bot.providers["wata_sbp"]
    provider.token = "token"
    provider.public_key = public_pem
    provider.device_data = "device-data-from-checkout-js"
    provider.client_ip = "203.0.113.7"
    provider.return_url = "https://tasko.test/return"

    bot.handle_update(callback_update("pay:wata_sbp:m1:android"))
    markup = bot.sent[-1][2]
    assert markup["inline_keyboard"][0][0]["url"] == "https://wata.test/sbp/1"
    created = [call for call in calls if call[1].endswith("/payments/sbp")][0]
    assert created[2]["amount"] == 199.0
    assert created[2]["currency"] == "RUB"
    assert created[2]["deviceData"] == "device-data-from-checkout-js"
    assert created[2]["ip"] == "203.0.113.7"
    assert bot.store.find_by_external("wata_sbp", "ord-sbp-1")["status"] == "pending"

    def webhook_body(status="Paid", amount=199.0) -> bytes:
        return json.dumps(
            {
                "kind": "Payment",
                "transactionStatus": status,
                "transactionId": "tx-sbp-1",
                "orderId": "ord-sbp-1",
                "amount": amount,
                "currency": "RUB",
                "terminalPublicId": "term-1",
            },
            separators=(",", ":"),
        ).encode("utf-8")

    def sign(data: bytes) -> str:
        return base64.b64encode(
            private.sign(data, padding.PKCS1v15(), hashes.SHA512())
        ).decode("ascii")

    bad = webhook_body(amount=1.0)
    assert (
        bot.handle_webhook(
            "/webhook/wata-sbp", {"X-Signature": sign(bad)}, bad
        )[0]
        == 200
    )
    assert bot.store.find_by_external("wata_sbp", "ord-sbp-1")["status"] == "pending"

    payload = webhook_body()
    assert (
        bot.handle_webhook(
            "/webhook/wata-sbp", {"X-Signature": sign(payload)}, payload
        )[0]
        == 200
    )
    assert bot.store.find_by_external("wata_sbp", "ord-sbp-1")["status"] == "paid"
    assert "/activate/" in bot.texts()


def test_wata_sbp_requires_device_data_and_ip(tmp_path):
    from billing_bot import payments

    provider = payments.WataSbpProvider(
        payments.PaymentStore(tmp_path / "sbp.sqlite3"),
        {"wata_token": "token"},
    )
    with pytest.raises(RuntimeError, match="WATA_SBP_DEVICE_DATA"):
        provider.create_payment(PLANS[0], "android", 7, 42)


# ------------------------------------------------------- backup / file_id / INCY


def test_incy_platform_text_exposes_backup_channel():
    text = core.platform_text(
        "incy", TOKEN, "https://example.test", "https://incy.app"
    )

    assert core.INCY_BACKUP_URL in text
    assert "Резервный канал INCY" in text
    assert "не гарантия" in text


def test_apk_uses_cached_telegram_file_id(tmp_path):
    data_dir = tmp_path / "data"
    bot = StoredBot(FakeWorker(), tmp_path, data_dir=data_dir)

    bot.handle_update(callback_update("trial:android"))
    bot.handle_update(callback_update("platform:apk"))
    bot.handle_update(callback_update("platform:apk"))

    assert len(bot.documents) == 1  # второй раз файл не загружаем
    assert len(bot.file_id_sends) == 1
    assert bot.file_id_sends[0][1].startswith("fileid-")
    cache = json.loads((data_dir / "file_ids.json").read_text(encoding="utf-8"))
    assert len(cache) == 1


def test_successful_payment_sends_autobackup_archive(tmp_path, monkeypatch):
    monkeypatch.setenv("LICENSE_SECRET", "test-backup-secret")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "state.json").write_text("{}", encoding="utf-8")
    invoice = "invoice-auto-1"
    bot = StoredBot(
        FakeWorker(),
        tmp_path,
        data_dir=data_dir,
        backup_chat_id=99,
        backup_interval_hours=6,
    )
    bot.store.create("stars", invoice, "m12", "android", 7, 42, "680", "XTR")

    bot.handle_update(_stars_payment(invoice))

    assert bot.store.find_by_external("stars", f"charge-{invoice}")["status"] == "paid"
    backups = [doc for doc in bot.documents if doc[0] == 99]
    assert len(backups) == 1
    assert "#autobackup" in backups[0][1]
    assert bot.document_types[bot.documents.index(backups[0])] == "application/octet-stream"
    assert bot.store.get_setting("last_autobackup_at").isdigit()

    # Повторный вызов в пределах интервала не шлёт архив, force — шлёт.
    bot._auto_backup()
    assert len([doc for doc in bot.documents if doc[0] == 99]) == 1
    bot._auto_backup(force=True)
    assert len([doc for doc in bot.documents if doc[0] == 99]) == 2


def test_stars_reconciliation_reports_pending_invoices(tmp_path):
    bot = StoredBot(FakeWorker(), tmp_path)
    bot.store.create("stars", "invoice-stuck", "m1", "android", 7, 42, "114", "XTR")

    assert bot.store.pending() == []  # Stars не смешиваются с провайдерами API
    assert bot.reconcile_stars(older_than=0) == 1

    row = bot.store.find_by_external("stars", "invoice-stuck")
    bot.store.mark_paid(row["id"], "charge-1")
    assert bot.reconcile_stars(older_than=0) == 0


def test_gist_restores_empty_data_dir(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "licenses.json").write_text("{}", encoding="utf-8")
    archive = payments.create_data_archive(source, tmp_path)
    plaintext = archive.read_bytes()
    monkeypatch.setenv("LICENSE_SECRET", "test-backup-secret")
    blob = payments.encrypt_archive(plaintext, "test-backup-secret")
    assert not payments.is_encrypted_archive(plaintext)
    uploads: list[bytes] = []
    uploaded_file_ids: list[str] = []

    monkeypatch.setattr(payments.GistBackup, "download", lambda self: blob)
    monkeypatch.setattr(
        payments.GistBackup,
        "upload",
        lambda self, data, file_id="": (uploads.append(data), uploaded_file_ids.append(file_id)),
    )

    data_dir = tmp_path / "restored"
    bot = StoredBot(
        FakeWorker(),
        tmp_path,
        data_dir=data_dir,
        backup_gist_id="gist-id",
        backup_gist_token="test-token",
    )

    assert (data_dir / "licenses.json").is_file()
    assert bot._restored_data is True
    bot._auto_backup(force=True)
    assert uploads and payments.is_encrypted_archive(uploads[0])
    assert payments.decrypt_archive(uploads[0], "test-backup-secret") != uploads[0]
    assert uploaded_file_ids and uploaded_file_ids[0].startswith("fileid-")


def test_failed_autobackup_does_not_block_next_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("LICENSE_SECRET", "test-backup-secret")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "state.json").write_text("{}", encoding="utf-8")
    bot = StoredBot(
        FakeWorker(),
        tmp_path,
        data_dir=data_dir,
        backup_chat_id=99,
        backup_interval_hours=0.5,
    )

    calls = {"n": 0}
    original = bot._send_backup_archive

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TelegramError("sendDocument: HTTP 500")
        return original(*args, **kwargs)

    monkeypatch.setattr(bot, "_send_backup_archive", flaky)

    assert bot._auto_backup(force=True) is False
    assert bot.store.get_setting("last_autobackup_at") in (None, "")
    assert bot._auto_backup(force=True) is True
    assert bot.store.get_setting("last_autobackup_at").isdigit()


def test_restore_from_telegram_file_id_when_gist_blob_missing(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "licenses.json").write_text("{}", encoding="utf-8")
    blob = payments.encrypt_archive(
        payments.create_data_archive(source, tmp_path).read_bytes(), "test-backup-secret"
    )
    monkeypatch.setenv("LICENSE_SECRET", "test-backup-secret")
    monkeypatch.setattr(payments.GistBackup, "download", lambda self: None)
    monkeypatch.setattr(
        payments.GistBackup,
        "download_meta",
        lambda self: {"telegram_file_id": "fileid-backup"},
    )
    monkeypatch.setattr(BillingBot, "api_download_file", lambda self, file_id: blob)

    data_dir = tmp_path / "restored-telegram"
    bot = StoredBot(
        FakeWorker(),
        tmp_path,
        data_dir=data_dir,
        backup_gist_id="gist-id",
        backup_gist_token="test-token",
    )

    assert bot._restored_data is True
    assert (data_dir / "licenses.json").is_file()


def test_gist_restores_legacy_plaintext_archive(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "licenses.json").write_text("{}", encoding="utf-8")
    archive = payments.create_data_archive(source, tmp_path)
    blob = archive.read_bytes()
    monkeypatch.setattr(payments.GistBackup, "download", lambda self: blob)

    data_dir = tmp_path / "restored-legacy"
    StoredBot(
        FakeWorker(),
        tmp_path,
        data_dir=data_dir,
        backup_gist_id="gist-id",
        backup_gist_token="test-token",
    )

    assert (data_dir / "licenses.json").is_file()


def test_encrypted_archive_roundtrip_and_tamper_detection():
    secret = "unit-test-backup-key"
    payload = b"SVS1-sensitive-backup-payload"
    blob = payments.encrypt_archive(payload, secret)

    assert payments.is_encrypted_archive(blob)
    assert payload not in blob
    assert payments.decrypt_archive(blob, secret) == payload

    tampered = bytearray(blob)
    tampered[-1] ^= 1
    with pytest.raises(RuntimeError):
        payments.decrypt_archive(bytes(tampered), secret)
    with pytest.raises(RuntimeError):
        payments.decrypt_archive(blob, "wrong-key")

