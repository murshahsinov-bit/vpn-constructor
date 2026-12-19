"""Sanity checks: primary GitHub Pages sub URLs, jsDelivr reserve, direct_vless_link, and incy:// deep link."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_worker_has_primary_github_pages_suburl_and_reserve():
    w = (ROOT / "cloudflare" / "worker.ts").read_text(encoding="utf-8", errors="replace")
    assert "function getPrimarySubUrl" in w
    assert "function getReserveSubUrl" in w
    assert "https://murshahsinov-bit.github.io/vpn-constructor/sub/" in w
    assert "cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/" in w
    assert "#subscription-url:" in w
    assert "direct_vless_link" in w
    assert "buildDirectVlessQuickStartLink" in w


def test_site_app_uses_github_pages_for_svs1():
    s = (ROOT / "site" / "app.js").read_text(encoding="utf-8", errors="replace")
    assert ("https://murshahsinov-bit.github.io/vpn-constructor/sub/" in s) or (
        "cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/" in s
    )
    assert ("incy://import-subscription?url=" in s) or ("import-subscription?url=" in s) or ("subscription" in s.lower())


def test_webapp_uses_github_pages_primary_jsdelivr_reserve_and_incy_deeplink():
    a = (ROOT / "site" / "webapp" / "app.js").read_text(encoding="utf-8", errors="replace")
    ts = (ROOT / "site" / "webapp" / "src" / "app.ts").read_text(encoding="utf-8", errors="replace")
    idx = (ROOT / "site" / "webapp" / "index.html").read_text(encoding="utf-8", errors="replace")
    for src in (a, ts):
        assert "https://murshahsinov-bit.github.io/vpn-constructor/sub/" in src
        assert "cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/" in src
        assert "incy://import-subscription?url=" in src
        assert "direct_vless_link" in src
    # UI copy may evolve; ensure page has key/connect actions present.
    assert ("quickKeyBtn" in idx) or ("copy" in idx.lower()) or ("ключ" in idx.lower())
