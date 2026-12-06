import { Hono } from "hono";
import type { Env } from "./db";
import { subApp } from "./sub";
import { botApp } from "./bot";
import { paymentsApp } from "./payments";
import { webappApp } from "./webapp";
import { aiApp } from "./ai";

const app = new Hono<{ Bindings: Env }>();

// Health / static / public web endpoints
app.route("/", webappApp);

// Subscription delivery (Cache API + D1 auth)
app.route("/sub", subApp);

// Telegram bot webhook and bot sync
app.route("/telegram", botApp);
app.route("/api/bot", botApp);

// Payments, licenses, admin, webhooks
app.route("/api/plans", paymentsApp);
app.route("/api/version", paymentsApp);
app.route("/api/license", paymentsApp);
app.route("/api/activate", paymentsApp);
app.route("/activate", paymentsApp);
app.route("/api/trial", paymentsApp);
app.route("/api/admin", paymentsApp);
app.route("/webhook", paymentsApp);
app.route("/api/quick-key", paymentsApp);
app.route("/api/quick_key", paymentsApp);
app.route("/api/operator", paymentsApp);
app.route("/api/status", paymentsApp);
app.route("/api/node-report", paymentsApp);
app.route("/download", paymentsApp);

// Mini app / site APIs
app.route("/api/site", webappApp);
app.route("/api/webapp", webappApp);
app.route("/legal", webappApp);

// AI assistant
app.route("/api/ai", aiApp);

// Fallback: delegate any unmatched route to legacy worker implementation.
app.all("*", async (c) => (await import("../worker")).default.fetch(c.req.raw, c.env, c.executionCtx));

export default {
  fetch: app.fetch,
  async scheduled(event: ScheduledEvent, env: Env, ctx: ExecutionContext) {
    const worker = (await import("../worker")).default as any;
    if (typeof worker.scheduled === "function") return worker.scheduled(event, env, ctx);
  },
};
