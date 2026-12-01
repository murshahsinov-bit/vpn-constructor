# -*- coding: utf-8 -*-
"""Edge-дефолты и аварийный Cloudflare VLESS в подписках."""

import pytest

pytest.importorskip("flask")

from urllib.parse import unquote, urlsplit

import netrun_worker.app as worker
from netrun_worker.licensing import issue_license
from netrun_worker.trials import TrialLedger
from netrun_worker.revocations import RevocationLedger
from netrun_worker.hwid_ledger import DailyClientLedger, HwidLedger

EDGE = "https://taskovpn-edge.tabasaranbusinessman.workers.dev"
ORIGIN = "https://taskovpn-edge.tabasaranbusinessman.workers.dev"
SECRET = "edge-emergency-test-secret"

EMERGENCY = (
    "vless://11111111-1111-1111-1111-111111111111@emergency.workers.dev:443"
    "?type=ws&security=tls&host=emergency.workers.dev&path=%2Femergency"
    "&encryption=none#CF%20Reserve"
)
WARP = (
    "wireguard://22222222-2222-2222-2222-222222222222@engage.cloudflareclient.com:2408"
    "?address=10.0.0.2%2F32&public-key=test-key#WARP"
)


def _regular_incy_link(index: int) -> str:
    host = f"node{index}.example.com"
    return (
        f"vless://00000000-0000-0000-0000-{index:012d}@{host}:443"
        f"?type=tcp&security=reality&flow=xtls-rprx-vision"
        f"&sni={host}&pbk=test-pbk#Node{index}"
    )


def _profile_names(body: str) -> list[str]:
    return [
        unquote(urlsplit(line.strip()).fragment)
        for line in body.splitlines()
        if line.strip().startswith(("vless://", "wireguard://"))
    ]


@pytest.fixture
def edge_client(monkeypatch, tmp_path):
    monkeypatch.setattr(worker, "LICENSE_SECRET", SECRET)
    monkeypatch.setattr(worker, "TRIAL_LEDGER", TrialLedger(tmp_path / "trials.json"))
    monkeypatch.setattr(worker, "REVOCATIONS", RevocationLedger(tmp_path / "revocations.json"))
    monkeypatch.setattr(worker, "HWIDS", HwidLedger(tmp_path / "hwid.json"))
    monkeypatch.setattr(
        worker, "DAILY_CLIENTS", DailyClientLedger(tmp_path / "daily_clients.json")
    )
    monkeypatch.setattr(worker, "HWID_ENFORCE_SUBS", False)
    monkeypatch.setattr(worker, "PUBLIC_BASE_URL", EDGE)
    monkeypatch.setattr(worker, "EDGE_BASE_URL", EDGE)
    monkeypatch.setattr(worker, "APK_URL", f"{EDGE}/download")
    monkeypatch.setattr(worker, "ALLOW_USER_AUTH", False)
    monkeypatch.setattr(worker, "CF_VLESS_EMERGENCY_LINK", "")
    monkeypatch.setattr(worker, "CF_WARP_WIREGUARD_LINK", "")
    return worker.app.test_client()


def test_default_public_domains_are_cloudflare_worker():
    assert worker.DEFAULT_EDGE_BASE_URL == EDGE
    assert EDGE in worker.ALLOWED_ORIGINS


def test_subscription_links_use_edge_domain(edge_client):
    token = issue_license(SECRET, sub="edge-links", plan="m1", device="android", days=30)

    license_body = edge_client.get("/api/license", query_string={"token": token}).get_json()
    assert license_body["subscription_url"].startswith(f"{EDGE}/sub/auto_happ.txt?token=")
    assert license_body["ios_url"].startswith(f"{EDGE}/sub/incy.txt?token=")

    plans = edge_client.get("/api/plans").get_json()
    assert plans["public_base_url"] == EDGE
    assert plans["links"]["android_apk"] == f"{EDGE}/download"


def test_emergency_vless_is_strictly_auto5_in_incy(edge_client, monkeypatch):
    data = "\n".join(_regular_incy_link(index) for index in range(1, 7)).encode("utf-8")
    monkeypatch.setattr(worker, "_ios_grouped_data", lambda: (data, "test", False))
    monkeypatch.setattr(
        worker, "_reachable_incy_candidates", lambda candidates: candidates
    )
    monkeypatch.setattr(worker, "CF_VLESS_EMERGENCY_LINK", EMERGENCY)
    monkeypatch.setattr(worker, "CF_WARP_WIREGUARD_LINK", WARP)
    token = issue_license(SECRET, sub="incy-emergency", plan="m1", device="ios", days=30)

    response = edge_client.get("/sub/incy.txt", query_string={"token": token})
    assert response.status_code == 200

    body = response.get_data(as_text=True)
    lines = [line for line in body.splitlines() if line.strip()]
    names = _profile_names(body)
    assert names == ["Auto 1", "Auto 2", "Auto 3", "Auto 4", "Auto 5"]
    assert len(lines) == 5
    assert "emergency.workers.dev" not in "\n".join(lines[:4])
    assert "emergency.workers.dev" in lines[4]
    assert "wireguard://" not in body


def test_emergency_vless_never_becomes_auto1(monkeypatch):
    monkeypatch.setattr(
        worker, "_reachable_incy_candidates", lambda candidates: candidates
    )
    data = _regular_incy_link(1).encode("utf-8")

    body = worker.build_top5_incy_subscription(data, token="edge", emergency_link=EMERGENCY)

    assert _profile_names(body) == ["Auto 1", "Auto 2"]
    assert "emergency.workers.dev" in body.splitlines()[1]
    assert "emergency.workers.dev" not in body.splitlines()[0]


def test_emergency_and_warp_are_last_in_android_feed(edge_client, monkeypatch):
    data = "\n".join(_regular_incy_link(index) for index in range(1, 4)).encode("utf-8")
    monkeypatch.setattr(worker, "get_asset", lambda name: (data, "test", False))
    monkeypatch.setattr(worker, "free_nodes", worker.free_nodes)
    monkeypatch.setattr(worker.free_nodes, "feed_links", lambda: [])
    monkeypatch.setattr(worker, "CF_VLESS_EMERGENCY_LINK", EMERGENCY)
    monkeypatch.setattr(worker, "CF_WARP_WIREGUARD_LINK", WARP)
    token = issue_license(SECRET, sub="android-emergency", plan="m1", device="android", days=30)

    response = edge_client.get("/sub/auto_happ.txt", query_string={"token": token})
    assert response.status_code == 200

    names = _profile_names(response.get_data(as_text=True))
    assert names[-2:] == ["Резерв · WARP", "Резерв · Текст/Telegram"]
