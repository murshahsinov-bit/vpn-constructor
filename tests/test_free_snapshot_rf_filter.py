# -*- coding: utf-8 -*-
"""RF-focused filtering/scoring tests for build_free_snapshot."""

from scripts.build_free_snapshot import _is_rf_compatible_link, _priority_tier, collect_candidates


def _vless(query: str, host: str = "1.2.3.4", port: int = 443) -> str:
    return f"vless://11111111-1111-1111-1111-111111111111@{host}:{port}?{query}#n"


def test_rf_filter_accepts_reality_and_tls_ws_grpc_and_rejects_no_tls():
    ok_reality = _vless("security=reality&type=tcp&sni=yahoo.com&pbk=pbk&sid=sid&fp=chrome")
    ok_ws_tls = _vless("security=tls&type=ws&host=cdn.example.com&sni=cdn.example.com&path=%2Fws")
    ok_grpc_tls = _vless("security=tls&type=grpc&serviceName=grpc&sni=cdn.example.com")
    bad_no_tls = _vless("security=none&type=tcp")
    bad_no_pbk = _vless("security=reality&type=tcp&sni=yahoo.com&sid=sid")

    assert _is_rf_compatible_link(ok_reality) is True
    assert _is_rf_compatible_link(ok_ws_tls) is True
    assert _is_rf_compatible_link(ok_grpc_tls) is True
    assert _is_rf_compatible_link(bad_no_tls) is False
    assert _is_rf_compatible_link(bad_no_pbk) is False


def test_rf_filter_rejects_slow_blocked_ports():
    slow = _vless("security=reality&type=tcp&sni=yahoo.com&pbk=pbk&sid=sid&fp=chrome", port=22)
    ok = _vless("security=reality&type=tcp&sni=yahoo.com&pbk=pbk&sid=sid&fp=chrome", port=443)
    assert _is_rf_compatible_link(slow) is False
    assert _is_rf_compatible_link(ok) is True


def test_priority_prefers_reality_pbk_sid_popular_sni_then_ws_tls():
    best = _vless("security=reality&type=tcp&sni=www.microsoft.com&pbk=pbk&sid=abcd&fp=chrome")
    good = _vless("security=reality&type=tcp&sni=example.org&pbk=pbk&sid=abcd&fp=chrome")
    ws_tls = _vless("security=tls&type=ws&host=cdn.example.com&sni=cdn.example.com&path=%2Fws")
    trojan = "trojan://pw@example.com:443?security=tls&type=tcp&sni=example.com#t"

    assert _priority_tier(best) < _priority_tier(good)
    assert _priority_tier(good) < _priority_tier(ws_tls)
    assert _priority_tier(ws_tls) < _priority_tier(trojan)


def test_collect_candidates_dedupes_and_filters_rf():
    links = [
        _vless("security=reality&type=tcp&sni=www.yahoo.com&pbk=pbk&sid=abcd&fp=chrome", host="1.1.1.1"),
        _vless("security=reality&type=tcp&sni=www.yahoo.com&pbk=pbk&sid=abcd&fp=chrome", host="1.1.1.1"),  # dup
        _vless("security=none&type=tcp", host="2.2.2.2"),  # no TLS
        "trojan://pw@3.3.3.3:443?security=tls&type=tcp&sni=apple.com#tr",
    ]

    def fetcher(_src):
        return list(links)

    out = collect_candidates([{"name": "t", "url": "https://example.test/sub"}], fetcher, per_source_limit=100, probe_limit=100)
    assert len(out) == 2
    assert any("1.1.1.1" in x for x in out)
    assert any("3.3.3.3" in x for x in out)
