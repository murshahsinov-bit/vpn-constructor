import base64
from datetime import date, timedelta

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker


def make_client(days: int = 30) -> dict:
    return {
        "name": "Тест",
        "token": "a" * 32,
        "expires_at": (date.today() + timedelta(days=days)).isoformat(),
    }


def test_core_subscription_headers(monkeypatch):
    monkeypatch.delenv("PROFILE_TITLE", raising=False)
    monkeypatch.delenv("SUPPORT_URL", raising=False)
    monkeypatch.delenv("PROFILE_WEB_PAGE_URL", raising=False)
    monkeypatch.setattr(worker, "HWID_ENFORCE_SUBS", True)
    client = make_client(days=30)

    headers = worker.build_subscription_headers(client)

    assert headers["profile-title"] == "TASKO VPN"
    assert len(headers["profile-title"]) <= 25
    assert headers["profile-update-interval"] == "1"
    assert headers["hide-url"] == "1"
    assert headers["subscription-always-hwid-enable"] == "1"
    assert headers["no-limit-xhttp-enabled"] == "1"

    userinfo = headers["subscription-userinfo"]
    assert "upload=0" in userinfo
    assert "download=0" in userinfo
    assert "total=107374182400" in userinfo
    assert f"expire={worker._expire_unix(client['expires_at'])}" in userinfo

    # До истечения больше 3 дней — баннер не включаем.
    assert "sub-expire" not in headers
    assert "announce" not in headers

    # HTTP-заголовки обязаны быть latin-1: кириллица допускается только в base64.
    for value in headers.values():
        value.encode("latin-1")


def test_hwid_header_hidden_when_enforcement_off(monkeypatch):
    monkeypatch.setattr(worker, "HWID_ENFORCE_SUBS", False)
    headers = worker.build_subscription_headers(make_client())
    assert "subscription-always-hwid-enable" not in headers


def test_expire_banner_and_button(monkeypatch):
    monkeypatch.setenv("SUB_EXPIRE_BUTTON_LINK", "https://t.me/your_bot")
    client = make_client(days=2)

    headers = worker.build_subscription_headers(client)

    assert headers["sub-expire"] == "1"
    assert headers["sub-expire-button-link"] == "https://t.me/your_bot"

    encoded = headers["announce"].removeprefix("base64:")
    message = base64.b64decode(encoded).decode("utf-8")
    assert "Подписка истекает" in message
    assert client["expires_at"] in message


def test_optional_headers_only_when_set(monkeypatch):
    monkeypatch.setenv("SUPPORT_URL", "https://t.me/support")
    monkeypatch.setenv("PROFILE_WEB_PAGE_URL", "https://example.com/tariff")
    monkeypatch.setenv("PROFILE_TITLE", "Мой VPN")

    headers = worker.build_subscription_headers(make_client())

    assert headers["support-url"] == "https://t.me/support"
    assert headers["profile-web-page-url"] == "https://example.com/tariff"

    # Кириллица в HTTP-заголовке недопустима: Happ/INCY понимают base64.
    assert headers["profile-title"].startswith("base64:")
    decoded = base64.b64decode(
        headers["profile-title"].removeprefix("base64:")
    ).decode("utf-8")
    assert decoded == "Мой VPN"


def test_auto_json_route_returns_headers(monkeypatch):
    client = make_client(days=30)
    monkeypatch.setattr(worker, "authorize_token", lambda _token: client)
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (b'{"outbounds": []}', f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/auto.json?token=" + "a" * 32)

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["profile-title"] == "TASKO VPN"
    assert "subscription-userinfo" in response.headers
    assert response.headers["hide-url"] == "1"


def test_txt_routes_return_plain_text(monkeypatch):
    client = make_client(days=30)
    monkeypatch.setattr(worker, "authorize_token", lambda _token: client)
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (b"vless://uuid@example.com:443?type=tcp#Test", f"test:{name}", False),
    )

    for path in (
        "/sub/auto.txt",
        "/sub/auto_happ.txt",
        "/sub/whitelist.txt",
        "/sub/whitelist_happ.txt",
    ):
        response = worker.app.test_client().get(path + "?token=" + "a" * 32)
        assert response.status_code == 200
        assert response.headers["Content-Type"].startswith("text/plain")
        assert response.headers["profile-title"] == "TASKO VPN"
        assert b"vless://" in response.data


