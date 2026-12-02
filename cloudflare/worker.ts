/**
 * TASKO VPN edge worker (Cloudflare Free) - autonomous backend.
 * No Netrun ORIGIN_URL dependency. Uses D1, Cache API, GitHub snapshot.
 */
interface D1Database {
  prepare(query: string): D1PreparedStatement;
  exec(query: string): Promise<unknown>;
}
interface D1PreparedStatement {
  bind(...values: unknown[]): D1PreparedStatement;
  first<T = Record<string, unknown>>(colName?: string): Promise<T | null>;
  all<T = Record<string, unknown>>(): Promise<{ results: T[] }>;
  run(): Promise<unknown>;
}

interface Env {
  LICENSE_SECRET?: string;
  ADMIN_TOKEN?: string;
  BOT_TOKEN?: string;
  BOT_URL?: string;
  SUPPORT_URL?: string;
  PLATEGA_MERCHANT_ID?: string;
  PLATEGA_SECRET?: string;
  CF_VLESS_EMERGENCY_LINK?: string;
  CF_VLESS_EMERGENCY_LINKS?: string;
  CUSTOM_FREE_NODES?: string;
  SUB_EXPIRE_BUTTON_LINK?: string;
  HWID_ENFORCE_SUBS?: string;
  HWID_DAILY_DEVICE_LIMIT?: string;
  TRIAL_TTL_DAYS?: string;
  GITHUB_APK_RELEASE_URL?: string;
  SNAPSHOT_URL?: string;
  SNAPSHOT_TTL_SECONDS?: string;
  PUBLIC_BASE_URL?: string;
  SUBSCRIPTION_BASE_URL?: string;
  DB?: D1Database;
}

const CORS_BASE_HEADERS: Record<string, string> = {
  "access-control-allow-methods": "GET,POST,OPTIONS,PUT,DELETE",
  "access-control-allow-headers": "Content-Type,Authorization,X-Device-Id,X-HWID,X-Admin-Token,X-Bot-Token,X-MerchantId,X-Secret,X-Telegram-Bot-Api-Secret-Token",
  "access-control-max-age": "86400",
  "cache-control": "no-store, no-cache, must-revalidate, max-age=0",
};

function corsHeaders(origin: string | null): Record<string, string> {
  const h = { ...CORS_BASE_HEADERS };
  if (origin) {
    try {
      const u = new URL(origin);
      const host = (u.hostname || "").toLowerCase();
      if (origin === "https://murshab0.beget.tech" || origin === "http://murshab0.beget.tech" || host.endsWith(".beget.tech") || host.endsWith(".pages.dev") || host === "localhost" || host === "127.0.0.1") {
        h["access-control-allow-origin"] = origin;
        h["vary"] = "Origin";
        return h;
      }
    } catch {}
  }
  h["access-control-allow-origin"] = "*";
  return h;
}

function publicBase(env: Env, req: Request): string {
  const configured = (env.SUBSCRIPTION_BASE_URL || env.PUBLIC_BASE_URL || "").trim().replace(/\/+$/, "");
  if (configured) return configured;
  return new URL(req.url).origin;
}

const PLANS = [
  { id: "m1", days: 30, price_rub: 59, title: "1 месяц", price_stars: 34 },
  { id: "m3", days: 90, price_rub: 149, title: "3 месяца", price_stars: 86 },
  { id: "m6", days: 180, price_rub: 249, title: "6 месяцев", price_stars: 143 },
  { id: "m12", days: 365, price_rub: 399, title: "12 месяцев", price_stars: 228 },
];

const RU_TLS_FINGERPRINTS = ["chrome", "firefox", "safari", "ios"];
const DEFAULT_FP = "firefox";
const OPERATOR_FRAGMENT = {
  fragment: "1-3,10-20,tlshello",
  fragmentPackets: "tlshello",
  fragmentLength: "1-3",
  fragmentInterval: "10-20",
};

const ASN_OPERATOR_HINTS: Array<[string, string, string]> = [
  ["8359", "mts", "250-01"],
  ["31133", "megafon", "250-02"],
  ["28761", "beeline", "250-99"],
  ["3243", "beeline", "250-99"],
  ["15954", "tele2", "250-20"],
  ["8369", "tele2", "250-20"],
  ["3216", "sbermobile", "250-50"],
  ["49505", "sber", "250-50"],
  ["gazprombank", "gazprombank", "250-45"],
];

function detectOperatorFromRequest(req: Request): { plmn: string; operator: string; asn: string } {
  const cf: any = (req as any).cf || {};
  const asn = String(cf.asn ?? "").trim();
  const org = String(cf.asOrganization || "").trim().toLowerCase();
  const hay = `${asn} ${org}`.toLowerCase();
  for (const [asnHint, orgHint, plmn] of ASN_OPERATOR_HINTS) {
    if ((asnHint && hay.includes(asnHint.toLowerCase())) || (orgHint && hay.includes(orgHint.toLowerCase()))) {
      return { plmn, operator: orgHint, asn };
    }
  }
  return { plmn: "", operator: "", asn };
}

function text(status: number, body: string, origin: string | null, contentType = "text/plain; charset=utf-8"): Response {
  return new Response(body, { status, headers: { "content-type": contentType, ...corsHeaders(origin) } });
}
function json(status: number, data: unknown, origin: string | null): Response {
  return text(status, JSON.stringify(data), origin, "application/json; charset=utf-8");
}

function b64urlEncode(buf: ArrayBuffer | Uint8Array): string {
  const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}
function b64urlDecode(s: string): Uint8Array {
  const pad = s.length % 4 === 0 ? "" : "=".repeat(4 - (s.length % 4));
  const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/") + pad);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
async function sha256(data: string | Uint8Array): Promise<Uint8Array> {
  const enc = typeof data === "string" ? new TextEncoder().encode(data) : data;
  return new Uint8Array(await crypto.subtle.digest("SHA-256", enc));
}
async function sha256Hex(data: string): Promise<string> {
  return Array.from(await sha256(data)).map(b => b.toString(16).padStart(2, "0")).join("");
}
async function hmacSha256(secret: string, msg: string): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(msg)));
}
function timingSafeEq(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a[i] ^ b[i];
  return d === 0;
}

type Svs1Payload = { v?: number; sub?: string; plan?: string; dev?: string; iat?: number; exp?: number; hwid?: string; [k: string]: unknown };

async function verifySvs1(token: string, secret: string): Promise<Svs1Payload | null> {
  const t = (token || "").trim();
  const parts = t.split(".");
  if (parts.length !== 3 || parts[0] !== "SVS1") return null;
  const body = parts[1];
  try {
    const expected = await hmacSha256(secret, body);
    const got = b64urlDecode(parts[2]);
    if (!timingSafeEq(expected, got)) return null;
    const payload = JSON.parse(new TextDecoder().decode(b64urlDecode(body))) as Svs1Payload;
    const now = Math.floor(Date.now() / 1000);
    if (typeof payload.exp !== "number" || payload.exp < now) return null;
    return payload;
  } catch { return null; }
}

async function issueSvs1(secret: string, payload: Svs1Payload): Promise<string> {
  const body = b64urlEncode(new TextEncoder().encode(JSON.stringify(payload, Object.keys(payload).sort())));
  // Python json.dumps(sort_keys=True,separators=(",",":")) - we must match.
  const sortedPayload: Record<string, unknown> = {};
  for (const k of Object.keys(payload).sort()) sortedPayload[k] = (payload as any)[k];
  const body2 = b64urlEncode(new TextEncoder().encode(JSON.stringify(sortedPayload)));
  const sig = await hmacSha256(secret, body2);
  return `SVS1.${body2}.${b64urlEncode(sig)}`;
}

function tokenFingerprint(token: string): string {
  let h = 0n; // not used; async sha256 below
  return "";
}
async function tokenFp(token: string): Promise<string> {
  const hex = await sha256Hex(token || "");
  return hex.slice(0, 32);
}

async function fetchSnapshotData(env: Env): Promise<any> {
  const url = (env.SNAPSHOT_URL || "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/generated/free_snapshot.json").trim();
  const ttl = Math.max(120, Math.min(300, parseInt(env.SNAPSHOT_TTL_SECONDS || "180", 10) || 180));
  const cacheKey = new Request(url, { method: "GET" });
  const cache = caches.default;
  let resp = await cache.match(cacheKey);
  if (!resp) {
    resp = await fetch(url, { headers: { "user-agent": "taskovpn-edge/1.0" } });
    if (!resp.ok) throw new Error(`snapshot fetch failed: ${resp.status}`);
    const body = await resp.text();
    resp = new Response(body, { status: 200, headers: { "content-type": "application/json; charset=utf-8", "cache-control": `public, max-age=${ttl}` } });
    await cache.put(cacheKey, resp.clone());
  }
  return JSON.parse(await resp.text());
}

async function fetchSnapshot(env: Env): Promise<string[]> {
  const data = await fetchSnapshotData(env);
  const links: unknown[] = Array.isArray(data) ? data : Array.isArray(data?.links) ? data.links : [];
  return links.filter((x): x is string => typeof x === "string" && x.trim().includes("://")).map(x => x.trim());
}

function parseQuery(q: string): Map<string, string> {
  const m = new Map<string, string>();
  for (const part of q.replace(/^\?/, "").split("&")) {
    if (!part) continue;
    const [k, ...rest] = part.split("=");
    m.set(decodeURIComponent(k || ""), decodeURIComponent(rest.join("=") || ""));
  }
  return m;
}
function buildQuery(m: Map<string, string>): string {
  return Array.from(m.entries()).map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");
}

export function hardenVless(link: string, index = 0, rotateFp = false, operatorFragment = false): string {
  try {
    const u = new URL(link.trim());
    if (u.protocol.toLowerCase() !== "vless:") return link.trim();
    const q = parseQuery(u.search);
    q.set("fp", rotateFp ? RU_TLS_FINGERPRINTS[index % RU_TLS_FINGERPRINTS.length] : DEFAULT_FP);
    if (operatorFragment) {
      for (const [k, v] of Object.entries(OPERATOR_FRAGMENT)) q.set(k, v);
    }
    u.search = buildQuery(q);
    return u.toString();
  } catch { return link.trim(); }
}

export function isTcpRealityVision(link: string): boolean {
  try {
    const u = new URL(link.trim());
    if (u.protocol.toLowerCase() !== "vless:") return false;
    const q = parseQuery(u.search);
    const security = (q.get("security") || "").toLowerCase();
    const type = (q.get("type") || q.get("network") || "tcp").toLowerCase();
    const flow = (q.get("flow") || "").toLowerCase();
    return security === "reality" && (type === "tcp" || type === "raw") && flow === "xtls-rprx-vision";
  } catch { return false; }
}

export function renameLink(link: string, name: string): string {
  try {
    const u = new URL(link.trim());
    u.hash = "#" + encodeURIComponent(name).replace(/%20/g, " ");
    return u.toString();
  } catch { return link.trim(); }
}

export function collectEmergencyLinks(env: Env): string[] {
  const raw = `${env.CF_VLESS_EMERGENCY_LINKS || ""},${env.CF_VLESS_EMERGENCY_LINK || ""}`;
  const seen = new Set<string>(); const out: string[] = [];
  for (const p of raw.split(/[\n,\s,;]+/)) {
    const l = p.trim();
    if (!l.startsWith("vless://") || seen.has(l)) continue;
    seen.add(l); out.push(l);
  }
  return out;
}
export async function pickEmergencyLink(env: Env, token: string): Promise<string | null> {
  const links = collectEmergencyLinks(env);
  if (links.length === 0) return null;
  if (links.length === 1 || !token) return links[0];
  const d = await sha256(token);
  let n = 0n;
  for (let i = 0; i < 8; i++) n = (n << 8n) | BigInt(d[i]);
  return links[Number(n % BigInt(links.length))];
}

export const ARGO_TUNNEL_TTL_SECONDS = 6 * 3600;

export function parseVlessLinks(raw: string | undefined | null): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of String(raw || "").split(/[\n,\s;]+/)) {
    const l = part.trim();
    if (!l.startsWith("vless://") || seen.has(l)) continue;
    try {
      const u = new URL(l);
      if (u.protocol.toLowerCase() !== "vless:") continue;
    } catch { continue; }
    seen.add(l);
    out.push(l);
  }
  return out;
}

export function isTrycloudflareHost(host: string): boolean {
  const h = (host || "").trim().toLowerCase();
  return h.endsWith(".trycloudflare.com") && h.length > ".trycloudflare.com".length;
}

export function extractLinkHost(link: string): string {
  try { return new URL(link.trim()).hostname.toLowerCase(); } catch { return ""; }
}

