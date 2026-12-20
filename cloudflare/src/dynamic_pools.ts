/**
 * Dynamic VLESS pool collector (fast, edge-friendly).
 *
 * Fetches fresh ready-to-use vless:// nodes from trusted RF repos via a
 * 4-mirror cascade, caches the result in Cloudflare caches.default for 15 min,
 * and groups nodes by country (auto-detected from remark flag/code/name).
 *
 * IMPORTANT: never rewrite technical params of external vless:// links
 * (sni, pbk, sid, fp, type, path, security, ...). Only the #remark is renamed.
 */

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
  whitelist: string[]; // RF -> world whitelist (vless://), unique
  countries: DynamicCountryPool[]; // grouped general pool, sorted desc by links count
  sources: { url: string; ok: boolean; count: number; via?: string }[];
};

type FetchCtx = { waitUntil?: (p: Promise<unknown>) => void } | ExecutionContext | undefined;

const CACHE_TTL_SEC = 15 * 60; // 15 minutes
const CACHE_KEY = "https://dynamic-pools.tasko.internal/v1/countries.json";
const FETCH_TIMEOUT_MS = 3500;

const MIRROR_PREFIXES = [
  "https://raw.githubusercontent.com/",
  "https://codeberg.org/", // needs /raw/branch/ form
  "https://gitlab.com/", // needs /-/raw/ form
  "https://raw.githack.com/",
] as const;

// Source files (repo-relative). Each is fetched through the mirror cascade.
const WHITELIST_FILES: Array<{ repo: string; path: string; limit: number }> = [
  { repo: "igareck/vpn-configs-for-russia", path: "Vless-Reality-White-Lists-Rus-Mobile.txt", limit: 15 },
  { repo: "igareck/vpn-configs-for-russia", path: "WHITE-CIDR-RU-checked.txt", limit: 15 },
];

const GENERAL_FILES: Array<{ repo: string; path: string; limit: number }> = [
  { repo: "igareck/vpn-configs-for-russia", path: "BLACK_VLESS_RUS_mobile.txt", limit: 60 },
  { repo: "kort0881/vpn-vless-configs-russia", path: "output/vless.txt", limit: 40 },
  { repo: "aviamastersgh/vpn-free-russia", path: "verified_configs.txt", limit: 40 },
  { repo: "aviamastersgh/vpn-free-russia", path: "ru_configs.txt", limit: 20 },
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
  DE: "Германия",
  NL: "Нидерланды",
  FI: "Финляндия",
  US: "США",
  SE: "Швеция",
  EE: "Эстония",
  LV: "Латвия",
  LT: "Литва",
  PL: "Польша",
  TR: "Турция",
  KZ: "Казахстан",
  GB: "Великобритания",
  UK: "Великобритания",
  FR: "Франция",
  CH: "Швейцария",
  AT: "Австрия",
  CZ: "Чехия",
  JP: "Япония",
  SG: "Сингапур",
  HK: "Гонконг",
  CA: "Канада",
  RU: "Россия",
  UA: "Украина",
  RO: "Румыния",
  BG: "Болгария",
  HU: "Венгрия",
  ES: "Испания",
  IT: "Италия",
  NO: "Норвегия",
  DK: "Дания",
  IE: "Ирландия",
  PT: "Португалия",
  IN: "Индия",
  KR: "Корея",
  AU: "Австралия",
  BR: "Бразилия",
  AE: "ОАЭ",
  IL: "Израиль",
  AM: "Армения",
  GE: "Грузия",
  MD: "Молдова",
  CY: "Кипр",
  SK: "Словакия",
  SI: "Словения",
  HR: "Хорватия",
  RS: "Сербия",
  IS: "Исландия",
  BE: "Бельгия",
  LU: "Люксембург",
  GR: "Греция",
  TH: "Таиланд",
  VN: "Вьетнам",
  ID: "Индонезия",
  MY: "Малайзия",
  ZA: "ЮАР",
};

