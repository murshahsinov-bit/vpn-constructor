import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";

async function hmacHex(secret: string, raw: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(raw));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
}
async function sha256Bytes(text: string): Promise<ArrayBuffer> {
  return await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
}
async function hmacHexWithKeyBytes(keyBytes: ArrayBuffer, raw: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", keyBytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(raw));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
}
async function sha1Hex(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

function makeFakeD1() {
  const processed = new Set<string>();
  const payments: any[] = [];
  const state: any = { processed, payments, paymentLogInserts: 0 };
  return {
    state,
    prepare(sql: string) {
      const stmt: any = { _sql: sql, _binds: [] as any[] };
      stmt.bind = (...args: any[]) => { stmt._binds = args; return stmt; };
      stmt.first = async () => {
        if (sql.includes("FROM payments") && sql.includes("payload_json")) {
          const [tx] = stmt._binds;
          return payments.find((p) => p.tx_id === tx) || null;
        }
        if (sql.includes("SELECT status FROM payments WHERE order_id=?")) {
          const [order] = stmt._binds;
          const p = payments.find((x) => x.order_id === order);
          return p ? { status: p.status } : null;
        }
        return null;
      };
      stmt.all = async () => ({ results: [] });
      stmt.run = async () => {
        if (sql.includes("INSERT OR IGNORE INTO processed_payments")) {
          const [eventId, provider] = stmt._binds;
          const key = `${provider}|${eventId}`;
          if (processed.has(key)) return { meta: { changes: 0 } };
          processed.add(key);
          return { meta: { changes: 1 } };
        }
        if (sql.includes("INSERT INTO payments") && sql.includes("ON CONFLICT(tx_id)")) {
          const [tx_id, status, amount_rub, user_id, plan, payload_json] = stmt._binds;
          const ex = payments.find((p) => p.tx_id === tx_id);
          if (ex) Object.assign(ex, { status, amount_rub, user_id: user_id || ex.user_id, plan: plan || ex.plan, payload_json });
          else payments.push({ tx_id, provider: "snapex", status, amount_rub, user_id, plan, payload_json });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE payments SET payload_json")) {
          const [payload_json, _now, tx] = stmt._binds;
          const p = payments.find((x) => x.tx_id === tx);
          if (p) p.payload_json = payload_json;
          return { meta: { changes: 1 } };
        }
        if (sql.includes("INSERT OR IGNORE INTO payments_log")) {
          state.paymentLogInserts += 1;
          return { meta: { changes: 1 } };
        }
        return { meta: { changes: 1 } };
      };
      return stmt;
    },
  };
}

async function main() {
  const here = import.meta.dirname || process.cwd();
  let root = resolve(here, "..");
  if (!existsSync(resolve(root, "cloudflare/worker.ts"))) root = resolve(here, "../..");
  if (!existsSync(resolve(root, "cloudflare/worker.ts"))) root = process.cwd();
  const workerSrc = readFileSync(resolve(root, "cloudflare/worker.ts"), "utf8");
  for (const needle of [
    "/api/pay/create",
    "/api/webhook/snapex",
    "/api/webhook/xrocket",
    "/api/webhook/crystalpay",
    "/api/webhook/cryptopay",
    "/api/webhook/stars",
    "handlePayCreate",
    "handleSnapexWebhook",
    "handleXrocketWebhook",
    "handleCrystalPayWebhook",
    'provider_brand: "TASKO VPN"',
    "tasko_pay_unavailable",
    "CryptoPay",
    "sub_provider",
    "xRocket Pay",
    "SnapEX Pay (Рекомендуем)",
    "CRYSTALPAY_SALT",
    "crystalPayAmountRub",
  ]) {
    assert(workerSrc.includes(needle), `worker.ts missing ${needle}`);
  }
  for (const banned of ["oneplat", "rollypay", "handleOneplatWebhook", "handleRollyPayWebhook"]) {
    assert(!workerSrc.toLowerCase().includes(banned.toLowerCase()), `worker.ts still contains ${banned}`);
  }
  // User-facing CryptoBot label renamed to CryptoPay (internal cryptobot identifiers/routes remain for compat)
  assert(!workerSrc.includes("Оплатить CryptoBot"), "worker.ts still contains user-facing CryptoBot label");
  assert(!workerSrc.includes("callback_data: \"pay_crypto\"") || workerSrc.includes("CryptoPay"), "crypto button should be CryptoPay");
  // no raw crystalpay_not_configured leak to users
  assert(!workerSrc.includes("TASKO VPN: ${reason}"), "worker.ts leaks raw provider reason to user");

  const router: any = await import("../cloudflare/src/payments/router.ts");
  const cryptoMod: any = await import("../cloudflare/src/payments/crypto.ts");
  const snapexMod: any = await import("../cloudflare/src/payments/snapex.ts");
  const crystalMod: any = await import("../cloudflare/src/payments/crystalpay.ts");

  assert.equal(router.parseMethod("sbp"), "sbp");
  assert.equal(router.parseMethod("card"), "card");
  assert.equal(router.parseMethod("crypto"), "crypto");
  assert.equal(router.parseMethod("stars"), "stars");
  assert.equal(router.parseMethod("rub_card"), "card");
  assert.equal(router.parseMethod("yookassa"), "card");
  assert.equal(router.parseMethod("weird"), null);
  assert.match(router.buildOrderId("m1", "12345"), /^taskopay\|m1\|12345\|\d+\|/);

  const basePlan = { id: "m1", title: "1 месяц", days: 30, price_rub: 199, price_stars: 199, yoomoney_target: "t" };
  const noCfg = await router.createTaskoPayPayment({ env: {}, plan: basePlan, method: "sbp", userId: "1", orderId: "taskopay|m1|1|1|x", origin: "https://example.test" });
  assert.equal(noCfg.ok, false);
  assert.equal(noCfg.provider_brand, "TASKO VPN");
  assert.equal(noCfg.error, "tasko_pay_unavailable");
  assert.match(String(noCfg.detail || ""), /CryptoPay|Stars/);

  const noCrypto = await router.createTaskoPayPayment({ env: {}, plan: basePlan, method: "crypto", userId: "1", orderId: "taskopay|m1|1|1|x" });
  assert.equal(noCrypto.ok, false);
  assert.equal(noCrypto.provider_brand, "TASKO VPN");

  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url: any, _init?: any) => {
    const u = String(url);
    if (u.includes("api.telegram.org/botTEST/createInvoiceLink")) {
      return new Response(JSON.stringify({ ok: true, result: "https://t.me/$invoice_stars_test" }), { status: 200, headers: { "content-type": "application/json" } });
    }
    return origFetch(url, _init);
  };
  try {
    const stars = await router.createTaskoPayPayment({ env: { BOT_TOKEN: "TEST" }, plan: basePlan, method: "stars", userId: "42", orderId: "taskopay|m1|42|1|x" });
    assert.equal(stars.ok, true);
    assert.equal(stars.provider_brand, "TASKO VPN");
    assert.match(String(stars.payment_url || ""), /t\.me\/\$invoice/);
  } finally {
    globalThis.fetch = origFetch;
  }

  const raw = JSON.stringify({ update_type: "invoice_paid", payload: { invoice_id: 99 } });
  const token = "CRYPTOTOKEN";
  const goodSig = await hmacHexWithKeyBytes(await sha256Bytes(token), raw);
  const good = await cryptoMod.verifyCryptoPayWebhook(new Request("https://edge.test/api/webhook/cryptopay", { method: "POST", body: raw, headers: { "crypto-pay-api-signature": goodSig } }), { CRYPTOBOT_API_TOKEN: token });
  assert.equal(good.ok, true);
  const bad = await cryptoMod.verifyCryptoPayWebhook(new Request("https://edge.test/api/webhook/cryptopay", { method: "POST", body: raw, headers: { "crypto-pay-api-signature": "deadbeef" } }), { CRYPTOBOT_API_TOKEN: token });
  assert.equal(bad.ok, false);
  assert.equal(bad.error, "invalid_signature");

  const snapRaw = JSON.stringify({ id: "tx1", status: "paid", amount: 199 });
  const snapSecret = "snapsecret";
  const snapSig = await hmacHex(snapSecret, snapRaw);
  const snapOk = await snapexMod.verifySnapexWebhook(new Request("https://edge.test/api/webhook/snapex", { method: "POST", body: snapRaw, headers: { "webhook-signature": snapSig } }), { SNAPEX_WEBHOOK_SECRET: snapSecret });
  assert.equal(snapOk.ok, true);
  const snapBad = await snapexMod.verifySnapexWebhook(new Request("https://edge.test/api/webhook/snapex", { method: "POST", body: snapRaw, headers: { "webhook-signature": "bad" } }), { SNAPEX_WEBHOOK_SECRET: snapSecret });
  assert.equal(snapBad.ok, false);

  // CrystalPay V3 webhook: signature is sha1(id:salt)
  const crystalSalt = "crystal_salt_test";
  const crystalId = "inv_123";
  const crystalSig = await sha1Hex(`${crystalId}:${crystalSalt}`);
  const crystalRaw = JSON.stringify({ id: crystalId, signature: crystalSig, state: "payed", amount: "59", currency: "RUB", rub_amount: "59", extra: "taskopay|m1|42|1|x" });
  const crystalOk = await crystalMod.verifyCrystalPayWebhook(new Request("https://edge.test/api/webhook/crystalpay", { method: "POST", body: crystalRaw, headers: { "content-type": "application/json" } }), { CRYSTALPAY_LOGIN: "login", CRYSTALPAY_SECRET: "secret", CRYSTALPAY_SALT: crystalSalt });
  assert.equal(crystalOk.ok, true);
  const crystalBad = await crystalMod.verifyCrystalPayWebhook(new Request("https://edge.test/api/webhook/crystalpay", { method: "POST", body: crystalRaw, headers: { "content-type": "application/json" } }), { CRYSTALPAY_LOGIN: "login", CRYSTALPAY_SECRET: "secret", CRYSTALPAY_SALT: "wrong_salt" });
  assert.equal(crystalBad.ok, false);
  assert.equal(crystalBad.error, "invalid_signature");
  assert.equal(crystalMod.crystalPayPaid({ state: "payed" }), true);
  assert.equal(crystalMod.crystalPayPaid({ state: "notpayed" }), false);

  const mod: any = await import("../cloudflare/worker.ts");
  const worker = mod.default || mod;
  const env: any = { LICENSE_SECRET: "test-secret", BOT_TOKEN: "", DB: makeFakeD1(), PAGES_ORIGIN: "https://murshahsinov-bit.github.io/vpn-constructor/site" };
  const res = await worker.fetch(new Request("https://edge.test/api/pay/create", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ plan_id: "m1", method: "sbp", user_id: "123" }) }), env);
  assert.equal(res.status, 200);
  const body: any = await res.json();
  assert.equal(body.provider_brand, "TASKO VPN");
  assert.equal(body.ok, false);
  assert.match(String(body.detail || ""), /CryptoPay|Stars/);
  assert.doesNotMatch(String(body.detail || ""), /crystalpay_not_configured/i);
  assert.doesNotMatch(String(body.error || ""), /crystalpay_not_configured/i);

  const badMethodRes = await worker.fetch(new Request("https://edge.test/api/pay/create", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ plan_id: "m1", method: "paypal", user_id: "123" }) }), env);
  assert.equal(badMethodRes.status, 400);
  const badMethodBody: any = await badMethodRes.json();
  assert.equal(badMethodBody.provider_brand, "TASKO VPN");

  const db = makeFakeD1();
  const ins1 = await db.prepare("INSERT OR IGNORE INTO processed_payments(event_id,provider,user_id,amount,created_at) VALUES(?1,?2,?3,?4,?5)").bind("evt_1", "snapex", 123, 199, 1).run();
  const ins2 = await db.prepare("INSERT OR IGNORE INTO processed_payments(event_id,provider,user_id,amount,created_at) VALUES(?1,?2,?3,?4,?5)").bind("evt_1", "snapex", 123, 199, 1).run();
  assert.equal((ins1 as any).meta.changes, 1);
  assert.equal((ins2 as any).meta.changes, 0);

  // SnapEX crypto must be clean multicurrency RUB invoice (no asset_id/lock_method)
  {
    const calls: any[] = [];
    const orig = globalThis.fetch;
    globalThis.fetch = async (url: any, init?: any) => {
      calls.push({ url: String(url), init });
      return new Response(JSON.stringify({ id: "inv1", pay_url: "https://snap.example/pay" }), { status: 200, headers: { "content-type": "application/json" } });
    };
    try {
      const r = await snapexMod.createSnapexPayment({
        env: { SNAPEX_API_KEY: "k" },
        plan: basePlan,
        method: "crypto",
        userId: "1",
        orderId: "taskopay|m1|1|1|x",
        amountRub: 199,
        description: "TASKO VPN - 1 месяц",
        origin: "https://example.test",
      });
      assert.equal(r.ok, true);
      const body = JSON.parse(String(calls[0]?.init?.body || "{}"));
      assert.equal(body.price_amount, "199");
      assert.equal(body.price_currency, "RUB");
      assert.equal(body.external_id, "taskopay|m1|1|1|x");
      assert.equal("asset_id" in body, false);
      assert.equal("lock_method" in body, false);
      const hdrs = calls[0]?.init?.headers || {};
      assert.equal(hdrs.authorization, "Bearer k");
      assert.equal(hdrs["Idempotency-Key"], "taskopay|m1|1|1|x");
    } finally {
      globalThis.fetch = orig;
    }
  }

  // CryptoPay RUB invoice must use fiat RUB and must not include asset
  {
    const calls: any[] = [];
    const orig = globalThis.fetch;
    globalThis.fetch = async (url: any, init?: any) => {
      calls.push({ url: String(url), init });
      return new Response(JSON.stringify({ ok: true, result: { invoice_id: 1, bot_invoice_url: "https://t.me/pay_crypto_bot?start=inv" } }), { status: 200, headers: { "content-type": "application/json" } });
    };
    try {
      const r = await cryptoMod.createCryptoPayInvoice({
        env: { CRYPTOBOT_TOKEN: "t" },
        plan: basePlan,
        method: "crypto",
        userId: "1",
        orderId: "taskopay|m1|1|1|x",
        amountRub: 199,
        description: "TASKO VPN - 1 месяц",
        origin: "https://example.test",
      });
      assert.equal(r.ok, true);
      const body = JSON.parse(String(calls[0]?.init?.body || "{}"));
      assert.equal(body.currency_type, "fiat");
      assert.equal(body.fiat, "RUB");
      assert.equal(String(body.amount), "199");
      assert.equal("asset" in body, false);
    } finally {
      globalThis.fetch = orig;
    }
  }

  // CrystalPay V3 create invoice (API v3) + router fallback for card/sbp
  {
    const calls: any[] = [];
    const orig = globalThis.fetch;
    globalThis.fetch = async (url: any, init?: any) => {
      calls.push({ url: String(url), init });
      const u = String(url);
      if (u.includes("api.crystalpay.io/v3/invoice/create/")) {
        return new Response(JSON.stringify({ error: false, errors: [], id: "cp_inv_1", url: "https://pay.crystalpay.io/?i=cp_inv_1", amount: "59", currency: "RUB", type: "purchase" }), { status: 200, headers: { "content-type": "application/json" } });
      }
      if (u.includes("api.snapex.cc") || u.includes("snapex")) {
        return new Response(JSON.stringify({ error: "unavailable" }), { status: 503, headers: { "content-type": "application/json" } });
      }
      return new Response("{}", { status: 404 });
    };
    try {
      const r = await crystalMod.createCrystalPayPayment({
        env: { CRYSTALPAY_LOGIN: "tasko", CRYSTALPAY_SECRET: "secret", CRYSTALPAY_SALT: "salt" },
        plan: basePlan,
        method: "card",
        userId: "42",
        orderId: "taskopay|m1|42|1|x",
        amountRub: 59,
        description: "TASKO VPN - 1 месяц",
        origin: "https://example.test",
      });
      assert.equal(r.ok, true);
      assert.equal(r.provider, "crystalpay");
      assert.equal(r.transactionId, "cp_inv_1");
      assert.match(String(r.paymentUrl || ""), /pay\.crystalpay\.io/);
      const reqBody = JSON.parse(String(calls[0]?.init?.body || "{}"));
      assert.equal(calls[0].url, "https://api.crystalpay.io/v3/invoice/create/");
      assert.equal(reqBody.auth_login, "tasko");
      assert.equal(reqBody.auth_secret, "secret");
      assert.equal(reqBody.amount, 59);
      assert.equal(reqBody.type, "purchase");
      assert.equal(reqBody.lifetime, 30);
      assert.equal(reqBody.extra, "taskopay|m1|42|1|x");
      assert.match(String(reqBody.callback_url || ""), /\/api\/webhook\/crystalpay$/);

      // Router: SnapEX unavailable => CrystalPay reserve for card/sbp
      calls.length = 0;
      const routed = await router.createTaskoPayPayment({ env: { CRYSTALPAY_LOGIN: "tasko", CRYSTALPAY_SECRET: "secret", CRYSTALPAY_SALT: "salt" }, plan: basePlan, method: "card", userId: "42", orderId: "taskopay|m1|42|2|y", origin: "https://example.test" });
      assert.equal(routed.ok, true);
      assert.equal(routed.provider, "crystalpay");
      assert.equal(routed.provider_brand, "TASKO VPN");
    } finally {
      globalThis.fetch = orig;
    }
  }

  console.log("OK cf_worker_tasko_pay_check");
}

main().catch((e) => { console.error(e); process.exit(1); });
