import assert from "node:assert/strict";

const parseP = (raw: any) => { const t=String(raw||'').trim(); if(t.startsWith('[')){ try { return (JSON.parse(t) as any[]).map((x:any)=>JSON.stringify(x)); } catch{} } return t.split(/\n+/).filter(Boolean); };
import worker, {
  buildIncyFeed,
  buildAutoCompatFeed,
  handleArgoRegister,
  registerDynamicNode,
  listActiveDynamicNodes,
  parseVlessLinks,
} from "../cloudflare/worker.ts";

type Row = Record<string, any>;

function makeFakeD1() {
  const tables: { dynamic_nodes: Row[] } = { dynamic_nodes: [] };
  const db = {
    prepare(query: string) {
      const q = query.toLowerCase();
      let args: any[] = [];
      const stmt = {
        bind(...values: any[]) { args = values; return stmt; },
        async all<T>() {
          if (q.includes("from dynamic_nodes") && q.includes("expires_at >")) {
            const now = Number(args[0]);
            const results = tables.dynamic_nodes
              .filter(r => Number(r.expires_at) > now)
              .sort((a,b) => Number(b.last_seen_at)-Number(a.last_seen_at) || Number(b.created_at)-Number(a.created_at))
              .slice(0, 20)
              .map(r => ({ link: r.link }));
            return { results: results as T[] };
          }
          return { results: [] as T[] };
        },
        async first<T>() {
          if (q.includes("select 1 as x from hwid_daily")) return null as T | null;
          if (q.includes("select count(*) as c from hwid_daily")) return { c: 0 } as T;
          if (q.includes("from revocations")) return null as T | null;
          if (q.includes("from trials")) return null as T | null;
          return null as T | null;
        },
        async run() {
          if (q.startsWith("delete from dynamic_nodes")) {
            const now = Number(args[0]);
            tables.dynamic_nodes = tables.dynamic_nodes.filter(r => Number(r.expires_at) > now);
            return { success: true };
          }
          if (q.startsWith("insert into dynamic_nodes")) {
            const [id, link, host, now, expiresAt] = args;
            const existing = tables.dynamic_nodes.find(r => r.id === id);
            const row = { id, kind: "argo", link, host, created_at: Number(now), expires_at: Number(expiresAt), last_seen_at: Number(now) };
            if (existing) Object.assign(existing, row);
            else tables.dynamic_nodes.push(row);
            return { success: true };
          }
          return { success: true };
        },
      };
      return stmt;
    },
    async exec(_q: string) { return { success: true }; },
  };
  return { db, tables };
}

function makeEnv(overrides: Record<string, any> = {}) {
  const { db } = makeFakeD1();
  return {
    LICENSE_SECRET: "test-secret",
    ADMIN_TOKEN: "admin-token",
    HWID_ENFORCE_SUBS: "false",
    SNAPSHOT_URL: "https://example.invalid/snapshot.json",
    SNAPSHOT_TTL_SECONDS: "180",
    DB: db,
    ...overrides,
  } as any;
}

const TCP_REALITY = (n: number, host = `snap${n}.example.com`) =>
  `vless://11111111-1111-1111-1111-${String(n).padStart(12, "0")}@${host}:443?type=tcp&security=reality&flow=xtls-rprx-vision&sni=${host}&pbk=test&fp=chrome#Node${n}`;
const WS_VLESS = (n: number, host = `ws${n}.example.com`) =>
  `vless://22222222-2222-2222-2222-${String(n).padStart(12, "0")}@${host}:443?type=ws&security=tls&path=%2Fws&host=${host}#WS${n}`;
const ARGO_WS = (n: number) =>
  `vless://33333333-3333-3333-3333-${String(n).padStart(12, "0")}@abc${n}.trycloudflare.com:443?type=ws&security=tls&path=%2Fws&host=abc${n}.trycloudflare.com#Argo${n}`;

