import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

export async function createOneplatPayment(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const shopId = String(input.env?.ONEPLAT_SHOP_ID || "").trim();
  const secret = String(input.env?.ONEPLAT_SECRET_KEY || "").trim();
  if (!shopId || !secret) {
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_not_configured", detail: "ONEPLAT_SHOP_ID/ONEPLAT_SECRET_KEY не заданы" };
  }

  const method = input.method === "sbp" ? "sbp" : "card";
  const amountRub = Math.round(Number(input.amountRub));
  const payload = {
    merchant_order_id: input.orderId,
    user_id: Number(input.userId) || 0,
    amount: amountRub,
    email: `${input.userId}@telegram.org`,
    method,
    comment: input.description,
    metadata: { userId: input.userId, plan: input.plan.id, method },
  };

  let pgResp: Response;
  let pgData: any = {};
  try {
    pgResp = await fetch("https://1plat.cash/api/merchant/order/create/by-api", {
      method: "POST",
      headers: { "x-shop": shopId, "x-secret": secret, "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    pgData = await pgResp.json().catch(() => ({}));
  } catch (e: any) {
    // Не логируем и не возвращаем ключи/заголовки.
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail: `Ошибка соединения с платёжным шлюзом: ${String(e?.message || e).slice(0, 140)}` };
  }

  const txId = String(pgData?.guid || pgData?.payment?.guid || pgData?.id || "").trim();
  const redirect = String(pgData?.url || pgData?.payment?.url || pgData?.link || (txId ? `https://pay.1plat.cash/pay/${txId}` : "")).trim();
  if (!pgResp.ok || !txId || !redirect) {
    const providerMsg = String(pgData?.error || pgData?.message || pgData?.detail || pgData?.reason || "").trim();
    const detail = providerMsg
      ? `Платёжный шлюз отклонил запрос: ${providerMsg.slice(0, 180)} (HTTP ${pgResp.status})`
      : `Платёжный шлюз не вернул ссылку на оплату (HTTP ${pgResp.status})`;
    return { ok: false, provider: "tasko_pay", error: "tasko_pay_create_failed", detail, raw: { status: pgResp.status, hasGuid: !!txId, hasUrl: !!redirect } };
  }
  return {
    ok: true,
    provider: "tasko_pay",
    paymentUrl: redirect,
    qrData: redirect,
    transactionId: txId,
    raw: pgData,
  };
}
