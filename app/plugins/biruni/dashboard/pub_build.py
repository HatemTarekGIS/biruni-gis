"""From a dashboard to a .bdash file: what is published, and what never is (pub_pack.py is the envelope).

The page that opens the file (pubmap/web/d/) has no PC behind it, so it needs the numbers to filter. Two ways:

* rows ("rows"): for each source, the columns that the widgets read, one value per feature, and no other column.
  The page works every widget out again for any filter, in the browser. A map carries the shapes of its features.
* totals only ("totals"): no row, no exact point and no group of fewer than MIN_GROUP features. Each widget gets a
  small table of cells (one cell per combination of what it groups and filters by) with counts and sums; a cell with
  fewer than MIN_GROUP features is merged into "other", or dropped when even that is too few. Maps become counts
  per square (squares with fewer than MIN_GROUP features are not drawn); tables of rows are left out.

Columns that look personal (pubmap.build.fields_of) are never sent unless the user chose them; a widget that reads one
is left out, with the reason. What the page computes from this file is the same as what the PC computes (test_pubdash_build).
"""
import copy
import datetime
import gzip
import json
import math

from qgis.core import QgsCoordinateTransform, QgsFeatureRequest, QgsProject

from ..i18n import tr
from ..pubmap import build as mapbuild
from ..secure import crypto
from ..share import columns
from ..version import APP_NAME
from . import data, mapdata, model, pub_pack

MIN_GROUP = 5                      # a number or a group built from fewer features is never in a totals-only file
MAX_ROWS = 150_000                 # features of one source in a rows file
MAX_CELLS = 20_000                 # cells of one widget in a totals-only file
MAX_BINS = 400                     # squares of a totals-only map
MAX_MAP = (5000, 2000, 500)        # features of a map in a rows file, lowered until the file fits
OTHER = "…"                   # the entry of a dictionary that holds the small groups: the page says "Other"
DISPLAY = ("compact", "orient", "donut", "stacked", "colors")      # how a chart looks, never what it holds
ENGINE = {"kpi", "gauge", "bar", "pie", "leaderboard", "line", "area", "sparkline", "table", "progress", "filter"}
RAMP = ("#FFF3C4", "#F7B267", "#E2711D", "#A4161A")


class BuildError(Exception):
    pass


def _gz(obj):
    return gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9, mtime=0)


# ---- what may leave -----------------------------------------------------------------------------------------------
def _included(include, sid, name):
    """include: private_key(sid, name) of each column the user chose; a bare name (stored by an older version) stands
    for that column of every source."""
    return model.private_key(sid, name) in include or name in include


def source_fields(d, project=None, include=()):
    """The columns of each source layer and whether they may leave. -> [dict(sid, layer, fields: [dict(name, title,
    personal, locked, allowed)])]. A column that is hidden in the layer's form is not allowed either; one marked
    personal (locked) never is."""
    project = project or QgsProject.instance()
    out = []
    for sid, s in (d.get("sources") or {}).items():
        lyr = project.mapLayer(s.get("layer"))
        if lyr is None or not hasattr(lyr, "fields"):
            continue
        avail = {f["name"]: f for f in mapbuild.fields_of(lyr)}
        cols = []
        listed = set((d.get("private") or {}).get(sid) or ())
        mine = columns.marks(lyr)
        for fld in lyr.fields():
            f = avail.get(fld.name())
            locked = mine.get(fld.name()) is True
            personal = locked or bool(f and f["personal"]) or (fld.name() in listed and mine.get(fld.name()) is not False)
            cols.append({"name": fld.name(), "title": lyr.attributeDisplayName(lyr.fields().indexOf(fld.name())),
                         "personal": personal, "locked": locked,
                         "allowed": bool(f) and not locked and (not personal or _included(include, sid, fld.name()))})
        out.append({"sid": sid, "layer": lyr.name(), "fields": cols})
    return out


