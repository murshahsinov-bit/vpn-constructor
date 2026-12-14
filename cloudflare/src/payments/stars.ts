import type { ProviderCreateInput, ProviderCreateResult } from "./types.ts";

export async function createStarsInvoice(input: ProviderCreateInput): Promise<ProviderCreateResult> {
  const botToken = String(input.env?.BOT_TOKEN || "").trim();
  if (!botToken) return { ok: false, provider: "stars", error: "bot_token_not_configured" };

  const tgBody = {
    title: `TASKO VPN · ${input.plan.title}`,
    description: `Доступ на ${input.plan.days} дней.`,
    payload: input.orderId.slice(0, 128),
    currency: "XTR",
    provider_token: "",
    prices: [{ label: input.plan.title, amount: input.plan.price_stars }],
  };

  try {
    const tgResp = await fetch(`https://api.telegram.org/bot${botToken}/createInvoiceLink`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(tgBody),
    });
    const tgData: any = await tgResp.json().catch(() => ({}));
    if (!tgResp.ok || !tgData?.ok) {
      return { ok: false, provider: "stars", error: "telegram_invoice_failed", detail: String(tgData?.description || tgResp.status) };
    }
    return { ok: true, provider: "stars", paymentUrl: String(tgData.result), transactionId: input.orderId };
  } catch (e: any) {
    return { ok: false, provider: "stars", error: "telegram_invoice_failed", detail: String(e?.message || e) };
  }
}
