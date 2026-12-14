import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const SNAPEX_BASE = "https://pay.snapex.pro/api/v1/merchant";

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
      signal: AbortSignal.timeout(10000),
    });
    const data: any = await resp.json().catch(() => ({}));
    const { paymentUrl, qrData, txId } = pickSnapexUrl(data);
    const message = extractSnapexError(data, resp.status);
    last = { ok: resp.ok && (!!paymentUrl || !!qrData), status: resp.status, data, paymentUrl, qrData, txId, message };
    if (resp.ok && (paymentUrl || qrData)) return last;
    // If endpoint not found, try next endpoint variant; otherwise return real error.
    if (resp.status === 404) continue;
    return last;
  }
  return last || { ok: false, status: 0, data: {}, paymentUrl: "", qrData: "", txId: "", message: "create_failed" };
}

function isRubAssetUnsupported(status: number, message: string): boolean {
  if (status !== 422) return false;
  const m = String(message || "").toLowerCase();
  return m.includes("rub") || m.includes("asset") || m.includes("method") || m.includes("not enabled") || m.includes("unsupported");
}

export async function createSnapexPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const apiKey = getApiKey(input.env);
  if (!apiKey) return { ok: false, provider: "tasko_pay", error: "tasko_pay_not_configured" };

  const method = input.method === "sbp" ? "sbp" : "card";
  const origin = String(input.origin || "").trim().replace(/\/+$/, "");
  const orderId = String(input.orderId || "").trim() || `taskopay-${Date.now()}`;

  // SnapEX Merchant API (invoices): for RUB SBP/card pass price_amount/price_currency/asset_id rub/lock_method + Idempotency-Key.
  const basePayload: Record<string, unknown> = {
    price_amount: String(input.amountRub),
    price_currency: "RUB",
    asset_id: "rub",
    lock_method: true,
    external_id: orderId,
    description: input.description,
    success_url: origin ? `${origin}/webapp/?paid=1` : undefined,
    cancel_url: origin ? `${origin}/webapp/?paid=0` : undefined,
    callback_url: origin ? `${origin}/api/webhook/snapex` : undefined,
    metadata: { user_id: input.userId, plan_id: input.plan.id, method, order_id: orderId },
  };
  // Remove undefined fields
  for (const k of Object.keys(basePayload)) { if (basePayload[k] === undefined) delete basePayload[k]; }

  try {
    // 1) Primary attempt: RUB invoice locked to RUB (QR/SBP/card flow per method)
    const first = await snapexCreate(apiKey, orderId, basePayload);
    if (first.ok) {
      return { ok: true, provider: "tasko_pay", paymentUrl: first.paymentUrl || undefined, qrData: first.qrData || undefined, transactionId: first.txId || orderId, raw: first.data };
    }

    const firstMsg = first.message || "create_failed";

    // 2) If RUB asset/method is not enabled (422), fallback to normal multi-currency RUB invoice without asset_id/lock_method.
    if (isRubAssetUnsupported(first.status, firstMsg)) {
      const fallbackPayload: Record<string, unknown> = {
        price_amount: String(input.amountRub),
        price_currency: "RUB",
        external_id: orderId,
        description: input.description,
        success_url: origin ? `${origin}/webapp/?paid=1` : undefined,
        cancel_url: origin ? `${origin}/webapp/?paid=0` : undefined,
        callback_url: origin ? `${origin}/api/webhook/snapex` : undefined,
        metadata: { user_id: input.userId, plan_id: input.plan.id, method, order_id: orderId, fallback: "rub_multicurrency" },
      };
      for (const k of Object.keys(fallbackPayload)) { if (fallbackPayload[k] === undefined) delete fallbackPayload[k]; }
      const second = await snapexCreate(apiKey, orderId, fallbackPayload);
      if (second.ok) {
        return { ok: true, provider: "tasko_pay", paymentUrl: second.paymentUrl || undefined, qrData: second.qrData || undefined, transactionId: second.txId || orderId, raw: { ...(second.data || {}), _fallback: "rub_multicurrency" } };
      }
      const secondMsg = second.message || "fallback_failed";
      return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: `SnapEX: ${firstMsg}; fallback: ${secondMsg}`.slice(0, 300) };
    }

    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: `SnapEX: ${firstMsg}`.slice(0, 300) };
  } catch (e: any) {
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: `SnapEX: ${String(e?.message || e).slice(0, 200)}` };
  }
}

export async function verifySnapexWebhook(req: Request, env: any): Promise<{ ok: boolean; body?: any; error?: string; raw?: string }> {
  const secret = String(env?.SNAPEX_WEBHOOK_SECRET || "").trim();
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json", raw }; }
  if (!secret) {
    // Secret is optional per deployment config; accept payload when not configured.
    return { ok: true, body, raw };
  }
  const sig = String(req.headers.get("webhook-signature") || req.headers.get("x-webhook-signature") || "").trim();
  if (!sig) return { ok: false, error: "missing_signature", body, raw };
  try {
    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const buf = await crypto.subtle.sign("HMAC", key, enc.encode(raw));
    const expected = Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
    const expectedB64 = btoa(String.fromCharCode(...new Uint8Array(buf)));
    const normalized = sig.replace(/^sha256=/i, "").trim();
    const ok = normalized === expected || normalized === expectedB64 || sig === expected || sig === expectedB64;
    if (!ok) return { ok: false, error: "invalid_signature", body, raw };
  } catch {
    return { ok: false, error: "signature_check_failed", body, raw };
  }
  return { ok: true, body, raw };
}
