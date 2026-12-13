import { Hono } from "hono";
import type { Env } from "./db";

export const aiApp = new Hono<{ Bindings: Env }>();

type FaqItem = { keywords: string[]; answer: string };

const FAQ: FaqItem[] = [
  { keywords: ["тариф", "цена", "стоим", "сколько стоит", "прайс", "руб", "rub", "stars", "крипто", "sbp", "сбп", "оплат", "купить"], answer: "Тарифы TASKO VPN: 1 месяц — 59 ₽, 3 месяца — 149 ₽, 6 месяцев — 249 ₽, 12 месяцев — 399 ₽. Оплата: карта/СБП (Platega), Telegram Stars, CryptoBot. Купить: @taskovpnbot → «Купить подписку»." },
  { keywords: ["пробн", "trial", "бесплат", "3 дня", "три дня"], answer: "Пробный период — 3 дня, один раз на пользователя/устройство. В мини-приложении нажмите «Активировать 3 дня бесплатно» на главной, или в боте @taskovpnbot выберите «Пробный период»." },
  { keywords: ["incy", "ios", "iphone", "айфон", "ipad"], answer: "Для iPhone/iPad: установите INCY из App Store, затем откройте ссылку подписки из бота (@taskovpnbot → «Моя подписка») — она импортируется в 1 шаг. Если не открылось автоматически, скопируйте ссылку и вставьте в INCY (Импорт → Из буфера)." },
  { keywords: ["android", "андроид", "apk", "приложение", "установ"], answer: "Для Android: в боте @taskovpnbot откройте «Вопросы и ответы» → «Скачать клиент» (или скачайте APK из мини-приложения). Установите, откройте ссылку подписки из «Моя подписка» и подключитесь." },
  { keywords: ["не работает", "не подключ", "ошибк", "сломал", "нет сети", "не коннект", "медленн"], answer: "Что проверить: 1) Подписка активна. 2) В INCY обновите профиль и попробуйте режим 1 (Авто) или 5. 3) Проверьте интернет без VPN. 4) На Android отключите оптимизацию батареи для VPN. Если не помогло — @SKPbITb." },
  { keywords: ["youtube", "ютуб", "ютюб"], answer: "YouTube идёт через основной VPN-туннель. Если не работает — обновите подписку, переключите режим (Авто / режим 5) и переподключитесь. При проблеме напишите @SKPbITb." },
  { keywords: ["реферал", "приглас", "бонус", "друг"], answer: "Реферальная программа: поделитесь своей ссылкой из раздела «Рефералы». Когда приглашённый оплатит подписку, вам начисляются бонусные дни." },
  { keywords: ["промокод", "promo", "скидк"], answer: "Промокод можно применить в боте @taskovpnbot (кнопка «Промокод») или в мини-приложении на вкладке «Аккаунт». Скидка применится к следующей покупке, а бонусные дни — сразу." },
  { keywords: ["возврат", "refund", "вернуть деньги"], answer: "По вопросам возврата напишите в поддержку @SKPbITb с ID платежа и описанием ситуации." },
  { keywords: ["подписк", "ссылка", "ключ", "token", "svs1", "актив", "подключ"], answer: "Ссылка подписки выдаётся ботом @taskovpnbot после оплаты/пробного периода. Откройте «Моя подписка» — там будет одна ссылка (jsDelivr, работает в РФ). Скопируйте её и вставьте в INCY. Одна ссылка подходит для нескольких устройств." },
  { keywords: ["режим", "маршрут", "telegram only", "только телеграм"], answer: "В подписке 5 режимов: 1) Авто, 2) Только Telegram, 3) Строгий RU bypass, 4) Резервный путь, 5) Усиленный (RU). Если что-то не открывается — попробуйте переключить режим в INCY." },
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
  if (/(привет|здравств|здарова|ку\b|хай|hello|hi\b)/i.test(q)) {
    return "Привет! Я помощник TASKO VPN. Помогу подключить телефон (Android/iOS через INCY), активировать пробный период на 3 дня, выбрать тариф или решить проблему с подключением. Что нужно сделать?";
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
    return true;
  }
}

