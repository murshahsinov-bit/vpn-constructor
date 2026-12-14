import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const SNAPEX_BASE = "https://pay.snapex.pro/api/v1/merchant";

function getApiKey(env: any): string {
  return String(env?.SNAPEX_API_KEY || "").trim();
}

async function fetchRubToUsdtRate(): Promise<number | null> {
  // Best-effort public rate; used only for fallback crypto-equivalent when RUB methods unavailable.
  const endpoints = [
    "https://open.er-api.com/v6/latest/USD",
    "https://api.exchangerate-api.com/v4/latest/USD",
  ];
  for (const url of endpoints) {
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(4000), headers: { "user-agent": "TASKO-VPN/1.0" } });
      if (!r.ok) continue;
      const j: any = await r.json().catch(() => ({}));
      const rub = Number(j?.rates?.RUB);
      if (rub > 10 && rub < 1000) return rub; // RUB per 1 USD
    } catch {}
  }
  return null;
}

function pickSnapexUrl(data: any): { paymentUrl: string; qrData: string; txId: string } {
  const d = data?.data && typeof data.data === "object" ? data.data : {};
  const r = data?.result && typeof data.result === "object" ? data.result : {};
  const inv = data?.invoice && typeof data.invoice === "object" ? data.invoice : {};
  const paymentUrl = String(
    data?.payment_url || data?.paymentUrl || data?.payment_link || data?.pay_url || data?.checkout_url || data?.invoice_url || data?.url ||
    d?.payment_url || d?.paymentUrl || d?.payment_link || d?.pay_url || d?.checkout_url || d?.invoice_url || d?.url ||
    r?.payment_url || r?.paymentUrl || r?.payment_link || r?.pay_url || r?.checkout_url || r?.invoice_url || r?.url ||
    inv?.payment_url || inv?.paymentUrl || inv?.url || ""
  );
  const qrData = String(data?.qr_data || data?.qr || d?.qr_data || d?.qr || r?.qr_data || r?.qr || "");
  const txId = String(data?.id || data?.payment_id || data?.transaction_id || data?.invoice_id || d?.id || d?.payment_id || d?.invoice_id || r?.id || r?.payment_id || "");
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

async function snapexCreate(apiKey: string, payload: Record<string, unknown>): Promise<{ ok: boolean; status: number; data: any; paymentUrl: string; qrData: string; txId: string; message: string }> {
  // Primary endpoint confirmed: POST /api/v1/merchant/invoices (404 on /payment/create).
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

export async function createSnapexPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const apiKey = getApiKey(input.env);
  if (!apiKey) return { ok: false, provider: "tasko_pay", error: "tasko_pay_not_configured" };

  const method = input.method === "sbp" ? "sbp" : "card";
  const basePayload: Record<string, unknown> = {
    amount: input.amountRub,
    currency: "RUB",
    order_id: input.orderId,
    external_id: input.orderId,
    description: input.description,
    method,
    payment_method: method,
    success_url: `${input.origin || ""}/webapp/?paid=1`,
    fail_url: `${input.origin || ""}/webapp/?paid=0`,
    return_url: `${input.origin || ""}/webapp/?paid=1`,
    callback_url: `${input.origin || ""}/api/webhook/snapex`,
    metadata: { user_id: input.userId, plan_id: input.plan.id, method: input.method },
  };

  try {
    // 1) Primary attempt: requested RUB method (card/sbp)
    const first = await snapexCreate(apiKey, basePayload);
    if (first.ok) {
      return { ok: true, provider: "tasko_pay", paymentUrl: first.paymentUrl || undefined, qrData: first.qrData || undefined, transactionId: first.txId || input.orderId, raw: first.data };
    }

    const firstMsg = first.message || "create_failed";
    const methodUnavailable = /method|currency|rub|sbp|card|not available|unsupported|disabled|inactive|not\s*enabled|forbidden|payment_method/i.test(firstMsg);

    // 2) Fallback: if RUB/card/sbp method unavailable on SnapEX, try crypto-equivalent (USDT) via supported method.
    if (methodUnavailable) {
      const rubPerUsd = await fetchRubToUsdtRate();
      if (rubPerUsd) {
        const amountUsd = Math.max(1, Number((input.amountRub / rubPerUsd).toFixed(2)));
        const fallbackPayload: Record<string, unknown> = {
          amount: amountUsd,
          currency: "USD",
          order_id: input.orderId,
          external_id: input.orderId,
          description: input.description,
          method: "crypto",
          payment_method: "crypto",
          success_url: `${input.origin || ""}/webapp/?paid=1`,
          fail_url: `${input.origin || ""}/webapp/?paid=0`,
          return_url: `${input.origin || ""}/webapp/?paid=1`,
          callback_url: `${input.origin || ""}/api/webhook/snapex`,
          metadata: { user_id: input.userId, plan_id: input.plan.id, method: input.method, fallback: "usdt_equivalent", rub: input.amountRub, rub_per_usd: rubPerUsd },
        };
        const second = await snapexCreate(apiKey, fallbackPayload);
        if (second.ok) {
          return { ok: true, provider: "tasko_pay", paymentUrl: second.paymentUrl || undefined, qrData: second.qrData || undefined, transactionId: second.txId || input.orderId, raw: { ...second.data, _fallback: "usdt_equivalent" } };
        }
        // If crypto fallback also failed, return combined real error.
        const secondMsg = second.message || "fallback_failed";
        return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: `SnapEX: ${firstMsg}; fallback: ${secondMsg}`.slice(0, 300) };
      }
      // No rate available - return real SnapEX error and clear guidance (handled by caller/UI)
      return { ok: false, provider: "tasko_pay", error: "tasko_pay_method_unavailable", detail: `SnapEX: ${firstMsg}`.slice(0, 300) };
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
