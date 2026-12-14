from pathlib import Path


def test_webapp_uses_unified_tasko_pay_endpoint():
    t = Path("site/webapp/app.js").read_text(encoding="utf-8")
    assert "/api/pay/create" in t
    assert "openBotFallback(" in t
    assert "fallback_bot_url" in t
    assert "/api/webapp/oneplat" not in t
    assert "1plat" not in t.lower()


def test_worker_has_tasko_pay_routes_and_no_legacy_providers():
    t = Path("cloudflare/worker.ts").read_text(encoding="utf-8")
    assert "/api/pay/create" in t
    assert "/api/webhook/snapex" in t
    assert "/api/webhook/crystalpay" in t
    assert "/api/webhook/cryptopay" in t
    assert "/api/webhook/stars" in t
    assert "handleCrystalPayWebhook" in t
    assert "handleOneplatWebhook" not in t
    assert "handleRollyPayWebhook" not in t
    assert "oneplat" not in t.lower()
    assert "rollypay" not in t.lower()


def test_bot_keyboard_buttons_normalized():
    t = Path("cloudflare/worker.ts").read_text(encoding="utf-8")
    assert "const clean = lower.replace" in t
    assert "clean.includes" in t or "includes(clean)" in t
