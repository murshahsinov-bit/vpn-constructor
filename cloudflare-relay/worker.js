import { connect } from "cloudflare:sockets";

const enc = new TextEncoder();

function bad(status, msg) {
  return new Response(msg, { status, headers: { "content-type": "text/plain; charset=utf-8" } });
}

function parseUuidBytes(uuid) {
  const hex = String(uuid || "").trim().toLowerCase().replace(/-/g, "");
  if (!/^[0-9a-f]{32}$/.test(hex)) return null;
  const out = new Uint8Array(16);
  for (let i = 0; i < 16; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

function uuidsEqual(a, b) {
  if (!a || !b || a.length !== 16 || b.length !== 16) return false;
  for (let i = 0; i < 16; i++) if (a[i] !== b[i]) return false;
  return true;
}

function parseVlessHeader(buf) {
  const b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  if (b.length < 24) return { ok: false, reason: "short" };
  let off = 0;
  const version = b[off++];
  const uuid = b.slice(off, off + 16); off += 16;
  const addonsLen = b[off++];
  if (b.length < off + addonsLen + 4) return { ok: false, reason: "short-addons" };
  off += addonsLen; // ignore addons
  const cmd = b[off++];
  if (cmd !== 1) return { ok: false, reason: "cmd-udp-not-supported" }; // 1=tcp,2=udp
  const port = (b[off] << 8) | b[off + 1]; off += 2;
  const atyp = b[off++];
  let host = "";
  if (atyp === 1) { // IPv4
    if (b.length < off + 4) return { ok: false, reason: "short-ipv4" };
    host = `${b[off]}.${b[off+1]}.${b[off+2]}.${b[off+3]}`; off += 4;
  } else if (atyp === 2) { // domain
    const len = b[off++];
    if (b.length < off + len) return { ok: false, reason: "short-domain" };
    host = new TextDecoder().decode(b.slice(off, off + len)); off += len;
  } else if (atyp === 3) { // IPv6
    if (b.length < off + 16) return { ok: false, reason: "short-ipv6" };
    const parts = [];
    for (let i = 0; i < 8; i++) parts.push(((b[off + i*2] << 8) | b[off + i*2 + 1]).toString(16));
    host = `[${parts.join(":")}]`; off += 16;
  } else {
    return { ok: false, reason: "bad-atyp" };
  }
  if (!host || !port) return { ok: false, reason: "bad-dest" };
  return { ok: true, version, uuid, host, port, payload: b.slice(off) };
}

function safeClose(ws, code = 1011, reason = "") {
  try { ws.close(code, reason); } catch {}
}

async function handleVlessWs(request, env) {
  const upgrade = request.headers.get("Upgrade");
  if (!upgrade || upgrade.toLowerCase() !== "websocket") return bad(426, "Upgrade required");

  const expected = parseUuidBytes(env.VLESS_UUID);
  if (!expected) return bad(503, "VLESS_UUID not configured");

  const pair = new WebSocketPair();
  const client = pair[0];
  const server = pair[1];
  server.accept();

  let remote = null;
  let remoteWriter = null;
  let headerDone = false;
  let closed = false;

  const cleanup = () => {
    if (closed) return;
    closed = true;
    try { remoteWriter?.close(); } catch {}
    try { remote?.close(); } catch {}
    safeClose(server);
  };

  const pumpRemoteToWs = async (socket) => {
    try {
      const reader = socket.readable.getReader();
      // VLESS response header: [version, 0]
      server.send(new Uint8Array([0, 0]));
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        if (value && value.byteLength) server.send(value);
      }
    } catch {}
    cleanup();
  };

  server.addEventListener("message", async (evt) => {
    if (closed) return;
    try {
      const data = evt.data instanceof ArrayBuffer ? new Uint8Array(evt.data)
        : (ArrayBuffer.isView(evt.data) ? new Uint8Array(evt.data.buffer, evt.data.byteOffset, evt.data.byteLength)
        : new Uint8Array(await new Blob([evt.data]).arrayBuffer()));

      if (!headerDone) {
        const parsed = parseVlessHeader(data);
        if (!parsed.ok || !uuidsEqual(parsed.uuid, expected)) {
          safeClose(server, 1008, "bad header");
          return;
        }
        headerDone = true;
        remote = connect({ hostname: parsed.host, port: parsed.port });
        remoteWriter = remote.writable.getWriter();
        pumpRemoteToWs(remote);
        if (parsed.payload && parsed.payload.length) await remoteWriter.write(parsed.payload);
        return;
      }

      if (remoteWriter && data.length) await remoteWriter.write(data);
    } catch {
      cleanup();
    }
  });

  server.addEventListener("close", cleanup);
  server.addEventListener("error", cleanup);

  return new Response(null, { status: 101, webSocket: client });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health" || url.pathname === "/") {
      return new Response(JSON.stringify({ ok: true, service: env.SERVICE_NAME || "taskovpn-relay-3" }), {
        status: 200,
        headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
      });
    }
    const wsPath = String(env.WS_PATH || "/ws");
    if (url.pathname === wsPath) return handleVlessWs(request, env);
    return bad(404, "not found");
  },
};
