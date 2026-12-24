// The viewer of a published Biruni dashboard (pubmap/web/d/). The page's drawing code (page.js, made from dashboard/page.py) draws;
// this script opens the sealed file and plays the part of the computer behind a live dashboard: it answers the page's filters from
// the file's own numbers (engine.js). Everything in a file is untrusted: texts go in as text, sizes are checked, and the
// signature is always checked against the key in the link (lib/bpack.mjs). No server of ours is asked for anything.
import {Bad, hex, sha, gunzip, makeStore, unpack as openFile, cacheDb, readLink, createDrive, pull as syncPull, LIM, MIN} from '../lib/bpack.mjs?v=33f5cacaae';
import {makeEngine} from './engine.js?v=7dd8864992';

const $ = id => document.getElementById(id), td = new TextDecoder(), API = window.BiruniDash;
const MAX_FILE = 25e6, MAX_JSON = 40e6;
const SPEC = {magic: 'BDASH1\n', tag: 'biruni-bdash-1\n', max: MAX_FILE};
const ALL = await (await fetch('texts.json')).json();
const store = makeStore(), db = cacheDb('biruni-dash', {maps: 20, bytes: 200e6, days: 30}), drive = createDrive(store, MAX_FILE, '../config.json');
const T = () => ALL[API.lang()] || ALL[API.lang().split('_')[0]] || ALL.en;
const fmt = (s, o) => s.replace(/\{(\w+)\}/g, (m, k) => o && o[k] !== undefined ? o[k] : m);

let link = null, cur = null, engine = null, filters = {}, pw = '', checked = 0, looking = null, byHand = 0, screen = null, held = null, wasExpired = null;

// ---- what stands in front of the dashboard ---------------------------------------------------------------------------
function gate(head, text, values, o = {}) {
  screen = [head, text, values, o];
  const t = T(), set = (id, show) => { $(id).hidden = !show; };
  $('gHead').textContent = t[head] || ''; $('gText').textContent = text ? fmt(t[text] || '', values) : '';
  set('gSpin', o.busy); set('gOpen', o.open); set('gAgain', o.again); set('gDl', o.dl); set('gForm', o.pass);
  $('gOpen').classList.toggle('two', !!(o.again || o.dl || o.pass)); $('gAgain').textContent = t.again; $('gDl').textContent = t.dl; $('gOpen').textContent = t.open;
  $('gLabel').textContent = t.pw_label; $('gUnlock').textContent = t.unlock;
  if (o.dl) $('gDl').href = o.dl;
  set('gBar', o.pct !== undefined); if (o.pct !== undefined) $('gBar').value = o.pct;
  $('gate').hidden = false; $('gNote').hidden = true;
  if (o.pass) setTimeout(() => $('gPass').focus(), 0);
}
new MutationObserver(() => { if (!$('gate').hidden && screen) gate(...screen); else note(); }).observe(document.documentElement, {attributes: true, attributeFilter: ['lang']});
function note() {
  const n = $('gNote'), t = T(); n.hidden = !(cur && cur.newer);
  if (cur && cur.newer) { $('gNoteText').textContent = t.newver; $('gNoteBtn').textContent = t.show; }
}
$('gNoteBtn').onclick = async () => { const rec = await db.get(link.slot); if (rec && rec.next) try { await saved(rec); } catch (e) { fail(e); } };

