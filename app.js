// The viewer of a published Biruni map (SPEC.md). Everything in the file is untrusted: texts go in as text, styles
// are copied property by property, and the page's policy (_headers) lets it talk to the named hosts only.
import * as maplibregl from './lib/maplibre-gl.mjs?v=fbbdf8ddd9';
import {Bad, hex, sha, gunzip, makeStore, unpack as openFile, cacheDb, readLink as parseLink, createDrive, pull as syncPull, LIM, MIN} from './lib/bpack.mjs?v=33f5cacaae';

const $ = id => document.getElementById(id), td = new TextDecoder();
const MAX_FILE = 25e6, MAX_TABLE = 150e6, MAX_TILE = 40e6, KEEP_MAPS = 20, KEEP_BYTES = 200e6, KEEP_DAYS = 30;
const OSM = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const ICON = {
  home: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5', loc: 'M12 2v4M12 18v4M2 12h4M18 12h4M12 7a5 5 0 1 0 0 10a5 5 0 1 0 0-10',
  list: 'M12 3l9 5-9 5-9-5zM3 13l9 5 9-5', x: 'M6 6l12 12M18 6L6 18'};

// ---- language -----------------------------------------------------------------------------------------------------
const ALL = await (await fetch('texts.json')).json();
const store = makeStore();
const pick = l => Object.keys(ALL).find(k => k === l) || Object.keys(ALL).find(k => k === String(l || '').slice(0, 2));
let lang = pick(store.get('lang')) || (navigator.languages || []).map(pick).find(Boolean) || 'en', T = ALL[lang];
const fmt = (s, o) => s.replace(/\{(\w+)\}/g, (m, k) => o && o[k] !== undefined ? o[k] : m);
const num = n => Number(n).toLocaleString(lang === 'ar' ? 'ar-u-nu-latn' : lang === 'fa' ? 'fa' : lang);
const when = d => new Date(d).toLocaleString(lang === 'ar' ? 'ar-u-nu-latn-ca-gregory' : lang, {dateStyle: 'medium', timeStyle: 'short'});

function el(tag, props, ...kids) {
  const e = Object.assign(document.createElement(tag), props || {});
  e.append(...kids.filter(k => k !== null && k !== undefined)); return e;
}
function svg(d) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), p = document.createElementNS(s.namespaceURI, 'path');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('class', 'i'); s.setAttribute('aria-hidden', 'true'); p.setAttribute('d', d); s.append(p); return s;
}
for (const [k, t] of Object.entries(ALL)) $('lang').append(el('option', {value: k, textContent: t._name}));
$('bHome').append(svg(ICON.home)); $('bLoc').append(svg(ICON.loc)); $('bPanel').append(svg(ICON.list)); $('pClose').append(svg(ICON.x));

let screen = null;             // what the start card says: [head, text, values, options]
function card(head, text, values, o = {}) {
  screen = [head, text, values, o];
  $('sHead').textContent = T[head]; $('sText').textContent = text ? fmt(T[text], values) : '';
  $('spin').hidden = !o.busy; $('open').hidden = !o.open; $('start').hidden = false; $('view').hidden = true;
  $('open').classList.toggle('two', !!(o.again || o.dl)); $('again').hidden = !o.again; $('dl').hidden = !o.dl; if (o.dl) $('dl').href = o.dl;
  $('bar').hidden = o.pct === undefined; if (o.pct !== undefined) $('bar').value = o.pct;
}
function setLang(l) {
  lang = l; T = ALL[l]; document.documentElement.lang = l.replace('_', '-'); document.documentElement.dir = ['ar', 'fa'].includes(l) ? 'rtl' : 'ltr';
  $('lang').value = l; $('lang').setAttribute('aria-label', T.language); $('open').textContent = T.open; $('again').textContent = T.again; $('dl').textContent = T.dl;
  for (const [b, t] of [['bHome', 'whole'], ['bLoc', 'mine'], ['bPanel', 'panel'], ['pClose', 'close']]) { $(b).title = T[t]; $(b).setAttribute('aria-label', T[t]); }
  if (!$('start').hidden && screen) card(...screen);
  if (cur) { banner(); if (!$('panel').hidden) redraw(); }
}

