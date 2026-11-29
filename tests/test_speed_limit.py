"""Проверки единой политики скорости, измеренной по всем серверам."""

import json

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker
from netrun_worker import speed_limit


POLICY = {
    "download_mbps": 20.3972269158421,
    "upload_mbps": 20.674745205,
    "servers_tested": 52,
    "servers_passed": 24,
}


def test_policy_file_holds_measured_average():
    policy = speed_limit.load_policy()
    assert policy["servers_tested"] == 52
    assert policy["download_mbps"] == pytest.approx(20.3972269158421)
    assert policy["upload_mbps"] == pytest.approx(20.674745205)


def test_bandwidth_string_uses_xray_format():
    assert speed_limit.bandwidth_string(20.3972269158421) == "20.397227Mbps"
    assert speed_limit.bandwidth_string(0) == ""


def test_apply_speed_limit_only_to_quic_capable_outbounds():
    config = {
        "outbounds": [
            {"tag": "proxy-1", "protocol": "vless"},
            {
                "tag": "proxy-2",
                "protocol": "vless",
                "streamSettings": {"network": "tcp", "finalmask": {"quicParams": {"congestion": "bbr"}}},
            },
            {"tag": "hy2", "protocol": "hysteria2", "streamSettings": {"network": "quic"}},
            {"tag": "direct", "protocol": "freedom"},
            {"tag": "block", "protocol": "blackhole"},
        ]
    }
    result = speed_limit.apply_speed_limit(json.loads(json.dumps(config)), POLICY)
    first, second, hy2, direct, block = result["outbounds"]
    assert "streamSettings" not in first
    assert second["streamSettings"]["finalmask"]["quicParams"]["congestion"] == "bbr"
    quic = hy2["streamSettings"]["finalmask"]["quicParams"]
    assert quic["congestion"] == "brutal"
    assert quic["brutalDown"] == "20.397227Mbps"
    assert quic["brutalUp"] == "20.674745Mbps"
    assert "streamSettings" not in direct
    assert "streamSettings" not in block


def test_apply_speed_limit_to_bytes_keeps_non_json():
    assert speed_limit.apply_speed_limit_to_bytes(b"not json", POLICY) == b"not json"


def test_json_subscription_route_exposes_speed_limit(monkeypatch):
    client = {
        "name": "Тест",
        "token": "a" * 32,
        "expires_at": "2030-01-01",
    }
    monkeypatch.setattr(worker, "authorize_token", lambda _token: client)
    monkeypatch.setattr(
        worker,
        "get_asset",
        lambda name: (b'{"outbounds":[{"tag":"proxy","protocol":"vless"}]}', f"test:{name}", False),
    )

    response = worker.app.test_client().get("/sub/auto.json?token=" + "a" * 32)

    assert response.status_code == 200
    assert response.headers["X-Speed-Limit-Down"] == "20.397227Mbps"
    assert response.headers["X-Speed-Limit-Up"] == "20.674745Mbps"
    body = json.loads(response.data)
    assert "streamSettings" not in body["outbounds"][0]
    assert b"brutal" not in response.data.lower()
