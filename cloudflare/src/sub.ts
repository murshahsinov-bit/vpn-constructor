import { Hono } from "hono";
import type { Env } from "./db";

export const subApp = new Hono<{ Bindings: Env }>();

const SUB_CACHE_TTL_SECONDS = 900; // 15 min (problem 1)

function subCacheKey(req: Request): Request {
  const url = new URL(req.url);
  // Normalize cache key: include path + token + format/client + device-independent variant.
  const token = (url.searchParams.get("token") || url.searchParams.get("license") || "").trim();
  const format = (url.searchParams.get("format") || url.searchParams.get("client") || "").trim().toLowerCase();
  // Keep path (includes /sub/<token> style) and only stable query params.
  const keyUrl = new URL("https://subcache.tasko.internal" + url.pathname);
  if (token) keyUrl.searchParams.set("token", token);
  if (format) keyUrl.searchParams.set("format", format);
  // Variant by UA class (incy/happ vs android/tasko vs generic) to avoid mixing formats.
  const ua = (req.headers.get("user-agent") || "").toLowerCase();
  const variant = ua.includes("incy") || ua.includes("happ") || ua.includes("streisand") || ua.includes("v2raytun")
    ? "incy"
    : (ua.includes("taskovpn") || ua.includes("shieldvpn") || url.searchParams.get("client") === "tasko" ? "tasko" : "generic");
  keyUrl.searchParams.set("v", variant);
  return new Request(keyUrl.toString(), { method: "GET" });
}

async function withCache(req: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
  // Only cache GET/HEAD.
  if (req.method !== "GET" && req.method !== "HEAD") {
    return (await import("../worker") as any).default.fetch(req, env as any, ctx as any);
  }

  const cache = (caches as any).default;
  const key = subCacheKey(req);
  if (cache) {
    const hit = await cache.match(key);
    if (hit) {
      const h = new Headers(hit.headers);
      h.set("x-tasko-cache", "HIT");
      return new Response(hit.body, { status: hit.status, headers: h });
    }
  }

  const originResp = await (await import("../worker") as any).default.fetch(req, env as any, ctx as any);
  // Cache only successful subscription bodies.
  if (cache && originResp.status === 200) {
    const h = new Headers(originResp.headers);
    h.set("cache-control", `public, max-age=${SUB_CACHE_TTL_SECONDS}, s-maxage=${SUB_CACHE_TTL_SECONDS * 2}`);
    h.set("x-tasko-cache", "MISS");
    const toCache = new Response(originResp.clone().body, { status: originResp.status, headers: h });
    ctx.waitUntil(cache.put(key, toCache));
    return new Response(originResp.body, { status: originResp.status, headers: h });
  }
  return originResp;
}

subApp.all("*", async (c) => {
  try {
    return await withCache(c.req.raw, c.env as any, c.executionCtx as any);
  } catch (err) {
    console.error("[sub]", String(err));
    // Never break subscription delivery with 500.
    return new Response("", { status: 503, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
  }
});
