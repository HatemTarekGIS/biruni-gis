"""Shapes: comparing, joining two people's edits vertex by vertex, and lifting a copy's shape into the main
layer's terms. Pure Python on ISO WKB.

``merge`` is ``team/merge.py:merge_geometry_nodes`` ported without change of behaviour; only the names changed:
the room's "theirs" (what the file holds) is ``ours`` here, and the room's "mine" (the change that arrives) is
``theirs``."""
import bisect
import math
from dataclasses import dataclass
from difflib import SequenceMatcher

from . import wkb
from .wkb import Geom

_SINGLE = {wkb.MULTIPOINT: wkb.POINT, wkb.MULTILINESTRING: wkb.LINESTRING, wkb.MULTIPOLYGON: wkb.POLYGON}
_MULTI = {v: k for k, v in _SINGLE.items()}


@dataclass
class ShapeMerge:
    wkb: object                   # the result; ours when the two edits cannot be joined
    ok: bool
    corners: tuple = ()           # single points both sides moved: ({"base", "ours", "theirs"}, ...)
    why: str = ""                 # "" | "curves" | "structure" | "points" | "invalid" | "corners" | "unreadable"


@dataclass
class Graft:
    wkb: object                   # the copy's shape in the main layer's terms
    changed: bool
    arcs_lost: bool = False
    heights_lost: bool = False    # a moved or new point has height (or measure) 0 because the copy has none
    moved_max: float = 0.0        # in the main layer's units
    extra: bool = False           # the copy holds heights the layer (or what was sent) cannot take


class ConvertError(Exception):
    """``to_main`` could not convert a point."""


def _read(data):
    """Geom or None (no shape, or an empty one)."""
    if data is None or not len(data):
        return None
    g = wkb.read(data)
    return None if g.empty() else g


def part_count(data):
    g = _read(data)
    if g is None:
        return 0
    return len(g.kids) if g.type in (wkb.MULTIPOINT, wkb.MULTILINESTRING, wkb.MULTIPOLYGON, wkb.MULTICURVE,
                                     wkb.MULTISURFACE, wkb.COLLECTION) else 1


def curved(data):
    g = _read(data)
    return g is not None and g.curved()


def family(data):
    """"point", "line", "polygon" or "" for no shape and collections."""
    g = _read(data)
    if g is None:
        return ""
    if g.type in (wkb.POINT, wkb.MULTIPOINT):
        return "point"
    if g.type in (wkb.LINESTRING, wkb.MULTILINESTRING, wkb.CIRCULARSTRING, wkb.COMPOUNDCURVE, wkb.MULTICURVE):
        return "line"
    if g.type in (wkb.POLYGON, wkb.MULTIPOLYGON, wkb.CURVEPOLYGON, wkb.MULTISURFACE):
        return "polygon"
    return ""


def fit_dims(data, z, m):
    """(``data`` with the layer's dimensions, True when that needed the user's word): a missing height or measure
    is filled with 0, one the layer has no place for is removed; either counts unless only zeros were removed."""
    g = _read(data)
    if g is None or (g.z, g.m) == (z, m):
        return data, False
    said = (z and not g.z) or (m and not g.m) or (g.z and not z and _nonzero_extra(g, 2)) \
        or (g.m and not m and _nonzero_extra(g, 2 + g.z))

    def point(p):
        out = list(p[:2])
        if z:
            out.append(p[2] if g.z else 0.0)
        if m:
            out.append(p[2 + g.z] if g.m else 0.0)
        return tuple(out)

    def walk(x):
        return Geom(x.type, z, m, [point(p) for p in x.pts], [[point(p) for p in r] for r in x.rings],
                    [walk(k) for k in x.kids])

    return wkb.write(walk(g)), bool(said)


