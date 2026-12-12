import { Hono } from "hono";
import type { Env } from "./db";

export const aiApp = new Hono<{ Bindings: Env }>();

type FaqItem = { keywords: string[]; answer: string };

const FAQ: FaqItem[] = [
  {
    keywords: ["оплат", "купить", "цена", "тариф", "сколько стоит", "подписк", "руб", "stars", "крипт", "sbp", "сбп"],
    answer: "Тарифы TASKO VPN: 1 мес — 59 ₽ / 34 ⭐, 3 мес — 149 ₽ / 86 ⭐, 6 мес — 249 ₽ / 143 ⭐, 12 мес — 399 ₽ / 228 ⭐. Оплата: СБП/карта, Telegram Stars, крипта (CryptoBot). Купить: @taskovpnbot → Купить.",
  },
  {
    keywords: ["пробн", "trial", "бесплатн", "3 дня", "три дня"],
    answer: "Пробный период — 3 дня, один раз на устройство. В приложении нажмите «Попробовать бесплатно» или в боте @taskovpnbot выберите пробный период.",
  },
  {
    keywords: ["incy", "ios", "iphone", "айфон", "инси"],
    answer: "Для iPhone/iPad: установите INCY из App Store, затем откройте ссылку подписки из бота (@taskovpnbot → Моя подписка) — она импортируется в 1 клик. Если не открылось автоматически, скопируйте ссылку и вставьте в INCY (Добавить → Из буфера).",
  },
  {
    keywords: ["android", "андроид", "apk", "приложен", "установ"],
    answer: "Для Android: в боте @taskovpnbot нажмите «Моя подписка» → «ShieldVPN (APK)» — бот пришлёт файл APK. Установите его, откройте ссылку активации из бота и нажмите «Подключить».",
  },
  {
    keywords: ["подключ", "не работа", "не подключ", "ошибк", "не груз", "нет интернета", "сломал"],
    answer: "Что проверить: 1) Обновите подписку/серверы в приложении. 2) Переключите режим «Авто» и выберите другой сервер. 3) Проверьте, что срок подписки активен в @taskovpnbot. 4) Для Android отключите экономию батареи для VPN. 5) Для INCY попробуйте обновить подписку. Если не помогло — напишите @SKPbITb.",
  },
  {
    keywords: ["белый спис", "white list", "ограничен", "только телеграм", "youtube", "ютуб"],
    answer: "Если работает только часть сервисов (белые списки/ограничения оператора), попробуйте режим «Авто», обновите подписку и переподключитесь. Наши профили используют VLESS+Reality/XHTTP с фрагментацией для устойчивости. При проблемах напишите @SKPbITb.",
  },
  {
    keywords: ["реферал", "приглас", "бонус", "друг"],
    answer: "Реферальная программа: поделитесь своей ссылкой из @taskovpnbot (раздел «Рефералы»). За оплаченного друга начисляется бонус по правилам бота.",
  },
  {
    keywords: ["промокод", "promo", "скидк"],
    answer: "Промокод можно применить в боте @taskovpnbot в разделе покупки/промокода. Введите код — скидка или бонусные дни применятся автоматически, если промокод активен.",
  },
  {
    keywords: ["возврат", "refund", "вернуть деньги"],
    answer: "По вопросам оплаты и возврата напишите в поддержку @SKPbITb с ID платежа и описанием ситуации.",
  },
  {
    keywords: ["активац", "лиценз", "ключ", "token", "svs1"],
    answer: "Лицензия выдаётся ботом @taskovpnbot после оплаты/пробного периода. Откройте ссылку активации из бота на устройстве — приложение активируется автоматически. Если ссылка не открылась, скопируйте её и вставьте в приложении.",
  },
];

