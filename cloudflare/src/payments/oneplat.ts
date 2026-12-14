import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

export async function createOneplatPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const shopId = String(input.env?.ONEPLAT_SHOP_ID || "").trim();
  const secret = String(input.env?.ONEPLAT_SECRET_KEY || "").trim();
  if (!shopId || !secret) return { ok: false, provider: "oneplat", error: "oneplat_not_configured" };

  const method = input.method === "sbp" ? "sbp" : "card";
  const payload = {
    merchant_order_id: input.orderId,
    user_id: Number(input.userId) || 0,
    amount: Math.round(Number(input.amountRub)),
    email: `${input.userId}@telegram.org`,
    method,
    comment: input.description,
    metadata: { userId: input.userId, plan: input.plan.id, method },
  };

  try {
    const pgResp = await fetch("https://1plat.cash/api/merchant/order/create/by-api", {
      method: "POST",
      headers: { "x-shop": shopId, "x-secret": secret, "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const pgData: any = await pgResp.json().catch(() => ({}));
    const txId = String(pgData?.guid || pgData?.payment?.guid || "");
    const redirect = String(pgData?.url || pgData?.payment?.url || (txId ? `https://pay.1plat.cash/pay/${txId}` : ""));
    if (!pgResp.ok || !txId || !redirect) {
      return { ok: false, provider: method === "sbp" ? "oneplat_sbp" : "oneplat_card", error: "oneplat_create_failed", detail: String(pgData?.error || pgData?.message || pgResp.status) };
    }
    return {
      ok: true,
      provider: method === "sbp" ? "oneplat_sbp" : "oneplat_card",
      paymentUrl: redirect,
      transactionId: txId,
      raw: pgData,
    };
  } catch (e: any) {
    return { ok: false, provider: "oneplat", error: "oneplat_create_failed", detail: String(e?.message || e) };
  }
}