# ---- the same shape ----------------------------------------------------------------------------------------------
def _close(a, b, tol, z, m):
    """A test of two points of geometries ``a`` and ``b`` (for their Z and M positions)."""
    xy, tz, tm = tol.xy, tol.z, tol.m
    za, zb = 2, 2
    ma, mb = 2 + a.z, 2 + b.z

    def close(p, q):
        if not (abs(p[0] - q[0]) <= xy and abs(p[1] - q[1]) <= xy):
            return p[0] != p[0] and q[0] != q[0]
        if z and a.z and not abs(p[za] - q[zb]) <= tz:
            return p[za] != p[za] and q[zb] != q[zb]
        if m and a.m and not abs(p[ma] - q[mb]) <= tm:
            return p[ma] != p[ma] and q[mb] != q[mb]
        return True

    return close


def _open_ring(pts):
    return pts[:-1] if len(pts) > 1 and pts[0][:2] == pts[-1][:2] else pts


def _same_ring(pa, pb, close):
    """Two rings without their closing points: any start, either direction."""
    n = len(pa)
    if n != len(pb):
        return False
    if not n:
        return True
    for start in range(n):
        if close(pa[0], pb[start]):
            for step in (1, -1):
                if all(close(pa[k], pb[(start + step * k) % n]) for k in range(1, n)):
                    return True
    return False


def _unordered(a, b, eq):
    if len(a) != len(b):
        return False
    left = list(range(len(b)))
    for i, item in enumerate(a):
        hit = i if i in left and eq(item, b[i]) else next((j for j in left if eq(item, b[j])), None)
        if hit is None:
            return False
        left.remove(hit)
    return True


def _same_geom(a, b, close):
    if a.type in _SINGLE or b.type in _SINGLE or a.type in (wkb.MULTICURVE, wkb.MULTISURFACE, wkb.COLLECTION):
        pa = a.kids if a.type not in (wkb.POINT, wkb.LINESTRING, wkb.POLYGON) else [a]
        pb = b.kids if b.type not in (wkb.POINT, wkb.LINESTRING, wkb.POLYGON) else [b]
        if a.type != b.type and _MULTI.get(a.type) != b.type and _MULTI.get(b.type) != a.type:
            return False
        return _unordered(pa, pb, lambda x, y: _same_geom(x, y, close))
    if a.type != b.type:
        return False
    if a.type == wkb.POLYGON:
        if len(a.rings) != len(b.rings):
            return False
        ra = [_open_ring(r) for r in a.rings]
        rb = [_open_ring(r) for r in b.rings]
        return not ra or (_same_ring(ra[0], rb[0], close)
                          and _unordered(ra[1:], rb[1:], lambda x, y: _same_ring(x, y, close)))
    if a.type in (wkb.POINT, wkb.LINESTRING, wkb.CIRCULARSTRING):
        return len(a.pts) == len(b.pts) and all(map(close, a.pts, b.pts))
    return len(a.kids) == len(b.kids) and all(_same_geom(x, y, close) for x, y in zip(a.kids, b.kids))


def same(a, b, tol, z=True, m=True):
    """True when the two WKB say the same shape within ``tol``: rings from any start and either way, parts and
    holes in any order, a single shape like a multi shape of one part. With ``z`` / ``m`` the heights / measures
    must be there on both sides or neither, and agree."""
    if a == b:
        return True
    ga, gb = _read(a), _read(b)
    if ga is None or gb is None:
        return ga is None and gb is None
    if (z and ga.z != gb.z) or (m and ga.m != gb.m):
        return False
    return _same_geom(ga, gb, _close(ga, gb, tol, z, m))


# ---- joining two sides' edits ------------------------------------------------------------------------------------
def _split_hunk(i1, i2, new):
    """1-to-1 point replacements become single-point runs, so independent corner moves join."""
    if i2 - i1 == len(new) and i2 - i1 > 1:
        return [(i1 + k, i1 + k + 1, [new[k]]) for k in range(len(new))]
    return [(i1, i2, new)]


def _hunks(base, other):
    out = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, base, other, autojunk=False).get_opcodes():
        if tag != "equal":
            out.extend(_split_hunk(i1, i2, other[j1:j2]))
    return out