function normalize(s: string): string {
  return String(s || "")
    .toLowerCase()
    .replace(/ё/g, "е")
    .replace(/[^a-zа-я0-9\s@.+-]/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function localFaqAnswer(message: string): string | null {
  const q = normalize(message);
  if (!q) return null;
  // Greeting
  if (/(привет|здравствуй|здравствуйте|ку\b|хай|hello|hi\b)/i.test(q)) {
    return "Привет! Я помощник TASKO VPN. Могу подсказать, как подключить телефон (Android/iOS через INCY), получить бесплатный пробный ключ на 3 дня или помочь с тарифами. Что нужно сделать: бесплатный ключ, установка на телефон или выбор тарифа?";
  }
  let best: { score: number; answer: string } | null = null;
  for (const item of FAQ) {
    let score = 0;
    for (const kw of item.keywords) {
      const k = normalize(kw);
      if (!k) continue;
      if (q.includes(k)) score += Math.min(3, Math.max(1, k.split(" ").length));
    }
    if (score > 0 && (!best || score > best.score)) best = { score, answer: item.answer };
  }
  // Require a minimal confidence so random questions go to LLM/fallback.
  if (best && best.score >= 2) return best.answer;
  return null;
}

const CORS: Record<string, string> = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET,POST,OPTIONS",
  "access-control-allow-headers": "Content-Type,Authorization",
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
};

const AI_DAILY_LIMIT = 15;

function dayKey(): string { return new Date().toISOString().slice(0, 10); }

async function allowByCache(userKey: string): Promise<boolean> {
  // Problem 2: count AI rate-limit via Cache API (0 D1 writes).
  try {
    const cache = (caches as any).default;
    const key = new Request(`https://internal.tasko.local/ai-rate/${encodeURIComponent(dayKey())}/${encodeURIComponent(userKey)}`);
    const hit = await cache.match(key);
    let n = 0;
    if (hit) n = parseInt((await hit.text()) || "0", 10) || 0;
    if (n >= AI_DAILY_LIMIT) return false;
    await cache.put(key, new Response(String(n + 1), {
      headers: { "content-type": "text/plain", "cache-control": "max-age=172800" },
    }));
    return true;
  } catch {
    return true; // fail open (but local FAQ already handled common cases)
  }
}

async function askExternalLlm(env: Env, message: string): Promise<string | null> {
  const system = "Ты — TASKO AI Support, помощник TASKO VPN. Отвечай кратко, по делу, по-русски. Помогай с установкой, тарифами (59/149/249/399 ₽), оплатой (СБП/карта, Stars, CryptoBot), пробным периодом (3 дня), настройкой Android/iOS/INCY, ошибками подключения. Не выдумывай. Если вопрос не по TASKO VPN или нужна ручная помощь — направь в @SKPbITb.";
  const user = message.slice(0, 2000);
  const providers: Array<{ url: string; key?: string; model: string; extraHeaders?: Record<string,string> }> = [];
  const orKey = (env as any).OPENROUTER_API_KEY?.trim?.() || "";
  if (orKey) providers.push({ url: "https://openrouter.ai/api/v1/chat/completions", key: orKey, model: "openai/gpt-4o-mini", extraHeaders: { "HTTP-Referer": "https://taskovpn.pages.dev", "X-Title": "TASKO VPN" } });
  const groq = (env as any).GROQ_API_KEY?.trim?.() || "";
  if (groq) providers.push({ url: "https://api.groq.com/openai/v1/chat/completions", key: groq, model: "llama-3.1-8b-instant" });

  for (const p of providers) {
    try {
      const headers: Record<string, string> = { "content-type": "application/json", ...(p.extraHeaders || {}) };
      if (p.key) headers.authorization = `Bearer ${p.key}`;
      const r = await fetch(p.url, {
        method: "POST",
        headers,
        body: JSON.stringify({ model: p.model, messages: [{ role: "system", content: system }, { role: "user", content: user }], temperature: 0.3, max_tokens: 350 }),
        signal: AbortSignal.timeout(8000),
      });
      if (!r.ok) continue;
      const j: any = await r.json().catch(() => null);
      const answer = String(j?.choices?.[0]?.message?.content || "").trim();
      if (answer) return answer.slice(0, 3500);
    } catch { /* try next */ }
  }

  // Pollinations fallback (best-effort)
  try {
    const r = await fetch("https://text.pollinations.ai/", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ messages: [{ role: "system", content: system }, { role: "user", content: user }], model: "openai", temperature: 0.3 }),
      signal: AbortSignal.timeout(8000),
    });
    if (r.ok) {
      const t = (await r.text()).trim();
      if (t) return t.slice(0, 3500);
    }
  } catch { /* ignore */ }

  return null;
}

function fallbackAnswer(_msg: string): string {
  return "Я могу помочь с TASKO VPN: установка Android/iOS (INCY), тарифы 59/149/249/399 ₽, оплата (СБП/карта, Stars, CryptoBot), пробный период 3 дня, проблемы с подключением. Напишите вопрос подробнее или обратитесь в поддержку: @SKPbITb.";
}

aiApp.options("*", () => new Response(null, { status: 204, headers: CORS }));

aiApp.post("/ask", async (c) => {
  try {
    const body: any = await c.req.json().catch(() => ({}));
    const message = String(body?.question || body?.message || body?.q || "").trim().slice(0, 2000);
    if (!message) return c.json({ ok: true, answer: "Напишите вопрос, и я помогу с TASKO VPN." });

    // Problem 10: local FAQ/RAG first (0 ms, 100% when matched).
    const faq = localFaqAnswer(message);
    if (faq) return c.json({ ok: true, answer: faq, source: "faq" });

    // Rate limit (Cache API, no D1 writes).
    const ip = (c.req.header("cf-connecting-ip") || c.req.header("x-forwarded-for") || "anon").split(",")[0].trim() || "anon";
    const tgId = String(body?.tg_id || body?.user_id || body?.initDataUnsafe?.user?.id || "").trim();
    const userKey = tgId ? `tg:${tgId}` : `ip:${ip}`;
    const allowed = await allowByCache(userKey);
    if (!allowed) return c.json({ ok: true, answer: "Лимит AI-помощника на сегодня исчерпан (15 вопросов в сутки). Напишите @SKPbITb — поможем лично.", source: "limit" });

    const answer = await askExternalLlm(c.env, message);
    return c.json({ ok: true, answer: answer || fallbackAnswer(message), source: answer ? "llm" : "fallback" });
  } catch (e) {
    console.error("[ai]", String(e));
    return c.json({ ok: true, answer: fallbackAnswer("") , source: "error-fallback" });
  }
});

// Also support legacy path /api/ai/ask routed here.
aiApp.post("/*", async (c) => {
  try {
    const url = new URL(c.req.url);
    if (url.pathname.endsWith("/ask")) {
      // handled above
    }
  } catch {}
  return c.json({ ok: true, answer: fallbackAnswer("") });
});

aiApp.all("*", () => new Response(JSON.stringify({ ok: false, error: "not_found" }), { status: 404, headers: CORS }));
