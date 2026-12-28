/**
 * Dynamic VLESS pool collector (fast, edge-friendly).
 *
 * Fetches fresh ready-to-use vless:// nodes from trusted RF repos via a
 * 4-mirror cascade, probes node liveness/latency in parallel (CF sockets,
 * 1200ms timeout), caches result in Cloudflare caches.default for 10 min,
 * and groups nodes by country (auto-detected from remark flag/code/name/city).
 *
 * IMPORTANT: never rewrite technical params of external vless:// links
 * (sni, pbk, sid, fp, type, path, security, ...). Only the #remark is renamed.
 */

// NOTE: cloudflare:sockets connect() is intentionally NOT used here because it can
// throw in Workers runtime under parallel load. We use a safe fetch-based probe instead.

import { SEED_GENERAL_LINKS, SEED_WHITELIST_LINKS } from "./seed_nodes.ts";

export type DynamicCountryPool = {
  code: string; // ISO-like upper-case code (e.g. DE) or "ZZ" for unknown
  flag: string; // emoji flag or "🌐"
  nameRu: string;
  links: string[];
};

export type DynamicPoolsResult = {
  ok: boolean;
  fetchedAt: string;
  cache: "HIT" | "MISS" | "BYPASS";
  whitelist: string[]; // RF -> world whitelist (vless://), unique, live, sorted by latency
  countries: DynamicCountryPool[]; // grouped general pool, real countries only (no ZZ group), sorted by best latency
  allLiveLinks: string[]; // all live general-pool links (including ZZ) sorted by latency, for AUTO pool
  nativeRuKeys: string[]; // technical keys (link without #remark) from RF-native repositories; worker must pass them unchanged
  sources: { url: string; ok: boolean; count: number; via?: string }[];
};

// RF-focused repositories whose links are already tuned by their authors for Russian networks/whitelists.
// These links must be delivered natively: no fp/sni rewrites, no fragment/noise wrappers, no dialerProxy rescue.
const RF_NATIVE_REPOS: readonly string[] = [
  "igareck/vpn-configs-for-russia",
  "zieng2/wl",
  "NullCoreDeveloper/cyberportal-mirror",
  "kort0881/vpn-vless-configs-russia",
  "aviamastersgh/vpn-free-russia",
];

export function isRuNativeRepo(repo: string): boolean {
  return RF_NATIVE_REPOS.includes(String(repo || "").trim());
}

type FetchCtx = { waitUntil?: (p: Promise<unknown>) => void } | ExecutionContext | undefined;

const CACHE_TTL_SEC = 10 * 60; // 10 minutes
const CACHE_KEY = "https://dynamic-pools.tasko.internal/v3/countries.json";
const FETCH_TIMEOUT_MS = 3500;
const PROBE_TIMEOUT_MS = 1200;
const PROBE_BATCH = 25;

const MIRROR_PREFIXES = [
  "https://raw.githubusercontent.com/",
  "https://codeberg.org/", // needs /raw/branch/ form
  "https://gitlab.com/", // needs /-/raw/ form
  "https://raw.githack.com/",
] as const;

// Source files (repo-relative). Each is fetched through the mirror cascade.
const WHITELIST_FILES: Array<{ repo: string; path: string; limit: number }> = [
  { repo: "igareck/vpn-configs-for-russia", path: "Vless-Reality-White-Lists-Rus-Mobile.txt", limit: 20 },
  { repo: "igareck/vpn-configs-for-russia", path: "WHITE-CIDR-RU-checked.txt", limit: 20 },
  // Audited open whitelist repo (2026-12-24): lightweight RF whitelist vless list.
  { repo: "zieng2/wl", path: "vless_lite.txt", limit: 20 },
];

const GENERAL_FILES: Array<{ repo: string; path: string; limit: number }> = [
  { repo: "igareck/vpn-configs-for-russia", path: "BLACK_VLESS_RUS_mobile.txt", limit: 80 },
  { repo: "kort0881/vpn-vless-configs-russia", path: "output/vless.txt", limit: 60 },
  { repo: "aviamastersgh/vpn-free-russia", path: "verified_configs.txt", limit: 60 },
  { repo: "aviamastersgh/vpn-free-russia", path: "ru_configs.txt", limit: 40 },
  // Audited open list (2026-12-24): universal RF-friendly vless configs.
  { repo: "zieng2/wl", path: "vless_universal.txt", limit: 40 },
];

// High-priority harvested fast Reality pool (GitHub Actions, every 30 min).
const HARVESTED_FAST_FILES: Array<{ repo: string; path: string; limit: number }> = [
  { repo: "murshahsinov-bit/vpn-constructor", path: "generated/fast_reality_pool.json", limit: 30 },
];

const FLAG_RE = /\uD83C[\uDDE6-\uDDFF]\uD83C[\uDDE6-\uDDFF]/u;

