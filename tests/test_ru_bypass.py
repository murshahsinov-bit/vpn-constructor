"""Проверки бесплатных клиентских мер обхода для РФ и мобильного интернета."""

from datetime import date, timedelta

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker
from netrun_worker import ru_bypass


VISION = (
    "vless://u1@c.example:443?security=reality&type=tcp"
    "&flow=xtls-rprx-vision&pbk=K&sid=2&fp=chrome#Old"
)
XHTTP = (
    "vless://u2@x.example:443?security=reality&type=xhttp"
    "&path=%2Fgame&pbk=K&sid=2#XHTTP"
)


def make_client() -> dict:
    return {
        "name": "Тест",
        "token": "a" * 32,
        "expires_at": (date.today() + timedelta(days=30)).isoformat(),
    }


def test_harden_vless_link_sets_firefox_and_is_idempotent():
    first = ru_bypass.harden_vless_link(VISION)

    assert "fp=firefox" in first
    assert "fp=chrome" not in first
    assert "#Old" in first
    assert ru_bypass.harden_vless_link(first) == first


def test_harden_vless_link_does_not_touch_other_protocols():
    ss = "ss://YWVzLTI1Ni1nY206cGFzcw@host:8388#Server"
    assert ru_bypass.harden_vless_link(ss) == ss
    assert ru_bypass.harden_vless_link("") == ""


def test_harden_vless_link_handles_html_escaped_query():
    escaped = VISION.replace("&", "&amp;")
    hardened = ru_bypass.harden_vless_link(escaped)

    assert "&amp;" not in hardened
    assert "fp=firefox" in hardened
    assert "fp=chrome" not in hardened


def test_harden_feed_keeps_comments_and_names():
    feed = ("# comment\n" + VISION + "\nss://abc@host:8388#SS\n").encode("utf-8")
    result = ru_bypass.harden_feed(feed).decode("utf-8")

    assert result.splitlines()[0] == "# comment"
    assert "fp=firefox" in result
    assert "#SS" in result
    assert len(result.splitlines()) == 3


def test_pick_mobile_auto_prefers_xhttp_and_hardens():
    assert ru_bypass.transport_rank(XHTTP) < ru_bypass.transport_rank(VISION)
    chosen = ru_bypass.pick_mobile_auto([VISION, XHTTP])

    assert "u2@x.example" in chosen
    assert "fp=firefox" in chosen
    assert ru_bypass.pick_mobile_auto([]) is None


def test_incy_auto_has_single_server_with_firefox(monkeypatch):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "ios_links", lambda: [])
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (VISION.encode("utf-8"), f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/incy.txt?token=" + "a" * 32)
    lines = [line for line in response.data.decode("utf-8").splitlines() if line]

    assert response.status_code == 200
    assert len(lines) == 1
    assert lines[0].endswith("#Auto")
    assert "fp=firefox" in lines[0]
    assert "fragmentPackets=tlshello" in lines[0]


def test_android_feed_hardens_every_vless_link(monkeypatch):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "feed_links", lambda: [XHTTP])
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (VISION.encode("utf-8"), f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/auto_happ.txt?token=" + "a" * 32)
    lines = [line for line in response.data.decode("utf-8").splitlines() if line]

    assert response.status_code == 200
    assert len(lines) == 2
    assert all("fp=firefox" in line for line in lines)


def test_mobile_route_returns_one_xhttp_auto(monkeypatch):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "feed_links", lambda: [])
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: ((VISION + "\n" + XHTTP).encode("utf-8"), f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/mobile.txt?token=" + "a" * 32)
    lines = [line for line in response.data.decode("utf-8").splitlines() if line]

    assert response.status_code == 200
    assert len(lines) == 1
    assert lines[0].endswith("#Auto")
    assert "u2@x.example" in lines[0]
    assert "fp=firefox" in lines[0]
