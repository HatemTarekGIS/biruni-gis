"""Snap a recorded trip to the road network: a small hidden Markov model map matcher in pure Python (no Qt).

For every measured point the nearest road places on a few edges are the candidates; the best chain of candidates (Viterbi) is
the one whose points lie near the roads and whose road distance between two points is near the straight distance between
them. A hop of the trip is drawn on the road only when ALL of these hold, otherwise it stays a straight line:
  1. both ends have a candidate inside the search radius;
  2. a legal route exists within the bound;
  3. route <= detour * straight + a margin;
  4. route / time <= a top speed;
  5. the hop sits in a chain of at least MIN_CHAIN matched points.
Both lengths are kept: the straight one (what trips.py counts) and the road one (the route over the trusted hops, the straight
line over the others), over the same hops, so they can be compared.

THE NUMBERS IN PARAMS ARE REASONED, NOT MEASURED. They have not been checked against real trips; keep them in this one place
so they can be tuned once real trips have been looked at, and do not describe them as validated.
"""
import bisect
import hashlib
import json
import math
import time

from . import roadgraph as RG
from .trips import metres

MATCH_V = 1
ATTRIBUTION = "© OpenStreetMap contributors"

PARAMS = {
    "sigma_min": 8.0, "sigma_max": 30.0, "sigma_unknown": 10.0,    # the GPS noise of a point (metres), from its accuracy
    "radius_k": 2.5, "radius_min": 35.0, "radius_max": 75.0,       # candidate search radius = clamp(radius_k * sigma)
    "k": 6,                                                         # candidate edges per point
    "min_step_m": 10.0,                                             # points closer than this to the last kept one are skipped
    "beta0": 30.0, "beta1": 0.15,                                   # transition scale = beta0 + beta1 * straight
    "bound_min": 250.0, "bound_max": 2000.0,                        # route search bound = straight + clamp(straight, ...)
    "max_settled": 4000,                                            # nodes one search may settle
    "slack_m": 15.0,                                                # backwards slack on a one-way edge (noise)
    "spur_m": 25.0,                                                 # a there-and-back stub into a side street this short is cut
    "detour": 1.6, "detour_add_m": 80.0,                            # check 3
    "max_speed": 45.0,                                              # check 4 (m/s)
    "min_chain": 3,                                                 # check 5
    "grade_road": 0.9, "grade_partly": 0.5,                         # shares of the trip that is on the road
}


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _sigma(acc, p):
    return _clamp(acc, p["sigma_min"], p["sigma_max"]) if isinstance(acc, (int, float)) and math.isfinite(acc) else p["sigma_unknown"]


def _ok_pt(pt):
    try:
        return math.isfinite(pt[0]) and math.isfinite(pt[1]) and -180 <= pt[0] <= 180 and -90 <= pt[1] <= 90
    except (TypeError, IndexError):
        return False


