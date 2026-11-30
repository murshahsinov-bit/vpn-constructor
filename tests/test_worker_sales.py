# -*- coding: utf-8 -*-
from pathlib import Path

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker
from netrun_worker.licensing import issue_license
from netrun_worker.trials import TrialLedger
from netrun_worker.revocations import RevocationLedger
from netrun_worker.hwid_ledger import (
    DailyClientLedger,
    HwidLedger,
    daily_client_ledger_from_env,
    ledger_from_env,
)
from netrun_worker.revocations import ledger_from_env as revocation_ledger_from_env

SECRET = "sales-test-secret"
DEVICE_ID = "android-abcdef0123456789"


@pytest.fixture
def sales(monkeypatch, tmp_path):
    monkeypatch.setattr(worker, "LICENSE_SECRET", SECRET)
    monkeypatch.setattr(worker, "TRIAL_LEDGER", TrialLedger(tmp_path / "trials.json"))
    monkeypatch.setattr(worker, "REVOCATIONS", RevocationLedger(tmp_path / "revocations.json"))
    monkeypatch.setattr(worker, "HWIDS", HwidLedger(tmp_path / "hwid.json"))
    monkeypatch.setattr(
        worker, "DAILY_CLIENTS", DailyClientLedger(tmp_path / "daily_clients.json")
    )
    monkeypatch.setattr(worker, "HWID_ENFORCE_SUBS", False)
    monkeypatch.setattr(worker, "PUBLIC_BASE_URL", "https://example.test")
    monkeypatch.setattr(worker, "EDGE_BASE_URL", "https://example.test")
    monkeypatch.setattr(worker, "APK_URL", "https://example.test/download")
    monkeypatch.setattr(worker, "ALLOW_USER_AUTH", False)
    monkeypatch.setattr(worker, "TRIAL_TOTAL_BYTES", 10 * 1024**3)
    monkeypatch.setattr(worker, "TRIAL_IP_DAILY_LIMIT", 2)
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (b"vless://x@example.test:443?type=tcp#Test", f"test:{name}", False),
    )
    return worker.app.test_client()


def test_state_ledgers_use_shared_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("HWID_STORE", raising=False)
    monkeypatch.delenv("DAILY_CLIENT_STORE", raising=False)
    monkeypatch.delenv("REVOCATION_STORE", raising=False)

    ledgers = (
        ledger_from_env(),
        daily_client_ledger_from_env(),
        revocation_ledger_from_env(),
    )

    paths = [getattr(item, "path", None) or getattr(item, "_path") for item in ledgers]
    assert all(Path(item).parent == tmp_path.resolve() for item in paths)


def test_plans_are_served_in_rubles(sales):
    response = sales.get("/api/plans")

    assert response.status_code == 200
    body = response.get_json()
    assert body["currency"] == "RUB"
    assert body["trial_days"] == 3
    assert [plan["id"] for plan in body["plans"]] == ["m1", "m3", "m6", "m12"]
    assert body["plans"][0]["price_rub"] == 199
    assert body["plans"][0]["price_stars"] >= 1
    assert body["license_enabled"] is True
    assert "android_apk" in body["links"]
    assert "ios_incy" in body["links"]
    assert "desktop_v2rayn" in body["links"]
    assert body["links"]["bot"].startswith("https://t.me/")
    assert body["links"]["support"].startswith("https://t.me/")
    assert body["links"]["desktop_v2rayn"].startswith(
        "https://github.com/2dust/v2rayN/releases/"
    )
    assert "ios_ipa" not in body["links"]
    assert "windows" not in body["links"]
    assert "linux" not in body["links"]
    assert "macos" not in body["links"]
    assert "android_happ" not in body["links"]
    assert "ios_happ" not in body["links"]