def hidden_fields(d, project=None, include=()):
    return sorted({c["name"] for s in source_fields(d, project, include) for c in s["fields"] if not c["allowed"]})


def _card(d, project, include):
    """What the file may not hold, source by source: the same name in another source is its own column."""
    return {"widgets": "*", "private": {s["sid"]: {c["name"] for c in s["fields"] if not c["allowed"]}
                                        for s in source_fields(d, project, include)}}


def _zone_hide(d, project, include):
    """Zone layers' label columns that look personal: the widgets that group by them are left out."""
    bad = set()
    for w in d.get("widgets") or []:
        z = (w.get("group") or {}).get("zones")
        lbl = (w.get("group") or {}).get("label")
        lyr = project.mapLayer(z) if z else None
        if lyr is not None and lbl:
            f = next((x for x in mapbuild.fields_of(lyr) if x["name"] == lbl), None)
            chosen = lbl in include or any(model.private_key(sid, lbl) in include
                                           for sid, s in (d.get("sources") or {}).items() if s.get("layer") == z)
            if f is None or f["locked"] or (f["personal"] and not chosen):
                bad.add(w.get("id"))
    return bad


# ---- columns (the same grouping as the PC's: data.Computer.groups) -----------------------------------------------------
class Source:
    """One source's rows as the page gets them: encoded dimensions, masks, numbers and raw columns."""

    def __init__(self, comp, sid):
        self.comp, self.sid = comp, sid
        self.r = comp.rows(sid)
        self.n = len(self.r)
        self.dims, self.nums, self.cols, self._sig = {}, {}, {}, {}
        self.used = set()

    def group(self, g):
        """The name of the dimension of a widget's grouping: field, time bucket or zones. None when it has no column."""
        g = {k: g[k] for k in ("field", "time", "zones", "label", "week_start") if g.get(k) is not None}
        sig = json.dumps(g, sort_keys=True)
        if sig in self._sig:
            return self._sig[sig]
        groups = self.comp.groups(self.sid, {"group": g}, list(range(self.n)))
        name = None
        if groups or g.get("zones"):
            name = f"g{len(self.dims)}"
            codes = [-1] * self.n
            for j, (_k, _l, _x, gi) in enumerate(groups):
                for i in gi:
                    codes[i] = j
            self.dims[name] = {"d": [x[0] for x in groups], "c": codes, "x": [x[2] for x in groups]}
            if g.get("field"):
                self.used.add(g["field"])
        self._sig[sig] = name
        return name

    def field(self, f):
        return self.group({"field": f}) if f in self.r.cols else None

    def mask(self, expr):
        if not expr:
            return None
        sig = "m:" + expr
        if sig not in self._sig:
            hit = self.comp.mask(self.sid, expr)
            name = f"m{len(self.dims)}"
            self.dims[name] = {"d": ["0", "1"], "c": [1 if f in hit else 0 for f in self.r.fids], "x": [None, None]}
            self._sig[sig] = name
        return self._sig[sig]

    def num(self, f):
        if f not in self.r.cols:
            return None
        name = "n:" + f
        if name not in self.nums:
            self.nums[name] = self.comp.numbers(self.r, f)
            self.used.add(f)
        return name

    def column(self, f):
        name = "c:" + f
        if name not in self.cols:
            col = self.r.cols[f]
            self.cols[name] = [data.clean(col[i]) for i in range(self.n)]
            self.used.add(f)
        return name


def _measure(src, m):
    m = m or {"op": "count"}
    p = {"op": m.get("op", "count"), "f": None, "mask": src.mask(m.get("where"))}
    if p["op"] == "ratio":
        p["op"], p["of"] = "ratio", m.get("of", "count")
        p["f"] = src.num(m.get("field")) if m.get("field") else None
        p["den"] = _measure(src, m.get("denominator") or {"op": "count"})
        p["scale"] = data.number(m.get("scale")) or 1.0         # 100 = a percentage
        return p
    if p["op"] == "distinct":
        p["f"] = src.field(m.get("field"))
    elif p["op"] != "count":
        p["f"] = src.num(m.get("field"))
        p["miss"] = p["f"] is None
    return p


