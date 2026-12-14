from pathlib import Path


def test_bot_faq_reply_button_and_callback_present():
    t = Path("cloudflare/worker.ts").read_text(encoding="utf-8")
    # reply keyboard contains FAQ button
    assert "Вопросы и ответы" in t
    # message handler recognizes FAQ text
    assert 'isFaqCmd' in t
    assert 'lower.includes("вопрос") && lower.includes("ответ")' in t
    # clears waiting states for menu buttons
    assert "setAiDialogMode(env, String(from.id || \"\"), false)" in t
    # callback faq handled
    assert 'data === "faq"' in t
    assert "tgFaqKeyboard()" in t
    # FAQ menu includes required sections
    assert "Как подключиться" in t
    assert "Скачать клиент" in t
    assert "ИИ-помощник" in t
    assert "Документы" in t
    assert "Поддержка @taskovpn_help" in t or "TG_SUPPORT_URL" in t
