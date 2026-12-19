import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { resolve } from "node:path";

type Row = Record<string, any>;

function makeFakeD1() {
  const processed = new Set<string>();
  const payments: Row[] = [];
  const licenses: Row[] = [];
  const logs: Row[] = [];
  const state = { processed, payments, licenses, logs, paymentLogInserts: 0, licenseInserts: 0, notifyCalls: [] as any[] };
  return {
    state,
    prepare(sql: string) {
      const stmt: any = { _sql: sql, _binds: [] as any[] };
      stmt.bind = (...args: any[]) => { stmt._binds = args; return stmt; };
      stmt.first = async () => {
        const b = stmt._binds;
        if (sql.includes("FROM payments") && sql.includes("payload_json")) {
          const tx = b[0];
          return payments.find((p) => p.tx_id === tx) || null;
        }
        if (sql.includes("SELECT status FROM payments WHERE order_id=?")) {
          const p = payments.find((x) => x.order_id === b[0]);
          return p ? { status: p.status } : null;
        }
        if (sql.includes("FROM bot_licenses") && sql.includes("ORDER BY expires_at DESC")) {
          const userId = String(b[0] || "");
          const rows = licenses.filter((l) => String(l.user_id) === userId).sort((a,b)=>Number(b.expires_at)-Number(a.expires_at));
          return rows[0] || null;
        }
        return null;
      };
      stmt.all = async () => ({ results: [] });
      stmt.run = async () => {
        const b = stmt._binds;
        if (sql.includes("INSERT OR IGNORE INTO processed_payments")) {
          const [eventId, userId, amount] = b;
          const provider = sql.match(/'([^']+)',\?2/)?.[1] || "unknown";
          const key = `${provider}|${String(eventId)}`;
          if (processed.has(key)) return { meta: { changes: 0 } };
          processed.add(key);
          logs.push({ kind: "processed", provider, eventId: String(eventId), userId: Number(userId||0), amount: Number(amount||0) });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("INSERT INTO payments") && sql.includes("ON CONFLICT(tx_id)")) {
          if (sql.includes("'snapex'") || sql.includes("'xrocket'") || sql.includes("'cryptobot'") || sql.includes("'crystalpay'")) {
            const provider = sql.includes("'snapex'") ? "snapex" : sql.includes("'xrocket'") ? "xrocket" : sql.includes("'crystalpay'") ? "crystalpay" : "cryptobot";
            let amount: any;
            let currency = "RUB";
            let user_id: any;
            let plan: any;
            let payload: any;
            let ts: any;
            const tx_id = b[0];
            const status = b[1];
            if (provider === "cryptobot" && sql.includes("'cryptobot','paid'")) {
              amount = b[2]; currency = String(b[3] || "RUB"); user_id = b[4]; plan = b[5]; payload = b[6]; ts = b[7];
            } else if (provider === "cryptobot" && sql.includes("'cryptobot',?2")) {
              amount = b[2]; currency = String(b[3] || "RUB"); user_id = b[4]; plan = b[5]; payload = b[6]; ts = b[7];
            } else {
              // snapex/xrocket: (?1,'snapex',?2,?3,'RUB',?4,?5,?6,?7,?7)
              amount = b[2]; currency = "RUB"; user_id = b[3]; plan = b[4]; payload = b[5]; ts = b[6];
            }
            const ex = payments.find((p) => p.tx_id === tx_id);
            if (ex) Object.assign(ex, { status, amount_rub: amount, currency, user_id: String(user_id || ex.user_id || ""), plan: String(plan || ex.plan || ""), payload_json: payload, updated_at: ts });
            else payments.push({ tx_id, provider, status, amount_rub: amount, currency, user_id: String(user_id || ""), plan: String(plan || ""), payload_json: payload, created_at: ts, updated_at: ts });
            return { meta: { changes: 1 } };
          }
        }
        if (sql.startsWith("UPDATE payments SET payload_json")) {
          const [payload_json, _now, tx] = b;
          const p = payments.find((x) => x.tx_id === tx);
          if (p) p.payload_json = payload_json;
          return { meta: { changes: 1 } };
        }
        if (sql.includes("INSERT OR IGNORE INTO payments_log") || sql.includes("INSERT INTO payments_log")) {
          state.paymentLogInserts += 1;
          logs.push({ kind: "payments_log", binds: b });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("INSERT INTO bot_licenses") || sql.includes("INSERT OR REPLACE INTO bot_licenses") || sql.includes("INSERT INTO licenses")) {
          state.licenseInserts += 1;
          const token = String(b.find((v: any) => typeof v === "string" && v.startsWith("SVS1.")) || "");
          const userId = String(b.find((v: any) => typeof v === "string" && /^\d{6,}$/.test(v)) || b[1] || "");
          const expiresAt = Number(b.find((v: any) => typeof v === "number" && v > 1700000000) || 0);
          licenses.push({ _sql: sql.slice(0, 120), _binds: b, user_id: userId, token, expires_at: expiresAt });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE bot_licenses") || sql.includes("INSERT INTO bot_users") || sql.includes("INSERT OR IGNORE INTO bot_users") || sql.includes("UPDATE bot_users") || sql.includes("INSERT OR IGNORE INTO referrals") || sql.includes("INSERT INTO referrals")) {
          return { meta: { changes: 1 } };
        }
        return { meta: { changes: 1 } };
      };
      return stmt;
    },
  };
}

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

