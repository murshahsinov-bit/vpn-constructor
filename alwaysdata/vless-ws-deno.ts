/**
 * Minimal VLESS-over-WebSocket gateway (Web Standard APIs + Deno TCP).
 * Compatible with Deno Deploy and Val.town as an extra PRIORITY_VLESS_POOL endpoint.
 *
 * Implements the same minimal gateway behavior as alwaysdata/vless-ws.js:
 * - WebSocket endpoint (default /ws) accepts a VLESS TCP-connect request
 * - validates UUID, connects to the requested host:port, and proxies bytes both ways
 * - replies with VLESS response header [ver, 0] on connect
 * - UDP ASSOC (cmd 2) is acknowledged then dropped (no UDP support), like the Node version
 *
 * Env vars (no secrets in code):
 *   VLESS_UUID  (required) UUID, e.g. xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
 *   WS_PATH     (optional) WebSocket path, default: /ws
 *   PORT        (optional) Listen port for local runs; Deno Deploy/Val.town provide their own runtime
 *
 * Deploy notes:
 * - Deno Deploy: set VLESS_UUID (+ optional WS_PATH) as project env vars, deploy this file.
 * - Val.town: use as an HTTP val; set VLESS_UUID/WS_PATH in val env vars.
 * - No dependencies. Keep this file secret-free.
 */

const WS_PATH = normalizePath(getEnv("WS_PATH") ?? "/ws");

function getEnv(name: string): string | undefined {
  try {
    // Deno / Val.town (Deno runtime)
    // @ts-ignore - Deno may not exist in typecheck-less environments
    if (typeof Deno !== "undefined" && Deno?.env?.get) return Deno.env.get(name) ?? undefined;
  } catch {
    // ignore
  }
  return undefined;
}

function getUuidBytes(): Uint8Array | null {
  const uuid = (getEnv("VLESS_UUID") ?? "").trim().toLowerCase();
  return parseUuid(uuid);
}

function normalizePath(p: string): string {
  const s = (p || "/ws").trim();
  if (!s) return "/ws";
  return s.startsWith("/") ? s : `/${s}`;
}

