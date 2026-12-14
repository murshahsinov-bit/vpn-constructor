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
    assert "Поддержка @taskovpn_help" in t or "TG_SUPPORT_URL" in t
    # Docs button removed from FAQ
    assert 'callback_data: "docs"' not in t.split("function tgFaqKeyboard")[1].split("function tgIsSubscribed")[0]
    assert 'data === "docs"' not in t
    assert "📄 Документы" not in t


def test_ai_offtopic_guard_present():
    t = Path("cloudflare/worker.ts").read_text(encoding="utf-8")
    ai = Path("cloudflare/src/ai.ts").read_text(encoding="utf-8")
    refusal = "Я отвечаю только на вопросы по настройке, подключению и тарифам TASKO VPN. Если нужна помощь с сервисом — задайте вопрос по теме или напишите в поддержку @taskovpn_help."
    assert refusal in t
    assert refusal in ai
    assert "isOfftopicAiRequest" in t
    assert "isOfftopicAiRequest" in ai
    assert "https://text.pollinations.ai/" in ai
    assert "TASKO-VPN-Bot/1.0" in ai
    assert "8_000" in ai or "8000" in ai
    # bot AI dialog blocks offtopic before rate limit
    assert "if (isOfftopicAiRequest(" in t
    # CryptoPay user-facing label present (internal cryptobot identifiers may remain for compat)
    assert "CryptoPay" in t
