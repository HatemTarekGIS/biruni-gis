r"""SELECT: the six relations against hand-made geometries, both strategies, distances on the ground, cancel, limits.

Run:  engine\bin\python-qgis.bat tests\test_select_location.py
"""
import os
import random
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsFeature, QgsFeedback,  # noqa: E402
                       QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer)

from biruni.select_ui import engine  # noqa: E402
from biruni.ui_kit import sources  # noqa: E402


def make(kind, wkts, crs="EPSG:32636", fields=None):
    shape = {"point": "Point", "line": "LineString", "polygon": "Polygon"}[kind]
    lyr = QgsVectorLayer(f"{shape}?crs={crs}&field=n:integer", kind, "memory")
    feats = []
    for i, w in enumerate(wkts):
        f = QgsFeature(lyr.fields())
        f.setAttributes([i])
        f.setGeometry(QgsGeometry.fromWkt(w) if isinstance(w, str) else w)
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    return lyr


def sq(x0, y0, x1, y1):
    return f"POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))"


def run(target, rel, ref, **kw):
    loc = {"relation": rel, "distance": kw.pop("distance", 0.0)}
    ids, out = engine.matching_ids(sources.snapshot(target), loc=loc, ref=sources.snapshot(ref), **kw)
    return sorted(i - 1 for i in ids)       # memory ids start at 1: back to the row number


def brute(target, rel, refs):
    """The same by plain geometry predicates, one by one (no index, no engine)."""
    out = []
    for f in target.getFeatures():
        g = f.geometry()
        if rel == "apart":
            ok = not any(g.intersects(r) for r in refs)
        else:
            ok = any({"intersect": g.intersects, "inside": g.within, "contain": g.contains, "touch": g.touches}[rel](r)
                     for r in refs)
        if ok:
            out.append(f.id() - 1)
    return sorted(out)


# ---- six relations, by hand ---------------------------------------------------------------------------------------
ref = make("polygon", [sq(0, 0, 100, 100)])
polys = make("polygon", [sq(50, 50, 150, 150), sq(10, 10, 20, 20), sq(-50, -50, 200, 200), sq(100, 0, 200, 100),
                         sq(300, 300, 310, 310), sq(100.0001, 0, 200, 100)])
lines = make("line", ["LINESTRING(-10 50,110 50)", "LINESTRING(20 20,30 30)", "LINESTRING(100 100,200 200)",
                      "LINESTRING(500 500,600 600)"])
pts = make("point", ["POINT(50 50)", "POINT(100 100)", "POINT(150 50)", "POINT(0 50)", "POINT(-1000 -1000)"])
exp = {
    ("polygon", "intersect"): [0, 1, 2, 3], ("polygon", "inside"): [1], ("polygon", "contain"): [2],
    ("polygon", "touch"): [3], ("polygon", "apart"): [4, 5],
    ("line", "intersect"): [0, 1, 2], ("line", "inside"): [1], ("line", "contain"): [], ("line", "touch"): [2],
    ("line", "apart"): [3],
    ("point", "intersect"): [0, 1, 3], ("point", "inside"): [0], ("point", "contain"): [], ("point", "touch"): [1, 3],
    ("point", "apart"): [2, 4],
}
for (kind, rel), want in exp.items():
    target = {"polygon": polys, "line": lines, "point": pts}[kind]
    got = run(target, rel, ref)
    check(got == want, f"{kind} {rel}: {got} (want {want})")
    check(got == brute(target, rel, [g.geometry() for g in ref.getFeatures()]), f"{kind} {rel}: same as plain predicates")
check(run(pts, "near", ref, distance=60) == [0, 1, 2, 3], "points near 60 m: the one 50 m away is in")
check(run(pts, "near", ref, distance=40) == [0, 1, 3], "points near 40 m: it is out")
check(run(pts, "near", ref, distance=0) == run(pts, "intersect", ref), "near 0 m is intersect")