function flagToCode(flag: string): string | null {
  const chars = Array.from(flag);
  if (chars.length !== 2) return null;
  const a = chars[0].codePointAt(0)! - 0x1f1e6 + 65;
  const b = chars[1].codePointAt(0)! - 0x1f1e6 + 65;
  if (a < 65 || a > 90 || b < 65 || b > 90) return null;
  return String.fromCharCode(a) + String.fromCharCode(b);
}

function codeToFlag(code: string): string {
  const c = code.trim().toUpperCase();
  if (!/^[A-Z]{2}$/.test(c)) return "🌐";
  return String.fromCodePoint(0x1f1e6 + (c.charCodeAt(0) - 65), 0x1f1e6 + (c.charCodeAt(1) - 65));
}

const CODE_TO_NAME_RU: Record<string, string> = {
  DE: "Германия", NL: "Нидерланды", FI: "Финляндия", US: "США", SE: "Швеция",
  EE: "Эстония", LV: "Латвия", LT: "Литва", PL: "Польша", TR: "Турция",
  KZ: "Казахстан", GB: "Великобритания", UK: "Великобритания", FR: "Франция",
  CH: "Швейцария", AT: "Австрия", CZ: "Чехия", JP: "Япония", SG: "Сингапур",
  HK: "Гонконг", CA: "Канада", RU: "Россия", UA: "Украина", RO: "Румыния",
  BG: "Болгария", HU: "Венгрия", ES: "Испания", IT: "Италия", NO: "Норвегия",
  DK: "Дания", IE: "Ирландия", PT: "Португалия", IN: "Индия", KR: "Корея",
  AU: "Австралия", BR: "Бразилия", AE: "ОАЭ", IL: "Израиль", AM: "Армения",
  GE: "Грузия", MD: "Молдова", CY: "Кипр", SK: "Словакия", SI: "Словения",
  HR: "Хорватия", RS: "Сербия", IS: "Исландия", BE: "Бельгия", LU: "Люксембург",
  GR: "Греция", TH: "Таиланд", VN: "Вьетнам", ID: "Индонезия", MY: "Малайзия",
  ZA: "ЮАР", MX: "Мексика", AR: "Аргентина", CL: "Чили", CO: "Колумбия",
  NZ: "Новая Зеландия", TW: "Тайвань",
};

