# -*- coding: utf-8 -*-
"""Тесты внутреннего резервного пула узлов."""

import base64
import json

import pytest

from netrun_worker import free_nodes


@pytest.fixture(autouse=True)
def _disable_real_health_probe(monkeypatch):
    """Юнит-тесты не должны стучаться в реальные сети."""
    monkeypatch.setattr(free_nodes, "HEALTH_CHECK", False)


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
    payload = base64.b64encode(
        b'{"v":"2","ps":"Good","add":"host.example","port":"443","id":"uuid"}'
    ).decode("ascii")
    raw = f"vless://,\nvmess://{payload}@example.test:443#Good\x00bad"
    links = free_nodes.parse_links(raw)
    assert len(links) == 1
    assert "\x00" not in links[0]
    assert links[0].startswith("vmess://")


def test_parse_links_drops_shadowsocks_without_password():
    raw = "\n".join(
        [
            GOOD_LINKS[1],
            "ss://8908d1a1-f01e-4192-b4da-d7b411560c09@bad.example:2087?path=%2F#Broken",
            "ss://aes-256-gcm:@empty.example:8388#Empty",
        ]
    )
    assert free_nodes.parse_links(raw) == [GOOD_LINKS[1]]


def test_parse_links_drops_shadowsocks_with_unknown_cipher():
    raw = "\n".join(
        [
            GOOD_LINKS[1],
            "ss://Join_Bedin:secret@bad.example:8388#Unknown",
            "ss://not-a-cipher:secret@bad.example:8388#Unknown2",
        ]
    )
    assert free_nodes.parse_links(raw) == [GOOD_LINKS[1]]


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
    monkeypatch.setattr(free_nodes, "REMOTE_SNAPSHOT_URL", "")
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
    monkeypatch.setattr(free_nodes, "REMOTE_SNAPSHOT_URL", "")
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
    monkeypatch.setattr(free_nodes, "REMOTE_SNAPSHOT_URL", "")
    monkeypatch.setattr(free_nodes, "_cache", {"ts": 0.0, "snapshot": None})
    started = []
    monkeypatch.setattr(free_nodes, "start_refresh", lambda: started.append(True) or True)

    result = free_nodes.cached_snapshot()

    assert result["count"] == 0
    assert result["stale"] is True
    assert started == [True]


def test_expired_cache_marked_stale(monkeypatch):
    cached = {"nodes": GOOD_LINKS, "count": len(GOOD_LINKS), "stale": False}
    monkeypatch.setattr(free_nodes, "REMOTE_SNAPSHOT_URL", "")
    monkeypatch.setattr(free_nodes, "_cache", {"ts": 0.0, "snapshot": cached})
    monkeypatch.setattr(free_nodes, "start_refresh", lambda: True)

    result = free_nodes.cached_snapshot()

    assert result["stale"] is True
    assert result["count"] == len(GOOD_LINKS)