def _touch(a, b):
    """Two runs of base points [i1, i2) (an insertion has i1 == i2) that cannot both be applied."""
    (a1, a2), (b1, b2) = a, b
    if a1 == a2 and b1 == b2:
        return a1 == b1
    if a1 == a2:
        return b1 < a1 < b2
    if b1 == b2:
        return a1 < b1 < a2
    return a1 < b2 and b1 < a2


def merge_sequence(base, ours, theirs):
    """(the points with both sides' runs applied, or None; [{"base", "ours", "theirs"} of single points both
    moved]). Where one point clashes, the result holds ours there."""
    ht, ho = _hunks(base, theirs), _hunks(base, ours)
    keep, corners, handled = [], [], set()
    at = {}
    for idx, h in enumerate(ht):
        at.setdefault((h[0], h[1]), idx)
    for h in ho:
        idx = at.get((h[0], h[1]))
        if idx is not None:
            other = ht[idx]
            handled.add(idx)
            if other[2] == h[2]:
                keep.append(h)
            elif h[1] - h[0] == 1 and len(h[2]) == 1 and len(other[2]) == 1:
                keep.append(h)
                corners.append({"base": base[h[0]], "ours": h[2][0], "theirs": other[2][0]})
            else:
                return None, []
            continue
        if any(_touch((h[0], h[1]), (k[0], k[1])) for k in ht):
            return None, []
        keep.append(h)
    keep.extend(k for idx, k in enumerate(ht) if idx not in handled)
    keep.sort(key=lambda h: (h[0], h[1]))
    out, i = [], 0
    for i1, i2, new in keep:
        out.extend(base[i:i1])
        out.extend(new)
        i = i2
    out.extend(base[i:])
    return out, corners


def _lists(g):
    """[[rings or lines as lists of points]] per part, or None for shapes that are not joined."""
    t = g.type
    if t == wkb.POINT:
        return [[list(g.pts)]]
    if t == wkb.LINESTRING:
        return [[list(g.pts)]]
    if t == wkb.POLYGON:
        return [[list(r) for r in g.rings]]
    if t == wkb.MULTIPOINT or t == wkb.MULTILINESTRING:
        return [[list(k.pts)] for k in g.kids]
    if t == wkb.MULTIPOLYGON:
        return [[list(r) for r in k.rings] for k in g.kids]
    return None


def _build(like, parts):
    t, z, m = like.type, like.z, like.m

    def geom(kind, part):
        if kind == wkb.POLYGON:
            return Geom(kind, z, m, rings=part, old25d=like.old25d)
        return Geom(kind, z, m, pts=part[0], old25d=like.old25d)

    if t in _SINGLE:
        return Geom(t, z, m, kids=[geom(_SINGLE[t], p) for p in parts], old25d=like.old25d)
    return geom(t, parts[0])


def merge(base, ours, theirs, valid=None):
    """Join both sides' edits of ``base``. Runs of points on different places are all applied; the same place,
    another number of parts or rings, arcs, or an invalid result where both inputs were valid: not joined, the
    result is ours (with the other points joined when only single corners clash). ``valid(wkb) -> bool`` judges a
    polygon (default: ``simple_valid``)."""
    if theirs == base or theirs == ours:
        return ShapeMerge(ours, True)
    if ours == base:
        return ShapeMerge(theirs, True)

    def fail(why):
        return ShapeMerge(ours, False, (), why)

    if base is None or ours is None or theirs is None:
        return fail("structure")
    try:
        gb, go, gt = wkb.read(base), wkb.read(ours), wkb.read(theirs)
    except ValueError:
        return fail("unreadable")
    if gb.curved() or go.curved() or gt.curved():
        return fail("curves")
    if not ((gb.type, gb.z, gb.m) == (go.type, go.z, go.m) == (gt.type, gt.z, gt.m)):
        return fail("structure")
    pb, po, pt = _lists(gb), _lists(go), _lists(gt)
    if pb is None or not pb:
        return fail("structure")
    layout = [len(p) for p in pb]
    if [len(p) for p in po] != layout or [len(p) for p in pt] != layout:
        return fail("structure")
    closed = gb.type in (wkb.POLYGON, wkb.MULTIPOLYGON)

    def ring(seq):
        return seq[:-1] if closed and len(seq) > 1 and seq[0] == seq[-1] else seq

    parts, corners = [], []
    for b_part, o_part, t_part in zip(pb, po, pt):
        rings = []
        for b, o, t in zip(b_part, o_part, t_part):
            merged, clashes = merge_sequence(ring(b), ring(o), ring(t))
            if merged is None:
                return fail("points")
            if not merged or (closed and len(merged) < 3):
                return fail("invalid")
            corners.extend(clashes)
            if closed:
                merged = merged + merged[:1]
            rings.append(merged)
        parts.append(rings)
    result = wkb.write(_build(gb, parts), legacy=True)
    if closed:
        check = valid or simple_valid
        if check(ours) and check(theirs) and not check(result):
            return fail("invalid")
    return ShapeMerge(result, not corners, tuple(corners), "corners" if corners else "")


