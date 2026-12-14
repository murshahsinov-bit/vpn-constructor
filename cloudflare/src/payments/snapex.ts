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
  const paymentUrl = String(data?.payment_url || data?.url || data?.data?.payment_url || data?.data?.url || data?.result?.payment_url || data?.result?.url || "");
  const qrData = String(data?.qr_data || data?.qr || data?.data?.qr_data || data?.data?.qr || data?.result?.qr_data || "");
  const txId = String(data?.id || data?.payment_id || data?.transaction_id || data?.data?.id || data?.result?.id || "");
  return { paymentUrl, qrData, txId };
}

async function snapexCreate(apiKey: string, payload: Record<string, unknown>): Promise<{ ok: boolean; status: number; data: any; paymentUrl: string; qrData: string; txId: string; message: string }> {
  const resp = await fetch(`${SNAPEX_BASE}/payment/create`, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "authorization": `Bearer ${apiKey}`,
      "x-api-key": apiKey,
    },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(10000),
  });
  const data: any = await resp.json().catch(() => ({}));
  const { paymentUrl, qrData, txId } = pickSnapexUrl(data);
  const message = String(data?.message || data?.error || data?.detail || data?.msg || (resp.ok ? "" : `HTTP ${resp.status}`) || "").slice(0, 240);
  return { ok: resp.ok && (!!paymentUrl || !!qrData), status: resp.status, data, paymentUrl, qrData, txId, message };
}

export async function createSnapexPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const apiKey = getApiKey(input.env);
  if (!apiKey) return { ok: false, provider: "tasko_pay", error: "tasko_pay_not_configured" };

  const basePayload: Record<string, unknown> = {
    amount: input.amountRub,
    currency: "RUB",
    order_id: input.orderId,
    description: input.description,
    method: input.method === "sbp" ? "sbp" : "card",
    success_url: `${input.origin || ""}/webapp/?paid=1`,
    fail_url: `${input.origin || ""}/webapp/?paid=0`,
    metadata: { user_id: input.userId, plan_id: input.plan.id, method: input.method },
  };

  try {
    // 1) Primary attempt: requested RUB method (card/sbp)
    const first = await snapexCreate(apiKey, basePayload);
    if (first.ok) {
      return { ok: true, provider: "tasko_pay", paymentUrl: first.paymentUrl || undefined, qrData: first.qrData || undefined, transactionId: first.txId || input.orderId, raw: first.data };
    }

    const firstMsg = first.message || "create_failed";
    const methodUnavailable = /method|currency|rub|sbp|card|not available|unsupported|disabled|inactive|not\s*enabled|forbidden/i.test(firstMsg);

    // 2) Fallback: if RUB/card/sbp method unavailable on SnapEX, try crypto-equivalent (USDT) via supported method.
    if (methodUnavailable) {
      const rubPerUsd = await fetchRubToUsdtRate();
      if (rubPerUsd) {
        const amountUsd = Math.max(1, Number((input.amountRub / rubPerUsd).toFixed(2)));
        const fallbackPayload: Record<string, unknown> = {
          amount: amountUsd,
          currency: "USD",
          order_id: input.orderId,
          description: input.description,
          method: "crypto",
          success_url: `${input.origin || ""}/webapp/?paid=1`,
          fail_url: `${input.origin || ""}/webapp/?paid=0`,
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
