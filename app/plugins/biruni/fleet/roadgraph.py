"""A small road network built in memory from OpenStreetMap ways. Pure Python, no Qt, no files.

The ways come from an Overpass answer (`out body geom`): for each way an id, the ids of its nodes, their coordinates and a few
tags. parse_overpass() checks every number of that answer (it is data from the internet) and build() makes the graph the map
matcher walks on: junctions, edges that keep their geometry, a grid index of 120 m cells over the segments, and a bounded
Dijkstra from a place on an edge. Nothing here is written anywhere; the caller decides how long the graph lives.

All ground distances are in metres on a local flat plane around the graph's own centre (the error is far below a GPS fix over
the areas allowed here); the lengths of the edges are measured on the sphere, segment by segment.
"""
import bisect
import heapq
import json
import math
from collections import namedtuple

R_EARTH = 6371008.8
KY = R_EARTH * math.pi / 180.0          # metres per degree of latitude
CELL_M = 120.0
SEG_BITS = 11                           # a way has at most 2,000 vertices, so a segment number fits in 11 bits

ALLOW = frozenset(("motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
                   "service", "track", "road", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"))
MAIN = frozenset(("motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link", "primary_link",
                  "secondary_link", "tertiary_link"))
CAPS = {"ways": 60_000, "vertices": 1_500_000, "per_way": 2_000, "elements": 400_000, "margin_deg": 0.02}

Cand = namedtuple("Cand", "edge off dist lon lat")


class RoadDataError(ValueError):
    """The road data is damaged, hostile or too large. kind: "bad" or "too_big"."""

    def __init__(self, text, kind="bad"):
        super().__init__(text)
        self.kind = kind


class Cancelled(Exception):
    pass


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _coord(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        return None
    return float(v)


def oneway_code(tags, highway=""):
    """"F": only the way the line is drawn, "T": only the opposite way, "B": both ways."""
    tags = tags if isinstance(tags, dict) else {}
    v = str(tags.get("oneway", "")).strip().lower()
    if v in ("yes", "true", "1"):
        return "F"
    if v in ("-1", "reverse"):
        return "T"
    if v in ("no", "false", "0"):
        return "B"
    if str(tags.get("junction", "")).lower() == "roundabout" or highway in ("motorway", "motorway_link"):
        return "F"
    return "B"


def _denied(tags):
    """A way closed to motor vehicles."""
    def v(k):
        return str(tags.get(k, "")).strip().lower()

    if v("motor_vehicle") == "yes":
        return False
    return v("motor_vehicle") == "no" or v("vehicle") == "no" or v("access") == "no"


def parse_overpass(body, box, caps=CAPS):
    """The ways of an Overpass JSON answer as [(id, node_ids, lons, lats, oneway, highway)], or RoadDataError.

    box is (south, west, north, east) of the request. A real answer holds whole ways, so a way may reach far outside the box:
    its far end is cut off (one vertex beyond the box is kept on each side); a way with no vertex near the box at all is a
    sign of a damaged or hostile answer."""
    try:
        doc = json.loads(body)
    except (ValueError, TypeError, RecursionError):
        raise RoadDataError("not JSON") from None
    if not isinstance(doc, dict):
        raise RoadDataError("not an object")
    remark = doc.get("remark")
    if isinstance(remark, str) and "runtime error" in remark.lower():
        raise RoadDataError("the server stopped before it finished", kind="timeout")
    els = doc.get("elements")
    if not isinstance(els, list):
        raise RoadDataError("no elements")
    if len(els) > caps["elements"]:
        raise RoadDataError("too many elements", kind="too_big")
    s, w, n, e = box
    m = caps["margin_deg"]
    ways, verts, seen, far = [], 0, set(), 0
    for el in els:
        if not isinstance(el, dict) or el.get("type") != "way":
            continue
        wid = _int(el.get("id"))
        tags = el.get("tags")
        if wid is None or wid < 0 or not isinstance(tags, dict):
            raise RoadDataError("a way without a usable id or tags")
        hw = tags.get("highway")
        if not isinstance(hw, str) or hw not in ALLOW or wid in seen or _denied(tags):
            continue
        geo, nodes = el.get("geometry"), el.get("nodes")
        if not isinstance(geo, list) or not isinstance(nodes, list) or len(geo) != len(nodes):
            raise RoadDataError("a way without matching nodes and geometry")
        if len(geo) > caps["per_way"]:
            raise RoadDataError("a way with too many vertices")
        if len(geo) < 2:
            continue
        lons, lats, ids, inside = [], [], [], []
        for g, nid in zip(geo, nodes):
            nid = _int(nid)
            if nid is None or not isinstance(g, dict):
                raise RoadDataError("a damaged vertex")
            lat, lon = _coord(g.get("lat"), -90.0, 90.0), _coord(g.get("lon"), -180.0, 180.0)
            if lat is None or lon is None:
                raise RoadDataError("a damaged coordinate")
            inside.append(s - m <= lat <= n + m and w - m <= lon <= e + m)
            lons.append(lon)
            lats.append(lat)
            ids.append(nid)
        if not any(inside):
            far += 1        # a long road can cross the box without a vertex in it: leave that road, not the answer
            continue
        a = max(0, inside.index(True) - 1)
        b = min(len(inside) - 1, len(inside) - 1 - inside[::-1].index(True) + 1)
        if b - a < 1:
            continue
        lons, lats, ids = lons[a:b + 1], lats[a:b + 1], ids[a:b + 1]
        verts += len(ids)
        if len(ways) + 1 > caps["ways"] or verts > caps["vertices"]:
            raise RoadDataError("too much road data", kind="too_big")
        seen.add(wid)
        ways.append((wid, tuple(ids), lons, lats, oneway_code(tags, hw), hw))
    if far and not ways:
        raise RoadDataError("a way outside the requested area")
    return ways


class RoadGraph:
    """Junctions, edges with geometry, a segment grid. Build it with build()."""

    def __init__(self):
        self.lat0 = self.lon0 = 0.0
        self.kx = KY
        self.e_from, self.e_to, self.e_len, self.e_dir, self.e_way, self.e_cls = [], [], [], [], [], []
        self.e_x, self.e_y, self.e_cum, self.e_lon, self.e_lat = [], [], [], [], []
        self.adj = {}                   # node -> [(edge, sign, other node, length)] of the legal ways out of it
        self.grid = {}                  # (cx, cy) -> [edge << SEG_BITS | segment]
        self.n_ways = 0
        self.n_nodes = 0

    @property
    def n_edges(self):
        return len(self.e_from)

    def xy(self, lon, lat):
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * KY

    # ---- looking for the nearest roads
    def near(self, lon, lat, radius_m, k=6):
        """The nearest places on up to k different edges within radius_m of a point, nearest first."""
        if (isinstance(lon, bool) or isinstance(lat, bool) or not isinstance(lon, (int, float)) or not isinstance(lat, (int, float))
                or not isinstance(radius_m, (int, float)) or not math.isfinite(lon + lat + radius_m) or not 0 < radius_m <= 5000 or not self.grid):
            return []
        x, y = self.xy(lon, lat)
        if not (abs(x) < 1e8 and abs(y) < 1e8):
            return []
        c0x, c1x = int((x - radius_m) // CELL_M), int((x + radius_m) // CELL_M)
        c0y, c1y = int((y - radius_m) // CELL_M), int((y + radius_m) // CELL_M)
        if (c1x - c0x + 1) * (c1y - c0y + 1) > 400:
            return []
        seen = set()
        best = {}
        grid, ex, ey = self.grid, self.e_x, self.e_y
        r2 = radius_m * radius_m
        mask = (1 << SEG_BITS) - 1
        for cx in range(c0x, c1x + 1):
            for cy in range(c0y, c1y + 1):
                for v in grid.get((cx, cy), ()):
                    if v in seen:
                        continue
                    seen.add(v)
                    e, sg = v >> SEG_BITS, v & mask
                    xs, ys = ex[e], ey[e]
                    ax, ay, bx, by = xs[sg], ys[sg], xs[sg + 1], ys[sg + 1]
                    dx, dy = bx - ax, by - ay
                    ll = dx * dx + dy * dy
                    t = ((x - ax) * dx + (y - ay) * dy) / ll if ll > 0 else 0.0
                    t = 0.0 if t < 0 else 1.0 if t > 1 else t
                    px, py = ax + t * dx - x, ay + t * dy - y
                    d2 = px * px + py * py
                    if d2 <= r2 and (e not in best or d2 < best[e][0]):
                        best[e] = (d2, sg, t)
        out = []
        for e, (d2, sg, t) in sorted(best.items(), key=lambda kv: kv[1][0])[:k]:
            cum = self.e_cum[e]
            seglen = cum[sg + 1] - cum[sg]
            lo, la = self.e_lon[e], self.e_lat[e]
            out.append(Cand(e, cum[sg] + t * seglen, math.sqrt(d2), lo[sg] + t * (lo[sg + 1] - lo[sg]), la[sg] + t * (la[sg + 1] - la[sg])))
        return out

    # ---- routes
    def entry_nodes(self, c):
        """The junctions through which a place on an edge can be entered."""
        d = self.e_dir[c.edge]
        out = []
        if d in ("F", "B"):
            out.append(self.e_from[c.edge])
        if d in ("T", "B"):
            out.append(self.e_to[c.edge])
        return out

    def routes(self, c, bound_m, max_settled=4000, targets=None):
        """A bounded Dijkstra from a place on an edge, leaving by the ends the edge's direction allows.
        Returns {"dist": {node: metres}, "prev": {node: (previous node or None, edge, sign)}}. It stops at bound_m, after
        max_settled nodes, or as soon as every node of `targets` is settled."""
        e = c.edge
        d = self.e_dir[e]
        length = self.e_len[e]
        best, prev, heap, done = {}, {}, [], {}
        if d in ("F", "B"):
            n = self.e_to[e]
            dd = max(0.0, length - c.off)
            best[n] = dd
            prev[n] = (None, e, 1)
            heap.append((dd, n))
        if d in ("T", "B"):
            n = self.e_from[e]
            dd = max(0.0, c.off)
            if n not in best or dd < best[n]:
                best[n] = dd
                prev[n] = (None, e, -1)
                heap.append((dd, n))
        heapq.heapify(heap)
        need = set(targets) if targets else None
        adj, settled = self.adj, 0
        while heap:
            dd, n = heapq.heappop(heap)
            if n in done:
                continue
            if dd > bound_m:
                break
            done[n] = dd
            settled += 1
            if need is not None:
                need.discard(n)
                if not need:
                    break
            if settled >= max_settled:
                break
            for ed, sign, other, ln in adj.get(n, ()):
                nd = dd + ln
                if nd <= bound_m and other not in done and (other not in best or nd < best[other]):
                    best[other] = nd
                    prev[other] = (n, ed, sign)
                    heapq.heappush(heap, (nd, other))
        return {"dist": done, "prev": prev}

    def _same_edge(self, a, b, slack_m):
        d = b.off - a.off
        dr = self.e_dir[a.edge]
        if dr == "B" or (dr == "F" and d >= -slack_m) or (dr == "T" and d <= slack_m):
            return abs(d)
        return None

    def cost(self, a, b, tree, slack_m=15.0):
        """The length of the shortest legal way from place a to place b, or None. (length, how)."""
        best, how = None, None
        if a.edge == b.edge:
            v = self._same_edge(a, b, slack_m)
            if v is not None:
                best, how = v, ("same",)
        eb, dist = b.edge, tree["dist"]
        dr = self.e_dir[eb]
        if dr in ("F", "B"):
            n = self.e_from[eb]
            if n in dist:
                v = dist[n] + b.off
                if best is None or v < best:
                    best, how = v, ("via", n, 1)
        if dr in ("T", "B"):
            n = self.e_to[eb]
            if n in dist:
                v = dist[n] + max(0.0, self.e_len[eb] - b.off)
                if best is None or v < best:
                    best, how = v, ("via", n, -1)
        return (best, how) if best is not None else (None, None)

    def _sub(self, e, o0, o1):
        """The points of edge e from offset o0 to offset o1 (either order), as [(lon, lat)]."""
        cum, lo, la = self.e_cum[e], self.e_lon[e], self.e_lat[e]
        last = len(cum) - 1
        o0, o1 = max(0.0, min(cum[-1], o0)), max(0.0, min(cum[-1], o1))

        def at(o):
            k = min(last - 1, max(0, bisect.bisect_right(cum, o) - 1))
            seg = cum[k + 1] - cum[k]
            t = (o - cum[k]) / seg if seg > 0 else 0.0
            return lo[k] + t * (lo[k + 1] - lo[k]), la[k] + t * (la[k + 1] - la[k])

        pts = [at(o0)]
        if o0 <= o1:
            i0, i1 = bisect.bisect_right(cum, o0), bisect.bisect_left(cum, o1)
            pts += [(lo[i], la[i]) for i in range(i0, i1)]
        else:
            i0, i1 = bisect.bisect_left(cum, o0) - 1, bisect.bisect_right(cum, o1)
            pts += [(lo[i], la[i]) for i in range(i0, i1 - 1, -1)]
        pts.append(at(o1))
        return pts

    def path(self, a, b, tree, slack_m=15.0):
        """(length in metres, [(lon, lat)]) of the shortest legal way from a to b found in `tree`, or (None, [])."""
        length, how = self.cost(a, b, tree, slack_m)
        if how is None:
            return None, []
        if how[0] == "same":
            return length, _dedupe(self._sub(a.edge, a.off, b.off))
        _v, node, sign_in = how
        chain = []                          # (edge, sign) from the end back to the seed
        prev, n, guard = tree["prev"], node, 0
        seed_sign = 1
        while guard < 100_000:
            guard += 1
            p, ed, sg = prev[n]
            if p is None:
                seed_sign = sg
                break
            chain.append((ed, sg))
            n = p
        chain.reverse()
        pts = self._sub(a.edge, a.off, self.e_len[a.edge] if seed_sign == 1 else 0.0)
        for ed, sg in chain:
            seg = self._sub(ed, 0.0, self.e_len[ed]) if sg == 1 else self._sub(ed, self.e_len[ed], 0.0)
            pts += seg
        eb = b.edge
        pts += self._sub(eb, 0.0, b.off) if sign_in == 1 else self._sub(eb, self.e_len[eb], b.off)
        return length, _dedupe(pts)


def _dedupe(pts):
    out = []
    for p in pts:
        if not out or abs(out[-1][0] - p[0]) > 1e-9 or abs(out[-1][1] - p[1]) > 1e-9:
            out.append(p)
    return out


def build(ways, cancel=None):
    """The RoadGraph of a list of ways (as parse_overpass makes them)."""
    g = RoadGraph()
    ways = list(ways)
    if not ways:
        return g
    lo_lat = min(min(w[3]) for w in ways)
    hi_lat = max(max(w[3]) for w in ways)
    lo_lon = min(min(w[2]) for w in ways)
    hi_lon = max(max(w[2]) for w in ways)
    g.lat0, g.lon0 = (lo_lat + hi_lat) / 2.0, (lo_lon + hi_lon) / 2.0
    g.kx = KY * math.cos(math.radians(g.lat0))
    uses = {}
    for w in ways:
        for nid in w[1]:
            uses[nid] = uses.get(nid, 0) + 1
    node_ix = {}
    kx, lon0, lat0 = g.kx, g.lon0, g.lat0
    rad = math.pi / 180.0
    for wi, (wid, ids, lons, lats, one, cls) in enumerate(ways):
        if cancel is not None and wi % 1000 == 0 and cancel():
            raise Cancelled()
        last = len(ids) - 1
        start = 0
        for i in range(1, last + 1):
            if i != last and uses[ids[i]] < 2:
                continue
            seg = range(start, i + 1)
            xs, ys, lo, la, cum = [], [], [], [], [0.0]
            for j in seg:
                if lo and lons[j] == lo[-1] and lats[j] == la[-1]:
                    continue                    # the same place twice in a row
                if lo:
                    dl = (lons[j] - lo[-1]) * math.cos((lats[j] + la[-1]) * 0.5 * rad)
                    cum.append(cum[-1] + KY * math.hypot(dl, lats[j] - la[-1]))
                lo.append(lons[j])
                la.append(lats[j])
                xs.append((lons[j] - lon0) * kx)
                ys.append((lats[j] - lat0) * KY)
            a_id, b_id = ids[start], ids[i]
            start = i
            if len(lo) < 2 or cum[-1] <= 0.0 or len(lo) > (1 << SEG_BITS) - 1:
                continue
            na = node_ix.setdefault(a_id, len(node_ix))
            nb = node_ix.setdefault(b_id, len(node_ix))
            e = len(g.e_from)
            g.e_from.append(na)
            g.e_to.append(nb)
            g.e_len.append(cum[-1])
            g.e_dir.append(one)
            g.e_way.append(wid)
            g.e_cls.append(cls)
            g.e_x.append(xs)
            g.e_y.append(ys)
            g.e_cum.append(cum)
            g.e_lon.append(lo)
            g.e_lat.append(la)
            if one in ("F", "B"):
                g.adj.setdefault(na, []).append((e, 1, nb, cum[-1]))
            if one in ("T", "B"):
                g.adj.setdefault(nb, []).append((e, -1, na, cum[-1]))
            _index(g.grid, e, xs, ys)
    g.n_ways, g.n_nodes = len(ways), len(node_ix)
    return g


def _index(grid, e, xs, ys):
    """Put every segment of an edge into every 120 m cell it touches."""
    cell = CELL_M
    for k in range(len(xs) - 1):
        ax, ay, bx, by = xs[k], ys[k], xs[k + 1], ys[k + 1]
        v = (e << SEG_BITS) | k
        cx0, cx1 = int(min(ax, bx) // cell), int(max(ax, bx) // cell)
        if cx0 == cx1:
            for cy in range(int(min(ay, by) // cell), int(max(ay, by) // cell) + 1):
                grid.setdefault((cx0, cy), []).append(v)
            continue
        dx = bx - ax
        for cx in range(cx0, cx1 + 1):
            xa, xb = max(min(ax, bx), cx * cell), min(max(ax, bx), (cx + 1) * cell)
            ya, yb = ay + (xa - ax) / dx * (by - ay), ay + (xb - ax) / dx * (by - ay)
            for cy in range(int(min(ya, yb) // cell), int(max(ya, yb) // cell) + 1):
                grid.setdefault((cx, cy), []).append(v)
