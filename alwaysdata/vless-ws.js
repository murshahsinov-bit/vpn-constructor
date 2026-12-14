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
const net = require('net');
const crypto = require('crypto');

const UUID = String(process.env.VLESS_UUID || '').trim().toLowerCase();
const PORT = Number(process.env.PORT || process.env.ALWAYSDATA_HTTPD_PORT || 8100);
const HOST = process.env.IP || '::';
const WS_PATH = process.env.WS_PATH || '/ws';

if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(UUID)) {
  console.error('[vless-ws] VLESS_UUID env is missing or invalid');
  process.exit(1);
}
const UUID_BUF = Buffer.from(UUID.replace(/-/g, ''), 'hex');

function log(...args) { console.log(new Date().toISOString(), ...args); }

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
    this.buffer = Buffer.alloc(0);
    this.remote = null;
    this.handshakeDone = false;
    this.closed = false;
    this.headerParsed = false;
    this.pending = [];
  }

  start() {
    this.socket.on('data', (chunk) => this.onData(chunk));
    this.socket.on('error', (e) => this.close('socket-error:' + e.message));
    this.socket.on('end', () => this.close('socket-end'));
    this.socket.on('close', () => this.close('socket-close'));
    this.socket.setTimeout(300000, () => this.close('timeout'));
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
      this.remote.write(payload);
    } else {
      this.pending.push(payload);
    }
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

    remote.on('connect', () => {
      // VLESS response header: version + addons(0)
      this.sendWs(Buffer.from([parsed.ver || 0, 0]), 0x2);
      if (parsed.payload && parsed.payload.length > 0) {
        remote.write(parsed.payload);
      }
      for (const p of this.pending) remote.write(p);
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

  sendWs(data, opcode = 0x2) {
    if (this.closed || this.socket.destroyed) return;
    try {
      this.socket.write(encodeWsFrame(data, opcode));
    } catch (_) {
      this.close('write-error');
    }
  }

  close(reason) {
    if (this.closed) return;
    this.closed = true;
    try { if (this.remote && !this.remote.destroyed) this.remote.destroy(); } catch (_) {}
    try { if (!this.socket.destroyed) this.socket.destroy(); } catch (_) {}
    // log only non-noisy closes
    if (reason && !/socket-close|remote-end|client-close/.test(reason)) {
      // keep logs minimal
    }
  }
}

const server = http.createServer((req, res) => {
  if (req.url === '/' || req.url === '/health') {
    res.writeHead(200, { 'content-type': 'text/plain; charset=utf-8' });
    res.end('ok');
    return;
  }
  res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' });
  res.end('not found');
});

server.on('upgrade', (req, socket) => {
  try {
    const url = new URL(req.url || '/', 'http://localhost');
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