// Text hints -> code. Order matters (more specific first).
const TEXT_HINTS: Array<{ re: RegExp; code: string }> = [
  { re: /\b(germany|deutschland|германи[яи]|немец|frankfurt|fra\b|berlin|munich|dusseldorf|duesseldorf|nuremberg|falkenstein|hetzner|\.de\b)/iu, code: "DE" },
  { re: /\b(netherlands|holland|нидерланд|голланд|амстердам|amsterdam|ams\b|dronten|meppel|\.nl\b)/iu, code: "NL" },
  { re: /\b(finland|финлянди|финск|хельсинк|helsinki|hel\b|\.fi\b)/iu, code: "FI" },
  { re: /\b(united states|usa\b|u\.s\.a|америк|сша|new york|nyc\b|los angeles|\bla\b|chicago|dallas|miami|seattle|ashburn|silicon|buffalo|atlanta|denver|phoenix|sanjose|san jose|\.us\b)/iu, code: "US" },
  { re: /\b(sweden|швеци|шведск|stockholm|sto\b|\.se\b)/iu, code: "SE" },
  { re: /\b(estonia|эстони|таллин|tallinn|tll\b|\.ee\b)/iu, code: "EE" },
  { re: /\b(latvia|латви|рига|riga|rix\b|\.lv\b)/iu, code: "LV" },
  { re: /\b(lithuania|литв|вильнюс|vilnius|vno\b|\.lt\b)/iu, code: "LT" },
  { re: /\b(poland|польш|польск|warsaw|waw\b|krakow|gdansk|poznan|\.pl\b)/iu, code: "PL" },
  { re: /\b(turkey|turkiye|турци|турецк|istanbul|ist\b|ankara|izmir|\.tr\b)/iu, code: "TR" },
  { re: /\b(kazakhstan|казах|алмат|almaty|astana|alma-?ata|\.kz\b)/iu, code: "KZ" },
  { re: /\b(united kingdom|\buk\b|britain|england|великобрит|англи|лондон|london|lon\b|manchester|coventry|\.uk\b|\.gb\b)/iu, code: "GB" },
  { re: /\b(france|франци|француз|paris|par\b|marseille|roubaix|par\b|sbg\b|rbx\b|gra\b|\.fr\b)/iu, code: "FR" },
  { re: /\b(switzerland|швейцар|zurich|zrh\b|geneva|bern|basel|\.ch\b)/iu, code: "CH" },
  { re: /\b(austria|австри|vienna|vie\b|wien|\.at\b)/iu, code: "AT" },
  { re: /\b(czech|чехи|праг|prague|prg\b|\.cz\b)/iu, code: "CZ" },
  { re: /\b(japan|япони|токи|tokyo|tyo\b|osaka|\.jp\b)/iu, code: "JP" },
  { re: /\b(singapore|сингапур|\bsgp\b|sin\b|\.sg\b)/iu, code: "SG" },
  { re: /\b(hong\s*kong|гонконг|\bhkg\b|\bhk\b)/iu, code: "HK" },
  { re: /\b(canada|канад|toronto|montreal|vancouver|yul\b|yyz\b|\.ca\b)/iu, code: "CA" },
  { re: /\b(russia|росси|москв|moscow|mow\b|petersburg|spb\b|led\b|\.ru\b|\.su\b|\.рф\b)/iu, code: "RU" },
  { re: /\b(ukraine|украин|kyiv|kiev|iev\b|kharkiv|odesa|\.ua\b)/iu, code: "UA" },
  { re: /\b(romania|румын|bucharest|buh\b|otp\b|\.ro\b)/iu, code: "RO" },
  { re: /\b(bulgaria|болгар|sofia|sof\b|\.bg\b)/iu, code: "BG" },
  { re: /\b(hungary|венгр|budapest|bud\b|\.hu\b)/iu, code: "HU" },
  { re: /\b(spain|испан|madrid|mad\b|barcelona|bcn\b|\.es\b)/iu, code: "ES" },
  { re: /\b(italy|итали|milan|mil\b|rome|rom\b|\.it\b)/iu, code: "IT" },
  { re: /\b(norway|норвег|oslo|osl\b|\.no\b)/iu, code: "NO" },
  { re: /\b(denmark|дани[яи]|датск|copenhagen|cph\b|\.dk\b)/iu, code: "DK" },
  { re: /\b(ireland|ирланд|dublin|dub\b|\.ie\b)/iu, code: "IE" },
  { re: /\b(portugal|португал|lisbon|lis\b|porto|\.pt\b)/iu, code: "PT" },
  { re: /\b(india|инди[яи]|mumbai|bom\b|delhi|blr\b|\.in\b)/iu, code: "IN" },
  { re: /\b(korea|коре[яи]|seoul|icn\b|\.kr\b)/iu, code: "KR" },
  { re: /\b(australia|австрали|sydney|syd\b|melbourne|\.au\b)/iu, code: "AU" },
  { re: /\b(brazil|бразил|sao paulo|gru\b|\.br\b)/iu, code: "BR" },
  { re: /\b(emirates|дуба[йи]|араб|dubai|dxb\b|\buae\b|abu dhabi|\.ae\b)/iu, code: "AE" },
  { re: /\b(israel|израил|tel aviv|tlv\b|\.il\b)/iu, code: "IL" },
  { re: /\b(armenia|армени|yerevan|evn\b|\.am\b)/iu, code: "AM" },
  { re: /\b(georgia|грузи|tbilisi|tbs\b|\.ge\b)/iu, code: "GE" },
  { re: /\b(moldova|молдав|chisinau|kiv\b|\.md\b)/iu, code: "MD" },
  { re: /\b(cyprus|кипр|nicosia|lca\b|\.cy\b)/iu, code: "CY" },
  { re: /\b(slovakia|словаки|bratislava|bts\b|\.sk\b)/iu, code: "SK" },
  { re: /\b(slovenia|словени|ljubljana|lju\b|\.si\b)/iu, code: "SI" },
  { re: /\b(croatia|хорват|zagreb|zag\b|\.hr\b)/iu, code: "HR" },
  { re: /\b(serbia|серби|belgrade|beg\b|\.rs\b)/iu, code: "RS" },
  { re: /\b(greece|греци|athens|ath\b|\.gr\b)/iu, code: "GR" },
  { re: /\b(belgium|бельги|brussels|bru\b|\.be\b)/iu, code: "BE" },
  { re: /\b(luxembourg|люксембург|lux\b|\.lu\b)/iu, code: "LU" },
  { re: /\b(iceland|исланд|reykjavik|kef\b|\.is\b)/iu, code: "IS" },
  { re: /\b(mexico|мексик|queretaro|mexico city|\.mx\b)/iu, code: "MX" },
  { re: /\b(thailand|таиланд|bangkok|bkk\b|\.th\b)/iu, code: "TH" },
  { re: /\b(vietnam|вьетнам|hanoi|sgn\b|\.vn\b)/iu, code: "VN" },
  { re: /\b(indonesia|индонез|jakarta|cgk\b|\.id\b)/iu, code: "ID" },
  { re: /\b(malaysia|малайз|kuala lumpur|kul\b|\.my\b)/iu, code: "MY" },
  { re: /\b(south africa|юар|johannesburg|jnb\b|\.za\b)/iu, code: "ZA" },
  { re: /\b(taiwan|тайван|taipei|tpe\b|\.tw\b)/iu, code: "TW" },
];