// ---- the file (the envelope, the signature and the copy on this device: lib/bpack.mjs) -----------------------------
const SPEC = {magic: 'BMAP1\n', tag: 'biruni-bmap-1\n', max: MAX_FILE};
async function unpack(u8, link) {
  const f = await openFile(u8, link, SPEC); let table;
  try { table = JSON.parse(td.decode(await gunzip(f.part('attrs.json.gz'), MAX_TABLE))); } catch { throw new Bad('damaged'); }
  return {index: f.index, signed: f.signed, tiles: f.part('map.pmtiles'), table};
}
const db = cacheDb('biruni-maps', {maps: KEEP_MAPS, bytes: KEEP_BYTES, days: KEEP_DAYS});

// ---- opening ------------------------------------------------------------------------------------------------------
let link = null, cur = null, map = null, popupHit = null;
const readLink = () => parseLink(location.hash);
async function take(u8, from, head) {          // a whole file: opened by hand, or the first one from Drive
  const L = link, m = await unpack(u8, L), old = await db.get(L.slot), now = Date.now();
  if (link !== L) return;
  m.older = !!(old && old.rev > m.index.rev);
  if (!m.older) {
    if (old && old.rev < m.index.rev) m.changes = await against(new Uint8Array(old.data), m, L);
    await db.put({slot: L.slot, rev: m.index.rev, head: head || '', data: u8.slice().buffer, saved: now, used: now, checked: head ? now : 0});
  }
  m.from = from; m.saved = now; m.fresh = from === 'drive'; cur = m; show();
}
const against = async (data, m, L) => { try { return compare(await unpack(data, L), m); } catch { return null; } };
async function saved(rec) {                    // the copy on this device; a newer one that waited takes its place now
  const L = link;
  if (rec.next) {
    const m = await unpack(new Uint8Array(rec.next), L); m.changes = await against(new Uint8Array(rec.data), m, L);
    Object.assign(rec, {data: rec.next, rev: rec.nextRev, head: rec.nextHead, saved: rec.nextAt}); delete rec.next; delete rec.nextRev; delete rec.nextHead; delete rec.nextAt;
    m.fresh = true; cur = m;
  } else cur = await unpack(new Uint8Array(rec.data), L);
  if (link !== L) return;
  cur.from = 'saved'; cur.saved = rec.saved; rec.used = Date.now(); await db.put(rec); checked = rec.checked || 0; show();
}
const fail = e => { const c = e instanceof Bad ? e.code : 'damaged'; if (!(e instanceof Bad)) console.error(e); cur = null; card('notopen', c, {n: MAX_FILE / 1e6}, {open: true}); };
async function begin() {
  closePanel(); cur = null; checked = 0; link = readLink();
  if (!window.crypto || !crypto.subtle || !window.indexedDB || typeof DecompressionStream === 'undefined') return card('notopen', 'oldbrowser');
  if (!link) return card('welcome', 'nolink');
  const L = link; L.slot = hex(await sha(L.key));
  card('opening', null, null, {busy: true});
  const rec = await db.get(L.slot); if (link !== L) return;
  if (rec) {
    try { await saved(rec); if (Date.now() - checked > LIM.fresh) look(); return; } catch { await db.drop(L.slot); }
  }
  if (L.file) return look();
  card('welcome', 'needfile', null, {open: true});
}

// ---- the publisher's Google Drive (lib/bpack.mjs: one question, one whole download, limits, back-off) ----------------
const drive = createDrive(store, MAX_FILE), unblock = drive.unblock;
let looking = null, checked = 0, byHand = 0;
const pull = (L, force) => syncPull({drive, db, maxFile: MAX_FILE, link: () => link, cur: () => cur, take, saved, read: unpack,
  progress: (n, of, L) => { if (!cur && link === L) card('opening', 'getting', {n: (n / 1e6).toFixed(1), m: (Math.max(of, n) / 1e6).toFixed(1)}, {pct: of ? 100 * n / of : 0}); }}, L, force);
