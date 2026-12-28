#!/usr/bin/env node
/**
 * Minimal VLESS-over-WebSocket (no deps) for Alwaysdata Node.js sites.
 * - Listens on process.env.PORT (or PORT env) on :: (IPv6) as required by Alwaysdata.
 * - Path: /ws
 * - UUID: from env VLESS_UUID (required). No secrets in code.
 *
 * This is intentionally small and dependency-free.
 */
'use strict';

const http = require('http');
const https = require('https');
const net = require('net');
const tls = require('tls');
const crypto = require('crypto');

const UUID = String(process.env.VLESS_UUID || '').trim().toLowerCase();
const PORT = Number(process.env.PORT || process.env.ALWAYSDATA_HTTPD_PORT || 8100);
const HOST = process.env.IP || '::';
const WS_PATH = process.env.WS_PATH || '/ws';
// Alwaysdata free tier is shared hosting (public plan: 256 MB RAM, 1/4 CPU, 1 GB SSD;
// no published Mbps bandwidth cap). Default is a conservative plan-based total budget.
// Override via env TOTAL_BANDWIDTH_MBPS when a measured limit is available.
const TOTAL_BANDWIDTH_MBPS = Math.max(1, Number(process.env.TOTAL_BANDWIDTH_MBPS || 20));
// Per-user/per-IP fairness: one heavy downloader should not consume all bandwidth.
const MAX_CONNS_PER_IP = Math.max(1, Number(process.env.MAX_CONNS_PER_IP || 6));
const MAX_CONNS_TOTAL = Math.max(10, Number(process.env.MAX_CONNS_TOTAL || 80));
const SOCKET_BUF_SIZE = Math.max(16 * 1024, Number(process.env.SOCKET_BUF_SIZE || 64 * 1024));
// RF-accessible API/sub proxy origin (Cloudflare Worker edge). Used to serve /api/* and /sub/* from this domain.
// Proxy target for /api/*,/sub/*,/connect/* RF fallback. Prefer custom Worker domain; keep workers.dev as manual override if needed.
const API_PROXY_ORIGIN = String(
  process.env.API_PROXY_ORIGIN || 'https://taskovpn-edge.tabasaranbusinessman.workers.dev'
).replace(/\/+$/, '');
// RF bypass for blocked *.workers.dev SNI: client connects to /ws2 here and we transparently proxy WS to CF relay.
const RELAY_WS_HOST = String(process.env.RELAY_WS_HOST || 'taskovpn-relay-3.shakhsinovmurad.workers.dev').trim();
const RELAY_WS_PATH = String(process.env.RELAY_WS_PATH || '/ws').trim() || '/ws';
const RELAY2_PATH = String(process.env.RELAY2_PATH || '/ws2').trim() || '/ws2';

if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(UUID)) {
  console.error('[vless-ws] VLESS_UUID env is missing or invalid');
  process.exit(1);
}
const UUID_BUF = Buffer.from(UUID.replace(/-/g, ''), 'hex');

let activeConnections = 0;
const activeByIp = new Map();

function clientIpFromReq(req, socket) {
  const xf = String(req?.headers?.['x-forwarded-for'] || '').split(',')[0].trim();
  const raw = xf || socket?.remoteAddress || 'unknown';
  return String(raw).replace(/^::ffff:/i, '').trim() || 'unknown';
}

function takeIpSlot(ip) {
  const n = (activeByIp.get(ip) || 0) + 1;
  activeByIp.set(ip, n);
  return n;
}

function releaseIpSlot(ip) {
  const n = (activeByIp.get(ip) || 0) - 1;
  if (n <= 0) activeByIp.delete(ip);
  else activeByIp.set(ip, n);
}

function tuneSocket(sock) {
  try { sock.setNoDelay(true); } catch (_) {}
  try { sock.setKeepAlive(true, 30000); } catch (_) {}
  try { if (typeof sock.setRecvBufferSize === 'function') sock.setRecvBufferSize(SOCKET_BUF_SIZE); } catch (_) {}
  try { if (typeof sock.setSendBufferSize === 'function') sock.setSendBufferSize(SOCKET_BUF_SIZE); } catch (_) {}
}

function log(...args) { console.log(new Date().toISOString(), ...args); }

