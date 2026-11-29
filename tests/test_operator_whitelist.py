"""Проверки operator-aware белых списков для Auto-режима."""

from datetime import date, timedelta

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker
from netrun_worker import operator_whitelist as ow


MTS_TCP = (
    "vless://u1@mts.example:443?security=reality&type=tcp"
    "&flow=xtls-rprx-vision&pbk=K&sid=2&fp=firefox&sni=yandex.ru#Other"
)
OTHER_TCP = (
    "vless://u2@other.example:443?security=reality&type=tcp"
    "&flow=xtls-rprx-vision&pbk=K&sid=2&fp=firefox&sni=example.com#Other"
)


def make_client() -> dict:
    return {
        "name": "Тест",
        "token": "a" * 32,
        "expires_at": (date.today() + timedelta(days=30)).isoformat(),
    }


def patch_assets(monkeypatch, feed: str = MTS_TCP + "\n" + OTHER_TCP):
    monkeypatch.setattr(worker, "authorize_token", lambda _token: make_client())
    monkeypatch.setattr(worker.free_nodes, "ios_links", lambda: [])
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (feed.encode("utf-8"), f"test:{name}", False),
    )


def test_normalize_plmn_accepts_dashed_and_digits():
    assert ow.normalize_plmn("250-01") == "250-01"
    assert ow.normalize_plmn("25001") == "250-01"
    assert ow.normalize_plmn("250 99") == "250-99"
    assert ow.normalize_plmn("") == ""
    assert ow.normalize_plmn("bad") == ""


def test_operator_for_plmn_maps_russian_operators():
    assert ow.operator_for_plmn("25001")["name"] == "МТС"
    assert ow.operator_for_plmn("25002")["name"] == "МегаФон"
    assert ow.operator_for_plmn("25099")["name"] == "Билайн"
    assert ow.operator_for_plmn("25020")["name"] == "t2 / Tele2"
    assert ow.operator_for_plmn("99999")["name"] == "Другой оператор"


def test_score_link_prefers_operator_sni_and_transport():
    data = ow.load_data()
    profile = ow.operator_for_plmn("250-01", data)
    assert ow.score_link(MTS_TCP, profile, data) > ow.score_link(OTHER_TCP, profile, data)
    assert ow.score_link("ss://abc@host:8388#SS", profile, data) == -1


def test_pick_operator_links_returns_hardened_deduped_links():
    picked = ow.pick_operator_links([OTHER_TCP, MTS_TCP, MTS_TCP], "25001", limit=2)
    assert len(picked) == 2
    assert "u1@mts.example" in picked[0]
    assert "fp=firefox" in picked[0]


def test_operator_feed_puts_best_link_first():
    feed, name = ow.operator_feed(
        (MTS_TCP + "\n" + OTHER_TCP).encode("utf-8"), "250-01", limit=2
    )
    lines = feed.splitlines()
    assert name == "МТС"
    assert lines[0].endswith("#Auto · МТС")
    assert "u1@mts.example" in lines[0]
    assert lines[1].endswith("#Запас 1 · МТС")


def test_routing_domains_include_operator_and_shared_sni():
    domains = ow.routing_domains("250-01")
    assert "yandex.ru" in domains
    assert "gosuslugi.ru" in domains
    assert len(domains) == len(set(domains))


def test_incy_route_honors_operator_param(monkeypatch):
    patch_assets(monkeypatch)

    response = worker.app.test_client().get(
        "/sub/incy.txt?token=" + "a" * 32 + "&operator=25001"
    )
    lines = [line for line in response.data.decode("utf-8").splitlines() if line]

    assert response.status_code == 200
    assert response.headers["X-Operator-PLMN"] == "250-01"
    assert response.headers["X-Operator-Name"] == "250-01"
    assert lines[0].endswith("#Auto 1")
    assert "u1@mts.example" in lines[0]
    assert "fp=firefox" in lines[0]


def test_operator_txt_route_returns_operator_auto(monkeypatch):
    patch_assets(monkeypatch)

    response = worker.app.test_client().get(
        "/sub/operator.txt?token=" + "a" * 32 + "&plmn=250-01"
    )
    lines = [line for line in response.data.decode("utf-8").splitlines() if line]

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/plain")
    assert response.headers["X-Operator-Name"] == "250-01"
    assert lines[0].endswith("#Auto · МТС")
    assert "u1@mts.example" in lines[0]


def test_auto_happ_route_switches_to_operator_feed(monkeypatch):
    patch_assets(monkeypatch)

    response = worker.app.test_client().get(
        "/sub/auto_happ.txt?token=" + "a" * 32 + "&operator=25001"
    )
    lines = [line for line in response.data.decode("utf-8").splitlines() if line]

    assert response.status_code == 200
    assert response.headers["X-Operator-PLMN"] == "250-01"
    assert lines[0].endswith("#Auto · МТС")