// Text hints -> code. Order matters (more specific first).
const TEXT_HINTS: Array<{ re: RegExp; code: string }> = [
  { re: /\b(germany|deutschland|германи[яи]|немец)/iu, code: "DE" },
  { re: /\b(netherlands|holland|нидерланд|голланд|амстердам|amsterdam)/iu, code: "NL" },
  { re: /\b(finland|финлянди|финск|хельсинк|helsinki)/iu, code: "FI" },
  { re: /\b(united states|usa\b|u\.s\.a|америк|сша|new york|los angeles|chicago|dallas|miami|seattle)/iu, code: "US" },
  { re: /\b(sweden|швеци|шведск|stockholm)/iu, code: "SE" },
  { re: /\b(estonia|эстони|таллин|tallinn)/iu, code: "EE" },
  { re: /\b(latvia|латви|рига|riga)/iu, code: "LV" },
  { re: /\b(lithuania|литв|вильнюс|vilnius)/iu, code: "LT" },
  { re: /\b(poland|польш|польск|warsaw|krakow)/iu, code: "PL" },
  { re: /\b(turkey|turkiye|турци|турецк|istanbul)/iu, code: "TR" },
  { re: /\b(kazakhstan|казах|алмат|astana)/iu, code: "KZ" },
  { re: /\b(united kingdom|\buk\b|britain|england|великобрит|англи|лондон|london)/iu, code: "GB" },
  { re: /\b(france|франци|француз|paris)/iu, code: "FR" },
  { re: /\b(switzerland|швейцар|zurich|geneva)/iu, code: "CH" },
  { re: /\b(austria|австри|vienna|wien)/iu, code: "AT" },
  { re: /\b(czech|чехи|праг|prague)/iu, code: "CZ" },
  { re: /\b(japan|япони|токи|tokyo)/iu, code: "JP" },
  { re: /\b(singapore|сингапур)/iu, code: "SG" },
  { re: /\b(hong\s*kong|гонконг|\bhk\b)/iu, code: "HK" },
  { re: /\b(canada|канад|toronto|montreal|vancouver)/iu, code: "CA" },
  { re: /\b(russia|росси|москв|moscow|petersburg)/iu, code: "RU" },
  { re: /\b(ukraine|украин|kyiv|kiev)/iu, code: "UA" },
  { re: /\b(romania|румын|bucharest)/iu, code: "RO" },
  { re: /\b(bulgaria|болгар|sofia)/iu, code: "BG" },
  { re: /\b(hungary|венгр|budapest)/iu, code: "HU" },
  { re: /\b(spain|испан|madrid|barcelona)/iu, code: "ES" },
  { re: /\b(italy|итали|milan|rome)/iu, code: "IT" },
  { re: /\b(norway|норвег|oslo)/iu, code: "NO" },
  { re: /\b(denmark|дани[яи]|датск|copenhagen)/iu, code: "DK" },
  { re: /\b(ireland|ирланд|dublin)/iu, code: "IE" },
  { re: /\b(portugal|португал|lisbon)/iu, code: "PT" },
  { re: /\b(india|инди[яи]|mumbai)/iu, code: "IN" },
  { re: /\b(korea|коре[яи]|seoul)/iu, code: "KR" },
  { re: /\b(australia|австрали|sydney)/iu, code: "AU" },
  { re: /\b(brazil|бразил|sao paulo)/iu, code: "BR" },
  { re: /\b(emirates|дуба[йи]|араб|dubai|\buae\b)/iu, code: "AE" },
  { re: /\b(israel|израил|tel aviv)/iu, code: "IL" },
  { re: /\b(armenia|армени|yerevan)/iu, code: "AM" },
  { re: /\b(georgia|грузи|tbilisi)/iu, code: "GE" },
  { re: /\b(moldova|молдав|chisinau)/iu, code: "MD" },
];

