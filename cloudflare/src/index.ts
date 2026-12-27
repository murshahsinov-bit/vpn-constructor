import { Hono } from "hono";
import type { Env } from "./db";
import { subApp } from "./sub";
import { botApp } from "./bot";
import { paymentsApp } from "./payments";
import { webappApp } from "./webapp";
import { aiApp } from "./ai";

const app = new Hono<{ Bindings: Env }>();

function safeJson(message: string, status = 200) {
  return new Response(JSON.stringify({ ok: status < 500, error: message }), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

async function isolated(
  c: any,
  label: string,
  fn: () => Response | Promise<Response>,
  fallback: () => Response,
): Promise<Response> {
  try {
    return await fn();
  } catch (err) {
    console.error(`[route:${label}]`, String(err));
    return fallback();
  }
}

const SITE_ORIGINS = [
  { base: "https://taskovpn-sub.pages.dev", prefix: "" }, // Cloudflare Pages (same network)
  { base: "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main", prefix: "/site" }, // raw GitHub
  { base: "https://murshahsinov-bit.github.io/vpn-constructor", prefix: "/site" }, // GitHub Pages
];
const SITE_ASSET_RE = /\.(?:js|css|json|png|jpg|jpeg|svg|webp|ico|txt|xml|webmanifest|map|woff2?|ttf)$/i;

function resolveSiteAssetPath(pathname: string): string | null {
  let p = pathname || "/";
  if (p === "/" || p === "/index.html") return "/index.html";
  if (p === "/webapp" || p === "/webapp/") return "/webapp/index.html";
  if (p === "/admin" || p === "/admin/") return "/admin/index.html";
  // Direct paths
  if (p.startsWith("/webapp/") || p.startsWith("/admin/") || p.startsWith("/vendor/") || p.startsWith("/assets/") || p.startsWith("/portal/") || p.startsWith("/banners/") || p.startsWith("/functions/")) {
    return p;
  }
  // Top-level static files from site/
  if (SITE_ASSET_RE.test(p) || p === "/terms.html" || p === "/google45bbfa2ceee5bbd5.html" || p === "/obtainium-taskovpn.json" || p === "/sitemap.xml" || p === "/robots.txt") {
    return p;
  }
  return null;
}

function siteContentType(path: string): string {
  const p = path.toLowerCase();
  if (p.endsWith(".html")) return "text/html; charset=utf-8";
  if (p.endsWith(".js")) return "application/javascript; charset=utf-8";
  if (p.endsWith(".css")) return "text/css; charset=utf-8";
  if (p.endsWith(".json") || p.endsWith(".webmanifest")) return "application/json; charset=utf-8";
  if (p.endsWith(".svg")) return "image/svg+xml";
  if (p.endsWith(".png")) return "image/png";
  if (p.endsWith(".jpg") || p.endsWith(".jpeg")) return "image/jpeg";
  if (p.endsWith(".webp")) return "image/webp";
  if (p.endsWith(".ico")) return "image/x-icon";
  if (p.endsWith(".xml")) return "application/xml; charset=utf-8";
  if (p.endsWith(".txt")) return "text/plain; charset=utf-8";
  if (p.endsWith(".map")) return "application/json; charset=utf-8";
  if (p.endsWith(".woff2")) return "font/woff2";
  if (p.endsWith(".woff")) return "font/woff";
  if (p.endsWith(".ttf")) return "font/ttf";
  return "application/octet-stream";
}

async function fetchWithHardTimeout(url: string, ms: number): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    return await fetch(url, {
      signal: controller.signal,
      headers: { "user-agent": "taskovpn-edge-static/1.0" },
      redirect: "follow",
    });
  } finally {
    clearTimeout(timer);
  }
}

async function fetchSiteOrigin(assetPath: string): Promise<Response | null> {
  for (const origin of SITE_ORIGINS) {
    try {
      const url = origin.base + origin.prefix + assetPath;
      const resp = await Promise.race([
        fetchWithHardTimeout(url, 2000),
        new Promise<Response>((_, rej) => setTimeout(() => rej(new Error("timeout")), 2100)),
      ]);
      if (resp.ok) return resp;
    } catch (_) {
      // try next origin
    }
  }
  return null;
}

async function serveSiteStatic(req: Request): Promise<Response | null> {
  if (req.method !== "GET" && req.method !== "HEAD") return null;
  const url = new URL(req.url);
  const assetPath = resolveSiteAssetPath(url.pathname);
  if (!assetPath) return null;

  const cache = (globalThis as any).caches?.default;
  const cacheKey = new Request("https://taskonet.dpdns.org" + assetPath, { method: "GET" });
  if (cache) {
    const hit = await cache.match(cacheKey);
    if (hit) {
      const h = new Headers(hit.headers);
      h.set("x-cache", "HIT");
      h.set("access-control-allow-origin", "*");
      if (req.method === "HEAD") return new Response(null, { status: hit.status, headers: h });
      return new Response(hit.body, { status: hit.status, headers: h });
    }
  }

  const upstream = await fetchSiteOrigin(assetPath);
  if (!upstream) return null;
  const body = await Promise.race([
    upstream.arrayBuffer(),
    new Promise<ArrayBuffer>((_, rej) => setTimeout(() => rej(new Error("body-timeout")), 2000)),
  ]);
  const headers = new Headers();
  headers.set("content-type", siteContentType(assetPath));
  headers.set("cache-control", "public, max-age=300, s-maxage=3600, stale-while-revalidate=86400");
  headers.set("x-cache", "MISS");
  headers.set("access-control-allow-origin", "*");
  headers.set("x-content-type-options", "nosniff");
  const resp = new Response(body, { status: 200, headers });
  if (cache) {
    try { await cache.put(cacheKey, resp.clone()); } catch (_) { /* no-op */ }
  }
  if (req.method === "HEAD") return new Response(null, { status: 200, headers });
  return resp;
}

