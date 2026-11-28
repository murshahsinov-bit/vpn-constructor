# -*- coding: utf-8 -*-
"""Проверки комбайнера MTProto-прокси для карточки «Не работает Telegram?»."""
import base64
import json

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker


class FakeResponse:
    def __init__(self, text: str):
        self.text = text
        self.status_code = 200

    def raise_for_status(self):
        return None


@pytest.fixture(autouse=True)
def reset_proxy_cache():
    worker._TELEGRAM_PROXY_CACHE.update({"at": 0.0, "items": []})
    yield
    worker._TELEGRAM_PROXY_CACHE.update({"at": 0.0, "items": []})


def test_normalise_accepts_long_faketls_secret():
    secret = "ee" + "a" * 94
    item = worker._normalise_telegram_proxy(
        {"server": "proxy.example.test", "port": 8443, "secret": secret}
    )

    assert item is not None
    assert item["server"] == "proxy.example.test"
    assert item["port"] == 8443
    assert item["secret"] == secret
    assert item["url"].startswith("tg://proxy?server=proxy.example.test&port=8443&secret=ee")


def test_normalise_accepts_base64_secret_and_connect_url():
    secret = base64.b64encode(b"0123456789abcdef").decode()
    item = worker._normalise_telegram_proxy(
        {
            "host": "proxy.example.test",
            "connect_url": (
                "https://t.me/proxy?server=proxy.example.test&port=443&secret="
                + secret.replace("=", "%3D")
            ),
        }
    )

    assert item is not None
    assert item["server"] == "proxy.example.test"
    assert item["port"] == 443
    assert item["secret"] == secret
    assert "%3D" in item["url"]


def test_normalise_rejects_bad_entries():
    good = "a" * 32
    assert worker._normalise_telegram_proxy({"server": "x.test", "port": 0, "secret": good}) is None
    assert worker._normalise_telegram_proxy({"server": "x.test", "port": 443, "secret": "short"}) is None
    assert worker._normalise_telegram_proxy({"server": "x y.test", "port": 443, "secret": good}) is None
    assert worker._normalise_telegram_proxy(
        {"server": "x.test", "port": 443, "secret": good, "status": "down"}
    ) is None


def test_parse_public_proxy_links():
    tg = worker._parse_telegram_proxy_link(
        "tg://proxy?server=proxy.example.test&port=8443&secret=" + "b" * 32
    )
    web = worker._parse_telegram_proxy_link(
        "https://t.me/proxy?server=proxy.example.test&port=443&secret=" + "c" * 32
    )
    assert tg is not None and web is not None
    assert tg["port"] == "8443"
    assert web["port"] == "443"
    assert worker._parse_telegram_proxy_link("# comment") is None
    assert worker._parse_telegram_proxy_link("https://example.org/not-a-proxy") is None


def test_merge_sources_dedupes_filters_and_caps(monkeypatch):
    secret = "d" * 32
    primary = {"server": "a.test", "port": 443, "secret": secret, "status": "up"}
    dead = {"server": "dead.test", "port": 443, "secret": secret, "status": "dead"}
    sources = {
        "https://primary.test/json": FakeResponse(json.dumps({"proxies": [primary, dead]})),
        "https://links.test/top.txt": FakeResponse(
            "\n".join(
                [
                    "# public list",
                    "tg://proxy?server=a.test&port=443&secret=" + secret,
                    "https://t.me/proxy?server=b.test&port=8443&secret=" + "e" * 32,
                ]
            )
        ),
    }
    monkeypatch.setattr(worker, "TELEGRAM_PROXY_SOURCES", list(sources))
    monkeypatch.setattr(worker.requests, "get", lambda url, **kwargs: sources[url])

    items = worker._fetch_telegram_proxies()

    servers = [item["server"] for item in items]
    assert servers == ["a.test", "b.test"]
    assert all(item["port"] in (443, 8443) for item in items)
    assert "dead.test" not in servers


def test_one_failed_source_does_not_break_others(monkeypatch, caplog):
    secret = "f" * 32

    def fake_get(url, **kwargs):
        if url.endswith("broken.test"):
            raise RuntimeError("source offline")
        return FakeResponse(json.dumps([{"server": "ok.test", "port": 443, "secret": secret}]))

    monkeypatch.setattr(
        worker,
        "TELEGRAM_PROXY_SOURCES",
        ["https://broken.test/list.json", "https://ok.test/list.json"],
    )
    monkeypatch.setattr(worker.requests, "get", fake_get)

    with caplog.at_level("WARNING", logger="netrun-worker"):
        items = worker._fetch_telegram_proxies()

    assert [item["server"] for item in items] == ["ok.test"]
    assert secret not in caplog.text
    assert "RuntimeError" not in caplog.text


def test_ttl_cache_avoids_refetch(monkeypatch):
    calls = []
    secret = "g" * 32

    def fake_fetch():
        calls.append(1)
        return [{"server": "cached.test", "port": 443, "secret": secret, "ours": False,
                 "url": worker._telegram_proxy_url("cached.test", 443, secret)}]

    monkeypatch.setattr(worker, "_fetch_telegram_proxies", fake_fetch)
    monkeypatch.setattr(worker, "TELEGRAM_PROXY_TTL", 100)
    clock = iter([100.0, 150.0, 250.0])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(clock))

    assert len(worker._telegram_proxies()) == 1
    assert len(worker._telegram_proxies()) == 1
    assert len(calls) == 1
    worker._telegram_proxies()
    assert len(calls) == 2


def test_endpoint_contract_and_cache_header(monkeypatch):
    secret = "1" * 32
    monkeypatch.setattr(
        worker,
        "TELEGRAM_PROXY_SOURCES",
        ["https://source.test/list.json"],
    )
    monkeypatch.setattr(
        worker.requests,
        "get",
        lambda url, **kwargs: FakeResponse(
            json.dumps([{"server": "api.test", "port": 443, "secret": secret}])
        ),
    )

    response = worker.app.test_client().get("/api/telegram/proxies")
    body = response.get_json()

    assert response.status_code == 200
    assert body["count"] == len(body["proxies"]) == 1
    assert body["proxies"][0]["server"] == "api.test"
    assert response.headers["Cache-Control"] == "public, max-age=300"
