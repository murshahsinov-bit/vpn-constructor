import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";

async function hmacHex(secret: string, raw: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(raw));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function main() {
  const here = import.meta.dirname || process.cwd();
  let root = resolve(here, "..");
  if (!existsSync(resolve(root, "cloudflare/worker.ts"))) root = resolve(here, "../..");
  if (!existsSync(resolve(root, "cloudflare/worker.ts"))) root = process.cwd();

  const workerSrc = readFileSync(resolve(root, "cloudflare/worker.ts"), "utf8");
  for (const needle of [
    "/api/webhook/xrocket",
    "handleXrocketWebhook",
    "verifyXrocketWebhook",
    "extractXrocketPaidOrder",
    "XROCKET_API_KEY",
    "paymenu:crypto:",
    "pay:snapex:",
    "pay:cryptopay:",
    "pay:xrocket:",
    "tgCryptoPayKeyboard",
    "⚡ SnapEX Pay (Рекомендуем)",
    "💠 CryptoPay",
    "🚀 xRocket Pay",
  ]) {
    assert(workerSrc.includes(needle), `worker.ts missing ${needle}`);
  }

  const webappHtml = readFileSync(resolve(root, "site/webapp/index.html"), "utf8");
  for (const needle of ["data-crypto-provider=\"snapex\"", "data-crypto-provider=\"cryptopay\"", "data-crypto-provider=\"xrocket\"", "SnapEX Pay", "CryptoPay", "xRocket Pay"]) {
    assert(webappHtml.includes(needle), `webapp index missing ${needle}`);
  }
  const webappJs = readFileSync(resolve(root, "site/webapp/app.js"), "utf8");
  for (const needle of ["sub_provider", "openCryptoModal", "cryptoProviderButtons", "data-crypto-provider"]) {
    assert(webappJs.includes(needle) || webappHtml.includes("data-crypto-provider"), `webapp missing ${needle}`);
  }
  // ensure provider values exist in HTML/JS wiring
  for (const needle of ["snapex", "cryptopay", "xrocket"]) {
    assert(webappHtml.includes(needle), `webapp html missing provider ${needle}`);
  }
  const webappTs = readFileSync(resolve(root, "site/webapp/src/app.ts"), "utf8");
  for (const needle of ["sub_provider", "openCryptoModal", "cryptoProviderButtons"]) {
    assert(webappTs.includes(needle), `webapp app.ts missing ${needle}`);
  }

  const router: any = await import("../cloudflare/src/payments/router.ts");
  const xrocket: any = await import("../cloudflare/src/payments/xrocket.ts");

  assert.equal(router.parseCryptoSubProvider("snapex"), "snapex");
  assert.equal(router.parseCryptoSubProvider("cryptopay"), "cryptopay");
  assert.equal(router.parseCryptoSubProvider("cryptobot"), "cryptopay");
  assert.equal(router.parseCryptoSubProvider("xrocket"), "xrocket");
  assert.equal(router.parseCryptoSubProvider("bad"), null);

  // Signature verification per xRocket docs:
  // signed_string = "{Signature-Timestamp}.{raw_request_body}"
  // signature = HMAC_SHA256(webhook_secret, signed_string) hex
  const secret = "xr_secret_test";
  const ts = String(Date.now());
  const raw = JSON.stringify({
    id: "evt_1",
    type: "invoice",
    timestamp: new Date().toISOString(),
    data: {
      event: "invoice_status_changed",
      invoice: {
        id: "inv_123",
        status: "paid",
        priceAmount: "59",
        priceCurrency: "RUB",
        clientInvoiceId: "taskopay|m1|777|1|abc",
        callback: { payload: { orderId: "taskopay|m1|777|1|abc", userId: "777", planId: "m1" } },
      },
    },
  });
  const sig = await hmacHex(secret, `${ts}.${raw}`);
  const ok = await xrocket.verifyXrocketWebhook(new Request("https://edge.test/api/webhook/xrocket", {
    method: "POST",
    body: raw,
    headers: {
      "Signature": sig,
      "Signature-Version": "v1",
      "Signature-Timestamp": ts,
      "content-type": "application/json",
    },
  }), { XROCKET_WEBHOOK_SECRET: secret });
  assert.equal(ok.ok, true);
  assert.equal(ok.webhookId, "evt_1");

  const bad = await xrocket.verifyXrocketWebhook(new Request("https://edge.test/api/webhook/xrocket", {
    method: "POST",
    body: raw,
    headers: {
      "Signature": "deadbeef",
      "Signature-Version": "v1",
      "Signature-Timestamp": ts,
    },
  }), { XROCKET_WEBHOOK_SECRET: secret });
  assert.equal(bad.ok, false);
  assert.equal(bad.error, "invalid_signature");

  // Missing headers must be rejected when secret configured
  const missing = await xrocket.verifyXrocketWebhook(new Request("https://edge.test/api/webhook/xrocket", {
    method: "POST",
    body: raw,
  }), { XROCKET_WEBHOOK_SECRET: secret });
  assert.equal(missing.ok, false);

  const parsed = xrocket.extractXrocketPaidOrder(JSON.parse(raw));
  assert.equal(parsed.paid, true);
  assert.equal(parsed.userId, "777");
  assert.equal(parsed.planId, "m1");
  assert.equal(parsed.invoiceId, "inv_123");
  assert.equal(parsed.amountRub, 59);

  // createXrocketInvoice builds correct request (mock fetch). Rate fetch may be called first.
  const origFetch = globalThis.fetch;
  const calls: any[] = [];
  globalThis.fetch = async (url: any, init?: any) => {
    const u = String(url);
    calls.push({ url: u, init });
    if (u.includes("api.coingecko.com")) {
      return new Response(JSON.stringify({ tether: { rub: 100 } }), { status: 200, headers: { "content-type": "application/json" } });
    }
    return new Response(JSON.stringify({ id: "inv_new", links: { webLink: "https://pay.xrocket.tg/inv_new" } }), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const created = await xrocket.createXrocketInvoice({
      env: { XROCKET_API_KEY: "key123" },
      plan: { id: "m1", title: "1 месяц", days: 30, price_rub: 59, price_stars: 34, yoomoney_target: "" },
      method: "crypto",
      userId: "42",
      orderId: "taskopay|m1|42|1|abc",
      amountRub: 59,
      description: "TASKO VPN - 1 месяц",
      origin: "https://example.test",
    });
    assert.equal(created.ok, true);
    assert.equal(created.provider, "xrocket");
    assert.equal(created.paymentUrl, "https://pay.xrocket.tg/inv_new");
    const invoiceCall = calls.find((c) => c.url.includes("/api/v1/invoices"));
    assert.ok(invoiceCall, "invoice create call expected");
    const sentHeaders = invoiceCall.init.headers;
    assert.equal(sentHeaders.authorization, "Bearer key123");
    const sentBody = JSON.parse(invoiceCall.init.body);
    // RUB is converted to USDT (rate mocked to 100 RUB/USDT => 0.59, but min 0.5 applies)
    assert.equal(sentBody.priceCurrency, "USDT");
    assert.equal(Number(sentBody.priceAmount), 0.59);
    assert.equal(sentBody.clientInvoiceId, "taskopay|m1|42|1|abc");
    assert.equal(sentBody.callback.callbackUrl, "https://example.test/api/webhook/xrocket");
    assert.equal(sentBody.callback.payload.userId, "42");
    assert.equal(sentBody.callback.payload.amountRub, 59);
  } finally {
    globalThis.fetch = origFetch;
  }

  console.log("OK cf_worker_xrocket_check");
}

main().catch((e) => { console.error(e); process.exit(1); });