def match_points(graph, pts, params=None, cancel=None, deadline_s=20.0):
    """Match one run of points. pts: [(lon, lat, t_ms, acc[, cnt])] where cnt (default 1) says whether the hop from this point
    to the next is counted in the trip's distance.

    Returns {"hop_m": per kept hop the route length or None, "hops": [[counted straight m, all straight m, route m or None]],
    "kept": the indices (of pts) of the points used, "parts": [{"k": "r"|"s", "ix": [...], "c": [(lon, lat)], "cut": [...]}],
    "aborted": bool}. An "r" part is drawn on the roads (cut[i] is where point ix[i] sits in c); an "s" part is a straight
    line through the measured points ix[0]..ix[-1] (all of them). Never raises on bad numbers."""
    p = dict(PARAMS, **(params or {}))
    n = len(pts)
    out = {"hop_m": [], "hops": [], "kept": [], "parts": [], "aborted": False}
    if n < 2:
        return out
    t_end = time.monotonic() + deadline_s
    good = [_ok_pt(q) for q in pts]
    # the metres of every original hop, and which of them the trip counts
    om = [0.0] * (n - 1)
    oc = [0] * (n - 1)
    for i in range(n - 1):
        if good[i] and good[i + 1]:
            om[i] = metres(pts[i][1], pts[i][0], pts[i + 1][1], pts[i + 1][0])
        oc[i] = 1 if (len(pts[i]) < 5 or pts[i][4]) else 0
    # the points kept (a point nearer than min_step_m to the last kept one is skipped; the last point always counts)
    kept, last = [], None
    for i in range(n):
        if not good[i]:
            kept.append(i)
            last = None
            continue
        if last is not None and metres(pts[last][1], pts[last][0], pts[i][1], pts[i][0]) < p["min_step_m"]:
            if i == n - 1:
                kept[-1] = i
                last = i
            continue
        kept.append(i)
        last = i
    m = len(kept)
    out["kept"] = kept
    hops = []
    for h in range(m - 1):
        a, b = kept[h], kept[h + 1]
        tot = sum(om[a:b])
        cnt = sum(d for d, c in zip(om[a:b], oc[a:b]) if c)
        hops.append([cnt, tot, None])
    out["hops"] = hops
    out["hop_m"] = [None] * len(hops)
    sig = [_sigma(pts[i][3] if len(pts[i]) > 3 else None, p) for i in kept]
    cands = []
    for j, i in enumerate(kept):
        if not good[i]:
            cands.append([])
            continue
        if time.monotonic() > t_end or (cancel is not None and cancel()):
            out["aborted"] = True
            cands.append([])
            continue
        r = _clamp(p["radius_k"] * sig[j], p["radius_min"], p["radius_max"])
        cands.append(graph.near(pts[i][0], pts[i][1], r, p["k"]))

    chains = []                              # (first kept index, last kept index, chosen candidate per kept point, route lengths)
    layer = None                             # {"j0", "score": [...], "back": [[prev index per state] per layer]}

    def emis(c, j):
        return -0.5 * (c.dist / sig[j]) ** 2

    def close(layer_):
        if layer_ is None:
            return
        j1 = layer_["j0"] + len(layer_["back"]) - 1
        sc = layer_["score"]
        s = max(range(len(sc)), key=lambda q: sc[q])
        sel = [s]
        for back in reversed(layer_["back"][1:]):
            s = back[s]
            sel.append(s)
        sel.reverse()
        chains.append((layer_["j0"], j1, sel))

    for j in range(m):
        if out["aborted"] or time.monotonic() > t_end or (cancel is not None and cancel()):
            out["aborted"] = True
            close(layer)
            layer = None
            break
        cs = cands[j]
        if not cs:
            close(layer)
            layer = None
            continue
        if layer is None:
            layer = {"j0": j, "score": [emis(c, j) for c in cs], "back": [[None] * len(cs)], "cands": [cs]}
            continue
        prev_cs = layer["cands"][-1]
        a, b = kept[j - 1], kept[j]
        straight = metres(pts[a][1], pts[a][0], pts[b][1], pts[b][0])
        t0, t1 = pts[a][2], pts[b][2]
        dt_s = (t1 - t0) / 1000.0 if isinstance(t0, (int, float)) and isinstance(t1, (int, float)) and t1 > t0 else None
        bound = straight + _clamp(straight, p["bound_min"], p["bound_max"])
        beta = p["beta0"] + p["beta1"] * straight
        targets = {nd for c in cs for nd in graph.entry_nodes(c)}
        new = [None] * len(cs)
        back = [None] * len(cs)
        for ai, ca in enumerate(prev_cs):
            tree = graph.routes(ca, bound, p["max_settled"], targets)
            for bi, cb in enumerate(cs):
                route, _how = graph.cost(ca, cb, tree, p["slack_m"])
                if route is None or route > p["detour"] * straight + p["detour_add_m"]:
                    continue
                if dt_s is not None and route / dt_s > p["max_speed"]:
                    continue
                v = layer["score"][ai] - abs(route - straight) / beta + emis(cb, j)
                if new[bi] is None or v > new[bi]:
                    new[bi], back[bi] = v, ai
        if all(v is None for v in new):
            close(layer)                    # nothing connects these two points: the chain ends, a new one starts here
            layer = {"j0": j, "score": [emis(c, j) for c in cs], "back": [[None] * len(cs)], "cands": [cs]}
            continue
        # states no route reached cannot continue the chain
        layer["score"] = [v if v is not None else -1e18 for v in new]
        layer["back"].append([b if b is not None else 0 for b in back])
        layer["cands"].append(cs)
    close(layer)

    # ---- the polylines of the chains that are long enough
    trusted = []                             # (first kept, last kept, coords, cut, route lengths)
    for j0, j1, sel in chains:
        if j1 - j0 + 1 < p["min_chain"]:
            continue
        coords, cut, routes = [], [], []
        ok = True
        for j in range(j0, j1):
            if time.monotonic() > t_end or (cancel is not None and cancel()):
                out["aborted"] = True
                ok = False
                break
            ca, cb = cands[j][sel[j - j0]], cands[j + 1][sel[j + 1 - j0]]
            a, b = kept[j], kept[j + 1]
            straight = metres(pts[a][1], pts[a][0], pts[b][1], pts[b][0])
            bound = straight + _clamp(straight, p["bound_min"], p["bound_max"])
            tree = graph.routes(ca, bound, p["max_settled"], graph.entry_nodes(cb))
            ln, line = graph.path(ca, cb, tree, p["slack_m"])
            if ln is None or len(line) < 2:
                ok = False
                break
            if not coords:
                cut.append(0)
                coords += line
            else:
                coords += line[1:] if _same(coords[-1], line[0]) else line
            cut.append(len(coords) - 1)
            routes.append(ln)
        if ok:
            coords, cut = _despur(coords, cut, p["spur_m"])
            routes = [_length(coords[cut[k]:cut[k + 1] + 1]) for k in range(len(cut) - 1)]
            trusted.append((j0, j1, coords, cut, routes))
    for j0, j1, _c, _cut, routes in trusted:
        for k, ln in enumerate(routes):
            out["hop_m"][j0 + k] = ln
            out["hops"][j0 + k][2] = ln

    # ---- parts: the chains drawn on the roads, and the straight pieces between them
    def straight_part(i_from, i_to):
        ix = list(range(i_from, i_to + 1))
        return {"k": "s", "ix": [kk for kk in ix if kk == i_from or kk == i_to], "c": [(pts[kk][0], pts[kk][1]) for kk in ix if good[kk]]}

    parts, cur = [], 0                       # cur: the first point (index of pts) the next straight piece starts at
    for j0, j1, coords, cut, _routes in trusted:
        a, b = kept[j0], kept[j1]
        if a > cur:
            parts.append(straight_part(cur, a))
        parts.append({"k": "r", "ix": [kept[j] for j in range(j0, j1 + 1)], "c": coords, "cut": cut})
        cur = b
    if cur < n - 1:
        parts.append(straight_part(cur, n - 1))
    out["parts"] = [q for q in parts if len(q["c"]) >= 2]
    return out


