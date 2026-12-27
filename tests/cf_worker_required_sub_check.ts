import assert from "node:assert/strict";

async function main() {
  const mod: any = await import("../cloudflare/worker.ts");
  const { REQUIRED_SUB_CHANNELS, getRequiredSubStatus, requiredSubMessage, requiredSubKeyboard } = mod;

  assert.ok(Array.isArray(REQUIRED_SUB_CHANNELS));
  assert.deepEqual(REQUIRED_SUB_CHANNELS.map((c: any) => c.chat), ["@taskovpn_official", "@cifra_dvizh"]);
  assert.deepEqual(REQUIRED_SUB_CHANNELS.map((c: any) => c.url), ["https://t.me/taskovpn_official", "https://t.me/cifra_dvizh"]);

  const kb = requiredSubKeyboard();
  const buttons = (kb?.inline_keyboard || []).flat().map((b: any) => b.text + "|" + (b.url || b.callback_data || ""));
  assert.ok(buttons.some((b: string) => b.includes("https://t.me/taskovpn_official")));
  assert.ok(buttons.some((b: string) => b.includes("https://t.me/cifra_dvizh")));
  assert.ok(buttons.some((b: string) => b.includes("subcheck:verify")));

  const msg = requiredSubMessage([{ title: "канал TASKO VPN", chat: "@taskovpn_official" }]);
  assert.match(msg, /@taskovpn_official/);
  assert.match(msg, /@cifra_dvizh/);
  assert.match(msg, /Проверить подписку/);

  // Fail-open when Telegram API/network fails (no explicit negative proof).
  const origFetch = globalThis.fetch;
  globalThis.fetch = (async () => { throw new Error("network down"); }) as any;
  try {
    const env: any = { DB: null, BOT_TOKEN: "TEST_TOKEN" };
    const st = await getRequiredSubStatus(env, "12345", { force: true });
    assert.equal(st.ok, true);
    assert.equal(st.failOpen, true);
  } finally {
    globalThis.fetch = origFetch;
  }

  // Explicit "left" means not subscribed (no fail-open).
  globalThis.fetch = (async (_url: any, init: any) => {
    const body = JSON.parse(String(init?.body || "{}"));
    const chat = String(body.chat_id || "");
    const status = chat === "@taskovpn_official" ? "left" : "member";
    return new Response(JSON.stringify({ ok: true, result: { status } }), { status: 200, headers: { "content-type": "application/json" } });
  }) as any;
  try {
    const env: any = { DB: null, BOT_TOKEN: "TEST_TOKEN" };
    const st = await getRequiredSubStatus(env, "12345", { force: true });
    assert.equal(st.ok, false);
    assert.equal(st.missing.length, 1);
    assert.equal(st.missing[0].chat, "@taskovpn_official");
  } finally {
    globalThis.fetch = origFetch;
  }

  // Both subscribed.
  globalThis.fetch = (async () => {
    return new Response(JSON.stringify({ ok: true, result: { status: "member" } }), { status: 200, headers: { "content-type": "application/json" } });
  }) as any;
  try {
    const env: any = { DB: null, BOT_TOKEN: "TEST_TOKEN" };
    const st = await getRequiredSubStatus(env, "12345", { force: true });
    assert.equal(st.ok, true);
    assert.equal(st.failOpen, false);
    assert.deepEqual(st.missing, []);
  } finally {
    globalThis.fetch = origFetch;
  }

  console.log("cf_worker_required_sub_check OK");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