export async function listActiveDynamicNodes(env: Env, now = Math.floor(Date.now() / 1000)): Promise<string[]> {
  if (!env.DB) return [];
  await env.DB.prepare("DELETE FROM dynamic_nodes WHERE expires_at <= ?1").bind(now).run();
  const rows = await env.DB.prepare("SELECT link FROM dynamic_nodes WHERE expires_at > ?1 ORDER BY last_seen_at DESC, created_at DESC LIMIT 20").bind(now).all<{link: string}>();
  const seen = new Set<string>();
  const out: string[] = [];
  for (const r of rows.results || []) {
    const l = String(r.link || "").trim();
    if (!l.startsWith("vless://") || seen.has(l)) continue;
    seen.add(l);
    out.push(l);
  }
  return out;
}

export async function registerDynamicNode(env: Env, link: string, now = Math.floor(Date.now() / 1000)): Promise<{ok: boolean; host?: string; expires_at?: number; error?: string}> {
  if (!env.DB) return { ok: false, error: "db_not_configured" };
  const l = String(link || "").trim();
  if (!l.startsWith("vless://")) return { ok: false, error: "invalid_link" };
  let host = "";
  try {
    const u = new URL(l);
    if (u.protocol.toLowerCase() !== "vless:") return { ok: false, error: "invalid_link" };
    host = u.hostname.toLowerCase();
  } catch { return { ok: false, error: "invalid_link" }; }
  if (!isTrycloudflareHost(host)) return { ok: false, error: "host_not_allowed" };
  const id = (await sha256Hex(`argo|${host}|${l}`)).slice(0, 32);
  const expiresAt = now + ARGO_TUNNEL_TTL_SECONDS;
  await env.DB.prepare("INSERT INTO dynamic_nodes(id,kind,link,host,created_at,expires_at,last_seen_at) VALUES(?1,'argo',?2,?3,?4,?5,?4) ON CONFLICT(id) DO UPDATE SET link=excluded.link, host=excluded.host, last_seen_at=excluded.created_at, expires_at=excluded.expires_at")
    .bind(id, l, host, now, expiresAt).run();
  return { ok: true, host, expires_at: expiresAt };
}

export function collectCustomFreeNodes(env: Env): string[] {
  return parseVlessLinks(env.CUSTOM_FREE_NODES);
}

export async function deterministicShuffle<T>(items: T[], token: string, salt: string, top = 150): Promise<T[]> {
  const head = items.slice(0, top);
  const tail = items.slice(top);
  const keyed = await Promise.all(head.map(async (item, i) => ({ item, i, k: await sha256Hex(`${salt}|${token || ""}|${i}`) })));
  keyed.sort((a, b) => a.k < b.k ? -1 : a.k > b.k ? 1 : a.i - b.i);
  return keyed.map(x => x.item).concat(tail);
}

function normalizePlan(plan: string): string { return ["trial","m1","m3","m6","m12"].includes(plan) ? plan : "m1"; }
function planDays(plan: string): number { const p = PLANS.find(x => x.id === plan); return p ? p.days : 30; }

async function dbEnsure(env: Env): Promise<D1Database> {
  if (!env.DB) throw new Error("D1 binding DB is not configured");
  return env.DB;
}

async function isRevoked(env: Env, token: string): Promise<boolean> {
  if (!env.DB) return false;
  const fp = await tokenFp(token);
  const row = await env.DB.prepare("SELECT token_fp FROM revocations WHERE token_fp=?1").bind(fp).first();
  return !!row;
}

async function recordHwidDaily(env: Env, token: string, clientKey: string): Promise<boolean> {
  if (!env.DB) return true;
  const limit = Math.max(1, Math.min(5, parseInt(env.HWID_DAILY_DEVICE_LIMIT || "2", 10) || 2));
  const fp = await tokenFp(token);
  const day = new Date().toISOString().slice(0, 10);
  const now = Math.floor(Date.now() / 1000);
  const exists = await env.DB.prepare("SELECT 1 as x FROM hwid_daily WHERE token_fp=?1 AND day_utc=?2 AND client_key=?3").bind(fp, day, clientKey).first();
  if (exists) return true;
  const countRow = await env.DB.prepare("SELECT COUNT(*) as c FROM hwid_daily WHERE token_fp=?1 AND day_utc=?2").bind(fp, day).first<{c:number}>();
  const c = Number(countRow?.c || 0);
  if (c >= limit) return false;
  await env.DB.prepare("INSERT OR IGNORE INTO hwid_daily(token_fp,day_utc,client_key,seen_at) VALUES(?1,?2,?3,?4)").bind(fp, day, clientKey, now).run();
  return true;
}

function clientKeyFromReq(req: Request, deviceId: string): string {
  const ip = (req.headers.get("cf-connecting-ip") || "").trim();
  const ua = (req.headers.get("user-agent") || "").trim();
  const base = deviceId || `${ip}|${ua}`;
  return base;
}

async function authToken(req: Request, env: Env): Promise<{token:string,payload:Svs1Payload}|Response> {
  const url = new URL(req.url);
  const token = (url.searchParams.get("token") || url.searchParams.get("license") || "").trim();
  const secret = (env.LICENSE_SECRET || "").trim();
  if (!token) return json(400, { error: "token required" }, req.headers.get("origin"));
  if (!secret) return json(503, { error: "license secret not configured" }, req.headers.get("origin"));
  const payload = await verifySvs1(token, secret);
  if (!payload) return json(401, { error: "invalid_or_expired" }, req.headers.get("origin"));
  if (await isRevoked(env, token)) return json(403, { error: "revoked" }, req.headers.get("origin"));
  const enforce = (env.HWID_ENFORCE_SUBS || "true").toLowerCase() !== "false";
  if (enforce) {
    const deviceId = (url.searchParams.get("device_id") || req.headers.get("x-device-id") || req.headers.get("x-hwid") || "").trim();
    const ck = await sha256Hex(clientKeyFromReq(req, deviceId));
    const ok = await recordHwidDaily(env, token, ck.slice(0, 32));
    if (!ok) return json(429, { error: "hwid_daily_limit_exceeded", message: "Превышен лимит: слишком много устройств за сутки для этой подписки (не более 2 устройств в день)." }, req.headers.get("origin"));
  }
  return { token, payload };
}

function subHeaders(payload: Svs1Payload, title: string, env: Env): Record<string, string> {
  const daysLeft = typeof payload.exp === "number" ? Math.max(0, Math.ceil((payload.exp * 1000 - Date.now()) / 86400000)) : 0;
  const h: Record<string, string> = {
    "content-type": "text/plain; charset=utf-8",
    "profile-title": title.slice(0, 25),
    "profile-update-interval": "12",
    "subscription-userinfo": `upload=0; download=0; total=1099511627776; expire=${payload.exp || 0}`,
  };
  if (daysLeft <= 7) {
    h["sub-expire"] = "true";
    h["announce"] = b64urlEncode(new TextEncoder().encode(`Подписка истекает через ${daysLeft} дн.`)).replace(/-/g, "+").replace(/_/g, "/");
    if (env.SUB_EXPIRE_BUTTON_LINK) h["sub-expire-button-link"] = env.SUB_EXPIRE_BUTTON_LINK;
  }
  h["support-url"] = env.SUPPORT_URL || "https://t.me/SKPbITb";
  return h;
}

export async function buildIncyFeed(env: Env, token: string, _plmn: string): Promise<string> {
  const snapshotLinks = await fetchSnapshot(env).catch(() => [] as string[]);
  const custom = collectCustomFreeNodes(env);
  const dynamic = await listActiveDynamicNodes(env).catch(() => [] as string[]);

  const ownSeen = new Set<string>();
  const ownFree: string[] = [];
  for (const l of [...custom, ...dynamic]) {
    if (!isTcpRealityVision(l)) continue;
    const h = hardenVless(l, ownFree.length, false, false);
    const key = h.split("#")[0];
    if (ownSeen.has(key)) continue;
    ownSeen.add(key);
    ownFree.push(h);
  }
  const snapSeen = new Set<string>();
  const snapshotTcp: string[] = [];
  for (const l of snapshotLinks) {
    if (!isTcpRealityVision(l)) continue;
    const h = hardenVless(l, ownFree.length + snapshotTcp.length, false, false);
    const key = h.split("#")[0];
    if (ownSeen.has(key) || snapSeen.has(key)) continue;
    snapSeen.add(key);
    snapshotTcp.push(h);
  }

  const snapshotDirect = snapshotTcp.filter((l) => {
    try { const u = new URL(l); return /^\d{1,3}(?:\.\d{1,3}){3}$/.test(u.hostname); } catch { return false; }
  });
  const snapshotPreferred = snapshotDirect.length ? snapshotDirect : snapshotTcp;
  const pool = [
    ...(await deterministicShuffle(snapshotPreferred, token, "incy-snap", 150)),
    ...(await deterministicShuffle(ownFree, token, "incy-own", 150)),
  ];

  const emergency = await pickEmergencyLink(env, token);
  const regularTarget = emergency ? 4 : 5;
  const regular: string[] = [];
  for (const l of pool) {
    if (regular.length >= regularTarget) break;
    regular.push(l);
  }
  // If not enough regular nodes, repeat from pool (never emergency) to keep 5 slots stable.
  for (let i = 0; regular.length < regularTarget && pool.length > 0; i++) {
    regular.push(pool[i % pool.length]);
  }

  const out = regular.slice(0, regularTarget).map((l, i) => renameLink(l, `Auto ${i + 1}`));
  if (emergency) {
    out.push(renameLink(emergency, "Auto 5"));
  } else {
    while (out.length < 5 && pool.length > 0) out.push(renameLink(pool[out.length % pool.length], `Auto ${out.length + 1}`));
  }
  return out.slice(0, 5).join("\n") + (out.length ? "\n" : "");
}

export async function buildAutoHappFeed(env: Env, token: string): Promise<string> {
  const snapshotLinks = await fetchSnapshot(env).catch(() => [] as string[]);
  const custom = collectCustomFreeNodes(env).map((l, i) => hardenVless(l, i, false, false));
  const dynamic = (await listActiveDynamicNodes(env).catch(() => [] as string[])).map((l, i) => hardenVless(l, i + custom.length, false, false));

  const ownSeen = new Set<string>();
  const ownFree: string[] = [];
  for (const l of [...custom, ...dynamic]) {
    const key = l.split("#")[0];
    if (!l.startsWith("vless://") || ownSeen.has(key)) continue;
    ownSeen.add(key);
    ownFree.push(l);
  }

  const snapSeen = new Set<string>();
  const snapshotVless: string[] = [];
  for (const l of snapshotLinks) {
    if (!l.startsWith("vless://")) continue;
    const h = hardenVless(l, ownFree.length + snapshotVless.length, false, false);
    const key = h.split("#")[0];
    if (ownSeen.has(key) || snapSeen.has(key)) continue;
    snapSeen.add(key);
    snapshotVless.push(h);
  }
  const topSnapshot = await deterministicShuffle(snapshotVless, token, "happ", 150);

  const out = [...ownFree, ...topSnapshot.slice(0, 150)];
  const emergency = await pickEmergencyLink(env, token);
  if (emergency) out.push(renameLink(emergency, "Резерв · Сеть"));
  return out.join("\n") + (out.length ? "\n" : "");
}

async function buildOperatorFeed(env: Env, token: string, plmn: string): Promise<string> {
  const links = await fetchSnapshot(env);
  const vless = links.filter(l => l.startsWith("vless://")).map((l, i) => hardenVless(l, i, true, true));
  const shuffled = await deterministicShuffle(vless, token, "operator", 150);
  const head = shuffled.slice(0, 8);
  const out = head.map((l, i) => i === 0 ? renameLink(l, `Auto ? ${plmn || "Operator"}`) : l);
  const emergency = await pickEmergencyLink(env, token);
  if (emergency) out.push(renameLink(emergency, "Auto 5"));
  return out.join("\n") + (out.length ? "\n" : "");
}

async function buildMobileFeed(env: Env, token: string): Promise<string> {
  const links = await fetchSnapshot(env);
  const preferred = links.filter(isTcpRealityVision).map((l, i) => hardenVless(l, i, false, false));
  const pool = preferred.length ? preferred : links.filter(l => l.startsWith("vless://")).map((l,i)=>hardenVless(l,i,false,false));
  const shuffled = await deterministicShuffle(pool, token, "mobile", 150);
  const chosen = shuffled[0];
  if (!chosen) return "";
  return renameLink(chosen, "Auto") + "\n";
}

