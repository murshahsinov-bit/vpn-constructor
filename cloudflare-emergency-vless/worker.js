/**
 * TASKO VPN emergency VLESS-over-WebSocket Worker.
 *
 * Separate from the public `taskovpn-edge` reverse proxy. Credentials are
 * supplied only as Worker secrets (`UUID`, `PATH`); no secret values live in
 * this file or in the repository. Intended for manual text/Telegram fallback,
 * never for Auto 1 or video traffic.
 *
 * Protocol reference: Xray-core VLESS request header
 *   version(1) | uuid(16) | addonsLen(1) | addons | command(1) | port(2) | addrType(1) | addr
 * command 0x01 = TCP; addrType 0 = IPv4, 1 = IPv6, 2 = domain.
 */
import { connect } from "cloudflare:sockets";

const UUID_BYTES = 16;
const CMD_TCP = 0x01;
const SNAPSHOT_URL = "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/generated/free_snapshot.json";
let _cfProxyCache = { ips: /** @type {string[]} */ ([]), ts: 0 };

async function getSnapshotProxyIps() {
  const now = Date.now();
  if (_cfProxyCache.ips.length && (now - _cfProxyCache.ts) < 10 * 60 * 1000) return _cfProxyCache.ips;
  try {
    const resp = await fetch(SNAPSHOT_URL, { cf: { cacheTtl: 300, cacheEverything: true } });
    if (!resp.ok) return _cfProxyCache.ips;
    const data = await resp.json();
    const ips = Array.isArray(data?.cf_proxy_ips)
      ? data.cf_proxy_ips.filter((x) => typeof x === "string" && x.trim())
      : [];
    if (ips.length) _cfProxyCache = { ips, ts: now };
    return _cfProxyCache.ips;
  } catch {
    return _cfProxyCache.ips;
  }
}

function uuidToBytes(value) {
  const hex = (value || "").replace(/-/g, "").trim().toLowerCase();
  if (hex.length !== 32 || !/^[0-9a-f]{32}$/.test(hex)) return null;
  const out = new Uint8Array(UUID_BYTES);
  for (let i = 0; i < UUID_BYTES; i += 1) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

function equalBytes(a, b) {
  if (!b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

function parseHeader(data, expectedUuid) {
  const view = new Uint8Array(data);
  if (view.length < 21 || view[0] !== 0) return null;

  const id = view.slice(1, 1 + UUID_BYTES);
  if (!equalBytes(id, expectedUuid)) return null;

  let offset = 1 + UUID_BYTES;
  const addonsLen = view[offset];
  offset += 1 + addonsLen;
  if (offset + 4 > view.length) return null;

  const command = view[offset];
  offset += 1;
  if (command !== CMD_TCP) return null;

  const port = (view[offset] << 8) | view[offset + 1];
  offset += 2;
  const type = view[offset];
  offset += 1;

  let hostname;
  if (type === 0) {
    if (offset + 4 > view.length) return null;
    hostname = Array.from(view.slice(offset, offset + 4)).join(".");
    offset += 4;
  } else if (type === 1) {
    if (offset + 16 > view.length) return null;
    const parts = [];
    for (let i = 0; i < 8; i += 1) {
      parts.push(
        ((view[offset + i * 2] << 8) | view[offset + i * 2 + 1]).toString(16)
      );
    }
    hostname = parts.join(":");
    offset += 16;
  } else if (type === 2) {
    const length = view[offset];
    offset += 1;
    if (!length || offset + length > view.length) return null;
    const bytes = view.slice(offset, offset + length);
    hostname = new TextDecoder().decode(bytes);
    offset += length;
    if (!/^[A-Za-z0-9._-]+$/.test(hostname)) return null;
  } else {
    return null;
  }

  if (!port || !hostname) return null;
  return { hostname, port, payload: view.slice(offset) };
}

function parseProxyIps(raw) {
  const seen = new Set();
  const out = [];
  for (const part of String(raw || "").split(/[\n,\s;]+/)) {
    const item = part.trim();
    if (!item) continue;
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
  const attempts = [{ host: target.hostname, port: target.port }, ...proxyIps.map((p) => ({ host: p.host, port: p.port || target.port }))];
  let lastErr;
  for (const attempt of attempts) {
    try {
      const socket = connect({ hostname: attempt.host, port: attempt.port });
      await socket.opened;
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
    try { server.close(); } catch {}
    return;
  }
  const writer = socket.writable.getWriter();

  if (payload.byteLength) {
    try {
      await writer.write(payload);
    } catch {
      try { server.close(); } catch {}
      try { socket.close(); } catch {}
      return;
    }
  }

  server.addEventListener("message", (event) => {
    const data =
      typeof event.data === "string"
        ? new TextEncoder().encode(event.data)
        : new Uint8Array(event.data);
    if (data.byteLength) writer.write(data).catch(() => server.close());
  });

  server.addEventListener("close", () => {
    try {
      writer.close();
    } catch {
      /* already closed */
    }
    socket.close();
  });

  (async () => {
    try {
      const reader = socket.readable.getReader();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        if (value && value.byteLength) server.send(value);
      }
    } catch {
      /* peer closed */
    } finally {
      try {
        server.close();
      } catch {
        /* already closed */
      }
      try {
        socket.close();
      } catch {
        /* already closed */
      }
    }
  })();
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const secretPath = env.PATH || "";

    if (!secretPath || url.pathname !== secretPath) {
      return new Response("Not found", { status: 404 });
    }

    if (request.headers.get("Upgrade")?.toLowerCase() !== "websocket") {
      return new Response("TASKO VPN emergency endpoint", {
        status: 200,
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }

    const expectedUuid = uuidToBytes(env.UUID);
    if (!expectedUuid) {
      return new Response("Worker is not configured", { status: 503 });
    }

    // Problem #7: merge env-provided proxy IPs with fresh cf_proxy_ips from snapshot.
    // Secrets (UUID/PATH) remain in Worker secrets; only public IP hints are pulled.
    const envProxyIps = parseProxyIps([env.PROXY_IPS, env.PROXY_IP].filter(Boolean).join(","));
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    server.accept();

    let started = false;
    server.addEventListener("message", async (event) => {
      if (started) return;
      started = true;
      const data =
        typeof event.data === "string"
          ? new TextEncoder().encode(event.data)
          : new Uint8Array(event.data);
      const target = parseHeader(data, expectedUuid);
      if (!target) {
        server.close();
        return;
      }
      let snapshotIps = [];
      try { snapshotIps = (await getSnapshotProxyIps()).map((ip) => ({ host: ip, port: 443 })); } catch {}
      const merged = [];
      const seen = new Set();
      for (const p of [...envProxyIps, ...snapshotIps]) {
        const k = `${p.host}:${p.port}`;
        if (seen.has(k)) continue;
        seen.add(k); merged.push(p);
      }
      relay(server, target, target.payload, merged);
    });

    return new Response(null, { status: 101, webSocket: client });
  },
};
