import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const SNAPEX_BASE = "https://snapex.pro/api/v1/merchant";

function getApiKey(env: any): string {
  return String(env?.SNAPEX_API_KEY || "").trim();
}

function pickSnapexUrl(data: any): { paymentUrl: string; qrData: string; txId: string } {
  const d = data?.data && typeof data.data === "object" ? data.data : {};
  const r = data?.result && typeof data.result === "object" ? data.result : {};
  const inv = data?.invoice && typeof data.invoice === "object" ? data.invoice : {};
  const payment = d?.payment && typeof d.payment === "object" ? d.payment : (data?.payment && typeof data.payment === "object" ? data.payment : {});
  const rub = payment?.rub && typeof payment.rub === "object" ? payment.rub : (d?.payment?.rub && typeof d.payment.rub === "object" ? d.payment.rub : {});

  const paymentUrl = String(
    d?.pay_url || d?.payment_url || d?.paymentUrl || d?.payment_link || d?.checkout_url || d?.invoice_url || d?.url ||
    data?.pay_url || data?.payment_url || data?.paymentUrl || data?.payment_link || data?.checkout_url || data?.invoice_url || data?.url ||
    r?.payment_url || r?.paymentUrl || r?.pay_url || r?.url ||
    inv?.payment_url || inv?.pay_url || inv?.url ||
    payment?.url || ""
  ).trim();

  // For RUB QR SBP SnapEX returns qr link in payment.rub.link (qr.nspk.ru) and also payment.address.
  const qrData = String(
    rub?.link || rub?.qr_link || rub?.qr || rub?.image ||
    payment?.qr_link || payment?.qr || payment?.address ||
    d?.qr_data || d?.qr || data?.qr_data || data?.qr || r?.qr_data || r?.qr || ""
  ).trim();

  const txId = String(d?.invoice_id || d?.id || d?.payment_id || d?.transaction_id || data?.id || data?.payment_id || data?.transaction_id || data?.invoice_id || r?.id || r?.payment_id || "").trim();
  return { paymentUrl, qrData, txId };
}

function stringifyErrValue(v: unknown): string {
  if (v == null) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  if (Array.isArray(v)) {
    const parts = v.map((x) => stringifyErrValue(x)).filter(Boolean);
    return parts.join("; ").slice(0, 400);
  }
  if (typeof v === "object") {
    const o = v as any;
    const msg = stringifyErrValue(o.message || o.error || o.detail || o.description || o.reason || o.code);
    if (msg) return msg;
    try { return JSON.stringify(v).slice(0, 400); } catch { return "[object]"; }
  }
  return String(v).slice(0, 400);
}

function extractSnapexError(data: any, status: number): string {
  const parts = [data?.message, data?.error, data?.detail, data?.details, data?.errors, data?.msg]
    .map((v) => stringifyErrValue(v))
    .filter((s) => s && s !== "[object Object]");
  const uniq: string[] = [];
  for (const p of parts) { if (!uniq.includes(p)) uniq.push(p); }
  const joined = uniq.join(" | ").trim();
  return (joined || (status ? `HTTP ${status}` : "create_failed")).slice(0, 300);
}

async function snapexCreate(apiKey: string, orderId: string, payload: Record<string, unknown>): Promise<{ ok: boolean; status: number; data: any; paymentUrl: string; qrData: string; txId: string; message: string }> {
  // Primary endpoint confirmed by SnapEX docs: POST /api/v1/merchant/invoices
  const endpoints = [`${SNAPEX_BASE}/invoices`, `${SNAPEX_BASE}/payment/create`];
  let last: { ok: boolean; status: number; data: any; paymentUrl: string; qrData: string; txId: string; message: string } | null = null;
  for (const endpoint of endpoints) {
    try {
      const resp = await fetch(endpoint, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "accept": "application/json",
          "authorization": `Bearer ${apiKey}`,
          "x-api-key": apiKey,
          "Idempotency-Key": String(orderId),
        },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(15000),
      });
      const data: any = await resp.json().catch(() => ({}));
      const { paymentUrl, qrData, txId } = pickSnapexUrl(data);
      const message = extractSnapexError(data, resp.status);
      last = { ok: resp.ok && (!!paymentUrl || !!qrData), status: resp.status, data, paymentUrl, qrData, txId, message };
      if (resp.ok && (paymentUrl || qrData)) return last;
      // If endpoint not found, try next endpoint variant; otherwise return real error.
      if (resp.status === 404) continue;
      return last;
    } catch (e: any) {
      const msg = String(e?.name === "AbortError" ? "timeout" : (e?.message || e || "request_failed")).slice(0, 160);
      last = { ok: false, status: 0, data: {}, paymentUrl: "", qrData: "", txId: "", message: msg };
      // try next endpoint on timeout/network error
      continue;
    }
  }
  return last || { ok: false, status: 0, data: {}, paymentUrl: "", qrData: "", txId: "", message: "create_failed" };
}