# ---- several references, a reference in another CRS, selected only, in view ---------------------------------------
refs2 = make("polygon", [sq(0, 0, 10, 10), sq(300, 300, 320, 320)])
check(run(polys, "intersect", refs2) == [1, 2, 4], f"two references: any of them counts {run(polys, 'intersect', refs2)}")
check(run(polys, "apart", refs2) == [0, 3, 5], "two references: apart means apart from all of them")
check(run(polys, "intersect", refs2, ref_ids=[2]) == [4], "only the selected reference feature (id 2)")
check(run(polys, "intersect", refs2, ref_view=(290, 290, 330, 330)) == [4], "only reference features in view")
check(run(polys, "intersect", refs2, ref_ids=[]) == [], "no reference selected, nothing matches")
ref_ll = make("polygon", ["POLYGON((33.0 30.0,33.01 30.0,33.01 30.01,33.0 30.01,33.0 30.0))"], "EPSG:4326")
tr = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), QgsCoordinateReferenceSystem("EPSG:32636"), QgsProject.instance())
p_in = tr.transform(QgsPointXY(33.005, 30.005))
p_out = tr.transform(QgsPointXY(33.5, 30.5))
tgt_utm = make("point", [f"POINT({p_in.x()} {p_in.y()})", f"POINT({p_out.x()} {p_out.y()})"])
check(run(tgt_utm, "inside", ref_ll) == [0], "a reference in another CRS is moved to the target's")
check(run(tgt_utm, "apart", ref_ll) == [1], "apart, across two CRS")

# ---- both strategies agree: 200 and 201 references ----------------------------------------------------------------
rnd = random.Random(3)


