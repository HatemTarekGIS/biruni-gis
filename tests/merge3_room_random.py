"""Random room features and edits, for the lane C tests (rooms are asked with QGIS's own WKB, as a layer gives it)."""
import json
import math
import random

from qgis.core import QgsGeometry

KINDS = ("polygon", "polygon", "polygon", "holed", "line", "point", "multipolygon", "multiline", "multipoint",
         "curve", "none")
VALUES = (None, "", "a", "b", "ملكية", 0, 1, 2, 7, 1.0, 2.5, -0.0, 9e14, "5", "5.0", True, False,
          {"$": "date", "v": "2026-01-01"}, {"$": "date", "v": "2026-03-01"})
RULES = (None, None, "keep", "last", "authority", "max", "min", "sum", "ask")


def hexwkb(wkt):
    if not wkt:
        return None
    g = QgsGeometry.fromWkt(wkt)
    assert not g.isNull(), wkt
    return bytes(g.asWkb()).hex()


def _ring(r, cx, cy, n, size):
    """A star-shaped ring around (cx, cy): simple."""
    step = 2 * math.pi / n
    return [(round(cx + math.cos(i * step) * size * r.uniform(0.7, 1.0), 3),
             round(cy + math.sin(i * step) * size * r.uniform(0.7, 1.0), 3)) for i in range(n)]


def shape(r):
    """{"kind", "dims": "", "Z", "M", "ZM", "parts": [[ring or line as [(x, y, ...)]]]}"""
    kind = r.choice(KINDS)
    dims = r.choice(("", "", "", "Z", "M", "ZM"))
    if kind in ("none", "curve"):
        dims = ""
    n = r.randint(3, 8)

    def full(pts):
        return [p + tuple(float(r.randint(1, 3)) for _ in dims) for p in pts]

    if kind == "polygon":
        parts = [[full(_ring(r, 0, 0, n, 10))]]
    elif kind == "holed":
        parts = [[full(_ring(r, 0, 0, n, 20)), full(_ring(r, 0, 0, r.randint(3, 5), 5))]]
    elif kind == "multipolygon":
        parts = [[full(_ring(r, 40 * i, 0, r.randint(3, 6), 10))] for i in range(r.randint(1, 3))]
    elif kind == "line":
        parts = [[full([(float(i * 3), float(r.randint(0, 9))) for i in range(r.randint(2, 7))])]]
    elif kind == "multiline":
        parts = [[full([(float(i * 3), float(r.randint(0, 9) + 30 * k)) for i in range(r.randint(2, 5))])]
                 for k in range(r.randint(1, 3))]
    elif kind == "point":
        parts = [[full([(float(r.randint(0, 9)), float(r.randint(0, 9)))])]]
    elif kind == "multipoint":
        parts = [[full([(float(r.randint(0, 9)), float(r.randint(0, 9)))])] for _ in range(r.randint(1, 4))]
    elif kind == "curve":
        parts = [[[(0.0, 0.0), (5.0, 5.0), (10.0, 0.0)]]]
    else:
        parts = []
    return {"kind": kind, "dims": dims, "parts": parts}


def wkt(s):
    kind, dims = s["kind"], s["dims"]
    if kind == "none":
        return ""

    def seq(pts, close):
        pts = pts + pts[:1] if close else pts
        return "(" + ", ".join(" ".join(repr(float(v)) for v in p) for p in pts) + ")"

    tag = f" {dims}" if dims else ""
    parts = s["parts"]
    if kind in ("polygon", "holed"):
        return f"Polygon{tag} (" + ", ".join(seq(x, True) for x in parts[0]) + ")"
    if kind == "multipolygon":
        return f"MultiPolygon{tag} (" + ", ".join("(" + ", ".join(seq(x, True) for x in p) + ")" for p in parts) + ")"
    if kind == "line":
        return f"LineString{tag} " + seq(parts[0][0], False)
    if kind == "multiline":
        return f"MultiLineString{tag} (" + ", ".join(seq(p[0], False) for p in parts) + ")"
    if kind == "point":
        return f"Point{tag} " + seq(parts[0][0], False)
    if kind == "multipoint":
        return f"MultiPoint{tag} (" + ", ".join(seq(p[0], False) for p in parts) + ")"
    return "CircularString " + seq(parts[0][0], False)