function isRubAssetUnsupported(status: number, _message: string): boolean {
  // SnapEX can return 400/422 with generic "request is invalid" when RUB QR is not enabled or payload is rejected.
  return status === 400 || status === 422;
}

export async function createSnapexPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const apiKey = getApiKey(input.env);
  if (!apiKey) return { ok: false, provider: "tasko_pay", error: "tasko_pay_unavailable" };

  const method = input.method === "crypto" ? "crypto" : "card";
  const origin = String(input.origin || "").trim().replace(/\/+$/, "");
  const orderId = String(input.orderId || "").trim() || `taskopay-${Date.now()}`;

  // Crypto: multi-currency invoice (no RUB lock) so buyer can pay by crypto on SnapEX page.
  if (method === "crypto") {
    const payload: Record<string, unknown> = {
      price_amount: String(input.amountRub),
      price_currency: "RUB",
      external_id: orderId,
      success_url: origin ? `${origin}/webapp/?paid=1` : undefined,
      cancel_url: origin ? `${origin}/webapp/?paid=0` : undefined,
    };
    for (const k of Object.keys(payload)) { if (payload[k] === undefined) delete payload[k]; }
    const r = await snapexCreate(apiKey, orderId, payload);
    if (r.ok) return { ok: true, provider: "tasko_pay", paymentUrl: r.paymentUrl || undefined, qrData: r.qrData || undefined, transactionId: r.txId || orderId, raw: r.data };
    const msg = r.message === "timeout" ? "Платёжный сервис не ответил вовремя. Попробуйте ещё раз." : (r.message || "create_failed");
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: msg.slice(0, 300) };
  }

  // Card/SBP (single button): try RUB QR locked first, then fallback to multi-currency RUB invoice.
  const basePayload: Record<string, unknown> = {
    price_amount: String(input.amountRub),
    price_currency: "RUB",
    asset_id: "rub",
    lock_method: true,
    external_id: orderId,
  };

  try {
    const first = await snapexCreate(apiKey, orderId, basePayload);
    if (first.ok) {
      return { ok: true, provider: "tasko_pay", paymentUrl: first.paymentUrl || undefined, qrData: first.qrData || undefined, transactionId: first.txId || orderId, raw: first.data };
    }

    const firstMsg = first.message || "create_failed";

    // Fallback on 400/422 (e.g. RUB not enabled / request invalid): normal multi-currency RUB invoice.
    if (isRubAssetUnsupported(first.status, firstMsg)) {
      const fallbackPayload: Record<string, unknown> = {
        price_amount: String(input.amountRub),
        price_currency: "RUB",
        external_id: orderId,
        success_url: origin ? `${origin}/webapp/?paid=1` : undefined,
        cancel_url: origin ? `${origin}/webapp/?paid=0` : undefined,
      };
      for (const k of Object.keys(fallbackPayload)) { if (fallbackPayload[k] === undefined) delete fallbackPayload[k]; }
      const second = await snapexCreate(apiKey, `${orderId}-fb`, fallbackPayload);
      if (second.ok) {
        return { ok: true, provider: "tasko_pay", paymentUrl: second.paymentUrl || undefined, qrData: second.qrData || undefined, transactionId: second.txId || orderId, raw: { ...(second.data || {}), _fallback: "rub_multicurrency" } };
      }
      const secondMsg = second.message || "fallback_failed";
      return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: `${firstMsg}; ${secondMsg}`.slice(0, 300) };
    }

    const msg = firstMsg === "timeout" ? "Платёжный сервис не ответил вовремя. Попробуйте ещё раз." : firstMsg;
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: msg.slice(0, 300) };
  } catch (e: any) {
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: String(e?.message || e).slice(0, 200) };
  }
}

