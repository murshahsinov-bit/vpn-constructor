const DEFAULT_ORIGIN = "https://taskovpn-edge.tabasaranbusinessman.workers.dev";
const BLOCKED_PATHS = [/^\/api\/admin(?:\/|$)/, /^\/telegram\/webhook(?:\/|$)/];
const PROXY_PREFIXES = ["/api/", "/sub/", "/healthz", "/activate", "/download", "/telegram/", "/legal/"];
const STRIP_HEADERS = new Set(["host","cf-connecting-ip","cf-ipcountry","cf-ray","x-forwarded-for","x-forwarded-proto"]);

function blocked(pathname: string) { return BLOCKED_PATHS.some(re => re.test(pathname)); }
function shouldProxy(pathname: string) { return PROXY_PREFIXES.some(p => pathname === p || pathname.startsWith(p)); }
function forwardedHeaders(headers: Headers) {
  const result = new Headers();
  for (const [name, value] of headers.entries()) {
    if (!STRIP_HEADERS.has(name.toLowerCase())) result.set(name, value);
  }
  result.set("X-Forwarded-Source", "taskovpn-pages-mirror");
  return result;
}

async function sha256Hex(input: string): Promise<string> {
  const data = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest)).map(b => b.toString(16).padStart(2, "0")).join("");
}

function jsdelivrSubUrl(subId: string): string {
  return `https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/${encodeURIComponent(subId)}`;
}

async function subJsdelivrFallback(request: Request, incoming: URL): Promise<Response | null> {
  // Only for personal sub links: /sub/<token> (no .txt/.json extension)
  const m = incoming.pathname.match(/^\/sub\/([^\/?#]+)$/);
  if (!m) return null;
  const token = decodeURIComponent(m[1] || "").trim();
  if (!token || token.includes(".")) return null;
  try {
    const subId = (await sha256Hex(token.slice(0, 24))).slice(0, 16);
    const cdnUrl = jsdelivrSubUrl(subId);
    const headers = new Headers();
    const ua = request.headers.get("user-agent");
    if (ua) headers.set("user-agent", ua);
    headers.set("accept", request.headers.get("accept") || "text/plain,*/*");
    const r = await fetch(cdnUrl, { method: "GET", headers });
    if (!r.ok) return null;
    const out = new Headers(r.headers);
    out.set("cache-control", "public, max-age=300");
    out.set("x-tasko-sub-source", "jsdelivr-fallback");
    out.delete("set-cookie");
    return new Response(r.body, { status: 200, headers: out });
  } catch {
    return null;
  }
}

export default {
  async fetch(request: Request, env: any) {
    const incoming = new URL(request.url);
    if (blocked(incoming.pathname)) return new Response("Not found", { status: 404 });
    if (request.headers.get("X-Tasko-Internal") === "1") {
      return env.ASSETS.fetch(request);
    }
    if (!shouldProxy(incoming.pathname)) {
      return env.ASSETS.fetch(request);
    }
    const origin = new URL(env.ORIGIN_URL || DEFAULT_ORIGIN);
    const target = new URL(incoming.pathname + incoming.search, origin);
    const method = request.method.toUpperCase();
    const body = method === "GET" || method === "HEAD" ? undefined : (request as any).body;
    try {
      const resp = await fetch(target.toString(), { method, headers: forwardedHeaders(request.headers), body, redirect: "manual" });
      // For subscription reads, if origin is unavailable/broken, fall back to jsDelivr static snapshot.
      if ((resp.status >= 500 || resp.status === 404) && method === "GET" && incoming.pathname.startsWith("/sub/")) {
        const fb = await subJsdelivrFallback(request, incoming);
        if (fb) return fb;
      }
      return resp;
    } catch {
      if (method === "GET" && incoming.pathname.startsWith("/sub/")) {
        const fb = await subJsdelivrFallback(request, incoming);
        if (fb) return fb;
      }
      return new Response("Origin unavailable", { status: 502 });
    }
  }
};