async function withSnapshot(links: string[], fn: () => Promise<void>) {
  const orig = globalThis.fetch;
  globalThis.fetch = async (input: any, init?: any) => {
    const url = String(input?.url || input);
    if (url.includes("example.invalid/snapshot.json")) {
      return new Response(JSON.stringify({ updated_at: "2026-01-01T00:00:00Z", count: links.length, links }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    return orig(input, init);
  };
  try { await fn(); } finally { globalThis.fetch = orig; }
}

async function testIncyPriority() {
  const custom = TCP_REALITY(90, "custom.example.com");
  const emergency = TCP_REALITY(99, "emergency.example.com");
  const env = makeEnv({
    CUSTOM_FREE_NODES: custom,
    CF_VLESS_EMERGENCY_LINKS: emergency,
  });
  await registerDynamicNode(env, ARGO_WS(1));

  await withSnapshot([TCP_REALITY(1), TCP_REALITY(2), TCP_REALITY(3), TCP_REALITY(4), TCP_REALITY(5)], async () => {
    // Problem 7: emergency is paid/verified only and in Reserve profile (4th). Trial must not get it.
    const trialBody = await buildIncyFeed(env, "token-1", "", { paid: false });
    const trialLines = parseP(trialBody);
    assert.ok(!trialLines.some(l => l.includes("emergency.example.com")), "trial must not receive emergency bridge");

    const body = await buildIncyFeed(env, "token-1", "", { paid: true });
    const lines = parseP(body);
    assert.ok(lines.length >= 2, "incy must return nodes");
    assert.ok(lines.some(l => l.includes("custom.example.com")), "custom node should be present");
    // Reserve is strictly last profile and may contain emergency for paid users.
    const last = lines[lines.length - 1] || "";
    assert.ok(last.includes("emergency.example.com") || lines.some(l => l.includes("emergency.example.com")), "emergency/cascade should be present for paid user");
  });
}

async function testAutoHappPriority() {
  const custom = WS_VLESS(90, "custom-pages.example.com");
  const emergency = WS_VLESS(99, "emergency.example.com");
  const env = makeEnv({
    CUSTOM_FREE_NODES: custom,
    CF_VLESS_EMERGENCY_LINKS: emergency,
  });
  await registerDynamicNode(env, ARGO_WS(1));
  await withSnapshot([WS_VLESS(1), WS_VLESS(2)], async () => {
    // Problem 7: emergency only for paid/verified users, never for trial.
    const trialBody = await buildAutoCompatFeed(env, "token-1", { paid: false });
    const trialLines = parseP(trialBody);
    assert.ok(!trialLines.some(l => l.includes("emergency.example.com")), "trial must not receive emergency bridge");

    const body = await buildAutoCompatFeed(env, "token-1", { paid: true });
    const lines = body.trim().split(/\n+/);
    assert.ok(lines[lines.length - 1].includes("emergency.example.com"), "emergency bridge should be LAST on Android for paid user (protect CF quota)");
    assert.ok(lines.some(l => l.includes("custom-pages.example.com")), "custom node should be included");
    assert.ok(lines.some(l => l.includes("abc1.trycloudflare.com")), "dynamic argo node should be included");
  });
}

async function testArgoRegisterValidation() {
  const { db, tables } = makeFakeD1();
  const env = makeEnv({ DB: db, ADMIN_TOKEN: "admin-token" });

  // reject without ADMIN_TOKEN
  const badAuth = await handleArgoRegister(new Request("https://edge.test/api/admin/argo/register", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ link: ARGO_WS(1) }),
  }), env);
  assert.equal(badAuth.status, 403);

  // reject wrong token
  const wrongAuth = await handleArgoRegister(new Request("https://edge.test/api/admin/argo/register", {
    method: "POST",
    headers: { "content-type": "application/json", "X-Admin-Token": "wrong" },
    body: JSON.stringify({ link: ARGO_WS(1) }),
  }), env);
  assert.equal(wrongAuth.status, 403);

  // reject non-trycloudflare host
  const badHost = await handleArgoRegister(new Request("https://edge.test/api/admin/argo/register", {
    method: "POST",
    headers: { "content-type": "application/json", "X-Admin-Token": "admin-token" },
    body: JSON.stringify({ link: WS_VLESS(1, "evil.example.com") }),
  }), env);
  assert.equal(badHost.status, 400);

  // accept valid trycloudflare
  const ok = await handleArgoRegister(new Request("https://edge.test/api/admin/argo/register", {
    method: "POST",
    headers: { "content-type": "application/json", "X-Admin-Token": "admin-token" },
    body: JSON.stringify({ link: ARGO_WS(2) }),
  }), env);
  assert.equal(ok.status, 200);
  const okBody = await ok.json() as any;
  assert.equal(okBody.ok, true);
  assert.ok(String(okBody.host).endsWith(".trycloudflare.com"));

  // TTL expiry: expired node should not be listed
  tables.dynamic_nodes.push({
    id: "expired1", kind: "argo", link: ARGO_WS(9), host: "abc9.trycloudflare.com",
    created_at: Math.floor(Date.now()/1000) - 8*3600,
    expires_at: Math.floor(Date.now()/1000) - 10,
    last_seen_at: Math.floor(Date.now()/1000) - 8*3600,
  });
  const active = await listActiveDynamicNodes(env);
  assert.ok(!active.some(l => l.includes("abc9.trycloudflare.com")), "expired argo node must not be listed");
  assert.ok(active.some(l => l.includes("abc2.trycloudflare.com")), "active argo node must be listed");
}

async function main() {
  assert.deepEqual(parseVlessLinks("vless://a@b:443?x=1, vless://a@b:443?x=1\nnot"), ["vless://a@b:443?x=1"]);
  await testIncyPriority();
  await testAutoHappPriority();
  await testArgoRegisterValidation();
  console.log("ok");
}

main().catch(e => { console.error(e); process.exit(1); });
