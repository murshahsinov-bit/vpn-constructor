/**
 * TASKO VPN - VLESS over WebSocket worker for Cloudflare Pages.
 *
 * Runtime: Cloudflare Pages Advanced Mode (_worker.js).
 * Required env vars: UUID, PATH
 * Optional env vars: PROXY_IPS (comma/space/newline separated host or host:port),
 *                    PROXY_IP (single fallback).
 *
 * No secrets are hardcoded. Configure values in Cloudflare Pages dashboard.
 */
import { connect } from "cloudflare:sockets";

const UUID_BYTES = 16;
const CMD_TCP = 0x01;

function uuidToBytes(value) {
  const hex = String(value || "").replace(/-/g, "").trim().toLowerCase();
  if (hex.length !== 32 || !/^[0-9a-f]{32}$/.test(hex)) return null;
  const out = new Uint8Array(UUID_BYTES);
  for (let i = 0; i < UUID_BYTES; i += 1) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

function equalBytes(a, b) {
  if (!b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) if (a[i] !== b[i]) return false;
  return true;
}

function parseHeader(data, expectedUuid) {
  const view = data instanceof Uint8Array ? data : new Uint8Array(data);
  if (view.length < 21 || view[0] !== 0) return null;
  const id = view.slice(1, 1 + UUID_BYTES);
  if (!equalBytes(id, expectedUuid)) return null;
  let offset = 1 + UUID_BYTES;
  const addonsLen = view[offset];
  offset += 1 + addonsLen;
  if (offset + 4 > view.length) return null;
  const command = view[offset]; offset += 1;
  if (command !== CMD_TCP) return null;
  const port = (view[offset] << 8) | view[offset + 1]; offset += 2;
  const type = view[offset]; offset += 1;
  let hostname;
  if (type === 0) {
    if (offset + 4 > view.length) return null;
    hostname = Array.from(view.slice(offset, offset + 4)).join(".");
    offset += 4;
  } else if (type === 1) {
    if (offset + 16 > view.length) return null;
    const parts = [];
    for (let i = 0; i < 8; i += 1) parts.push(((view[offset + i * 2] << 8) | view[offset + i * 2 + 1]).toString(16));
    hostname = parts.join(":");
    offset += 16;
  } else if (type === 2) {
    const length = view[offset]; offset += 1;
    if (!length || offset + length > view.length) return null;
    hostname = new TextDecoder().decode(view.slice(offset, offset + length));
    offset += length;
    if (!/^[A-Za-z0-9._:-]+$/.test(hostname)) return null;
  } else {
    return null;
  }
  if (!port || !hostname) return null;
  return { hostname, port, payload: view.slice(offset) };
}

export function parseProxyIps(raw) {
  const seen = new Set();
  const out = [];
  for (const part of String(raw || "").split(/[\n,\s;]+/)) {
    const item = part.trim();
    if (!item) continue;
    // Accept host or host:port
    let host = item;
    let port = 443;
    const m = item.match(/^(.+):(\d{2,5})$/);
    if (m) { host = m[1]; port = Number(m[2]); }
    host = host.replace(/^\[|\]$/g, "");
    if (!host || seen.has(`${host}:${port}`)) continue;
    seen.add(`${host}:${port}`);
    out.push({ host, port });
  }
  return out;
}

async function connectWithFallback(target, proxyIps) {
  const attempts = [{ host: target.hostname, port: target.port }, ...proxyIps.map(p => ({ host: p.host, port: p.port || target.port }))];
  let lastErr;
  for (const a of attempts) {
    try {
      const socket = connect({ hostname: a.host, port: a.port });
      // cloudflare:sockets connect is lazy; force open by getting writer/reader later.
      return socket;
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr || new Error("connect failed");
}

async function relay(server, target, payload, proxyIps) {
  let socket;
  try {
    socket = await connectWithFallback(target, proxyIps);
  } catch {
    server.close();
    return;
  }
  const writer = socket.writable.getWriter();

  if (payload.byteLength) {
    try { await writer.write(payload); } catch { server.close(); try { socket.close(); } catch {} return; }
  }

  server.addEventListener("message", (event) => {
    const data = typeof event.data === "string" ? new TextEncoder().encode(event.data) : new Uint8Array(event.data);
    if (data.byteLength) writer.write(data).catch(() => { try { server.close(); } catch {} });
  });
  server.addEventListener("close", () => {
    try { writer.close(); } catch {}
    try { socket.close(); } catch {}
  });

  (async () => {
    try {
      const reader = socket.readable.getReader();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        if (value && value.byteLength) server.send(value);
      }
    } catch {} finally {
      try { server.close(); } catch {}
      try { socket.close(); } catch {}
    }
  })();
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const secretPath = String(env.PATH || "").trim();
    if (!secretPath || url.pathname !== secretPath) {
      return new Response("Not found", { status: 404 });
    }

    if ((request.headers.get("Upgrade") || "").toLowerCase() !== "websocket") {
      return new Response("TASKO VPN node endpoint", { status: 200, headers: { "content-type": "text/plain; charset=utf-8" } });
    }

    const expectedUuid = uuidToBytes(env.UUID);
    if (!expectedUuid) return new Response("Worker is not configured", { status: 503 });

    const proxyIps = parseProxyIps([env.PROXY_IPS, env.PROXY_IP].filter(Boolean).join(","));
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    server.accept();

    let started = false;
    server.addEventListener("message", (event) => {
      if (started) return;
      started = true;
      const data = typeof event.data === "string" ? new TextEncoder().encode(event.data) : new Uint8Array(event.data);
      const target = parseHeader(data, expectedUuid);
      if (!target) { server.close(); return; }
      relay(server, target, target.payload, proxyIps);
    });

    return new Response(null, { status: 101, webSocket: client });
  },
};
