from pathlib import Path

def test_platega_handler_has_outer_try_catch_and_fallback():
    t = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    assert 'async function handleWebappPlatega' in t
    # outer try/catch should return 200 fallback
    assert "fallback_bot_url_base" in t
    assert "return json(200, { ok:false, error:\"platega_create_failed\"" in t
    # no 500 for this handler
    # ensure it returns fallback on not configured
    assert 'reason:"not_configured", error: "platega_not_configured", fallback_bot_url' in t

def test_webapp_platega_falls_back_to_bot():
    t = Path('site/webapp/app.js').read_text(encoding='utf-8')
    assert "openBotFallback(res?.fallback_bot_url" in t
    assert "openBotFallback(fallback)" in t
    assert "Never show raw HTTP 500" in t or "openBotFallback(fallback)" in t

def test_bot_keyboard_buttons_normalized():
    t = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    # bottom keyboard has AI helper button
    assert 'AI-помощник' in t or 'ИИ-помощник' in t or 'ИИ помощник' in t
    # handler strips emoji/prefix for button matching
    assert "const clean = lower.replace" in t
    assert 'AI-помощник' in t or 'ИИ-помощник' in t or 'ИИ помощник' in t
    assert 'clean.includes' in t or 'includes(clean)' in t
    assert 'includes(clean)' in t or 'clean.includes' in t