// ---- the file --------------------------------------------------------------------------------------------------------
async function read(u8, L) {
  const f = await openFile(u8, L, {...SPEC, password: pw});
  const json = async name => { try { return JSON.parse(td.decode(await gunzip(f.part(name), MAX_JSON))); } catch { throw new Bad('damaged'); } };
  const dash = await json('dash.json.gz'), xf = await json('xf.json.gz');
  const ok = dash && dash.v === 1 && xf && xf.v === 1 && dash.def && Array.isArray(dash.def.widgets) && dash.def.widgets.length <= 200 && typeof dash.plan === 'object' && (xf.mode === 'rows' || xf.mode === 'totals');
  if (!ok) throw new Bad('damaged');
  return {index: f.index, dash, xf};
}
async function prevOf(data, L) {                // the numbers of the version before: for the change arrows
  try {
    const o = await read(new Uint8Array(data), L), e = makeEngine(o.dash, o.xf, {}), v = e.compute({}), out = {};
    for (const id of Object.keys(v)) if (o.dash.plan[id] && o.dash.plan[id].type === 'kpi' && v[id].value !== undefined) out[id] = v[id].value;
    return out;
  } catch { return null; }
}
async function take(u8, from, head) {          // a whole file: opened by hand, or the first one from Drive
  const L = link;
  held = {u8, from, head, L};                    // kept while it waits for a password, so it is not downloaded twice
  const m = await read(u8, L); held = null;
  const old = await db.get(L.slot), now = Date.now();
  if (link !== L) return;
  m.older = !!(old && old.rev > m.index.rev);
  if (!m.older) {
    if (old && old.rev < m.index.rev) m.prev = await prevOf(old.data, L);
    await db.put({slot: L.slot, rev: m.index.rev, head: head || '', data: u8.slice().buffer, saved: now, used: now, checked: head ? now : 0});
  }
  m.from = from; m.saved = now; m.fresh = from === 'drive'; show(m);
}
async function saved(rec) {                    // the copy on this device; a newer one that waited takes its place now
  const L = link;
  let m;
  if (rec.next) {
    m = await read(new Uint8Array(rec.next), L); m.prev = await prevOf(rec.data, L);
    Object.assign(rec, {data: rec.next, rev: rec.nextRev, head: rec.nextHead, saved: rec.nextAt}); delete rec.next; delete rec.nextRev; delete rec.nextHead; delete rec.nextAt;
    m.fresh = true;
  } else m = await read(new Uint8Array(rec.data), L);
  if (link !== L) return;
  m.from = 'saved'; m.saved = rec.saved; rec.used = Date.now(); await db.put(rec); checked = rec.checked || 0; show(m);
}
function fail(e) {
  const c = e instanceof Bad ? e.code : 'damaged'; if (!(e instanceof Bad)) console.error(e);
  if (c === 'password' || c === 'wrongpw') { cur = null; return gate('pw_h', c === 'wrongpw' ? 'wrongpw' : 'pw_t', null, {pass: true}); }
  if (c === 'expired') { cur = null; if (link && link.slot) db.drop(link.slot); engine = null; return gate('expired_h', 'expired', null, {again: false}); }
  cur = null; gate('notopen', c, {n: MAX_FILE / 1e6}, {open: true});
}
async function begin() {
  closeAll(); wasExpired = null; cur = null; checked = 0; link = readLink(location.hash);
  if (!window.crypto || !crypto.subtle || !window.indexedDB || typeof DecompressionStream === 'undefined') return gate('notopen', 'oldbrowser');
  if (!link) return gate('welcome', 'nolink');
  const L = link; L.slot = hex(await sha(L.key));
  gate('opening', null, null, {busy: true});
  const rec = await db.get(L.slot); if (link !== L) return;
  if (rec) {
    try { await saved(rec); if (Date.now() - checked > LIM.fresh) look(); return; } catch (e) {
      if (e instanceof Bad && e.code === 'expired' && L.file) {      // the publisher may have renewed it: look before saying so
        await db.drop(L.slot); wasExpired = L; return look();
      }
      if (e instanceof Bad && ['password', 'wrongpw', 'expired'].includes(e.code)) return fail(e);
      await db.drop(L.slot);
    }
  }
  if (L.file) return look();
  gate('welcome', 'needfile', null, {open: true});
}
$('gForm').onsubmit = e => {
  e.preventDefault(); pw = $('gPass').value; $('gPass').value = ''; if (!pw) return;
  const h = held; if (h && h.L === link) { gate('opening', null, null, {busy: true}); take(h.u8, h.from, h.head).catch(fail); } else begin();
};

// ---- the publisher's Google Drive (lib/bpack.mjs: one question, one whole download, limits, back-off) -----------------------
const pull = (L, force) => syncPull({drive, db, maxFile: MAX_FILE, link: () => link, cur: () => cur, take, saved, read,
  progress: (n, of, L) => { if (!cur && link === L) gate('opening', 'getting', {n: (n / 1e6).toFixed(1), m: (Math.max(of, n) / 1e6).toFixed(1)}, {pct: of ? 100 * n / of : 0}); }}, L, force);
