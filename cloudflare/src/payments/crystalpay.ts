import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

const CRYSTALPAY_API = "https://api.crystalpay.io/v3";

function getCreds(env: any): { login: string; secret: string; salt: string } {
  return {
    login: String(env?.CRYSTALPAY_LOGIN || "").trim(),
    secret: String(env?.CRYSTALPAY_SECRET || "").trim(),
    salt: String(env?.CRYSTALPAY_SALT || "").trim(),
  };
}

export async function createCrystalPayPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const { login, secret } = getCreds(input.env);
  if (!login || !secret) return { ok: false, provider: "crystalpay", error: "crystalpay_not_configured" };

  const origin = String(input.origin || "").replace(/\/+$/, "");
  const payload: Record<string, unknown> = {
    auth_login: login,
    auth_secret: secret,
    amount: Number(input.amountRub),
    currency: "RUB",
    type: "purchase",
    lifetime: 30,
    description: String(input.description || "").slice(0, 512),
    redirect_url: `${origin}/webapp/?paid=1`,
    callback_url: `${origin}/api/webhook/crystalpay`,
    extra: String(input.orderId || "").slice(0, 255),
  };

  // Optional: keep payer context for support (safe, no secrets)
  if (input.userId) {
    payload.payer_details = { telegram_id: String(input.userId) };
  }

  try {
    const resp = await fetch(`${CRYSTALPAY_API}/invoice/create/`, {
      method: "POST",
      headers: { "content-type": "application/json", "accept": "application/json" },
      body: JSON.stringify(payload),
    });
    const data: any = await resp.json().catch(() => ({}));
    const apiError = data?.error === true || data?.error === "true";
    const paymentUrl = String(data?.url || "").trim();
    const txId = String(data?.id || "").trim();
    const ok = resp.ok && !apiError && !!paymentUrl && !!txId;
    if (!ok) {
      const errText = Array.isArray(data?.errors) ? data.errors.filter(Boolean).join(",") : "";
      return {
        ok: false,
        provider: "crystalpay",
        error: "crystalpay_create_failed",
        detail: String(errText || data?.message || data?.error || resp.status).slice(0, 200),
      };
    }
    return { ok: true, provider: "crystalpay", paymentUrl, transactionId: txId, raw: data };
  } catch (e: any) {
    return {
      ok: false,
      provider: "crystalpay",
      error: "crystalpay_create_failed",
      detail: String(e?.message || e).slice(0, 200),
    };
  }
}

function toHex(buffer: ArrayBuffer): string {
  return Array.from(new Uint8Array(buffer)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let out = 0;
  for (let i = 0; i < a.length; i++) out |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return out === 0;
}

export async function verifyCrystalPayWebhook(req: Request, env: any): Promise<{ ok: boolean; body?: any; error?: string; raw?: string }> {
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json", raw }; }

  const { salt } = getCreds(env);
  if (!salt) return { ok: false, error: "crystalpay_not_configured", body, raw };

  // CrystalPay V3 callback signature: sha1(id:salt)
  const sig = String(body?.signature || req.headers.get("x-signature") || req.headers.get("signature") || "").trim().toLowerCase();
  const id = String(body?.id || "").trim();
  if (!id) return { ok: false, error: "missing_id", body, raw };
  if (!sig) return { ok: false, error: "missing_signature", body, raw };

  try {
    const expectedBuf = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(`${id}:${salt}`));
    const expected = toHex(expectedBuf).toLowerCase();
    if (!timingSafeEqual(sig, expected)) return { ok: false, error: "invalid_signature", body, raw };
  } catch {
    return { ok: false, error: "signature_check_failed", body, raw };
  }

  return { ok: true, body, raw };
}

export function crystalPayPaid(body: any): boolean {
  const state = String(body?.state || "").toLowerCase().trim();
  return state === "payed";
}

export function crystalPayAmountRub(body: any): number {
  // For purchase/topup in RUB prefer rub_amount, then amount when currency is RUB.
  const rub = Number(body?.rub_amount);
  if (Number.isFinite(rub) && rub > 0) return rub;
  const currency = String(body?.currency || body?.amount_currency || "RUB").toUpperCase().trim();
  const amount = Number(body?.amount);
  if (currency === "RUB" && Number.isFinite(amount) && amount > 0) return amount;
  return 0;
}
