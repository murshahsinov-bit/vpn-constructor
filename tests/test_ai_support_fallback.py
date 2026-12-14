from pathlib import Path


def test_worker_ai_fallback_chain_present():
    text = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    ai = Path('cloudflare/src/ai.ts').read_text(encoding='utf-8')
    # Pollinations primary + local reserve + guard
    assert 'async function askTaskoAi' in text
    assert 'https://text.pollinations.ai/' in text
    assert 'https://text.pollinations.ai/' in ai
    assert 'AI_OFFTOPIC_REFUSAL' in text
    assert 'isOfftopicAiRequest' in text
    assert 'askTaskoAiBuiltin' in text
    assert '/api/ai/ask' in text


def test_worker_ai_rate_limit_present():
    text = Path('cloudflare/worker.ts').read_text(encoding='utf-8')
    assert 'ai_daily_usage' in text
    assert 'AI_DAILY_LIMIT' in text
    assert '15' in text
