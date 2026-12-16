import type { PayCreateResult, PlanDef, ProviderCreateResult } from "./types.ts";
import { createSnapexPayment } from "./snapex.ts";
import { createCryptoPayInvoice } from "./crypto.ts";
import { createStarsInvoice } from "./stars.ts";
import { createXrocketInvoice } from "./xrocket.ts";
import { createCrystalPayPayment } from "./crystalpay.ts";

export type CryptoSubProvider = "snapex" | "cryptopay" | "xrocket";
export type CardSubProvider = "snapex" | "crystalpay";

export type CreatePaymentDeps = {
  env: any;
  plan: PlanDef;
  method: "sbp" | "card" | "crypto" | "stars";
  userId: string;
  orderId: string;
  origin?: string;
  subProvider?: CryptoSubProvider | CardSubProvider | null;
};

function makeOrderId(prefix: string, planId: string, userId: string): string {
  return `${prefix}|${planId}|${userId}|${Date.now()}|${Math.random().toString(36).slice(2, 8)}`;
}

export function buildOrderId(planId: string, userId: string): string {
  return makeOrderId("taskopay", planId, userId);
}

export function parseCryptoSubProvider(raw: unknown): CryptoSubProvider | null {
  const v = String(raw || "").trim().toLowerCase();
  if (v === "snapex" || v === "snapex_pay" || v === "snapex-pay") return "snapex";
  if (v === "cryptopay" || v === "crypto_pay" || v === "crypto-pay" || v === "cryptobot") return "cryptopay";
  if (v === "xrocket" || v === "xrocket_pay" || v === "xrocket-pay" || v === "x_rocket") return "xrocket";
  return null;
}

export function parseCardSubProvider(raw: unknown): CardSubProvider | null {
  const v = String(raw || "").trim().toLowerCase();
  if (v === "snapex" || v === "snapex_pay" || v === "snapex-pay") return "snapex";
  if (v === "crystalpay" || v === "crystal" || v === "crystal_pay") return "crystalpay";
  return null;
}

export function parseAnySubProvider(raw: unknown): CryptoSubProvider | CardSubProvider | null {
  return parseCryptoSubProvider(raw) || parseCardSubProvider(raw);
}

async function createCryptoByProvider(input: CreatePaymentDeps, provider: CryptoSubProvider): Promise<ProviderCreateResult> {
  const base = {
    env: input.env,
    plan: input.plan,
    method: "crypto" as const,
    userId: input.userId,
    orderId: input.orderId,
    amountRub: input.plan.price_rub,
    description: `TASKO VPN - ${input.plan.title}`,
    origin: input.origin,
  };

  if (provider === "snapex") return await createSnapexPayment(base);
  if (provider === "xrocket") return await createXrocketInvoice(base);
  return await createCryptoPayInvoice(base);
}

async function createCardByProvider(input: CreatePaymentDeps, provider: CardSubProvider): Promise<ProviderCreateResult> {
  const base = {
    env: input.env,
    plan: input.plan,
    method: input.method as "card" | "sbp",
    userId: input.userId,
    orderId: input.orderId,
    amountRub: input.plan.price_rub,
    description: `TASKO VPN - ${input.plan.title}`,
    origin: input.origin,
  };
  if (provider === "crystalpay") return await createCrystalPayPayment(base);
  return await createSnapexPayment(base);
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
      description: `TASKO VPN - ${input.plan.title}`,
      origin: input.origin,
    });
  } else if (method === "crypto") {
    const sub = parseCryptoSubProvider(input.subProvider);
    if (sub) {
      result = await createCryptoByProvider(input, sub);
    } else {
      // Default crypto behavior (backward compat): SnapEX first, CryptoPay fallback.
      const snap = await createCryptoByProvider(input, "snapex");
      if (snap.ok) {
        result = snap;
      } else {
        const cp = await createCryptoByProvider(input, "cryptopay");
        result = cp.ok ? cp : snap;
      }
    }
  } else {
    // card/sbp: SnapEX primary, CrystalPay second (automatic reserve) unless explicit provider chosen.
    const sub = parseCardSubProvider(input.subProvider);
    if (sub) {
      result = await createCardByProvider(input, sub);
    } else {
      const snap = await createCardByProvider(input, "snapex");
      if (snap.ok) {
        result = snap;
      } else {
        const crystal = await createCardByProvider(input, "crystalpay");
        if (crystal.ok) {
          result = crystal;
        } else {
          const friendly = "СБП/карта временно недоступны. Попробуйте оплату криптой (CryptoPay) или Stars.";
          result = { ...snap, error: snap.error || crystal.error, detail: friendly };
        }
      }
    }
  }

  return {
    ok: !!result.ok,
    payment_url: result.paymentUrl,
    qr_data: result.qrData,
    provider_brand: "TASKO PAY",
    provider: result.provider,
    transaction_id: result.transactionId,
    error: result.ok ? undefined : result.error,
    detail: result.ok ? undefined : (result.detail || "Оплата временно недоступна. Попробуйте другой способ."),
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
