import { Hono } from "hono";
import type { Env } from "./db";

// Payments / licenses / webhooks.
export const paymentsApp = new Hono<{ Bindings: Env }>();
paymentsApp.all("*", async (c) => (await import("../worker") as any).default.fetch(c.req.raw, c.env, c.executionCtx));
