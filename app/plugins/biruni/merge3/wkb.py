"""WKB read and written byte for byte as OGR and QGIS write ISO WKB. Pure Python.

Types 1 to 7 (point to collection) and 8 to 12 (circular string, compound curve, curve polygon, multi curve, multi
surface), each with Z, M and ZM. The old 2.5D codes are read; anything else raises ValueError."""
import struct

POINT, LINESTRING, POLYGON, MULTIPOINT, MULTILINESTRING, MULTIPOLYGON, COLLECTION = 1, 2, 3, 4, 5, 6, 7
CIRCULARSTRING, COMPOUNDCURVE, CURVEPOLYGON, MULTICURVE, MULTISURFACE = 8, 9, 10, 11, 12
CURVES = (CIRCULARSTRING, COMPOUNDCURVE, CURVEPOLYGON, MULTICURVE, MULTISURFACE)
_CHILDREN = {MULTIPOINT: (POINT,), MULTILINESTRING: (LINESTRING,), MULTIPOLYGON: (POLYGON,),
             COLLECTION: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12), COMPOUNDCURVE: (LINESTRING, CIRCULARSTRING),
             CURVEPOLYGON: (LINESTRING, CIRCULARSTRING, COMPOUNDCURVE),
             MULTICURVE: (LINESTRING, CIRCULARSTRING, COMPOUNDCURVE), MULTISURFACE: (POLYGON, CURVEPOLYGON)}
_MAX_DEPTH = 8


class Geom:
    """``type`` 1 to 12; ``z``, ``m``; ``pts`` = list of coordinate tuples (point, line, arc string), ``rings`` =
    list of such lists (polygon), ``kids`` = list of Geom (the rest). ``old25d``: read from a 2.5D code."""

    __slots__ = ("type", "z", "m", "pts", "rings", "kids", "old25d")

    def __init__(self, type_, z=False, m=False, pts=None, rings=None, kids=None, old25d=False):
        self.type, self.z, self.m, self.old25d = type_, z, m, old25d
        self.pts = pts if pts is not None else []
        self.rings = rings if rings is not None else []
        self.kids = kids if kids is not None else []

    @property
    def dim(self):
        return 2 + self.z + self.m

    def curved(self):
        return self.type in CURVES or any(k.curved() for k in self.kids)

    def vertices(self):
        yield from self.pts
        for r in self.rings:
            yield from r
        for k in self.kids:
            yield from k.vertices()

    def empty(self):
        if self.type == POINT:
            return not self.pts or self.pts[0][0] != self.pts[0][0]
        return next(self.vertices(), None) is None


def _read(data, pos, depth):
    if depth > _MAX_DEPTH:
        raise ValueError("geometry nested too deeply")
    order = data[pos]
    if order not in (0, 1):
        raise ValueError("not WKB")
    e = "<" if order else ">"
    (code,) = struct.unpack_from(e + "I", data, pos + 1)
    pos += 5
    old25d = bool(code & 0x80000000)
    z = old25d
    code &= 0x7FFFFFFF
    m = False
    if code >= 1000:
        flags, code = divmod(code, 1000)
        if flags > 3:
            raise ValueError("unknown geometry type")
        z, m = z or flags in (1, 3), flags in (2, 3)
    if not 1 <= code <= 12:
        raise ValueError("unknown geometry type")
    g = Geom(code, z, m, old25d=old25d)
    dim = 2 + z + m
    if code == POINT:
        g.pts = [struct.unpack_from(f"{e}{dim}d", data, pos)]
        return g, pos + 8 * dim

    def points(pos):
        (n,) = struct.unpack_from(e + "I", data, pos)
        pos += 4
        end = pos + 8 * dim * n
        if end > len(data):
            raise ValueError("truncated geometry")
        flat = struct.unpack_from(f"{e}{n * dim}d", data, pos)
        return [flat[i:i + dim] for i in range(0, n * dim, dim)], end

    if code in (LINESTRING, CIRCULARSTRING):
        g.pts, pos = points(pos)
        return g, pos
    (n,) = struct.unpack_from(e + "I", data, pos)
    pos += 4
    if n * 4 > len(data) - pos:
        raise ValueError("truncated geometry")
    if code == POLYGON:
        for _ in range(n):
            ring, pos = points(pos)
            g.rings.append(ring)
        return g, pos
    for _ in range(n):
        kid, pos = _read(data, pos, depth + 1)
        if kid.type not in _CHILDREN[code] or kid.z != z or kid.m != m:
            raise ValueError("a part of the wrong type")
        g.kids.append(kid)
    return g, pos


def read(data):
    """bytes -> Geom. ValueError for anything that is not whole, known WKB."""
    try:
        g, pos = _read(data, 0, 0)
    except (struct.error, IndexError):
        raise ValueError("truncated geometry") from None
    if pos != len(data):
        raise ValueError("extra bytes after the geometry")
    return g


def _points(out, pts, dim):
    out.append(struct.pack("<I", len(pts)))
    if pts:
        out.append(struct.pack(f"<{len(pts) * dim}d", *[v for p in pts for v in p]))


def _write(g, out, legacy):
    code = g.type + (1000 if g.z else 0) + (2000 if g.m else 0)
    if legacy and g.old25d and not g.m:
        code = g.type | 0x80000000
    out.append(struct.pack("<BI", 1, code))
    dim = g.dim
    if g.type == POINT:
        out.append(struct.pack(f"<{dim}d", *g.pts[0]))
    elif g.type in (LINESTRING, CIRCULARSTRING):
        _points(out, g.pts, dim)
    elif g.type == POLYGON:
        out.append(struct.pack("<I", len(g.rings)))
        for r in g.rings:
            _points(out, r, dim)
    else:
        out.append(struct.pack("<I", len(g.kids)))
        for k in g.kids:
            _write(k, out, legacy)


def write(geom, legacy=False):
    """Geom -> little-endian ISO WKB (``legacy``: keep the 2.5D code a geometry was read with)."""
    out = []
    _write(geom, out, legacy)
    return b"".join(out)