def edit_shape(r, s):
    """A copy of ``s`` with a few edits. Places and values come from small sets, so two sides often meet."""
    s = json.loads(json.dumps(s))
    s["parts"] = [[[tuple(p) for p in x] for x in part] for part in s["parts"]]
    if r.random() < 0.3:
        return s
    if r.random() < 0.03:
        return shape(r)                                    # another shape altogether, or none
    for _ in range(r.choice((1, 1, 1, 2, 3))):
        if not s["parts"]:
            break
        part = r.choice(s["parts"])
        ring = r.choice(part)
        closed = s["kind"] in ("polygon", "holed", "multipolygon")
        how = r.choice(("move", "move", "move", "insert", "delete", "height", "rotate", "reverse", "part"))
        if how == "move":
            i = r.randrange(len(ring))
            d = r.choice((0.5, -0.5, 1.0, 6.0, -25.0))
            ring[i] = (ring[i][0] + d, ring[i][1] + r.choice((0.0, d))) + tuple(ring[i][2:])
        elif how == "insert" and s["kind"] not in ("point", "multipoint", "curve"):
            i = r.choice((0, len(ring), r.randrange(len(ring) + 1)))    # both ends: the closing edge of a ring
            a, b = ring[i - 1], ring[i % len(ring)]
            off = r.choice((0.0, 0.3, -0.7, 2.0))
            ring.insert(i, ((a[0] + b[0]) / 2 + off, (a[1] + b[1]) / 2 + off) + tuple(a[2:]))
        elif how == "delete" and len(ring) > (3 if closed else 2):
            del ring[r.randrange(len(ring))]
        elif how == "height" and s["dims"]:
            i = r.randrange(len(ring))
            ring[i] = tuple(ring[i][:2]) + (float(r.randint(4, 6)),) + tuple(ring[i][3:])
        elif how == "rotate" and closed:
            k = r.randrange(len(ring))
            ring[:] = ring[k:] + ring[:k]
        elif how == "reverse":
            ring.reverse()
        elif how == "part" and s["kind"].startswith("multi"):
            if len(s["parts"]) > 1 and r.random() < 0.5:
                s["parts"].remove(part)
            else:
                s["parts"].append(json.loads(json.dumps(part)))
                s["parts"][-1] = [[(p[0] + 100.0,) + tuple(p[1:]) for p in x] for x in s["parts"][-1]]
    return s


def attrs(r, names):
    return {n: r.choice(VALUES) for n in names}


def edit_attrs(r, a, pool=VALUES):
    out = dict(a)
    for n in list(out):
        p = r.random()
        if p < 0.35:
            out[n] = r.choice(pool)
        elif p < 0.38:
            del out[n]
    if r.random() < 0.05:
        out["new"] = r.choice(pool)
    return out


def triple(seed):
    """(base, mine, theirs, rules, mine_rank, theirs_rank) as the room passes them."""
    r = random.Random(seed)
    names = ["owner", "area", "count", "note"][: r.randint(0, 4)]
    s = shape(r)
    base = {"g": hexwkb(wkt(s)), "a": attrs(r, names)}
    sides = []
    for _ in range(2):
        sides.append({"g": hexwkb(wkt(edit_shape(r, s))), "a": edit_attrs(r, base["a"])})
    mine, theirs = sides
    p = r.random()
    if p < 0.02:
        base = {"g": None, "a": {}}                        # a branch's feature with no version at the sync point
    elif p < 0.03:
        base = {}
    rules = {n: x for n in names for x in (r.choice(RULES),) if x}
    return base, mine, theirs, rules or None, r.choice((0, 1, 2, 99)), r.choice((0, 1, 2, 99))


def outcome(fn, args):
    """The result as comparable text, or the name of what it raised."""
    try:
        state, conflicts = fn(*args)
    except Exception as e:  # noqa: BLE001
        return "raised " + type(e).__name__
    return json.dumps([state, conflicts], sort_keys=True, ensure_ascii=False, default=list)
