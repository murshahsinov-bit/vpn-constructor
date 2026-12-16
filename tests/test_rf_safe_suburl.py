"""Sanity checks: RF-safe CDN sub URLs and incy:// deep link generation patterns."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_worker_has_get_rf_safe_suburl_and_subscription_url():
    w = (ROOT / "cloudflare" / "worker.ts").read_text(encoding="utf-8", errors="replace")
    assert "function getRfSafeSubUrl" in w
    assert "cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/" in w
    assert "#subscription-url:" in w


def test_site_app_uses_cdn_for_svs1():
    s = (ROOT / "site" / "app.js").read_text(encoding="utf-8", errors="replace")
    assert "cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/" in s
    assert "incy://import-subscription?url=" in s


def test_webapp_uses_cdn_and_incy_deeplink():
    a = (ROOT / "site" / "webapp" / "app.js").read_text(encoding="utf-8", errors="replace")
    ts = (ROOT / "site" / "webapp" / "src" / "app.ts").read_text(encoding="utf-8", errors="replace")
    assert "cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/" in a
    assert "incy://import-subscription?url=" in a
    assert "cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/" in ts
    assert "incy://import-subscription?url=" in ts