const byDrive = () => drive.byDrive(link);
function look(hand, force) {
  if (looking || !link || !link.file) return looking;
  const L = link;
  looking = pull(L, force).then(r => {
    if (link !== L || !cur) return;
    checked = Date.now(); cur.fresh = true; cur.newer = r === 'newer'; banner(); if (hand && r === 'same') say(T.uptodate);
  }, async e => {
    if (link !== L) return;
    const c = e instanceof Bad ? e.code : (console.error(e), 'damaged');
    if (c === 'gone') {                        // the publisher stopped sharing it: nothing stays on this device
      await db.drop(L.slot); closePanel(); cur = null; if (map) { map.remove(); map = null; } document.title = $('title').textContent = 'Biruni GIS';
      return card('gone_h', 'gone', null, {again: true});
    }
    if (cur) { checked = Date.now(); if (hand) say(T[c] ? fmt(T[c], {n: MAX_FILE / 1e6}) : T.busy); return; }
    if (c === 'off') return card('welcome', 'needfile', null, {open: true});
    const net = ['netblock', 'limit', 'busy'].includes(c);
    card('notopen', c, {n: MAX_FILE / 1e6}, {again: c !== 'limit', dl: net ? byDrive() : '', open: net});
  }).finally(() => { looking = null; });
  return looking;
}
$('again').onclick = () => {
  if (looking) return;
  card('opening', null, null, {busy: true});
  const left = Math.max(0, byHand + 3000 - Date.now()); byHand = Date.now() + left;        // a quick double tap is one try
  setTimeout(() => look(true, true), left);
};
const stale = ms => cur && link && link.file && !cur.newer && document.visibilityState === 'visible' && Date.now() - checked > ms;
setInterval(() => stale(LIM.every) && look(), MIN);
document.addEventListener('visibilitychange', () => stale(LIM.fresh) && look());
addEventListener('online', unblock);           // another network may be let in
if (navigator.connection && navigator.connection.addEventListener) navigator.connection.addEventListener('change', unblock);
async function newer() { const rec = await db.get(link.slot); if (rec && rec.next) { closePanel(); try { await saved(rec); } catch (e) { fail(e); } } }

// ---- what changed between two versions: worked out here, nobody is told --------------------------------------------
function compare(a, b) {
  const out = {list: [], add: 0, edit: 0, gone: 0}, used = new Set();
  for (const L of b.index.layers) {
    const O = a.index.layers.find(x => x.name === L.name && x.kind === L.kind && !used.has(x.id)), N = b.table[L.id], P = O && a.table[O.id];
    if (!N || !P) continue;                    // a new layer is seen in the list of layers
    used.add(O.id);
    const same = N.fields.map((f, i) => [f, i + 2, P.fields.indexOf(f) + 2]).filter(x => x[2] > 1), g = N.g && P.g;
    const side = (t, k) => t.rows.map((r, i) => ({r, g: g ? t.g[i] : JSON.stringify(r[1]), v: JSON.stringify(same.map(x => r[x[k]] ?? null))}));
    const now = side(N, 1), was = side(P, 2);
    // the same content first (numbers of rows may shift when one is deleted), then the same shape, then the same number
    const pair = (key, ok, found) => {
      const m = new Map(); for (const x of was) if (!x.to) { const k = key(x); m.has(k) ? m.get(k).push(x) : m.set(k, [x]); }
      for (const x of now) if (!x.of) { const l = m.get(key(x)), i = l ? l.findIndex(y => !y.to && ok(x, y)) : -1; if (i >= 0) { x.of = l[i]; l[i].to = x; l.splice(i, 1); if (found) found(x, x.of); } }
    };
    const meet = (p, q) => p[0] <= q[2] && q[0] <= p[2] && p[1] <= q[3] && q[1] <= p[3];
    const edited = (x, y) => { out.edit++; out.list.push({how: 'edit', L, row: x.r, moved: x.g !== y.g, was: same.filter(f => text(x.r[f[1]]) !== text(y.r[f[2]])).map(f => [f[1], y.r[f[2]]])}); };
    pair(x => x.r[0] + x.g + x.v, () => true); pair(x => x.g + x.v, () => true);
    pair(x => x.g, () => true, edited);
    pair(x => x.r[0], (x, y) => x.v === y.v || meet(x.r[1], y.r[1]), edited);
    for (const x of now) if (!x.of) { out.add++; out.list.push({how: 'add', L, row: x.r, was: []}); }
    for (const y of was) if (!y.to) { out.gone++; out.list.push({how: 'gone', L, name: nameOf(L, y.r), box: y.r[1], was: []}); }
  }
  return out.list.length ? out : null;
}
function paintChanges(on) {
  if (!map || !cur || !cur.changes) return;
  for (const L of cur.index.layers) if (map.getLayer('c-' + L.id)) map.setFilter('c-' + L.id, ['in', ['get', '_fid'], ['literal', on ? cur.changes.list.filter(c => c.L === L && c.row).slice(0, 5000).map(c => c.row[0]) : [-1]]]);
}
const totals = c => fmt(T.changes, {a: num(c.add), e: num(c.edit), r: num(c.gone)});
function changesPane(box) {
  const C = cur.changes; box.append(el('p', {className: 'dim', textContent: totals(C)}));
  for (const c of C.list.slice(0, 200)) {
    const b = el('button', {type: 'button', className: 'hit'}, el('bdi', {textContent: c.row ? nameOf(c.L, c.row) : c.name}),
      el('small', null, T['c_' + c.how], ' · ', el('bdi', {textContent: c.L.name})));
    b.onclick = () => { fly(c.row ? c.row[1] : c.box); if (c.row) details([{L: c.L, row: c.row, change: c}]); }; box.append(b);
  }
  if (C.list.length > 200) box.append(el('p', {className: 'dim', textContent: fmt(T.first, {n: num(200), m: num(C.list.length)})}));
}
const openChanges = () => { mark(null); openPanel(() => T.changed, changesPane); paintChanges(true);
  const b = cur.changes.list.map(c => c.row ? c.row[1] : c.box).reduce((a, x) => [Math.min(a[0], x[0]), Math.min(a[1], x[1]), Math.max(a[2], x[2]), Math.max(a[3], x[3])], [181, 91, -181, -91]); fly(b); };