# ---- validity, size, distance -------------------------------------------------------------------------------------
def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on(a, b, p):
    """p lies on the segment a-b (collinear already known)."""
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _meet(a, b, c, d):
    """0: apart, 1: touch at a point, 2: cross or overlap along a length."""
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return 2
    if d1 == 0 and d2 == 0:
        axis = 0 if abs(b[0] - a[0]) >= abs(b[1] - a[1]) else 1
        lo = max(min(a[axis], b[axis]), min(c[axis], d[axis]))
        hi = min(max(a[axis], b[axis]), max(c[axis], d[axis]))
        return 2 if hi > lo else 1 if hi == lo else 0
    if (d1 == 0 and _on(c, d, a)) or (d2 == 0 and _on(c, d, b)) or (d3 == 0 and _on(a, b, c)) \
            or (d4 == 0 and _on(a, b, d)):
        return 1
    return 0


def _inside(p, ring):
    """1 inside, 0 on the edge, -1 outside."""
    x, y, n, odd = p[0], p[1], len(ring), False
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        if _cross(a, b, p) == 0 and _on(a, b, p):
            return 0
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            odd = not odd
    return 1 if odd else -1


def _ring_area(ring):
    if len(ring) < 3:
        return 0.0
    x0, y0 = ring[0][0], ring[0][1]
    s = 0.0
    for i in range(1, len(ring) - 1):
        s += (ring[i][0] - x0) * (ring[i + 1][1] - y0) - (ring[i + 1][0] - x0) * (ring[i][1] - y0)
    return abs(s) / 2


def _polygons(g):
    if g.type == wkb.POLYGON:
        return [g.rings]
    if g.type == wkb.MULTIPOLYGON:
        return [k.rings for k in g.kids]
    return []