def _same(a, b):
    return abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9


def _length(line):
    return sum(metres(u[1], u[0], v[1], v[0]) for u, v in zip(line, line[1:]))


def _despur(coords, cut, spur_m):
    """A noisy point near a crossing may be placed on the crossing street, which makes the line go a few metres into the side
    street and come back to the same junction. Such a stub (junction, place, junction again, no longer than spur_m) is cut
    out; the point that sat on it now sits on the junction. Returns the new (coords, cut)."""
    out, where = [], []
    for pt in coords:
        out.append(pt)
        where.append(len(out) - 1)
        while len(out) >= 3 and _same(out[-1], out[-3]) and metres(out[-2][1], out[-2][0], out[-1][1], out[-1][0]) <= spur_m:
            del out[-2:]
            for k in range(len(where) - 1, -1, -1):         # the stub's own points now sit on the junction
                if where[k] < len(out):
                    break
                where[k] = len(out) - 1
    return out, [where[c] for c in cut]


def match_trip(graph, trip, params=None, cancel=None, deadline_s=20.0):
    """The match of one trip (one run per "rec" segment, never across a gap): {"v", "parts", "hops", "aborted", "summary"}.
    The parts carry "seg", the number of the segment in trip["segments"]."""
    t_end = time.monotonic() + deadline_s
    parts, hops, aborted = [], [], False
    for si, seg in enumerate(trip.get("segments") or ()):
        if not isinstance(seg, dict) or seg.get("kind") != "rec":
            continue
        coords = seg.get("coords") or ()
        if len(coords) < 2:
            continue
        ts, acc, cnt = seg.get("ts") or (), seg.get("acc") or (), seg.get("cnt") or ()
        pts = [(c[0], c[1], ts[i] if i < len(ts) else None, acc[i] if i < len(acc) else None, cnt[i] if i < len(cnt) else 1)
               for i, c in enumerate(coords)]
        left = t_end - time.monotonic()
        if left <= 0:
            aborted = True
            # the rest of the trip stays straight
            r = {"parts": [{"k": "s", "ix": [0, len(pts) - 1], "c": [(q[0], q[1]) for q in pts]}], "hops": [], "aborted": True}
            for i in range(len(pts) - 1):
                r["hops"].append([metres(pts[i][1], pts[i][0], pts[i + 1][1], pts[i + 1][0]) * (1 if pts[i][4] else 0),
                                  metres(pts[i][1], pts[i][0], pts[i + 1][1], pts[i + 1][0]), None])
        else:
            r = match_points(graph, pts, params, cancel, left)
        aborted = aborted or r["aborted"]
        for q in r["parts"]:
            q["seg"] = si
            parts.append(q)
        hops += r["hops"]
    m = {"v": MATCH_V, "parts": parts, "hops": hops, "aborted": aborted}
    m["summary"] = summary(trip, m, params)
    return m


def summary(trip, match, params=None):
    """{"straight_m", "road_m", "share", "grade"} of a match. grade: "road" (>= 0.9 of the counted distance is on a road),
    "partly" (0.5 to 0.9) or "none" (below 0.5: no road length is shown)."""
    p = dict(PARAMS, **(params or {}))
    straight = road = trusted = 0.0
    for cnt, tot, route in match.get("hops") or ():
        straight += cnt
        if route is not None and tot > 0:
            road += route * (cnt / tot)
            trusted += cnt
        else:
            road += cnt
    share = trusted / straight if straight > 0 else 0.0
    grade = "road" if share >= p["grade_road"] else "partly" if share >= p["grade_partly"] else "none"
    return {"straight_m": round(straight, 1), "road_m": round(road, 1), "share": round(share, 3), "grade": grade}


