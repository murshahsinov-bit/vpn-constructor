const DEFAULT_ORIGIN = "https://taskovpn-edge.tabasaranbusinessman.workers.dev";
const BLOCKED_PATHS = [/^\/api\/admin(?:\/|$)/, /^\/telegram\/webhook(?:\/|$)/];
const PROXY_PREFIXES = ["/api/", "/sub/", "/healthz", "/activate", "/download", "/telegram/", "/legal/"];
const STRIP_HEADERS = new Set(["host","cf-connecting-ip","cf-ipcountry","cf-ray","x-forwarded-for","x-forwarded-proto"]);
function blocked(pathname){ return BLOCKED_PATHS.some(re=>re.test(pathname)); }
function shouldProxy(pathname){ return PROXY_PREFIXES.some(p=>pathname === p || pathname.startsWith(p)); }
function forwardedHeaders(headers){
  const result = new Headers();
  for (const [name,value] of headers.entries()) {
    if (!STRIP_HEADERS.has(name.toLowerCase())) result.set(name,value);
  }
  result.set("X-Forwarded-Source","taskovpn-pages-mirror");
  return result;
}
export default {
  async fetch(request, env) {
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
    const body = method === "GET" || method === "HEAD" ? undefined : request.body;
    try {
      return await fetch(target.toString(), { method, headers: forwardedHeaders(request.headers), body, redirect: "manual" });
    } catch {
      return new Response("Origin unavailable", { status: 502 });
    }
  }
};