function perClientBytesPerSec() {
  // Fair-share: 1 active user = 100% of total, N users = 1/N each.
  const totalBps = (TOTAL_BANDWIDTH_MBPS * 1000000) / 8;
  return Math.max(16384, Math.floor(totalBps / Math.max(1, activeConnections)));
}

function makeAccept(key) {
  return crypto
    .createHash('sha1')
    .update(key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11', 'binary')
    .digest('base64');
}

function encodeWsFrame(data, opcode = 0x2) {
  const payload = Buffer.isBuffer(data) ? data : Buffer.from(data);
  const len = payload.length;
  let header;
  if (len < 126) {
    header = Buffer.alloc(2);
    header[0] = 0x80 | (opcode & 0x0f); // FIN + opcode
    header[1] = len; // no mask
  } else if (len < 65536) {
    header = Buffer.alloc(4);
    header[0] = 0x80 | (opcode & 0x0f);
    header[1] = 126;
    header.writeUInt16BE(len, 2);
  } else {
    header = Buffer.alloc(10);
    header[0] = 0x80 | (opcode & 0x0f);
    header[1] = 127;
    header.writeBigUInt64BE(BigInt(len), 2);
  }
  return Buffer.concat([header, payload]);
}

function parseVlessHeader(buf) {
  // VLESS: ver(1) + uuid(16) + addonsLen(1) + addons(addonsLen) + cmd(1) + port(2) + atype(1) + addr...
  if (buf.length < 24) return null;
  let off = 0;
  const ver = buf[off]; off += 1;
  const uuid = buf.slice(off, off + 16); off += 16;
  if (!uuid.equals(UUID_BUF)) return { ok: false, reason: 'bad-uuid' };
  const addonsLen = buf[off]; off += 1;
  off += addonsLen;
  if (buf.length < off + 4) return null;
  const cmd = buf[off]; off += 1; // 1=tcp, 2=udp
  const port = buf.readUInt16BE(off); off += 2;
  const atype = buf[off]; off += 1;
  let host = '';
  if (atype === 1) { // IPv4
    if (buf.length < off + 4) return null;
    host = Array.from(buf.slice(off, off + 4)).join('.'); off += 4;
  } else if (atype === 2) { // domain
    if (buf.length < off + 1) return null;
    const dlen = buf[off]; off += 1;
    if (buf.length < off + dlen) return null;
    host = buf.slice(off, off + dlen).toString('utf8'); off += dlen;
  } else if (atype === 3) { // IPv6
    if (buf.length < off + 16) return null;
    const parts = [];
    for (let i = 0; i < 16; i += 2) parts.push(buf.readUInt16BE(off + i).toString(16));
    host = parts.join(':'); off += 16;
  } else {
    return { ok: false, reason: 'bad-atype' };
  }
  const payload = buf.slice(off);
  return { ok: true, ver, cmd, port, host, payload };
}

class WsConnection {
  constructor(socket, req) {
    this.socket = socket;
    this.req = req;
    this.ip = clientIpFromReq(req, socket);
    this.buffer = Buffer.alloc(0);
    this.remote = null;
    this.handshakeDone = false;
    this.closed = false;
    this.headerParsed = false;
    this.pending = [];
    // Fair-share token bucket (bytes). Dynamic: rate is recomputed from activeConnections.
    this.tbTokens = perClientBytesPerSec();
    this.tbLast = Date.now();
    this.wsQueue = [];
    this.wsQueueBytes = 0;
    this.remoteQueue = [];
    this.remoteQueueBytes = 0;
    this.flushTimer = null;
    this.counted = false;
    this.ipCounted = false;
  }

  start() {
    if (activeConnections >= MAX_CONNS_TOTAL) {
      this.close('global-conn-limit');
      return;
    }
    const ipN = takeIpSlot(this.ip);
    this.ipCounted = true;
    if (ipN > MAX_CONNS_PER_IP) {
      this.close('per-ip-conn-limit');
      return;
    }
    activeConnections += 1;
    this.counted = true;
    tuneSocket(this.socket);
    log('[vless-ws] active=', activeConnections, 'ip=', this.ip, 'ipConns=', ipN, 'perClientBps=', perClientBytesPerSec());
    this.socket.on('data', (chunk) => this.onData(chunk));
    this.socket.on('error', (e) => this.close('socket-error:' + e.message));
    this.socket.on('end', () => this.close('socket-end'));
    this.socket.on('close', () => this.close('socket-close'));
    this.socket.setTimeout(300000, () => this.close('timeout'));
  }

  refillTokens() {
    const now = Date.now();
    const elapsed = Math.max(0, now - this.tbLast);
    if (elapsed <= 0) return;
    this.tbLast = now;
    const rate = perClientBytesPerSec();
    const cap = Math.max(rate * 2, 256 * 1024); // allow small bursts (2s cap)
    this.tbTokens = Math.min(cap, this.tbTokens + (rate * elapsed) / 1000);
  }

  takeTokens(n) {
    this.refillTokens();
    if (this.tbTokens >= n) {
      this.tbTokens -= n;
      return n;
    }
    return 0;
  }

  scheduleFlush() {
    if (this.closed || this.flushTimer) return;
    this.flushTimer = setTimeout(() => {
      this.flushTimer = null;
      this.flushQueues();
    }, 20);
  }

  enqueue(queueName, chunk) {
    const maxQueued = 2 * 1024 * 1024;
    const q = queueName === 'ws' ? this.wsQueue : this.remoteQueue;
    q.push(chunk);
    if (queueName === 'ws') this.wsQueueBytes += chunk.length;
    else this.remoteQueueBytes += chunk.length;
    const total = this.wsQueueBytes + this.remoteQueueBytes;
    if (total > maxQueued) {
      this.close('throttle-queue-overflow');
      return false;
    }
    this.scheduleFlush();
    return true;
  }

  flushQueues() {
    if (this.closed) return;
    this.refillTokens();
    // Fair-share: serve remote->ws and ws->remote from same per-client bucket.
    while (this.wsQueue.length > 0) {
      const chunk = this.wsQueue[0];
      if (this.takeTokens(chunk.length) < chunk.length) { this.scheduleFlush(); return; }
      this.wsQueue.shift();
      this.wsQueueBytes -= chunk.length;
      this._writeWsRaw(chunk);
      if (this.closed) return;
    }
    while (this.remoteQueue.length > 0) {
      const chunk = this.remoteQueue[0];
      if (!this.remote || this.remote.destroyed) { this.remoteQueue = []; this.remoteQueueBytes = 0; return; }
      if (this.takeTokens(chunk.length) < chunk.length) { this.scheduleFlush(); return; }
      this.remoteQueue.shift();
      this.remoteQueueBytes -= chunk.length;
      try { this.remote.write(chunk); } catch (_) { this.close('remote-write-error'); return; }
      if (this.closed) return;
    }
  }

  onData(chunk) {
    if (this.closed) return;
    this.buffer = Buffer.concat([this.buffer, chunk]);
    while (!this.closed) {
      const frame = this.readFrame();
      if (!frame) break;
      this.handleFrame(frame);
    }
  }

  readFrame() {
    if (this.buffer.length < 2) return null;
    const b0 = this.buffer[0];
    const b1 = this.buffer[1];
    const fin = (b0 & 0x80) !== 0;
    const opcode = b0 & 0x0f;
    const masked = (b1 & 0x80) !== 0;
    let len = b1 & 0x7f;
    let off = 2;
    if (len === 126) {
      if (this.buffer.length < off + 2) return null;
      len = this.buffer.readUInt16BE(off); off += 2;
    } else if (len === 127) {
      if (this.buffer.length < off + 8) return null;
      const big = this.buffer.readBigUInt64BE(off);
      if (big > BigInt(Number.MAX_SAFE_INTEGER)) { this.close('frame-too-large'); return null; }
      len = Number(big); off += 8;
    }
    let mask;
    if (masked) {
      if (this.buffer.length < off + 4) return null;
      mask = this.buffer.slice(off, off + 4); off += 4;
    }
    if (this.buffer.length < off + len) return null;
    let payload = Buffer.from(this.buffer.slice(off, off + len));
    this.buffer = this.buffer.slice(off + len);
    if (masked && mask) {
      for (let i = 0; i < payload.length; i++) payload[i] ^= mask[i % 4];
    }
    return { fin, opcode, payload };
  }

  handleFrame(frame) {
    const { opcode, payload } = frame;
    if (opcode === 0x8) { // close
      this.sendWs(Buffer.alloc(0), 0x8);
      this.close('client-close');
      return;
    }
    if (opcode === 0x9) { // ping
      this.sendWs(payload, 0xA);
      return;
    }
    if (opcode === 0xA) return; // pong
    if (opcode !== 0x1 && opcode !== 0x2) return; // ignore others

    if (!this.headerParsed) {
      this.headerParsed = true;
      this.handleFirstPacket(payload);
      return;
    }

    if (this.remote && !this.remote.destroyed) {
      this.sendToRemote(payload);
    } else {
      this.pending.push(payload);
    }
  }

  sendToRemote(payload) {
    if (this.closed || !this.remote || this.remote.destroyed) return;
    this.refillTokens();
    // Fast path: no queue and enough tokens.
    if (this.remoteQueue.length === 0 && this.takeTokens(payload.length) >= payload.length) {
      try { this.remote.write(payload); } catch (_) { this.close('remote-write-error'); }
      return;
    }
    // Need to account for token we didn't take in fast path check properly.
    this.enqueue('remote', payload);
  }

  handleFirstPacket(buf) {
    const parsed = parseVlessHeader(buf);
    if (!parsed) { this.close('bad-vless-header'); return; }
    if (!parsed.ok) { this.close(parsed.reason || 'vless-reject'); return; }
    if (parsed.cmd === 2) {
      // UDP ASSOC (common in Xray). We don't support UDP; reply success header and drop.
      this.sendWs(Buffer.from([parsed.ver || 0, 0]), 0x2);
      // keep socket open; client may not use it further
      return;
    }
    if (parsed.cmd !== 1) { this.close('unsupported-cmd'); return; }

    log('[vless-ws] connect', parsed.host + ':' + parsed.port);
    const remote = net.createConnection({ host: parsed.host, port: parsed.port });
    this.remote = remote;
    tuneSocket(remote);

    remote.on('connect', () => {
      // VLESS response header: version + addons(0)
      this.sendWs(Buffer.from([parsed.ver || 0, 0]), 0x2);
      if (parsed.payload && parsed.payload.length > 0) {
        this.sendToRemote(parsed.payload);
      }
      for (const p of this.pending) this.sendToRemote(p);
      this.pending = [];
    });

    remote.on('data', (data) => {
      if (!this.closed) this.sendWs(data, 0x2);
    });
    remote.on('error', (e) => this.close('remote-error:' + e.message));
    remote.on('end', () => this.close('remote-end'));
    remote.on('close', () => this.close('remote-close'));
    remote.setTimeout(300000, () => this.close('remote-timeout'));
  }

  _writeWsRaw(data, opcode = 0x2) {
    if (this.closed || this.socket.destroyed) return;
    try {
      this.socket.write(encodeWsFrame(data, opcode));
    } catch (_) {
      this.close('write-error');
    }
  }

  sendWs(data, opcode = 0x2) {
    if (this.closed || this.socket.destroyed) return;
    const payload = Buffer.isBuffer(data) ? data : Buffer.from(data);
    // Control frames (pong/close/header response) are small; send immediately.
    if (opcode !== 0x2 && opcode !== 0x1) {
      this._writeWsRaw(payload, opcode);
      return;
    }
    this.refillTokens();
    if (this.wsQueue.length === 0 && this.takeTokens(payload.length) >= payload.length) {
      this._writeWsRaw(payload, opcode);
      return;
    }
    this.enqueue('ws', payload);
  }

  close(reason) {
    if (this.closed) return;
    this.closed = true;
    if (this.flushTimer) { try { clearTimeout(this.flushTimer); } catch (_) {} this.flushTimer = null; }
    if (this.counted) { this.counted = false; activeConnections = Math.max(0, activeConnections - 1); }
    if (this.ipCounted) { this.ipCounted = false; releaseIpSlot(this.ip); }
    this.wsQueue = []; this.remoteQueue = []; this.wsQueueBytes = 0; this.remoteQueueBytes = 0;
    try { if (this.remote && !this.remote.destroyed) this.remote.destroy(); } catch (_) {}
    try { if (!this.socket.destroyed) this.socket.destroy(); } catch (_) {}
    // keep logs minimal; avoid noisy closes
    if (reason && !/socket-close|remote-end|client-close/.test(reason)) {
      // intentional no-op (minimal logs)
    }
  }
}

function isLocalOnlyPath(urlPath) {
  const p = String(urlPath || '/').split('?')[0];
  return p === '/health' || p === '/stats' || p === WS_PATH || p === RELAY2_PATH;
}

function shouldProxyPath(urlPath) {
  // Proxy site + API + static assets through alwaysdata so RF mobile clients only see tasko.alwaysdata.net.
  return !isLocalOnlyPath(urlPath);
}

function rewriteProxiedLocation(value, req) {
  const raw = String(value || '').trim();
  if (!raw) return raw;
  try {
    const reqHost = String((req.headers && req.headers['x-forwarded-host']) || req.headers.host || 'tasko.alwaysdata.net').split(',')[0].trim();
    const reqProto = String((req.headers && req.headers['x-forwarded-proto']) || 'https').split(',')[0].trim() || 'https';
    const base = `${reqProto}://${reqHost || 'tasko.alwaysdata.net'}`;
    const u = new URL(raw, API_PROXY_ORIGIN);
    const host = u.hostname.toLowerCase();
    const blocked = host.endsWith('.workers.dev') || host === 'murshahsinov-bit.github.io';
    if (blocked) {
      return base + u.pathname + u.search + u.hash;
    }
    // Keep relative-like same-origin rewrites on our origin.
    if (host === String(reqHost || '').toLowerCase()) return base + u.pathname + u.search + u.hash;
    return raw;
  } catch (_) {
    return raw;
  }
}

function proxyToEdge(req, res, opts = {}) {
  let target;
  try {
    target = new URL(req.url || '/', API_PROXY_ORIGIN);
  } catch (_) {
    res.writeHead(400, { 'content-type': 'text/plain; charset=utf-8' });
    res.end('bad request');
    return;
  }

  const hopByHop = new Set([
    'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
    'te', 'trailer', 'transfer-encoding', 'upgrade', 'host'
  ]);
  const headers = {};
  for (const [k, v] of Object.entries(req.headers || {})) {
    const lk = k.toLowerCase();
    if (hopByHop.has(lk) || v === undefined) continue;
    headers[k] = v;
  }
  headers['host'] = target.host;
  headers['x-forwarded-host'] = req.headers['host'] || '';
  headers['x-forwarded-proto'] = 'https';
  headers['x-forwarded-for'] = req.socket && req.socket.remoteAddress ? String(req.socket.remoteAddress) : '';
  headers['x-tasko-proxy'] = 'alwaysdata-edge';

  const isHttps = target.protocol === 'https:';
  const client = isHttps ? https : http;
  const reqOpts = {
    protocol: target.protocol,
    hostname: target.hostname,
    port: target.port || (isHttps ? 443 : 80),
    method: req.method || 'GET',
    path: target.pathname + target.search,
    headers,
    timeout: 30000,
  };

  const upstream = client.request(reqOpts, (upRes) => {
    const outHeaders = {};
    for (const [k, v] of Object.entries(upRes.headers || {})) {
      const lk = k.toLowerCase();
      if (hopByHop.has(lk) || lk === 'content-length') continue;
      if (lk === 'location') {
        outHeaders[k] = rewriteProxiedLocation(Array.isArray(v) ? v[0] : v, req);
        continue;
      }
      outHeaders[k] = v;
    }
    // Preserve origin content-length when present for non-chunked responses.
    if (upRes.headers['content-length'] !== undefined) outHeaders['content-length'] = upRes.headers['content-length'];
    res.writeHead(upRes.statusCode || 502, outHeaders);
    upRes.pipe(res);
    upRes.on('error', () => { try { res.destroy(); } catch (_) {} });
  });

  upstream.on('timeout', () => {
    upstream.destroy(new Error('upstream timeout'));
  });
  upstream.on('error', (err) => {
    if (res.headersSent) {
      try { res.destroy(); } catch (_) {}
      return;
    }
    if (opts && opts.allowLocalFallback && serveLocalFallback(req, res)) return;
    res.writeHead(502, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
    res.end(JSON.stringify({ ok: false, error: 'proxy_error', message: String(err && err.message || err) }));
  });

  req.on('error', () => { try { upstream.destroy(); } catch (_) {} });
  const m = String(req.method || 'GET').toUpperCase();
  if (m === 'GET' || m === 'HEAD' || m === 'OPTIONS') {
    upstream.end();
  } else {
    req.pipe(upstream);
  }
}

const fs = require('fs');
const path = require('path');
const SITE_ROOT = path.resolve(__dirname, '..', 'site');
const MIME = { '.html':'text/html; charset=utf-8', '.js':'application/javascript; charset=utf-8', '.css':'text/css; charset=utf-8', '.json':'application/json; charset=utf-8', '.png':'image/png', '.jpg':'image/jpeg', '.jpeg':'image/jpeg', '.svg':'image/svg+xml', '.webp':'image/webp', '.ico':'image/x-icon', '.txt':'text/plain; charset=utf-8', '.xml':'application/xml; charset=utf-8', '.webmanifest':'application/manifest+json; charset=utf-8' };

function serveLocalFallback(req, res) {
  try {
    const p = String((req.url || '/').split('?')[0] || '/');
    let rel = p === '/' ? '/index.html' : p;
    // prevent path traversal
    const safe = path.normalize(rel).replace(/^([\\/])+/, '');
    let file = path.join(SITE_ROOT, safe);
    if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, 'index.html');
    // try /webapp -> /webapp/index.html etc already handled
    if (!fs.existsSync(file)) {
      // try adding .html
      const htmlTry = file + '.html';
      if (fs.existsSync(htmlTry)) file = htmlTry;
    }
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return false;
    const ext = path.extname(file).toLowerCase();
    const data = fs.readFileSync(file);
    res.writeHead(200, { 'content-type': MIME[ext] || 'application/octet-stream', 'cache-control': ext === '.html' ? 'no-store' : 'public, max-age=300' });
    res.end(data);
    return true;
  } catch (_) {
    return false;
  }
}

function timingSafeEqualStr(a, b) {
  const aa = Buffer.from(String(a || ''), 'utf8');
  const bb = Buffer.from(String(b || ''), 'utf8');
  if (aa.length !== bb.length) return false;
  try { return crypto.timingSafeEqual(aa, bb); } catch (_) { return false; }
}

function isAuthorizedReload(req) {
  const secret = String(process.env.ADMIN_RELOAD_SECRET || process.env.VLESS_UUID || '').trim();
  if (!secret) return false;
  const auth = String((req.headers && req.headers['authorization']) || '').trim();
  const m = auth.match(/^Bearer\s+(.+)$/i);
  if (!m) return false;
  return timingSafeEqualStr(m[1].trim(), secret);
}

async function handleAdminReload(req, res) {
  if (String(req.method || 'GET').toUpperCase() !== 'POST') {
    res.writeHead(405, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
    res.end(JSON.stringify({ ok: false, error: 'method_not_allowed' }));
    return;
  }
  if (!isAuthorizedReload(req)) {
    res.writeHead(403, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
    res.end(JSON.stringify({ ok: false, error: 'forbidden' }));
    return;
  }
  try {
    const srcUrl = String(process.env.RELOAD_SOURCE_URL || 'https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/alwaysdata/vless-ws.js').trim();
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(new Error('timeout')), 8000);
    let r;
    try {
      r = await fetch(srcUrl, { signal: ac.signal, headers: { 'user-agent': 'taskovpn-alwaysdata-reload/1.0' } });
    } finally {
      clearTimeout(timer);
    }
    const content = (r && r.ok) ? await r.text() : '';
    // Hard validation before overwrite (prevents reboot loop on bad upstream payload)
    const valid = !!(r && r.status === 200 && content.length > 1000 && content.includes('createServer') && content.includes('VLESS_UUID'));
    if (!valid) {
      res.writeHead(502, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
      res.end(JSON.stringify({ ok: false, error: 'invalid_upstream_payload' }));
      return;
    }
    const target = __filename;
    const tmp = target + '.tmp';
    fs.writeFileSync(tmp, content, 'utf8');
    fs.renameSync(tmp, target);
    res.writeHead(200, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
    res.end(JSON.stringify({ ok: true, reloading: true }));
    setTimeout(() => process.exit(0), 500);
  } catch (_) {
    if (!res.headersSent) {
      res.writeHead(502, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
      res.end(JSON.stringify({ ok: false, error: 'reload_failed' }));
    }
  }
}

const server = http.createServer((req, res) => {
  const pathOnly = String(req.url || '/').split('?')[0];
  if (pathOnly === '/health') {
    res.writeHead(200, { 'content-type': 'text/plain; charset=utf-8' });
    res.end('ok');
    return;
  }
  if (pathOnly === '/stats') {
    const body = JSON.stringify({
      ok: true,
      activeConnections,
      totalBandwidthMbps: TOTAL_BANDWIDTH_MBPS,
      perClientMbps: Number((TOTAL_BANDWIDTH_MBPS / Math.max(1, activeConnections)).toFixed(3)),
    });
    res.writeHead(200, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
    res.end(body);
    return;
  }
  if (pathOnly === '/admin/reload') {
    Promise.resolve(handleAdminReload(req, res)).catch(() => {
      try {
        if (!res.headersSent) {
          res.writeHead(500, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
          res.end(JSON.stringify({ ok: false, error: 'reload_failed' }));
        }
      } catch (_) {}
    });
    return;
  }
  if (shouldProxyPath(pathOnly)) {
    proxyToEdge(req, res, { allowLocalFallback: true });
    return;
  }
  // RF-safe bot menu images: https://tasko.alwaysdata.net/assets/bot/<name>
  {
    const m = pathOnly.match(/^\/assets\/bot\/([a-zA-Z0-9._-]+)$/);
    if (m) {
      const name = m[1];
      const allowed = new Set(['menu_main.png','menu_faq.png','menu_promo.png','menu_ref.png','menu_sub.png','menu_subcheck.png','menu_tariffs.png','menu_trial.png']);
      if (!allowed.has(name)) {
        res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' });
        res.end('not found');
        return;
      }
      const upstreams = [
        `https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/site/assets/bot/${name}`,
        `https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/site/assets/bot/${name}`,
      ];
      (async () => {
        for (const u of upstreams) {
          try {
            const r = await fetch(u, { signal: AbortSignal.timeout(8000), headers: { 'user-agent': 'tasko-alwaysdata-asset/1.0' } });
            if (!r || !r.ok) continue;
            const buf = Buffer.from(await r.arrayBuffer());
            if (!buf.length) continue;
            res.writeHead(200, {
              'content-type': name.endsWith('.png') ? 'image/png' : 'application/octet-stream',
              'content-length': String(buf.length),
              'cache-control': 'public, max-age=3600, s-maxage=86400',
              'access-control-allow-origin': '*',
            });
            res.end(buf);
            return;
          } catch (_) { /* try next */ }
        }
        if (!res.headersSent) {
          res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' });
          res.end('asset fetch failed');
        }
      })().catch(() => {
        try { if (!res.headersSent) { res.writeHead(500, { 'cache-control': 'no-store' }); res.end('error'); } } catch (_) {}
      });
      return;
    }
  }
  res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' });
  res.end('not found');
});

function proxyRelayWs(req, socket, head) {
  // Transparent WS proxy: keep client's WS handshake, but tunnel to CF relay via TLS.
  // This bypasses RF SNI blocks on *.workers.dev because the client only sees tasko.alwaysdata.net.
  const relayHost = RELAY_WS_HOST;
  const relayPath = RELAY_WS_PATH;
  const key = req.headers['sec-websocket-key'];
  if (!key) {
    try { socket.write('HTTP/1.1 400 Bad Request\r\n\r\n'); } catch (_) {}
    try { socket.destroy(); } catch (_) {}
    return;
  }

  tuneSocket(socket);
  const upstream = tls.connect({
    host: relayHost,
    port: 443,
    servername: relayHost,
    rejectUnauthorized: true,
  }, () => {
    tuneSocket(upstream);
    const headers = [
      `GET ${relayPath} HTTP/1.1`,
      `Host: ${relayHost}`,
      'Upgrade: websocket',
      'Connection: Upgrade',
      `Sec-WebSocket-Key: ${key}`,
      'Sec-WebSocket-Version: 13',
      `User-Agent: ${req.headers['user-agent'] || 'tasko-relay-bridge'}`,
      '\r\n'
    ].join('\r\n');
    try { upstream.write(headers); } catch (_) {}
    if (head && head.length) {
      try { upstream.write(head); } catch (_) {}
    }
  });

  let clientAuthed = false;
  let headerBuf = Buffer.alloc(0);

  upstream.on('data', (chunk) => {
    if (clientAuthed) {
      if (!socket.destroyed) {
        try { socket.write(chunk); } catch (_) {}
      }
      return;
    }
    headerBuf = Buffer.concat([headerBuf, chunk]);
    const idx = headerBuf.indexOf('\r\n\r\n');
    if (idx === -1) {
      if (headerBuf.length > 8192) {
        try { socket.write('HTTP/1.1 502 Bad Gateway\r\n\r\n'); } catch (_) {}
        try { socket.destroy(); upstream.destroy(); } catch (_) {}
      }
      return;
    }
    const headerText = headerBuf.slice(0, idx).toString('utf8');
    const rest = headerBuf.slice(idx + 4);
    const statusLine = headerText.split('\r\n')[0] || '';
    if (!/^HTTP\/1\.[01] 101\b/.test(statusLine)) {
      try { socket.write('HTTP/1.1 502 Bad Gateway\r\n\r\n'); } catch (_) {}
      try { socket.destroy(); upstream.destroy(); } catch (_) {}
      return;
    }
    // Complete client WS handshake with our own accept (client's key).
    const accept = makeAccept(String(key));
    const resp = [
      'HTTP/1.1 101 Switching Protocols',
      'Upgrade: websocket',
      'Connection: Upgrade',
      `Sec-WebSocket-Accept: ${accept}`,
      '',
      ''
    ].join('\r\n');
    try { socket.write(resp); } catch (_) {}
    clientAuthed = true;
    if (rest.length && !socket.destroyed) {
      try { socket.write(rest); } catch (_) {}
    }
  });

  socket.on('data', (chunk) => {
    if (clientAuthed && !upstream.destroyed) {
      try { upstream.write(chunk); } catch (_) {}
    } else if (!clientAuthed && !upstream.destroyed) {
      // Shouldn't happen (client sends after handshake), but buffer-safe: forward anyway.
      try { upstream.write(chunk); } catch (_) {}
    }
  });

  const cleanup = () => {
    try { if (!upstream.destroyed) upstream.destroy(); } catch (_) {}
    try { if (!socket.destroyed) socket.destroy(); } catch (_) {}
  };
  socket.on('error', cleanup);
  socket.on('close', cleanup);
  upstream.on('error', cleanup);
  upstream.on('close', cleanup);
}

server.on('upgrade', (req, socket) => {
  try {
    const url = new URL(req.url || '/', 'http://localhost');
    if (url.pathname === RELAY2_PATH) {
      proxyRelayWs(req, socket, null);
      return;
    }
    if (url.pathname !== WS_PATH) {
      socket.write('HTTP/1.1 404 Not Found\r\n\r\n');
      socket.destroy();
      return;
    }
    const key = req.headers['sec-websocket-key'];
    if (!key) {
      socket.write('HTTP/1.1 400 Bad Request\r\n\r\n');
      socket.destroy();
      return;
    }
    const accept = makeAccept(String(key));
    const headers = [
      'HTTP/1.1 101 Switching Protocols',
      'Upgrade: websocket',
      'Connection: Upgrade',
      `Sec-WebSocket-Accept: ${accept}`,
      '',
      ''
    ].join('\r\n');
    socket.write(headers);
    const conn = new WsConnection(socket, req);
    conn.start();
  } catch (e) {
    try { socket.destroy(); } catch (_) {}
  }
});

server.on('error', (err) => {
  log('[vless-ws] server error', err && err.message ? err.message : err);
  process.exit(1);
});

server.listen(PORT, HOST, () => {
  log(`[vless-ws] listening on ${HOST}:${PORT} path=${WS_PATH}`);
});