def simple_valid(data):
    """A plain validity test for polygons with straight edges, for when no engine test is given: no ring crosses
    or touches itself, no two rings cross or share an edge, holes are inside their shell, parts do not lie inside
    one another. Anything that is not such a polygon passes."""
    g = _read(data)
    if g is None:
        return True
    rings, parts = [], []
    for poly in _polygons(g):
        mine = []
        for r in poly:
            pts = []
            for p in r:
                if p[0] != p[0] or p[1] != p[1]:
                    return False
                if not pts or pts[-1] != (p[0], p[1]):
                    pts.append((p[0], p[1]))
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts.pop()
            if len(pts) < 3 or _ring_area(pts) == 0:
                return False
            mine.append(len(rings))
            rings.append(pts)
        parts.append(mine)
    segs = []
    for r, pts in enumerate(rings):
        n = len(pts)
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            segs.append((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]), r, i, a, b))
    segs.sort()
    touches = {}                             # (ring, ring) -> the points where they touch
    active = []
    for s in segs:
        x0, _x1, y0, y1, r, i, a, b = s
        active = [o for o in active if o[1] >= x0]
        for o in active:
            if o[2] > y1 or o[3] < y0:
                continue
            how = _meet(a, b, o[6], o[7])
            if not how:
                continue
            if how == 2:
                return False
            if o[4] == r:
                n = len(rings[r])
                if (i - o[5]) % n not in (1, n - 1):
                    return False
            else:
                c, d = o[6], o[7]
                p = next(p for p, u, v in ((a, c, d), (b, c, d), (c, a, b), (d, a, b))
                         if _cross(u, v, p) == 0 and _on(u, v, p))
                touches.setdefault((min(r, o[4]), max(r, o[4])), set()).add(p)
        active.append(s)

    for one, two in touches:                 # rings that touch must not cross there
        for x, y in ((one, two), (two, one)):
            ring = rings[x]
            sides = {_inside(p, rings[y]) for i, a in enumerate(ring)
                     for p in (a, ((a[0] + ring[(i + 1) % len(ring)][0]) / 2,
                                   (a[1] + ring[(i + 1) % len(ring)][1]) / 2))}
            if {1, -1} <= sides:
                return False

    def where(ring, other):
        for p in ring:
            side = _inside(p, other)
            if side:
                return side
        return 0

    for mine in parts:
        linked = {}                          # rings and touch points of one part must not close a loop

        def top(x):
            while linked.setdefault(x, x) != x:
                linked[x] = x = linked[linked[x]]
            return x

        edges = {(r, p) for pair, points in touches.items() if pair[0] in mine and pair[1] in mine
                 for p in points for r in pair}
        for r, p in edges:
            a, b = top(("ring", r)), top(("point", p))
            if a == b:
                return False                 # the inside of the polygon is cut in two
            linked[a] = b
        for h in mine[1:]:
            if where(rings[h], rings[mine[0]]) < 0:
                return False
    for i, a in enumerate(parts):
        for j, b in enumerate(parts):
            if i != j and where(rings[b[0]], rings[a[0]]) > 0 \
                    and not any(where(rings[b[0]], rings[h]) > 0 for h in a[1:]):
                return False
    return True


def measure(data):
    """The area of polygons, else the length of lines, else 0 (arcs by their control points)."""
    g = _read(data)
    if g is None:
        return 0.0

    def line(pts):
        return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))

    def walk(g):
        if g.type == wkb.POLYGON:
            areas = [_ring_area(_open_ring(r)) for r in g.rings]
            return (areas[0] - sum(areas[1:]), 0.0) if areas else (0.0, 0.0)
        if g.type == wkb.CURVEPOLYGON:
            areas = [_ring_area(_open_ring(list(k.vertices()))) for k in g.kids]
            return (areas[0] - sum(areas[1:]), 0.0) if areas else (0.0, 0.0)
        if g.type in (wkb.LINESTRING, wkb.CIRCULARSTRING):
            return 0.0, line(g.pts)
        got = [walk(k) for k in g.kids]
        return sum(a for a, _b in got), sum(b for _a, b in got)

    area, length = walk(g)
    return area or length


class _Near:
    """Nearest point of a fixed list, by x; ``take`` removes it (one to one)."""

    def __init__(self, pts):
        self.pts = pts
        self.order = sorted((i for i in range(len(pts)) if pts[i][0] == pts[i][0]), key=lambda i: pts[i][0])
        self.xs = [pts[i][0] for i in self.order]
        self.used = bytearray(len(pts))

    def find(self, x, y, radius, free=True, tie=None):
        best, best_key = None, None
        lo = bisect.bisect_left(self.xs, x - radius)
        for k in range(lo, len(self.order)):
            if self.xs[k] > x + radius:
                break
            i = self.order[k]
            if free and self.used[i]:
                continue
            p = self.pts[i]
            dx, dy = abs(p[0] - x), abs(p[1] - y)
            if dx > radius or dy > radius:
                continue
            key = (dx * dx + dy * dy, tie(i) if tie else 0, i)
            if best_key is None or key < best_key:
                best, best_key = i, key
        return best


