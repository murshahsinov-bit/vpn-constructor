import assert from "node:assert/strict";
import worker, { rewardReferrerOnFirstPaid, hardenVless, hardenHy2, wantsTaskoFormat, withTaskoMetadata, buildIncyFeed, buildAutoCompatFeed } from "../cloudflare/worker.ts";

type Row = Record<string, any>;
function makeFakeD1() {
  const tables: Record<string, Row[]> = { promos: [], promo_uses: [], admins: [], bot_users: [], bot_licenses: [], payments: [], referrals: [], revocations: [], bot_kv: [], hwid_daily: [], trials: [] };
  const db = {
    prepare(query: string) {
      const q = query.toLowerCase();
      let args: any[] = [];
      const stmt: any = {
        bind(...values: any[]) { args = values; return stmt; },
        async first<T>() {
          if (q.includes("from promos where code=?1")) return (tables.promos.find(r => r.code === args[0] && Number(r.active) === 1) as T) || null;
          if (q.includes("from promo_uses")) return (tables.promo_uses.find(r => r.code === args[0] && r.tg_id === args[1]) as T) || null;
          if (q.includes("from bot_kv where k=?1")) return (tables.bot_kv.find(r => r.k === args[0]) as T) || null;
          if (q.includes("from bot_licenses where user_id=?1")) {
            const rows = tables.bot_licenses.filter(r => r.user_id === args[0] && (!r.status || String(r.status).toLowerCase() === 'active')).sort((a,b)=>Number(b.updated_at)-Number(a.updated_at));
            return (rows[0] as T) || null;
          }
          if (q.includes("select 1 as ok")) return ({ ok: 1 } as T);
          if (q.includes("count(*) as c from bot_users")) return ({ c: tables.bot_users.length } as T);
          if (q.includes("count(*) as c from bot_licenses")) return ({ c: tables.bot_licenses.length } as T);
          if (q.includes("count(*) as c from payments")) return ({ c: tables.payments.length } as T);
          if (q.includes("sum(amount_rub)")) return ({ s: tables.payments.reduce((a,r)=>a+Number(r.amount_rub||0),0) } as T);
          if (q.includes("from referrals where invited_id=?1")) return (tables.referrals.find(r => r.invited_id === args[0]) as T) || null;
          if (q.includes("count(*) as c from referrals")) return ({ c: tables.referrals.filter(r=>Number(r.rewarded)===1).length } as T);
          if (q.includes("count(*) as c from trials")) return ({ c: tables.trials.length } as T);
          if (q.includes("from revocations")) return (tables.revocations.find(r => r.token_fp === args[0]) as T) || null;
          if (q.includes("from hwid_daily")) return null;
          if (q.includes("select count(*) as c from hwid_daily")) return ({ c: 0 } as T);
          return null;
        },
        async all<T>() {
          if (q.includes("from promos order by code")) return { results: [...tables.promos].sort((a,b)=>String(a.code).localeCompare(String(b.code))) as T[] };
          if (q.includes("from bot_licenses where user_id=?1")) return { results: tables.bot_licenses.filter(r => r.user_id === args[0]) as T[] };
          if (q.includes("select user_id from bot_users")) return { results: tables.bot_users.slice(0, Number(args[0]||100)).map(r=>({user_id:r.user_id})) as T[] };
          return { results: [] as T[] };
        },
        async run() {
          if (q.startsWith("create table")) return { success: true };
          if (q.startsWith("create index")) return { success: true };
          if (q.includes("insert into promos")) {
            const [code, discount_percent, bonus_days, max_uses, active] = args;
            const ex = tables.promos.find(r=>r.code===code);
            if (ex) { ex.discount_percent=discount_percent; ex.bonus_days=bonus_days; ex.max_uses=max_uses; ex.active=active; }
            else tables.promos.push({ code, discount_percent, bonus_days, max_uses, used_count: 0, active });
            return { success: true };
          }
          if (q.includes("insert or ignore into promo_uses")) { tables.promo_uses.push({ code: args[0], tg_id: args[1], used_at: args[2] }); return { success: true }; }
          if (q.includes("update promos set used_count=used_count+1")) { const p = tables.promos.find(r=>r.code===args[0]); if (p) p.used_count = Number(p.used_count||0)+1; return { success: true }; }
          if (q.includes("insert into bot_kv")) {
            const [k,v,updated_at] = args; const ex = tables.bot_kv.find(r=>r.k===k);
            if (ex) { ex.v=v; ex.updated_at=updated_at; } else tables.bot_kv.push({k,v,updated_at}); return { success: true };
          }
          if (q.startsWith("delete from bot_kv")) { tables.bot_kv = tables.bot_kv.filter(r=>r.k!==args[0]); return { success: true }; }
          if (q.includes("insert into bot_licenses")) {
            const [license_key,user_id,plan,status,expires_at,created_at,updated_at,payload_json] = args;
            const ex = tables.bot_licenses.find(r=>r.license_key===license_key);
            const row = { license_key,user_id,plan,status,expires_at,created_at,updated_at,payload_json };
            if (ex) Object.assign(ex, row); else tables.bot_licenses.push(row); return { success: true };
          }
          if (q.includes("update bot_licenses set expires_at")) { const row = tables.bot_licenses.find(r=>r.license_key===args[2]); if (row) { row.expires_at=args[0]; row.updated_at=args[1]; row.status='active'; } return { success: true }; }
          if (q.includes("update bot_licenses set status='revoked'")) { for (const r of tables.bot_licenses) if (r.user_id===args[1]) { r.status='revoked'; r.updated_at=args[0]; } return { success: true }; }
          if (q.includes("insert or replace into revocations")) { const ex = tables.revocations.find(r=>r.token_fp===args[0]); if (ex) { ex.revoked_at=args[1]; ex.reason=args[2]; } else tables.revocations.push({token_fp:args[0],revoked_at:args[1],reason:args[2]}); return { success: true }; }
          if (q.includes("insert or ignore into referrals")) { if (!tables.referrals.find(r=>r.invited_id===args[1])) tables.referrals.push({inviter_id:args[0],invited_id:args[1],created_at:args[2],rewarded:0,reward_days:7}); return { success: true }; }
          if (q.includes("update referrals set rewarded=1")) { const r = tables.referrals.find(x=>x.invited_id===args[2] && Number(x.rewarded)===0); if (r) { r.rewarded=1; r.rewarded_at=args[0]; r.reward_days=args[1]; } return { success: true }; }
          if (q.includes("insert into payments")) { tables.payments.push({tx_id:args[0],provider:args[1],status:args[2],amount_rub:args[3],currency:args[4],user_id:args[5],plan:args[6],payload_json:args[7],created_at:args[8],updated_at:args[9]}); return { success: true }; }
          return { success: true };
        },
      };
      return stmt;
    },
  };
  return { db, tables };
}

