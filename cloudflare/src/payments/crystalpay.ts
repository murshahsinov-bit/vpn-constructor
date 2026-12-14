import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const CRYSTALPAY_BASE = "https://api.crystalpay.io/v2";

function getCreds(env: any): { login: string; secret: string } {
  return {
    login: String(env?.CRYSTALPAY_LOGIN || "").trim(),
    secret: String(env?.CRYSTALPAY_SECRET || "").trim(),
  };
}

export async function createCrystalPayPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const { login, secret } = getCreds(input.env);
  if (!login || !secret) return { ok: false, provider: "crystalpay", error: "crystalpay_not_configured" };

  const payload: Record<string, unknown> = {
    auth_login: login,
    auth_secret: secret,
    amount: input.amountRub,
    amount_currency: "RUB",
    type: "purchase",
    description: input.description.slice(0, 512),
    redirect_url: `${input.origin || ""}/webapp/?paid=1`,
    callback_url: `${input.origin || ""}/api/webhook/crystalpay`,
    extra: input.orderId,
    payer_details: input.userId,
    // method hints (CrystalPay may ignore unknown fields safely)
    method: input.method === "sbp" ? "SBP" : "CARDRUB",
  };

  try {
    const resp = await fetch(`${CRYSTALPAY_BASE}/invoice/create/`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data: any = await resp.json().catch(() => ({}));
    const ok = resp.ok && (data?.error === false || data?.error === "false" || data?.id || data?.url);
    const paymentUrl = String(data?.url || data?.payment_url || "").trim();
    const txId = String(data?.id || data?.invoice_id || input.orderId).trim();
    if (!ok || !paymentUrl) {
      return {
        ok: false,
        provider: "crystalpay",
        error: "crystalpay_create_failed",
        detail: String(data?.errors?.[0] || data?.message || data?.error || resp.status).slice(0, 200),
      };
    }
    return { ok: true, provider: "crystalpay", paymentUrl, transactionId: txId, raw: data };
  } catch (e: any) {
    return { ok: false, provider: "crystalpay", error: "crystalpay_create_failed", detail: String(e?.message || e).slice(0, 200) };
  }
}

function toHex(buffer: ArrayBuffer): string {
  return Array.from(new Uint8Array(buffer)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function verifyCrystalPayWebhook(req: Request, env: any): Promise<{ ok: boolean; body?: any; error?: string; raw?: string }> {
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json", raw }; }

  const { secret } = getCreds(env);
  if (!secret) return { ok: false, error: "crystalpay_not_configured", body, raw };

  // CrystalPay signature: SHA-1(id:secret) (common v2 callback signature)
  const sig = String(req.headers.get("x-signature") || req.headers.get("signature") || body?.signature || body?.sign || "").trim().toLowerCase();
  const id = String(body?.id || body?.invoice_id || "").trim();
  if (!sig) return { ok: false, error: "missing_signature", body, raw };
  if (!id) return { ok: false, error: "missing_id", body, raw };

  try {
    const expectedBuf = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(`${id}:${secret}`));
    const expected = toHex(expectedBuf).toLowerCase();
    if (sig !== expected) return { ok: false, error: "invalid_signature", body, raw };
  } catch {
    return { ok: false, error: "signature_check_failed", body, raw };
  }

  return { ok: true, body, raw };
}

export function crystalPayPaid(body: any): boolean {
  const state = String(body?.state || body?.status || "").toLowerCase().trim();
  return state === "payed" || state === "paid" || state === "success" || state === "completed";
}
