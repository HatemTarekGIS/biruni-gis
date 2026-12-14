/*
 * Biruni relay Worker (Cloudflare Workers + Durable Objects Hibernation API).
 * Free-tier note: one hub object serves all rooms; at the limit, connections fail,
 * the client backs off for 10 minutes, and the other levels carry on.
 * No logging of topics or IPs. Per-network limits use a keyed daily code of the caller's network, never the address.
 */
import { Hub } from './hub.js';

const PATH_RE = /^\/r\/(biruni[0-9a-f]{40})$/;
const ALLOWED_ORIGINS = new Set(['https://photos.biruni-gis.com', 'https://biruni-gis.com']);
const LOCAL_ORIGIN_RE = /^https:\/\/127\.0\.0\.1:([1-9]\d{0,4})$/;
const ROOM_RE = /^[0-9a-f]{16}$/;
const DEV_RE = /^[A-Za-z0-9_-]{1,64}$/;
const BFP_RE = /^\d{6}-[0-9a-f]{12}\.bfp$/;
const BGP_RE = /^\d{9}-\d{9}-[\w-]{6}\.bgp$/;
const SHA_RE = /^[0-9a-f]{64}$/;
const OBJ_RE = /^\/mb\/o\/([0-9a-f]{16})\/([A-Za-z0-9_-]{1,64})\/([^/]+)$/;
const RC_RE = /^\/mb\/rc\/([0-9a-f]{16})\/([A-Za-z0-9_-]{1,64})\.json$/;
const MB_MAX = { bfp: 6291456, bgp: 122880, rc: 262144 };
const URL_TTL = 600;
const ENC = new TextEncoder();

function originAllowed(origin) {
  if (!origin) return false;
  if (ALLOWED_ORIGINS.has(origin)) return true;
  const m = LOCAL_ORIGIN_RE.exec(origin);
  return !!m && Number(m[1]) <= 65535;
}

function cors(origin) {
  const h = {};
  if (origin && originAllowed(origin)) {
    h['Access-Control-Allow-Origin'] = origin;
    h['Vary'] = 'Origin';
  }
  return h;
}

function json(status, obj, origin, extra) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      'Content-Type': 'application/json',
      'Cache-Control': 'no-store',
      ...(extra || {}),
      ...cors(origin),
    },
  });
}

// The declared body size: a plain number, or null (missing, chunked, or not a number).
function declaredLength(request) {
  const cl = request.headers.get('Content-Length');
  if (cl === null || !/^\d{1,10}$/.test(cl)) return null;
  return Number(cl);
}

// Reads at most `max` bytes of the body; null when there is more (the rest is not read).
async function readCapped(request, max) {
  if (!request.body) return new Uint8Array(0);
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > max) {
      try { await reader.cancel(); } catch {}
      return null;
    }
    chunks.push(value);
  }
  const out = new Uint8Array(total);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.byteLength;
  }
  return out;
}

// Per-device and per-room limits of the mailbox (one bucket can be filled by anyone holding an upload token).
const MB_DEV_MAX_OBJECTS = 1000;
const MB_DEV_MAX_BYTES = 2147483648;
const MB_ROOM_PAGE = 1000;

async function mailboxFull(env, room, dev) {
  const d = await env.MB.list({ prefix: `o/${room}/${dev}/`, limit: MB_DEV_MAX_OBJECTS });
  const objs = d.objects || [];
  let bytes = 0;
  for (const o of objs) bytes += Number(o.size) || 0;
  if (objs.length >= MB_DEV_MAX_OBJECTS || d.truncated || bytes > MB_DEV_MAX_BYTES) return true;
  const r1 = await env.MB.list({ prefix: `o/${room}/`, limit: MB_ROOM_PAGE });
  if (r1.truncated) {
    const r2 = await env.MB.list({ prefix: `o/${room}/`, cursor: r1.cursor, limit: MB_ROOM_PAGE });
    if (r2.truncated || (r2.objects || []).length >= MB_ROOM_PAGE) return true;
  }
  return false;
}

