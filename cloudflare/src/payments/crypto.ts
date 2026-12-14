import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

function getCryptoBotToken(env: any): string {
  return String(env?.CRYPTOBOT_API_TOKEN || env?.CRYPTOBOT_TOKEN || env?.CRYPTO_PAY_API_TOKEN || "").trim();
}

async function cryptoPayApi(env: any, method: string, body: Record<string, unknown>): Promise<any> {
  const token = getCryptoBotToken(env);
  if (!token) throw new Error("cryptobot_not_configured");
  const resp = await fetch(`https://pay.crypt.bot/api/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json", "Crypto-Pay-API-Token": token },
    body: JSON.stringify(body),
  });
  const data: any = await resp.json().catch(() => ({}));
  if (!resp.ok || !data?.ok) throw new Error(String(data?.error?.name || data?.error || resp.status || "cryptobot_error"));
  return data.result;
}

export async function createCryptoPayInvoice(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const token = getCryptoBotToken(input.env);
  if (!token) return { ok: false, provider: "cryptobot", error: "cryptobot_not_configured" };
  try {
    const invoice = await cryptoPayApi(input.env, "createInvoice", {
      currency_type: "crypto",
      asset: "USDT",
      amount: String(Math.max(1, Math.ceil(input.amountRub / 90))), // rough fallback; CryptoBot will accept explicit amount in asset terms
      description: input.description.slice(0, 1024),
      payload: input.orderId.slice(0, 128),
      expires_in: 3600,
    });
    // Prefer fiat RUB invoice when possible
    let inv = invoice;
    try {
      inv = await cryptoPayApi(input.env, "createInvoice", {
        currency_type: "fiat",
        fiat: "RUB",
        amount: String(input.amountRub),
        accepted_assets: "USDT,TON,BTC,ETH",
        description: input.description.slice(0, 1024),
        payload: input.orderId.slice(0, 128),
        expires_in: 3600,
      });
    } catch {
      // keep crypto fallback
    }
    const url = String(inv?.bot_invoice_url || inv?.mini_app_invoice_url || inv?.web_app_invoice_url || "");
    if (!url) return { ok: false, provider: "cryptobot", error: "cryptobot_create_failed" };
    return { ok: true, provider: "cryptobot", paymentUrl: url, transactionId: String(inv?.invoice_id || "") , raw: inv };
  } catch (e: any) {
    return { ok: false, provider: "cryptobot", error: "cryptobot_create_failed", detail: String(e?.message || e) };
  }
}

export async function verifyCryptoPayWebhook(req: Request, env: any): Promise<{ ok: boolean; body?: any; error?: string }> {
  const token = getCryptoBotToken(env);
  if (!token) return { ok: false, error: "cryptobot_not_configured" };
  const signature = String(req.headers.get("crypto-pay-api-signature") || "").trim();
  const raw = await req.text();
  let body: any = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch { return { ok: false, error: "invalid_json" }; }

  // CryptoBot signature: HMAC-SHA256 of SHA256(token) as key over raw body
  try {
    const enc = new TextEncoder();
    const tokenHash = await crypto.subtle.digest("SHA-256", enc.encode(token));
    const key = await crypto.subtle.importKey("raw", tokenHash, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const sigBuf = await crypto.subtle.sign("HMAC", key, enc.encode(raw));
    const expected = Array.from(new Uint8Array(sigBuf)).map((b) => b.toString(16).padStart(2, "0")).join("");
    if (!signature || expected !== signature) return { ok: false, error: "invalid_signature" };
  } catch {
    return { ok: false, error: "signature_check_failed" };
  }
  return { ok: true, body };
}
