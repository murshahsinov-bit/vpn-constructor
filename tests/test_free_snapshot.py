# -*- coding: utf-8 -*-
"""Тесты сборщика снимка и быстрого пути воркера без реальной сети."""

import json
import time
from pathlib import Path

from netrun_worker import free_nodes
from scripts import build_free_snapshot as builder

VLESS = (
    "vless://uuid@node.example:443?security=reality&type=xhttp"
    "&sni=node.example#Strict"
)
INSECURE = "vless://uuid@open.example:443?type=xhttp#NoSecurity"
REMOTE_LINKS = [
    "vless://u0@remote0.example:443?security=reality&type=xhttp&sni=remote0.example#R0",
    "trojan://pw@remote1.example:443?security=tls&sni=remote1.example#R1",
]


class _Response:
    def __init__(self, body):
        self.body = body if isinstance(body, (bytes, str)) else json.dumps(body).encode("utf-8")
        self.closed = False

    def read(self, size=-1):
        if size is None or size < 0:
            return self.body
        return self.body[:size]

    def close(self):
        self.closed = True


class _FakeSocket:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = []
        self.timeout = None
        self.closed = False

    def settimeout(self, timeout):
        self.timeout = timeout

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, size):
        chunk = self.chunks.pop(0)
        return chunk[:size]

    def close(self):
        self.closed = True


def test_fetch_source_uses_urlopen_and_keeps_candidates(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, timeout))
        return _Response("\n".join([VLESS, INSECURE, "not a link"]))

    monkeypatch.setattr(builder, "urlopen", fake_urlopen)
    links = builder.fetch_source({"name": "test", "url": "https://example.test/source"})

    assert links == [VLESS, INSECURE]  # фильтрация делается ниже по потоку
    assert calls == [("https://example.test/source", builder.SOURCE_TIMEOUT)]


class _FakeWrappedSocket:
    def __init__(self, fail=False):
        self.fail = fail
        self.closed = False

    def __enter__(self):
        if self.fail:
            raise OSError("handshake failed")
        return self

    def __exit__(self, *args):
        self.close()

    def getpeername(self):
        return ("node.example", 443)

    def close(self):
        self.closed = True


class _FakeTlsContext:
    def __init__(self, fail=False):
        self.fail = fail
        self.wrapped = None

    def wrap_socket(self, raw, **kwargs):
        self.wrapped = _FakeWrappedSocket(self.fail)
        return self.wrapped


def test_tls_probe_completes_handshake_and_rejects_failures(monkeypatch):
    monkeypatch.setattr(
        builder.socket, "create_connection", lambda addr, timeout: _FakeSocket([])
    )
    good_context = _FakeTlsContext()
    monkeypatch.setattr(builder, "_TLS_CONTEXT", good_context)

    latency = builder.tls_serverhello_probe(VLESS)

    assert latency is not None and 0 <= latency <= builder.MAX_LATENCY_MS
    assert good_context.wrapped is not None and good_context.wrapped.closed

    bad_context = _FakeTlsContext(fail=True)
    monkeypatch.setattr(builder, "_TLS_CONTEXT", bad_context)
    assert builder.tls_serverhello_probe(VLESS) is None


def test_select_fastest_drops_slow_nodes_and_handshake_errors():
    fast = "vless://u@fast.example:443?security=tls#Fast"
    slow = "vless://u@slow.example:443?security=tls#Slow"
    broken = "vless://u@broken.example:443?security=tls#Broken"
    latencies = {fast: 42.0, slow: 1600.0, broken: None}

    selected = builder.select_fastest(
        [slow, fast, broken], lambda link: latencies[link], max_workers=2, limit=2
    )
    assert selected == [fast]


def test_build_snapshot_with_injected_io_writes_all_outputs(tmp_path):
    links = []
    latencies = {}
    for index in range(152):
        if index % 10 == 0:
            query = "security=reality&type=tcp&flow=xtls-rprx-vision&sni=node.example"
        else:
            query = "security=reality&type=xhttp&sni=node.example"
        link = f"vless://u@node{index}.example:443?{query}#N{index}"
        links.append(link)
        latencies[link] = float(1000 - index)

    def fetcher(source):
        return links + [INSECURE, "ssr://b3JpZ2luYWw6cGFzcw@ssr.example:8388#Bad"]

    snapshot = builder.build_snapshot(
        [{"name": "injected", "url": "https://example.test/source"}],
        fetcher=fetcher,
        prober=lambda link: latencies[link],
        output_dir=tmp_path,
        max_workers=4,
        top_limit=150,
        probe_limit=200,
        updated_at="2026-11-29T00:00:00+00:00",
    )

    expected_links = sorted(links, key=lambda link: (latencies[link], link))[:150]
    assert snapshot["updated_at"] == "2026-11-29T00:00:00+00:00"
    assert snapshot["count"] == 150
    assert snapshot["links"] == expected_links
    assert isinstance(snapshot.get("status"), dict)
    assert snapshot["status"]["avg_latency_ms"] >= 0
    assert 0 <= snapshot["status"]["uptime_pct"] <= 100
    assert snapshot["status"]["status"] in {"excellent", "good", "degraded"}
    assert isinstance(snapshot["status"].get("countries"), list)
    written = json.loads((tmp_path / "free_snapshot.json").read_text(encoding="utf-8"))
    assert written == snapshot
    assert (tmp_path / "nodes_backup.txt").read_text(encoding="utf-8").splitlines() == snapshot["links"]

    incy = (tmp_path / "incy_backup.txt").read_text(encoding="utf-8").splitlines()
    assert incy and set(incy) <= set(snapshot["links"])
    assert all("type=tcp" in link and "xtls-rprx-vision" in link for link in incy)

    shards = []
    for index in range(1, 6):
        path = tmp_path / f"nodes_backup_{index}.txt"
        assert path.is_file()
        lines = path.read_text(encoding="utf-8").splitlines()
        assert lines
        assert len(lines) == len(snapshot["links"])
        assert len(set(lines)) == len(lines)
        assert set(lines) == set(snapshot["links"])
        assert lines != snapshot["links"]
        shards.append(lines)
    assert any(first != second for first, second in zip(shards, shards[1:]))