const SYSTEM_PROMPT = [
  "Ты — TASKO AI Support, живой и вежливый помощник сервиса TASKO VPN.",
  "Отвечай по-русски, кратко и по делу (2-6 предложений), без воды и выдумок.",
  "Что ты знаешь о TASKO VPN:",
  "- Тарифы: 1 месяц — 59 ₽, 3 месяца — 149 ₽, 6 месяцев — 249 ₽, 12 месяцев — 399 ₽.",
  "- Оплата: карта/СБП (Platega), Telegram Stars, CryptoBot.",
  "- Пробный период: 3 дня бесплатно, 1 раз на пользователя/устройство.",
  "- Клиенты: Android (APK) и iOS/Android через INCY (импорт по ссылке подписки).",
  "- В подписке 5 режимов INCY: 1) Авто, 2) Только Telegram, 3) Строгий RU bypass, 4) Резервный путь, 5) Усиленный (RU).",
  "- Ссылка подписки одна (jsDelivr, работает в РФ). Выдаётся в боте после активации/оплаты: @taskovpnbot → «Моя подписка».",
  "- Поддержка: @SKPbITb. Бот: @taskovpnbot.",
  "Правила: не давай незаконных инструкций. Если вопрос не про TASKO VPN — мягко верни к теме. Для возвратов и сложных случаев направляй к @SKPbITb.",
].join("\n");

async function askPollinations(message: string): Promise<string | null> {
  const user = message.slice(0, 2000);
  const body = {
    messages: [
      { role: "system", content: SYSTEM_PROMPT },
      { role: "user", content: user },
    ],
    model: "openai",
    temperature: 0.3,
  };

  // 1) Pollinations POST (openai)
  try {
    const r = await fetch("https://text.pollinations.ai/", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(9000),
    });
    if (r.ok) {
      const t = (await r.text()).trim();
      if (t && t.length > 5 && !/^error/i.test(t)) return t.slice(0, 3500);
    }
  } catch { /* try next */ }

  // 2) Pollinations POST (mistral fallback)
  try {
    const r = await fetch("https://text.pollinations.ai/", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...body, model: "mistral" }),
      signal: AbortSignal.timeout(9000),
    });
    if (r.ok) {
      const t = (await r.text()).trim();
      if (t && t.length > 5 && !/^error/i.test(t)) return t.slice(0, 3500);
    }
  } catch { /* try next */ }

  // 3) GET fallback (simple prompt)
  try {
    const prompt = `${SYSTEM_PROMPT}\n\nВопрос пользователя: ${user}\n\nОтветь кратко и по делу:`;
    const r = await fetch(`https://text.pollinations.ai/${encodeURIComponent(prompt.slice(0, 1800))}`, {
      signal: AbortSignal.timeout(9000),
    });
    if (r.ok) {
      const t = (await r.text()).trim();
      if (t && t.length > 5 && !/^error/i.test(t)) return t.slice(0, 3500);
    }
  } catch { /* ignore */ }

  return null;
}

function fallbackAnswer(_msg: string): string {
  return "Я помогу с TASKO VPN: тарифы 59/149/249/399 ₽, оплата (карта/СБП, Stars, CryptoBot), пробный период 3 дня, установка Android/iOS (INCY), режимы подключения и ссылка подписки. Напишите вопрос подробнее или обратитесь в поддержку: @SKPbITb.";
}

aiApp.options("*", () => new Response(null, { status: 204, headers: CORS }));

aiApp.post("/ask", async (c) => {
  try {
    const body: any = await c.req.json().catch(() => ({}));
    const message = String(body?.question || body?.message || body?.q || "").trim().slice(0, 2000);
    if (!message) return c.json({ ok: true, answer: "Напишите вопрос, и я помогу с TASKO VPN.", source: "empty" });

    const faq = localFaqAnswer(message);
    if (faq) return c.json({ ok: true, answer: faq, source: "faq" });

    const ip = (c.req.header("cf-connecting-ip") || c.req.header("x-forwarded-for") || "anon").split(",")[0].trim() || "anon";
    const tgId = String(body?.tg_id || body?.user_id || body?.initDataUnsafe?.user?.id || "").trim();
    const userKey = tgId ? `tg:${tgId}` : `ip:${ip}`;
    const allowed = await allowByCache(userKey);
    if (!allowed) return c.json({ ok: true, answer: "Лимит AI-помощника на сегодня исчерпан (15 вопросов в сутки). Напишите @SKPbITb — поможем лично.", source: "limit" });

    const answer = await askPollinations(message);
    return c.json({ ok: true, answer: answer || fallbackAnswer(message), source: answer ? "pollinations" : "fallback" });
  } catch (e) {
    console.error("[ai]", String(e));
    return c.json({ ok: true, answer: fallbackAnswer(""), source: "error-fallback" });
  }
});

aiApp.post("/*", async (c) => {
  const url = new URL(c.req.url);
  if (url.pathname.endsWith("/ask")) {
    // handled above
  }
  return c.json({ ok: true, answer: fallbackAnswer("") });
});

aiApp.all("*", () => new Response(JSON.stringify({ ok: false, error: "not_found" }), { status: 404, headers: CORS }));
