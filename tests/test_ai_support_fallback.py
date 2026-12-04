from pathlib import Path


def test_worker_ai_fallback_chain_present():
    text = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    # Cascade providers + free fallback + builtin
    assert 'async function askTaskoAi' in text
    assert 'https://openrouter.ai/api/v1/chat/completions' in text
    assert 'https://api.groq.com/openai/v1/chat/completions' in text
    assert 'https://api.mistral.ai/v1/chat/completions' in text
    assert 'https://api.sambanova.ai/v1/chat/completions' in text
    assert 'https://text.pollinations.ai/' in text
    assert 'aiBuiltinAnswer' in text
    assert '/api/ai/ask' in text


def test_worker_ai_rate_limit_present():
    text = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    assert 'ai_daily_usage' in text
    assert 'AI_DAILY_LIMIT' in text
    assert '15' in text
