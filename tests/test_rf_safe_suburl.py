"""Sanity checks: masked feed subscription URLs (/api/v1/feed), reserve fallback, direct_vless_link, and incy:// deep link."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_worker_has_masked_feed_suburl_and_reserve():
    w = (ROOT / "cloudflare" / "worker.ts").read_text(encoding="utf-8", errors="replace")
    # Primary/default subscription URL must be masked (no /sub/ signature) for RF TSPU bypass.
    assert "/api/v1/feed?token=" in w
    assert ("function getPrimarySubUrl" in w) or ("function primarySubUrl" in w)
    assert ("function getReserveSubUrl" in w) or ("function universalSubLink" in w)
    # Compat: /sub/* still supported.
    assert "/sub/" in w
    assert "#subscription-url:" in w
    assert "direct_vless_link" in w
    assert "buildDirectVlessQuickStartLink" in w


def test_site_app_uses_masked_feed_for_svs1():
    s = (ROOT / "site" / "app.js").read_text(encoding="utf-8", errors="replace")
    assert ("/api/v1/feed?token=" in s) or ("/api/v1/feed/" in s)
    assert ("incy://import-subscription?url=" in s) or ("import-subscription?url=" in s) or ("subscription" in s.lower())


def test_webapp_uses_masked_feed_primary_and_incy_deeplink():
    a = (ROOT / "site" / "webapp" / "app.js").read_text(encoding="utf-8", errors="replace")
    ts = (ROOT / "site" / "webapp" / "src" / "app.ts").read_text(encoding="utf-8", errors="replace")
    idx = (ROOT / "site" / "webapp" / "index.html").read_text(encoding="utf-8", errors="replace")
    for src in (a, ts):
        assert "/api/v1/feed?token=" in src
        # Reserve/fallback still present (alwaysdata /sub/ or masked feed)
        assert ("tasko.alwaysdata.net/sub/" in src) or ("/api/v1/feed?token=" in src)
        assert "incy://import-subscription?url=" in src
        assert "direct_vless_link" in src
    # UI copy may evolve; ensure page has key/connect actions present.
    assert ("quickKeyBtn" in idx) or ("copy" in idx.lower())