def _of(p):
    """The columns a measure plan reads."""
    out = {x for x in (p.get("mask"), p.get("f")) if x}
    return out | (_of(p["den"]) if p.get("den") else set())


# ---- the plan: what the page computes for each widget -----------------------------------------------------------------
def _plan(d, w, src, hide, k_min):
    t, o, g = w["type"], w.get("options") or {}, w.get("group") or {}
    p = {"type": t, "view": w["source"] if t != "filter" else None, "needs": []}
    flt = [f for f in d.get("filters") or [] if f.get("source") == w.get("source") and f.get("field") not in hide]
    p["filters"] = [{"id": f["id"], "dim": src.field(f["field"])} for f in flt if src.field(f["field"])]
    if t in ("kpi", "gauge"):
        p["m"] = _measure(src, w.get("measure"))
        return p
    if t == "filter":
        f = next(x for x in d["filters"] if x["id"] == o.get("filter"))
        src2 = src
        p.update(view=f["source"], filter=f["id"], dim=src2.field(f["field"]), xf=f["field"],
                 filters=[{"id": x["id"], "dim": src2.field(x["field"])} for x in d["filters"]
                          if x.get("source") == f["source"] and x.get("field") not in hide and src2.field(x["field"])])
        return p
    if t == "table" and not g:
        fields = [x for x in (o.get("fields") or []) if x in src.r.cols and x not in hide]
        flds = src.comp.layer(src.sid).fields()
        p["cols"] = [{"key": x, "label": flds.field(flds.indexOf(x)).displayName(), "c": src.column(x)} for x in fields]
        p["limit"] = max(1, min(int(o.get("limit") or data.MAX_ROWS), data.MAX_ROWS))
        return p
    p["m"] = _measure(src, w.get("measure"))
    p["g"] = {"dim": src.group(g), "kind": "zones" if g.get("zones") else "time" if g.get("time") else "field",
              "top": int(g.get("top") or (10 if t == "leaderboard" else 0) or 0),
              "order": g.get("order") or ("key" if g.get("time") else "value")}
    xf = mapdata.chart_xf(w, hide)
    if xf:
        p["xf"] = xf
    if t == "progress":
        p["done"] = src.mask(o.get("done"))
    if t in ("line", "area", "sparkline") and o.get("split") in src.r.cols:
        p["split"] = src.field(o["split"])
    if t == "table":
        p["name"] = g.get("field") or "zone"
    return p


def _used(p, filters=True):
    """The dimensions and numbers a plan reads: the cells of a totals-only widget are made of exactly these (filters=False:
    without the columns that only filters read)."""
    dims, nums = set(), set()
    for f in (p.get("filters") or []) if filters else []:
        dims.add(f["dim"])
    for x in [p.get("g", {}).get("dim"), p.get("split"), p.get("done"), p.get("dim")]:
        if x:
            dims.add(x)
    ms = [p["m"]] if p.get("m") else []
    while ms:
        m = ms.pop()
        if m.get("mask"):
            dims.add(m["mask"])
        if m["op"] == "distinct" and m.get("f"):
            dims.add(m["f"])
        elif m.get("f"):
            nums.add(m["f"])
        if m.get("den"):
            ms.append(m["den"])
    return sorted(dims), sorted(nums)


# ---- the two kinds of table -------------------------------------------------------------------------------------------
def _rows_table(src, names_d, names_n, names_c):
    return {"n": src.n,
            "dims": {x: src.dims[x] for x in names_d},
            "nums": {x: [None if v is None else data.clean(v) for v in src.nums[x]] for x in names_n},
            "cols": {x: src.cols[x] for x in names_c}, **({"fid": list(src.r.fids)} if names_c else {})}


