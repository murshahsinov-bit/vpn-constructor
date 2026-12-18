import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const XROCKET_BASE = "https://pay.api.xrocket.exchange";

function getApiKey(env: any): string {
  return String(env?.XROCKET_API_KEY || "").trim();
}

function getWebhookSecret(env: any): string {
  // xRocket Pay uses a dedicated webhook secret (separate from API token) per docs.
  return String(env?.XROCKET_WEBHOOK_SECRET || env?.XROCKET_WEBHOOK_TOKEN || "").trim();
}

function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function pickInvoiceUrl(data: any): string {
  const links = data?.links && typeof data.links === "object" ? data.links : {};
  return String(
    links.webLink ||
    links.telegramBotLink ||
    links.telegramMiniAppLink ||
    data?.webLink ||
    data?.telegramBotLink ||
    ""
  ).trim();
}

const RUB_USDT_RATE_CACHE_URL = "https://cache.taskovpn.internal/rates/rub-usdt";
const RUB_USDT_FALLBACK = 95;

async function getRubPerUsdtRate(): Promise<{ rate: number; source: string }> {
  const fallback = RUB_USDT_FALLBACK;
  const cache = (globalThis as any).caches?.default;
  const cacheKey = new Request(RUB_USDT_RATE_CACHE_URL, { method: "GET" });
  if (cache) {
    try {
      const hit = await cache.match(cacheKey);
      if (hit) {
        const j: any = await hit.json().catch(() => ({}));
        const r = Number(j?.rate || 0);
        if (Number.isFinite(r) && r >= 50 && r <= 300) return { rate: r, source: String(j?.source || "cache") };
      }
    } catch {}
  }

  let rate = fallback;
  let source = "fallback";
  try {
    const resp = await fetch("https://api.coingecko.com/api/v3/simple/price?ids=tether&vs_currencies=rub", {
      headers: { "accept": "application/json" },
      signal: AbortSignal.timeout(6000),
    });
    const data: any = await resp.json().catch(() => ({}));
    const r = Number(data?.tether?.rub || 0);
    if (resp.ok && Number.isFinite(r) && r >= 50 && r <= 300) {
      rate = r;
      source = "coingecko";
    }
  } catch {
    // fallback
  }

  if (cache) {
    try {
      const body = JSON.stringify({ rate, source, ts: Date.now() });
      await cache.put(cacheKey, new Response(body, { status: 200, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=3600" } }));
    } catch {}
  }
  return { rate, source };
}

async function rubToUsdt(amountRub: number): Promise<{ usdt: number; rateRubPerUsdt: number; source: string }> {
  const rub = Math.max(0, Number(amountRub) || 0);
  const { rate, source } = await getRubPerUsdtRate();
  const safeRate = (Number.isFinite(rate) && rate >= 50 && rate <= 300) ? rate : RUB_USDT_FALLBACK;
  // minimum 0.5 USDT, round to 2 decimals (safe for invoice)
  const usdt = Math.max(0.5, Math.round((rub / safeRate) * 100) / 100);
  return { usdt, rateRubPerUsdt: safeRate, source };
}

export async function createXrocketInvoice(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const apiKey = getApiKey(input.env);
  if (!apiKey) return { ok: false, provider: "xrocket", error: "xrocket_not_configured" };

  const origin = String(input.origin || "").trim().replace(/\/+$/, "");
  const orderId = String(input.orderId || "").trim() || `xrocket-${Date.now()}`;
  const callbackUrl = origin ? `${origin}/api/webhook/xrocket` : undefined;
  const amountRub = Math.max(0, Math.round(Number(input.amountRub || 0)));
  const { usdt, rateRubPerUsdt, source: rateSource } = await rubToUsdt(amountRub);

  // xRocket Pay API uses priceAmount/priceCurrency (crypto/fiat). RUB may be unavailable as asset,
  // so we convert RUB->USDT and create a USDT-priced invoice.
  const payload: Record<string, unknown> = {
    priceAmount: String(usdt.toFixed(2)),
    priceCurrency: "USDT",
    description: String(input.description || `TASKO VPN - ${input.plan.title}`).slice(0, 1000),
    clientInvoiceId: orderId.slice(0, 128),
    expiresIn: 3600000, // 1 hour in ms (per xRocket docs)
    callback: callbackUrl ? { callbackUrl, payload: { orderId, planId: input.plan.id, userId: String(input.userId), amountRub, amountUsdt: usdt } } : undefined,
    url: origin ? { successUrl: `${origin}/webapp/?paid=1`, cancelUrl: `${origin}/webapp/?paid=0` } : undefined,
  };
  for (const k of Object.keys(payload)) { if (payload[k] === undefined) delete payload[k]; }

  try {
    const resp = await fetch(`${XROCKET_BASE}/api/v1/invoices`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "accept": "application/json",
        "authorization": `Bearer ${apiKey}`,
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(15000),
    });
    const data: any = await resp.json().catch(() => ({}));
    const paymentUrl = pickInvoiceUrl(data);
    const txId = String(data?.id || data?.invoiceId || orderId).trim();
    if (!resp.ok || !paymentUrl) {
      const detail = String(data?.detail || data?.message || data?.title || (resp.status ? `HTTP ${resp.status}` : "create_failed")).slice(0, 300);
      return { ok: false, provider: "xrocket", error: "xrocket_create_failed", detail, raw: { ...((data && typeof data === "object") ? data : {}), _rate: { rubPerUsdt: rateRubPerUsdt, source: rateSource, usdt } } };
    }
    return { ok: true, provider: "xrocket", paymentUrl, transactionId: txId, raw: { ...((data && typeof data === "object") ? data : {}), _rate: { rubPerUsdt: rateRubPerUsdt, source: rateSource, usdt, amountRub } } };
  } catch (e: any) {
    const msg = String(e?.name === "AbortError" ? "timeout" : (e?.message || e || "request_failed")).slice(0, 200);
    return { ok: false, provider: "xrocket", error: "xrocket_create_failed", detail: msg };
  }
}

export type XrocketWebhookVerifyResult = {
  ok: boolean;
  body?: any;
  raw?: string;
  error?: string;
  webhookId?: string;
  timestamp?: number;
  event?: string;
};

export async function verifyXrocketWebhook(req: Request, env: any): Promise<XrocketWebhookVerifyResult> {
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json", raw }; }

  const secret = getWebhookSecret(env);
  const signature = String(req.headers.get("Signature") || req.headers.get("signature") || "").trim();
  const version = String(req.headers.get("Signature-Version") || req.headers.get("signature-version") || "").trim();
  const tsHeader = String(req.headers.get("Signature-Timestamp") || req.headers.get("signature-timestamp") || "").trim();
  const ts = Number(tsHeader || "0") || 0;
  const webhookId = String(body?.id || "").trim();

  if (!secret) {
    // Secret not configured: accept payload (same fail-open policy as snapex when secret is absent).
    return { ok: true, body, raw, webhookId, timestamp: ts, event: String(body?.data?.event || "") };
  }

  if (!signature || !version || !tsHeader) return { ok: false, error: "missing_signature_headers", body, raw, webhookId, timestamp: ts };
  if (version !== "v1") return { ok: false, error: "unsupported_signature_version", body, raw, webhookId, timestamp: ts };

  // Replay protection: 5 minute tolerance (docs recommend 300000ms)
  const now = Date.now();
  if (Math.abs(now - ts) > 300000) return { ok: false, error: "stale_timestamp", body, raw, webhookId, timestamp: ts };

  try {
    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const signedString = `${tsHeader}.${raw}`;
    const buf = await crypto.subtle.sign("HMAC", key, enc.encode(signedString));
    const expectedHex = Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");

    const receivedHex = signature.toLowerCase();
    const expectedBuf = enc.encode(expectedHex);
    const receivedBuf = enc.encode(receivedHex);
    const ok = expectedBuf.length === receivedBuf.length && timingSafeEqual(expectedHex, receivedHex);
    if (!ok) return { ok: false, error: "invalid_signature", body, raw, webhookId, timestamp: ts };
  } catch {
    return { ok: false, error: "signature_check_failed", body, raw, webhookId, timestamp: ts };
  }

  return { ok: true, body, raw, webhookId, timestamp: ts, event: String(body?.data?.event || "") };
}

export function extractXrocketPaidOrder(body: any): { paid: boolean; orderId: string; userId: string; planId: string; invoiceId: string; amountRub: number } {
  const data = body?.data && typeof body.data === "object" ? body.data : {};
  const event = String(data?.event || "").trim();
  const invoice = data?.invoice && typeof data.invoice === "object" ? data.invoice : {};
  const payment = data?.payment && typeof data.payment === "object" ? data.payment : {};
  const status = String(invoice?.status || "").trim().toLowerCase();
  // For invoice_status_changed paid is definitive. For payment_status_changed accept only payment.status paid.
  const isPaid = event === "invoice_status_changed" ? status === "paid" : (String(payment?.status || "").toLowerCase() === "paid");

  const cbPayload = invoice?.callback?.payload && typeof invoice.callback.payload === "object" ? invoice.callback.payload : {};
  const orderId = String(cbPayload?.orderId || invoice?.clientInvoiceId || "").trim();
  const userId = String(cbPayload?.userId || cbPayload?.tgId || "").trim();
  const planId = String(cbPayload?.planId || "").trim();

  // Amount: prefer explicit RUB amount from our callback payload (invoice itself may be priced in USDT).
  let amountRub = Number(cbPayload?.amountRub || 0) || 0;
  if (!amountRub) {
    if (String(invoice?.priceCurrency || "").toUpperCase() === "RUB") {
      amountRub = Number(invoice?.priceAmount || 0) || 0;
    } else if (String(payment?.receiveCurrency || "").toUpperCase() === "RUB" && Number(payment?.receiveAmount || 0) > 0) {
      amountRub = Number(payment.receiveAmount);
    }
  }

  return {
    paid: isPaid,
    orderId,
    userId,
    planId,
    invoiceId: String(invoice?.id || "").trim(),
    amountRub,
  };
}