def test_backup_shards_are_deterministic_for_the_same_seed(tmp_path):
    links = [
        f"vless://u@node{index}.example:443?security=reality&type=xhttp&sni=node.example#N{index}"
        for index in range(12)
    ]

    builder.write_outputs(
        links, tmp_path, updated_at="fixed", shard_count=3, shard_seed="fixed-seed"
    )
    first = [
        (tmp_path / f"nodes_backup_{index}.txt").read_text(encoding="utf-8")
        for index in range(1, 4)
    ]
    builder.write_outputs(
        links, tmp_path, updated_at="fixed", shard_count=3, shard_seed="fixed-seed"
    )
    second = [
        (tmp_path / f"nodes_backup_{index}.txt").read_text(encoding="utf-8")
        for index in range(1, 4)
    ]

    assert first == second


def test_worker_uses_remote_snapshot_without_source_fetch(monkeypatch):
    payload = {"updated_at": "2026-11-29T00:00:00+00:00", "count": 2, "links": REMOTE_LINKS}
    calls = []
    source_calls = []

    def fake_urlopen(url, timeout):
        calls.append((url, timeout))
        return _Response(payload)

    monkeypatch.setattr(free_nodes, "REMOTE_SNAPSHOT_URL", "https://example.test/snapshot.json")
    monkeypatch.setattr(free_nodes, "urlopen", fake_urlopen)
    monkeypatch.setattr(free_nodes, "_cache", {"ts": 0.0, "snapshot": None, "remote": False})
    monkeypatch.setattr(
        free_nodes, "_fetch_source",
        lambda source: source_calls.append(source) or ([], "error"),
    )
    monkeypatch.setattr(free_nodes, "start_refresh", lambda: False)

    snapshot = free_nodes.cached_snapshot()

    assert snapshot["nodes"] == REMOTE_LINKS
    assert snapshot["count"] == 2
    assert snapshot["remote"] is True
    assert len(calls) == 1
    assert calls[0][0] == "https://example.test/snapshot.json"
    assert calls[0][1] <= 5.0
    assert source_calls == []


def test_worker_falls_back_to_local_snapshot_on_download_error(monkeypatch):
    local = "vless://u@local.example:443?type=xhttp#Local"

    def broken_urlopen(url, timeout):
        raise OSError("network down")

    monkeypatch.setattr(free_nodes, "REMOTE_SNAPSHOT_URL", "https://example.test/snapshot.json")
    monkeypatch.setattr(free_nodes, "urlopen", broken_urlopen)
    monkeypatch.setattr(free_nodes, "SOURCES", ({"name": "local", "url": "https://example.test/source"},))
    monkeypatch.setattr(free_nodes, "_fetch_source", lambda source: ([local], "ok"))
    monkeypatch.setattr(free_nodes, "_cache", {"ts": 0.0, "snapshot": None, "remote": False})
    monkeypatch.setattr(free_nodes, "start_refresh", lambda: False)

    snapshot = free_nodes.snapshot(force=True)

    assert snapshot["nodes"] == [local]
    assert snapshot.get("remote") is not True
    assert free_nodes._cache["remote"] is False


def test_feed_links_skips_tcp_check_for_remote_snapshot(monkeypatch):
    def unexpected_probe(link):
        raise AssertionError("TCP-check не должен вызываться для готового снимка")

    monkeypatch.setattr(
        free_nodes,
        "_cache",
        {
            "ts": time.time(),
            "snapshot": {
                "nodes": REMOTE_LINKS,
                "count": len(REMOTE_LINKS),
                "updated_at": "2026-11-29T00:00:00+00:00",
            },
            "remote": True,
        },
    )
    monkeypatch.setattr(free_nodes, "HEALTH_CHECK", True)
    monkeypatch.setattr(free_nodes, "_tcp_alive", unexpected_probe)

    assert free_nodes.feed_links(2) == REMOTE_LINKS


def test_load_sources_reuses_existing_project_lists():
    sources = builder.load_sources(Path(builder.ROOT))
    urls = {source["url"] for source in sources}
    assert len(urls) >= 200
    assert any("raw.githubusercontent.com" in url for url in urls)