function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export async function verifySnapexWebhook(req: Request, env: any): Promise<{ ok: boolean; body?: any; error?: string; raw?: string; webhookId?: string; timestamp?: number }> {
  const secret = String(env?.SNAPEX_WEBHOOK_SECRET || "").trim();
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json", raw }; }

  const webhookId = String(req.headers.get("Webhook-Id") || req.headers.get("webhook-id") || req.headers.get("x-webhook-id") || "").trim();
  const tsHeader = String(req.headers.get("Webhook-Timestamp") || req.headers.get("webhook-timestamp") || req.headers.get("x-webhook-timestamp") || "").trim();
  const ts = Number(tsHeader || "0") || 0;

  if (!secret) {
    // Fail-closed: secret is not configured => do not trust webhook payload.
    // Handler must confirm invoice status via SnapEX API before crediting.
    console.warn("[snapex] SNAPEX_WEBHOOK_SECRET is not set; unsigned webhook requires API status confirmation");
    return { ok: false, error: "secret_not_configured", body, raw, webhookId, timestamp: ts, needsApiConfirmation: true } as any;
  }

  const sig = String(
    req.headers.get("Webhook-Signature") ||
    req.headers.get("webhook-signature") ||
    req.headers.get("x-webhook-signature") ||
    ""
  ).trim();
  if (!sig) return { ok: false, error: "missing_signature", body, raw, webhookId, timestamp: ts };

  // Reject stale timestamps (> 5 minutes) when timestamp is present.
  if (ts > 0) {
    const now = Math.floor(Date.now() / 1000);
    if (Math.abs(now - ts) > 300) return { ok: false, error: "stale_timestamp", body, raw, webhookId, timestamp: ts };
  }

  try {
    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    // Spec: expected = "v1=" + hex(HMAC-SHA256(secret, Webhook-Timestamp + "." + rawBody))
    const signedPayload = tsHeader ? `${tsHeader}.${raw}` : raw;
    const buf = await crypto.subtle.sign("HMAC", key, enc.encode(signedPayload));
    const hex = Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
    const expectedV1 = `v1=${hex}`;
    const expectedHex = hex;

    // Also support legacy schemes: plain hex/base64 of raw body (no timestamp prefix)
    const legacyBuf = tsHeader ? await crypto.subtle.sign("HMAC", key, enc.encode(raw)) : buf;
    const legacyHex = Array.from(new Uint8Array(legacyBuf)).map((b) => b.toString(16).padStart(2, "0")).join("");
    const legacyB64 = btoa(String.fromCharCode(...new Uint8Array(legacyBuf)));

    const normalized = sig.trim();
    const candidates = [expectedV1, expectedHex, legacyHex, legacyB64, `sha256=${legacyHex}`];
    const ok = candidates.some((c) => timingSafeEqual(normalized, c));
    if (!ok) return { ok: false, error: "invalid_signature", body, raw, webhookId, timestamp: ts };
  } catch {
    return { ok: false, error: "signature_check_failed", body, raw, webhookId, timestamp: ts };
  }
  return { ok: true, body, raw, webhookId, timestamp: ts };
}

export async function confirmSnapexInvoicePaid(env: any, invoiceId: string): Promise<{ ok: boolean; paid: boolean; status?: string; amountRub?: number; externalId?: string; raw?: any; error?: string }> {
  const apiKey = getApiKey(env);
  const id = String(invoiceId || "").trim();
  if (!apiKey) return { ok: false, paid: false, error: "missing_api_key" };
  if (!id) return { ok: false, paid: false, error: "missing_invoice_id" };
  try {
    const resp = await fetch(`${SNAPEX_BASE}/invoices/${encodeURIComponent(id)}`, {
      method: "GET",
      headers: { "accept": "application/json", "authorization": `Bearer ${apiKey}`, "x-api-key": apiKey },
      signal: AbortSignal.timeout(10000),
    });
    const data: any = await resp.json().catch(() => ({}));
    if (!resp.ok) return { ok: false, paid: false, error: extractSnapexError(data, resp.status), raw: data };
    const d = data?.data && typeof data.data === "object" ? data.data : data;
    const status = String(d?.status || data?.status || "").toLowerCase();
    const paid = status === "paid" || status === "success" || status === "succeeded" || status === "confirmed" || status === "completed";
    const amountRub = Math.round(Number(d?.price_amount ?? d?.amount ?? d?.amount_rub ?? data?.price_amount ?? data?.amount ?? 0) || 0);
    const externalId = String(d?.external_id || d?.order_id || data?.external_id || data?.order_id || "").trim();
    return { ok: true, paid, status, amountRub, externalId, raw: data };
  } catch (e: any) {
    return { ok: false, paid: false, error: String(e?.message || e).slice(0, 200) };
  }
}