def _cube(src, dims, nums, k, cap=MAX_CELLS):
    """Cells of the rows over the dimensions: n and, for each number, sum / count / least / greatest. Cells of fewer
    than k features are merged into one cell per combination of the masks (dropped when even that has fewer than k).
    -> (the cube, whether any cell was dropped)"""
    masks = [x for x in dims if x.startswith("m")]
    cells = {}
    for i in range(src.n):
        key = tuple(src.dims[x]["c"][i] for x in dims)
        c = cells.get(key)
        if c is None:
            c = cells[key] = [0, [[0.0, 0, math.inf, -math.inf] for _ in nums]]
        c[0] += 1
        for j, x in enumerate(nums):
            v = src.nums[x][i]
            if v is not None:
                a = c[1][j]
                a[0] += v
                a[1] += 1
                a[2] = min(a[2], v)
                a[3] = max(a[3], v)
    keep = {key: c for key, c in cells.items() if c[0] >= k}
    if len(keep) > cap:
        order = sorted(keep, key=lambda key: -keep[key][0])
        keep = {key: keep[key] for key in order[:cap - 1]}
    merged = {}
    for key, c in cells.items():
        if key in keep:
            continue
        mk = tuple(key[j] if dims[j] in masks else -2 for j in range(len(dims)))
        m = merged.get(mk)
        if m is None:
            m = merged[mk] = [0, [[0.0, 0, math.inf, -math.inf] for _ in nums]]
        m[0] += c[0]
        for a, b in zip(m[1], c[1]):
            a[0] += b[0]
            a[1] += b[1]
            a[2] = min(a[2], b[2])
            a[3] = max(a[3], b[3])
    dropped = any(m[0] < k for m in merged.values())
    for mk, m in merged.items():
        if m[0] >= k:
            keep[mk] = m
    rows = sorted(keep.items(), key=lambda kv: tuple(-3 if v < 0 else v for v in kv[0]))
    out_dims = {}
    for j, x in enumerate(dims):
        src_d = src.dims[x]
        used = sorted({key[j] for key, _c in rows if key[j] >= 0})
        remap = {c: n for n, c in enumerate(used)}
        d = [src_d["d"][c] for c in used]
        xs = [src_d["x"][c] if src_d["x"] else None for c in used]
        other = -1
        if any(key[j] == -2 for key, _c in rows):
            other = len(d)
            d.append(OTHER)
            xs.append(None)
        out_dims[x] = {"d": d, "x": xs, "c": [remap[key[j]] if key[j] >= 0 else other for key, _c in rows], "o": other}
    out_nums = {}
    for j, x in enumerate(nums):
        out_nums[x] = {"s": [data.clean(c[1][j][0]) for _k, c in rows], "c": [c[1][j][1] for _k, c in rows],
                       "lo": [data.clean(c[1][j][2]) if c[1][j][1] else None for _k, c in rows],
                       "hi": [data.clean(c[1][j][3]) if c[1][j][1] else None for _k, c in rows]}
    return {"len": len(rows), "w": [c[0] for _k, c in rows], "dims": out_dims, "nums": out_nums}, dropped


def _kept(cube):
    other = {x: d["o"] for x, d in cube["dims"].items()}
    return sum(w for i, w in enumerate(cube["w"]) if not any(other[x] >= 0 and d["c"][i] == other[x] for x, d in cube["dims"].items()))


def _extremes(p):
    ms = [p["m"]] if p.get("m") else []
    while ms:
        m = ms.pop()
        if "min" in (m["op"], m.get("of")) or "max" in (m["op"], m.get("of")):
            return True
        if m.get("den"):
            ms.append(m["den"])
    return False


