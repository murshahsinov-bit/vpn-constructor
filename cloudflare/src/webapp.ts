import { Hono } from "hono";
import type { Env } from "./db";

// WebApp / site / status endpoints.
export const webappApp = new Hono<{ Bindings: Env }>();
webappApp.all("*", async (c) => (await import("../worker") as any).default.fetch(c.req.raw, c.env, c.executionCtx));
