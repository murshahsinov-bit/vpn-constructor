# -*- coding: utf-8 -*-
"""Тесты отдельного источника публичных узлов."""

import base64
import json

import pytest

from netrun_worker import free_nodes


GOOD_LINKS = [
    "vless://id@host.example:443?type=xhttp#Alpha",
    "ss://YWVzLTEyOC1nY206cGFzcw@ss.example:8388#Beta",
    "trojan://pw@tr.example:443#Gamma",
]


def test_parse_links_deduplicates_and_keeps_order():
    raw = "\n".join(
        GOOD_LINKS
        + ["vless://id@host.example:443?type=xhttp#Duplicate", "not a link", "http://plain.example"]
    )
    assert free_nodes.parse_links(raw) == GOOD_LINKS


def test_parse_links_decodes_base64_subscription():
    encoded = base64.b64encode("\n".join(GOOD_LINKS).encode("utf-8")).decode("ascii")
    assert free_nodes.parse_links(encoded) == GOOD_LINKS


def test_parse_links_cleans_control_characters():
    raw = "vless://,\nvmess://payload@example.test:443#Good\x00bad"
    links = free_nodes.parse_links(raw)
    assert len(links) == 1
    assert "\x00" not in links[0]
    assert links[0].startswith("vmess://")


def test_snapshot_uses_ttl_cache(monkeypatch):
    calls = []

    def fake_fetch(source):
        calls.append(source["name"])
        return ["vless://id@" + source["name"] + ".example:443#node"], "ok"

    monkeypatch.setattr(
        free_nodes,
        "SOURCES",
        ({"name": "a", "url": "https://example.test/a"}, {"name": "b", "url": "https://example.test/b"}),
    )
    monkeypatch.setattr(free_nodes, "_fetch_source", fake_fetch)
    monkeypatch.setattr(free_nodes, "_cache", {"ts": 0.0, "snapshot": None})

    first = free_nodes.snapshot(force=True)
    second = free_nodes.snapshot()

    assert first["count"] == 2
    assert second["count"] == 2
    assert sorted(calls) == ["a", "b"]  # второй вызов не ходил в сеть
    assert first["stale"] is False


def test_snapshot_falls_back_to_stale_cache(monkeypatch):
    cached = {
        "nodes": GOOD_LINKS,
        "count": len(GOOD_LINKS),
        "protocols": {"vless": 1, "ss": 1, "trojan": 1},
        "sources": [{"name": "a", "status": "ok", "count": 3}],
        "updated_at": "2026-11-27T00:00:00+00:00",
        "stale": False,
    }
    monkeypatch.setattr(free_nodes, "_cache", {"ts": 0.0, "snapshot": cached})
    monkeypatch.setattr(free_nodes, "SOURCES", ({"name": "a", "url": "https://example.test/a"},))

    def broken(source):
        raise RuntimeError("network down")

    monkeypatch.setattr(free_nodes, "_fetch_source", broken)

    result = free_nodes.snapshot(force=True)
    assert result["stale"] is True
    assert result["count"] == len(GOOD_LINKS)
    assert result["sources"][0]["status"] == "error"


def test_prebuilt_snapshot_is_readable(tmp_path, monkeypatch):
    path = tmp_path / "free_snapshot.json"
    path.write_text(json.dumps({"nodes": GOOD_LINKS, "count": len(GOOD_LINKS)}), encoding="utf-8")
    monkeypatch.setattr(free_nodes, "SNAPSHOT_FILE", path)
    assert free_nodes._load_prebuilt_snapshot()["count"] == len(GOOD_LINKS)


def test_cached_snapshot_triggers_background_refresh(monkeypatch):
    monkeypatch.setattr(free_nodes, "_cache", {"ts": 0.0, "snapshot": None})
    started = []
    monkeypatch.setattr(free_nodes, "start_refresh", lambda: started.append(True) or True)

    result = free_nodes.cached_snapshot()

    assert result["count"] == 0
    assert result["stale"] is True
    assert started == [True]


def test_all_discovered_sources_are_loaded():
    urls = [source["url"] for source in free_nodes.SOURCES]
    names = [source["name"] for source in free_nodes.SOURCES]
    assert len(urls) >= 200
    assert len(urls) == len(set(urls))
    assert len(names) == len(set(names))
    assert all(url.startswith(("http://", "https://")) for url in urls)
    assert all("\t" not in name and "\n" not in name for name in names)


def test_metadata_source_counts(monkeypatch):
    monkeypatch.setattr(
        free_nodes,
        "snapshot",
        lambda: {
            "nodes": GOOD_LINKS,
            "count": len(GOOD_LINKS),
            "protocols": {"vless": 3},
            "sources": [
                {"name": "a", "status": "ok", "count": 2},
                {"name": "b", "status": "error", "count": 0},
            ],
            "updated_at": "now",
            "stale": False,
        },
    )
    meta = free_nodes.metadata()
    assert meta["source_count"] == 2
    assert meta["source_ok"] == 1


def test_metadata_never_exposes_raw_links(monkeypatch):
    monkeypatch.setattr(
        free_nodes,
        "snapshot",
        lambda: {
            "nodes": GOOD_LINKS,
            "count": len(GOOD_LINKS),
            "protocols": {"vless": 1},
            "sources": [],
            "updated_at": "now",
            "stale": False,
        },
    )
    meta = free_nodes.metadata()
    assert "nodes" not in meta
    assert meta["count"] == len(GOOD_LINKS)
    assert all(link not in str(meta) for link in GOOD_LINKS)
    assert meta["disclaimer"]


def test_subscription_is_base64_v2rayn():
    snap = {"nodes": GOOD_LINKS}
    raw = base64.b64decode(free_nodes.subscription(snap)).decode("utf-8")
    assert all(link in raw for link in GOOD_LINKS)
    assert "TASKO VPN" in raw


def test_public_free_node_routes(monkeypatch):
    flask = pytest.importorskip("flask")
    assert flask is not None
    import netrun_worker.app as worker

    snap = {
        "nodes": GOOD_LINKS,
        "count": len(GOOD_LINKS),
        "protocols": {"vless": 1, "ss": 1, "trojan": 1},
        "sources": [{"name": "a", "status": "ok", "count": 3}],
        "updated_at": "now",
        "stale": True,
    }
    monkeypatch.setattr(free_nodes, "cached_snapshot", lambda: snap)

    client = worker.app.test_client()
    meta_response = client.get("/api/free-nodes")
    assert meta_response.status_code == 200
    meta = meta_response.get_json()
    assert meta["count"] == len(GOOD_LINKS)
    assert meta["subscription_url"].endswith("/sub/free.txt")
    assert "nodes" not in meta

    sub_response = client.get("/sub/free.txt")
    assert sub_response.status_code == 200
    assert sub_response.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert sub_response.headers["X-Config-Stale"] == "1"
    assert all(link in base64.b64decode(sub_response.data).decode("utf-8") for link in GOOD_LINKS)