def test_webrtc_route_contains_socks_address(monkeypatch):
    client = make_client(days=30)
    monkeypatch.setattr(worker, "authorize_token", lambda _token: client)
    monkeypatch.setenv("WEBRTC_SOCKS5", "socks5://user:pass@203.0.113.5:1080")

    response = worker.app.test_client().get(
        "/sub/webrtc.txt?token=" + "a" * 32
    )

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/plain")
    assert b"socks5://user:pass@203.0.113.5:1080" in response.data


def test_invalid_token_is_forbidden(monkeypatch):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: None)

    response = worker.app.test_client().get(
        "/sub/auto.json?token=" + "a" * 32
    )

    assert response.status_code == 403


# --------------------------------------------------------------------------- #
# Аккаунт TASKO VPN (Firebase UID / e-mail) и iOS-подписка
# --------------------------------------------------------------------------- #

FIREBASE_UID = "Zx8Qw3Er5Ty7Ui9Op1As3Df5Gh7J"  # 28 символов, как настоящий UID


def test_account_authorization_accepts_uid_and_email():
    assert worker.authorize_account(FIREBASE_UID) is not None
    assert worker.authorize_account("user@example.com") is not None
    assert worker.authorize_account("  user@example.com  ") is not None


@pytest.mark.parametrize(
    "value",
    ["", "short", "bad user!", "no-at-sign.example.com", "x" * 300, "<script>"],
)
def test_account_authorization_rejects_invalid_values(value):
    assert worker.authorize_account(value) is None


def test_user_param_returns_happ_subscription(monkeypatch):
    monkeypatch.setattr(worker, "ALLOW_USER_AUTH", True)
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (
            b"vless://uuid@example.com:443?type=tcp#Test",
            f"test:{name}",
            False,
        ),
    )

    response = worker.app.test_client().get("/sub/auto_happ.txt?user=" + FIREBASE_UID)

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/plain")
    assert b"vless://" in response.data
    assert response.headers["subscription-userinfo"].startswith("upload=0")


def test_user_param_with_garbage_is_forbidden():
    response = worker.app.test_client().get("/sub/auto_happ.txt?user=not-an-account")

    assert response.status_code == 403


def test_incy_link_keeps_only_tcp_reality_vision():
    vision = (
        "vless://u3@c.example:443?security=reality&sni=c.example&type=tcp"
        "&flow=xtls-rprx-vision&pbk=K&sid=2&fp=chrome"
        "&fragment=50-100,10-20,tlshello#Berlin"
    )
    prepared = worker.incy_link(vision)

    assert prepared is not None
    assert "type=tcp" in prepared
    assert "flow=xtls-rprx-vision" in prepared
    assert "fragmentPackets=tlshello" in prepared
    assert "fragmentLength=100-200" in prepared
    assert "fragmentInterval=10-20" in prepared
    assert "fragment=50-100" not in prepared

    assert worker.incy_link(
        "vless://u1@a.example:443?security=reality&type=xhttp&path=%2Fx#XHTTP"
    ) is None
    assert worker.incy_link(
        "vless://u2@b.example:443?security=tls&type=ws&path=%2Fws#WS"
    ) is None
    assert worker.incy_link(
        "vless://u4@d.example:443?security=reality&type=tcp&pbk=K#NoVision"
    ) is None