def grid(n):
    return [sq(i % 20 * 50, i // 20 * 50, i % 20 * 50 + 30, i // 20 * 50 + 30) for i in range(n)]


tw = [sq(x, y, x + rnd.uniform(5, 40), y + rnd.uniform(5, 40)) for x, y in ((rnd.uniform(-20, 1000), rnd.uniform(-20, 500)) for _ in range(600))]
tp = [f"POINT({rnd.uniform(-20, 1000)} {rnd.uniform(-20, 500)})" for _ in range(600)]
targets = [make("polygon", tw), make("point", tp)]
for n in (200, 201):
    rl = make("polygon", grid(n))
    rgeoms = [f.geometry() for f in rl.getFeatures()]
    for t in targets:
        for rel in ("intersect", "inside", "contain", "touch", "apart"):
            want = brute(t, rel, rgeoms)
            a = run(t, rel, rl, strategy="boxes") if rel != "apart" else None
            b = run(t, rel, rl, strategy="index")
            c = run(t, rel, rl)
            ok = b == want and c == want and (a is None or a == want)
            check(ok, f"{n} references, {t.name()} {rel}: boxes, index and default give the same {len(want)} ids")
before = engine.SPLIT
check(before == 200, "the split is at 200 references")

# ---- data and location together -----------------------------------------------------------------------------------
snap = sources.snapshot(polys)
ids, _ = engine.matching_ids(snap, expression='"n" >= 2', loc={"relation": "intersect", "distance": 0}, ref=sources.snapshot(ref))
check(sorted(i - 1 for i in ids) == [2, 3], "an attribute filter and a location together")
ids, _ = engine.matching_ids(snap, expression='"n" > 2')
check(sorted(i - 1 for i in ids) == [3, 4, 5], "an attribute filter alone")
ids, out = engine.matching_ids(snap)
check(len(ids) == 6 and out["total"] == 6, "nothing asked: every feature")

# ---- distance on the ground ---------------------------------------------------------------------------------------
wgs = QgsCoordinateReferenceSystem("EPSG:4326")
da = QgsDistanceArea()
da.setSourceCrs(wgs, QgsProject.instance().transformContext())
da.setEllipsoid("WGS84")


def around(lon, lat, metres):
    """Eight points at this geodesic distance from (lon, lat), as lon/lat points."""
    out = []
    for k in range(8):
        p = da.computeSpheroidProject(QgsPointXY(lon, lat), metres, k * 0.7853981634)
        out.append(p)
    return out


for crs, lon, lat in (("EPSG:4326", 10.0, 60.0), ("EPSG:3857", 31.0, 30.0), ("EPSG:4326", -70.0, -45.0), ("EPSG:32636", 33.0, 30.0)):
    cr = QgsCoordinateReferenceSystem(crs)
    to_t = QgsCoordinateTransform(wgs, cr, QgsProject.instance())
    c = to_t.transform(QgsPointXY(lon, lat))
    refp = make("point", [f"POINT({c.x()} {c.y()})"], crs)
    for metres, inside in ((99.5, True), (100.5, False)):
        pts_ll = around(lon, lat, metres)
        tl = make("point", [f"POINT({to_t.transform(p).x()} {to_t.transform(p).y()})" for p in pts_ll], crs)
        got = run(tl, "near", refp, distance=100.0)
        check(got == (list(range(8)) if inside else []), f"near 100 m in {crs} at latitude {lat}: points at {metres} m give {got}")
# a plain buffer in Web Mercator at latitude 30 would reach 115 m: the point at 110 m must stay out
cr = QgsCoordinateReferenceSystem("EPSG:3857")
to_t = QgsCoordinateTransform(wgs, cr, QgsProject.instance())
c = to_t.transform(QgsPointXY(31.0, 30.0))
refp = make("point", [f"POINT({c.x()} {c.y()})"], "EPSG:3857")
far = make("point", [f"POINT({to_t.transform(p).x()} {to_t.transform(p).y()})" for p in around(31.0, 30.0, 110.0)], "EPSG:3857")
check(run(far, "near", refp, distance=100.0) == [], "Web Mercator at 30 degrees: 110 m is not within 100 m (a plain buffer would say yes)")
# a reference in degrees, the target in a metre CRS, a distance in metres
ref_pt = make("point", ["POINT(33.0 30.0)"], "EPSG:4326")
p33 = QgsCoordinateTransform(wgs, QgsCoordinateReferenceSystem("EPSG:32636"), QgsProject.instance())
base = p33.transform(QgsPointXY(33.0, 30.0))
tg = make("point", [f"POINT({base.x() + 99} {base.y()})", f"POINT({base.x() + 101} {base.y()})"], "EPSG:32636")
check(run(tg, "near", ref_pt, distance=100.0) == [0], "near 100 m: a reference in degrees, a target in metres")
line_ref = make("line", ["LINESTRING(31.0 30.0,31.02 30.0)"], "EPSG:4326")
d_north = da.computeSpheroidProject(QgsPointXY(31.01, 30.0), 80.0, 0.0)
d_far = da.computeSpheroidProject(QgsPointXY(31.01, 30.0), 120.0, 0.0)
tgl = make("point", [f"POINT({d_north.x()} {d_north.y()})", f"POINT({d_far.x()} {d_far.y()})"], "EPSG:4326")
check(run(tgl, "near", line_ref, distance=100.0) == [0], "near a line: 80 m in, 120 m out")

# ---- cancel, limits, errors -----------------------------------------------------------------------------------------
big = make("point", [f"POINT({i % 100} {i // 100})" for i in range(5000)])
fb = QgsFeedback()
fb.cancel()
out = engine.select_work({"snap": sources.snapshot(big), "expression": "", "loc": None}, fb)
check(out["n"] < 5000, f"a cancelled count stops early ({out['n']} of 5000)")
out = engine.select_work({"snap": sources.snapshot(big), "expression": "", "loc": None, "max_seconds": -1.0}, QgsFeedback())
check(out["partial"] and out["n"] < 5000, f"a count over its time limit says partial ({out['n']})")
save = engine.MAX_REF
engine.MAX_REF = 3
try:
    run(polys, "intersect", polys)
    check(False, "a reference over the limit raises")
except engine.SelectError as e:
    check("ref_too_large" in str(e), "a reference over the limit raises ref_too_large")
engine.MAX_REF = save
try:
    engine.select_work({"snap": sources.snapshot(big), "loc": {"relation": "intersect", "distance": 0}, "ref": None}, QgsFeedback())
    check(False, "a location part without a reference raises")
except engine.SelectError as e:
    check("no_reference" in str(e), "a location part without a reference raises no_reference")

# ---- preview geometries -----------------------------------------------------------------------------------------------
snap = sources.snapshot(big)
view = {"rect": (10, 10, 20, 20), "map_crs_wkt": QgsCoordinateReferenceSystem("EPSG:32636").toWkt(), "mupp": 0.5}
out = engine.select_work({"snap": snap, "expression": '"n" >= 0', "loc": None, "view": view}, QgsFeedback())
check(out["n"] == 5000 and len(out["geoms"]) == 121, f"data only: the preview holds the matches inside the view ({len(out['geoms'])})")
g0 = QgsGeometry()
g0.fromWkb(out["geoms"][0])
check(not g0.isNull() and all(isinstance(b, bytes) for b in out["geoms"]), "preview geometries are WKB bytes")
view2 = dict(view, rect=(0, 0, 200, 200))
out = engine.select_work({"snap": snap, "expression": "", "loc": None, "view": view2}, QgsFeedback())
check(len(out["geoms"]) == engine.PREVIEW_MAX, f"the preview stops at {engine.PREVIEW_MAX} geometries")
out = engine.select_work({"snap": sources.snapshot(polys), "loc": {"relation": "intersect", "distance": 0},
                          "ref": sources.snapshot(ref), "view": {"rect": (0, 0, 400, 400), "map_crs_wkt": "", "mupp": 0}}, QgsFeedback())
check(out["n"] == 4 and len(out["geoms"]) == 4, "location: the preview comes from the same pass")
view3 = {"rect": (0, 0, 400, 400), "map_crs_wkt": QgsCoordinateReferenceSystem("EPSG:4326").toWkt(), "mupp": 0}
out = engine.select_work({"snap": sources.snapshot(polys), "loc": {"relation": "inside", "distance": 0}, "ref": sources.snapshot(ref),
                          "view": view3}, QgsFeedback())
g1 = QgsGeometry()
g1.fromWkb(out["geoms"][0])
c1 = g1.boundingBox().center()
check(20 < c1.x() < 40 and abs(c1.y()) < 1, f"preview geometries come out in the map's CRS ({c1.x():.2f}, {c1.y():.3f})")

# ---- time ------------------------------------------------------------------------------------------------------------
t0 = time.perf_counter()
tgt = make("point", [f"POINT({rnd.uniform(0, 1000)} {rnd.uniform(0, 500)})" for _ in range(10000)])
rl = make("polygon", grid(400))
t1 = time.perf_counter()
out = engine.select_work({"snap": sources.snapshot(tgt), "loc": {"relation": "inside", "distance": 0}, "ref": sources.snapshot(rl)}, QgsFeedback())
t2 = time.perf_counter()
out2 = engine.select_work({"snap": sources.snapshot(tgt), "expression": '"n" > 5000', "loc": None}, QgsFeedback())
t3 = time.perf_counter()
print(f"10,000 points inside 400 polygons: {(t2 - t1) * 1000:.0f} ms ({out['n']} matches); attribute count over 10,000: {(t3 - t2) * 1000:.0f} ms")
check((t3 - t2) < 0.15, "10,000 features: an attribute count within 150 ms")
# ---- a cancel is answered within 100 ms --------------------------------------------------------------------------------
import threading  # noqa: E402

many = testing.make_layer("point", 400000, crs="EPSG:4326")
polys_ref = testing.make_layer("polygon", 2000, crs="EPSG:4326")
fb = QgsFeedback()
box = {}


def long_run():
    box["out"] = engine.select_work({"snap": sources.snapshot(many), "loc": {"relation": "near", "distance": 50.0},
                                     "ref": sources.snapshot(polys_ref)}, fb)


th = threading.Thread(target=long_run)
th.start()
time.sleep(0.2)
c0 = time.perf_counter()
fb.cancel()
th.join(10)
lag = (time.perf_counter() - c0) * 1000
print(f"cancel while counting 400,000 points near 2,000 polygons: stopped {lag:.0f} ms after the cancel")
check(not th.is_alive() and box["out"]["seconds"] < 2.0 and lag < 100, f"cancel answers within 100 ms ({lag:.0f} ms)")

raise SystemExit(done())
