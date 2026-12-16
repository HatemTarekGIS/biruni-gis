// The numbers of a published dashboard, worked out again in the browser for any filter (nothing is asked of any server).
// It does what dashboard/data.py does on the PC for the widgets below, over the file's own tables: either the rows
// (xf.src) or, in a totals-only file, small tables of cells with counts and sums (xf.cubes), where every cell holds at
// least xf.k features. The test test_pubdash_page.py holds the two to the same numbers.
// The file is untrusted: it is read, never run, and every size is checked.

export const OTHER = '…';
const MAX_ROWS = 200, MAX_SERIES = 5, MAX_OPTIONS = 200, MAX_LEN = 300000;
const rnd = v => v === null || v === undefined || !Number.isFinite(v) ? null : Number.isInteger(v) && Math.abs(v) < 1e15 ? v : Math.round(v * 1e6) / 1e6;
const str = x => String(x);
const cmp = (a, b) => a < b ? -1 : a > b ? 1 : 0;

export function makeEngine(dash, xf, texts) {
  const plan = dash.plan || {}, K = xf.k | 0, byId = {};
  for (const w of (dash.def.widgets || [])) byId[w.id] = w;
  const label = (dim, c) => c === dim.o ? (texts.other || 'Other') : dim.d[c] === '' ? '—' : dim.d[c];

  const view = p => {
    const v = xf.mode === 'totals' ? (xf.cubes || {})[p.view] : (xf.src || {})[p.view];
    if (!v || !v.dims) return null;
    const n = xf.mode === 'totals' ? v.len : v.n;
    if (!Number.isInteger(n) || n < 0 || n > MAX_LEN) return null;                       // a file is untrusted: tables must be what they say
    if (Object.values(v.dims).some(d => !d || !Array.isArray(d.c) || d.c.length !== n || !Array.isArray(d.d) || d.d.length > MAX_LEN)) return null;
    if (v.w && (!Array.isArray(v.w) || v.w.length !== n)) return null;
    return {len: n, w: xf.mode === 'totals' ? v.w : null, dims: v.dims, nums: v.nums || {}, cols: v.cols || {}, fid: v.fid, cube: xf.mode === 'totals'};
  };
  const size = (V, idx) => { if (!V.w) return idx.length; let n = 0; for (const i of idx) n += V.w[i]; return n; };

  function select(V, p, filters, skip) {
    const tests = [];
    for (const f of p.filters || []) {
      const vals = filters[f.id];
      if (f.id === skip || !vals || !f.dim || !V.dims[f.dim]) continue;
      const dim = V.dims[f.dim], want = new Set(vals.map(str)), ok = new Set();
      dim.d.forEach((k, j) => { if (j !== dim.o && want.has(k)) ok.add(j); });
      tests.push([dim.c, ok]);
    }
    const out = [];
    for (let i = 0; i < V.len; i++) { let pass = true; for (const t of tests) if (!t[1].has(t[0][i])) { pass = false; break; } if (pass) out.push(i); }
    return out;
  }

  function agg(V, idx, name, op) {            // -> [value, number of values]
    const col = V.nums[name]; if (!col) return [null, 0];
    let s = 0, n = 0, lo = Infinity, hi = -Infinity;
    if (V.cube) {
      for (const i of idx) { s += col.s[i]; n += col.c[i]; if (col.lo[i] !== null) { lo = Math.min(lo, col.lo[i]); hi = Math.max(hi, col.hi[i]); } }
    } else {
      for (const i of idx) { const v = col[i]; if (v === null) continue; s += v; n++; if (v < lo) lo = v; if (v > hi) hi = v; }
    }
    if (!n) return [null, 0];
    return [op === 'sum' ? s : op === 'avg' ? s / n : op === 'min' ? lo : op === 'max' ? hi : null, n];
  }
  function measure(V, idx, m) {
    m = m || {op: 'count'};
    if (m.op === 'ratio') {
      const [num, n1] = measure(V, idx, {op: m.of || 'count', f: m.f, mask: m.mask}), [den, n2] = measure(V, idx, m.den || {op: 'count'});
      return [den && num !== null ? num / den * (m.scale || 1) : null, Math.min(n1, n2)];
    }
    let sel = idx;
    if (m.mask) { const c = V.dims[m.mask].c; sel = idx.filter(i => c[i] === 1); }
    if (m.op === 'count') { const n = size(V, sel); return [n, n]; }
    if (m.miss || !m.f) return [null, 0];
    if (m.op === 'distinct') {
      const dim = V.dims[m.f], seen = new Set(); let n = 0;
      if (!dim) return [null, 0];
      for (const i of sel) { const c = dim.c[i]; if (c < 0 || c === dim.o || dim.d[c] === '') continue; seen.add(c); n += V.w ? V.w[i] : 1; }
      return [seen.size, n];
    }
    return agg(V, sel, m.f, m.op);
  }
  function groups(V, idx, g) {                // [{key, label, x, idx}] in the order the keys were first met
    const dim = g && g.dim && V.dims[g.dim]; if (!dim) return [];
    const by = new Map();
    for (const i of idx) { const c = dim.c[i]; if (c < 0) continue; const b = by.get(c); if (b) b.push(i); else by.set(c, [i]); }
    return [...by].map(([c, gi]) => ({key: dim.d[c], label: label(dim, c), x: dim.x ? dim.x[c] : null, idx: gi}));
  }

  const widget = {
    kpi(w, p, V, idx, st) {
      const [v, n] = measure(V, idx, p.m);
      if (K && n < K) return {hidden: true};
      return {value: rnd(v), prev: null, delta: null};
    },
    gauge(w, p, V, idx) {
      const [v, n] = measure(V, idx, p.m), s = w.style || {};
      if (K && n < K) return {hidden: true};
      const hi = s.max !== undefined && s.max !== null ? s.max : s.target;
      return {value: rnd(v), min: rnd(s.min || 0), max: rnd(hi !== undefined && hi !== null ? hi : Math.max(v || 0, 1))};
    },
    bar(w, p, V, idx) { return items(w, p, V, idx); },
    pie(w, p, V, idx) { return items(w, p, V, idx); },
    leaderboard(w, p, V, idx) { return items(w, p, V, idx); },
    table(w, p, V, idx) {
      if (!p.g) {
        if (K) return {hidden: true};
        const names = (p.cols || []).map(c => c.c), order = V.fid ? idx.slice().sort((a, b) => V.fid[a] - V.fid[b]) : idx;
        return {columns: (p.cols || []).map(c => ({key: c.key, label: c.label || c.key})), rows: order.slice(0, p.limit || MAX_ROWS).map(i => names.map(n => V.cols[n][i])), total: idx.length};
      }
      const r = items(w, p, V, idx);
      return {columns: [{key: 'key', label: p.name}, {key: 'value', label: w.title || ''}], rows: r.items.slice(0, MAX_ROWS).map(it => [it.label, it.value]), total: r.items.length};
    },
    progress(w, p, V, idx) {
      const done = V.dims[p.done], out = [];
      for (const g of groups(V, idx, p.g).sort((a, b) => cmp(str(a.label), str(b.label)))) {
        const total = size(V, g.idx); if (K && total < K) continue;
        out.push({key: g.key, label: g.label, done: done ? size(V, g.idx.filter(i => done.c[i] === 1)) : 0, total});
      }
      return p.xf ? {items: out, xf: p.xf} : {items: out};
    },
    line(w, p, V, idx) { return series(w, p, V, idx); },
    area(w, p, V, idx) { return series(w, p, V, idx); },
    sparkline(w, p, V, idx) { return series(w, p, V, idx); },
  };
  function items(w, p, V, idx) {
    const out = [];
    for (const g of groups(V, idx, p.g)) {
      const [v, n] = measure(V, g.idx, p.m);
      if (K && n < K) continue;
      out.push({key: g.key, label: g.label, value: rnd(v), hidden: false, _v: v === null ? -Infinity : v});
    }
    if (p.g.order === 'key') out.sort((a, b) => cmp(str(a.key), str(b.key)));
    else out.sort((a, b) => b._v - a._v || cmp(str(a.key), str(b.key)));
    const top = p.g.top, cut = top && out.length > top ? out.slice(0, top) : out;
    for (const it of cut) delete it._v;
    return p.xf ? {items: cut, xf: p.xf} : {items: cut};
  }
  function series(w, p, V, idx) {
    const gs = groups(V, idx, p.g);
    const kind = p.g.kind === 'time' ? 'time' : (gs.length && gs.every(g => g.x !== null && g.x !== undefined) ? 'number' : 'key');
    const points = list => {
      const pts = [];
      for (const g of list) { const [v, n] = measure(V, g.idx, p.m); if (!K || n >= K) pts.push([kind !== 'key' ? g.x : g.key, rnd(v)]); }
      return pts.sort((a, b) => kind !== 'key' ? a[0] - b[0] : cmp(str(a[0]), str(b[0])));
    };
    const sp = p.split && V.dims[p.split];
    if (!sp) return {series: [{name: w.title || '', points: points(gs)}], x: kind};
    const counts = new Map();
    for (const g of gs) for (const i of g.idx) { const s = sp.d[sp.c[i]]; counts.set(s, (counts.get(s) || 0) + (V.w ? V.w[i] : 1)); }
    const names = [...counts.keys()].sort((a, b) => counts.get(b) - counts.get(a) || cmp(a, b)).slice(0, MAX_SERIES), out = [];
    for (const s of names) {
      const sub = gs.map(g => ({...g, idx: g.idx.filter(i => sp.d[sp.c[i]] === s)})).filter(g => g.idx.length);
      const pts = points(sub);
      if (pts.length || !K) out.push({name: s || '—', points: pts});
    }
    return {series: out, x: kind};
  }
  function filterData(w, p, V, filters) {
    const idx = select(V, p, filters, p.filter), dim = V.dims[p.dim], counts = new Map();
    if (dim) for (const i of idx) { const c = dim.c[i]; if (c < 0 || c === dim.o) continue; counts.set(dim.d[c], (counts.get(dim.d[c]) || 0) + (V.w ? V.w[i] : 1)); }
    if (K) for (const [k, n] of [...counts]) if (n < K) counts.delete(k);
    const options = [...counts].sort((a, b) => cmp(str(a[0]), str(b[0]))).slice(0, MAX_OPTIONS).map(([k, n]) => ({key: k, label: k !== '' ? k : '—', count: n}));
    let current = (filters[p.filter] || []).map(str);
    if (K) current = current.filter(v => counts.has(v));
    return {options, current, xf: p.xf};
  }

  const ids = Object.keys(plan).filter(id => byId[id] && (plan[id].type in widget || plan[id].type === 'filter'));
  function compute(filters, prev) {
    const out = {}, active = Object.keys(filters).some(f => filters[f] && filters[f].length);
    for (const id of ids) {
      const p = plan[id], w = byId[id], V = view(p);
      if (!V) { out[id] = {error: 'data'}; continue; }
      try {
        out[id] = p.type === 'filter' ? filterData(w, p, V, filters) : widget[p.type](w, p, V, select(V, p, filters, null));
        if (p.type === 'kpi' && !active && prev && prev[id] !== undefined && prev[id] !== null && out[id].value !== null && !out[id].hidden) {
          out[id].prev = prev[id]; out[id].delta = rnd(out[id].value - prev[id]);
        }
      } catch (e) { console.error(e); out[id] = {error: 'data'}; }
    }
    return out;
  }
  function explain(m, filters) {              // how many features stand behind a number: never which ones
    const p = plan[m.widget], V = p && view(p); if (!V) return {t: 'explain', widget: m.widget, key: m.key ?? null, count: 0, features: [], more: false};
    let idx = select(V, p, filters, null);
    if (m.key !== undefined && m.key !== null && p.g && p.g.dim && V.dims[p.g.dim]) {
      const dim = V.dims[p.g.dim], c = dim.c; idx = idx.filter(i => c[i] >= 0 && dim.d[c[i]] === str(m.key));
    }
    const n = size(V, idx);
    return {t: 'explain', widget: m.widget, key: m.key ?? null, count: K && n < K ? 0 : n, features: [], more: false};
  }
  return {compute, explain, ids};
}