async function main() {
  const here = import.meta.dirname || process.cwd();
  let root = resolve(here, "..");
  if (!existsSync(resolve(root, "cloudflare/worker.ts"))) root = resolve(here, "../..");
  if (!existsSync(resolve(root, "cloudflare/worker.ts"))) root = process.cwd();

  const { pathToFileURL } = await import("node:url");
  const workerMod: any = await import(pathToFileURL(resolve(root, "cloudflare/worker.ts")).href);
  const worker = workerMod.default || workerMod;

  const adminId = String(process.env.ADMIN_TG_ID || process.env.ADMIN_TELEGRAM_ID || "999000111");
  const env: any = {
    LICENSE_SECRET: "test-license-secret",
    BOT_TOKEN: "TEST_BOT_TOKEN",
    ADMIN_TELEGRAM_ID: adminId,
    SNAPEX_WEBHOOK_SECRET: "snap_secret_test",
    XROCKET_WEBHOOK_SECRET: "xrocket_secret_test",
    CRYPTOBOT_API_TOKEN: "cryptobot_token_test",
    CRYSTALPAY_LOGIN: "tasko",
    CRYSTALPAY_SECRET: "crystal_secret_test",
    CRYSTALPAY_SALT: "crystal_salt_test",
    PAGES_ORIGIN: "https://murshahsinov-bit.github.io/vpn-constructor/site",
    PUBLIC_BASE_URL: "https://murshahsinov-bit.github.io/vpn-constructor/site",
    DB: makeFakeD1(),
  };

  const tgCalls: any[] = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url: any, init?: any) => {
    const u = String(url);
    if (u.includes("api.telegram.org/botTEST_BOT_TOKEN/sendMessage")) {
      let body: any = {};
      try { body = JSON.parse(String(init?.body || "{}")); } catch {}
      tgCalls.push({ url: u, body });
      return new Response(JSON.stringify({ ok: true, result: { message_id: 1 } }), { status: 200, headers: { "content-type": "application/json" } });
    }
    if (u.includes("pay.crypt.bot/api/getInvoices")) {
      const reqBody = JSON.parse(String(init?.body || "{}"));
      const ids = String(reqBody?.invoice_ids || "");
      return new Response(JSON.stringify({ ok: true, result: { items: [{ invoice_id: Number(ids) || ids, status: "paid", amount: "59", fiat: "RUB", asset: "RUB" }] } }), { status: 200, headers: { "content-type": "application/json" } });
    }
    if (u.startsWith("https://api.telegram.org/")) {
      return new Response(JSON.stringify({ ok: true, result: {} }), { status: 200, headers: { "content-type": "application/json" } });
    }
    return new Response("not-mocked", { status: 500 });
  };

  try {
    // SnapEX invalid signature
    {
      const raw = JSON.stringify({ type: "invoice.paid", data: { invoice_id: "snap_bad_1", status: "paid", external_id: `taskopay|m1|${adminId}|1|abc`, price_amount: 59, metadata: { user_id: adminId, plan_id: "m1" } } });
      const res = await worker.fetch(new Request("https://edge.test/api/webhook/snapex", { method: "POST", body: raw, headers: { "content-type": "application/json", "Webhook-Signature": "v1=deadbeef", "Webhook-Timestamp": String(Math.floor(Date.now() / 1000)), "Webhook-Id": "wh_bad_1" } }), env, { waitUntil() {} });
      assert.equal(res.status, 403, "snapex invalid signature must be rejected");
    }

    // SnapEX valid paid + idempotency + telegram notify
    {
      const txId = "snap_ok_1";
      const raw = JSON.stringify({ type: "invoice.paid", data: { invoice_id: txId, status: "paid", external_id: `taskopay|m1|${adminId}|100|abc`, price_amount: 59, metadata: { user_id: adminId, plan_id: "m1" } } });
      const ts = String(Math.floor(Date.now() / 1000));
      const sig = "v1=" + await hmacHex("snap_secret_test", `${ts}.${raw}`);
      const req = (id: string) => new Request("https://edge.test/api/webhook/snapex", { method: "POST", body: raw, headers: { "content-type": "application/json", "Webhook-Signature": sig, "Webhook-Timestamp": ts, "Webhook-Id": id } });
      const r1 = await worker.fetch(req("snap_evt_1"), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r1.status, 200, "snapex valid paid must return 200");
      const r2 = await worker.fetch(req("snap_evt_1"), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r2.status, 200, "snapex duplicate must return 200");
      assert.equal(env.DB.state.licenseInserts, 1, "snapex must issue license once");
      const snapMsgs = tgCalls.filter((m) => String(m.body?.chat_id) === String(adminId) && String(m.body?.text || "").includes("TASKO VPN"));
      assert.equal(snapMsgs.length, 1, "snapex must notify admin once");
      assert.match(String(snapMsgs[0].body.text), /https:\/\/\S+/);
    }

    // xRocket invalid signature
    {
      const raw = JSON.stringify({ id: "evt_x_bad", type: "invoice", data: { event: "invoice_status_changed", invoice: { id: "inv_x_bad", status: "paid", priceAmount: "59", priceCurrency: "RUB", clientInvoiceId: `taskopay|m1|${adminId}|1|x`, callback: { payload: { orderId: `taskopay|m1|${adminId}|1|x`, userId: adminId, planId: "m1", amountRub: 59 } } } } });
      const ts = String(Date.now());
      const res = await worker.fetch(new Request("https://edge.test/api/webhook/xrocket", { method: "POST", body: raw, headers: { "content-type": "application/json", "Signature": "bad", "Signature-Version": "v1", "Signature-Timestamp": ts } }), env, { waitUntil() {} });
      assert.equal(res.status, 403, "xrocket invalid signature must be rejected");
    }

    // xRocket valid paid + idempotency + telegram notify
    {
      const raw = JSON.stringify({ id: "evt_x_ok", type: "invoice", data: { event: "invoice_status_changed", invoice: { id: "inv_x_ok_1", status: "paid", priceAmount: "0.59", priceCurrency: "USDT", clientInvoiceId: `taskopay|m1|${adminId}|200|x`, callback: { payload: { orderId: `taskopay|m1|${adminId}|200|x`, userId: adminId, planId: "m1", amountRub: 59 } } } } });
      const ts = String(Date.now());
      const sig = await hmacHex("xrocket_secret_test", `${ts}.${raw}`);
      const mk = () => new Request("https://edge.test/api/webhook/xrocket", { method: "POST", body: raw, headers: { "content-type": "application/json", "Signature": sig, "Signature-Version": "v1", "Signature-Timestamp": ts } });
      const r1 = await worker.fetch(mk(), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r1.status, 200, "xrocket valid paid must return 200");
      const r2 = await worker.fetch(mk(), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r2.status, 200, "xrocket duplicate must return 200");
      assert.equal(env.DB.state.licenseInserts, 2, "xrocket must issue license once (total 2)");
      const xrMsgs = tgCalls.filter((m) => String(m.body?.chat_id) === String(adminId) && String(m.body?.text || "").includes("TASKO VPN"));
      assert.equal(xrMsgs.length, 2, "xrocket must notify once (total 2)");
    }

    // CryptoPay invalid signature
    {
      const raw = JSON.stringify({ update_type: "invoice_paid", payload: { invoice_id: 7001, amount: "59", fiat: "RUB", status: "paid", payload: JSON.stringify({ tgId: adminId, planId: "m1" }) } });
      const res = await worker.fetch(new Request("https://edge.test/api/webhook/cryptopay", { method: "POST", body: raw, headers: { "content-type": "application/json", "crypto-pay-api-signature": "bad" } }), env, { waitUntil() {} });
      assert.equal(res.status, 403, "cryptopay invalid signature must be rejected");
    }

    // CryptoPay valid paid + idempotency + telegram notify
    {
      const payload = JSON.stringify({ update_type: "invoice_paid", payload: { invoice_id: 7002, amount: "59", fiat: "RUB", status: "paid", payload: JSON.stringify({ tgId: adminId, planId: "m1", device: "telegram" }) } });
      const sig = await hmacHexWithKeyBytes(await sha256Bytes("cryptobot_token_test"), payload);
      const mk = () => new Request("https://edge.test/api/webhook/cryptopay", { method: "POST", body: payload, headers: { "content-type": "application/json", "crypto-pay-api-signature": sig } });
      const r1 = await worker.fetch(mk(), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r1.status, 200, "cryptopay valid paid must return 200");
      const body1: any = await r1.clone().json().catch(() => ({}));
      assert.equal(body1.ok, true);
      const r2 = await worker.fetch(mk(), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r2.status, 200, "cryptopay duplicate must return 200");
      assert.equal(env.DB.state.licenseInserts, 3, "cryptopay must issue license once (total 3)");
      const cpMsgs = tgCalls.filter((m) => String(m.body?.chat_id) === String(adminId) && String(m.body?.text || "").includes("TASKO VPN"));
      assert.equal(cpMsgs.length, 3, "cryptopay must notify once (total 3)");
      assert.match(String(cpMsgs[2].body.text), /https:\/\/\S+/);
    }

    // CrystalPay V3 invalid signature
    {
      const raw = JSON.stringify({ id: "cp_inv_bad_1", state: "payed", amount: "59", currency: "RUB", rub_amount: "59", extra: `taskopay|m1|${adminId}|300|cp` });
      const res = await worker.fetch(new Request("https://edge.test/api/webhook/crystalpay", { method: "POST", body: raw, headers: { "content-type": "application/json", "x-signature": "bad" } }), env, { waitUntil() {} });
      assert.equal(res.status, 403, "crystalpay invalid signature must be rejected");
    }

    // CrystalPay V3 valid paid + idempotency + telegram notify
    {
      const invId = "cp_inv_ok_1";
      const raw = JSON.stringify({ id: invId, state: "payed", amount: "59", currency: "RUB", rub_amount: "59", extra: `taskopay|m1|${adminId}|301|cp` });
      const sig = await sha1Hex(`${invId}:crystal_salt_test`);
      const mk = () => new Request("https://edge.test/api/webhook/crystalpay", { method: "POST", body: raw, headers: { "content-type": "application/json", "x-signature": sig } });
      const r1 = await worker.fetch(mk(), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r1.status, 200, "crystalpay valid paid must return 200");
      const r2 = await worker.fetch(mk(), env, { waitUntil(p: Promise<any>) { p.catch(() => {}); } });
      assert.equal(r2.status, 200, "crystalpay duplicate must return 200");
      assert.equal(env.DB.state.licenseInserts, 4, "crystalpay must issue license once (total 4)");
      const cpMsgs = tgCalls.filter((m) => String(m.body?.chat_id) === String(adminId) && String(m.body?.text || "").includes("TASKO VPN"));
      assert.equal(cpMsgs.length, 4, "crystalpay must notify once (total 4)");
      assert.match(String(cpMsgs[3].body.text), /https:\/\/\S+/);
    }

    console.log(JSON.stringify({
      ok: true,
      adminId,
      checks: {
        snapex_invalid_signature_403: true,
        snapex_paid_200: true,
        snapex_idempotent: true,
        xrocket_invalid_signature_403: true,
        xrocket_paid_200: true,
        xrocket_idempotent: true,
        cryptopay_invalid_signature_403: true,
        cryptopay_paid_200: true,
        cryptopay_idempotent: true,
        crystalpay_invalid_signature_403: true,
        crystalpay_paid_200: true,
        crystalpay_idempotent: true,
        telegram_notifications: tgCalls.length,
        license_inserts: env.DB.state.licenseInserts,
      }
    }, null, 2));
  } finally {
    globalThis.fetch = origFetch;
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
