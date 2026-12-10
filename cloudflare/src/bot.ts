import { Hono } from "hono";
import type { Env } from "./db";

// Telegram bot routes.
export const botApp = new Hono<{ Bindings: Env }>();
botApp.all("*", async (c) => (await import("../worker") as any).default.fetch(c.req.raw, c.env, c.executionCtx));
