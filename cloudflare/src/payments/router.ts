import type { PayCreateRequest, PayCreateResult, PlanDef, ProviderCreateResult } from "./types.ts";
import { createSnapexPayment } from "./snapex.ts";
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
      description: `TASKO VPN — ${input.plan.title}`,
      origin: input.origin,
    });
  } else if (method === "crypto") {
    // Crypto: SnapEX first, CryptoPay as fallback.
    const snap = await createSnapexPayment({
      env: input.env,
      plan: input.plan,
      method,
      userId: input.userId,
      orderId: input.orderId,
      amountRub: input.plan.price_rub,
      description: `TASKO VPN — ${input.plan.title}`,
      origin: input.origin,
    });
    if (snap.ok) {
      result = snap;
    } else {
      const cp = await createCryptoPayInvoice({
        env: input.env,
        plan: input.plan,
        method,
        userId: input.userId,
        orderId: input.orderId,
        amountRub: input.plan.price_rub,
        description: `TASKO VPN — ${input.plan.title}`,
        origin: input.origin,
      });
      result = cp.ok ? cp : snap;
    }
  } else {
    // card/sbp: SnapEX (single flow)
    result = await createSnapexPayment({
      env: input.env,
      plan: input.plan,
      method,
      userId: input.userId,
      orderId: input.orderId,
      amountRub: input.plan.price_rub,
      description: `TASKO VPN — ${input.plan.title}`,
      origin: input.origin,
    });
  }

  return {
    ok: !!result.ok,
    payment_url: result.paymentUrl,
    qr_data: result.qrData,
    provider_brand: "TASKO PAY",
    provider: result.provider,
    transaction_id: result.transactionId,
    error: result.ok ? undefined : result.error,
    detail: result.ok ? undefined : (result.detail || "Доступны CryptoPay или Stars"),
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
