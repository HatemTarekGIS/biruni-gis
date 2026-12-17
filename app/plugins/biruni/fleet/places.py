"""Named places of the vehicle panel (yards, sites, customers): <folder>/fleet/places.json next to rules.json.

A place is a name and a polygon (WKT in EPSG:4326). A polygon layer gives one place per feature; a point layer gives
one round place per point, with the radius the office chose. Everything is a snapshot: the layer may change or go away
without affecting the alerts. The file is read tolerantly (anything wrong is left out) and written atomically.

Limits: PLACES_MAX places, PLACE_VERTS_MAX vertices in one, VERTS_MAX in all, names of 60 characters.

PlaceIndex answers "which places are near this position" through a coarse grid and bounding boxes, so a thousand
vehicles can be judged against hundreds of places. PlaceIndex.inside(lon, lat) gives the name of the place a position is
in, or "" (the smallest one when several overlap). It is the call the report uses for place visits.

Pure Python; the qgis imports are inside import_layer only.
"""
import json
import math
import os

from .alerts import KEY_RE, M_DEG, VERTS_MAX, Area, _num, parse_wkt, plain

PLACES_MAX = 500
PLACE_VERTS_MAX = 3000
RADIUS_RANGE = (10, 5000)
NAME_MAX = 60
CIRCLE_N = 36
PLACES_MAX_BYTES = 4_000_000
PLACE_WKT_MAX = 200_000
GRID_DEG = 0.05                 # about 5 km
GRID_PAD = 0.001                # a place is also listed in the cells within this of its box (about 110 m)
BIG_CELLS = 400                 # a place covering more cells than this is checked for every position


def places_path(folder):
    return os.path.join(folder, "fleet", "places.json")


def circle_wkt(lon, lat, r_m, n=CIRCLE_N):
    """A regular polygon of n corners around a point, radius in metres, as a WKT polygon in degrees."""
    r_m = max(RADIUS_RANGE[0], min(RADIUS_RANGE[1], float(r_m)))
    dlat = r_m / M_DEG
    dlon = r_m / (M_DEG * max(1e-6, math.cos(math.radians(lat))))
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        pts.append((max(-180.0, min(180.0, lon + dlon * math.cos(a))), max(-90.0, min(90.0, lat + dlat * math.sin(a)))))
    pts.append(pts[0])
    return "POLYGON((" + ", ".join(f"{x:.7f} {y:.7f}" for x, y in pts) + "))"


def _verts(polys):
    return sum(len(r) for poly in polys for r in poly)


def sanitize_places(d):
    """The places of any JSON: [{"id", "name", "r", "wkt"}], every field checked, what is wrong left out."""
    items = d.get("places") if isinstance(d, dict) else None
    if not isinstance(items, list):
        return []
    out, ids, total = [], set(), 0
    for raw in items[:PLACES_MAX * 2]:
        if len(out) >= PLACES_MAX:
            break
        if not isinstance(raw, dict):
            continue
        wkt = raw.get("wkt")
        if not isinstance(wkt, str) or len(wkt) > PLACE_WKT_MAX:
            continue
        polys = parse_wkt(wkt)
        if not polys:
            continue
        n = _verts(polys)
        if n > PLACE_VERTS_MAX or total + n > VERTS_MAX:
            continue
        pid = raw.get("id")
        if not isinstance(pid, str) or not KEY_RE.match(pid) or pid in ids:
            k = 1
            while f"p{k}" in ids:
                k += 1
            pid = f"p{k}"
        ids.add(pid)
        total += n
        r = _num(raw.get("r"), *RADIUS_RANGE)
        out.append({"id": pid, "name": plain(raw.get("name"), NAME_MAX) or pid, "r": int(round(r)) if r else 0, "wkt": wkt})
    return out


def load_places(folder):
    try:
        p = places_path(folder)
        if os.path.getsize(p) > PLACES_MAX_BYTES:
            return []
        with open(p, encoding="utf-8") as f:
            return sanitize_places(json.load(f))
    except (OSError, ValueError, RecursionError):
        return []


def save_places(folder, places):
    """Write the places (checked first) all or nothing; returns what was written. OSError when it cannot be written."""
    places = sanitize_places({"places": places})
    p = places_path(folder)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "places": places}, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return places


def merge_places(existing, new):
    """existing + new, within the limits: (places, added, left_out). New ones get fresh ids; a place with the same name
    and shape as one already there is not added twice."""
    base = sanitize_places({"places": list(existing)})
    have = {(p["name"], p["wkt"]) for p in base}
    ids = {p["id"] for p in base}
    total = sum(_verts(parse_wkt(p["wkt"])) for p in base)
    added = left = 0
    k = 1
    for raw in new:
        polys = parse_wkt(raw.get("wkt")) if isinstance(raw, dict) else None
        if not polys:
            left += 1
            continue
        name = plain(raw.get("name"), NAME_MAX)
        if (name, raw["wkt"]) in have:
            continue                    # already there
        n = _verts(polys)
        if len(base) >= PLACES_MAX or n > PLACE_VERTS_MAX or total + n > VERTS_MAX or len(raw["wkt"]) > PLACE_WKT_MAX:
            left += 1
            continue
        while f"p{k}" in ids:
            k += 1
        pid = f"p{k}"
        ids.add(pid)
        have.add((name, raw["wkt"]))
        total += n
        base.append({"id": pid, "name": name or pid, "r": int(raw.get("r") or 0), "wkt": raw["wkt"]})
        added += 1
    return base, added, left