$('open').onclick = () => $('file').click();
$('file').onchange = async () => {
  const f = $('file').files[0]; $('file').value = ''; if (!f) return;
  if (f.size > MAX_FILE) return fail(new Bad('big'));
  card('opening', null, null, {busy: true});
  const m = link && link.meta;                 // downloaded by hand from Drive: remember which version it is
  try { await take(new Uint8Array(await f.arrayBuffer()), 'file', m && +m.size === f.size ? m.headRevisionId : ''); } catch (e) { fail(e); }
};

// ---- the map ------------------------------------------------------------------------------------------------------
const PAINT = {fill: /^fill-(color|opacity)$/, line: /^line-(color|width|opacity)$/, circle: /^circle-(color|radius|stroke-color|stroke-width)$/,
  symbol: /^text-(color|halo-color|halo-width)$/};
const LAYOUT = /^(text-(field|font|size|max-width|allow-overlap|anchor|offset)|symbol-placement)$/;
const only = (o, re) => Object.fromEntries(Object.entries(o || {}).filter(([k]) => re.test(k)));
const COLOR = /^#[0-9a-f]{3,8}$/i;
function banner() {
  const n = $('note'); let t = '', b = null;
  if (cur.newer) { t = T.newver; b = [T.show, newer]; } else if (cur.changes && !cur.told) { t = totals(cur.changes); b = [T.seechanges, () => { cur.told = true; banner(); openChanges(); }]; } else if (!map) t = T.nodraw; else if (cur.older) t = T.older; else if (cur.from === 'saved' && !cur.fresh) t = fmt(T.saved, {d: when(cur.saved)});
  n.textContent = t; n.hidden = !t; if (b) { const x = el('button', {type: 'button', textContent: b[0]}); x.onclick = b[1]; n.append(' ', x); }
}
function show() {
  const I = cur.index; $('start').hidden = true; $('view').hidden = false;
  $('title').textContent = I.title; document.title = I.title; window.ready = false;
  if (map) { map.remove(); map = null; }
  const src = new pmtiles.PMTiles(new pmtiles.FileSource(new File([cur.tiles], 'map')), undefined,
    async (buf, c) => c === 2 ? gunzip(buf, MAX_TILE) : buf);
  const proto = new pmtiles.Protocol(); proto.add(src);
  try { maplibregl.removeProtocol('pmtiles'); } catch { /* the first map */ }
  maplibregl.addProtocol('pmtiles', proto.tile);
  const dark = matchMedia('(prefers-color-scheme: dark)').matches, base = new URL('.', location.href).href;
  const style = {version: 8, sources: {m: {type: 'vector', url: 'pmtiles://map'}},
    'font-faces': {'Biruni Sans': [{url: base + 'lib/fonts/NotoSansArabic-Regular.ttf', 'unicode-range': ['U+0600-06FF', 'U+0750-077F', 'U+0870-08FF', 'U+FB50-FDFF', 'U+FE70-FEFF']}]},
    layers: [{id: 'background', type: 'background', paint: {'background-color': dark ? '#20262c' : '#eef1ef'}}]};
  const labels = [], hl = [], chg = [];
  // the zoom where a typical feature is 14 pixels wide: below it outlines fade (they would hide the colours) and
  // labels wait
  const sizes = L => rows(L).map(x => Math.max(x[1][2] - x[1][0], x[1][3] - x[1][1])).sort((a, b) => a - b);
  const near = L => { const s = sizes(L), d = s[s.length >> 1]; return d > 0 ? Math.min(18, Math.max(0, Math.log2(14 * 360 / (512 * d)))) : s.length > 2000 ? 13 : 0; };
  for (const L of [...I.layers].reverse()) {
    L.ids = []; const z = near(L);
    for (const p of L.paint || []) {
      if (!PAINT[p.type]) continue;
      const id = L.id + '-' + L.ids.length, out = {id, type: p.type, source: 'm', 'source-layer': L.id, paint: only(p.paint, PAINT[p.type])};
      if (p.type === 'symbol') { out.filter = ['has', '_l']; out.layout = only(p.layout, LAYOUT); if (z > 0 && L.count > 200) out.minzoom = z; labels.push(out); } else {
        if (p.type === 'line' && L.kind === 'polygon' && z > 0) out.paint['line-opacity'] = ['interpolate', ['linear'], ['zoom'], z - 3, 0.04, z, 1];
        style.layers.push(out);
      }
      L.ids.push(id);
    }
    if (cur.changes) chg.push({id: 'c-' + L.id, source: 'm', 'source-layer': L.id, filter: ['==', ['get', '_fid'], -1], ...(L.kind === 'point' ? {type: 'circle', paint: {'circle-radius': 9, 'circle-opacity': 0, 'circle-stroke-color': '#7C3AED', 'circle-stroke-width': 3}} : {type: 'line', paint: {'line-color': '#7C3AED', 'line-width': 3}})});
    const f = ['==', ['get', '_fid'], -1], o = {source: 'm', 'source-layer': L.id, filter: f};
    hl.push(L.kind === 'point' ? {id: 'h-' + L.id, type: 'circle', ...o, paint: {'circle-radius': 10, 'circle-color': '#FBBF24', 'circle-opacity': .5, 'circle-stroke-color': '#B45309', 'circle-stroke-width': 3}}
      : {id: 'h-' + L.id, type: 'line', ...o, paint: {'line-color': '#F59E0B', 'line-width': 4}});
  }
  style.layers.push(...chg, ...hl, ...labels);
  try { map = new maplibregl.Map({container: 'map', style, hash: false, bounds: I.bounds, fitBoundsOptions: {padding: 40, maxZoom: 17}, attributionControl: false, maxZoom: 21, dragRotate: false, pitchWithRotate: false}); } catch (e) {
    console.warn(String(e)); $('map').textContent = ''; banner(); window.ready = true;      // no drawing here: the search and the details still work
    return openPanel(() => T.panel, layersPane);
  }
  banner();
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.ScaleControl({maxWidth: 110}), 'bottom-left');
  map.on('click', e => hit(e.point));
  map.on('load', () => { window.ready = true; });
  window.birunimap = map;
}
function streets(on) {
  if (on && !map.getSource('osm')) {
    map.addSource('osm', {type: 'raster', tileSize: 256, maxzoom: 19, tiles: [OSM], attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>'});
    map.addLayer({id: 'osm', type: 'raster', source: 'osm'}, map.getStyle().layers[1].id);
    streets.c = new maplibregl.AttributionControl({compact: false}); map.addControl(streets.c, 'bottom-left');
  } else if (!on && map.getSource('osm')) { map.removeLayer('osm'); map.removeSource('osm'); map.removeControl(streets.c); }
}
$('bHome').onclick = () => map && map.fitBounds(cur.index.bounds, {padding: 40, maxZoom: 17});
let here = null;
$('bLoc').onclick = () => {
  if (!navigator.geolocation || !map) return say(map ? T.nogps : T.nodraw);
  navigator.geolocation.getCurrentPosition(p => {      // stays in this page
    const at = [p.coords.longitude, p.coords.latitude]; if (!map) return;
    if (here) here.remove();
    here = new maplibregl.Marker({color: '#2563EB'}).setLngLat(at).addTo(map); map.easeTo({center: at, zoom: Math.max(map.getZoom(), 16)});
  }, () => say(T.nogps), {enableHighAccuracy: true, timeout: 15000});
};
let sayT = 0;
function say(t) { $('note').textContent = t; $('note').hidden = false; clearTimeout(sayT); sayT = setTimeout(() => cur && banner(), 5000); }

// ---- the panel: layers and search, or what was tapped -------------------------------------------------------------
let redraw = () => {};
function openPanel(title, draw) {
  redraw = () => { $('pTitle').textContent = title(); $('pBody').textContent = ''; draw($('pBody')); };
  $('panel').hidden = false; $('bPanel').setAttribute('aria-expanded', 'true'); redraw(); $('pBody').scrollTop = 0;
}
function closePanel() { $('panel').hidden = true; $('bPanel').setAttribute('aria-expanded', 'false'); mark(null); paintChanges(false); }
$('pClose').onclick = closePanel;
$('bPanel').onclick = () => $('panel').hidden || popupHit ? (mark(null), openPanel(() => T.panel, layersPane)) : closePanel();
addEventListener('keydown', e => { if (e.key === 'Escape' && !$('panel').hidden) closePanel(); });
function mark(h) {
  popupHit = h; if (!map || !cur) return;
  for (const L of cur.index.layers) if (map.getLayer('h-' + L.id)) map.setFilter('h-' + L.id, ['==', ['get', '_fid'], h && h.L === L ? h.row[0] : -1]);
}
const rows = L => (cur.table[L.id] || {rows: []}).rows, fields = L => (cur.table[L.id] || {fields: []}).fields;
const text = v => v === null || v === undefined ? '' : typeof v === 'object' ? JSON.stringify(v) : typeof v === 'boolean' ? (v ? T.yes : T.no) : String(v);
function nameOf(L, row) { for (let i = 2; i < row.length; i++) if (text(row[i]) !== '') return text(row[i]); return L.name; }
function layersPane(box) {
  const find = el('input', {id: 'find', type: 'search', placeholder: T.search, autocomplete: 'off'}), res = el('div'), list = el('div');
  find.setAttribute('aria-label', T.search); let t = 0;
  find.oninput = () => { clearTimeout(t); t = setTimeout(() => results(find.value.trim().toLowerCase(), res, list), 200); };
  for (const L of cur.index.layers) {
    const cb = el('input', {type: 'checkbox', id: 'v-' + L.id, checked: !L.off});
    cb.onchange = () => { L.off = !cb.checked; if (map) for (const id of L.ids) map.setLayoutProperty(id, 'visibility', L.off ? 'none' : 'visible'); };
    const lab = el('label', {htmlFor: cb.id}, el('bdi', {textContent: L.name}));
    list.append(el('div', {className: 'lyr'}, cb, lab, el('small', {textContent: num(L.count)})));
    if ((L.legend || []).length > 1) list.append(el('div', {className: 'leg'}, ...L.legend.map(i => {
      const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), r = document.createElementNS(s.namespaceURI, 'rect');
      for (const [k, v] of Object.entries({width: 15, height: 15, rx: 3, fill: COLOR.test(i.color) ? i.color : '#888', stroke: 'currentColor', 'stroke-opacity': .4})) r.setAttribute(k, v);
      s.append(r); return el('div', null, s, el('bdi', {textContent: i.label || T.other}));
    })));
  }
  const osm = el('input', {type: 'checkbox', id: 'v-osm', checked: !!(map && map.getSource('osm')), disabled: !map}); osm.onchange = () => streets(osm.checked);
  if (cur.changes) { const c = el('button', {type: 'button', className: 'chg'}, el('b', {textContent: T.changed}), el('div', {className: 'dim', textContent: totals(cur.changes)})); c.onclick = openChanges; box.append(c); }
  list.append(el('h3', {textContent: T.back}), el('div', {className: 'lyr'}, osm, el('label', {htmlFor: 'v-osm', textContent: T.streets})), el('p', {className: 'dim', textContent: T.streetsnote}));
  const I = cur.index, foot = el('div', {className: 'foot'});
  if (I.by) foot.append(el('p', {textContent: fmt(T.by, {name: '⁨' + I.by + '⁩'})}));
  foot.append(el('p', {textContent: fmt(T.made, {d: when(I.made)})}), el('p', {textContent: cur.signed ? T.whole_ok : T.nosig}), el('p', {textContent: T.app}));
  const again = el('button', {type: 'button', className: 'btn', textContent: T.another}); again.onclick = () => $('file').click();
  if (link.file) { const c = el('button', {type: 'button', className: 'btn', textContent: T.check}); c.onclick = () => { if (Date.now() - byHand < LIM.hand) return say(T.justnow); byHand = Date.now(); look(true); }; foot.append(c); again.classList.add('two'); }
  foot.append(again); box.append(find, res, list, foot);
}
const fly = x => map && map.fitBounds([[x[0], x[1]], [x[2], x[3]]], {padding: {top: 60, left: 60, right: 60, bottom: innerWidth < 760 ? innerHeight * .6 : 60}, maxZoom: 18});
function results(q, res, list) {
  res.textContent = ''; list.hidden = !!q; if (!q) return;
  let n = 0;
  for (const L of cur.index.layers) for (const r of rows(L)) {
    let i = 2; while (i < r.length && !text(r[i]).toLowerCase().includes(q)) i++;
    if (i === r.length || ++n > 50) continue;
    const b = el('button', {type: 'button', className: 'hit'}, el('bdi', {textContent: text(r[i])}), el('small', null, el('bdi', {textContent: fields(L)[i - 2]}), ' · ', el('bdi', {textContent: L.name})));
    b.onclick = () => { fly(r[1]); details([{L, row: r}]); };
    res.append(b);
  }
  res.prepend(el('p', {className: 'dim', textContent: !n ? T.none : n > 50 ? fmt(T.first, {n: num(50), m: num(n)}) : fmt(T.found, {n: num(n)})}));
}
function details(hits, at = 0) {
  const h = hits[at]; mark(h);
  openPanel(() => h.L.name, box => {
    if (hits.length > 1) {
      const go = (d, t) => { const b = el('button', {type: 'button', textContent: t, disabled: !hits[at + d]}); b.onclick = () => details(hits, at + d); return b; };
      box.append(el('div', {className: 'pager'}, go(-1, T.prev), el('span', {textContent: fmt(T.of, {n: num(at + 1), m: num(hits.length)})}), go(1, T.next)));
    }
    const ch = h.change || (cur.changes && cur.changes.list.find(c => c.row === h.row)), old = new Map(ch ? ch.was : []);
    if (ch) { const b = el('button', {type: 'button', className: 'chg'}, T['c_' + ch.how] + (ch.moved ? ' · ' + T.moved : '')); b.onclick = openChanges; box.append(b); }
    const tb = el('table'); fields(h.L).forEach((f, i) => { const v = text(h.row[i + 2]), o = old.has(i + 2); if (v !== '' || o) tb.append(el('tr', null, el('th', {scope: 'row'}, el('bdi', {textContent: f})), el('td', null, el('bdi', {textContent: v || '–'}), o ? el('small', null, T.was + ' ', el('bdi', {textContent: text(old.get(i + 2)) || '–'})) : null))); });
    box.append(tb.children.length ? tb : el('p', {className: 'dim', textContent: T.nodata}));
  });
}
function hit(p) {
  if (!cur) return;
  const ids = cur.index.layers.filter(L => !L.off).flatMap(L => L.ids.filter(id => map.getLayer(id) && map.getLayer(id).type !== 'symbol'));
  const seen = new Set(), hits = [];
  for (const f of map.queryRenderedFeatures([[p.x - 7, p.y - 7], [p.x + 7, p.y + 7]], {layers: ids})) {
    const L = cur.index.layers.find(x => x.id === f.sourceLayer), k = f.sourceLayer + '/' + f.properties._fid; if (!L || seen.has(k)) continue; seen.add(k);
    const row = rows(L).find(r => r[0] === f.properties._fid); if (row) hits.push({L, row}); if (hits.length >= 20) break;
  }
  if (hits.length) details(hits); else if (popupHit) closePanel();
}

$('lang').onchange = () => { store.set('lang', $('lang').value); setLang($('lang').value); };
addEventListener('hashchange', begin);
setLang(lang); begin();