def _fit(src, p, k):
    """The cube of a totals-only widget. A filter's column splits the cells further, and cells of fewer than k features are
    lost, so when filters would lose more than a tenth of what the widget shows, the columns of the filters with the most
    values are left out one by one and that widget ignores those filters. -> (cube, whether any cell was dropped, the ids
    of the filters it ignores)"""
    dims, nums = _used(p)
    need = _used(p, False)[0]
    base, drop = _cube(src, need, nums, k)
    want = _kept(base) * 0.9
    opt = [x for x in dims if x not in need]
    while True:
        cube, drop2 = _cube(src, sorted(set(need) | set(opt)), nums, k)
        if not opt or _kept(cube) >= want:
            break
        opt.remove(max(opt, key=lambda x: len(src.dims[x]["d"])))
    if not opt:
        cube, drop2 = base, drop
    if not _extremes(p):              # the least and the greatest value are one feature's own value: only when they are shown
        for col in cube["nums"].values():
            col["lo"], col["hi"] = [None] * len(col["s"]), [None] * len(col["s"])
    gone = [f["id"] for f in p.get("filters") or [] if f["dim"] and f["dim"] not in cube["dims"]]
    return cube, drop2, gone


# ---- maps of a totals-only file: counts per square ---------------------------------------------------------------------
def _bins(comp, w, hide, k):
    """The map widget as squares with a count each (none with fewer than k features). -> (data, whether any was left out)"""
    entries = mapdata.layers_of(comp.d, w) or [{"source": w.get("source"), "name": w.get("title") or ""}]
    layers, box, total, dropped = [], None, 0, False
    wgs = data.WGS84
    for n, L in enumerate(entries[:8]):
        sid = L.get("source")
        lyr = comp.layer(sid)
        r = comp.rows(sid)
        idx = comp.selection(sid, None, {}, where=L.get("where") or None)
        keep = {r.fids[i] for i in idx}
        tr_ = QgsCoordinateTransform(lyr.crs(), wgs, comp.project) if lyr.crs().isValid() and lyr.crs() != wgs else None
        pts = []
        for f in lyr.getFeatures(QgsFeatureRequest().setNoAttributes()):
            if f.id() not in keep or f.geometry().isEmpty():
                continue
            g = f.geometry()
            p = g.pointOnSurface() if g.type() != data.POINT else g
            if tr_ is not None:
                try:
                    p.transform(tr_)
                except Exception:  # noqa: BLE001
                    continue
            q = p.asPoint()
            pts.append((q.x(), q.y()))
        if not pts:
            continue
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
        side = max(x1 - x0, y1 - y0, 1e-5) / max(2, int(math.sqrt(MAX_BINS)))
        cnt = {}
        for x, y in pts:
            cell = (int((x - x0) / side), int((y - y0) / side))
            cnt[cell] = cnt.get(cell, 0) + 1
        kept = {c: v for c, v in cnt.items() if v >= k}
        dropped = dropped or len(kept) < len(cnt)
        if not kept:
            continue
        top = max(kept.values())
        feats = []
        for j, ((cx, cy), v) in enumerate(sorted(kept.items())):
            ax, ay = x0 + cx * side, y0 + cy * side
            t = (v - k) / max(1, top - k)
            col = RAMP[min(len(RAMP) - 1, int(t * len(RAMP)))]
            ring = [[round(ax, 6), round(ay, 6)], [round(ax + side, 6), round(ay, 6)], [round(ax + side, 6), round(ay + side, 6)],
                    [round(ax, 6), round(ay + side, 6)], [round(ax, 6), round(ay, 6)]]
            feats.append({"type": "Feature", "id": j, "geometry": {"type": "Polygon", "coordinates": [ring]},
                          "properties": {"id": j, "_c": col, "n": v}})
            b = [ax, ay, ax + side, ay + side]
            box = b if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
        edges = [k + (top - k) * i // len(RAMP) for i in range(len(RAMP) + 1)]
        legend = [{"label": f"{edges[i]} – {edges[i + 1]}", "color": RAMP[i]} for i in range(len(RAMP))]
        total += sum(kept.values())
        layers.append({"id": f"L{n}", "name": str(L.get("name") or lyr.name())[:80], "kind": "fill", "legend": legend,
                       "style": {"color": RAMP[2], "opacity": 0.82, "outline": None, "width": 1.0, "size": 6},
                       "label": False, "total": sum(kept.values()), "keys": [],
                       "popup": [{"key": "n", "label": tr("Features")}],
                       "geojson": {"type": "FeatureCollection", "features": feats}})
    return {"layers": layers, "bbox": [round(v, 6) for v in box] if box else None, "total": total, "basemap": False}, dropped


def classify(d, card, project, include, totals_only):
    """Which widgets are published, and the others with the reason. -> (set of ids, [dict(id, title, type, why)]);
    why: personal (reads a personal column), feed (needs the live computer), totals (shows rows), unsupported."""
    allowed = set(model.allowed(d, card, project)) - _zone_hide(d, project, include)
    left_out = []
    for w in d["widgets"]:
        why = ""
        if w["id"] not in allowed:
            why = "personal"
        elif w["type"] == "feed":
            why = "feed"
        elif totals_only and ((w["type"] == "table" and not w.get("group")) or w["type"] in ("choropleth", "photos")):
            why = "totals"
        elif w["type"] not in ENGINE and w["type"] not in ("text", "map", "choropleth", "photos"):
            why = "unsupported"
        if why:
            allowed.discard(w["id"])
            left_out.append({"id": w["id"], "title": w.get("title") or w["type"], "type": w["type"], "why": why})
    return allowed, left_out


def preview(definition, project=None, totals_only=False, include=()):
    """What would leave, without reading the data: the columns (sent = read by a published widget) and the widgets left out.
    The same shape as build()'s listing."""
    project = project or QgsProject.instance()
    d = copy.deepcopy(definition)
    include = set(include or ())
    allowed, left_out = classify(d, _card(d, project, include), project, include, totals_only)
    used = {}
    for w in d.get("widgets") or []:
        if w["id"] not in allowed:
            continue
        o, st = w.get("options") or {}, w.get("style") or {}
        f = set(model.widget_fields(d, w)) | set(o.get("fields") or []) | {st.get("by")}
        for L in o.get("layers") or [] if isinstance(o.get("layers"), list) else []:
            if isinstance(L, dict):
                f |= {(L.get("style") or {}).get("field")} | set(L.get("fields") or [])
        used.setdefault(w.get("source"), set()).update(x for x in f if x)
    srcs = {}
    for sid in (d.get("sources") or {}):
        srcs[sid] = type("S", (), {"used": used.get(sid, set()), "n": 0})()
    k_min = int(d.get("k_min") or 0)
    return describe(d, project, include, srcs, left_out, totals_only, max(k_min, MIN_GROUP) if totals_only else k_min)


# ---- the file ---------------------------------------------------------------------------------------------------------
def build(definition, key, seed, dash_id, rev, title="", by="", project=None, totals_only=False, include=(), exp=None,
          password="", progress=None):
    """Make the file of a dashboard.

    include: personal-looking columns the user chose to send. exp: epoch seconds when the file stops opening.
    -> dict(data: bytes, size, pub, mode, k, warnings, listing)"""
    project = project or QgsProject.instance()
    if seed is None:
        from ..mapservice import core as ms

        seed = ms._seed()                 # this PC's signing key, the same one Publish My Map signs with
    say = progress or (lambda pct, text="": None)
    d = copy.deepcopy(definition)
    problems = model.validate(d)
    if problems:
        raise BuildError(tr("The dashboard is not complete: {p}").format(p=problems[0]))
    if not d.get("widgets"):
        raise BuildError(tr("The dashboard has no widgets."))
    include = set(include or ())
    say(5, tr("Checking the columns…"))
    card = _card(d, project, include)
    k_min = int(d.get("k_min") or 0)
    k = max(k_min, MIN_GROUP) if totals_only else k_min
    comp = data.Computer(d, project)
    pub = model.for_card(d, card, project)
    allowed, left_out = classify(d, card, project, include, totals_only)
    wid = {w["id"]: w for w in d["widgets"]}
    warnings = []
    pub["widgets"] = [x for x in pub["widgets"] if x["id"] in allowed]
    for x in pub["widgets"]:
        src_opts = (wid[x["id"]].get("options") or {})
        extra = {kk: src_opts[kk] for kk in DISPLAY if kk in src_opts}
        if extra:
            x["options"] = {**(x.get("options") or {}), **extra}
        x["x"], x["y"], x["w"], x["h"] = (int(wid[x["id"]].get(c) or 0) for c in "xywh")
    # the sources the published widgets read
    plan, srcs = {}, {}
    say(15, tr("Reading the data…"))
    total_rows = 0
    for w in d["widgets"]:
        if w["id"] not in allowed or w["type"] not in ENGINE:
            continue
        sid = w["source"] if w["type"] != "filter" else next(
            f["source"] for f in d["filters"] if f["id"] == (w.get("options") or {}).get("filter"))
        if sid not in srcs:
            srcs[sid] = Source(comp, sid)
            total_rows += srcs[sid].n
            if srcs[sid].n > MAX_ROWS:
                raise BuildError(tr("{name} has {n} features: too many for a dashboard file (the limit is {m}). Filter the "
                                    "source first.").format(name=comp.layer(sid).name(), n=f"{srcs[sid].n:,}", m=f"{MAX_ROWS:,}"))
        plan[w["id"]] = _plan(d, w, srcs[sid], model.hidden_for(card, model.sources_of(d, w), {}), k_min)
        plan[w["id"]]["view"] = sid
    say(40, tr("Preparing the numbers…"))
    xf, dropped, ignores = {"v": 1, "mode": "totals" if totals_only else "rows", "k": k}, False, {}
    if totals_only:
        xf["cubes"] = {}
        for wid_, p in plan.items():
            src = srcs[p["view"]]
            cube, drop, gone = _fit(src, p, k)
            dropped = dropped or drop
            xf["cubes"][wid_] = cube
            p["view"] = wid_
            if gone:
                ignores[wid_] = gone
    else:
        used = {}
        for wid_, p in plan.items():
            dims, nums = _used(p)
            u = used.setdefault(p["view"], [set(), set(), set()])
            u[0] |= set(dims)
            u[1] |= set(nums)
            u[2] |= {c["c"] for c in p.get("cols") or []}
        xf["src"] = {sid: _rows_table(srcs[sid], sorted(u[0]), sorted(u[1]), sorted(u[2])) for sid, u in used.items()}
    # the widgets drawn from the file as it is
    init, left = {}, []
    statics = [x["id"] for x in pub["widgets"] if wid[x["id"]]["type"] in ("text", "map", "choropleth", "photos")]
    say(60, tr("Drawing maps and texts…"))
    for mid in statics:
        w = wid[mid]
        if w["type"] == "text":
            init[mid] = {"text": str((w.get("options") or {}).get("text", ""))[:4000]}
        elif totals_only:
            init[mid], drop = _bins(comp, w, model.hidden_for(card, model.sources_of(d, w), {}), k)
            dropped = dropped or drop
            if not init[mid]["layers"]:
                left.append(mid)
        else:
            out = comp.compute(card, only=[mid])
            init[mid] = out["widgets"][mid]
            if "error" in init[mid]:
                warnings.append(tr("{name}: {e}").format(name=w.get("title") or w["type"], e=init[mid]["error"]))
                left.append(mid)
    for mid in left:
        allowed.discard(mid)
        w = wid[mid]
        left_out.append({"id": mid, "title": w.get("title") or w["type"], "type": w["type"], "why": "empty" if totals_only else "error"})
    pub["widgets"] = [x for x in pub["widgets"] if x["id"] not in left]
    if ignores:
        warnings.append(tr("Some charts ignore a filter in a totals-only file, because its groups would hold fewer than {n} features.").format(n=k))
    if dropped:
        warnings.append(tr("Groups of fewer than {n} features were merged or left out, so they cannot be told apart.").format(n=k))
    made = datetime.datetime.now(datetime.timezone.utc)
    meta = {"made": made.strftime("%Y-%m-%dT%H:%M:%SZ"), "mode": xf["mode"], "k": k, "dropped": dropped}
    title = (title or d.get("title") or project.title() or APP_NAME).strip()[:120]
    pub["title"] = title
    pictures = sum(len(v.get("items") or []) for v in init.values() if isinstance(v, dict) and "total" in v and "items" in v)
    say(80, tr("Sealing the file…"))
    info = {"v": 1, "title": title, "by": (by or "").strip()[:80], "made": meta["made"], "mode": xf["mode"], "k": k,
            "widgets": [x["id"] for x in pub["widgets"]]}
    xf_gz, smaller, cut = _gz(xf), list(MAX_MAP[1:]), 0
    while True:
        parts = {"dash.json.gz": _gz({"v": 1, "def": pub, "plan": plan, "init": init, "meta": meta}),
                 "xf.json.gz": xf_gz}
        try:
            blob = pub_pack.pack_dashboard(parts, info, key, seed, dash_id, rev, exp, password)
            break
        except pub_pack.PackError as e:
            if str(e) != "too large":
                raise
            done = False
            while smaller and not done:          # the largest size of map that still changes something
                n = smaller.pop(0)
                done = _thin_maps(init, n)
            if not done:
                raise BuildError(tr("The dashboard is too large for one file. Remove a widget or filter the data, "
                                    "then publish again. Nothing was published.")) from e
            cut = n
    if cut:
        warnings.append(tr("To fit in one file, each layer of a map shows at most {n} of its features.").format(n=cut))
    if len(blob) > pub_pack.WARN_FILE:
        warnings.append(tr("The file is {n} MB: it will open slowly on phones with a weak connection.").format(
            n=round(len(blob) / 1e6, 1)))
    say(100, "")
    listing = describe(d, project, include, srcs, left_out, totals_only, k, pictures, ignores)
    return {"data": blob, "size": len(blob), "pub": crypto.public_key(seed).hex(), "mode": xf["mode"], "k": k,
            "warnings": warnings, "listing": listing}


def _thin_maps(init, n):
    """Keep at most n features, evenly picked, in every map layer. -> True when something was left out."""
    cut = False
    for value in init.values():
        if not isinstance(value, dict):
            continue
        for layer in value.get("layers") if isinstance(value.get("layers"), list) else [value]:
            geo = layer.get("geojson") if isinstance(layer, dict) else None
            feats = geo.get("features") if isinstance(geo, dict) else None
            if feats and len(feats) > n:
                step = len(feats) / n
                geo["features"] = [feats[int(j * step)] for j in range(n)]
                cut = True
    return cut


def describe(d, project, include, srcs, left_out, totals_only, k, thumbs=0, ignores=None):
    """The plain list of what leaves, for the window: what is sent, what is not, and why."""
    cols = []
    for s in source_fields(d, project, include):
        src = srcs.get(s["sid"])
        used = src.used if src is not None else set()
        cols.append({"layer": s["layer"], "sid": s["sid"], "columns": [
            {"name": c["name"], "title": c["title"], "personal": c["personal"], "locked": c["locked"],
             "sent": c["name"] in used and c["allowed"],
             "left": not c["allowed"]} for c in s["fields"]]})
    titles = {w["id"]: w.get("title") or w["type"] for w in d.get("widgets") or []}
    label = {f["id"]: f.get("label") or f["field"] for f in d.get("filters") or []}
    ignored = [{"id": i, "title": titles.get(i, i), "filters": [label.get(f, f) for f in fs]} for i, fs in (ignores or {}).items()]
    return {"mode": "totals" if totals_only else "rows", "k": k, "sources": cols, "left_out": left_out, "photos": thumbs,
            "ignored": ignored, "rows": sum(s.n for s in srcs.values()) if not totals_only else 0}

