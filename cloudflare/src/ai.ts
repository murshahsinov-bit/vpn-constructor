import { Hono } from "hono";
import type { Env } from "./db";

// AI assistant endpoint.
export const aiApp = new Hono<{ Bindings: Env }>();
aiApp.all("*", async (c) => (await import("../worker")).default.fetch(c.req.raw, c.env, c.executionCtx));
