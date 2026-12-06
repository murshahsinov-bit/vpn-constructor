import { Hono } from "hono";
import type { Env } from "./db";

// Subscription routes (/sub/*) - served via Cache API / D1-backed logic in legacy handler.
export const subApp = new Hono<{ Bindings: Env }>();
subApp.all("*", async (c) => (await import("../worker")).default.fetch(c.req.raw, c.env, c.executionCtx));