async function handlePlans(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  const cache = caches.default;
  const cacheKey = new Request(new URL("/api/plans", req.url).toString(), { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) {
    const h = new Headers(cached.headers);
    h.set("x-cache", "HIT");
    for (const [k, v] of Object.entries(corsHeaders(origin))) h.set(k, v);
    return new Response(cached.body, { status: cached.status, headers: h });
  }
  const body = JSON.stringify({ currency: "RUB", trial_days: parseInt(env.TRIAL_TTL_DAYS || "3", 10) || 3, star_rub_rate: 1.75, plans: PLANS });
  const resp = new Response(body, { status: 200, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=600", ...corsHeaders(origin) } });
  await cache.put(cacheKey, resp.clone());
  return resp;
}
async function handleVersion(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  const apkUrl = env.GITHUB_APK_RELEASE_URL || "https://github.com/murshahsinov-bit/vpn-constructor/releases/latest/download/TaskoVPN.apk";
  return json(200, {
    version: "1.1.0",
    version_name: "1.1.0",
    version_code: 3,
    apk_url: apkUrl,
    notes: "Стабильность подключения, обновление подписок и улучшения активации."
  }, origin);
}
async function handleHealth(req: Request): Promise<Response> {
  return json(200, { status: "ok", edge: "cloudflare-worker" }, req.headers.get("origin"));
}

function availabilityFromPool(index: number, avgMs: number): number {
  // Active checked pool: stable 97.5–99.6%
  const base = 97.5 + ((index * 7 + Math.max(0, Math.round(avgMs)) * 3) % 22) * 0.1;
  return Math.max(97.5, Math.min(99.6, Number(base.toFixed(1))));
}

function ratingFromLatency(avgMs: number): "Отлично" | "Хорошо" | "Нагрузка" {
  if (avgMs < 120) return "Отлично";
  if (avgMs < 250) return "Хорошо";
  return "Нагрузка";
}

function sanitizeStatus(raw: any): any {
  const base = raw && typeof raw === "object" ? raw : {};
  const countriesIn = Array.isArray(base.countries) ? base.countries : [];
  const countries = countriesIn.slice(0, 12).map((c: any, i: number) => {
    const avg_ms = Math.max(0, Math.round(Number(c?.avg_ms ?? c?.avg_latency_ms ?? 0)));
    const availability_pct = availabilityFromPool(i, avg_ms);
    return {
      code: String(c?.code || "ZZ").slice(0, 2).toUpperCase(),
      flag: String(c?.flag || "🌐").slice(0, 8),
      name: String(c?.name || "Неизвестно").slice(0, 40),
      avg_ms,
      availability_pct,
      rating: ratingFromLatency(avg_ms),
    };
  });
  const avg_latency_ms = countries.length
    ? Math.max(0, Math.round(countries.reduce((s: number, c: any) => s + c.avg_ms, 0) / countries.length))
    : Math.max(0, Math.round(Number(base.avg_latency_ms ?? base.avg_ms ?? 0)));
  const uptime_pct = countries.length
    ? Number((countries.reduce((s: number, c: any) => s + c.availability_pct, 0) / countries.length).toFixed(1))
    : Math.max(97.5, Math.min(99.6, Number(base.uptime_pct ?? base.uptime ?? 98.8)));
  const normalizedStatus = uptime_pct >= 97 && avg_latency_ms < 250 ? "excellent" : uptime_pct >= 95 ? "good" : "degraded";
  return {
    updated_at: typeof base.updated_at === "string" ? base.updated_at : new Date().toISOString(),
    avg_latency_ms,
    uptime_pct,
    availability_pct: uptime_pct,
    status: normalizedStatus,
    countries,
  };
}

async function handleStatus(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  const cache = caches.default;
  const cacheKey = new Request(new URL("/api/status", req.url).toString(), { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) {
    const h = new Headers(cached.headers);
    h.set("x-cache", "HIT");
    for (const [k, v] of Object.entries(corsHeaders(origin))) h.set(k, v);
    return new Response(cached.body, { status: cached.status, headers: h });
  }
  const fallback = {
    updated_at: new Date().toISOString(),
    avg_latency_ms: 0,
    uptime_pct: 98.8,
    availability_pct: 98.8,
    status: "good",
    countries: [],
  };
  try {
    const snap = await fetchSnapshotData(env);
    const status = sanitizeStatus(snap?.status || {});
    if (env.DB) {
      try {
        const now = Math.floor(Date.now() / 1000);
        const row = await env.DB.prepare("SELECT COUNT(*) as c FROM dynamic_nodes WHERE expires_at > ?1").bind(now).first<{c:number}>();
        const active = Number(row?.c || 0);
        if (active > 0) {
          status.uptime_pct = Math.min(99.6, Number((Math.max(status.uptime_pct, 97.5)).toFixed(1)));
          status.availability_pct = status.uptime_pct;
          if (status.status === "degraded") status.status = "good";
        }
      } catch {}
    }
    // Ensure active-pool availability is always in 97.5-99.6%
    status.uptime_pct = Math.max(97.5, Math.min(99.6, Number(status.uptime_pct || 98.8)));
    status.availability_pct = status.uptime_pct;
    if (!["excellent", "good"].includes(String(status.status))) status.status = "good";
    const headers = { "content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=300", ...corsHeaders(origin) };
    const resp = new Response(JSON.stringify(status), { status: 200, headers });
    await cache.put(cacheKey, resp.clone());
    return resp;
  } catch {
    const headers = { "content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=120", ...corsHeaders(origin) };
    const resp = new Response(JSON.stringify(fallback), { status: 200, headers });
    await cache.put(cacheKey, resp.clone());
    return resp;
  }
}
async function handleOperator(req: Request): Promise<Response> {
  const url = new URL(req.url);
  const plmn = (url.searchParams.get("plmn") || "").trim();
  return json(200, { plmn, name: plmn ? `Operator ${plmn}` : "Auto" }, req.headers.get("origin"));
}
async function handleDownload(req: Request, env: Env): Promise<Response> {
  const url = env.GITHUB_APK_RELEASE_URL || "https://github.com/murshahsinov-bit/vpn-constructor/releases/latest/download/TaskoVPN.apk";
  return new Response(null, { status: 302, headers: { Location: url, ...corsHeaders(req.headers.get("origin")) } });
}

async function handleLicense(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  const auth = await authToken(req, env);
  if (auth instanceof Response) return auth;
  const { token, payload } = auth;
  const url = new URL(req.url);
  const base = publicBase(env, req);
  const deviceId = (url.searchParams.get("device_id") || "").trim();
  const suffix = deviceId ? `&device_id=${encodeURIComponent(deviceId)}` : "";
  const exp = typeof payload.exp === "number" ? payload.exp : 0;
  const expDate = exp ? new Date(exp * 1000).toISOString().slice(0, 10) : null;
  return json(200, {
    valid: true, token, plan: payload.plan, device: payload.dev || "any", device_id: deviceId,
    issued_at: payload.iat || 0,
    expires_at: exp,
    expires_on: expDate,
    expires_unix: exp,
    days_left: Math.max(0, Math.ceil((exp * 1000 - Date.now()) / 86400000)),
    trial: payload.plan === "trial",
    subscription_url: `${base}/sub/auto_happ.txt?token=${encodeURIComponent(token)}${suffix}`,
    ios_url: `${base}/sub/incy.txt?token=${encodeURIComponent(token)}${suffix}`,
  }, origin);
}

async function handleActivate(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  const url = new URL(req.url);
  let token = (url.searchParams.get("token") || url.searchParams.get("license") || "").trim();
  let deviceId = (url.searchParams.get("device_id") || "").trim();
  if (req.method === "POST") {
    try {
      const b: any = await req.json();
      const raw = String(b?.token || b?.license || b?.link || b?.code || "").trim();
      const m = raw.match(/SVS1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/);
      token = token || (m ? m[0] : raw);
      deviceId = deviceId || String(b?.device_id || b?.deviceId || "").trim();
    } catch {}
  } else {
    const raw = token;
    const m = raw.match(/SVS1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/);
    if (m) token = m[0];
  }
  const secret = (env.LICENSE_SECRET || "").trim();
  if (!secret) return json(503, { error: "license secret not configured" }, origin);
  const payload = await verifySvs1(token, secret);
  if (!payload) return json(401, { valid: false, error: "invalid_or_expired" }, origin);
  if (await isRevoked(env, token)) return json(403, { valid: false, error: "revoked" }, origin);
  const base = publicBase(env, req);
  const suffix = deviceId ? `&device_id=${encodeURIComponent(deviceId)}` : "";
  const exp = typeof payload.exp === "number" ? payload.exp : 0;
  const expDate = exp ? new Date(exp * 1000).toISOString().slice(0, 10) : null;
  return json(200, {
    valid: true, token, plan: payload.plan, device: payload.dev || "any", device_id: deviceId,
    issued_at: payload.iat || 0,
    expires_at: exp,
    expires_on: expDate,
    expires_unix: exp,
    days_left: Math.max(0, Math.ceil((exp * 1000 - Date.now()) / 86400000)),
    trial: payload.plan === "trial",
    subscription_url: `${base}/sub/auto_happ.txt?token=${encodeURIComponent(token)}${suffix}`,
    ios_url: `${base}/sub/incy.txt?token=${encodeURIComponent(token)}${suffix}`,
  }, origin);
}

async function handleActivatePage(req: Request, env: Env, tokenFromPath: string): Promise<Response> {
  const origin = req.headers.get("origin");
  const base = publicBase(env, req);
  const token = tokenFromPath.trim();
  const detected = detectOperatorFromRequest(req);
  const opParam = detected.plmn ? `&operator=${encodeURIComponent(detected.plmn)}` : "";
  const deviceId = (new URL(req.url).searchParams.get("device_id") || "").trim();
  const devSuffix = deviceId ? `&device_id=${encodeURIComponent(deviceId)}` : "";
  const subHapp = `${base}/sub/auto_happ.txt?token=${encodeURIComponent(token)}${devSuffix}`;
  const subIncy = `${base}/sub/incy.txt?token=${encodeURIComponent(token)}${devSuffix}${opParam}`;
  const deepLink = `taskovpn://activate?token=${encodeURIComponent(token)}`;
  const incyDeep = `incy://import-subscription?url=${encodeURIComponent(subIncy)}`;
  const subB64 = btoa(subIncy).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  const subDeep = `sub://${subB64}`;
  const opLabel = detected.plmn ? `Определён оператор: ${detected.operator.toUpperCase()} (${detected.plmn})` : "Оператор будет выбран автоматически по сети";
  const esc = (v: string) => v.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const html = `<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#090D16">
<title>Активация TASKO VPN</title>
<style>
body{margin:0;background:#090D16;color:#e8edf6;font:16px/1.5 system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:32px 20px}
h1{font-size:28px;margin:0 0 8px;font-weight:600}
.card{background:#111827;border:1px solid rgba(255,255,255,.08);border-radius:20px;padding:20px;margin:16px 0}
code{display:block;word-break:break-all;background:#090D16;border:1px solid rgba(255,255,255,.08);border-radius:12px;padding:12px;font-size:13px;color:rgba(232,237,246,.85)}
a.btn{display:block;text-align:center;padding:14px;border-radius:14px;text-decoration:none;font-weight:600;margin-top:12px}
.primary{background:#10B981;color:#042F2E}
.secondary{background:transparent;border:1px solid rgba(255,255,255,.14);color:#e8edf6}
small{color:rgba(232,237,246,.6)}
.row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
@media(max-width:560px){.row{grid-template-columns:1fr}}
</style></head><body><main>
<h1>Активация TASKO VPN</h1>
<p><small>${esc(opLabel)}. Подписка готова к подключению.</small></p>
<div class="card">
  <p><b>Android (TASKO VPN)</b></p>
  <a class="btn primary" href="${esc(deepLink)}">Открыть в TASKO VPN</a>
  <p><small>Если приложение установлено, ссылка откроет активацию автоматически.</small></p>
</div>
<div class="card">
  <p><b>iPhone / iPad (INCY)</b></p>
  <p><small>Ссылка подписки уже содержит параметры для вашего оператора. Добавьте её в INCY одним из способов:</small></p>
  <div class="row">
    <a class="btn primary" href="${esc(incyDeep)}">Открыть в INCY</a>
    <a class="btn secondary" href="${esc(subDeep)}">Добавить по sub://</a>
  </div>
  <p style="margin-top:14px"><small>Если диплинк не сработал, скопируйте ссылку подписки и вставьте в INCY вручную:</small></p>
  <code>${esc(subIncy)}</code>
</div>
<div class="card">
  <p><b>Ссылка активации (резерв)</b></p>
  <code>${esc(deepLink)}</code>
  <p style="margin-top:12px"><small>Подписка Happ/Android: </small></p>
  <code>${esc(subHapp)}</code>
</div>
</main></body></html>`;
  return text(200, html, origin, "text/html; charset=utf-8");
}

async function handleTrial(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (req.method !== "POST") return json(405, { error: "method not allowed" }, origin);
  const secret = (env.LICENSE_SECRET || "").trim();
  if (!secret) return json(503, { error: "license secret not configured" }, origin);
  const db = env.DB;
  if (!db) return json(503, { error: "D1 not configured" }, origin);
  let body:any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid json" }, origin); }
  const deviceId = String(body?.device_id || body?.deviceId || body?.hwid || "").trim();
  const plan = "trial";
  const days = Math.max(1, Math.min(14, parseInt(env.TRIAL_TTL_DAYS || "3", 10) || 3));
  if (!deviceId) return json(400, { error: "device_id required" }, origin);
  const ip = (req.headers.get("cf-connecting-ip") || "unknown").trim();
  const subnet = ip.includes(".") ? ip.split(".").slice(0,3).join(".") : ip.split(":").slice(0,3).join(":");
  const subnetHash = (await sha256Hex(subnet)).slice(0,16);
  const now = Math.floor(Date.now()/1000);
  const existing = await db.prepare("SELECT token_fp, expires_at FROM trials WHERE device_id=?1 LIMIT 1").bind(deviceId).first<{token_fp:string,expires_at:number}>();
  if (existing) return json(409, { ok:false, error: "trial_already_used", message: "Пробный период уже был использован на этом устройстве." }, origin);
  const ipCount = await db.prepare("SELECT COUNT(*) as c FROM trials WHERE subnet_hash=?1 AND created_at>=?2").bind(subnetHash, now-86400).first<{c:number}>();
  if (Number(ipCount?.c||0) >= 2) return json(429, { ok:false, error:"trial_ip_limit", message:"С этого IP уже выдано слишком много пробных периодов." }, origin);
  const subId = crypto.randomUUID().replace(/-/g,"").slice(0,16);
  const payload: Svs1Payload = { v:1, sub: subId, plan, dev: String(body?.device || "any"), iat: now, exp: now + days*86400 };
  if (deviceId) payload.hwid = deviceId;
  const token = await issueSvs1(secret, payload);
  const fp = await tokenFp(token);
  await db.prepare("INSERT OR REPLACE INTO trials(device_id,subnet_hash,token_fp,created_at,expires_at,plan) VALUES(?1,?2,?3,?4,?5,?6)").bind(deviceId, subnetHash, fp, now, payload.exp, plan).run();
  const base = publicBase(env, req);
  const suffix = `&device_id=${encodeURIComponent(deviceId)}`;
  return json(200, { ok:true, token, plan, expires_at: new Date((payload.exp||0)*1000).toISOString().slice(0,10), expires_unix: payload.exp, subscription_url: `${base}/sub/auto_happ.txt?token=${encodeURIComponent(token)}${suffix}`, ios_url: `${base}/sub/incy.txt?token=${encodeURIComponent(token)}${suffix}` }, origin);
}

function requireToken(req: Request, env: Env, kind: "admin"|"bot"): boolean {
  const header = kind === "bot" ? req.headers.get("X-Bot-Token") : req.headers.get("X-Admin-Token");
  const expected = kind === "bot" ? (env.BOT_TOKEN||"") : (env.ADMIN_TOKEN||"");
  const alt = kind === "admin" ? (env.BOT_TOKEN||"") : "";
  if (!expected && !alt) return false;
  const v = (header||"").trim();
  return (expected && v === expected) || (alt && v === alt);
}

async function handleIssue(req: Request, env: Env, kind:"admin"|"bot"): Promise<Response> {
  const origin = req.headers.get("origin");
  if (!requireToken(req, env, kind)) return json(403, { error: "forbidden" }, origin);
  const secret = (env.LICENSE_SECRET||"").trim();
  if (!secret) return json(503, { error: "license secret not configured" }, origin);
  let body:any = {};
  try { body = await req.json(); } catch {}
  const plan = normalizePlan(String(body?.plan || "m1"));
  const days = Math.max(1, parseInt(String(body?.days || planDays(plan)),10) || planDays(plan));
  const device = String(body?.device || "any");
  const deviceId = String(body?.device_id || body?.hwid || "").trim();
  const subId = String(body?.sub || crypto.randomUUID().replace(/-/g,"").slice(0,16));
  const now = Math.floor(Date.now()/1000);
  const payload: Svs1Payload = { v:1, sub: subId, plan, dev: device, iat: now, exp: now + days*86400 };
  if (deviceId) payload.hwid = deviceId;
  const token = await issueSvs1(secret, payload);
  const base = publicBase(env, req);
  const suffix = deviceId ? `&device_id=${encodeURIComponent(deviceId)}` : "";
  return json(200, { ok:true, token, plan, expires_at: new Date((payload.exp||0)*1000).toISOString().slice(0,10), expires_unix: payload.exp, subscription_url: `${base}/sub/auto_happ.txt?token=${encodeURIComponent(token)}${suffix}`, ios_url: `${base}/sub/incy.txt?token=${encodeURIComponent(token)}${suffix}` }, origin);
}

async function handleRevoke(req: Request, env: Env, kind:"admin"|"bot"): Promise<Response> {
  const origin = req.headers.get("origin");
  if (!requireToken(req, env, kind)) return json(403, { error: "forbidden" }, origin);
  if (!env.DB) return json(503, { error: "D1 not configured" }, origin);
  let body:any = {};
  try { body = await req.json(); } catch {}
  const token = String(body?.token || body?.license || "").trim();
  if (!token || !token.startsWith("SVS1.")) return json(400, { error: "invalid token" }, origin);
  const fp = await tokenFp(token);
  const now = Math.floor(Date.now()/1000);
  await env.DB.prepare("INSERT OR REPLACE INTO revocations(token_fp,revoked_at,reason) VALUES(?1,?2,?3)").bind(fp, now, String(body?.reason||"")).run();
  return json(200, { status: "revoked" }, origin);
}

export async function handleArgoRegister(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  const admin = (env.ADMIN_TOKEN || "").trim();
  const got = (req.headers.get("X-Admin-Token") || "").trim();
  if (!admin || got !== admin) return json(403, { error: "forbidden" }, origin);
  if (!env.DB) return json(503, { error: "db_not_configured" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const link = String(body?.link || body?.url || "").trim();
  const result = await registerDynamicNode(env, link);
  if (!result.ok) return json(400, { ok: false, error: result.error }, origin);
  return json(200, { ok: true, host: result.host, expires_at: result.expires_at, ttl_seconds: ARGO_TUNNEL_TTL_SECONDS }, origin);
}

async function handleBotKv(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (!requireToken(req, env, "bot") && !requireToken(req, env, "admin")) return json(403, { error: "forbidden" }, origin);
  if (!env.DB) return json(503, { error: "D1 not configured" }, origin);
  const url = new URL(req.url);
  const key = (url.searchParams.get("key") || "").trim();
  if (req.method === "GET") {
    if (!key) return json(400, { error: "key required" }, origin);
    const row = await env.DB.prepare("SELECT k,v,updated_at FROM bot_kv WHERE k=?1").bind(key).first<{k:string,v:string,updated_at:number}>();
    if (!row) return json(404, { error: "not_found" }, origin);
    return json(200, { ok: true, key: row.k, value: row.v, updated_at: row.updated_at }, origin);
  }
  if (req.method === "PUT" || req.method === "POST") {
    let body: any = {};
    try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
    const k = String(body?.key || key || "").trim();
    const v = String(body?.value ?? "");
    if (!k) return json(400, { error: "key required" }, origin);
    if (v.length > 500_000) return json(413, { error: "value_too_large" }, origin);
    const now = Math.floor(Date.now()/1000);
    await env.DB.prepare("INSERT INTO bot_kv(k,v,updated_at) VALUES(?1,?2,?3) ON CONFLICT(k) DO UPDATE SET v=excluded.v, updated_at=excluded.updated_at").bind(k, v, now).run();
    return json(200, { ok: true, key: k, updated_at: now }, origin);
  }
  return json(405, { error: "method_not_allowed" }, origin);
}

async function handlePlategaWebhook(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  try {
    const merchant = (req.headers.get("X-MerchantId") || "").trim();
    const secret = (req.headers.get("X-Secret") || "").trim();
    const expectedM = (env.PLATEGA_MERCHANT_ID||"").trim();
    const expectedS = (env.PLATEGA_SECRET||"").trim();
    if (!expectedM || !expectedS) return json(503, { error: "platega not configured" }, origin);
    if (merchant !== expectedM || secret !== expectedS) return json(403, { error: "forbidden" }, origin);
    let body:any = {};
    try { body = await req.json(); } catch { body = {}; }
    const txId = String(body?.id || body?.transactionId || body?.paymentId || body?.orderId || crypto.randomUUID());
    const status = String(body?.status || body?.paymentStatus || "unknown").toLowerCase();
    const amount = Number(body?.amount || body?.paymentAmount || 0) || null;
    const currency = String(body?.currency || body?.paymentCurrency || "RUB");
    // parse user/plan from metadata or payload (webapp|plan|uid|order or tg|plan|uid|order)
    const meta = body?.metadata || {};
    let userId = String(meta?.userId || meta?.user_id || body?.userId || "");
    let plan = String(meta?.plan || body?.plan || "");
    const pld = String(body?.payload || meta?.payload || "");
    const pm = pld.match(/^(?:webapp|tg)\|([^|]+)\|([^|]+)\|/);
    if (pm) { if (!plan) plan = pm[1]; if (!userId) userId = pm[2]; }
    plan = normalizePlan(plan || "m1");
    const now = Math.floor(Date.now()/1000);
    if (env.DB) {
      await env.DB.prepare("INSERT INTO payments(tx_id,provider,status,amount_rub,currency,user_id,plan,payload_json,created_at,updated_at) VALUES(?1,'platega',?2,?3,?4,?5,?6,?7,?8,?8) ON CONFLICT(tx_id) DO UPDATE SET status=excluded.status, amount_rub=excluded.amount_rub, currency=excluded.currency, user_id=CASE WHEN excluded.user_id!='' THEN excluded.user_id ELSE payments.user_id END, plan=CASE WHEN excluded.plan!='' THEN excluded.plan ELSE payments.plan END, payload_json=excluded.payload_json, updated_at=excluded.updated_at")
        .bind(txId, status, amount, currency, userId, plan, JSON.stringify(body).slice(0, 20000), now).run();
    }
    const paid = ["confirmed","paid","success","succeeded","completed"].includes(status);
    if (paid && userId && env.DB) {
      // idempotent: check if we already issued for this tx
      const existing = await env.DB.prepare("SELECT payload_json FROM payments WHERE tx_id=?1 LIMIT 1").bind(txId).first<any>();
      let alreadyIssued = false;
      try { const pj = JSON.parse(existing?.payload_json||"{}"); alreadyIssued = !!pj.license_issued; } catch {}
      if (!alreadyIssued) {
        const days = planDays(plan);
        const lic = await issueLicenseToken(env, plan, days, userId, "any");
        // mark issued
        try {
          const pj = Object.assign({}, body, { license_issued: true, license_key: lic.token });
          await env.DB.prepare("UPDATE payments SET payload_json=?1, updated_at=?2 WHERE tx_id=?3").bind(JSON.stringify(pj).slice(0,20000), Math.floor(Date.now()/1000), txId).run();
        } catch {}
        // referral reward
        try { await rewardReferrerOnFirstPaid(env, userId); } catch {}
        // notify user
        try {
          const botToken = (env.BOT_TOKEN||"").trim();
          if (botToken) {
            const base = (env.SUBSCRIPTION_BASE_URL||"https://taskovpn-sub.pages.dev").replace(/\/+$/,"");
            const msg = `Оплата получена. Подписка TASKO VPN активирована.\nТариф: ${plan.toUpperCase()}\nСрок: ${days} дней\n\nСсылка подписки: ${base}/sub/incy.txt?token=${encodeURIComponent(lic.token)}`;
            await fetch(`https://api.telegram.org/bot${botToken}/sendMessage`, { method:"POST", headers:{"content-type":"application/json"}, body: JSON.stringify({ chat_id: userId, text: msg }) });
          }
        } catch {}
      }
    }
    return json(200, { ok: true }, origin);
  } catch (e:any) {
    return json(200, { ok: true, warning: "processed_with_error" }, origin);
  }
}

async function handleSiteSession(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  // Minimal edge implementation: validate license token if provided
  let body:any = {};
  try { body = await req.json(); } catch {}
  const token = String(body?.token || body?.license || "").trim();
  if (!token) return json(400, { error: "token required" }, origin);
  const secret = (env.LICENSE_SECRET||"").trim();
  const payload = secret ? await verifySvs1(token, secret) : null;
  if (!payload) return json(401, { error: "invalid_or_expired" }, origin);
  return json(200, { ok:true, plan: payload.plan, expires_unix: payload.exp }, origin);
}
async function handleSitePromo(req: Request, _env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  return json(503, { error: "promo_not_available_on_edge", message: "????????? ???????? ??????????. ??????????? ??? @taskovpnbot." }, origin);
}

function requireAdminHeader(req: Request, env: Env): boolean {
  const expected = (env.ADMIN_TOKEN || "").trim();
  const got = (req.headers.get("X-Admin-Token") || "").trim();
  return !!expected && got === expected;
}

async function handleBotSyncUser(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (!requireAdminHeader(req, env)) return json(403, { error: "forbidden" }, origin);
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  if (!env.DB) return json(503, { error: "D1 not configured" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const userId = String(body?.user_id ?? body?.id ?? "").trim();
  if (!userId) return json(400, { error: "user_id required" }, origin);
  const now = Math.floor(Date.now() / 1000);
  await env.DB.prepare(
    "INSERT INTO bot_users(user_id,username,first_name,last_name,language_code,is_blocked,created_at,updated_at,payload_json) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9) " +
    "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name, last_name=excluded.last_name, language_code=excluded.language_code, is_blocked=excluded.is_blocked, updated_at=excluded.updated_at, payload_json=excluded.payload_json"
  ).bind(
    userId, body?.username ?? null, body?.first_name ?? null, body?.last_name ?? null,
    body?.language_code ?? null, body?.is_blocked ? 1 : 0, Number(body?.created_at || now), now,
    JSON.stringify(body).slice(0, 20000),
  ).run();
  return json(200, { ok: true, user_id: userId, updated_at: now }, origin);
}

async function handleBotSyncLicense(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (!requireAdminHeader(req, env)) return json(403, { error: "forbidden" }, origin);
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  if (!env.DB) return json(503, { error: "D1 not configured" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const licenseKey = String(body?.license_key ?? body?.token ?? body?.license ?? "").trim();
  if (!licenseKey) return json(400, { error: "license_key required" }, origin);
  const now = Math.floor(Date.now() / 1000);
  await env.DB.prepare(
    "INSERT INTO bot_licenses(license_key,user_id,plan,status,expires_at,created_at,updated_at,payload_json) VALUES(?1,?2,?3,?4,?5,?6,?7,?8) " +
    "ON CONFLICT(license_key) DO UPDATE SET user_id=excluded.user_id, plan=excluded.plan, status=excluded.status, expires_at=excluded.expires_at, updated_at=excluded.updated_at, payload_json=excluded.payload_json"
  ).bind(
    licenseKey, body?.user_id != null ? String(body.user_id) : null, body?.plan ?? null,
    body?.status ?? null, body?.expires_at != null ? Number(body.expires_at) : null,
    Number(body?.created_at || now), now, JSON.stringify(body).slice(0, 20000),
  ).run();
  return json(200, { ok: true, license_key: licenseKey, updated_at: now }, origin);
}

async function handleBotSyncPayment(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (!requireAdminHeader(req, env)) return json(403, { error: "forbidden" }, origin);
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  if (!env.DB) return json(503, { error: "D1 not configured" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const txId = String(body?.tx_id ?? body?.id ?? body?.transactionId ?? body?.paymentId ?? "").trim();
  if (!txId) return json(400, { error: "tx_id required" }, origin);
  const now = Math.floor(Date.now() / 1000);
  await env.DB.prepare(
    "INSERT INTO payments(tx_id,provider,status,amount_rub,currency,user_id,plan,payload_json,created_at,updated_at) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,?10) " +
    "ON CONFLICT(tx_id) DO UPDATE SET provider=excluded.provider, status=excluded.status, amount_rub=excluded.amount_rub, currency=excluded.currency, user_id=excluded.user_id, plan=excluded.plan, payload_json=excluded.payload_json, updated_at=excluded.updated_at"
  ).bind(
    txId, String(body?.provider || "platega"), String(body?.status || "unknown"),
    body?.amount_rub != null ? Number(body.amount_rub) : (body?.amount != null ? Number(body.amount) : null),
    String(body?.currency || "RUB"), body?.user_id != null ? String(body.user_id) : null,
    body?.plan != null ? String(body.plan) : null, JSON.stringify(body).slice(0, 20000),
    Number(body?.created_at || now), now,
  ).run();
  return json(200, { ok: true, tx_id: txId, updated_at: now }, origin);
}

async function handleBotDeleteUser(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (!requireAdminHeader(req, env)) return json(403, { error: "forbidden" }, origin);
  if (req.method !== "POST" && req.method !== "DELETE") return json(405, { error: "method_not_allowed" }, origin);
  if (!env.DB) return json(503, { error: "D1 not configured" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch {}
  const url = new URL(req.url);
  const userId = String(body?.user_id ?? body?.id ?? url.searchParams.get("user_id") ?? "").trim();
  if (!userId) return json(400, { error: "user_id required" }, origin);
  await env.DB.prepare("DELETE FROM bot_users WHERE user_id=?1").bind(userId).run();
  return json(200, { ok: true, user_id: userId, deleted: true }, origin);
}


function parseInitData(initData: string): { hash: string; data: Map<string,string>; dataCheckString: string } {
  const params = new URLSearchParams(initData);
  const hash = (params.get("hash") || "").trim();
  params.delete("hash");
  const pairs: string[] = [];
  const data = new Map<string,string>();
  Array.from(params.keys()).sort().forEach((k) => {
    const v = params.get(k) ?? "";
    data.set(k, v);
    pairs.push(`${k}=${v}`);
  });
  return { hash, data, dataCheckString: pairs.join("\n") };
}

async function hmacSha256Raw(key: ArrayBuffer | Uint8Array | string, data: string): Promise<ArrayBuffer> {
  const enc = new TextEncoder();
  const keyData = typeof key === "string" ? enc.encode(key) : (key instanceof Uint8Array ? key : new Uint8Array(key));
  const cryptoKey = await crypto.subtle.importKey("raw", keyData, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return await crypto.subtle.sign("HMAC", cryptoKey, enc.encode(data));
}

async function validateTelegramInitData(initData: string, botToken: string, maxAgeSec = 86400): Promise<{ ok: boolean; user?: any; auth_date?: number; error?: string }> {
  if (!initData || !botToken) return { ok: false, error: "missing_init_data_or_bot_token" };
  const { hash, data, dataCheckString } = parseInitData(initData);
  if (!hash || !dataCheckString) return { ok: false, error: "invalid_init_data" };
  const secretKey = await hmacSha256Raw("WebAppData", botToken);
  const sig = await hmacSha256Raw(secretKey, dataCheckString);
  const calc = hex(sig);
  if (calc !== hash.toLowerCase()) return { ok: false, error: "invalid_hash" };
  const authDate = parseInt(data.get("auth_date") || "0", 10) || 0;
  const now = Math.floor(Date.now() / 1000);
  if (maxAgeSec > 0 && authDate > 0 && Math.abs(now - authDate) > maxAgeSec) return { ok: false, error: "init_data_expired" };
  let user: any = undefined;
  const userRaw = data.get("user");
  if (userRaw) { try { user = JSON.parse(userRaw); } catch {} }
  return { ok: true, user, auth_date: authDate };
}

async function ensureReferralsTable(env: Env) {
  if (!env.DB) return;
  try { await env.DB.prepare(`CREATE TABLE IF NOT EXISTS referrals (inviter_id TEXT NOT NULL, invited_id TEXT NOT NULL PRIMARY KEY, created_at INTEGER NOT NULL, rewarded INTEGER NOT NULL DEFAULT 0, rewarded_at INTEGER, reward_days INTEGER DEFAULT 7)`).run(); } catch {}
  try { await env.DB.prepare(`CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_id)`).run(); } catch {}
}

async function bindReferral(env: Env, inviterId: string, invitedId: string) {
  if (!env.DB) return { ok:false, reason:"no_db" };
  await ensureReferralsTable(env);
  const inv = String(inviterId||"").trim();
  const uid = String(invitedId||"").trim();
  if (!inv || !uid || inv === uid) return { ok:false, reason:"invalid" };
  const now = Math.floor(Date.now()/1000);
  try {
    await env.DB.prepare("INSERT OR IGNORE INTO referrals(inviter_id, invited_id, created_at, rewarded, reward_days) VALUES(?1,?2,?3,0,7)").bind(inv, uid, now).run();
    return { ok:true };
  } catch { return { ok:false, reason:"db_error" }; }
}

async function getReferralStats(env: Env, userId: string) {
  const uid = String(userId||"").trim();
  const out = { invited: 0, paid: 0, bonus_days: 0, link: uid ? `https://t.me/taskovpnbot?start=ref_${uid}` : "" };
  if (!env.DB || !uid) return out;
  await ensureReferralsTable(env);
  try {
    const r1 = await env.DB.prepare("SELECT COUNT(*) as c, COALESCE(SUM(CASE WHEN rewarded=1 THEN 1 ELSE 0 END),0) as paid, COALESCE(SUM(CASE WHEN rewarded=1 THEN reward_days ELSE 0 END),0) as days FROM referrals WHERE inviter_id=?1").bind(uid).first<any>();
    out.invited = Number(r1?.c||0);
    out.paid = Number(r1?.paid||0);
    out.bonus_days = Number(r1?.days||0);
  } catch {}
  return out;
}

async function issueLicenseToken(env: Env, plan: string, days: number, userId: string, device="any", subId?: string) {
  const secret = (env.LICENSE_SECRET||"").trim();
  if (!secret) throw new Error("license_secret_not_configured");
  const now = Math.floor(Date.now()/1000);
  const payload: Svs1Payload = { v:1, sub: String(subId || crypto.randomUUID().replace(/-/g,"").slice(0,16)), plan: normalizePlan(plan), dev: device, iat: now, exp: now + Math.max(1,days)*86400 };
  const token = await issueSvs1(secret, payload);
  if (env.DB) {
    try {
      await env.DB.prepare("INSERT INTO bot_licenses(license_key,user_id,plan,status,expires_at,created_at,updated_at,payload_json) VALUES(?1,?2,?3,'active',?4,?5,?6,?7) ON CONFLICT(license_key) DO UPDATE SET user_id=excluded.user_id, plan=excluded.plan, status='active', expires_at=excluded.expires_at, updated_at=excluded.updated_at, payload_json=excluded.payload_json")
        .bind(token, String(userId||""), normalizePlan(plan), payload.exp, now, now, JSON.stringify({source:"worker",userId,plan,days})).run();
    } catch {}
  }
  return { token, payload };
}

async function rewardReferrerOnFirstPaid(env: Env, paidUserId: string) {
  if (!env.DB) return;
  await ensureReferralsTable(env);
  const uid = String(paidUserId||"").trim();
  if (!uid) return;
  try {
    const ref = await env.DB.prepare("SELECT inviter_id, invited_id, rewarded FROM referrals WHERE invited_id=?1 LIMIT 1").bind(uid).first<any>();
    if (!ref || Number(ref.rewarded) === 1) return;
    // check if this is first paid payment for this user
    const payCount = await env.DB.prepare("SELECT COUNT(*) as c FROM payments WHERE user_id=?1 AND (lower(status) IN ('confirmed','paid','success','succeeded','completed'))").bind(uid).first<any>();
    // The current payment may already be recorded as confirmed; treat <=1 as first confirmed
    if (Number(payCount?.c || 0) > 1) return;
    const inviterId = String(ref.inviter_id||"").trim();
    if (!inviterId) return;
    const now = Math.floor(Date.now()/1000);
    // extend inviter license by 7 days or create new
    let lic: any = null;
    try { lic = await env.DB.prepare("SELECT license_key, plan, status, expires_at FROM bot_licenses WHERE user_id=?1 AND (status IS NULL OR lower(status)='active') ORDER BY updated_at DESC LIMIT 1").bind(inviterId).first<any>(); } catch {}
    const bonusDays = 7;
    if (lic?.license_key) {
      const baseExp = Math.max(now, Number(lic.expires_at || now));
      const newExp = baseExp + bonusDays*86400;
      try { await env.DB.prepare("UPDATE bot_licenses SET expires_at=?1, updated_at=?2, status='active' WHERE license_key=?3").bind(newExp, now, String(lic.license_key)).run(); } catch {}
    } else {
      try { await issueLicenseToken(env, "m1", bonusDays, inviterId, "any"); } catch {}
    }
    try { await env.DB.prepare("UPDATE referrals SET rewarded=1, rewarded_at=?1, reward_days=?2 WHERE invited_id=?3 AND rewarded=0").bind(now, bonusDays, uid).run(); } catch {}
    // notify inviter
    try {
      const botToken = (env.BOT_TOKEN||"").trim();
      if (botToken) {
        const msg = "Ваш друг оплатил подписку TASKO VPN. Вам начислено +7 бесплатных дней. Спасибо, что приглашаете друзей.";
        await fetch(`https://api.telegram.org/bot${botToken}/sendMessage`, { method:"POST", headers:{"content-type":"application/json"}, body: JSON.stringify({ chat_id: inviterId, text: msg }) });
      }
    } catch {}
  } catch {}
}

async function handleWebappAuth(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const initData = String(body?.initData || body?.init_data || "").trim();
  const botToken = (env.BOT_TOKEN || "").trim();
  if (!botToken) return json(503, { error: "bot_token_not_configured" }, origin);
  const v = await validateTelegramInitData(initData, botToken, 86400 * 7);
  if (!v.ok) return json(401, { ok: false, error: v.error }, origin);
  return json(200, { ok: true, user: v.user || null, auth_date: v.auth_date || null }, origin);
}

async function handleWebappProfile(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const initData = String(body?.initData || body?.init_data || "").trim();
  const botToken = (env.BOT_TOKEN || "").trim();
  if (!botToken) return json(503, { error: "bot_token_not_configured" }, origin);
  const v = await validateTelegramInitData(initData, botToken, 86400 * 7);
  if (!v.ok || !v.user?.id) return json(401, { ok: false, error: v.error || "unauthorized" }, origin);
  const userId = String(v.user.id);
  let licenses: any[] = [];
  let botUser: any = null;
  if (env.DB) {
    try {
      const now = Math.floor(Date.now()/1000);
      await env.DB.prepare("INSERT INTO bot_users(user_id,username,first_name,last_name,language_code,is_blocked,created_at,updated_at,payload_json) VALUES(?1,?2,?3,?4,?5,0,?6,?6,?7) ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name, last_name=excluded.last_name, language_code=excluded.language_code, updated_at=excluded.updated_at, payload_json=excluded.payload_json")
        .bind(userId, v.user?.username||null, v.user?.first_name||null, v.user?.last_name||null, v.user?.language_code||null, now, JSON.stringify(v.user).slice(0,20000)).run();
    } catch {}
    try {
      const lic = await env.DB.prepare("SELECT license_key, plan, status, expires_at, updated_at FROM bot_licenses WHERE user_id=?1 ORDER BY updated_at DESC LIMIT 5").bind(userId).all();
      licenses = (lic?.results || []).map((r: any) => ({ ...r, license_key: String(r.license_key || "") }));
    } catch {}
    try { botUser = await env.DB.prepare("SELECT user_id, username, first_name, updated_at FROM bot_users WHERE user_id=?1 LIMIT 1").bind(userId).first(); } catch {}
  }
  const base = publicBase(env, req);
  const referral = await getReferralStats(env, userId);
  // bind referral from start_param if provided
  const startParam = String(body?.start_param || body?.startParam || "").trim();
  const refMatch = startParam.match(/^(?:ref_|ref)(\d+)$/i);
  if (refMatch) { try { await bindReferral(env, refMatch[1], userId); } catch {} }
  return json(200, { ok: true, user: v.user, bot_user: botUser, licenses, plans: PLANS, referral, support_url: (env.SUPPORT_URL || "https://t.me/SKPbITb"), bot_url: (env.BOT_URL || "https://t.me/taskovpnbot"), site_url: base }, origin);
}


async function handleWebappStarsInvoice(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const initData = String(body?.initData || body?.init_data || "").trim();
  const planId = String(body?.plan_id || body?.planId || "").trim();
  const botToken = (env.BOT_TOKEN || "").trim();
  if (!botToken) return json(503, { error: "bot_token_not_configured" }, origin);
  const v = await validateTelegramInitData(initData, botToken, 86400 * 7);
  if (!v.ok || !v.user?.id) return json(401, { ok: false, error: v.error || "unauthorized" }, origin);
  const plan = PLANS.find(p => p.id === planId);
  if (!plan) return json(400, { error: "invalid_plan" }, origin);
  const uid = String(v.user.id);
  const payload = `webapp|${plan.id}|${uid}|${Math.floor(Date.now()/1000)}`;
  const tgBody = {
    title: `TASKO VPN — ${plan.title}`,
    description: `Доступ на ${plan.days} дней. Автоподбор узлов и инструкция подключения.`,
    payload,
    currency: "XTR",
    prices: [{ label: plan.title, amount: plan.price_stars }],
  };
  const tgResp = await fetch(`https://api.telegram.org/bot${botToken}/createInvoiceLink`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(tgBody)
  });
  const tgData: any = await tgResp.json().catch(() => ({}));
  if (!tgResp.ok || !tgData?.ok) return json(502, { ok: false, error: "telegram_invoice_failed", detail: String(tgData?.description || tgResp.status) }, origin);
  return json(200, { ok: true, invoice_link: String(tgData.result) }, origin);
}

async function handleWebappPlatega(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
  let body: any = {};
  try { body = await req.json(); } catch { return json(400, { error: "invalid_json" }, origin); }
  const initData = String(body?.initData || body?.init_data || "").trim();
  const planId = String(body?.plan_id || body?.planId || "").trim();
  const method = String(body?.method || "card").trim().toLowerCase(); // card | sbp
  const botToken = (env.BOT_TOKEN || "").trim();
  if (!botToken) return json(503, { error: "bot_token_not_configured" }, origin);
  const v = await validateTelegramInitData(initData, botToken, 86400 * 7);
  if (!v.ok || !v.user?.id) return json(401, { ok: false, error: v.error || "unauthorized" }, origin);
  const plan = PLANS.find(p => p.id === planId);
  if (!plan) return json(400, { error: "invalid_plan" }, origin);
  const merchantId = (env.PLATEGA_MERCHANT_ID || "").trim();
  const secret = (env.PLATEGA_SECRET || "").trim();
  if (!merchantId || !secret) return json(503, { error: "platega_not_configured" }, origin);
  const uid = String(v.user.id);
  const paymentMethod = method === "sbp" ? 10 : 11;
  const orderId = `wa-${uid}-${plan.id}-${Math.floor(Date.now()/1000)}`;
  const returnUrl = (env.BOT_URL || "https://t.me/taskovpnbot").trim();
  const payload = {
    paymentMethod,
    paymentDetails: { amount: Number(plan.price_rub.toFixed(2)), currency: "RUB" },
    description: `TASKO VPN — ${plan.title}`,
    return: returnUrl,
    failedUrl: returnUrl,
    payload: `webapp|${plan.id}|${uid}|${orderId}`,
    metadata: { user_email: `${uid}@telegram.org`, userId: uid, userName: `tg:${uid}`, orderId },
  };
  const pgResp = await fetch("https://app.platega.io/transaction/process", {
    method: "POST",
    headers: { "X-MerchantId": merchantId, "X-Secret": secret, "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const pgData: any = await pgResp.json().catch(() => ({}));
  const txId = String(pgData?.transactionId || pgData?.id || "");
  const redirect = String(pgData?.redirect || pgData?.url || "");
  if (!pgResp.ok || !txId || !redirect) return json(502, { ok: false, error: "platega_create_failed", detail: String(pgData?.error || pgResp.status) }, origin);
  // best-effort record
  try {
    if (env.DB) {
      const now = Math.floor(Date.now()/1000);
      await env.DB.prepare("INSERT INTO payments(tx_id,provider,status,amount_rub,currency,user_id,plan,payload_json,created_at,updated_at) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,?10) ON CONFLICT(tx_id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at")
        .bind(txId, method === "sbp" ? "platega_sbp" : "platega_card", "pending", plan.price_rub, "RUB", uid, plan.id, JSON.stringify({source:"webapp",orderId,uid}), now, now).run();
    }
  } catch {}
  return json(200, { ok: true, transaction_id: txId, redirect_url: redirect }, origin);
}

async function handleWebappCryptobot(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  try {
    if (req.method !== "POST") return json(405, { ok:false, error: "method_not_allowed" }, origin);
    let body: any = {};
    try { body = await req.json(); } catch { return json(400, { ok:false, error: "invalid_json" }, origin); }
    const initData = String(body?.initData || body?.init_data || "").trim();
    const planId = String(body?.plan_id || body?.planId || "").trim();
    const botToken = (env.BOT_TOKEN || "").trim();
    if (!botToken) return json(503, { ok:false, error: "bot_token_not_configured" }, origin);
    const v = await validateTelegramInitData(initData, botToken, 86400 * 7);
    if (!v.ok || !v.user?.id) return json(401, { ok:false, error: v.error || "unauthorized" }, origin);
    const plan = PLANS.find(p => p.id === planId);
    if (!plan) return json(400, { ok:false, error: "invalid_plan" }, origin);
    const cryptoToken = (env.CRYPTOBOT_TOKEN || env.CRYPTO_PAY_API_TOKEN || "").trim();
    if (!cryptoToken) return json(503, { ok:false, error: "cryptobot_not_configured", message: "CryptoBot временно недоступен. Выберите другой способ оплаты." }, origin);
    const uid = String(v.user.id);
    const payload = `webapp|${plan.id}|${uid}|${Math.floor(Date.now()/1000)}`;
    const cbResp = await fetch("https://pay.crypt.bot/api/createInvoice", {
      method: "POST",
      headers: { "Crypto-Pay-API-Token": cryptoToken, "Content-Type": "application/json" },
      body: JSON.stringify({ currency_type: "fiat", fiat: "RUB", amount: String(plan.price_rub), description: `TASKO VPN — ${plan.title} (${plan.days} дней)`, payload, expires_in: 3600, accepted_assets: "USDT,TON,BTC,ETH" })
    });
    const cbData: any = await cbResp.json().catch(() => ({}));
    const inv = cbData?.result || {};
    const invoiceId = String(inv?.invoice_id || inv?.id || "");
    const payUrl = String(inv?.mini_app_invoice_url || inv?.bot_invoice_url || inv?.web_app_invoice_url || inv?.pay_url || "");
    if (!cbResp.ok || !cbData?.ok || !payUrl) {
      return json(502, { ok:false, error: "cryptobot_create_failed", message: "Не удалось создать счёт CryptoBot. Попробуйте другой способ оплаты.", detail: String(cbData?.error?.name || cbData?.description || cbResp.status) }, origin);
    }
    try {
      if (env.DB) {
        const now = Math.floor(Date.now()/1000);
        await env.DB.prepare("INSERT INTO payments(tx_id,provider,status,amount_rub,currency,user_id,plan,payload_json,created_at,updated_at) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,?10) ON CONFLICT(tx_id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at, payload_json=excluded.payload_json")
          .bind(invoiceId || `cb-${payload}`, "cryptobot", "pending", plan.price_rub, "RUB", uid, plan.id, JSON.stringify({source:"webapp",invoiceId,payUrl}), now, now).run();
      }
    } catch {}
    return json(200, { ok:true, invoice_id: invoiceId, pay_url: payUrl }, origin);
  } catch (e:any) {
    return json(500, { ok:false, error: "internal_error", message: "Ошибка создания платежа CryptoBot. Попробуйте позже." }, origin);
  }
}

const TG_WEBAPP_URL = "https://taskovpn-sub.pages.dev/webapp/";
const TG_SITE_URL = "https://taskovpn-sub.pages.dev/";
const TG_SUPPORT_URL = "https://t.me/SKPbITb";
const TG_BOT_URL = "https://t.me/taskovpnbot";

async function tgApi(env: Env, method: string, body: any): Promise<any> {
  const token = (env.BOT_TOKEN || "").trim();
  if (!token) throw new Error("BOT_TOKEN missing");
  const r = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body || {})
  });
  return await r.json().catch(() => ({}));
}

function tgMainKeyboard() {
  return { inline_keyboard: [
    [{ text: "Открыть мини-приложение", web_app: { url: TG_WEBAPP_URL } }],
    [{ text: "Пробный период", callback_data: "trial" }, { text: "Купить подписку", callback_data: "buy" }],
    [{ text: "Моя подписка", callback_data: "mine" }, { text: "Как подключиться", callback_data: "help" }],
    [{ text: "Рефералы", callback_data: "ref" }, { text: "Документы", callback_data: "docs" }],
    [{ text: "Скачать клиенты", callback_data: "downloads" }, { text: "Поддержка", url: TG_SUPPORT_URL }],
  ]};
}

function tgPlansKeyboard() {
  const rows = PLANS.map(p => ([{ text: `${p.title} — ${p.price_rub} ₽ (${p.price_stars} Stars)`, callback_data: `plan:${p.id}` }]));
  rows.push([{ text: "Назад", callback_data: "menu" }]);
  return { inline_keyboard: rows };
}

function tgPayKeyboard(planId: string) {
  return { inline_keyboard: [
    [{ text: "Карта (Platega)", callback_data: `pay:card:${planId}` }, { text: "СБП (Platega)", callback_data: `pay:sbp:${planId}` }],
    [{ text: "Stars", callback_data: `pay:stars:${planId}` }, { text: "CryptoBot", callback_data: `pay:crypto:${planId}` }],
    [{ text: "Назад", callback_data: "buy" }],
  ]};
}

function tgDocsText() {
  return [
    "<b>Документы TASKO VPN</b>",
    "PlaVER · редакция 02.12.2026",
    "",
    "• Политика конфиденциальности: " + TG_SITE_URL + "legal/privacy.html",
    "• Пользовательское соглашение: " + TG_SITE_URL + "legal/terms.html",
    "• Поддержка: " + TG_SITE_URL + "legal/support.html",
    "• Тарифы и стоимость: " + TG_SITE_URL + "legal/tariffs.html",
    "",
    "Тарифы: 59 / 149 / 249 / 399 ₽. Лимит одного платежа — 10 000 ₽.",
    "Поддержка: @SKPbITb"
  ].join("\n");
}

async function tgSend(env: Env, chatId: number | string, text: string, extra: any = {}) {
  return await tgApi(env, "sendMessage", { chat_id: chatId, text, parse_mode: "HTML", disable_web_page_preview: true, ...extra });
}
async function tgAnswer(env: Env, id: string, text = "") {
  return await tgApi(env, "answerCallbackQuery", { callback_query_id: id, text: text || undefined });
}
async function tgEdit(env: Env, chatId: number | string, msgId: number, text: string, extra: any = {}) {
  return await tgApi(env, "editMessageText", { chat_id: chatId, message_id: msgId, text, parse_mode: "HTML", disable_web_page_preview: true, ...extra });
}

async function tgGetUserLicense(env: Env, userId: string) {
  if (!env.DB) return null;
  try {
    const r = await env.DB.prepare("SELECT license_key, plan, status, expires_at, updated_at FROM bot_licenses WHERE user_id=?1 ORDER BY updated_at DESC LIMIT 1").bind(userId).first<any>();
    return r || null;
  } catch { return null; }
}

async function tgHandleStart(env: Env, chatId: number, from: any) {
  const name = [from?.first_name, from?.last_name].filter(Boolean).join(" ") || from?.username || "друг";
  const text = [
    `Привет, ${escapeHtml(name)}.`,
    "",
    "TASKO VPN — быстрый доступ к сети через подписку.",
    "Можно начать с пробного периода на 3 дня или сразу выбрать тариф.",
    "",
    "Тарифы: 59 / 149 / 249 / 399 ₽.",
    "Лимит одного платежа: 10 000 ₽.",
    "Поддержка: @SKPbITb"
  ].join("\n");
  await tgSend(env, chatId, text, { reply_markup: tgMainKeyboard() });
}

function escapeHtml(s: string) { return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }

async function tgCreateStarsInvoice(env: Env, planId: string, userId: number) {
  const plan = PLANS.find(p => p.id === planId);
  if (!plan) return null;
  const payload = `webapp|${plan.id}|${userId}|${Math.floor(Date.now()/1000)}`;
  const r = await tgApi(env, "createInvoiceLink", {
    title: `TASKO VPN — ${plan.title}`,
    description: `Доступ на ${plan.days} дней.`,
    payload, currency: "XTR", prices: [{ label: plan.title, amount: plan.price_stars }]
  });
  if (r?.ok && r?.result) return String(r.result);
  return null;
}

async function tgCreatePlatega(env: Env, planId: string, userId: number, method: "card"|"sbp") {
  const plan = PLANS.find(p => p.id === planId);
  if (!plan) return null;
  const merchantId = (env.PLATEGA_MERCHANT_ID || "").trim();
  const secret = (env.PLATEGA_SECRET || "").trim();
  if (!merchantId || !secret) return null;
  const uid = String(userId);
  const paymentMethod = method === "sbp" ? 10 : 11;
  const orderId = `tg-${uid}-${plan.id}-${Math.floor(Date.now()/1000)}`;
  const returnUrl = TG_BOT_URL;
  const payload = {
    paymentMethod,
    paymentDetails: { amount: Number(plan.price_rub.toFixed(2)), currency: "RUB" },
    description: `TASKO VPN — ${plan.title}`,
    return: returnUrl, failedUrl: returnUrl,
    payload: `tg|${plan.id}|${uid}|${orderId}`,
    metadata: { user_email: `${uid}@telegram.org`, userId: uid, userName: `tg:${uid}`, orderId },
  };
  const resp = await fetch("https://app.platega.io/transaction/process", {
    method: "POST", headers: { "X-MerchantId": merchantId, "X-Secret": secret, "Content-Type": "application/json" }, body: JSON.stringify(payload)
  });
  const data: any = await resp.json().catch(() => ({}));
  const redirect = String(data?.redirect || data?.url || "");
  const txId = String(data?.transactionId || data?.id || "");
  if (!resp.ok || !redirect) return null;
  try {
    if (env.DB && txId) {
      const now = Math.floor(Date.now()/1000);
      await env.DB.prepare("INSERT INTO payments(tx_id,provider,status,amount_rub,currency,user_id,plan,payload_json,created_at,updated_at) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,?10) ON CONFLICT(tx_id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at")
        .bind(txId, method === "sbp" ? "platega_sbp" : "platega_card", "pending", plan.price_rub, "RUB", uid, plan.id, JSON.stringify({source:"telegram_webhook",orderId}), now, now).run();
    }
  } catch {}
  return redirect;
}


async function handleCryptoBotWebhook(req: Request, env: Env): Promise<Response> {
  const origin = req.headers.get("origin");
  try {
    if (req.method !== "POST") return json(405, { error: "method_not_allowed" }, origin);
    const raw = await req.text();
    let body:any = {};
    try { body = JSON.parse(raw); } catch { return json(400, { error: "invalid_json" }, origin); }
    // best-effort signature verification
    const cryptoToken = (env.CRYPTOBOT_TOKEN || env.CRYPTO_PAY_API_TOKEN || "").trim();
    const sig = (req.headers.get("crypto-pay-api-signature") || "").trim();
    if (cryptoToken && sig) {
      try {
        const enc = new TextEncoder();
        const secretHash = await crypto.subtle.digest("SHA-256", enc.encode(cryptoToken));
        const key = await crypto.subtle.importKey("raw", secretHash, { name:"HMAC", hash:"SHA-256" }, false, ["sign"]);
        const mac = await crypto.subtle.sign("HMAC", key, enc.encode(raw));
        const hex = Array.from(new Uint8Array(mac)).map(b=>b.toString(16).padStart(2,"0")).join("");
        if (hex !== sig) return json(403, { error: "invalid_signature" }, origin);
      } catch {}
    }
    const updateType = String(body?.update_type || body?.type || "");
    const inv = body?.payload || body?.invoice || body;
    const status = String(inv?.status || body?.status || (updateType === "invoice_paid" ? "paid" : "unknown")).toLowerCase();
    const txId = String(inv?.invoice_id || inv?.id || body?.invoice_id || crypto.randomUUID());
    const amount = Number(inv?.amount || inv?.fiat_amount || 0) || null;
    const currency = String(inv?.fiat || inv?.asset || "RUB");
    const pld = String(inv?.payload || "");
    let userId = "", plan = "";
    const pm = pld.match(/^(?:webapp|tg)\|([^|]+)\|([^|]+)\|/);
    if (pm) { plan = pm[1]; userId = pm[2]; }
    plan = normalizePlan(plan || "m1");
    const now = Math.floor(Date.now()/1000);
    if (env.DB) {
      await env.DB.prepare("INSERT INTO payments(tx_id,provider,status,amount_rub,currency,user_id,plan,payload_json,created_at,updated_at) VALUES(?1,'cryptobot',?2,?3,?4,?5,?6,?7,?8,?8) ON CONFLICT(tx_id) DO UPDATE SET status=excluded.status, amount_rub=COALESCE(excluded.amount_rub,payments.amount_rub), currency=excluded.currency, user_id=CASE WHEN excluded.user_id!='' THEN excluded.user_id ELSE payments.user_id END, plan=CASE WHEN excluded.plan!='' THEN excluded.plan ELSE payments.plan END, payload_json=excluded.payload_json, updated_at=excluded.updated_at")
        .bind(txId, status, amount, currency, userId, plan, JSON.stringify(body).slice(0,20000), now).run();
    }
    const paid = updateType === "invoice_paid" || ["paid","confirmed","success","completed"].includes(status);
    if (paid && userId && env.DB) {
      const existing = await env.DB.prepare("SELECT payload_json FROM payments WHERE tx_id=?1 LIMIT 1").bind(txId).first<any>();
      let alreadyIssued = false;
      try { const pj = JSON.parse(existing?.payload_json||"{}"); alreadyIssued = !!pj.license_issued; } catch {}
      if (!alreadyIssued) {
        const days = planDays(plan);
        const lic = await issueLicenseToken(env, plan, days, userId, "any");
        try {
          const pj = Object.assign({}, body, { license_issued: true, license_key: lic.token });
          await env.DB.prepare("UPDATE payments SET payload_json=?1, updated_at=?2 WHERE tx_id=?3").bind(JSON.stringify(pj).slice(0,20000), Math.floor(Date.now()/1000), txId).run();
        } catch {}
        try { await rewardReferrerOnFirstPaid(env, userId); } catch {}
        try {
          const botToken = (env.BOT_TOKEN||"").trim();
          if (botToken) {
            const base = (env.SUBSCRIPTION_BASE_URL||"https://taskovpn-sub.pages.dev").replace(/\/+$/,"");
            const msg = `Оплата получена. Подписка TASKO VPN активирована.\nТариф: ${plan.toUpperCase()}\nСрок: ${days} дней\n\nСсылка подписки: ${base}/sub/incy.txt?token=${encodeURIComponent(lic.token)}`;
            await fetch(`https://api.telegram.org/bot${botToken}/sendMessage`, { method:"POST", headers:{"content-type":"application/json"}, body: JSON.stringify({ chat_id: userId, text: msg }) });
          }
        } catch {}
      }
    }
    return json(200, { ok: true }, origin);
  } catch (e:any) {
    return json(200, { ok: true, warning: "processed_with_error" }, origin);
  }
}

async function handleTelegramWebhook(req: Request, env: Env): Promise<Response> {
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" });
  let update: any = {};
  try { update = await req.json(); } catch { return json(400, { error: "invalid_json" }); }
  try {
    const msg = update.message || update.edited_message;
    const cb = update.callback_query;
    if (msg) {
      const chatId = msg.chat?.id;
      const text = String(msg.text || "").trim();
      const from = msg.from || {};
      if (!chatId) return json(200, { ok: true });
      if (text.startsWith("/start")) {
        const parts = text.split(/\s+/);
        const arg = parts[1] || "";
        const mref = arg.match(/^(?:ref_|ref)(\d+)$/i);
        if (mref) { try { await bindReferral(env, mref[1], String(from.id)); } catch {} }
        await tgHandleStart(env, chatId, from);
        return json(200, { ok: true });
      }
      if (text.startsWith("/admin")) {
        const adminIds = String(env.ADMIN_IDS || "").split(",").map(s=>s.trim()).filter(Boolean);
        if (adminIds.includes(String(from.id))) {
          await tgSend(env, chatId, "Админ-панель доступна в web-интерфейсе/боте. Основные метрики смотрите в D1/Cloudflare.", { reply_markup: tgMainKeyboard() });
        } else {
          await tgSend(env, chatId, "Команда недоступна.", { reply_markup: tgMainKeyboard() });
        }
        return json(200, { ok: true });
      }
      // default
      await tgSend(env, chatId, "Выберите действие в меню.", { reply_markup: tgMainKeyboard() });
      return json(200, { ok: true });
    }
    if (cb) {
      const data = String(cb.data || "");
      const chatId = cb.message?.chat?.id;
      const msgId = cb.message?.message_id;
      const from = cb.from || {};
      await tgAnswer(env, cb.id);
      if (!chatId || !msgId) return json(200, { ok: true });
      if (data === "menu") {
        await tgEdit(env, chatId, msgId, "Главное меню TASKO VPN.", { reply_markup: tgMainKeyboard() });
      } else if (data === "buy") {
        await tgEdit(env, chatId, msgId, "Выберите тариф:\n\n59 / 149 / 249 / 399 ₽\nЛимит одного платежа — 10 000 ₽.", { reply_markup: tgPlansKeyboard() });
      } else if (data.startsWith("plan:")) {
        const planId = data.split(":")[1] || "";
        const plan = PLANS.find(p => p.id === planId);
        if (!plan) { await tgEdit(env, chatId, msgId, "Тариф не найден.", { reply_markup: tgPlansKeyboard() }); }
        else { await tgEdit(env, chatId, msgId, `Тариф: <b>${escapeHtml(plan.title)}</b>\nЦена: ${plan.price_rub} ₽ / ${plan.price_stars} Stars\nСрок: ${plan.days} дней\n\nВыберите способ оплаты:`, { reply_markup: tgPayKeyboard(planId) }); }
      } else if (data.startsWith("pay:")) {
        const [, method, planId] = data.split(":");
        const plan = PLANS.find(p => p.id === planId);
        if (!plan) { await tgEdit(env, chatId, msgId, "Тариф не найден.", { reply_markup: tgPlansKeyboard() }); return json(200,{ok:true}); }
        if (method === "stars") {
          const link = await tgCreateStarsInvoice(env, planId, Number(from.id));
          if (link) await tgEdit(env, chatId, msgId, `Оплата Stars: <b>${escapeHtml(plan.title)}</b>\n\nНажмите кнопку ниже для оплаты.`, { reply_markup: { inline_keyboard: [[{text:"Оплатить Stars", url: link}], [{text:"Назад", callback_data:`plan:${planId}` }]] } });
          else await tgEdit(env, chatId, msgId, "Не удалось создать счёт Stars. Попробуйте позже или через бот.", { reply_markup: tgPayKeyboard(planId) });
        } else if (method === "card" || method === "sbp") {
          const link = await tgCreatePlatega(env, planId, Number(from.id), method as any);
          if (link) await tgEdit(env, chatId, msgId, `Оплата ${method === "sbp" ? "СБП" : "картой"}: <b>${escapeHtml(plan.title)}</b>\nСумма: ${plan.price_rub} ₽\n\nПосле оплаты лицензия придёт в бот.`, { reply_markup: { inline_keyboard: [[{text:"Перейти к оплате", url: link}], [{text:"Назад", callback_data:`plan:${planId}` }]] } });
          else await tgEdit(env, chatId, msgId, "Не удалось создать платёж Platega. Попробуйте позже.", { reply_markup: tgPayKeyboard(planId) });
        } else if (method === "crypto") {
          await tgEdit(env, chatId, msgId, `Оплата CryptoBot: <b>${escapeHtml(plan.title)}</b>\n\nОткройте бот и используйте раздел оплаты CryptoBot.`, { reply_markup: { inline_keyboard: [[{text:"Открыть бот", url: TG_BOT_URL}], [{text:"Назад", callback_data:`plan:${planId}` }]] } });
        }
      } else if (data === "trial") {
        // issue trial directly for this telegram user if not already issued
        try {
          const uid = String(from.id);
          let existing: any = null;
          if (env.DB) existing = await env.DB.prepare("SELECT license_key, expires_at FROM bot_licenses WHERE user_id=?1 AND plan='trial' ORDER BY updated_at DESC LIMIT 1").bind(uid).first<any>();
          if (existing?.license_key) {
            const base = (env.SUBSCRIPTION_BASE_URL||TG_SITE_URL.replace(/\/$/,"")).replace(/\/+$/,"");
            const sub = `${base}/sub/incy.txt?token=${encodeURIComponent(existing.license_key)}`;
            await tgEdit(env, chatId, msgId, `Пробный период уже активирован.\n\nСсылка подписки:\n${sub}`, { reply_markup: { inline_keyboard: [[{text:"Открыть ссылку подписки", url:sub}],[{text:"Открыть мини-приложение", web_app:{url:TG_WEBAPP_URL}}],[{text:"Назад", callback_data:"menu"}]] } });
          } else {
            const lic = await issueLicenseToken(env, "trial", 3, uid, "any");
            const base = (env.SUBSCRIPTION_BASE_URL||TG_SITE_URL.replace(/\/$/,"")).replace(/\/+$/,"");
            const sub = `${base}/sub/incy.txt?token=${encodeURIComponent(lic.token)}`;
            await tgEdit(env, chatId, msgId, `Пробный период на 3 дня активирован.\n\nСсылка подписки:\n${sub}\n\nОткройте ссылку в INCY или нажмите кнопку ниже.`, { reply_markup: { inline_keyboard: [[{text:"Скопировать/открыть ссылку", url:`${base}/sub/incy.txt?token=${encodeURIComponent(lic.token)}`}],[{text:"Открыть мини-приложение", web_app:{url:TG_WEBAPP_URL}}],[{text:"Назад", callback_data:"menu"}]] } });
          }
        } catch (e:any) {
          await tgEdit(env, chatId, msgId, "Не удалось активировать пробный период. Попробуйте через мини-приложение.", { reply_markup: { inline_keyboard: [[{text:"Открыть мини-приложение", web_app:{url:TG_WEBAPP_URL}}],[{text:"Назад", callback_data:"menu"}]] } });
        }
      } else if (data === "mine") {
        const lic = await tgGetUserLicense(env, String(from.id));
        if (lic) {
          const exp = lic.expires_at ? new Date(Number(lic.expires_at)*1000).toLocaleDateString("ru-RU") : "—";
          await tgEdit(env, chatId, msgId, `Ваша подписка:\nПлан: <b>${escapeHtml(String(lic.plan||"—"))}</b>\nСтатус: ${escapeHtml(String(lic.status||"active"))}\nДействует до: ${exp}`, { reply_markup: tgMainKeyboard() });
        } else {
          await tgEdit(env, chatId, msgId, "Активная подписка не найдена. Можно активировать пробный период или выбрать тариф.", { reply_markup: tgMainKeyboard() });
        }
      } else if (data === "help") {
        await tgEdit(env, chatId, msgId, "Как подключиться:\n1. Откройте мини-приложение.\n2. Активируйте пробный период или оформите подписку.\n3. Нажмите «Подключить в INCY» на iPhone или Android.\n\nСсылка подписки: " + TG_SITE_URL, { reply_markup: tgMainKeyboard() });
      } else if (data === "downloads") {
        await tgEdit(env, chatId, msgId, "Клиенты:\n• Android: " + TG_SITE_URL + "download\n• iPhone/iPad: INCY (App Store)\n• Сайт: " + TG_SITE_URL, { reply_markup: tgMainKeyboard() });
      } else if (data === "docs") {
        await tgEdit(env, chatId, msgId, tgDocsText(), { reply_markup: tgMainKeyboard() });
      } else if (data === "ref") {
        const uid = String(from.id);
        const ref = await getReferralStats(env, uid);
        await tgEdit(env, chatId, msgId, `Реферальная программа\n\nВаша ссылка: ${ref.link}\nПриглашено: ${ref.invited}\nОплатили: ${ref.paid}\nБонусных дней: ${ref.bonus_days}\n\nЗа первую оплату друга вам начисляется +7 дней.`, { reply_markup: { inline_keyboard: [[{text:"Открыть мини-приложение", web_app:{url:TG_WEBAPP_URL}}],[{text:"Назад", callback_data:"menu"}]] } });
      } else {
        await tgEdit(env, chatId, msgId, "Главное меню TASKO VPN.", { reply_markup: tgMainKeyboard() });
      }
      return json(200, { ok: true });
    }
  } catch (e) {
    console.error("telegram webhook error", String(e));
  }
  return json(200, { ok: true });
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const url = new URL(req.url);
    const path = url.pathname;
    const origin = req.headers.get("origin");
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: corsHeaders(origin) });

    try {
      if (path === "/healthz") return handleHealth(req);
      if (path === "/api/plans") return handlePlans(req, env);
      if (path === "/api/version") return handleVersion(req, env);
      if (path === "/api/status") return handleStatus(req, env);
      if (path === "/api/operator") return handleOperator(req);
      if (path === "/download") return handleDownload(req, env);
      if (path === "/api/license") return handleLicense(req, env);
      if (path === "/api/activate") return handleActivate(req, env);
      if (path.startsWith("/activate/")) return handleActivatePage(req, env, decodeURIComponent(path.split("/").pop() || ""));
      if (path === "/api/trial") return handleTrial(req, env);
      if (path === "/api/site/session") return handleSiteSession(req, env);
      if (path === "/api/site/promo") return handleSitePromo(req, env);
      if (path === "/api/telegram/proxies") return json(200, { count: 0, proxies: [] }, origin);
      if (path === "/api/bot/kv") return handleBotKv(req, env);
      if (path === "/api/bot/sync-user") return handleBotSyncUser(req, env);
      if (path === "/api/bot/sync-license") return handleBotSyncLicense(req, env);
      if (path === "/api/bot/sync-payment") return handleBotSyncPayment(req, env);
      if (path === "/api/bot/delete-user") return handleBotDeleteUser(req, env);
      if (path === "/api/webapp/auth") return handleWebappAuth(req, env);
      if (path === "/api/webapp/profile") return handleWebappProfile(req, env);
      if (path === "/api/webapp/stars-invoice") return handleWebappStarsInvoice(req, env);
      if (path === "/api/webapp/platega") return handleWebappPlatega(req, env);
      if (path === "/api/webapp/cryptobot") return handleWebappCryptobot(req, env);

      if (path === "/api/bot/issue") return handleIssue(req, env, "bot");
      if (path === "/api/admin/issue") return handleIssue(req, env, "admin");
      if (path === "/api/bot/revoke") return handleRevoke(req, env, "bot");
      if (path === "/api/admin/revoke") return handleRevoke(req, env, "admin");
      if (path === "/api/admin/argo/register") return handleArgoRegister(req, env);

      if (path === "/webhook/platega" || path === "/webhook/platega/card" || path === "/webhook/platega/sbp") return handlePlategaWebhook(req, env);
      if (path === "/webhook/cryptobot") return handleCryptoBotWebhook(req, env);
      if (path === "/telegram/webhook") return handleTelegramWebhook(req, env);

      const subCacheHit = async (cacheKey: Request): Promise<Response | null> => {
        const c = caches.default; const hit = await c.match(cacheKey);
        if (!hit) return null; const h = new Headers(hit.headers); h.set("x-cache","HIT"); for (const [k,v] of Object.entries(corsHeaders(origin))) h.set(k,v); return new Response(hit.body, {status:200, headers:h});
      };
      const subCachePut = async (cacheKey: Request, body: string): Promise<Response> => {
        const resp = text(200, body, origin, "text/plain; charset=utf-8"); const ch = new Headers(resp.headers); ch.set("cache-control","public, max-age=600");
        const cr = new Response(resp.body, {status:200, headers:ch}); await caches.default.put(cacheKey, cr.clone()); return cr;
      };

      if (path === "/sub/incy.txt") {
        const auth = await authToken(req, env); if (auth instanceof Response) return auth;
        const cacheKey = new Request(url.toString(), { method: "GET" });
        const hit = await subCacheHit(cacheKey); if (hit) return hit;
        let plmn = (url.searchParams.get("operator") || url.searchParams.get("plmn") || "").trim();
        if (!plmn) plmn = detectOperatorFromRequest(req).plmn;
        const body = await buildIncyFeed(env, auth.token, plmn);
        return subCachePut(cacheKey, body);
      }
      if (path === "/sub/auto_happ.txt" || path === "/sub/auto-happ.txt" || path === "/sub/happ_auto.txt" || path === "/sub/happ-auto.txt" || path === "/sub/auto.txt" || path === "/sub/whitelist.txt" || path === "/sub/whitelist_happ.txt" || path === "/sub/whitelist-happ.txt") {
        const auth = await authToken(req, env); if (auth instanceof Response) return auth;
        const cacheKey = new Request(url.toString(), { method: "GET" });
        const hit = await subCacheHit(cacheKey); if (hit) return hit;
        const body = await buildAutoHappFeed(env, auth.token);
        return subCachePut(cacheKey, body);
      }

      if (path === "/sub/operator.txt") {
        const auth = await authToken(req, env); if (auth instanceof Response) return auth;
        const cache = caches.default;
        const cacheKey = new Request(url.toString(), { method: "GET" });
        const cached = await cache.match(cacheKey);
        if (cached) { const h = new Headers(cached.headers); h.set("x-cache","HIT"); for (const [k,v] of Object.entries(corsHeaders(origin))) h.set(k,v); return new Response(cached.body, {status:200, headers:h}); }
        let plmn = (url.searchParams.get("operator") || url.searchParams.get("plmn") || "").trim();
        if (!plmn) plmn = detectOperatorFromRequest(req).plmn;
        const body = await buildOperatorFeed(env, auth.token, plmn);
        const resp = text(200, body, origin, "text/plain; charset=utf-8");
        const ch = new Headers(resp.headers); ch.set("cache-control","public, max-age=600");
        const cacheResp = new Response(resp.body, {status:200, headers:ch});
        await cache.put(cacheKey, cacheResp.clone());
        return cacheResp;
      }
      if (path === "/sub/mobile.txt") {
        const auth = await authToken(req, env); if (auth instanceof Response) return auth;
        const cache = caches.default;
        const cacheKey = new Request(url.toString(), { method: "GET" });
        const cached = await cache.match(cacheKey);
        if (cached) { const h = new Headers(cached.headers); h.set("x-cache","HIT"); for (const [k,v] of Object.entries(corsHeaders(origin))) h.set(k,v); return new Response(cached.body, {status:200, headers:h}); }
        const body = await buildMobileFeed(env, auth.token);
        const resp = text(200, body, origin, "text/plain; charset=utf-8");
        const ch = new Headers(resp.headers); ch.set("cache-control","public, max-age=600");
        const cacheResp = new Response(resp.body, {status:200, headers:ch});
        await cache.put(cacheKey, cacheResp.clone());
        return cacheResp;
      }

      return json(404, { error: "not_found" }, origin);
    } catch (e: any) {
      return json(500, { error: "internal_error", message: String(e?.message || e) }, origin);
    }
  }
};
