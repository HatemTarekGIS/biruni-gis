"""Synthetic road data for the map matching tests: a grid of streets written in the shape of an Overpass `out body geom` answer,
and a way to drive along it. Nothing here comes from a real server or a real place. Not a test itself."""
import json
import math
import random

KY = 6371008.8 * math.pi / 180.0


class Grid:
    """n x n blocks of block_m metres; node (i, j) is i blocks north and j blocks east of (lat0, lon0)."""

    def __init__(self, n=20, block_m=100.0, lat0=30.0, lon0=31.0, highway="residential"):
        self.n, self.block, self.lat0, self.lon0, self.hw = n, block_m, lat0, lon0, highway
        self.kx = KY * math.cos(math.radians(lat0))

    def nid(self, i, j):
        return 1000 * (i + 1) + j + 1

    def lonlat(self, east_m, north_m):
        return self.lon0 + east_m / self.kx, self.lat0 + north_m / KY

    def node(self, i, j):
        return self.lonlat(j * self.block, i * self.block)

    def way(self, wid, nodes, tags):
        geo = [{"lat": self.node(i, j)[1], "lon": self.node(i, j)[0]} for i, j in nodes]
        la = [g["lat"] for g in geo]
        lo = [g["lon"] for g in geo]
        return {"type": "way", "id": wid, "bounds": {"minlat": min(la), "minlon": min(lo), "maxlat": max(la), "maxlon": max(lo)},
                "nodes": [self.nid(i, j) for i, j in nodes], "geometry": geo, "tags": tags}

    def elements(self, oneway=None, skip=()):
        """oneway: {("h", row): "yes"|"-1"} or {("v", col): ...} to tag one street; skip: streets left out."""
        oneway = oneway or {}
        out = []
        for i in range(self.n + 1):
            if ("h", i) in skip:
                continue
            tags = {"highway": self.hw}
            if ("h", i) in oneway:
                tags["oneway"] = oneway[("h", i)]
            out.append(self.way(100 + i, [(i, j) for j in range(self.n + 1)], tags))
        for j in range(self.n + 1):
            if ("v", j) in skip:
                continue
            tags = {"highway": self.hw}
            if ("v", j) in oneway:
                tags["oneway"] = oneway[("v", j)]
            out.append(self.way(500 + j, [(i, j) for i in range(self.n + 1)], tags))
        return out

    def doc(self, **kw):
        return {"version": 0.6, "generator": "synthetic test data", "osm3s": {"copyright": "none"}, "elements": self.elements(**kw)}

    def body(self, **kw):
        return json.dumps(self.doc(**kw)).encode()

    def box(self, pad=0.01):
        s, w = self.lat0, self.lon0
        e_lon, n_lat = self.lonlat(self.n * self.block, self.n * self.block)
        return (s - pad, w - pad, n_lat + pad, e_lon + pad)

    def ways(self, **kw):
        from biruni.fleet import roadgraph as RG

        return RG.parse_overpass(self.body(**kw), self.box())

    def graph(self, **kw):
        from biruni.fleet import roadgraph as RG

        return RG.build(self.ways(**kw))


def walk(vertices_m, step_m=60.0, noise_m=8.0, seed=1):
    """Points every step_m metres along a polyline given in (east, north) metres, each moved by about noise_m."""
    rnd = random.Random(seed)
    pts = []
    for (x0, y0), (x1, y1) in zip(vertices_m, vertices_m[1:]):
        d = math.hypot(x1 - x0, y1 - y0)
        k = max(1, int(d // step_m))
        for s in range(k):
            f = s / k
            pts.append((x0 + (x1 - x0) * f, y0 + (y1 - y0) * f))
    pts.append(vertices_m[-1])
    return [(x + rnd.gauss(0, noise_m), y + rnd.gauss(0, noise_m)) for x, y in pts]


def records(grid, pts_m, t0=1_800_000_000_000, every_s=6, acc=6.0, dev="dev-aaaa-0001"):
    """Track records (as the track store holds them) of a vehicle that is moving at every point."""
    out = []
    for i, (x, y) in enumerate(pts_m):
        lon, lat = grid.lonlat(x, y)
        out.append({"t": t0 + i * every_s * 1000, "lat": lat, "lon": lon, "st": "m", "acc": acc, "speed": 10.0, "sh": "Shift123"})
    return out


class FakeServer:
    """A stand-in for the Overpass transport: answers a request the way the real server does, with the ways of a Grid that have
    a vertex inside the rectangle asked for, and remembers every request."""

    def __init__(self, grid, **kw):
        self.grid, self.kw = grid, kw
        self.calls = []
        self.status = 200
        self.raw = None             # a fixed answer to give instead (bytes)
        self.error = None           # an exception to raise instead

    def __call__(self, url, body, timeout_s=75, max_bytes=40 * 1024 * 1024, feedback=None):
        import re
        import urllib.parse

        text = urllib.parse.unquote(body.decode())
        m = re.search(r"\(([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+)\);out", text)
        box = tuple(float(v) for v in m.groups()) if m else None
        self.calls.append({"url": url, "body": body, "text": text, "box": box})
        if self.error is not None:
            raise self.error
        if self.raw is not None:
            return self.status, self.raw
        els = []
        s, w, n, e = box
        for el in self.grid.elements(**self.kw):
            if any(s <= g["lat"] <= n and w <= g["lon"] <= e for g in el["geometry"]):
                els.append(el)
        return self.status, json.dumps({"version": 0.6, "generator": "synthetic test data", "elements": els}).encode()