def moved(a, b):
    """The largest distance from a point of either shape to the nearest point of the other."""
    ga, gb = _read(a), _read(b)
    if ga is None or gb is None:
        return 0.0
    pa = [(p[0], p[1]) for p in ga.vertices()]
    pb = [(p[0], p[1]) for p in gb.vertices()]
    worst = 0.0
    for one, two in ((pa, pb), (pb, pa)):
        if not two:
            continue
        near = _Near(two)
        have = set(two)
        for p in one:
            if p in have:
                continue
            k = bisect.bisect_left(near.xs, p[0])
            best = math.inf
            for step, start in ((1, k), (-1, k - 1)):
                j = start
                while 0 <= j < len(near.xs) and abs(near.xs[j] - p[0]) < best:
                    q = two[near.order[j]]
                    best = min(best, math.hypot(q[0] - p[0], q[1] - p[1]))
                    j += step
            if best != math.inf:
                worst = max(worst, best)
    return worst


# ---- lifting a copy's shape into the main layer's terms -------------------------------------------------------------
def _leaves(g):
    """The point lists of a geometry as (points, is a straight ring)."""
    if g.type == wkb.POLYGON:
        for r in g.rings:
            yield r, True
    elif g.type in (wkb.POINT, wkb.LINESTRING, wkb.CIRCULARSTRING):
        yield g.pts, False
    else:
        for k in g.kids:
            yield from _leaves(k)


def _flat(g):
    """(points without the closing points of straight rings, [(start, end, is a ring)])."""
    pts, spans = [], []
    for leaf, ring in _leaves(g):
        leaf = _open_ring(leaf) if ring else leaf
        spans.append((len(pts), len(pts) + len(leaf), ring))
        pts.extend(leaf)
    return pts, spans


def _radius(base, spans, to_main, tol, arcs=False):
    """How far a sent point may sit from the base point it was made from, in main units. A format may round (six
    decimals of a degree are centimetres), so it is wide, but never a fifth of the shortest edge: no point can
    be taken for its neighbour. ``arcs``: the image holds points the base never had, so it is tight."""
    edge, xs, ys = math.inf, [], []
    for a, b, ring in spans:
        n = b - a
        for i in range(n if ring else n - 1):
            p, q = base[a + i], base[a + (i + 1) % n]
            d = math.hypot(q[0] - p[0], q[1] - p[1])
            if d > 0:
                edge = min(edge, d)
        for p in base[a:b]:
            xs.append(p[0])
            ys.append(p[1])
    span = max(max(xs) - min(xs), max(ys) - min(ys)) if xs else 0.0
    wide = min(0.2 * edge, (1e-4 if arcs else 1e-2) * span)
    return wide if to_main else max(10 * tol.xy, wide)


def _converter(to_main):
    def convert(pts):
        xy = [(p[0], p[1]) for p in pts]
        if to_main is None or not xy:
            return xy
        try:
            out = [(float(p[0]), float(p[1])) for p in to_main(xy)]
        except Exception as e:  # noqa: BLE001 - whatever the engine raises
            raise ConvertError(str(e)) from None
        if len(out) != len(xy) or not all(math.isfinite(v) for p in out for v in p):
            raise ConvertError("the points cannot be converted")
        return out

    return convert


def _nonzero_extra(g, at):
    return any(p[at] == p[at] and p[at] != 0 for p in g.vertices())