def test_incy_route_filters_and_sets_fragmentation(monkeypatch):
    source = "\n".join(
        [
            "vless://u1@a.example:443?security=reality&type=xhttp&path=%2Fx#XHTTP",
            "vless://u2@b.example:443?security=tls&type=ws&path=%2Fws#WS",
            (
                "vless://u3@c.example:443?security=reality&sni=c.example&type=raw"
                "&flow=xtls-rprx-vision&pbk=K&sid=2#🇩🇪 Berlin"
            ),
        ]
    )
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "FEED_LIMIT", 0)
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (source.encode("utf-8"), f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/incy.txt?token=" + "a" * 32)

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/plain")
    assert response.headers["profile-title"] == "TASKO VPN Auto"

    lines = [line for line in response.data.decode("utf-8").splitlines() if line]
    assert len(lines) == 1
    auto = lines[0]
    assert auto.endswith("#Auto 1")
    assert "u3@c.example" in auto
    assert "type=tcp" in auto
    assert "flow=xtls-rprx-vision" in auto
    assert "fragmentPackets=tlshello" in auto
    assert "fragmentLength=100-200" in auto
    assert "fragmentInterval=10-20" in auto
    assert "xhttp" not in auto
    assert "type=ws" not in auto


def test_incy_route_accepts_user_param(monkeypatch):
    monkeypatch.setattr(worker, "ALLOW_USER_AUTH", True)
    source = (
        b"vless://u3@c.example:443?security=reality&type=tcp"
        b"&flow=xtls-rprx-vision&pbk=K#Berlin"
    )
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (source, f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/incy.txt?user=" + FIREBASE_UID)

    assert response.status_code == 200
    assert b"fragmentPackets=tlshello" in response.data


def test_happ_auto_route_returns_single_auto_server(monkeypatch):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "FEED_LIMIT", 0)
    source = (
        "vless://u9@h.example:443?security=reality&type=raw"
        "&flow=xtls-rprx-vision&pbk=K&sid=2&fp=firefox"
        "&fragment=100-200,10-20,tlshello#Old"
    )
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (source.encode("utf-8"), f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/happ_auto.txt?token=" + "a" * 32)

    assert response.status_code == 200
    assert response.headers["profile-title"] == "TASKO VPN Auto"
    lines = [line for line in response.data.decode("utf-8").splitlines() if line]
    assert len(lines) == 1
    assert lines[0].endswith("#Auto")
    assert "fragment=100-200,10-20,tlshello" in lines[0]


def test_incy_auto_prefers_curated_feed(monkeypatch):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "FEED_LIMIT", 0)
    curated = (
        "vless://fast@fast.example:443?security=reality&type=tcp"
        "&flow=xtls-rprx-vision&pbk=K&sid=2#Fast"
    )
    fallback = (
        "vless://slow@slow.example:443?security=reality&type=tcp"
        "&flow=xtls-rprx-vision&pbk=K&sid=2#Slow"
    )

    def fake_get_asset(name):
        data = curated if name == "auto_ios.txt" else fallback
        return data.encode("utf-8"), f"test:{name}", False

    monkeypatch.setattr(worker, "get_asset", fake_get_asset)

    response = worker.app.test_client().get("/sub/incy.txt?token=" + "a" * 32)

    assert response.status_code == 200
    body = response.data.decode("utf-8")
    lines = [line for line in body.splitlines() if line.strip()]
    assert len(lines) == 2
    assert [line.rsplit("#", 1)[-1] for line in lines] == ["Auto 1", "Auto 2"]
    assert {line.split("@", 1)[1].split(":")[0] for line in lines} == {
        "fast.example",
        "slow.example",
    }


def test_incy_route_is_forbidden_without_credentials():
    response = worker.app.test_client().get("/sub/incy.txt")

    assert response.status_code == 403


def test_incy_route_reports_empty_source(monkeypatch):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "FEED_LIMIT", 0)
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (b"vless://u1@a.example:443?security=reality&type=xhttp", "test", False),
    )

    response = worker.app.test_client().get("/sub/incy.txt?token=" + "a" * 32)

    assert response.status_code == 503



def test_reorder_top_is_stable_per_token():
    items = [str(i) for i in range(40)]
    first = worker._reorder_top(items, "SVS1TOKEN00000001", "incy")
    again = worker._reorder_top(items, "SVS1TOKEN00000001", "incy")
    other = worker._reorder_top(items, "SVS1TOKEN00000002", "incy")

    assert first == again
    assert first != other
    assert sorted(first[:30]) == sorted(items[:30])
    assert first[30:] == items[30:]


def test_reorder_feed_keeps_comments_on_top():
    data = b"#Title\nvless://u1@a.example\nvless://u2@b.example\n"
    ordered = worker._reorder_feed(data, "SVS1TOKEN00000001").decode()
    lines = [line for line in ordered.splitlines() if line.strip()]

    assert lines[0] == "#Title"
    assert sorted(lines[1:]) == sorted([
        "vless://u1@a.example",
        "vless://u2@b.example",
    ])
