import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const SNAPEX_BASE = "https://pay.snapex.pro/api/v1/merchant";

function getApiKey(env: any): string {
  return String(env?.SNAPEX_API_KEY || "").trim();
}

export async function createSnapexPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const apiKey = getApiKey(input.env);
  if (!apiKey) return { ok: false, provider: "tasko_pay", error: "tasko_pay_not_configured" };

  const payload: Record<string, unknown> = {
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
    const resp = await fetch(`${SNAPEX_BASE}/payment/create`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "authorization": `Bearer ${apiKey}`,
        "x-api-key": apiKey,
      },
      body: JSON.stringify(payload),
    });
    const data: any = await resp.json().catch(() => ({}));
    const paymentUrl = String(data?.payment_url || data?.url || data?.data?.payment_url || data?.data?.url || "");
    const qrData = String(data?.qr_data || data?.qr || data?.data?.qr_data || data?.data?.qr || "");
    const txId = String(data?.id || data?.payment_id || data?.transaction_id || data?.data?.id || input.orderId);
    if (!resp.ok || (!paymentUrl && !qrData)) {
      return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: String(data?.message || data?.error || resp.status) };
    }
    return { ok: true, provider: "tasko_pay", paymentUrl: paymentUrl || undefined, qrData: qrData || undefined, transactionId: txId, raw: data };
  } catch (e: any) {
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: String(e?.message || e) };
  }
}

export async function verifySnapexWebhook(req: Request, env: any): Promise<{ ok: boolean; body?: any; error?: string; raw?: string }> {
  const secret = String(env?.SNAPEX_WEBHOOK_SECRET || "").trim();
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json", raw }; }
  if (!secret) {
    // If secret not configured, reject to be safe.
    return { ok: false, error: "webhook_not_configured", body, raw };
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