def graft(image, theirs, base, to_main, tol):
    """The copy's shape ``theirs`` in the main layer's terms. ``image`` (the copy as written) and ``theirs`` are
    in the copy's system, ``base`` in the main layer's; ``to_main`` is None (same system) or a callable taking a
    list of (x, y) and returning as many. Every point that the copy did not change is the base point bit for bit,
    with its height and measure; only changed and new points are converted. ``tol`` is in the copy's units.
    Raises ConvertError when a point cannot be converted, ValueError for unreadable WKB."""
    gi, gt, gb = _read(image), _read(theirs), _read(base)
    if gt is None:
        return Graft(None, gi is not None)
    if gb is None or gi is None:            # nothing to graft on: the whole shape is new
        gb, gi = None, None
    convert = _converter(to_main)
    if gi is not None:
        z, m = gi.z and gt.z, gi.m and gt.m
        if _same_geom(gi, gt, _close(gi, gt, tol, z, m)):
            extra = any(t_has and not i_has and _nonzero_extra(gt, at)
                        and (not b_has or not _heights_agree(gi, gt, gb, at_b, at, convert, tol))
                        for t_has, i_has, b_has, at, at_b in
                        ((gt.z, gi.z, gb.z, 2, 2), (gt.m, gi.m, gb.m, 2 + gt.z, 2 + gb.z)))
            return Graft(base, False, extra=extra)
    out_z, out_m = (gb.z, gb.m) if gb is not None else (gt.z, gt.m)

    b_pts, b_spans = _flat(gb) if gb is not None else ([], [])
    i_pts, _i_spans = _flat(gi) if gi is not None else ([], [])
    t_pts, t_spans = _flat(gt)

    sigma = {}                              # image point -> base point
    if i_pts:
        conv = convert(i_pts)
        near = _Near(b_pts)
        radius = _radius(b_pts, b_spans, to_main, tol, gb.curved())
        single = len(i_pts) == 1 and len(b_pts) == 1
        for i, (x, y) in enumerate(conv):
            z = i_pts[i][2] if gi.z and gb.z else None
            tie = None if z is None else (lambda j, z=z: abs(b_pts[j][2] - z))
            j = 0 if single else near.find(x, y, radius, tie=tie)
            if j is not None:
                near.used[j] = 1
                sigma[i] = j
    src = _Near(i_pts)
    out, tokens, fresh = [None] * len(t_pts), [None] * len(t_pts), []
    heights_lost = extra = False
    for k, p in enumerate(t_pts):
        z = p[2] if gi is not None and gi.z and gt.z else None
        tie = None if z is None else (lambda i, z=z: abs(i_pts[i][2] - z))
        i = src.find(p[0], p[1], tol.xy, tie=tie) if i_pts else None
        if i is not None:
            src.used[i] = 1
        j = sigma.get(i)
        if j is None:
            fresh.append(k)
            continue
        b = b_pts[j]
        v = [b[0], b[1]]
        for has, t_has, i_has, at_t, at_b, at_i, t in ((gb.z, gt.z, gi.z, 2, 2, 2, tol.z),
                                                       (gb.m, gt.m, gi.m, 2 + gt.z, 2 + gb.z, 2 + gi.z, tol.m)):
            if has:
                if t_has and i_has and not abs(p[at_t] - i_pts[i][at_i]) <= t and p[at_t] == p[at_t]:
                    v.append(p[at_t])
                else:
                    v.append(b[at_b])
                    if t_has and not i_has and p[at_t] != 0 and abs(p[at_t] - b[at_b]) > t:
                        extra = True
            elif t_has and p[at_t] == p[at_t] and p[at_t] != 0:
                extra = True
        out[k], tokens[k] = tuple(v), j
    if fresh:
        conv = convert([t_pts[k] for k in fresh])
        for k, (x, y) in zip(fresh, conv):
            p = t_pts[k]
            v = [x, y]
            for has, t_has, i_has, at_t in ((out_z, gt.z, gi is None or gi.z, 2),
                                            (out_m, gt.m, gi is None or gi.m, 2 + gt.z)):
                if has:
                    value = p[at_t] if t_has else 0.0
                    if not t_has or (not i_has and value == 0):
                        value, heights_lost = 0.0, True
                    v.append(value)
                elif t_has and p[at_t] == p[at_t] and p[at_t] != 0:
                    extra = True
            out[k] = tuple(v)

    ready = _rings(out, tokens, t_spans, b_pts, b_spans, gb)
    result = _rebuild(gt, iter(ready), out_z, out_m)
    result = _as_type(result[0], gb)
    data = wkb.write(result)
    arcs_lost = ((gb is not None and gb.curved()) or (gi is not None and gi.curved())) and not gt.curved()
    return Graft(data, True, arcs_lost, heights_lost, moved(base, data) if gb is not None else 0.0, extra)


