from pathlib import Path


def test_oneplat_handler_has_fallback_and_not_configured():
    t = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    assert 'async function handleWebappOneplat' in t
    assert "fallback_bot_url_base" in t
    assert 'return json(200, { ok:false, error:"tasko_pay_create_failed"' in t
    assert 'reason:"not_configured", error: "tasko_pay_not_configured", fallback_bot_url' in t


def test_oneplat_webhook_exists_and_verifies_signature():
    t = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    assert 'async function handleOneplatWebhook' in t
    assert 'invalid_signature' in t
    assert 'ONEPLAT_SHOP_ID' in t
    assert 'ONEPLAT_SECRET_KEY' in t
    assert '/api/webhook/1plat' in t


def test_webapp_tasko_pay_falls_back_to_bot():
    t = Path('site/webapp/app.js').read_text(encoding='utf-8')
    # Webapp uses unified TASKO PAY endpoint and falls back to bot when payment creation fails/unavailable.
    assert "/api/pay/create" in t
    assert "openBotFallback(" in t
    assert "fallback_bot_url" in t
    # No direct third-party gateway mentions in webapp flow.
    assert "/api/webapp/oneplat" not in t


def test_bot_keyboard_buttons_normalized():
    t = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    assert "const clean = lower.replace" in t
    assert "clean.includes" in t or "includes(clean)" in t