function parseUuid(uuid: string): Uint8Array | null {
  const m = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.exec(uuid);
  if (!m) return null;
  const hex = uuid.replace(/-/g, "");
  const out = new Uint8Array(16);
  for (let i = 0; i < 16; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

function uuidEqual(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

function concat(a: Uint8Array, b: Uint8Array): Uint8Array {
  if (a.length === 0) return b;
  if (b.length === 0) return a;
  const out = new Uint8Array(a.length + b.length);
  out.set(a, 0);
  out.set(b, a.length);
  return out;
}

type VlessParsed =
  | { ok: true; ver: number; cmd: number; port: number; host: string; payload: Uint8Array }
  | { ok: false; reason: string }
  | null;

function parseVlessHeader(buf: Uint8Array, uuidBytes: Uint8Array): VlessParsed {
  // VLESS: ver(1) + uuid(16) + addonsLen(1) + addons(addonsLen) + cmd(1) + port(2) + atype(1) + addr...
  if (buf.length < 24) return null;
  let off = 0;
  const ver = buf[off]; off += 1;
  const uuid = buf.slice(off, off + 16); off += 16;
  if (!uuidEqual(uuid, uuidBytes)) return { ok: false, reason: "bad-uuid" };
  const addonsLen = buf[off]; off += 1;
  off += addonsLen;
  if (buf.length < off + 4) return null;
  const cmd = buf[off]; off += 1; // 1=tcp, 2=udp
  const port = (buf[off] << 8) | buf[off + 1]; off += 2;
  const atype = buf[off]; off += 1;
  let host = "";
  if (atype === 1) { // IPv4
    if (buf.length < off + 4) return null;
    host = Array.from(buf.slice(off, off + 4)).join("."); off += 4;
  } else if (atype === 2) { // domain
    if (buf.length < off + 1) return null;
    const dlen = buf[off]; off += 1;
    if (buf.length < off + dlen) return null;
    host = new TextDecoder().decode(buf.slice(off, off + dlen)); off += dlen;
  } else if (atype === 3) { // IPv6
    if (buf.length < off + 16) return null;
    const parts: string[] = [];
    for (let i = 0; i < 16; i += 2) parts.push(((buf[off + i] << 8) | buf[off + i + 1]).toString(16));
    host = parts.join(":"); off += 16;
  } else {
    return { ok: false, reason: "bad-atype" };
  }
  const payload = buf.slice(off);
  return { ok: true, ver, cmd, port, host, payload };
}

function toUint8(data: unknown): Uint8Array | null {
  if (data instanceof ArrayBuffer) return new Uint8Array(data);
  if (ArrayBuffer.isView(data)) return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  if (typeof data === "string") return new TextEncoder().encode(data);
  return null;
}

function safeCloseWs(ws: WebSocket, code = 1000, reason = "") {
  try { ws.close(code, reason); } catch { /* ignore */ }
}

function safeCloseConn(conn: Deno.Conn | null) {
  try { conn?.close(); } catch { /* ignore */ }
}

async function handleVlessWs(req: Request): Promise<Response> {
  const uuidBytes = getUuidBytes();
  if (!uuidBytes) {
    return new Response("VLESS_UUID env is missing or invalid", {
      status: 500,
      headers: { "content-type": "text/plain; charset=utf-8" },
    });
  }

  const upgrade = (req.headers.get("upgrade") || "").toLowerCase();
  if (upgrade !== "websocket") {
    return new Response("expected websocket", { status: 426 });
  }

  const { socket: ws, response } = Deno.upgradeWebSocket(req);
  let remote: Deno.Conn | null = null;
  let headerParsed = false;
  let pending = new Uint8Array(0);
  let closed = false;

  const closeAll = () => {
    if (closed) return;
    closed = true;
    safeCloseConn(remote);
    remote = null;
    safeCloseWs(ws);
  };

  const sendWs = (data: Uint8Array) => {
    if (closed || ws.readyState !== WebSocket.OPEN) return;
    try { ws.send(data); } catch { closeAll(); }
  };

  const pumpRemoteToWs = async (conn: Deno.Conn) => {
    const buf = new Uint8Array(16 * 1024);
    try {
      while (!closed) {
        const n = await conn.read(buf);
        if (n === null) break;
        if (n > 0) sendWs(buf.slice(0, n));
      }
    } catch {
      // remote read error/end
    } finally {
      closeAll();
    }
  };

  const connectRemote = async (parsed: Extract<VlessParsed, { ok: true }>) => {
    if (parsed.cmd === 2) {
      // UDP ASSOC: no UDP support; reply success header and keep socket open (matches Node gateway).
      sendWs(new Uint8Array([parsed.ver || 0, 0]));
      return;
    }
    if (parsed.cmd !== 1) {
      closeAll();
      return;
    }
    try {
      // @ts-ignore Deno runtime TCP connect
      remote = await Deno.connect({ hostname: parsed.host, port: parsed.port });
    } catch {
      closeAll();
      return;
    }
    // VLESS response header: version + addons(0)
    sendWs(new Uint8Array([parsed.ver || 0, 0]));
    if (parsed.payload.length > 0) {
      try {
        await remote.write(parsed.payload);
      } catch {
        closeAll();
        return;
      }
    }
    // Start piping remote -> ws (do not await; runs in background)
    void pumpRemoteToWs(remote);
  };

  ws.binaryType = "arraybuffer";
  ws.addEventListener("message", async (ev: MessageEvent) => {
    if (closed) return;
    const chunk = toUint8(ev.data);
    if (!chunk) return; // ignore text frames

    if (!headerParsed) {
      pending = concat(pending, chunk);
      const parsed = parseVlessHeader(pending, uuidBytes);
      if (parsed === null) return; // need more data
      headerParsed = true;
      pending = new Uint8Array(0);
      if (!parsed.ok) { closeAll(); return; }
      await connectRemote(parsed);
      return;
    }

    if (remote) {
      try {
        await remote.write(chunk);
      } catch {
        closeAll();
      }
    }
  });

  ws.addEventListener("close", closeAll);
  ws.addEventListener("error", closeAll);

  return response;
}

export default function handler(req: Request): Response | Promise<Response> {
  const url = new URL(req.url);
  const path = url.pathname;

  if (req.method === "GET" && (path === "/" || path === "/health" || path === "/healthz")) {
    const configured = !!getUuidBytes();
    return new Response(configured ? "ok" : "misconfigured", {
      status: configured ? 200 : 500,
      headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" },
    });
  }

  if (path === WS_PATH) {
    return handleVlessWs(req);
  }

  return new Response("not found", {
    status: 404,
    headers: { "content-type": "text/plain; charset=utf-8" },
  });
}

// Deno Deploy / `deno run` entrypoint (no-op when imported as a module on Val.town).
// @ts-ignore - import.meta.main is Deno-specific
if (typeof Deno !== "undefined" && typeof Deno.serve === "function" && import.meta.main) {
  // @ts-ignore
  Deno.serve((req: Request) => handler(req));
}
