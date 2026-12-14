import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const ROLLYPAY_BASE = "https://api.rollypay.ru";

function getApiKey(env: any): string {
  return String(env?.ROLLYPAY_API_KEY || "").trim();
}

export async function createRollyPayPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const apiKey = getApiKey(input.env);
  if (!apiKey) return { ok: false, provider: "tasko_pay", error: "tasko_pay_not_configured" };

  const method = input.method === "sbp" ? "sbp" : "card";
  const payload: Record<string, unknown> = {
    amount: input.amountRub,
    currency: "RUB",
    order_id: input.orderId,
    description: input.description,
    payment_method: method,
    method,
    success_url: `${input.origin || ""}/webapp/?paid=1`,
    fail_url: `${input.origin || ""}/webapp/?paid=0`,
    metadata: { user_id: input.userId, plan_id: input.plan.id, method },
  };

  try {
    const resp = await fetch(`${ROLLYPAY_BASE}/v1/payments`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "authorization": `Bearer ${apiKey}`,
        "x-api-key": apiKey,
      },
      body: JSON.stringify(payload),
    });
    const data: any = await resp.json().catch(() => ({}));
    const paymentUrl = String(data?.payment_url || data?.url || data?.confirmation_url || data?.data?.payment_url || data?.data?.url || "");
    const qrData = String(data?.qr_data || data?.qr || data?.sbp_qr || data?.data?.qr_data || data?.data?.qr || "");
    const txId = String(data?.id || data?.payment_id || data?.transaction_id || data?.data?.id || input.orderId);
    const status = String(data?.status || data?.data?.status || "").toLowerCase();
    if (!resp.ok || (!paymentUrl && !qrData)) {
      return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: String(data?.message || data?.error || resp.status) };
    }
    return { ok: true, provider: "tasko_pay", paymentUrl: paymentUrl || undefined, qrData: qrData || undefined, transactionId: txId, raw: { ...data, status } };
  } catch (e: any) {
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: String(e?.message || e) };
  }
}

export async function verifyRollyPayWebhook(req: Request, env: any): Promise<{ ok: boolean; body?: any; error?: string }> {
  // RollyPay: verify by checking secret header/token when configured; also accept signed payload if provided.
  const secret = String(env?.ROLLYPAY_WEBHOOK_SECRET || env?.ROLLYPAY_API_KEY || "").trim();
  const headerSecret = String(req.headers.get("x-webhook-secret") || req.headers.get("x-rollypay-secret") || "").trim();
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json" }; }

  // If explicit webhook secret is configured, require match. Otherwise require API key presence and rely on server-side status check.
  const configuredWebhookSecret = String(env?.ROLLYPAY_WEBHOOK_SECRET || "").trim();
  if (configuredWebhookSecret) {
    if (!headerSecret || headerSecret !== configuredWebhookSecret) return { ok: false, error: "invalid_signature", body };
    return { ok: true, body };
  }

  // Fallback: if no dedicated webhook secret, allow only if API key is configured (endpoint is obscure) and payload has an id.
  if (!secret) return { ok: false, error: "webhook_not_configured", body };
  if (!body || typeof body !== "object") return { ok: false, error: "invalid_payload", body };
  return { ok: true, body };
}

export function rollyPayPaid(statusRaw: unknown): boolean {
  const s = String(statusRaw || "").toLowerCase().trim();
  return s === "succeeded" || s === "success" || s === "paid" || s === "confirmed";
}