def test_public_site_advertises_indexnow_key_and_allowed_origins(sales):
    key_response = sales.get(f"/{worker.INDEXNOW_KEY}.txt")
    assert key_response.status_code == 200
    assert key_response.get_data(as_text=True).strip() == worker.INDEXNOW_KEY

    response = sales.get(
        "/api/plans", headers={"Origin": "https://taskovpn.duckdns.org"}
    )
    assert response.status_code == 200
    assert (
        response.headers.get("Access-Control-Allow-Origin")
        == "https://taskovpn.duckdns.org"
    )

    blocked = sales.get("/api/plans", headers={"Origin": "https://evil.test"})
    assert "Access-Control-Allow-Origin" not in blocked.headers
    assert blocked.headers.get("Vary") == "Origin"

    denied = sales.open("/api/plans", method="OPTIONS", headers={"Origin": "https://evil.test"})
    assert denied.status_code == 403

    allowed = sales.open(
        "/api/plans",
        method="OPTIONS",
        headers={"Origin": "https://taskovpn.duckdns.org"},
    )
    assert allowed.status_code == 204
    assert allowed.headers.get("Access-Control-Allow-Origin") == "https://taskovpn.duckdns.org"


def test_trial_ip_key_ignores_spoofed_forwarded_header(sales):
    with sales.application.test_request_context(
        "/api/trial",
        headers={"X-Forwarded-For": "203.0.113.77"},
        environ_base={"REMOTE_ADDR": "8.8.8.8"},
    ):
        spoofed = worker._remote_ip_key()

    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "8.8.8.8"}
    ):
        real = worker._remote_ip_key()

    assert spoofed == real


def test_trial_ip_key_uses_forwarded_header_from_trusted_proxy(sales):
    with sales.application.test_request_context(
        "/api/trial",
        headers={"X-Forwarded-For": "203.0.113.77, 10.0.0.4"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ):
        forwarded = worker._remote_ip_key()

    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "127.0.0.1"}
    ):
        proxy = worker._remote_ip_key()

    assert forwarded != proxy


def test_trial_ip_key_normalizes_ipv4_subnet(sales):
    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "95.31.18.7"}
    ):
        first = worker._remote_ip_key()
    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "95.31.18.200"}
    ):
        second = worker._remote_ip_key()
    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "95.31.19.7"}
    ):
        other = worker._remote_ip_key()

    assert first == second
    assert first != other


def test_trial_ip_key_normalizes_ipv6_prefix_and_mapped_ipv4(sales):
    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "2a02:6b8:abcd:1234::1"}
    ):
        first = worker._remote_ip_key()
    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "2a02:6b8:abcd:1234::9"}
    ):
        second = worker._remote_ip_key()
    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "::ffff:95.31.18.7"}
    ):
        mapped = worker._remote_ip_key()
    with sales.application.test_request_context(
        "/api/trial", environ_base={"REMOTE_ADDR": "95.31.18.7"}
    ):
        plain = worker._remote_ip_key()

    assert first == second
    assert mapped == plain


