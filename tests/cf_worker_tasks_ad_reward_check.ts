import assert from "node:assert/strict";

type Env = any;

async function hmacSha256(key: ArrayBuffer | Uint8Array, data: string): Promise<ArrayBuffer> {
  const k = await crypto.subtle.importKey("raw", key instanceof Uint8Array ? key : new Uint8Array(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return await crypto.subtle.sign("HMAC", k, new TextEncoder().encode(data));
}
function hex(buf: ArrayBuffer): string {
  return Array.from(new Uint8Array(buf)).map(b => b.toString(16).padStart(2, "0")).join("");
}
async function makeInitData(botToken: string, user: any): Promise<string> {
  const params = new URLSearchParams();
  params.set("auth_date", String(Math.floor(Date.now() / 1000)));
  params.set("query_id", "AAHdF6IQAAAAAN0XohDhrOrc");
  params.set("user", JSON.stringify(user));
  const dataCheckString = Array.from(params.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${k}=${v}`)
    .join("\n");
  const secret = await hmacSha256(new TextEncoder().encode("WebAppData"), botToken);
  const hash = hex(await hmacSha256(secret, dataCheckString));
  params.set("hash", hash);
  return params.toString();
}

function makeFakeD1() {
  const taskClaims: any[] = [];
  const offerwallClaims: any[] = [];
  const adRewardClaims: any[] = [];
  const licenses: any[] = [];
  const db = {
    state: { taskClaims, offerwallClaims, adRewardClaims, licenses },
    prepare(sql: string) {
      const stmt: any = { _sql: sql, _binds: [] as any[] };
      stmt.bind = (...args: any[]) => { stmt._binds = args; return stmt; };
      stmt.first = async () => {
        const b = stmt._binds;
        if (sql.includes("FROM task_claims") && sql.includes("SELECT 1 as ok")) {
          const [tg, taskId] = b;
          return taskClaims.find(r => r.tg_id === String(tg) && r.task_id === String(taskId)) ? { ok: 1 } : null;
        }
        if (sql.includes("FROM offerwall_claims") && sql.includes("SELECT 1 as ok") && sql.includes("task_id=?3")) {
          const [tg, provider, taskId] = b;
          return offerwallClaims.find(r => r.tg_id === String(tg) && r.provider === String(provider) && r.task_id === String(taskId)) ? { ok: 1 } : null;
        }
        if (sql.includes("FROM offerwall_claims") && sql.includes("SELECT 1 as ok") && sql.includes("task_id=?2")) {
          const [tg, taskId] = b;
          return offerwallClaims.find(r => r.tg_id === String(tg) && r.task_id === String(taskId)) ? { ok: 1 } : null;
        }
        if (sql.includes("COALESCE(SUM(days_added),0) as s FROM offerwall_claims")) {
          const [tg, day] = b;
          const s = offerwallClaims.filter(r => r.tg_id === String(tg) && String(r.created_at).slice(0,10) === String(day)).reduce((n,r)=>n+Number(r.days_added||0),0);
          return { s };
        }
        if (sql.includes("FROM ad_reward_claims") && sql.includes("SELECT COUNT(*) as c")) {
          const [tg, day] = b;
          const c = adRewardClaims.filter(r => r.tg_id === String(tg) && r.day === String(day)).length;
          return { c };
        }
        if (sql.includes("FROM ad_reward_claims") && sql.includes("SELECT 1 as ok")) {
          const [tg, day, slot] = b;
          return adRewardClaims.find(r => r.tg_id===String(tg) && r.day===String(day) && r.slot===String(slot)) ? { ok: 1 } : null;
        }
        if (sql.includes("FROM bot_licenses") && sql.includes("ORDER BY updated_at DESC")) {
          const [uid] = b;
          const rows = licenses.filter(r => r.user_id === String(uid) && (!r.status || String(r.status).toLowerCase()==='active'));
          rows.sort((a,b)=>Number(b.updated_at||0)-Number(a.updated_at||0));
          const r = rows[0];
          return r ? { license_key: r.license_key, plan: r.plan, status: r.status, expires_at: r.expires_at } : null;
        }
        return null;
      };
      stmt.all = async () => {
        const b = stmt._binds;
        if (sql.includes("SELECT task_id FROM task_claims")) {
          const [tg] = b;
          return { results: taskClaims.filter(r => r.tg_id === String(tg)).map(r => ({ task_id: r.task_id })) };
        }
        if (sql.includes("SELECT task_id FROM offerwall_claims") && !sql.includes("LIKE")) {
          const [tg] = b;
          return { results: offerwallClaims.filter(r => r.tg_id === String(tg)).map(r => ({ task_id: r.task_id })) };
        }
        return { results: [] };
      };
      stmt.run = async () => {
        const b = stmt._binds;
        if (sql.includes("CREATE TABLE") || sql.includes("CREATE INDEX")) return { meta: { changes: 0 } };
        if (sql.includes("INSERT OR IGNORE INTO task_claims")) {
          const [tg, taskId, provider, days, createdAt] = b;
          if (taskClaims.find(r => r.tg_id===String(tg) && r.task_id===String(taskId))) return { meta: { changes: 0 } };
          taskClaims.push({ tg_id:String(tg), task_id:String(taskId), provider:String(provider), days_added:Number(days||0), created_at:String(createdAt) });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("INSERT OR IGNORE INTO offerwall_claims")) {
          const [tg, provider, taskId, days, createdAt] = b;
          if (offerwallClaims.find(r => r.tg_id===String(tg) && r.provider===String(provider) && r.task_id===String(taskId))) return { meta: { changes: 0 } };
          offerwallClaims.push({ tg_id:String(tg), provider:String(provider), task_id:String(taskId), days_added:Number(days||0), created_at:String(createdAt) });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("INSERT OR IGNORE INTO ad_reward_claims")) {
          const [tg, day, slot, days, createdAt] = b;
          if (adRewardClaims.find(r => r.tg_id===String(tg) && r.day===String(day) && r.slot===String(slot))) return { meta: { changes: 0 } };
          adRewardClaims.push({ tg_id:String(tg), day:String(day), slot:String(slot), reward_days:Number(days||0), created_at:String(createdAt) });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE bot_licenses SET expires_at")) {
          const [exp, updatedAt, key] = b;
          const lic = licenses.find(r => r.license_key === String(key));
          if (lic) { lic.expires_at = Number(exp); lic.updated_at = Number(updatedAt); lic.status = 'active'; }
          return { meta: { changes: lic ? 1 : 0 } };
        }
        return { meta: { changes: 1 } };
      };
      return stmt;
    }
  };
  return db;
}

async function post(worker:any, env:any, path:string, body:any) {
  const res = await worker.fetch(new Request(`https://edge.example${path}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }), env, { waitUntil(){} });
  const json:any = await res.json().catch(()=>null);
  return { res, json };
}

async function main() {
  const mod: any = await import("../cloudflare/worker.ts");
  const worker = mod.default;
  const botToken = "123456:TEST_BOT_TOKEN";

  // User A: task claim + dedupe + list filtering
  const userA = { id: 777001, first_name: "Test", username: "testu", language_code: "ru" };
  const initDataA = await makeInitData(botToken, userA);
  const db = makeFakeD1();
  const now = Math.floor(Date.now() / 1000);
  db.state.licenses.push({ user_id: String(userA.id), license_key: "lic_test_1", plan: "m1", status: "active", expires_at: now + 86400, updated_at: now });
  const env: Env = { DB: db, BOT_TOKEN: botToken, SUBGRAM_API_KEY: "" };

  const realFetch = globalThis.fetch;
  globalThis.fetch = (async (input: any, init?: any) => {
    const url = String(typeof input === "string" ? input : input?.url || "");
    if (url.includes("api.telegram.org") && url.includes("getChatMember")) {
      return new Response(JSON.stringify({ ok: true, result: { status: "member" } }), { status: 200, headers: { "content-type": "application/json" } });
    }
    return await realFetch(input, init);
  }) as any;

  try {
    const t1 = await post(worker, env, "/api/webapp/tasks", { initData: initDataA });
    assert.equal(t1.json.ok, true);
    assert.ok((t1.json.tasks || []).find((t: any) => t.id === "channel_sub"), "channel_sub should be present");

    const c1 = await post(worker, env, "/api/webapp/tasks/check", { initData: initDataA, provider: "manual", task_id: "channel_sub" });
    assert.equal(c1.json.ok, true);
    assert.equal(c1.json.days_added, 2);
    assert.ok(Number(c1.json.expires_at) > now + 86400, "expires_at extended");

    const c2 = await post(worker, env, "/api/webapp/tasks/check", { initData: initDataA, provider: "manual", task_id: "channel_sub" });
    assert.equal(c2.json.ok, true);
    assert.equal(c2.json.already_claimed, true);
    assert.equal(Number(c2.json.days_added || 0), 0);

    const claimsFor = db.state.taskClaims.filter((r: any) => r.tg_id === String(userA.id) && r.task_id === "channel_sub");
    assert.equal(claimsFor.length, 1, "task_claims must be unique by tg_id+task_id");

    const t2 = await post(worker, env, "/api/webapp/tasks", { initData: initDataA });
    assert.equal(t2.json.ok, true);
    assert.ok(!(t2.json.tasks || []).find((t: any) => t.id === "channel_sub"), "claimed task should be filtered out");

    // User B: ad reward limit/dedupe
    const userB = { id: 777002, first_name: "Ad", username: "aduser", language_code: "ru" };
    const initDataB = await makeInitData(botToken, userB);
    db.state.licenses.push({ user_id: String(userB.id), license_key: "lic_test_2", plan: "m1", status: "active", expires_at: now + 86400, updated_at: now });

    const licBefore = db.state.licenses.find((l:any)=>l.user_id===String(userB.id)).expires_at;
    const a1 = await post(worker, env, "/api/webapp/ad-reward", { initData: initDataB, slot: "slot-1" });
    assert.equal(a1.json.ok, true);
    assert.equal(a1.json.days_added, 1);
    assert.equal(db.state.licenses.find((l:any)=>l.user_id===String(userB.id)).expires_at, licBefore + 86400);

    const a1dup = await post(worker, env, "/api/webapp/ad-reward", { initData: initDataB, slot: "slot-1" });
    assert.equal(a1dup.json.ok, true);
    assert.equal(a1dup.json.already_claimed, true);

    const a2 = await post(worker, env, "/api/webapp/ad-reward", { initData: initDataB, slot: "slot-2" });
    assert.equal(a2.json.ok, true);

    const a3 = await post(worker, env, "/api/webapp/ad-reward", { initData: initDataB, slot: "slot-3" });
    // 3rd reward hits global bonus-day limit (2/day) in current product rules; it must not double-credit.
    if (a3.json.ok) {
      assert.equal(a3.json.days_added, 1);
    } else {
      assert.ok(["daily_bonus_limit", "daily_limit"].includes(String(a3.json.error)));
    }

    const a4 = await post(worker, env, "/api/webapp/ad-reward", { initData: initDataB, slot: "slot-4" });
    assert.equal(a4.json.ok, false);
    assert.ok(["daily_bonus_limit", "daily_limit"].includes(String(a4.json.error)));

    console.log("cf_worker_tasks_ad_reward_check: OK");
  } finally {
    globalThis.fetch = realFetch;
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