function b64uEnc(buf) {
  let s = '';
  const b = new Uint8Array(buf);
  for (let i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function b64uDec(str) {
  if (typeof str !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(str)) return null;
  try {
    const pad = str.replace(/-/g, '+').replace(/_/g, '/') + '=';
    const bin = atob(pad);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  } catch {
    return null;
  }
}

function hmacKey(env) {
  return crypto.subtle.importKey(
    'raw',
    ENC.encode(String(env.MB_SECRET || '')),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign', 'verify']
  );
}

async function tokenOk(env, bearer, purpose, room) {
  if (!ROOM_RE.test(room)) return false;
  const sig = b64uDec(bearer);
  if (!sig) return false;
  const key = await hmacKey(env);
  return crypto.subtle.verify('HMAC', key, sig, ENC.encode(purpose + '|' + room));
}

function getBearer(request) {
  const auth = request.headers.get('Authorization') || '';
  if (!auth.startsWith('Bearer ')) return null;
  const t = auth.slice(7).trim();
  return t || null;
}

function nameMax(name) {
  if (BFP_RE.test(name)) return MB_MAX.bfp;
  if (BGP_RE.test(name)) return MB_MAX.bgp;
  return 0;
}

async function mailbox(request, env, url) {
  const origin = request.headers.get('Origin') || '';
  const method = request.method.toUpperCase();
  const path = url.pathname;

  if (origin && !originAllowed(origin)) {
    return new Response('Forbidden', { status: 403 });
  }
  if (method === 'OPTIONS') {
    return new Response(null, {
      status: 204,
      headers: {
        ...cors(origin),
        'Access-Control-Allow-Methods': 'GET, POST, PUT, OPTIONS',
        'Access-Control-Allow-Headers': 'Authorization, Content-Type',
        'Access-Control-Max-Age': '86400',
      },
    });
  }
  const hasMb = !!(env && env.MB && env.MB_SECRET);
  if (path === '/v') {
    if (method !== 'GET') return json(405, { error: 'method' }, origin);
    return json(200, { rel: 3, mb: hasMb }, origin);
  }
  if (path === '/t') {
    if (method !== 'GET') return json(405, { error: 'method' }, origin);
    return json(200, { now: Date.now() }, origin);
  }
  if (!hasMb) {
    return json(501, { error: 'no-mailbox' }, origin);
  }
  if (method !== 'GET' && method !== 'POST' && method !== 'PUT') {
    return json(405, { error: 'method' }, origin);
  }

  if (path === '/mb/sign') {
    if (method !== 'POST') return json(405, { error: 'method' }, origin);
    const bearer = getBearer(request);
    if (!bearer) return json(401, { error: 'no-auth' }, origin);
    // nothing is read before the declared size is known and small (the token needs the room, which is in the body)
    const declared = declaredLength(request);
    if (declared === null) return json(411, { error: 'length-required' }, origin);
    if (declared > 1024) return json(413, { error: 'too-large' }, origin);
    const rawBytes = await readCapped(request, 1024);
    if (rawBytes === null) return json(413, { error: 'too-large' }, origin);
    const raw = new TextDecoder().decode(rawBytes);
    let body;
    try {
      body = JSON.parse(raw);
    } catch {
      return json(400, { error: 'bad-json' }, origin);
    }
    const { room, dev, name, size, sha } = body || {};
    if (typeof room !== 'string' || !ROOM_RE.test(room)) {
      return json(400, { error: 'bad-fields' }, origin);
    }
    if (!(await tokenOk(env, bearer, 'up', room))) {
      return json(403, { error: 'forbidden' }, origin);
    }
    const max = typeof name === 'string' ? nameMax(name) : 0;
    if (
      typeof dev !== 'string' || !DEV_RE.test(dev) ||
      !max ||
      typeof sha !== 'string' || !SHA_RE.test(sha) ||
      typeof size !== 'number' || !Number.isInteger(size) || size <= 0
    ) {
      return json(400, { error: 'bad-fields' }, origin);
    }
    if (size > max) return json(413, { error: 'too-large' }, origin);
    if (await mailboxFull(env, room, dev)) {
      return json(429, { error: 'quota' }, origin, { 'Retry-After': '3600' });
    }
    const e = Math.floor(Date.now() / 1000) + URL_TTL;
    const key = `o/${room}/${dev}/${name}`;
    const hKey = await hmacKey(env);
    const sigBuf = await crypto.subtle.sign('HMAC', hKey, ENC.encode(`PUT|${key}|${size}|${sha}|${e}`));
    const s = b64uEnc(sigBuf);
    return json(200, { url: `/mb/${key}?e=${e}&z=${size}&h=${sha}&s=${s}`, e }, origin);
  }

  if (path === '/mb/list') {
    if (method !== 'GET') return json(405, { error: 'method' }, origin);
    const bearer = getBearer(request);
    if (!bearer) return json(401, { error: 'no-auth' }, origin);
    const room = url.searchParams.get('room') || '';
    if (!ROOM_RE.test(room)) return json(400, { error: 'bad-room' }, origin);
    if (!(await tokenOk(env, bearer, 'of', room))) {
      return json(403, { error: 'forbidden' }, origin);
    }
    const cursor = url.searchParams.get('cursor') || undefined;
    const listed = await env.MB.list({
      prefix: `o/${room}/`,
      cursor,
      limit: 500,
      include: ['customMetadata'],
    });
    const objects = (listed.objects || []).map((o) => ({
      key: o.key,
      size: o.size,
      up: o.uploaded instanceof Date ? o.uploaded.getTime() : Number(o.uploaded) || 0,
      sha: (o.customMetadata && o.customMetadata.sha) || '',
    }));
    return json(200, {
      objects,
      cursor: listed.truncated ? (listed.cursor || '') : '',
      more: !!listed.truncated,
    }, origin);
  }

  const mObj = OBJ_RE.exec(path);
  if (mObj) {
    const [, room, dev, name] = mObj;
    const max = nameMax(name);
    if (!max) return json(400, { error: 'bad-name' }, origin);
    const key = `o/${room}/${dev}/${name}`;

    if (method === 'PUT') {
      const eStr = url.searchParams.get('e') || '';
      const zStr = url.searchParams.get('z') || '';
      const h = url.searchParams.get('h') || '';
      const s = url.searchParams.get('s') || '';
      if (!/^\d+$/.test(eStr) || !/^\d+$/.test(zStr) || !SHA_RE.test(h)) {
        return json(400, { error: 'bad-query' }, origin);
      }
      const e = Number(eStr);
      const z = Number(zStr);
      if (!Number.isInteger(z) || z <= 0) return json(400, { error: 'bad-size' }, origin);
      if (z > max) return json(413, { error: 'too-large' }, origin);
      const sigBytes = b64uDec(s);
      if (!sigBytes) return json(403, { error: 'bad-sig' }, origin);
      const hKey = await hmacKey(env);
      const okSig = await crypto.subtle.verify(
        'HMAC',
        hKey,
        sigBytes,
        ENC.encode(`PUT|${key}|${z}|${h}|${e}`)
      );
      if (!okSig) return json(403, { error: 'bad-sig' }, origin);
      const nowSec = Math.floor(Date.now() / 1000);
      if (e < nowSec || e > nowSec + URL_TTL) {
        return json(403, { error: 'expired' }, origin);
      }
      const cl = request.headers.get('Content-Length');
      if (cl === null || !/^\d+$/.test(cl) || Number(cl) !== z) {
        return json(400, { error: 'bad-length' }, origin);
      }
      const existing = await env.MB.head(key);
      if (existing) {
        const oldSha = existing.customMetadata && existing.customMetadata.sha;
        if (oldSha === h) return json(200, { ok: true, had: true }, origin);
        return json(409, { error: 'exists' }, origin);
      }
      let putRes;
      try {
        putRes = await env.MB.put(key, request.body, {
          sha256: h,
          onlyIf: new Headers({ 'If-None-Match': '*' }),
          customMetadata: { sha: h },
        });
      } catch {
        return json(400, { error: 'bad-sha' }, origin);
      }
      if (!putRes) {
        const cur = await env.MB.head(key);
        if (cur && cur.customMetadata && cur.customMetadata.sha === h) {
          return json(200, { ok: true, had: true }, origin);
        }
        return json(409, { error: 'exists' }, origin);
      }
      return json(201, { ok: true }, origin);
    }

    if (method === 'GET') {
      const bearer = getBearer(request);
      if (!bearer) return json(401, { error: 'no-auth' }, origin);
      if (!(await tokenOk(env, bearer, 'of', room))) {
        return json(403, { error: 'forbidden' }, origin);
      }
      const obj = await env.MB.get(key);
      if (!obj) return json(404, { error: 'not-found' }, origin);
      return new Response(obj.body, {
        status: 200,
        headers: {
          'Content-Type': 'application/octet-stream',
          'Cache-Control': 'no-store',
          ...cors(origin),
        },
      });
    }

    return json(405, { error: 'method' }, origin);
  }

  const mRc = RC_RE.exec(path);
  if (mRc) {
    const [, room, dev] = mRc;
    const key = `rc/${room}/${dev}.json`;
    const bearer = getBearer(request);
    if (!bearer) return json(401, { error: 'no-auth' }, origin);

    if (method === 'PUT') {
      if (!(await tokenOk(env, bearer, 'of', room))) {
        return json(403, { error: 'forbidden' }, origin);
      }
      const declared = declaredLength(request);
      if (declared === null) return json(411, { error: 'length-required' }, origin);
      if (declared > MB_MAX.rc) return json(413, { error: 'too-large' }, origin);
      const buf = await readCapped(request, MB_MAX.rc);
      if (buf === null) return json(413, { error: 'too-large' }, origin);
      await env.MB.put(key, buf);
      return json(200, { ok: true }, origin);
    }

    if (method === 'GET') {
      const okOf = await tokenOk(env, bearer, 'of', room);
      const okUp = okOf || (await tokenOk(env, bearer, 'up', room));
      if (!okUp) return json(403, { error: 'forbidden' }, origin);
      const obj = await env.MB.get(key);
      if (!obj) return json(404, { error: 'not-found' }, origin);
      return new Response(obj.body, {
        status: 200,
        headers: {
          'Content-Type': 'application/json',
          'Cache-Control': 'no-store',
          ...cors(origin),
        },
      });
    }

    return json(405, { error: 'method' }, origin);
  }

  return json(404, { error: 'not-found' }, origin);
}

const SNAP_KEY = 'snap';
const SALT_PREFIX = 'salt:';

function hex(buf) {
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, '0')).join('');
}