class Place:
    __slots__ = ("id", "name", "r", "wkt", "area", "bbox", "size")

    def __init__(self, d, polys):
        self.id, self.name, self.r, self.wkt = d["id"], d["name"], d.get("r", 0), d["wkt"]
        self.area = Area(polys)
        bb = self.area.bbox
        self.bbox = (min(b[0] for b in bb), min(b[1] for b in bb), max(b[2] for b in bb), max(b[3] for b in bb))
        self.size = (self.bbox[2] - self.bbox[0]) * (self.bbox[3] - self.bbox[1])

    def inside(self, lon, lat):
        return self.area.inside(lon, lat)

    def edge_m(self, lon, lat):
        return self.area.edge_m(lon, lat)


class PlaceIndex:
    """The places of a list as the file gives it (sanitised again here), ready to be asked about positions."""

    def __init__(self, places=()):
        self.items = []
        self.by_id = {}
        self._grid = {}
        self._big = []
        for d in sanitize_places({"places": list(places)}):
            polys = parse_wkt(d["wkt"])
            if not polys:
                continue
            p = Place(d, polys)
            self.items.append(p)
            self.by_id[p.id] = p
            x0, y0, x1, y1 = p.bbox
            gx0, gx1 = math.floor((x0 - GRID_PAD) / GRID_DEG), math.floor((x1 + GRID_PAD) / GRID_DEG)
            gy0, gy1 = math.floor((y0 - GRID_PAD) / GRID_DEG), math.floor((y1 + GRID_PAD) / GRID_DEG)
            if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > BIG_CELLS:
                self._big.append(p)
                continue
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    self._grid.setdefault((gx, gy), []).append(p)

    def __len__(self):
        return len(self.items)

    def __bool__(self):
        return bool(self.items)

    def get(self, pid):
        return self.by_id.get(pid)

    def near(self, lon, lat, margin_m=0.0):
        """The places whose box, widened by margin_m (at most 100 m), holds the position: the ones it can be in or at
        the edge of. Cheap; the exact test is Place.inside / Place.edge_m."""
        if not self.items:
            return []
        m = max(0.0, min(100.0, float(margin_m or 0.0)))
        dlat = m / M_DEG
        dlon = m / (M_DEG * max(1e-6, math.cos(math.radians(lat))))
        cands = self._grid.get((math.floor(lon / GRID_DEG), math.floor(lat / GRID_DEG)), ())
        out = []
        for p in list(cands) + self._big:
            x0, y0, x1, y1 = p.bbox
            if x0 - dlon <= lon <= x1 + dlon and y0 - dlat <= lat <= y1 + dlat:
                out.append(p)
        return out

    def inside(self, lon, lat):
        """The name of the place this position is in ("" for none). When several overlap, the smallest."""
        best = None
        for p in self.near(lon, lat, 0.0):
            if (best is None or p.size < best.size) and p.inside(lon, lat):
                best = p
        return best.name if best is not None else ""

    def names(self):
        return [p.name for p in self.items]

    def records(self):
        """The places as the file keeps them: [{"id", "name", "r", "wkt"}]."""
        return [{"id": p.id, "name": p.name, "r": p.r, "wkt": p.wkt} for p in self.items]


# ---- from a layer
def layer_kind(layer):
    """"polygon", "point" or "" for a layer that cannot give places."""
    from qgis.core import QgsVectorLayer, QgsWkbTypes

    if not isinstance(layer, QgsVectorLayer):
        return ""
    g = QgsWkbTypes.geometryType(layer.wkbType())
    if g == QgsWkbTypes.GeometryType.PolygonGeometry:
        return "polygon"
    if g == QgsWkbTypes.GeometryType.PointGeometry:
        return "point"
    return ""


def import_layer(layer, name_field="", radius_m=None, fallback="Place {n}", limit=PLACES_MAX):
    """The places a layer gives: ([{"name", "r", "wkt"}], skipped), or None when the layer is neither a polygon nor a
    point layer, or a point layer comes without a radius. What is selected is used when something is, else every
    feature; at most `limit` features are read. skipped counts features without a usable shape."""
    from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject

    kind = layer_kind(layer)
    if not kind:
        return None
    r = _num(radius_m, *RADIUS_RANGE)
    if kind == "point" and r is None:
        return None
    xf = QgsCoordinateTransform(layer.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance().transformContext())
    feats = layer.selectedFeatures() if layer.selectedFeatureCount() else layer.getFeatures()
    out, skipped = [], 0
    for i, f in enumerate(feats):
        if i >= limit:
            skipped += 1
            break
        g = f.geometry()
        if g is None or g.isEmpty():
            skipped += 1
            continue
        g = QgsGeometry(g)
        g.convertToStraightSegment()
        if g.transform(xf) != Qgis.GeometryOperationResult.Success:
            skipped += 1
            continue
        name = ""
        if name_field and name_field in layer.fields().names():
            v = f[name_field]
            name = plain(str(v), NAME_MAX) if v is not None and str(v) != "NULL" else ""
        name = name or fallback.format(n=len(out) + 1)
        if kind == "point":
            pt = g.centroid().asPoint()
            if not (-180 <= pt.x() <= 180 and -90 <= pt.y() <= 90):
                skipped += 1
                continue
            out.append({"name": name, "r": int(round(r)), "wkt": circle_wkt(pt.x(), pt.y(), r)})
            continue
        wkt, tol = g.asWkt(7), 0.00001
        polys = parse_wkt(wkt)
        while polys and _verts(polys) > PLACE_VERTS_MAX and tol < 0.01:
            wkt = g.simplify(tol).asWkt(7)
            polys = parse_wkt(wkt)
            tol *= 2
        if not polys or _verts(polys) > PLACE_VERTS_MAX:
            skipped += 1
            continue
        out.append({"name": name, "r": 0, "wkt": wkt})
    return out, skipped
