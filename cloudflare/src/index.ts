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