// Keeps no timers (a Durable Object with a timer cannot hibernate). What must outlive a hibernation is the day's
// message count and the blocked rooms (Hub.snapshot, a few hundred bytes, written every 256 messages, on a new day
// and when a room is blocked) and the day's random key (for the per-network code; one key per UTC day, older ones deleted).
export class HubDO {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.env = env;
    this.hub = new Hub({ roomPerHour: +env.ROOM_PER_HOUR || 0, dayBudget: +env.DAY_BUDGET || 0 });
    this.ids = new WeakMap();
    this.sockets = new Map();
    this.salt = null;
    this.ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair('p', 'q'));
    this._loadSnapshot();
  }

  // SQLite-backed objects have the synchronous kv API; otherwise the asynchronous one inside blockConcurrencyWhile.
  _kv() {
    const st = this.ctx.storage;
    return st && st.kv && typeof st.kv.get === 'function' ? st.kv : null;
  }

  _loadSnapshot() {
    try {
      const kv = this._kv();
      if (kv) {
        this.hub.restore(kv.get(SNAP_KEY), Date.now());
      } else if (this.ctx.storage && typeof this.ctx.blockConcurrencyWhile === 'function') {
        this.ctx.blockConcurrencyWhile(async () => {
          try {
            this.hub.restore(await this.ctx.storage.get(SNAP_KEY), Date.now());
          } catch {}
        });
      }
    } catch {}
  }

  _flush() {
    if (!this.hub.dirty) return;
    this.hub.dirty = false;
    try {
      const kv = this._kv();
      if (kv) kv.put(SNAP_KEY, this.hub.snapshot());
      else if (this.ctx.storage) this.ctx.storage.put(SNAP_KEY, this.hub.snapshot()).catch(() => {});
    } catch {}
  }

  async _daySalt(day) {
    if (this.salt && this.salt.day === day) return this.salt.v;
    const kv = this._kv();
    const key = SALT_PREFIX + day;
    let v = kv ? kv.get(key) : await this.ctx.storage.get(key);
    if (typeof v !== 'string' || v.length < 32) {
      v = hex(crypto.getRandomValues(new Uint8Array(16)));
      if (kv) {
        kv.put(key, v);
        for (const [k] of kv.list({ prefix: SALT_PREFIX })) {
          if (k !== key) kv.delete(k);
        }
      } else {
        await this.ctx.storage.put(key, v);
        const old = await this.ctx.storage.list({ prefix: SALT_PREFIX });
        for (const k of old.keys()) {
          if (k !== key) await this.ctx.storage.delete(k);
        }
      }
    }
    this.salt = { day, v };
    return v;
  }

  // The address never gets here: only its network name, which becomes a short keyed code that changes every day.
  async _ipKey(net, now) {
    const day = String(Math.floor(now / 86400000));
    const salt = await this._daySalt(day);
    return hex(await crypto.subtle.digest('SHA-256', ENC.encode(salt + '|' + net))).slice(0, 16);
  }

  _ensureRoom(topic, now) {
    const list = this.ctx.getWebSockets(topic);
    for (const ws of list) {
      if (this.ids.has(ws)) continue;
      const att = ws.deserializeAttachment();
      if (!att || !att.id) continue;
      this.ids.set(ws, att.id);
      this.sockets.set(att.id, ws);
      this.hub.join(att.id, topic, now, typeof att.ip === 'string' ? att.ip : '', true);
    }
  }

  _drop(ws) {
    let id = this.ids.get(ws);
    if (!id) {
      const att = ws.deserializeAttachment();
      if (att && att.id) id = att.id;
    }
    if (id) {
      this.hub.leave(id);
      this.sockets.delete(id);
      this.ids.delete(ws);
    }
  }

  async fetch(request) {
    const m = PATH_RE.exec(new URL(request.url).pathname);
    if (!m) return new Response('Not found', { status: 404 });
    const topic = m[1];
    const now = Date.now();
    const net = request.headers.get('X-Biruni-Ip') || '';
    let ipKey = '';
    if (net) {
      try { ipKey = await this._ipKey(net, now); } catch {}
    }
    this._ensureRoom(topic, now);

    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    const id = crypto.randomUUID();
    this.ctx.acceptWebSocket(server, [topic]);
    server.serializeAttachment({ id, topic, ip: ipKey });

    const res = this.hub.join(id, topic, now, ipKey);
    this._flush();
    if (res.close) {
      try { server.close(res.close, ''); } catch {}
      return new Response(null, { status: 101, webSocket: client });
    }
    this.ids.set(server, id);
    this.sockets.set(id, server);
    for (const msg of res.replay) {
      try { server.send(msg); } catch {}
    }
    return new Response(null, { status: 101, webSocket: client });
  }

  async webSocketMessage(ws, message) {
    const now = Date.now();
    if (!this.ids.has(ws)) {
      const att = ws.deserializeAttachment();
      if (att && att.topic) this._ensureRoom(att.topic, now);
    }
    const id = this.ids.get(ws);
    if (!id) {
      try { ws.close(1008, ''); } catch {}
      return;
    }
    const res = this.hub.message(id, message, now);
    this._flush();
    if (res.close) {
      this._drop(ws);
      try { ws.close(res.close, ''); } catch {}
      return;
    }
    for (const tid of res.to) {
      const target = this.sockets.get(tid);
      if (target) {
        try { target.send(message); } catch {}
      }
    }
  }

  async webSocketClose(ws) {
    this._drop(ws);
  }

  async webSocketError(ws) {
    this._drop(ws);
    try { ws.close(1011, ''); } catch {}
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/v' || url.pathname === '/t' || url.pathname.startsWith('/mb/')) {
      return mailbox(request, env, url);
    }
    if (!PATH_RE.test(url.pathname)) {
      return new Response('Not found', { status: 404 });
    }
    if ((request.headers.get('Upgrade') || '').toLowerCase() !== 'websocket') {
      return new Response('Upgrade Required', { status: 426 });
    }
    if (!originAllowed(request.headers.get('Origin') || '')) {
      return new Response('Forbidden', { status: 403 });
    }
    // The hub gets the caller's network (IPv6 cut to its /64), never the address itself. A header from the caller is
    // always thrown away. The hub turns it into a keyed daily code and stores nothing readable.
    const headers = new Headers(request.headers);
    headers.delete('X-Biruni-Ip');
    const net = Hub.maskIp(request.headers.get('CF-Connecting-IP') || '');
    if (net) headers.set('X-Biruni-Ip', net);
    const stub = env.HUB.get(env.HUB.idFromName('hub'));
    return stub.fetch(new Request(request, { headers }));
  },
};