function normalizeRemark(raw: string): string {
  let s = (raw || "").trim();
  if (!s) return "";
  for (let i = 0; i < 2; i++) {
    try {
      const dec = decodeURIComponent(s.replace(/\+/g, "%20"));
      if (dec === s) break;
      s = dec;
    } catch {
      break;
    }
  }
  return s;
}

export function detectCountryFromRemark(remark: string): { code: string; flag: string; nameRu: string } {
  const text = normalizeRemark(remark);

  // 1) Unicode Regional Indicator flag (universal, covers any country)
  const flagMatch = text.match(FLAG_RE);
  if (flagMatch) {
    const flag = flagMatch[0];
    const code = flagToCode(flag);
    if (code) {
      const normCode = code === "UK" ? "GB" : code;
      return {
        code: normCode,
        flag: codeToFlag(normCode),
        nameRu: CODE_TO_NAME_RU[normCode] || CODE_TO_NAME_RU[code] || normCode,
      };
    }
  }

  // 2) Explicit text hints / names / cities / TLDs
  for (const hint of TEXT_HINTS) {
    if (hint.re.test(text)) {
      const code = hint.code === "UK" ? "GB" : hint.code;
      return { code, flag: codeToFlag(code), nameRu: CODE_TO_NAME_RU[code] || code };
    }
  }

  // 3) Standalone 2-letter code token (DE, NL, US, ...)
  const codeMatch = text.match(/(?:^|[^A-Za-z])([A-Z]{2})(?:[^A-Za-z]|$)/);
  if (codeMatch) {
    const code = codeMatch[1].toUpperCase();
    if (CODE_TO_NAME_RU[code]) {
      const norm = code === "UK" ? "GB" : code;
      return { code: norm, flag: codeToFlag(norm), nameRu: CODE_TO_NAME_RU[norm] || norm };
    }
  }

  return { code: "ZZ", flag: "🌐", nameRu: "Другие" };
}

function mirrorUrlsFor(repo: string, path: string): string[] {
  const cleanPath = path.replace(/^\/+/, "");
  const [owner, name] = repo.split("/", 2);
  if (!owner || !name) return [];
  return [
    `https://raw.githubusercontent.com/${owner}/${name}/main/${cleanPath}`,
    `https://codeberg.org/${owner}/${name}/raw/branch/main/${cleanPath}`,
    `https://gitlab.com/${owner}/${name}/-/raw/main/${cleanPath}`,
    `https://raw.githack.com/${owner}/${name}/main/${cleanPath}`,
  ];
}

function isSecureVlessLink(link: string): boolean {
  try {
    const u = new URL(String(link || "").trim());
    if (u.protocol.toLowerCase() !== "vless:") return false;
    const q = u.searchParams;
    const security = String(q.get("security") || "").trim().toLowerCase();
    // New Xray cores reject public VLESS without TLS/Reality encryption.
    if (security !== "tls" && security !== "reality") return false;
    if (security === "reality") {
      const pbk = String(q.get("pbk") || q.get("publicKey") || "").trim();
      if (!pbk) return false;
    }
    return true;
  } catch {
    return false;
  }
}

function extractVlessLinks(text: string, limit: number): string[] {
  if (!text) return [];
  const out: string[] = [];
  const seen = new Set<string>();
  const re = /vless:\/\/[^\s"'<>]+/giu;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    let link = m[0].trim();
    link = link.replace(/[),.;\]]+$/g, "");
    if (!link.toLowerCase().startsWith("vless://")) continue;
    if (!isSecureVlessLink(link)) continue;
    const at = link.indexOf("@");
    if (at < 0) continue;
    const afterAt = link.slice(at + 1);
    if (!/^[^\s/?#]+/.test(afterAt)) continue;
    const key = link.split("#")[0];
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(link);
    if (out.length >= limit) break;
  }
  return out;
}