function look(force) {
  if (looking || !link || !link.file) return looking;
  const L = link;
  looking = pull(L, force).then(r => {
    if (link !== L || !cur) return;
    checked = Date.now(); cur.fresh = true; cur.newer = r === 'newer'; note();
  }, async e => {
    if (link !== L) return;
    const c = e instanceof Bad ? e.code : (console.error(e), 'damaged');
    if (c === 'gone') {                        // the publisher stopped sharing it: nothing stays on this device
      await db.drop(L.slot); cur = null; engine = null; document.title = 'Biruni GIS';
      return gate('gone_h', 'gone', null, {again: true});
    }
    if (c === 'expired' || wasExpired === L) return fail(new Bad('expired'));
    if (cur && (c === 'password' || c === 'wrongpw')) {      // the publisher changed the password: the copy here is the old one
      await db.drop(L.slot); cur = null; engine = null; pw = '';
      return gate('pw_h', 'pw_new', null, {pass: true});
    }
    if (cur) { checked = Date.now(); return; }
    if (c === 'off') return gate('welcome', 'needfile', null, {open: true});
    if (c === 'password' || c === 'wrongpw') return fail(e);
    const net = ['netblock', 'limit', 'busy'].includes(c);
    gate('notopen', c, {n: MAX_FILE / 1e6}, {again: c !== 'limit', dl: net ? drive.byDrive(L) : '', open: net});
  }).finally(() => { looking = null; });
  return looking;
}
$('gAgain').onclick = () => {
  if (looking) return;
  gate('opening', null, null, {busy: true});
  const left = Math.max(0, byHand + 3000 - Date.now()); byHand = Date.now() + left;        // a quick double tap is one try
  setTimeout(() => look(true), left);
};
const stale = ms => cur && link && link.file && !cur.newer && document.visibilityState === 'visible' && Date.now() - checked > ms;
setInterval(() => { if (stale(LIM.every)) look(); if (cur && cur.index.exp && cur.index.exp * 1000 < Date.now()) fail(new Bad('expired')); }, MIN);
document.addEventListener('visibilitychange', () => stale(LIM.fresh) && look());
addEventListener('online', drive.unblock);
if (navigator.connection && navigator.connection.addEventListener) navigator.connection.addEventListener('change', drive.unblock);
$('gOpen').onclick = () => $('gFile').click();
$('gFile').onchange = async () => {
  const f = $('gFile').files[0]; $('gFile').value = ''; if (!f) return;
  if (f.size > MAX_FILE) return fail(new Bad('big'));
  gate('opening', null, null, {busy: true});
  const m = link && link.meta;                 // downloaded by hand from Drive: remember which version it is
  try { await take(new Uint8Array(await f.arrayBuffer()), 'file', m && +m.size === f.size ? m.headRevisionId : ''); } catch (e) { fail(e); }
};

// ---- the dashboard: the page draws, this answers ----------------------------------------------------------------------------
function closeAll() { API.close(); $('gNote').hidden = true; }
function push(everything) {
  const w = {...(everything ? cur.dash.init : {}), ...engine.compute(filters, cur.prev)};
  API.feed({t: 'data', rev: cur.index.rev, ts: Date.parse(cur.index.made || '') / 1000 || 0, widgets: w});
}
function theme() {                             // the reader's own choice first; else the screen's, unless the publisher chose a special look
  let own = null; try { own = localStorage.getItem('biruni-dash-theme'); } catch { /* none */ }
  if (own) return;
  const t = cur.dash.def.theme;
  if (!t || t === 'biruni-light' || t === 'biruni-dark') API.setTheme(matchMedia('(prefers-color-scheme: dark)').matches ? 'biruni-dark' : 'biruni-light');
}
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => cur && theme());
function show(m) {
  cur = m; $('gate').hidden = true; filters = {};
  engine = makeEngine(m.dash, m.xf, {other: T().other});
  const I = m.index;
  API.feed({t: 'dash', def: m.dash.def, card: null, pc: I.by || '', pub: I.pub});
  theme(); push(true); note();
  document.title = (I.title || 'Biruni GIS') + ' - Biruni GIS';
  window.ready = true;
}
API.onSend = m => {
  if (!cur || !m || typeof m !== 'object') return;
  if (m.t === 'filter') {
    for (const [k, v] of Object.entries(m.values || {})) { if (Array.isArray(v) && v.length) filters[k] = v.slice(0, 200).map(String); else delete filters[k]; }
    push(false);
  } else if (m.t === 'explain') API.feed(engine.explain(m, filters));
  else if (m.t === 'seal') API.feed({t: 'seal', code: m.code, statement: null});
  else if (m.t === 'basemap') API.feed({t: 'basemap', widget: m.widget, bbox: null, img: null});
};
addEventListener('hashchange', () => { pw = ''; begin(); });
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => { /* a private window: online only */ });
window.ready = false;
begin();
