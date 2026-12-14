import type { PayCreateRequest, PayCreateResult, PlanDef, ProviderCreateResult } from "./types.ts";
import { createSnapexPayment } from "./snapex.ts";
import { createCrystalPayPayment } from "./crystalpay.ts";
import { createCryptoPayInvoice } from "./crypto.ts";
import { createStarsInvoice } from "./stars.ts";

export type CreatePaymentDeps = {
  env: any;
  plan: PlanDef;
  method: "sbp" | "card" | "crypto" | "stars";
  userId: string;
  orderId: string;
  origin?: string;
};

function makeOrderId(prefix: string, planId: string, userId: string): string {
  return `${prefix}|${planId}|${userId}|${Date.now()}|${Math.random().toString(36).slice(2, 8)}`;
}

export function buildOrderId(planId: string, userId: string): string {
  return makeOrderId("taskopay", planId, userId);
}

async function tryProviders(
  input: CreatePaymentDeps,
  providers: Array<(input: any) => Promise<ProviderCreateResult>>,
): Promise<ProviderCreateResult> {
  let last: ProviderCreateResult | null = null;
  let firstRealError: ProviderCreateResult | null = null;
  for (const fn of providers) {
    const r = await fn({
      env: input.env,
      plan: input.plan,
      method: input.method,
      userId: input.userId,
      orderId: input.orderId,
      amountRub: input.plan.price_rub,
      description: `TASKO VPN · ${input.plan.title}`,
      origin: input.origin,
    });
    if (r.ok) return r;
    last = r;
    const isNotConfigured = /not_configured/i.test(String(r.error || "")) || /not_configured/i.test(String(r.detail || ""));
    if (!isNotConfigured && !firstRealError) firstRealError = r;
    // if not configured, try next; if failed, also try next as reserve
  }
  // Prefer a real provider error over a generic "not_configured" from reserve provider.
  if (firstRealError) return firstRealError;
  if (last && /not_configured/i.test(String(last.error || ""))) {
    return {
      ok: false,
      provider: last.provider || "tasko_pay",
      error: "tasko_pay_unavailable",
      detail: "СБП/карта временно недоступны. Используйте оплату криптой (CryptoPay) или Stars.",
    };
  }
  return last || { ok: false, provider: "none", error: "no_provider_available" };
}

export async function createTaskoPayPayment(input: CreatePaymentDeps): Promise<PayCreateResult> {
  const method = input.method;
  let result: ProviderCreateResult;

  if (method === "stars") {
    result = await createStarsInvoice({
      env: input.env,
      plan: input.plan,
      method,
      userId: input.userId,
      orderId: input.orderId,
      amountRub: input.plan.price_rub,
      description: `TASKO VPN · ${input.plan.title}`,
      origin: input.origin,
    });
  } else if (method === "crypto") {
    result = await createCryptoPayInvoice({
      env: input.env,
      plan: input.plan,
      method,
      userId: input.userId,
      orderId: input.orderId,
      amountRub: input.plan.price_rub,
      description: `TASKO VPN · ${input.plan.title}`,
      origin: input.origin,
    });
  } else {
    // sbp/card: SnapEX (primary) -> CrystalPay (reserve fallback) under TASKO PAY brand
    result = await tryProviders(input, [createSnapexPayment, createCrystalPayPayment]);
  }

  return {
    ok: !!result.ok,
    payment_url: result.paymentUrl,
    qr_data: result.qrData,
    provider_brand: "TASKO PAY",
    provider: result.provider,
    transaction_id: result.transactionId,
    error: result.ok ? undefined : result.error,
    detail: result.ok ? undefined : result.detail,
  };
}

export function parseMethod(raw: unknown): "sbp" | "card" | "crypto" | "stars" | null {
  const m = String(raw || "").trim().toLowerCase();
  if (m === "sbp" || m === "card" || m === "crypto" || m === "stars") return m;
  // compatibility aliases
  if (m === "rub" || m === "rub_card" || m === "card_rub") return "card";
  if (m === "yookassa") return "card";
  return null;
}