def test_trial_ip_subnet_limit_blocks_new_device_from_same_network(sales):
    first = sales.post(
        "/api/trial",
        json={"device": "android", "device_id": "android-0000000000000001"},
        environ_base={"REMOTE_ADDR": "95.31.18.7"},
    )
    second = sales.post(
        "/api/trial",
        json={"device": "android", "device_id": "android-0000000000000002"},
        environ_base={"REMOTE_ADDR": "95.31.18.99"},
    )
    third = sales.post(
        "/api/trial",
        json={"device": "android", "device_id": "android-0000000000000003"},
        environ_base={"REMOTE_ADDR": "95.31.18.150"},
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 409
    assert third.get_json()["error"] == "trial_already_used"


def test_yandex_verification_file_is_served(sales):
    response = sales.get("/yandex_fac2c65680972699.html")

    assert response.status_code == 200
    assert "Verification: fac2c65680972699" in response.get_data(as_text=True)


def test_license_endpoint_accepts_valid_token(sales):
    token = issue_license(SECRET, sub="abc", plan="m1", device="android", days=30)

    response = sales.get("/api/license", query_string={"token": token})

    assert response.status_code == 200
    body = response.get_json()
    assert body["valid"] is True
    assert body["plan"] == "m1"
    assert body["days_left"] in (29, 30)
    assert body["subscription_url"].startswith("https://example.test/sub/auto_happ.txt?token=SVS1.")
    assert body["ios_url"].startswith("https://example.test/sub/incy.txt?token=SVS1.")
    assert "ios_happ_auto_url" not in body


def test_license_endpoint_rejects_expired(sales, monkeypatch):
    token = issue_license(SECRET, sub="abc", plan="trial", days=1, now=1_000)
    monkeypatch.setattr(worker.time, "time", lambda: 1_000 + 2 * 86_400)

    response = sales.get("/api/license", query_string={"token": token})

    assert response.status_code == 403
    assert response.get_json()["valid"] is False


def test_activate_accepts_bot_link_text(sales):
    token = issue_license(SECRET, sub="abc", plan="m3", device="ios", days=90)
    link = f"https://example.test/activate/{token}"

    response = sales.post("/api/activate", json={"link": f"Ссылка: {link}"})

    assert response.status_code == 200
    body = response.get_json()
    assert body["valid"] is True
    assert body["device"] == "ios"
    assert body["plan"] == "m3"


def test_activate_requires_a_license(sales):
    assert sales.post("/api/activate", json={}).status_code == 400
    assert (
        sales.post("/api/activate", json={"link": "https://example.test/activate/nope"}).status_code
        == 400
    )


def test_activation_binds_license_to_first_device(sales):
    token = issue_license(SECRET, sub="abc", plan="m1", device="android", days=30)
    first = sales.post("/api/activate", json={"link": token, "device_id": DEVICE_ID})
    assert first.status_code == 200

    other = sales.post(
        "/api/activate", json={"link": token, "device_id": "android-9999999999999999"}
    )
    assert other.status_code == 403

    same = sales.get(
        "/api/license", query_string={"token": token, "device_id": DEVICE_ID}
    )
    assert same.status_code == 200


def test_revoked_license_is_rejected(sales, monkeypatch):
    token = issue_license(SECRET, sub="abc", plan="m1", device="android", days=30)
    assert sales.get("/api/license", query_string={"token": token}).status_code == 200

    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")
    monkeypatch.setattr(worker, "BOT_TOKEN", "")
    revoke = sales.post(
        "/api/admin/revoke", json={"token": token}, headers={"X-Admin-Token": "admin-secret"}
    )
    assert revoke.status_code == 200
    assert sales.get("/api/license", query_string={"token": token}).status_code == 403
    assert sales.get(
        "/sub/auto_happ.txt", query_string={"token": token}
    ).status_code == 403


def test_trial_issues_once_per_device(sales):
    first = sales.post("/api/trial", json={"device": "android", "device_id": DEVICE_ID})

    assert first.status_code == 200
    body = first.get_json()
    assert body["valid"] is True
    assert body["trial"] is True
    assert body["trial_days"] == 3
    assert body["days_left"] == 3
    assert body["token"].startswith("SVS1.")
    assert body["subscription_url"].startswith("https://example.test/sub/auto_happ.txt?token=SVS1.")

    second = sales.post("/api/trial", json={"device": "android", "device_id": DEVICE_ID})
    assert second.status_code == 409
    assert second.get_json()["error"] == "trial_already_used"


def test_trial_rejects_bad_device_id(sales):
    response = sales.post("/api/trial", json={"device": "android", "device_id": "short"})
    assert response.status_code == 400

    response = sales.post("/api/trial", json={"device": "windows", "device_id": DEVICE_ID})
    assert response.status_code == 400


def test_license_token_opens_subscription(sales):
    token = issue_license(SECRET, sub="abc", plan="m1", device="android", days=30)

    response = sales.get("/sub/auto_happ.txt", query_string={"token": token})

    assert response.status_code == 200
    assert b"vless://" in response.data
    # Триал и платный тариф получают разные лимиты трафика.
    assert "total=" in response.headers["subscription-userinfo"]


def test_expired_license_is_forbidden_on_subscription(sales, monkeypatch):
    token = issue_license(SECRET, sub="abc", plan="m1", days=1, now=1_000)
    monkeypatch.setattr(worker.time, "time", lambda: 1_000 + 2 * 86_400)

    response = sales.get("/sub/auto_happ.txt", query_string={"token": token})

    assert response.status_code == 403


def test_user_auth_is_off_by_default(sales):
    response = sales.get("/sub/auto_happ.txt", query_string={"user": "qa@shieldvpn.dev"})
    assert response.status_code == 403


def test_user_auth_can_be_enabled_for_migration(sales, monkeypatch):
    monkeypatch.setattr(worker, "ALLOW_USER_AUTH", True)

    response = sales.get("/sub/auto_happ.txt", query_string={"user": "qa@shieldvpn.dev"})

    assert response.status_code == 200


def test_admin_issue_is_hidden_without_token(sales):
    response = sales.post("/api/admin/issue", json={"plan": "m1"})
    assert response.status_code == 404


def test_admin_issue_returns_license(sales, monkeypatch):
    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")

    response = sales.post(
        "/api/admin/issue",
        json={"plan": "m12", "device": "ios"},
        headers={"X-Admin-Token": "admin-secret"},
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["valid"] is True
    assert body["plan"] == "m12"
    assert body["device"] == "ios"


def test_admin_issue_adds_capped_bonus_days(sales, monkeypatch):
    from netrun_worker.licensing import verify_license

    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")

    response = sales.post(
        "/api/admin/issue",
        json={"plan": "m1", "device": "android", "extra_days": 7},
        headers={"X-Admin-Token": "admin-secret"},
    )

    assert response.status_code == 200
    payload = verify_license(SECRET, response.get_json()["token"])
    assert (payload["exp"] - payload["iat"]) // 86_400 == 37  # 30 + 7

    capped = sales.post(
        "/api/admin/issue",
        json={"plan": "m1", "device": "android", "extra_days": 10_000},
        headers={"X-Admin-Token": "admin-secret"},
    )
    payload = verify_license(SECRET, capped.get_json()["token"])
    assert (payload["exp"] - payload["iat"]) // 86_400 == 395  # 30 + лимит 365


def test_channel_pin_is_hidden_without_bot_token(sales, monkeypatch):
    monkeypatch.setattr(worker, "BOT_TOKEN", "")
    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")

    response = sales.post(
        "/api/admin/channel-pin",
        json={"message_ids": [4]},
        headers={"X-Admin-Token": "admin-secret"},
    )

    assert response.status_code == 404


def test_channel_pin_requires_staff_token(sales, monkeypatch):
    monkeypatch.setattr(worker, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")

    response = sales.post("/api/admin/channel-pin", json={"message_ids": [4]})

    assert response.status_code == 403


def test_channel_pin_uses_bot_api_and_skips_unpinnable_messages(sales, monkeypatch):
    monkeypatch.setattr(worker, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")
    calls = []

    def fake_telegram_call(method, payload):
        calls.append((method, payload))
        return {"ok": True} if payload["message_id"] == 5 else {"ok": False}

    monkeypatch.setattr(worker, "_telegram_call", fake_telegram_call)

    response = sales.post(
        "/api/admin/channel-pin",
        json={"chat_id": "@taskovpn_official", "message_ids": [4, 5]},
        headers={"X-Admin-Token": "admin-secret"},
    )

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "message_id": 5}
    assert [method for method, _ in calls] == ["pinChatMessage", "pinChatMessage"]
    assert all(payload["chat_id"] == "@taskovpn_official" for _, payload in calls)


def test_telegram_admin_requires_staff_token(sales, monkeypatch):
    monkeypatch.setattr(worker, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")

    response = sales.post("/api/admin/telegram", json={"method": "getChat"})

    assert response.status_code == 403


def test_telegram_admin_allows_only_known_methods(sales, monkeypatch):
    monkeypatch.setattr(worker, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")

    response = sales.post(
        "/api/admin/telegram",
        json={"method": "deleteChat", "params": {}},
        headers={"X-Admin-Token": "admin-secret"},
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == "method not allowed"


def test_telegram_admin_proxies_method_to_bot_api(sales, monkeypatch):
    monkeypatch.setattr(worker, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(worker, "ADMIN_TOKEN", "admin-secret")
    calls = []

    def fake_telegram_call(method, payload):
        calls.append((method, payload))
        return {"ok": True, "result": {"id": 5, "message_id": 42}}

    monkeypatch.setattr(worker, "_telegram_call", fake_telegram_call)

    response = sales.post(
        "/api/admin/telegram",
        json={"method": "sendMessage", "params": {"chat_id": "@taskovpn_official", "text": "hi"}},
        headers={"X-Admin-Token": "admin-secret"},
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "method": "sendMessage",
        "result": {"id": 5, "message_id": 42},
    }
    assert calls == [
        ("sendMessage", {"chat_id": "@taskovpn_official", "text": "hi"})
    ]


def test_activation_page_renders_license(sales):
    token = issue_license(SECRET, sub="abc", plan="m1", device="android", days=30)

    response = sales.get(f"/activate/{token}")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "taskovpn://activate?token=SVS1." in body
    assert "shieldvpn://activate?token=SVS1." in body  # старые ссылки работают
    assert "TASKO VPN" in body
    assert "Действует до" in body


def test_public_site_serves_files(sales, monkeypatch, tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    for name, data in (
        ("index.html", b"<h1>TASKO VPN</h1>"),
        ("styles.css", b"body{}"),
        ("app.js", b"// app"),
        ("icon.png", b"\x89PNG"),
        ("og.png", b"\x89PNG"),
        ("robots.txt", b"User-agent: *\nSitemap: https://taskovpn-edge.tabasaranbusinessman.workers.dev/sitemap.xml\n"),
        ("sitemap.xml", b"<?xml version=\"1.0\"?>"),
    ):
        (site / name).write_bytes(data)
    apk = tmp_path / "TaskoVPN.apk"
    apk.write_bytes(b"APK-DATA")

    monkeypatch.setattr(worker, "SITE_DIR", site)
    monkeypatch.setattr(worker, "APK_SITE_FILE", apk)

    assert "TASKO VPN" in sales.get("/").get_data(as_text=True)
    assert sales.get("/styles.css").status_code == 200
    assert sales.get("/app.js").status_code == 200
    assert sales.get("/icon.png").status_code == 200
    og = sales.get("/og.png")
    assert og.status_code == 200
    assert og.data == b"\x89PNG"
    robots = sales.get("/robots.txt")
    assert robots.status_code == 200
    assert "Sitemap:" in robots.get_data(as_text=True)
    sitemap = sales.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "application/xml" in sitemap.headers["Content-Type"]
    verify = sales.get("/googleABC123_-xyz.html")
    assert verify.status_code == 200
    assert verify.get_data(as_text=True) == "google-site-verification: googleABC123_-xyz.html"
    assert sales.get("/googlebad!.html").status_code == 404
    download = sales.get("/download")
    assert download.status_code == 200
    assert download.data == b"APK-DATA"
    assert "TaskoVPN.apk" in download.headers["Content-Disposition"]


def test_site_session_accepts_bot_signed_link(sales, monkeypatch):
    from billing_bot.handler import BillingBot

    monkeypatch.setenv("LICENSE_SECRET", SECRET)
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.setattr(worker, "telegram_bot", None)

    class BotStub:
        token = ""

    auth = BillingBot._site_auth(BotStub(), 4242)

    assert sales.get("/api/site/session").status_code == 403
    assert sales.get("/api/site/session?auth=broken").status_code == 403
    response = sales.get("/api/site/session", query_string={"auth": auth})
    assert response.status_code == 200
    assert response.get_json()["user_id"] == 4242


def test_site_session_shows_only_own_license(sales, monkeypatch):
    from billing_bot.handler import BillingBot

    token = issue_license(SECRET, sub="abc", plan="m1", device="android", days=30)
    monkeypatch.setenv("LICENSE_SECRET", SECRET)
    monkeypatch.delenv("BOT_TOKEN", raising=False)

    class StoreStub:
        def recent_for_user(self, user_id, limit=5):
            return []

        def paid_count_for_user(self, user_id):
            return 2

        def get_user_promo(self, user_id):
            return "TASKO10"

        def referrals_count(self, user_id):
            return 3

    class BotStub:
        store = StoreStub()
        _licenses = {}

    BotStub._licenses = {"7": {"token": token}}

    class TelegramStub:
        _lock = __import__("threading").RLock()

        @staticmethod
        def get_bot():
            return BotStub()

    monkeypatch.setattr(worker, "telegram_bot", TelegramStub)
    auth = BillingBot._site_auth(BotStub(), 7)

    response = sales.get("/api/site/session", query_string={"auth": auth})

    assert response.status_code == 200
    body = response.get_json()
    assert body["license"]["plan"] == "m1"
    assert body["license"]["token_masked"].startswith("SVS1.")
    assert "SVS1." not in body["license"]["token_masked"].split("…")[1]
    assert body["payments_count"] == 2
    assert body["promo"] == "TASKO10"
    assert body["referrals"] == 3


def test_public_site_copy_is_russian():
    import re
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "site" / "index.html").read_text(encoding="utf-8")

    assert "TASKO VPN" in html
    assert "<title>TASKO VPN — быстрые узлы с автоподбором по пингу</title>" in html
    assert 'property="og:image"' in html
    assert 'content="https://taskovpn-edge.tabasaranbusinessman.workers.dev/og.png"' in html
    assert not re.search(r"[\u4e00-\u9fff]", html)


def test_public_site_import_matrix_only_supports_tasko_and_incy():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "site"
    html = (root / "index.html").read_text(encoding="utf-8")
    js = (root / "app.js").read_text(encoding="utf-8")

    assert 'data-app="taskovpn"' in html
    assert 'data-app="incy-android"' in html
    assert 'data-app="incy-ios"' in html
    assert 'data-guide="incy-android"' in html
    assert 'data-guide="incy-ios"' in html
    assert "iPhone и iPad: только INCY" in html

    forbidden = ("Hiddify", "v2rayNG", "Amnezia", "Streisand", "V2Box")
    for name in forbidden:
        assert not re.search(re.escape(name), html, re.I)
        assert name.lower() not in js.lower()
    assert "Happ" not in html
    assert "hiddify://" not in js
    assert "v2rayng://" not in js
    assert "amnezia://" not in js
    assert "'incy.txt'" in js
    assert "'auto_happ.txt'" in js



def test_daily_client_soft_limit(sales, monkeypatch):
    monkeypatch.setattr(worker, "HWID_ENFORCE_SUBS", True)
    token = issue_license(
        SECRET, sub="daily-limit", plan="m1", device="android", days=30, hwid=DEVICE_ID
    )
    url = f"/sub/auto_happ.txt?token={token}&device_id={DEVICE_ID}"

    for index in range(3):
        response = sales.get(url, headers={"User-Agent": f"tasko-test-{index}"})
        assert response.status_code == 200

    blocked = sales.get(url, headers={"User-Agent": "tasko-test-3"})
    assert blocked.status_code == 403

    known = sales.get(url, headers={"User-Agent": "tasko-test-0"})
    assert known.status_code == 200


def test_activation_urls_carry_device_id(sales):
    token = issue_license(
        SECRET, sub="device-url", plan="m1", device="android", days=30, hwid=DEVICE_ID
    )
    response = sales.get(f"/api/license?token={token}&device_id={DEVICE_ID}")
    assert response.status_code == 200

    body = response.get_json()
    assert body["device_id"] == DEVICE_ID
    assert "device_id=" in body["subscription_url"]
    assert "device_id=" in body["ios_url"]


def test_plans_expose_edge_and_origin_separately(sales):
    response = sales.get("/api/plans")
    assert response.status_code == 200
    body = response.get_json()
    assert body["public_base_url"] == "https://example.test"
    assert body["origin_base_url"] == "https://example.test"
    assert body["links"]["android_apk"] == "https://example.test/download"


def test_manual_node_pin_keeps_selected_happ_node(sales):
    token = issue_license(SECRET, sub="pin-node", plan="m1", device="android", days=30)
    response = sales.get(f"/sub/auto_happ.txt?token={token}&node=Test")
    assert response.status_code == 200
    links = [
        line for line in response.get_data(as_text=True).splitlines()
        if line.strip().startswith("vless://")
    ]
    assert len(links) == 1
    assert "example.test" in links[0]