function envWith(overrides: any = {}) {
  const { db, tables } = makeFakeD1();
  return { env: { LICENSE_SECRET: "test-secret-12345678901234567890", ADMIN_TOKEN: "admin-token", BOT_TOKEN: "", PLAVER_MARKER: "PlaVER", SUBSCRIPTION_BASE_URL: "https://taskovpn-sub.pages.dev", DB: db, ...overrides }, tables, db };
}

async function main() {
  // /api/plans returns plaver_marker
  {
    const { env } = envWith();
    const res = await worker.fetch(new Request("https://edge.test/api/plans"), env);
    const body = await res.json() as any;
    assert.equal(res.status, 200);
    assert.equal(body.plaver_marker, "PlaVER");
    assert.equal(body.currency, "RUB");
    assert.equal(body.plans.length, 4);
  }

  // admin promo + site promo
  {
    const { env } = envWith();
    const create = await worker.fetch(new Request("https://edge.test/api/admin/promo", { method: "POST", headers: { "X-Admin-Token": "admin-token", "content-type": "application/json" }, body: JSON.stringify({ code: "BONUS7", bonus_days: 7, max_uses: 10, active: 1 }) }), env);
    assert.equal(create.status, 200);
    const check = await worker.fetch(new Request("https://edge.test/api/site/promo", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code: "BONUS7" }) }), env);
    const c = await check.json() as any;
    assert.equal(check.status, 401); // session required without auth
    assert.equal(c.ok, false);
  }

  // admin stats/ping
  {
    const { env } = envWith();
    const stats = await worker.fetch(new Request("https://edge.test/api/admin/stats", { headers: { "X-Admin-Token": "admin-token" } }), env);
    assert.equal(stats.status, 200);
    const sb = await stats.json() as any;
    assert.equal(sb.ok, true);
    const ping = await worker.fetch(new Request("https://edge.test/api/admin/ping", { headers: { "X-Admin-Token": "admin-token" } }), env);
    assert.equal(ping.status, 200);
    const pb = await ping.json() as any;
    assert.equal(pb.pong, true);
  }

  // referral threshold <90 days should not reward; >=90 days should reward
  {
    const { env, tables } = envWith();
    tables.referrals.push({ inviter_id: "100", invited_id: "200", created_at: 1, rewarded: 0, reward_days: 7 });
    tables.payments.push({ tx_id:"t1", provider:"platega", status:"confirmed", amount_rub:59, currency:"RUB", user_id:"200", plan:"m1", payload_json:"{}", created_at:1, updated_at:1 });
    await rewardReferrerOnFirstPaid(env, "200", "m1");
    assert.equal(tables.referrals[0].rewarded, 0);
    await rewardReferrerOnFirstPaid(env, "200", "m3");
    assert.equal(tables.referrals[0].rewarded, 1);
  }

  // hardenVless adds INCY masking params (fp, fragment, spiderX for reality)
  {
    const src = "vless://11111111-1111-1111-1111-111111111111@example.com:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&flow=xtls-rprx-vision#n";
    const out = hardenVless(src, 0, true, true);
    const u = new URL(out);
    assert.equal(u.searchParams.get("fp"), "chrome");
    assert.equal(u.searchParams.get("fragmentPackets"), "tlshello");
    assert.equal(u.searchParams.get("fragmentLength"), "1-3");
    assert.equal(u.searchParams.get("fragmentInterval"), "10-20");
    assert.equal(u.searchParams.get("spiderX"), "/");
  }

  // hardenHy2 normalizes obfs=salamander when obfs present
  {
    const src = "hy2://pass@example.com:443/?obfs=other&obfs-password=secret&sni=example.com#hy2";
    const out = hardenHy2(src, true);
    const u = new URL(out);
    assert.equal(u.searchParams.get("obfs"), "salamander");
    assert.equal(u.searchParams.get("obfs-password"), "secret");
  }

  // tasko format wrapper keeps normal links in addition to branded metadata
  {
    const body = "vless://a@host:443?type=tcp&security=reality&sni=x.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&flow=xtls-rprx-vision#A\n";
    const wrapped = withTaskoMetadata(body, "https://edge.test/sub/auto_happ.txt?token=SVS1.x.y&client=tasko");
    assert.match(wrapped, /^tasko:\/\/import-subscription\?url=/);
    assert.match(wrapped, /#tasko-format=1/);
    assert.match(wrapped, /vless:\/\/a@host:443/);
  }
  {
    const req = new Request("https://edge.test/sub/auto_happ.txt?token=t&client=tasko");
    assert.equal(wantsTaskoFormat(req), true);
    const req2 = new Request("https://edge.test/sub/auto_happ.txt?token=t&format=tasko");
    assert.equal(wantsTaskoFormat(req2), true);
    const req3 = new Request("https://edge.test/sub/auto_happ.txt?token=t");
    assert.equal(wantsTaskoFormat(req3), false);
  }

  // build feeds remain standard vless:// lines and include masking for incy
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@1.2.3.4:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#em",
      CUSTOM_FREE_NODES: "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#own",
    });
    const incy = await buildIncyFeed(env, "tokentest", "250-01", { paid: false, operator: "mts", mobileBadNetwork: true });
    assert.match(incy, /vless:\/\//);
    assert.match(incy, /fragmentPackets=tlshello/);
    assert.match(incy, /spiderX=%2F|spiderX=\//);
    const auto = await buildAutoCompatFeed(env, "tokentest", { paid: false, operator: "mts", mobileBadNetwork: true });
    assert.match(auto, /vless:\/\//);
    assert.match(auto, /fp=/);
  }

  // INCY feed: exactly 4 profiles in strict order
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
      CUSTOM_FREE_NODES: "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#own",
      FREE_NODES_SNAPSHOT: JSON.stringify({
        items: [
          { uri: "vless://33333333-3333-3333-3333-333333333333@5.6.7.8:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#snap", latency_ms: 120, g204_ok: true }
        ]
      }),
    });
    const incy = await buildIncyFeed(env, "tokentest", "25001", { paid: true, operator: "mts", mobileBadNetwork: true });
    const lines = incy.trim().split(/\r?\n/).filter(Boolean);
    assert.equal(lines.length, 4, `expected 4 profiles, got ${lines.length}: ${incy}`);
    assert.match(decodeURIComponent(lines[0].split("#")[1] || ""), /⚡ Auto \(Лучший сервер\)/);
    assert.match(decodeURIComponent(lines[1].split("#")[1] || ""), /✈️ Только Telegram/);
    assert.match(decodeURIComponent(lines[2].split("#")[1] || ""), /🛡️ Режим строгой сети/);
    assert.match(decodeURIComponent(lines[3].split("#")[1] || ""), /🐢 Резервный путь \(Медленный\)/);
    // whitelist bypass profile must carry aggressive fragment + firefox
    assert.match(lines[2], /fragmentPackets=tlshello/);
    assert.match(lines[2], /fp=firefox/);
  }

  // Expired subscription => not 403, returns Telegram-only JSON config + headers
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
    });
    const { issueSvs1 } = await import("../cloudflare/worker.ts");
    const now = Math.floor(Date.now() / 1000);
    const token = await issueSvs1(env.LICENSE_SECRET, { sub: "expired1", plan: "m1", dev: "android", iat: now - 7200, exp: now - 3600 });
    const res = await worker.fetch(new Request(`https://edge.test/sub/incy.txt?token=${encodeURIComponent(token)}`), env);
    assert.equal(res.status, 200);
    const body = await res.text();
    const cfg = JSON.parse(body);
    assert.equal(Array.isArray(cfg.outbounds), true);
    const rules = cfg?.routing?.rules || [];
    assert.equal(rules.some((r: any) => JSON.stringify(r.domain || []).includes("geosite:telegram")), true);
    assert.equal(rules.some((r: any) => JSON.stringify(r.ip || []).includes("geoip:telegram")), true);
    const last = rules[rules.length - 1];
    assert.equal(last?.outboundTag, "block");
    assert.equal(cfg?.policy?.levels?.["0"]?.bufferSize, 64);
    assert.equal(cfg?.policy?.levels?.["0"]?.downlinkOnly, 1);
    const pt = res.headers.get("profile-title") || "";
    const ann = res.headers.get("announce") || "";
    const b64dec = (v: string) => decodeURIComponent(escape(atob(v.replace(/^base64:/, ""))));
    assert.match(b64dec(pt), /Срок закончился/);
    assert.match(b64dec(ann), /Telegram доступен для оплаты/);
  }

  console.log("ok");
}

main().catch((e) => { console.error(e); process.exit(1); });
