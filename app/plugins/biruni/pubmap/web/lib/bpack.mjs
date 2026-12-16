// What a published Biruni file needs in a browser, shared by the map viewer (app.js) and the dashboard viewer (d/boot.js):
// opening the sealed file (AES-GCM, an optional password, a signature that is ALWAYS checked against the key in the link),
// the encrypted copy kept on the device, and the publisher's Google Drive (one question, one download, limits, back-off).
// Nothing here touches the page. Everything in a file is untrusted. No server of ours is ever asked for anything.

export class Bad extends Error { constructor(code) { super(code); this.code = code; } }
const td = new TextDecoder(), te = new TextEncoder();
export const MIN = 6e4;

// ---- bytes ----------------------------------------------------------------------------------------------------------
export const b64 = s => Uint8Array.from(atob(String(s).replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
export const hex = b => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');
export const unhex = s => Uint8Array.from((String(s).match(/../g) || []).map(x => parseInt(x, 16)));
export const sha = async b => new Uint8Array(await crypto.subtle.digest('SHA-256', b));
export const utf8 = s => te.encode(s);
export async function gunzip(buf, max) {      // a small file can unpack to gigabytes: stop at max
  const rd = new Response(buf).body.pipeThrough(new DecompressionStream('gzip')).getReader(), out = [];
  for (let n = 0; ;) {
    const {done, value} = await rd.read(); if (done) break;
    if ((n += value.length) > max) { rd.cancel(); throw new Bad('damaged'); }
    out.push(value);
  }
  return new Blob(out).arrayBuffer();
}
export function makeStore() {
  const mem = {};
  return {get(k) { try { return localStorage.getItem(k) ?? mem[k] ?? null; } catch { return mem[k] ?? null; } },
    set(k, v) { mem[k] = v; try { localStorage.setItem(k, v); } catch { /* private window: kept for this visit */ } }};
}

// ---- Ed25519 (RFC 8032): the browser's own when it has it, else this one; small order keys are always refused --------------
const P = 2n ** 255n - 19n, Q = 2n ** 252n + 27742317777372353535851937790883648493n;
const mod = (a, m = P) => { const r = a % m; return r >= 0n ? r : r + m; };
const pw = (b, e, m = P) => { let r = 1n; b = mod(b, m); for (; e > 0n; e >>= 1n) { if (e & 1n) r = r * b % m; b = b * b % m; } return r; };
const inv = a => pw(a, P - 2n);
const D = mod(-121665n * inv(121666n)), SQRT_M1 = pw(2n, (P - 1n) / 4n);
const le = u8 => { let n = 0n; for (let i = u8.length - 1; i >= 0; i--) n = (n << 8n) | BigInt(u8[i]); return n; };
function decode(u8) {                          // -> [x, y] or null: not a point of the curve
  if (u8.length !== 32) return null;
  let y = le(u8); const s = Number(y >> 255n); y &= (1n << 255n) - 1n;
  if (y >= P) return null;
  const u = mod(y * y - 1n), v = mod(D * y * y + 1n);
  let x = mod(u * pw(v, 3n) * pw(u * pw(v, 7n), (P - 5n) / 8n));
  if (mod(v * x * x - u)) { x = mod(x * SQRT_M1); if (mod(v * x * x - u)) return null; }
  if (x === 0n && s) return null;
  return [Number(x & 1n) !== s ? mod(-x) : x, y];
}
const ext = ([x, y]) => [x, y, 1n, mod(x * y)];
function add(a, b) {
  const A = mod((a[1] - a[0]) * (b[1] - b[0])), B = mod((a[1] + a[0]) * (b[1] + b[0])), C = mod(a[3] * 2n * D * b[3]), E2 = mod(a[2] * 2n * b[2]);
  const E = B - A, F = E2 - C, G = E2 + C, H = B + A;
  return [mod(E * F), mod(G * H), mod(F * G), mod(E * H)];
}
function mul(k, p) {
  let r = [0n, 1n, 1n, 0n];
  for (; k > 0n; k >>= 1n) { if (k & 1n) r = add(r, p); p = add(p, p); }
  return r;
}
function encode(p) {
  const zi = inv(p[2]), x = mod(p[0] * zi), y = mod(p[1] * zi), out = new Uint8Array(32);
  let v = y | ((x & 1n) << 255n);
  for (let i = 0; i < 32; i++, v >>= 8n) out[i] = Number(v & 255n);
  return out;
}
const BASE = ext(decode(Uint8Array.from([0x58, ...new Array(30).fill(0x66), 0x66])));   // y = 4/5, x even
export function smallOrder(pub) {              // true: not a point, or of an order that divides 8: it signs for anybody
  const a = decode(pub); if (!a) return true;
  const r = mul(8n, ext(a)); return r[0] === 0n && mod(r[1] - r[2]) === 0n;
}
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
async function verifyJS(pub, sig, msg) {
  const A = decode(pub), R = decode(sig.subarray(0, 32)), S = le(sig.subarray(32));
  if (!A || !R || S >= Q) return false;
  const h = mod(le(new Uint8Array(await crypto.subtle.digest('SHA-512', cat(sig.subarray(0, 32), pub, msg)))), Q);
  return same(encode(mul(S, BASE)), encode(add(ext(R), mul(h, ext(A)))));
}
export async function verifyEd25519(pub, sig, msg, onlyJS = false) {
  if (pub.length !== 32 || sig.length !== 64 || smallOrder(pub)) return false;
  if (!onlyJS) {
    try {
      const k = await crypto.subtle.importKey('raw', pub, {name: 'Ed25519'}, false, ['verify']);
      return !!(await crypto.subtle.verify({name: 'Ed25519'}, k, sig, msg));
    } catch { /* this browser has no Ed25519: the same check, written out */ }
  }
  return verifyJS(pub, sig, msg);
}
function cat(...a) { const o = new Uint8Array(a.reduce((n, x) => n + x.length, 0)); let i = 0; for (const x of a) { o.set(x, i); i += x.length; } return o; }

// ---- the file ---------------------------------------------------------------------------------------------------------
// spec: {magic, tag, max (bytes), password?, onlyJS?}. -> {h (the open header), index, body, part(name), n}
export function header(u8, magic, max = 4096) {
  const m = te.encode(magic);
  if (u8.length < 80 || !same(u8.subarray(0, m.length), m)) throw new Bad('damaged');
  const n = new DataView(u8.buffer, u8.byteOffset).getUint32(m.length); if (n > max) throw new Bad('damaged');
  try {
    const h = JSON.parse(td.decode(u8.subarray(m.length + 4, m.length + 4 + n)));
    if (h.v !== 1) throw new Bad('newer');
    return {h, head: u8.subarray(0, m.length + 4 + n), rest: u8.subarray(m.length + 4 + n)};
  } catch (e) { throw e instanceof Bad ? e : new Bad('damaged'); }
}
export function peek(u8, magic) {             // what a host can read of a file: for the copy kept on the device
  try { return header(u8, magic).h; } catch { return null; }
}
async function fileKey(h, link, password) {
  if (!h.pw) return link.key;
  const w = h.pw;
  if (!password) throw new Bad('password');
  if (!(w.i >= 6e5 && w.i <= 2e6)) throw new Bad('damaged');
  let dek;
  try {
    const k = await crypto.subtle.importKey('raw', te.encode(password.normalize('NFC')), 'PBKDF2', false, ['deriveBits']);
    const bits = await crypto.subtle.deriveBits({name: 'PBKDF2', hash: 'SHA-256', salt: b64(w.s), iterations: w.i}, k, 256);
    const kek = await crypto.subtle.importKey('raw', bits, 'AES-GCM', false, ['decrypt']);
    dek = new Uint8Array(await crypto.subtle.decrypt({name: 'AES-GCM', iv: b64(w.n), additionalData: te.encode('biruni-bdash-pw')}, kek, b64(w.w)));
  } catch { throw new Bad('wrongpw'); }
  const hk = await crypto.subtle.importKey('raw', link.key, {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', hk, dek));
}
export async function unpack(u8, link, spec) {
  if (u8.length > spec.max) throw new Bad('big');
  const {h, head, rest} = header(u8, spec.magic), now = Date.now() / 1000;
  if (h.exp !== undefined && !(typeof h.exp === 'number' && h.exp > now)) throw new Bad('expired');
  const raw = await fileKey(h, link, spec.password); let plain;
  try {
    const key = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['decrypt']);
    plain = new Uint8Array(await crypto.subtle.decrypt({name: 'AES-GCM', iv: b64(h.n), additionalData: head}, key, rest));
  } catch { throw new Bad('nomatch'); }
  let index, n;
  const body = plain.subarray(64);
  try { n = new DataView(body.buffer, body.byteOffset).getUint32(0); index = JSON.parse(td.decode(body.subarray(4, 4 + n))); } catch { throw new Bad('damaged'); }
  if (index.id !== h.id || index.rev !== h.rev || index.exp !== h.exp || !/^[0-9a-f]{64}$/.test(index.pub) || !index.pub.startsWith(link.pub)) throw new Bad('nomatch');
  const tag = te.encode(spec.tag), dig = await sha(body);
  // always checked, against the key in the link: a browser without Ed25519 uses the written-out check, never none
  if (!await verifyEd25519(unhex(index.pub), plain.subarray(0, 64), cat(tag, head, dig), spec.onlyJS)) throw new Bad('damaged');
  const part = name => {
    const [o, l] = (index.files || {})[name] || []; const a = 4 + n + o;
    if (!(o >= 0 && l > 0 && a + l <= body.length)) throw new Bad('damaged');
    return body.slice(a, a + l);
  };
  const has = name => { const [o, l] = (index.files || {})[name] || []; return o >= 0 && l > 0; };
  return {h, index, part, has, signed: true};
}
export const needsPassword = (u8, magic) => { const h = peek(u8, magic); return !!(h && h.pw); };

// ---- the copy kept on this device (as it came: encrypted; the key is only in the link) ---------------------------------
export function cacheDb(name, keep = {maps: 20, bytes: 200e6, days: 30}) {
  const db = {
    open() {
      return db.p || (db.p = new Promise((ok, no) => {
        const r = indexedDB.open(name, 1);
        r.onupgradeneeded = () => r.result.createObjectStore('maps', {keyPath: 'slot'});
        r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
      }));
    },
    async run(mode, f) {
      const s = (await db.open()).transaction('maps', mode).objectStore('maps'), r = f(s);
      return new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
    },
    async get(slot) { try { return await db.run('readonly', s => s.get(slot)); } catch { return null; } },
    async drop(slot) { try { await db.run('readwrite', s => s.delete(slot)); } catch { /* nothing kept */ } },
    async put(rec) {
      try { await db.run('readwrite', s => s.put(rec)); await db.tidy(rec.slot); return true; } catch { return false; }
    },
    async tidy(kept) {
      const all = (await db.run('readonly', s => s.getAll())).sort((a, b) => b.used - a.used); let n = 0, bytes = 0;
      for (const r of all) {
        n++; bytes += r.data.byteLength + (r.next ? r.next.byteLength : 0);
        if (r.slot !== kept && (n > keep.maps || bytes > keep.bytes || Date.now() - r.used > keep.days * 864e5)) await db.drop(r.slot);
      }
    }};
  return db;
}

// ---- the link ---------------------------------------------------------------------------------------------------------
export function readLink(hash) {
  const q = new URLSearchParams(String(hash).replace(/^#/, '')), k = q.get('k') || '', p = (q.get('p') || '').toLowerCase();
  if (!/^[\w-]{43}$/.test(k) || !/^[0-9a-f]{32}$/.test(p)) return null;
  return {key: b64(k), pub: p, file: /^[\w-]{10,120}$/.test(q.get('f') || '') ? q.get('f') : ''};
}

// ---- the publisher's Google Drive ---------------------------------------------------------------------------------------
// One small question (which version is there?), then one whole download, never in pieces or side by side. Google can
// refuse a busy network for a while: then nothing is retried, the reader is told and can download the file by hand.
const API = 'https://www.googleapis.com';
export const LIM = {fails: 3, hour: 20, day: 60, fresh: 10 * MIN, every: 30 * MIN, hand: MIN / 2, block: 40 * MIN, blockMax: 240 * MIN};
const RATE = /^(rateLimitExceeded|userRateLimitExceeded|backendError|internalError)$/;
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
export function createDrive(store, maxFile, configUrl = 'config.json') {
  const jget = (k, d) => { try { return JSON.parse(store.get(k)) || d; } catch { return d; } };
  const Dr = {conf: null, byHand: 0,
    async config() {
      try { const r = await fetch(configUrl, {cache: 'no-cache'}); Dr.conf = r.ok ? await r.json() : {}; } catch { throw new Bad(navigator.onLine === false ? 'offline' : 'off'); }
      if (!Dr.conf.key || Dr.conf.driveEnabled === false) throw new Bad('off');
    },
    async ask(L, query, refused) {             // refused: what it means when the browser is not even let to read the answer
      const conf = Dr.conf;
      for (let n = 0; ; n++) {
        let r, why = '', json = false;
        try { r = await fetch(`${conf.api || API}/drive/v3/files/${L.file}?${query}&key=${encodeURIComponent(conf.key)}`, {credentials: 'omit', cache: 'no-store', redirect: 'error'}); } catch {
          throw new Bad(navigator.onLine === false ? 'offline' : refused);
        }
        if (r.ok) return r;
        try { const e = JSON.parse(await r.text()).error; json = true; why = String(((e.errors || [])[0] || {}).reason || e.status || ''); } catch { /* a web page, not an answer of the service */ }
        if (!json) throw new Bad(r.status >= 500 ? 'busy' : 'netblock');
        if (r.status === 404) throw new Bad('gone');
        if (r.status !== 429 && r.status < 500 && !RATE.test(why)) throw new Bad(/quota/i.test(why) ? 'busy' : 'off');
        if (n >= 2) throw new Bad('busy');
        await sleep([2000, 8000][n] * (conf.wait ?? 1) + Math.random() * 1000 * (conf.wait ?? 1));
      }
    },
    count(slot) {                              // the limits of this browser: -> a function that records how it ended
      const now = Date.now(), all = jget('biruni-dl', []).filter(x => Array.isArray(x) && x[0] > now - 1440 * MIN && x[0] <= now), me = slot.slice(0, 12);
      if (all.length >= LIM.day || all.filter(x => x[0] > now - 60 * MIN).length >= LIM.hour || all.filter(x => x[1] === me && !x[2]).length >= LIM.fails) throw new Bad('limit');
      const row = [now, me, 0]; all.push(row); store.set('biruni-dl', JSON.stringify(all));
      return () => { const a = jget('biruni-dl', []), r = a.find(x => x[0] === row[0] && x[1] === me); if (r) r[2] = 1; store.set('biruni-dl', JSON.stringify(a)); };
    },
    blocked: () => jget('biruni-block', {until: 0, n: 0}),
    refusedHere() { const n = Math.min(Dr.blocked().n + 1, 4); store.set('biruni-block', JSON.stringify({n, until: Date.now() + Math.min(LIM.block * 2 ** (n - 1), LIM.blockMax)})); },
    unblock: () => store.set('biruni-block', JSON.stringify({until: 0, n: 0})),
    async download(L, size, force, tell) {
      if (!force && Dr.blocked().until > Date.now()) throw new Bad('netblock');
      const ok = Dr.count(L.slot); let r;
      try { r = await Dr.ask(L, 'alt=media', 'netblock'); } catch (e) { if (e.code === 'netblock') Dr.refusedHere(); throw e; }
      const rd = r.body.getReader(), out = []; let n = 0;
      try {
        for (;;) {
          const {done, value} = await rd.read(); if (done) break;
          if ((n += value.length) > maxFile) { rd.cancel(); throw new Bad('big'); }
          out.push(value); tell(n, size, L);
        }
      } catch (e) { throw e instanceof Bad ? e : new Bad('offline'); }
      ok(); Dr.unblock(); return new Uint8Array(await new Blob(out).arrayBuffer());
    },
    byDrive: L => { const u = (L.meta || {}).webContentLink; return /^https:\/\/drive\.(google|usercontent\.google)\.com\//.test(u || '') ? u : 'https://drive.google.com/uc?export=download&id=' + L.file; },
    async reported(L) { return (Dr.conf.blocked || []).includes(hex(await sha(te.encode(L.file)))); }};
  return Dr;
}

// The synchronisation with Drive for one link. env: {drive, db, maxFile, link(), cur() (is something shown?), progress(n, of),
// take(u8, 'drive', head), saved(rec), read(u8, L) (-> {index: {rev}}: the file opened, only its number is used)}.
// -> 'first' | 'same' | 'newer'
export async function pull(env, L, force) {
  const Dr = env.drive, db = env.db;
  await Dr.config();
  if (await Dr.reported(L)) throw new Bad('gone');
  const m = await (await Dr.ask(L, 'fields=headRevisionId,size,trashed,webContentLink', 'offline')).json();
  if (m.trashed) throw new Bad('gone');
  if (+m.size > env.maxFile) throw new Bad('big');
  L.meta = m;
  const one = navigator.locks ? f => navigator.locks.request('biruni-drive', f) : f => f();
  return one(async () => {                     // one download at a time, whatever the number of open tabs
    if (env.link() !== L) return 'same';
    const rec = await db.get(L.slot);
    if (rec && m.headRevisionId && m.headRevisionId === (rec.nextHead || rec.head)) { rec.checked = Date.now(); await db.put(rec); if (!env.cur()) await env.saved(rec); return rec.next ? 'newer' : 'same'; }
    const u8 = await Dr.download(L, +m.size || 0, force, env.progress);
    if (env.link() !== L) return 'same';
    if (!env.cur()) { await env.take(u8, 'drive', m.headRevisionId); return 'first'; }
    const fresh = await env.read(u8, L), now = Date.now(), base = rec || {slot: L.slot, rev: 0, data: u8.slice().buffer, saved: now, used: now};
    base.checked = now;
    if (fresh.index.rev <= Math.max(base.nextRev || 0, rec ? rec.rev : env.cur().index.rev)) {      // the same version, or the host brought back an old one
      base[base.next ? 'nextHead' : 'head'] = m.headRevisionId; await db.put(base); return base.next ? 'newer' : 'same';
    }
    Object.assign(base, {next: u8.slice().buffer, nextRev: fresh.index.rev, nextHead: m.headRevisionId, nextAt: now}); await db.put(base); return 'newer';
  });
}