async function fetchTextWithTimeout(url: string, timeoutMs: number): Promise<string> {
  const res = await fetch(url, {
    method: "GET",
    headers: {
      "user-agent": "tasko-worker/1.0",
      accept: "text/plain,*/*",
    },
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const text = await res.text();
  if (!text || text.length < 16) throw new Error("empty");
  if (!text.toLowerCase().includes("vless://")) throw new Error("no_vless");
  return text;
}

async function fetchFileViaMirrors(
  repo: string,
  path: string,
  limit: number,
): Promise<{ links: string[]; source: { url: string; ok: boolean; count: number; via?: string } }> {
  const urls = mirrorUrlsFor(repo, path);
  const source = { url: `${repo}/${path}`, ok: false, count: 0, via: undefined as string | undefined };
  for (const url of urls) {
    try {
      const text = await fetchTextWithTimeout(url, FETCH_TIMEOUT_MS);
      const links = extractVlessLinks(text, limit);
      if (links.length > 0) {
        source.ok = true;
        source.count = links.length;
        source.via = url;
        return { links, source };
      }
    } catch {
      // try next mirror
    }
  }
  return { links: [], source };
}

function renameVlessRemark(link: string, remark: string): string {
  try {
    const u = new URL(link);
    u.hash = "#" + encodeURIComponent(remark);
    return u.toString();
  } catch {
    const base = link.split("#")[0];
    return base + "#" + encodeURIComponent(remark);
  }
}

function uniqueLinks(links: string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const raw of links) {
    const link = String(raw || "").trim();
    if (!link.toLowerCase().startsWith("vless://")) continue;
    if (!isSecureVlessLink(link)) continue;
    const key = link.split("#")[0];
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(link);
  }
  return out;
}

function fastNodeScore(link: string): number {
  // Higher = likely faster/more stable. Used to probe/sort candidates before real latency is known.
  try {
    const u = new URL(link);
    const q = u.searchParams;
    const port = Number(u.port || "443");
    const sec = (q.get("security") || "").toLowerCase();
    const type = (q.get("type") || q.get("net") || "tcp").toLowerCase();
    const sni = (q.get("sni") || q.get("host") || u.hostname || "").toLowerCase();
    let score = 0;
    if (port === 443) score += 40;
    else if (port === 8443 || port === 2053 || port === 2083 || port === 2087 || port === 2096) score += 20;
    if (sec === "reality") score += 35;
    else if (sec === "tls") score += 25;
    if (q.get("pbk")) score += 10;
    if (type === "tcp") score += 10;
    else if (type === "ws" || type === "grpc" || type === "httpupgrade" || type === "xhttp" || type === "splithttp") score += 8;
    if (sni && !sni.endsWith(".ru") && !sni.endsWith(".su") && !sni.endsWith(".xn--p1ai")) score += 5;
    if (/google|cloudflare|microsoft|apple|yahoo|discord|github|whatsapp|telegram|www\.|youtu|cdn/i.test(sni)) score += 10;
    if (port > 10000 && port !== 443 && port !== 8443) score -= 10;
    return score;
  } catch {
    return 0;
  }
}

function preRankByLikelySpeed(links: string[]): string[] {
  return [...links].sort((a, b) => (fastNodeScore(b) - fastNodeScore(a)) || a.localeCompare(b));
}

function hostPortFromVless(link: string): { host: string; port: number } | null {
  try {
    const u = new URL(link);
    const host = (u.hostname || "").trim();
    const port = Number(u.port || "443");
    if (!host || !Number.isFinite(port) || port <= 0) return null;
    return { host, port };
  } catch {
    return null;
  }
}

async function probeOneLatencyMs(link: string, timeoutMs: number): Promise<number | null> {
  const hp = hostPortFromVless(link);
  if (!hp) return null;
  const started = Date.now();
  try {
    // Safe Workers-compatible probe: any HTTP response (even 400/404/502) means host is reachable.
    await fetch(`https://${hp.host}:${hp.port}/`, {
      method: "GET",
      redirect: "manual",
      signal: AbortSignal.timeout(timeoutMs),
    });
    const ms = Date.now() - started;
    if (ms < 0 || ms > timeoutMs) return null;
    return ms;
  } catch {
    // Network error / timeout => discard (per safety rule)
    return null;
  }
}

export async function probeNodesLatency(links: string[], timeoutMs = PROBE_TIMEOUT_MS): Promise<Map<string, number>> {
  const out = new Map<string, number>();
  const unique = uniqueLinks(links).slice(0, 30);
  // Probe in small batches (10) to respect Workers subrequest limits; timeout 1000ms each.
  for (let i = 0; i < unique.length; i += 10) {
    const batch = unique.slice(i, i + 10);
    const settled = await Promise.allSettled(batch.map(async (link) => {
      const ms = await probeOneLatencyMs(link, Math.min(timeoutMs, 1000));
      return { link, ms };
    }));
    for (const r of settled) {
      if (r.status !== "fulfilled") continue;
      const ms = r.value.ms;
      if (typeof ms === "number" && Number.isFinite(ms) && ms >= 0 && ms <= Math.min(timeoutMs, 1000)) {
        out.set(r.value.link.split("#")[0], ms);
      }
    }
  }
  return out;
}

function sortByLatency<T extends { link: string }>(items: T[], latencyByKey: Map<string, number>): T[] {
  return [...items].sort((a, b) => {
    const ka = a.link.split("#")[0];
    const kb = b.link.split("#")[0];
    const la = latencyByKey.has(ka) ? (latencyByKey.get(ka) as number) : Number.POSITIVE_INFINITY;
    const lb = latencyByKey.has(kb) ? (latencyByKey.get(kb) as number) : Number.POSITIVE_INFINITY;
    if (la !== lb) return la - lb;
    return a.link.localeCompare(b.link);
  });
}

function buildCountryPools(
  generalLinks: string[],
  maxTotal: number,
  latencyByKey: Map<string, number>,
  probedKeys?: Set<string>,
): DynamicCountryPool[] {
  const grouped = new Map<string, { code: string; flag: string; nameRu: string; items: Array<{ link: string; latencyMs: number }> }>();
  const unique = uniqueLinks(generalLinks).slice(0, maxTotal);
  for (const link of unique) {
    const key = link.split("#")[0];
    const latencyMs = latencyByKey.get(key);
    const wasProbed = probedKeys ? probedKeys.has(key) : false;
    // Drop only nodes that were probed and failed. Keep unprobed nodes as unknown-latency.
    if (wasProbed && typeof latencyMs !== "number") continue;
    const effectiveLatency = typeof latencyMs === "number" ? latencyMs : 9999;
    let remark = "";
    try { remark = decodeURIComponent(new URL(link).hash.replace(/^#/, "")); } catch { remark = link.split("#")[1] || ""; }
    const det = detectCountryFromRemark(remark);
    const code = (det.code || "ZZ").toUpperCase();
    if (code === "ZZ") {
      // Do not create a separate "Другие" profile group, but keep node eligible for AUTO by skipping here only from groups.
      continue;
    }
    let g = grouped.get(code);
    if (!g) {
      g = { code, flag: det.flag, nameRu: det.nameRu, items: [] };
      grouped.set(code, g);
    }
    const displayName = `${g.flag} ${g.nameRu}`.trim();
    g.items.push({ link: renameVlessRemark(link, displayName), latencyMs: effectiveLatency });
  }

  const arr = Array.from(grouped.values())
    .filter((g) => g.items.length > 0)
    .map((g) => {
      g.items.sort((a, b) => (a.latencyMs - b.latencyMs) || (fastNodeScore(b.link) - fastNodeScore(a.link)) || a.link.localeCompare(b.link));
      return {
        code: g.code,
        flag: g.flag,
        nameRu: g.nameRu,
        links: g.items.map((x) => x.link),
        _best: g.items[0]?.latencyMs ?? 99999,
        _count: g.items.length,
      } as DynamicCountryPool & { _best: number; _count: number };
    });

  // sort by best ping first, then by count desc
  arr.sort((a: any, b: any) => (a._best - b._best) || (b._count - a._count) || a.nameRu.localeCompare(b.nameRu, "ru"));
  return arr.map(({ _best, _count, ...rest }: any) => rest as DynamicCountryPool);
}

function buildSeededPools(): DynamicPoolsResult {
  const probeMap = new Map<string, number>();
  const probedKeys = new Set<string>();
  const wl = uniqueLinks(SEED_WHITELIST_LINKS).filter((l) => l.startsWith("vless://")).slice(0, 20);
  const general = uniqueLinks(SEED_GENERAL_LINKS).filter((l) => l.startsWith("vless://")).slice(0, 120);
  const countries = buildCountryPools(general, 120, probeMap, probedKeys);
  const allLiveLinks = uniqueLinks(general).slice(0, 120);
  return {
    ok: wl.length > 0 || countries.length > 0 || allLiveLinks.length > 0,
    fetchedAt: new Date().toISOString(),
    cache: "MISS",
    whitelist: wl,
    countries,
    allLiveLinks,
    nativeRuKeys: Array.from(new Set(wl.map((l) => l.split("#")[0]).filter(Boolean))),
    sources: [{ url: "bundled:seed_nodes", ok: true, count: wl.length + general.length, via: "seed" }],
  };
}

export async function fetchDynamicCountryPools(ctx?: FetchCtx, opts?: { fast?: boolean; banSet?: Set<string>; isBanned?: (link: string) => boolean }): Promise<DynamicPoolsResult> {
  const fast = opts?.fast === true;
  const banSet = opts?.banSet;
  const isBannedFn = opts?.isBanned;
  const isBannedLink = (link: string): boolean => {
    try {
      if (isBannedFn && isBannedFn(link)) return true;
      if (!banSet || !banSet.size) return false;
      const raw = String(link || "").trim();
      if (!raw) return false;
      if (banSet.has(raw) || banSet.has(raw.split("#")[0])) return true;
      const u = new URL(raw);
      const host = (u.hostname || "").toLowerCase();
      const id = decodeURIComponent(u.username || "").toLowerCase();
      if (host && banSet.has(host)) return true;
      if (id && banSet.has(id)) return true;
      for (const b of banSet) {
        const bb = String(b || "").toLowerCase();
        if (!bb) continue;
        if (host && (bb === host || bb.includes(host) || host.includes(bb))) return true;
        if (id && bb === id) return true;
      }
      return false;
    } catch { return false; }
  };
  try {
  const cache = (caches as any)?.default;
  if (cache) {
    try {
      const hit = await cache.match(CACHE_KEY);
      if (hit) {
        const data = (await hit.json()) as DynamicPoolsResult;
        if (!Array.isArray(data.nativeRuKeys)) data.nativeRuKeys = [];
        data.cache = "HIT";
        return data;
      }
    } catch {
      // ignore cache read errors
    }
  }

  // Fast mode (user-facing /sub): never block on external fetch/probing on cold cache.
  // Return bundled seed pools so feed always has full profile set; caller warms fresh pools in background.
  if (fast) {
    return buildSeededPools();
  }

  const withRepo = (f: { repo: string; path: string; limit: number }) =>
    fetchFileViaMirrors(f.repo, f.path, f.limit).then((r) => ({ ...r, repo: f.repo }));
  const harvestedJobs = HARVESTED_FAST_FILES.map(withRepo);
  const whitelistJobs = WHITELIST_FILES.map(withRepo);
  const generalJobs = GENERAL_FILES.map(withRepo);

  const [harvestedSettled, whitelistSettled, generalSettled] = await Promise.all([
    Promise.allSettled(harvestedJobs),
    Promise.allSettled(whitelistJobs),
    Promise.allSettled(generalJobs),
  ]);

  const sources: DynamicPoolsResult["sources"] = [];
  const harvestedLinks: string[] = [];
  const whitelistLinks: string[] = [];
  const generalLinks: string[] = [];
  const nativeRuKeySet = new Set<string>();
  const rememberNative = (repo: string, links: string[]) => {
    if (!isRuNativeRepo(repo)) return;
    for (const l of links) {
      const key = String(l || "").trim().split("#")[0];
      if (key) nativeRuKeySet.add(key);
    }
  };

  for (const r of harvestedSettled) {
    if (r.status === "fulfilled") { sources.push(r.value.source); harvestedLinks.push(...r.value.links); rememberNative(r.value.repo, r.value.links); }
    else { sources.push({ url: "harvested:unknown", ok: false, count: 0 }); }
  }
  for (const r of whitelistSettled) {
    if (r.status === "fulfilled") { sources.push(r.value.source); whitelistLinks.push(...r.value.links); rememberNative(r.value.repo, r.value.links); }
    else { sources.push({ url: "whitelist:unknown", ok: false, count: 0 }); }
  }
  for (const r of generalSettled) {
    if (r.status === "fulfilled") { sources.push(r.value.source); generalLinks.push(...r.value.links); rememberNative(r.value.repo, r.value.links); }
    else { sources.push({ url: "general:unknown", ok: false, count: 0 }); }
  }

  // Harvested fast Reality pool is highest priority (pre-probed by CI, freshest/fastest).
  const harvestedUnique = preRankByLikelySpeed(uniqueLinks(harvestedLinks)).slice(0, 30);
  // Pre-rank by likely speed (port/Reality/TLS/SNI) so fastest candidates go first even before probing.
  // Whitelist must come from live RF whitelist repos only; the harvested snapshot can contain stale entries that outrank SNI-dependent native nodes.
  const whitelistUnique = preRankByLikelySpeed(uniqueLinks(whitelistLinks)).slice(0, 80);
  const generalUnique = preRankByLikelySpeed(uniqueLinks([...harvestedUnique, ...generalLinks])).slice(0, 500);

  // Probe top likely-fast unique candidates in batches of 10 (Workers subrequest limit). Others kept as unknown-latency.
  const probeCandidates = preRankByLikelySpeed(uniqueLinks([...whitelistUnique, ...generalUnique])).slice(0, 30);
  const probeMap = await probeNodesLatency(probeCandidates, PROBE_TIMEOUT_MS);
  const probedKeys = new Set(probeCandidates.map((l) => l.split("#")[0]));

  // Whitelist: fetch-based probe cannot validate SNI-dependent Reality/TLS endpoints and can
  // false-negative live RF whitelist nodes, so keep all port-valid candidates; probed-alive first.
  const whitelistUniqueFiltered = whitelistUnique.filter((l) => !isBannedLink(l));
  const generalUniqueFiltered = generalUnique.filter((l) => !isBannedLink(l));

  const wlLive = whitelistUniqueFiltered
    .map((link) => {
      const key = link.split("#")[0];
      const latencyMs = probeMap.get(key);
      const wasProbed = probedKeys.has(key);
      return { link, latencyMs, wasProbed };
    })
    .sort((a, b) => {
      // Ignore fetch-to-IP probe latency for the whitelist: plain HTTPS IPs answer fetch even when
      // they are not valid SNI-dependent Reality/VLESS endpoints, which used to push live nodes out.
      const sr = (link: string): number => {
        try {
          const u = new URL(link); const q = u.searchParams;
          const net = (q.get("type") || q.get("net") || "tcp").toLowerCase();
          const sec = (q.get("security") || "").toLowerCase();
          const port = Number(u.port || 443);
          let r = 0;
          if (port === 443 || port === 8443) r += 20;
          if (sec === "reality") r += 20; else if (sec === "tls") r += 5;
          if (net === "tcp" || net === "grpc") r += 15; else if (net === "raw") r += 4; else if (net === "ws") r += 6;
          return r;
        } catch { return 0; }
      };
      const sa = fastNodeScore(a.link) + sr(a.link);
      const sb = fastNodeScore(b.link) + sr(b.link);
      if (sa !== sb) return sb - sa;
      return a.link.localeCompare(b.link);
    })
    .map((x) => x.link)
    .slice(0, 15);

  // General: group by country; drop probed-dead, keep probed-alive + unprobed. Unlimited countries.
  const countries = buildCountryPools(generalUniqueFiltered, 500, probeMap, probedKeys);

  // All live general links (including ZZ) sorted by latency for AUTO pool (drop probed-dead, keep unprobed)
  const allLiveLinks = generalUniqueFiltered
    .map((link) => {
      const key = link.split("#")[0];
      const latencyMs = probeMap.get(key);
      const wasProbed = probedKeys.has(key);
      return { link, latencyMs, wasProbed };
    })
    .filter((x) => (x.wasProbed ? typeof x.latencyMs === "number" : true))
    .sort((a, b) => {
      const la = typeof a.latencyMs === "number" ? a.latencyMs : Number.POSITIVE_INFINITY;
      const lb = typeof b.latencyMs === "number" ? b.latencyMs : Number.POSITIVE_INFINITY;
      if (la !== lb) return la - lb;
      const sa = fastNodeScore(a.link);
      const sb = fastNodeScore(b.link);
      if (sa !== sb) return sb - sa;
      return a.link.localeCompare(b.link);
    })
    .map((x) => x.link)
    .slice(0, 180);

  let result: DynamicPoolsResult = {
    ok: wlLive.length > 0 || countries.some((c) => c.links.length > 0) || allLiveLinks.length > 0,
    fetchedAt: new Date().toISOString(),
    cache: "MISS",
    whitelist: wlLive,
    countries,
    allLiveLinks,
    nativeRuKeys: Array.from(nativeRuKeySet),
    sources,
  };

  // Never return empty pools: fall back to bundled seed so /sub feed always has full profile set.
  if (!result.whitelist.length || !result.countries.length || !result.allLiveLinks.length) {
    const seed = buildSeededPools();
    if (!result.whitelist.length) result.whitelist = seed.whitelist;
    if (!result.countries.length) result.countries = seed.countries;
    if (!result.allLiveLinks.length) result.allLiveLinks = seed.allLiveLinks;
    if (!result.sources.length) result.sources = seed.sources;
    result.nativeRuKeys = Array.from(new Set([...(result.nativeRuKeys || []), ...(seed.nativeRuKeys || [])]));
    result.ok = result.whitelist.length > 0 || result.countries.length > 0 || result.allLiveLinks.length > 0;
  }

  if (cache) {
    try {
      const resp = new Response(JSON.stringify(result), {
        headers: {
          "content-type": "application/json; charset=utf-8",
          "cache-control": `public, max-age=${CACHE_TTL_SEC}`,
        },
      });
      // Await the write so admin warm/refresh requests persist the pools before returning.
      await cache.put(CACHE_KEY, resp).catch(() => null);
    } catch {
      // ignore cache write errors
    }
  }

  return result;
  } catch {
    // Never throw: subscription must still return 200 with Alwaysdata + bundled seed fallback.
    return buildSeededPools();
  }
}

/**
 * Convenience: return a flat list of general-pool vless:// links (unique), live+sorted.
 */
export async function fetchDynamicGeneralLinks(ctx?: FetchCtx, limit = 100): Promise<string[]> {
  const pools = await fetchDynamicCountryPools(ctx);
  const all: string[] = [];
  for (const c of pools.countries) all.push(...c.links);
  return uniqueLinks(all).slice(0, limit);
}

/**
 * Convenience: return whitelist vless:// links (unique), live+sorted.
 */
export async function fetchDynamicWhitelistLinks(ctx?: FetchCtx, limit = 15): Promise<string[]> {
  const pools = await fetchDynamicCountryPools(ctx);
  return uniqueLinks(pools.whitelist).slice(0, limit);
}