function normalizeRemark(raw: string): string {
  let s = (raw || "").trim();
  if (!s) return "";
  // decode percent-encoding safely (may be double-encoded in some lists)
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

  // 2) Explicit text hints / names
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
  // repo like "owner/name", path like "dir/file.txt"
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

function extractVlessLinks(text: string, limit: number): string[] {
  if (!text) return [];
  const out: string[] = [];
  const seen = new Set<string>();
  // Match vless://... until whitespace or end
  const re = /vless:\/\/[^\s"'<>]+/giu;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    let link = m[0].trim();
    // strip trailing punctuation that sometimes sticks to URLs in markdown
    link = link.replace(/[),.;\]]+$/g, "");
    if (!link.toLowerCase().startsWith("vless://")) continue;
    // basic sanity: must have @ and host:port
    const at = link.indexOf("@");
    if (at < 0) continue;
    const afterAt = link.slice(at + 1);
    if (!/^[^\s/?#]+/.test(afterAt)) continue;
    const key = link.split("#")[0]; // dedupe by technical identity (ignore remark)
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
  // cheap guard: must contain vless:// somewhere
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
      // got text but no vless links -> try next mirror (file may be wrong content)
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
    const key = link.split("#")[0];
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(link);
  }
  return out;
}

function buildCountryPools(generalLinks: string[], maxTotal: number): DynamicCountryPool[] {
  const grouped = new Map<string, { code: string; flag: string; nameRu: string; links: string[] }>();
  for (const link of uniqueLinks(generalLinks).slice(0, maxTotal)) {
    let remark = "";
    try {
      remark = decodeURIComponent(new URL(link).hash.replace(/^#/, ""));
    } catch {
      remark = link.split("#")[1] || "";
    }
    const det = detectCountryFromRemark(remark);
    const code = det.code || "ZZ";
    let g = grouped.get(code);
    if (!g) {
      g = { code, flag: det.flag, nameRu: det.nameRu, links: [] };
      grouped.set(code, g);
    }
    // Keep original technical params; normalize remark to a stable readable form.
    const displayName = `${g.flag} ${g.nameRu}`.trim();
    g.links.push(renameVlessRemark(link, displayName));
  }

  // drop empty (defensive) and sort desc by node count, then by name
  const arr = Array.from(grouped.values()).filter((g) => g.links.length > 0);
  arr.sort((a, b) => (b.links.length - a.links.length) || a.nameRu.localeCompare(b.nameRu, "ru"));
  return arr;
}

export async function fetchDynamicCountryPools(ctx?: FetchCtx): Promise<DynamicPoolsResult> {
  const cache = (caches as any)?.default;
  if (cache) {
    try {
      const hit = await cache.match(CACHE_KEY);
      if (hit) {
        const data = (await hit.json()) as DynamicPoolsResult;
        data.cache = "HIT";
        return data;
      }
    } catch {
      // ignore cache read errors
    }
  }

  // Fetch all sources in parallel; each source tries mirrors in order (cascade).
  const whitelistJobs = WHITELIST_FILES.map((f) => fetchFileViaMirrors(f.repo, f.path, f.limit));
  const generalJobs = GENERAL_FILES.map((f) => fetchFileViaMirrors(f.repo, f.path, f.limit));

  const [whitelistSettled, generalSettled] = await Promise.all([
    Promise.allSettled(whitelistJobs),
    Promise.allSettled(generalJobs),
  ]);

  const sources: DynamicPoolsResult["sources"] = [];
  const whitelistLinks: string[] = [];
  const generalLinks: string[] = [];

  for (const r of whitelistSettled) {
    if (r.status === "fulfilled") {
      sources.push(r.value.source);
      whitelistLinks.push(...r.value.links);
    } else {
      sources.push({ url: "whitelist:unknown", ok: false, count: 0 });
    }
  }
  for (const r of generalSettled) {
    if (r.status === "fulfilled") {
      sources.push(r.value.source);
      generalLinks.push(...r.value.links);
    } else {
      sources.push({ url: "general:unknown", ok: false, count: 0 });
    }
  }

  // White lists: cap 15 unique vless:// total (as per spec: "до 15 уникальных vless:// узлов")
  const whitelist = uniqueLinks(whitelistLinks).slice(0, 15);
  // General pool: 80-100 unique, grouped by country
  const countries = buildCountryPools(generalLinks, 100);

  const result: DynamicPoolsResult = {
    ok: whitelist.length > 0 || countries.some((c) => c.links.length > 0),
    fetchedAt: new Date().toISOString(),
    cache: "MISS",
    whitelist,
    countries,
    sources,
  };

  if (cache) {
    try {
      const resp = new Response(JSON.stringify(result), {
        headers: {
          "content-type": "application/json; charset=utf-8",
          "cache-control": `public, max-age=${CACHE_TTL_SEC}`,
        },
      });
      const put = cache.put(CACHE_KEY, resp);
      if (ctx && typeof (ctx as any).waitUntil === "function") {
        (ctx as any).waitUntil(put);
      } else {
        // best-effort; do not block too long
        void put.catch(() => null);
      }
    } catch {
      // ignore cache write errors
    }
  }

  return result;
}

/**
 * Convenience: return a flat list of general-pool vless:// links (unique),
 * optionally limited. Useful as a dynamic fallback source.
 */
export async function fetchDynamicGeneralLinks(ctx?: FetchCtx, limit = 100): Promise<string[]> {
  const pools = await fetchDynamicCountryPools(ctx);
  const all: string[] = [];
  for (const c of pools.countries) all.push(...c.links);
  return uniqueLinks(all).slice(0, limit);
}

/**
 * Convenience: return whitelist vless:// links (unique).
 */
export async function fetchDynamicWhitelistLinks(ctx?: FetchCtx, limit = 15): Promise<string[]> {
  const pools = await fetchDynamicCountryPools(ctx);
  return uniqueLinks(pools.whitelist).slice(0, limit);
}