// Direct static site serving on taskonet (no redirects to pages.dev/github.io)
app.use("*", async (c, next) => {
  const p = new URL(c.req.url).pathname;
  // Never intercept API/sub/webhook/telegram/download/healthz/control routes
  if (p.startsWith("/api/") || p.startsWith("/sub/") || p.startsWith("/telegram/") || p.startsWith("/webhook/") || p.startsWith("/download/") || p === "/healthz" || p.startsWith("/bot") ) {
    return next();
  }
  const staticResp = await serveSiteStatic(c.req.raw);
  if (staticResp) return staticResp;
  return next();
});

// Health / static / public web endpoints
app.route("/", webappApp);

// Subscription delivery (Cache API + D1 auth) - must never fail hard.
const subHandler = async (c: any) =>
  await isolated(c, "sub", () => subApp.fetch(c.req.raw, c.env, c.executionCtx), () =>
    new Response("", { status: 503, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } }),
  );
app.all("/sub/*", subHandler);
// Neutral feed aliases (RF TSPU may block /sub/ path signature). Keep /sub/* for compat.
app.all("/api/v1/feed", subHandler);
app.all("/api/v1/feed/*", subHandler);
app.all("/api/v1/sync", subHandler);
app.all("/api/v1/sync/*", subHandler);
app.all("/api/v1/bootstrap", subHandler);
app.all("/api/v1/bootstrap/*", subHandler);
app.all("/api/v1/data", subHandler);
app.all("/api/v1/data/*", subHandler);
app.all("/c/*", subHandler);

// Telegram bot webhook and bot sync
app.all("/telegram/*", async (c) =>
  await isolated(c, "telegram", () => botApp.fetch(c.req.raw, c.env, c.executionCtx), () => safeJson("temporary_unavailable", 200)),
);
app.all("/api/bot/*", async (c) =>
  await isolated(c, "bot-api", () => botApp.fetch(c.req.raw, c.env, c.executionCtx), () => safeJson("temporary_unavailable", 200)),
);

// Payments, licenses, admin, webhooks — webhooks must not 500 to providers.
const paymentsHandler = (label: string) => async (c: any) =>
  await isolated(c, label, () => paymentsApp.fetch(c.req.raw, c.env, c.executionCtx), () => {
    const p = new URL(c.req.url).pathname;
    if (p.startsWith("/webhook/")) return safeJson("ok", 200); // ack webhook to avoid retries storms
    return safeJson("temporary_unavailable", 503);
  });
for (const p of ["/api/plans/*", "/api/plans", "/api/version", "/api/version/*", "/api/license", "/api/license/*", "/api/activate", "/api/activate/*", "/activate/*", "/api/trial", "/api/trial/*", "/api/admin/*", "/webhook/*", "/api/quick-key", "/api/quick-key/*", "/api/quick_key", "/api/quick_key/*", "/api/operator", "/api/operator/*", "/api/status", "/api/status/*", "/api/node-report", "/api/node-report/*", "/download/*"]) {
  app.all(p, paymentsHandler("payments"));
}

// Mini app / site APIs
for (const p of ["/api/site/*", "/api/webapp/*", "/legal/*"]) {
  app.all(p, async (c) => await isolated(c, "webapp", () => webappApp.fetch(c.req.raw, c.env, c.executionCtx), () => safeJson("temporary_unavailable", 503)));
}

// AI assistant — isolated so it never breaks anything else.
app.all("/api/ai/*", async (c) =>
  await isolated(c, "ai", () => aiApp.fetch(c.req.raw, c.env, c.executionCtx), () => safeJson("temporary_unavailable", 200)),
);

// Fallback: delegate any unmatched route to legacy worker implementation, but isolated.
app.all("*", async (c) =>
  await isolated(c, "legacy", async () => (await import("../worker") as any).default.fetch(c.req.raw, c.env, c.executionCtx), () => safeJson("temporary_unavailable", 503)),
);

export default {
  fetch: app.fetch,
  async scheduled(event: ScheduledEvent, env: Env, ctx: ExecutionContext) {
    ctx.waitUntil((async () => {
      try {
        const worker = (await import("../worker")).default as any;
        if (typeof worker.scheduled === "function") await worker.scheduled(event, env, ctx as any);
      } catch (err) {
        console.error("[scheduled]", String(err));
      }
    })());
  },
};