def test_prebuilt_snapshot_age_uses_updated_at_not_process_start(monkeypatch, tmp_path):
    path = tmp_path / "free_snapshot.json"
    path.write_text(
        json.dumps(
            {
                "nodes": GOOD_LINKS,
                "count": len(GOOD_LINKS),
                "updated_at": "2020-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(free_nodes, "SNAPSHOT_FILE", path)
    data = free_nodes._load_prebuilt_snapshot()
    assert free_nodes._snapshot_age_seconds(data) > 1_000_000


def test_all_discovered_sources_are_loaded():
    urls = [source["url"] for source in free_nodes.SOURCES]
    names = [source["name"] for source in free_nodes.SOURCES]
    assert len(urls) >= 200
    assert len(urls) == len(set(urls))
    assert len(names) == len(set(names))
    assert all(url.startswith(("http://", "https://")) for url in urls)
    assert all("\t" not in name and "\n" not in name for name in names)


def test_feed_links_are_limited(monkeypatch):
    monkeypatch.setattr(
        free_nodes,
        "cached_snapshot",
        lambda: {"nodes": GOOD_LINKS + GOOD_LINKS},
    )
    assert free_nodes.feed_links(2) == GOOD_LINKS[:2]
    assert free_nodes.feed_links(0) == []


def test_feed_links_health_filter_drops_dead_nodes(monkeypatch):
    monkeypatch.setattr(free_nodes, "HEALTH_CHECK", True)
    monkeypatch.setattr(
        free_nodes,
        "cached_snapshot",
        lambda: {"nodes": GOOD_LINKS},
    )
    monkeypatch.setattr(
        free_nodes,
        "_tcp_alive",
        lambda link: "Alpha" in link,
    )
    assert free_nodes.feed_links(3) == [GOOD_LINKS[0]]


def test_feed_links_keep_cache_when_health_check_finds_nothing(monkeypatch):
    monkeypatch.setattr(free_nodes, "HEALTH_CHECK", True)
    monkeypatch.setattr(
        free_nodes,
        "cached_snapshot",
        lambda: {"nodes": GOOD_LINKS},
    )
    monkeypatch.setattr(free_nodes, "_tcp_alive", lambda link: False)
    assert free_nodes.feed_links(3) == GOOD_LINKS[:3]


def test_feed_links_skip_nodes_with_invalid_host(monkeypatch):
    broken = "vless://id@" + "a" * 100 + ".example:443#Broken"
    monkeypatch.setattr(
        free_nodes,
        "cached_snapshot",
        lambda: {"nodes": [broken] + GOOD_LINKS},
    )
    assert free_nodes.feed_links() == GOOD_LINKS


def test_feed_links_skip_broken_shadowsocks_from_prebuilt_snapshot(monkeypatch):
    broken = "ss://uuid-like-key@bad.example:2087?path=%2F#Broken"
    monkeypatch.setattr(
        free_nodes,
        "cached_snapshot",
        lambda: {"nodes": [broken] + GOOD_LINKS},
    )
    assert free_nodes.feed_links() == GOOD_LINKS


def test_geoip_ignores_invalid_hostnames():
    from netrun_worker.geoip import country_code

    assert country_code("a" * 100 + ".example") is None


def test_ios_links_keep_only_compatible_profiles(monkeypatch):
    compatible = (
        "vless://id@reality.example:443?type=tcp&security=reality"
        "&flow=xtls-rprx-vision&sni=example.test#Auto"
    )
    monkeypatch.setattr(
        free_nodes,
        "cached_snapshot",
        lambda: {"nodes": [GOOD_LINKS[0], compatible]},
    )
    assert free_nodes.ios_links() == [compatible]


def test_no_public_reserve_routes():
    pytest.importorskip("flask")
    import netrun_worker.app as worker

    client = worker.app.test_client()
    assert client.get("/api/free-nodes").status_code in (404, 405)
    assert client.get("/sub/free.txt").status_code == 404


def test_reserve_nodes_are_merged_into_paid_feed(monkeypatch):
    pytest.importorskip("flask")
    import netrun_worker.app as worker

    monkeypatch.setattr(worker, "_authorize_request", lambda: ("token", {}))
    monkeypatch.setattr(free_nodes, "feed_links", lambda: GOOD_LINKS)
    monkeypatch.setattr(worker, "get_asset", lambda name: (b"# TASKO VPN\n", "test", False))

    response = worker.app.test_client().get("/sub/auto_happ.txt")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for link in GOOD_LINKS:
        assert link.split("#")[0] in body
    assert "# TASKO VPN" in body


def test_ios_auto_includes_curated_and_reserve_profiles(monkeypatch):
    pytest.importorskip("flask")
    import netrun_worker.app as worker

    compatible = (
        "vless://id@reality.example:443?type=tcp&security=reality"
        "&flow=xtls-rprx-vision&sni=example.test#%F0%9F%87%BA%F0%9F%87%B8%20Reserve"
    )
    monkeypatch.setattr(worker, "_authorize_request", lambda: ("token", {}))
    monkeypatch.setattr(free_nodes, "ios_links", lambda: [compatible])
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (
            b"vless://id@curated.example:443?type=tcp&security=reality"
            b"&flow=xtls-rprx-vision&sni=example.test#Curated\n",
            "test",
            False,
        ),
    )

    response = worker.app.test_client().get("/sub/incy.txt")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    lines = [line for line in body.splitlines() if line.strip()]
    assert [line.rsplit("#", 1)[-1] for line in lines] == ["Auto 1", "Auto 2"]
    assert any("curated.example" in line for line in lines)
    assert any("reality.example" in line for line in lines)