def trip_key(trip, params=None):
    """A short key of a trip's points and times (and of the parameters): a changed trip or a changed tuning is a new key."""
    h = hashlib.sha1()
    h.update(f"{MATCH_V}|{json.dumps(dict(PARAMS, **(params or {})), sort_keys=True)}".encode())
    for seg in trip.get("segments") or ():
        if not isinstance(seg, dict) or seg.get("kind") != "rec":
            continue
        h.update(b"|rec")
        h.update(json.dumps([[round(c[0], 6), round(c[1], 6)] for c in seg.get("coords") or ()], separators=(",", ":")).encode())
        h.update(json.dumps(list(seg.get("ts") or ()), separators=(",", ":")).encode())
        h.update(json.dumps([None if a is None else round(a) for a in seg.get("acc") or ()], separators=(",", ":")).encode())
        h.update(json.dumps(list(seg.get("cnt") or ()), separators=(",", ":")).encode())
    return h.hexdigest()[:24]


def _bearing(lon0, lat0, lon1, lat1):
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dl = math.radians(lon1 - lon0)
    y = math.sin(dl) * math.cos(p1)
    x = math.cos(p0) * math.sin(p1) - math.sin(p0) * math.cos(p1) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


class RoadPaths:
    """Where a vehicle was at a moment, along the matched roads of one trip: at(t_ms) -> (lat, lon, cog) or None (the moment is
    not inside a hop drawn on the roads; the caller keeps its own straight estimate then)."""

    def __init__(self, trip, match):
        self.t0, self.t1 = trip.get("t0", 0), trip.get("t1", 0)
        self._segs = trip.get("segments") or []
        self._runs = []
        for q in (match or {}).get("parts") or ():
            if q.get("k") != "r":
                continue
            si = q.get("seg")
            if not isinstance(si, int) or not 0 <= si < len(self._segs):
                continue
            ts = self._segs[si].get("ts") or ()
            ix = q.get("ix") or ()
            try:
                tsx = [ts[i] for i in ix]
            except (IndexError, TypeError):
                continue
            if len(tsx) >= 2 and all(isinstance(t, (int, float)) for t in tsx) and tsx == sorted(tsx):
                self._runs.append((tsx[0], tsx[-1], q, tsx))
        self._runs.sort(key=lambda r: r[0])
        self._starts = [r[0] for r in self._runs]
        self._cache = {}

    def at(self, t_ms):
        k = bisect.bisect_right(self._starts, t_ms) - 1
        if k < 0:
            return None
        t_a, t_b, q, tsx = self._runs[k]
        if t_ms > t_b:
            return None
        h = min(max(0, bisect.bisect_right(tsx, t_ms) - 1), len(tsx) - 2)
        span = tsx[h + 1] - tsx[h]
        f = (t_ms - tsx[h]) / span if span > 0 else 0.0
        f = _clamp(f, 0.0, 1.0)
        key = (id(q), h)
        info = self._cache.get(key)
        if info is None:
            c, cut = q["c"], q["cut"]
            line = c[cut[h]:cut[h + 1] + 1]
            cum = [0.0]
            for u, v in zip(line, line[1:]):
                cum.append(cum[-1] + metres(u[1], u[0], v[1], v[0]))
            if len(self._cache) > 4000:
                self._cache.clear()
            info = self._cache[key] = (line, cum)
        line, cum = info
        if len(line) < 2:
            return None
        want = f * cum[-1]
        i = min(len(line) - 2, max(0, bisect.bisect_right(cum, want) - 1))
        seg = cum[i + 1] - cum[i]
        g = (want - cum[i]) / seg if seg > 0 else 0.0
        lon = line[i][0] + g * (line[i + 1][0] - line[i][0])
        lat = line[i][1] + g * (line[i + 1][1] - line[i][1])
        return lat, lon, _bearing(line[i][0], line[i][1], line[i + 1][0], line[i + 1][1])


class PathSet:
    """The RoadPaths of every matched trip of one vehicle's day."""

    def __init__(self, items=()):
        self._items = sorted((RoadPaths(t, m) for t, m in items), key=lambda r: r.t0)
        self._starts = [r.t0 for r in self._items]

    def __len__(self):
        return len(self._items)

    def at(self, t_ms):
        k = bisect.bisect_right(self._starts, t_ms) - 1
        if k < 0:
            return None
        r = self._items[k]
        return r.at(t_ms) if t_ms <= r.t1 else None