def _heights_agree(gi, gt, gb, at_b, at_t, convert, tol):
    """The copy's heights, on a format that was sent none, are the base's own."""
    b_pts, b_spans = _flat(gb)
    t_pts, _spans = _flat(gt)
    near = _Near(b_pts)
    conv = convert(t_pts)
    radius = _radius(b_pts, b_spans, True, tol)
    for p, (x, y) in zip(t_pts, conv):
        j = near.find(x, y, max(radius, tol.xy), free=False)
        if j is None or not (abs(p[at_t] - b_pts[j][at_b]) <= tol.z or p[at_t] == 0):
            return False
    return True


def _rings(out, tokens, t_spans, b_pts, b_spans, gb):
    """Per leaf of the copy: (points ready to write, the smallest base point it holds)."""
    owner = {}
    for n, (a, b, _ring) in enumerate(b_spans):
        for j in range(a, b):
            owner[j] = n
    result = []
    for a, b, ring in t_spans:
        pts, tok = out[a:b], tokens[a:b]
        known = [t for t in tok if t is not None]
        first = min(known) if known else None
        if ring and known:
            counts = {}
            for t in known:
                counts[owner[t]] = counts.get(owner[t], 0) + 1
            home = max(counts, key=lambda n: (counts[n], -n))
            lo, hi, _r = b_spans[home]
            n = hi - lo
            seq = [t - lo if t is not None and lo <= t < hi else None for t in tok]
            local = [t for t in seq if t is not None]
            untouched = len(seq) == n == len(local) and all(pts[k] == b_pts[lo + seq[k]] for k in range(n))
            if untouched and _cyclic(seq, n):
                pts = list(b_pts[lo:hi])
            else:
                up = down = 0
                for x, y in zip(local, local[1:] + local[:1]):
                    step = (y - x) % n
                    if step:
                        up, down = (up + 1, down) if step * 2 < n else (up, down + 1) if step * 2 > n else (up, down)
                if down > up:
                    pts, seq = pts[::-1], seq[::-1]
                smallest = min(local)
                k = seq.index(smallest)
                back = 0
                while back < min(smallest, len(seq) - 1) and seq[(k - back - 1) % len(seq)] is None:
                    back += 1
                start = (k - back) % len(seq)
                pts = pts[start:] + pts[:start]
        if ring and pts:
            pts = list(pts) + [pts[0]]
        result.append((list(pts), first))
    return result


def _cyclic(seq, n):
    """The base points 0..n-1 in their ring order, from any start, either way."""
    return any(all((seq[(k + 1) % n] - seq[k]) % n == step % n for k in range(n)) for step in (1, -1))


def _rebuild(g, leaves, z, m):
    """(a copy of ``g``'s structure holding the ready leaves, the smallest base point in it). Holes and parts
    follow the base's order; new ones come last, as the copy had them."""
    last = math.inf
    if g.type == wkb.POLYGON:
        got = [next(leaves) for _ in g.rings]
        holes = sorted(got[1:], key=lambda x: last if x[1] is None else x[1])
        rings = [x[0] for x in got[:1] + holes]
        firsts = [x[1] for x in got if x[1] is not None]
        return Geom(g.type, z, m, rings=rings), min(firsts, default=None)
    if g.type in (wkb.POINT, wkb.LINESTRING, wkb.CIRCULARSTRING):
        pts, first = next(leaves)
        return Geom(g.type, z, m, pts=pts), first
    kids = [_rebuild(k, leaves, z, m) for k in g.kids]
    if g.type in (wkb.MULTIPOINT, wkb.MULTILINESTRING, wkb.MULTIPOLYGON, wkb.MULTICURVE, wkb.MULTISURFACE):
        kids.sort(key=lambda x: last if x[1] is None else x[1])
    firsts = [x[1] for x in kids if x[1] is not None]
    return Geom(g.type, z, m, kids=[x[0] for x in kids]), min(firsts, default=None)


def _as_type(g, base):
    """A single shape where the base was multi, and a multi of one part where it was single."""
    if base is None:
        return g
    if base.type in _SINGLE and _SINGLE[base.type] == g.type:
        return Geom(base.type, g.z, g.m, kids=[g])
    if g.type in _SINGLE and _SINGLE[g.type] == base.type and len(g.kids) == 1:
        return g.kids[0]
    return g
