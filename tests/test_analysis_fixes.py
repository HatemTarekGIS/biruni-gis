r"""Regression tests for the fixes made in the Analysis tools (each one failed before the fix).

Run:  engine\bin\python-qgis.bat tests\test_analysis_fixes.py

1  water tools: the temp folder is always removed; a threshold that is too large gives a plain message
2  las_volume: rasters in feet, the real covered % of a polygon partly outside, the strips of the two-surface volume
3  GWR: cancel and progress inside the bandwidth search, the long-run notice, the memory of Moran's permutations
4  Hot Spots: the automatic distance counts the bands from the smallest up
5  attribute tools: number_features on points, geometry_attributes units/CRS, guess_crs separators
6  extents of one point or one straight line (isEmpty() is true for them although they are a place)
Expected values come from pyproj, numpy and shapely, not from the tools.
"""
import glob
import math
import os
import random
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("BIRUNI_NO_LIVE", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

import numpy as np  # noqa: E402
import pyproj  # noqa: E402
import shapely  # noqa: E402
from osgeo import gdal, osr  # noqa: E402
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPointXY, QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsRasterLayer,
                       QgsRectangle, QgsVectorLayer)

KEEP_TEMP = tempfile.gettempdir()
OWN = tempfile.mkdtemp(prefix="anfix_")
tempfile.tempdir = OWN                               # every temp folder of the tools lands here, none in %TEMP%
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(dir=OWN)
gdal.UseExceptions()
app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni import extent_check as xc  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import guess_crs as gc  # noqa: E402
from biruni.algorithms import point_cloud as pc  # noqa: E402
from biruni.algorithms import ss_regression as ssr  # noqa: E402
from biruni.spatial_stats import autocorr as ac  # noqa: E402
from biruni.spatial_stats import gwr as G  # noqa: E402
from biruni.spatial_stats import regression as R  # noqa: E402
from biruni.spatial_stats import weights as wts  # noqa: E402

PROVIDER = BiruniProvider()                          # kept: a provider that is collected loses its algorithms
QgsApplication.processingRegistry().addProvider(PROVIDER)
ctx = QgsProcessingContext()
ctx.setProject(QgsProject.instance())
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


class Rec(QgsProcessingFeedback):
    def __init__(self, cancel_after=None):
        super().__init__()
        self.lines = []
        self.marks = []
        self.cancel_after = cancel_after
        self.t0 = None
        self.progressChanged.connect(self.marks.append)

    def pushInfo(self, m):
        self.lines.append(m)

    def pushWarning(self, m):
        self.lines.append("W: " + m)

    def isCanceled(self):  # noqa: N802
        if self.cancel_after is None:
            return False
        if self.t0 is None:
            self.t0 = time.time()
        return time.time() - self.t0 > self.cancel_after


def run(alg, params, fb=None):
    """(result or None, last line of the error or None, feedback lines)."""
    fb = fb or Rec()
    try:
        return processing.run(alg, params, context=ctx, feedback=fb), None, fb.lines
    except Exception as e:  # noqa: BLE001
        return None, (str(e).strip().splitlines() or [repr(e)])[-1], fb.lines


def layer_of(res, key="OUTPUT"):
    v = res[key]
    return ctx.getMapLayer(v) if isinstance(v, str) else v


def rows_of(res):
    lyr = layer_of(res)
    return [dict(zip(lyr.fields().names(), f.attributes())) for f in lyr.getFeatures()]


def mem(geom, crs, rows, fields="field=name:string&field=v:double"):
    lyr = QgsVectorLayer(f"{geom}?crs={crs}&{fields}" if crs else f"{geom}?{fields}", "t", "memory")
    if not crs:
        lyr.setCrs(QgsCoordinateReferenceSystem())   # really no coordinate system
    fs = []
    for w, a in rows:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(w))
        f.setAttributes(a)
        fs.append(f)
    lyr.dataProvider().addFeatures(fs)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def mkras(path, arr, x0, y0, cs, epsg=32637, band_unit=None):
    h, w = arr.shape
    d = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, gdal.GDT_Float32)
    d.SetGeoTransform((x0, cs, 0, y0 + h * cs, 0, -cs))
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    d.SetProjection(s.ExportToWkt())
    b = d.GetRasterBand(1)
    b.SetNoDataValue(-9999)
    if band_unit:
        b.SetUnitType(band_unit)
    b.WriteArray(arr.astype("float32"))
    d = None
    return QgsRasterLayer(path, os.path.basename(path))


def circ(rad, cx, cy, nseg=720):
    pts = ",".join(f"{cx + rad * math.cos(2 * math.pi * i / nseg)} {cy + rad * math.sin(2 * math.pi * i / nseg)}"
                   for i in range(nseg + 1))
    return f"POLYGON(({pts}))"


def pairs(text):
    return [list(p) for p in gc.parse_pairs(text)]


def sq(x, y, s=100):
    return f"POLYGON(({x} {y},{x + s} {y},{x + s} {y + s},{x} {y + s},{x} {y}))"


X0, Y0 = 500000.0, 2000000.0

# =============================================================================================================
print("--- 1: water tools")


def wbt_folders():
    return glob.glob(os.path.join(OWN, "biruni_wbt_*"))


n = 120
rr, cc = np.mgrid[0:n, 0:n]
valleys = 100 - 40 * (rr / n) + 15 * np.abs(np.sin(np.pi * 3 * cc / n)) + 0.5 * np.sin(cc / 7.0) * np.cos(rr / 9.0)
# the water tools keep this one file open until the process ends (Windows), so it lives in one fixed small folder
# (57 KB, rewritten on every run) and not in the folder that is removed at the end
DEM_HOME = os.path.join(KEEP_TEMP, "biruni_analysis_fixes_dem")
os.makedirs(DEM_HOME, exist_ok=True)
dem = mkras(os.path.join(DEM_HOME, "valleys.tif"), valleys, 500000.0, 2700000.0, 10.0)
outlets = mem("Point", "EPSG:32637", [(f"POINT({500000 + (col + .5) * 10} {2700000 + (n - 110 - .5) * 10})", [nm, 0.0])
                                      for nm, col in (("west", 41), ("east", 79))])
ws = {"INPUT": dem, "POINTS": outlets, "SNAP": 40, "OUTPUT": "TEMPORARY_OUTPUT", "SNAPPED": "TEMPORARY_OUTPUT"}
pond = {"INPUT": dem, "MIN_DEPTH": 0.3, "MIN_AREA": 100, "OUTPUT": "TEMPORARY_OUTPUT"}
flood = {"INPUT": dem, "MIN_AREA": 0.05, "HEIGHT": 2.0, "ZONE": "TEMPORARY_OUTPUT", "STREAMS": "TEMPORARY_OUTPUT",
         "HAND": "TEMPORARY_OUTPUT"}
for label, alg, params in (("watershed", "biruni:wbtwatershed", ws), ("ponding", "biruni:wbtponding", pond),
                           ("flood zone", "biruni:wbtfloodzone", flood)):
    r, err, lines = run(alg, params)
    check(r is not None and not wbt_folders(), f"{label}: ran, and no temp folder is left ({len(wbt_folders())} left)")
    run(alg, params, Rec(cancel_after=0.1))
    check(not wbt_folders(), f"{label}: cancelled, and no temp folder is left ({len(wbt_folders())} left)")
with open(os.path.join(OWN, "broken.tif"), "wb") as fh:
    fh.write(b"not a tif")
r, err, lines = run("biruni:wbtponding", dict(pond, INPUT=QgsRasterLayer(os.path.join(OWN, "broken.tif"), "b")))
check(r is None and not wbt_folders(), f"a DEM that cannot be read: an error, and no temp folder is left ({len(wbt_folders())})")
r, err, lines = run("biruni:wbtfloodzone", dict(flood, MIN_AREA=500.0))
check(r is None and err is not None and "panick" not in err and "main.rs" not in err,
      f"threshold too large: no raw Rust panic in the message ({err!r})")
check(err is not None and "larger than any stream" in err and "km" in err,
      "threshold too large: the message says the area is larger than any stream and names a usable one")
check(not wbt_folders(), "threshold too large: no temp folder is left")
# the startup sweep knows the folders of this tool (a crash would leave one)
from biruni import external_tools  # noqa: E402

check("biruni_wbt_" in external_tools.STALE_TEMP_PREFIXES, "the sweep of stale temp folders includes the water tools'")

# =============================================================================================================
print("--- 2: las_volume")
nn = 200
yy, xx = np.mgrid[0:nn, 0:nn]
rad = np.hypot(xx + 0.5 - 100, yy + 0.5 - 100)
zc = 100 + np.clip(10 * (1 - rad / 30.0), 0, None)
cone = mkras(os.path.join(OWN, "cone.tif"), zc, X0, Y0, 1.0)
cone_vol = math.pi * 30 ** 2 * 10 / 3                         # analytic cone: pi r^2 h / 3
# (1) a raster in US survey feet: the answer must be in metres (factor from pyproj, not from the tool)
ftfac = pyproj.CRS.from_epsg(2263).axis_info[0].unit_conversion_factor
cone_ft = mkras(os.path.join(OWN, "cone_ft.tif"), zc, 1000000.0, 200000.0, 1.0, epsg=2263)
Pf = mem("Polygon", "EPSG:2263", [(circ(40, 1000100, 200100), ["ft", 0.0])])
r, err, lines = run("biruni:lasvolume", {"INPUT": cone_ft, "POLYGONS": Pf, "BASE": 0, "OUTPUT": "memory:"})
row = rows_of(r)[0] if r else {}
check(r is not None and abs(row["above_m3"] / (cone_vol * ftfac ** 3) - 1) < 0.01,
      f"feet raster: volume {row.get('above_m3')} m3 against {cone_vol * ftfac ** 3:.3f} (cone, metres cubed)")
check(r is not None and abs(row["area_m2"] / (math.pi * 1600 * ftfac ** 2) - 1) < 0.01,
      f"feet raster: area {row.get('area_m2')} m2 against {math.pi * 1600 * ftfac ** 2:.3f}")
check(any("feet" in m and "metres" in m for m in lines), "feet raster: the tool says it converted to metres")
check(any(m.startswith("W:") and "does not say the unit of its heights" in m for m in lines),
      "feet raster without a band unit: a warning that the heights are taken in feet")
cone_ftm = mkras(os.path.join(OWN, "cone_ft_m.tif"), zc, 1000000.0, 200000.0, 1.0, epsg=2263, band_unit="metre")
r, err, lines = run("biruni:lasvolume", {"INPUT": cone_ftm, "POLYGONS": Pf, "BASE": 0, "OUTPUT": "memory:"})
row = rows_of(r)[0] if r else {}
check(r is not None and abs(row["above_m3"] / (cone_vol * ftfac ** 2) - 1) < 0.01,
      f"feet plan, heights declared in metres: {row.get('above_m3')} m3 against {cone_vol * ftfac ** 2:.3f}")
# metre raster, nothing changes: the cone (three bases) and the analytic volume
P = mem("Polygon", "EPSG:32637", [(circ(40, X0 + 100, Y0 + 100), ["c40", 0.0])])
r, err, lines = run("biruni:lasvolume", {"INPUT": cone, "POLYGONS": P, "BASE": 2, "LEVEL": 100.0, "OUTPUT": "memory:"})
check(r is not None and abs(r["ABOVE_M3"] / cone_vol - 1) < 0.005, f"metre cone: {r and r['ABOVE_M3']:.2f} m3 against {cone_vol:.2f}")
check(not any("converted to metres" in m for m in lines), "metre raster: no unit conversion is announced")
# (2) a polygon partly outside the raster
cx = X0 + 10
Pp = mem("Polygon", "EPSG:32637", [(circ(40, cx, Y0 + 100), ["partial", 0.0]), (circ(40, X0 + 100, Y0 + 100), ["inside", 0.0])])
r, err, lines = run("biruni:lasvolume", {"INPUT": cone, "POLYGONS": Pp, "BASE": 2, "LEVEL": 100.0, "OUTPUT": "memory:"})
circle = shapely.from_wkt(circ(40, cx, Y0 + 100))
want_pct = 100 * circle.intersection(shapely.box(X0, Y0, X0 + nn, Y0 + nn)).area / circle.area
got = {x["name"]: x["covered_pct"] for x in rows_of(r)} if r else {}
check(r is not None and abs(got.get("partial", 0) - want_pct) < 0.5, f"partly outside: covered {got.get('partial')}% against {want_pct:.2f}% (shapely)")
check(r is not None and got.get("inside") == 100.0, "fully inside: covered 100%")
check(any(m.startswith("W:") and "outside the surface" in m for m in lines), "partly outside: a warning names it")
# (3) two surfaces, strip by strip: the same numbers whatever the strip size, and the analytic answer
base98 = mkras(os.path.join(OWN, "base98.tif"), np.full((nn, nn), 98.0), X0, Y0, 1.0)


def two(strip):
    old = pc.STRIP_CELLS
    pc.STRIP_CELLS = strip
    try:
        d = os.path.join(OWN, f"diff_{strip}.tif")
        r, err, lines = run("biruni:lasvolume", {"INPUT": cone, "BASE": 3, "BASE_SURFACE": base98, "TOLERANCE": 0.5,
                                                 "OUTPUT": "memory:", "DIFF_RASTER": d})
        arr = gdal.Open(d).ReadAsArray().astype("float64") if r else None
        return r, arr, lines
    finally:
        pc.STRIP_CELLS = old


big, a_big, _ = two(10_000_000)
small, a_small, lines_small = two(3000)                         # 15 cells of 200 -> strips of 15 rows
want_net = float((zc - 98.0).sum())                              # numpy: every cell is 1 m2
check(big is not None and abs(big["NET_M3"] / want_net - 1) < 1e-6, f"two surfaces: net {big and big['NET_M3']:.2f} against numpy {want_net:.2f}")
check(small is not None and all(abs(small[k] - big[k]) <= 1e-6 * max(1, abs(big[k])) for k in ("ABOVE_M3", "BELOW_M3", "NET_M3", "ABOVE_AREA_M2", "UNCHANGED_AREA_M2")),
      "two surfaces: small strips give the same totals as one strip")
check(a_big is not None and a_small is not None and np.array_equal(a_big, a_small), "two surfaces: the difference map is identical")
check(a_big is not None and np.allclose(a_big[a_big != -9999], (zc - 98.0)[a_big != -9999], atol=1e-4), "two surfaces: the difference map is top minus base")
# peak memory of a 10000 x 10000 pair (5.5 GB before) is measured in the proof scripts: too slow for a test

# =============================================================================================================
print("--- 3: GWR and Moran")
rng = np.random.default_rng(3)


def gdata(m):
    xy = rng.uniform(0, 10000, size=(m, 2))
    x1, x2 = rng.normal(size=m), rng.normal(size=m)
    y = 2 + (1 + xy[:, 0] / 5000.0) * x1 - 0.5 * x2 + rng.normal(size=m) * 0.5
    return xy, y, np.column_stack([x1, x2])


xy, y, X = gdata(400)
bw = 1800.0
m1 = G.GWR(xy, y, X, ["a", "b"], G.FIXED_GAUSSIAN)
res1 = m1.fit(bw)
Xc = np.column_stack([np.ones(len(y)), X])
exp = np.empty((len(y), 3))
for i in range(len(y)):                                          # the textbook formula, point by point
    d = np.hypot(*(xy - xy[i]).T)
    w = np.exp(-0.5 * (d / bw) ** 2)
    exp[i] = np.linalg.solve(Xc.T @ (Xc * w[:, None]), Xc.T @ (w * y))
check(np.allclose(res1["beta"], exp, rtol=1e-8, atol=1e-10), "GWR: the local coefficients equal the weighted least squares of numpy")
m2 = G.GWR(xy, y, X, ["a", "b"], G.FIXED_GAUSSIAN)
m2.block = 7
res2 = m2.fit(bw)
check(np.allclose(res1["beta"], res2["beta"], rtol=1e-9, atol=1e-12) and np.allclose(res1["resid"], res2["resid"], rtol=1e-9, atol=1e-12),
      "GWR: the block size changes no number (to 1e-9)")
stops = {"n": 0}


def stop_soon():
    stops["n"] += 1
    return stops["n"] > 2


m3 = G.GWR(xy, y, X, ["a", "b"], G.ADAPTIVE_BISQUARE, should_stop=stop_soon)
try:
    m3.search()
    cancelled = False
except G.Cancelled:
    cancelled = True
check(cancelled and stops["n"] <= 4, f"GWR: the bandwidth search stops at the next block when cancelled ({stops['n']} checks)")
seen = []
m4 = G.GWR(xy, y, X, ["a", "b"], G.ADAPTIVE_BISQUARE, progress=seen.append)
bw4 = m4.search()
m4.fit(bw4)
check(len(seen) > 5 and all(0 <= p <= 1.0001 for p in seen) and seen[-1] > 0.99,
      f"GWR: progress is reported during the search and the fit ({len(seen)} reports, last {seen[-1] if seen else None})")
per_eval, evals, total = m4.plan()
check(per_eval > 0 and evals >= 10 and total >= per_eval * evals, f"GWR plan: {evals} evaluations of {per_eval:.3f} s")
# through the tool: Cancel pressed 0.5 s after the start ends a 6000-feature run long before its 9 s
pts = QgsVectorLayer("Point?crs=EPSG:32637&field=v:double&field=x:double", "g", "memory")
xyb, yb, Xb = gdata(6000)
fs = []
for (px, py), vv, xx1 in zip(xyb, yb, Xb[:, 0]):
    f = QgsFeature(pts.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(px, py)))
    f.setAttributes([float(vv), float(xx1)])
    fs.append(f)
pts.dataProvider().addFeatures(fs)
QgsProject.instance().addMapLayer(pts)
t = time.time()
fb = Rec(cancel_after=0.5)
r, err, lines = run("biruni:ssgwr", {"INPUT": pts, "DEPENDENT": "v", "EXPLANATORY": ["x"], "KERNEL": 0, "BW_MODE": 0,
                                     "BANDWIDTH": 0, "OUTPUT": "memory:"}, fb)
el = time.time() - t
check(el < 4.0, f"ssgwr on 6000 features: Cancel after 0.5 s ends the run in {el:.1f} s (the whole run takes about 9 s)")
check(len(fb.marks) > 1, f"ssgwr: progress moved while it searched ({len(fb.marks)} updates)")
old_limit = ssr.LONG_RUN_SECONDS
ssr.LONG_RUN_SECONDS = 0.05
try:
    pts2 = QgsVectorLayer("Point?crs=EPSG:32637&field=v:double&field=x:double", "g2", "memory")
    xy2, y2, X2 = gdata(2000)
    fs = []
    for (px, py), vv, xx1 in zip(xy2, y2, X2[:, 0]):
        f = QgsFeature(pts2.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(px, py)))
        f.setAttributes([float(vv), float(xx1)])
        fs.append(f)
    pts2.dataProvider().addFeatures(fs)
    QgsProject.instance().addMapLayer(pts2)
    r, err, lines = run("biruni:ssgwr", {"INPUT": pts2, "DEPENDENT": "v", "EXPLANATORY": ["x"], "KERNEL": 0, "BW_MODE": 1,
                                         "BANDWIDTH": 100, "OUTPUT": "memory:"})
    check(r is not None and any(m.startswith("W:") and "expected to take about" in m for m in lines),
          "ssgwr: a run expected to be long is announced before it starts")
finally:
    ssr.LONG_RUN_SECONDS = old_limit
# Moran's I: permutations in blocks, the same numbers whatever the block (expected: the same generator by hand)
nm = 400
xym = np.random.default_rng(5).uniform(0, 100, size=(nm, 2))
vals = np.random.default_rng(6).normal(size=nm) + xym[:, 0] / 50
tree = wts._kd()(xym)
wm = wts.row_standardise((tree.sparse_distance_matrix(tree, 12.0, output_type="coo_matrix").tocsr() > 0).astype(float))
a = R.morans_i(vals, wm, permutations=99, seed=7)
old_cells = R.PERMUTATION_BLOCK_CELLS
R.PERMUTATION_BLOCK_CELLS = nm * 3                              # blocks of three permutations
try:
    b = R.morans_i(vals, wm, permutations=99, seed=7)
finally:
    R.PERMUTATION_BLOCK_CELLS = old_cells
zz = vals - vals.mean()
gen = np.random.default_rng(7)
by_hand = np.array([nm / wm.sum() * (zp @ (wm @ zp)) / (zz @ zz) for zp in (gen.permutation(zz) for _ in range(99))])
check(np.allclose(a["sim"], by_hand, rtol=1e-10) and np.array_equal(a["sim"], b["sim"]) and a["p"] == b["p"],
      "Moran: permutations in small blocks equal the one-block run and the permutations done by hand")

# =============================================================================================================
print("--- 4: Hot Spots distances")
for k in range(12):
    r_ = np.random.default_rng(100 + k)
    m_ = int(r_.integers(200, 3000))
    pts_ = [r_.uniform(0, 1000, size=(m_, 2)), np.vstack([r_.normal(500, 30, size=(m_ // 2, 2)), r_.uniform(0, 5000, size=(m_ - m_ // 2, 2))]),
            np.round(r_.uniform(0, 300, size=(m_, 2)))][k % 3]
    start, step = ac.default_bands(pts_, 10)
    ds = start + step * np.arange(10)
    ds_shuffled = list(ds[r_.permutation(10)])
    cap = float(r_.choice([2e3, 2e4, 2e5, 1e6, 4e6]))
    # expected: count every band (the way it was done) and keep the ones at or under the cap
    counts = np.asarray(wts.pair_count(pts_, ds))
    want = [d for d, c in zip(ds, counts) if c <= cap] or list(ds[:1])
    counts_s = {float(d): c for d, c in zip(ds, counts)}
    want_s = [d for d in ds_shuffled if counts_s[float(d)] <= cap] or list(ds_shuffled[:1])
    ok = ac.cap_bands(pts_, ds, cap) == want and ac.cap_bands(pts_, ds_shuffled, cap) == want_s
    check(ok, f"cap_bands set {k}: n={m_} cap={cap:.0f}: {len(want)} of 10 bands kept, same as counting every band")

# =============================================================================================================
print("--- 5: attribute tools")


def number(layer, order, field="num", tol=0.0):
    r, err, lines = run("biruni:numberfeatures", {"INPUT": layer, "FIELD": field, "ORDER": order, "TOLERANCE": tol,
                                                   "START": 1, "STEP": 1, "PREFIX": "", "OUTPUT": "memory:"})
    if r is None:
        return None, err, lines
    lyr = layer_of(r)
    fld = [n_ for n_ in lyr.fields().names() if n_ not in ("name", "v")]
    got = {f["name"]: f[fld[0]] for f in lyr.getFeatures()}
    return [k for k, v in sorted(got.items(), key=lambda kv: kv[1])], fld, lines


def grid_points(jx, jy, seed, rows=6, cols=8):
    random.seed(seed)
    return mem("Point", "EPSG:32637", [(f"POINT({c * 100 + random.uniform(-jx, jx)} {1000 - r_ * 100 + random.uniform(-jy, jy)})",
                                         [f"p{r_}{c}", 0.0]) for r_ in range(rows) for c in range(cols)])


want_rows = [f"p{r_}{c}" for r_ in range(6) for c in range(8)]
for seed in range(3):
    seq, fld, lines = number(grid_points(5, 20, seed), 0)
    check(seq == want_rows, f"number_features: a 6 x 8 grid of points with 20 m of jitter in y is read row by row (seed {seed})")
seq, fld, lines = number(grid_points(20, 5, 1), 2)
check(seq == [f"p{r_}{c}" for c in range(8) for r_ in range(6)], "number_features: the same grid read column by column")
seq, fld, lines = number(grid_points(0, 0, 0), 1)
check(seq == [f"p{r_}{c}" for r_ in range(6) for c in reversed(range(8))], "number_features: an exact grid is unchanged (right to left)")
Q = mem("Polygon", "EPSG:32637", [(sq(c * 100, 1000 - r_ * 100, 90), [f"q{r_}{c}", 0.0]) for r_ in range(3) for c in range(3)])
seq, fld, lines = number(Q, 0)
check(seq == [f"q{r_}{c}" for r_ in range(3) for c in range(3)], "number_features: polygons are unchanged")
seq, fld, lines = number(Q, 0, field="   ")
check(fld == ["num"], f"number_features: a blank field name becomes 'num' ({fld})")
one = mem("Point", "EPSG:32637", [("POINT(1 1)", ["only", 0.0])])
check(number(one, 0)[0] == ["only"], "number_features: one point is numbered")


def geo(layer, method, area_unit=0, length_unit=0):
    r, err, lines = run("biruni:geometryattributes", {"INPUT": layer, "METHOD": method, "AREA_UNIT": area_unit,
                                                      "LENGTH_UNIT": length_unit, "DECIMALS": 3, "OUTPUT": "memory:"})
    return (rows_of(r) if r else None), err, lines


S = mem("Polygon", "EPSG:32637", [(sq(500000, 2000000), ["utm100", 1.0])])
t = pyproj.Transformer.from_crs("EPSG:32637", "EPSG:4326", always_xy=True)
lon, lat = zip(*[t.transform(x_, y_) for x_, y_ in [(500000, 2000000), (500100, 2000000), (500100, 2000100), (500000, 2000100)]])
geod_area, geod_perim = pyproj.Geod(ellps="WGS84").polygon_area_perimeter(lon, lat)
rws, err, lines = geo(S, 0)
check(rws is not None and abs(rws[0]["area_m2"] - abs(geod_area)) < 0.01 and abs(rws[0]["perim_m"] - geod_perim) < 0.01,
      f"geometry_attributes, ellipsoid, UTM square: {rws and rws[0]['area_m2']} m2 against pyproj Geod {abs(geod_area):.3f}")
check(any("ellipsoid" in m and "0.1%" in m for m in lines), "geometry_attributes: the ellipsoid method is explained")
rws, err, lines = geo(S, 1)
check(rws is not None and rws[0]["area_m2"] == 10000.0 and any("flat" in m.lower() and "grid" in m for m in lines),
      "geometry_attributes, flat: the grid area, and the message says so")
GEO = mem("Polygon", "EPSG:4326", [("POLYGON((40 30,41 30,41 31,40 31,40 30))", ["n30", 0.0])])
a_, p_ = pyproj.Geod(ellps="WGS84").polygon_area_perimeter([40, 41, 41, 40], [30, 30, 31, 31])
rws, err, lines = geo(GEO, 0, 2, 1)
check(rws is not None and abs(rws[0]["area_km2"] - abs(a_) / 1e6) < 0.01, f"geometry_attributes, degrees on the ellipsoid: {rws and rws[0]['area_km2']} km2 against {abs(a_) / 1e6:.3f}")
rws, err, lines = geo(GEO, 1)
check(rws is None and err and "geographic" in err, "geometry_attributes: flat measures on degrees stop with a message (they gave 12 billion m2)")
NOCRS = mem("Polygon", "", [(sq(0, 0), ["nocrs", 0.0])])
rws, err, lines = geo(NOCRS, 0)
check(rws is None and err and "no coordinate system" in err, "geometry_attributes: no CRS and the ellipsoid method stop with a message (they gave NaN)")
rws, err, lines = geo(NOCRS, 1)
check(rws is not None and rws[0]["area_m2"] == 10000.0 and any(m.startswith("W:") and "no coordinate system" in m for m in lines),
      "geometry_attributes: no CRS and flat measure in the layer's own units, with a warning")
INV = mem("Polygon", "EPSG:32637", [("POLYGON((500000 2000000,500100 2000000,500100 2000100,500000 2000000,500100 2000100,500000 2000100,500000 2000000))", ["twisted", 1.0]),
                                    (sq(500400, 2000000), ["ok", 2.0])])
rws, err, lines = geo(INV, 0)
check(rws is not None and any(m.startswith("W:") and "invalid geometry" in m for m in lines), "geometry_attributes: an invalid polygon is named in a warning")
# the coordinate lines that parse_pairs reads: thousands, decimal commas, Arabic digits, Swiss apostrophes
want_pair = [[667000.5, 2730000.2]]
for text in ("667000.5 2730000.2", "667,000.5 2,730,000.2", "667000,5 2730000,2", "7 667,000.5 2,730,000.2",
             "100,667000.5,2730000.2", "667'000.5 2'730'000.2",
             "٦٦٧٬٠٠٠٫٥ ٢٬٧٣٠٬٠٠٠٫٢"):
    check(pairs(text) == want_pair, f"parse_pairs: {text!r} -> {pairs(text)}")
check(pairs("46,7 24,7") == [[46.7, 24.7]], "parse_pairs: degrees with decimal commas")
check(pairs("667,000 2,730,000") == [[667000.0, 2730000.0]], "parse_pairs: whole numbers with thousands commas")
check(pairs("-12,345.5 -2,345.25") == [[-12345.5, -2345.25]], "parse_pairs: negative thousands")
check(pairs("46.7,24.7") == [[46.7, 24.7]] and pairs("10, 20") == [[10.0, 20.0]] and pairs("512000,2734000") == [[512000.0, 2734000.0]],
      "parse_pairs: the comma-separated pairs that were right are unchanged")

# =============================================================================================================
print("--- 6: extents of one point or one straight line")
pt = QgsRectangle(10, 20, 10, 20)
vline = QgsRectangle(10, 20, 10, 50)
area = QgsRectangle(0, 0, 4, 2)
check(pt.isEmpty() and vline.isEmpty(), "QGIS says isEmpty() for a point and for a straight line (why this audit exists)")
check(xc.has_place(pt) and xc.has_place(vline) and xc.has_place(area), "has_place: a point, a line and an area are places")
check(not xc.has_place(None) and not xc.has_place(QgsRectangle()), "has_place: None and the null rectangle are not")
check(not xc.has_place(mem("Point", "EPSG:32637", []).extent()), "has_place: the extent of an empty layer is not")
check(xc.has_place(QgsRectangle(0, 0, 0, 0)) and not QgsRectangle(0, 0, 0, 0).isNull(), "has_place: a point at 0,0 is a place")
w = xc.with_room(pt)
check(w.width() == 200 and w.height() == 200 and w.center().x() == 10 and w.center().y() == 20, "with_room: a point gets 100 m on every side")
w = xc.with_room(pt, geographic=True)
check(abs(w.width() - 0.002) < 1e-12, "with_room: a point in degrees gets 0.001")
w = xc.with_room(vline)
check(w.width() > 0 and w.height() == 30 and w.xMinimum() < 10 < w.xMaximum(), "with_room: a vertical line gets a width and keeps its length")
check(xc.with_room(area).toString() == area.toString() and xc.with_room(None) is None, "with_room: an area is unchanged, None gives None")
check(xc.union([pt, QgsRectangle(), vline]).toString() == QgsRectangle(10, 20, 10, 50).toString(), "union: a point and a line combine")

from biruni import mapsheet  # noqa: E402
from biruni.map_studio import auto_layout  # noqa: E402
from biruni.mapbook import book, pages  # noqa: E402
from biruni.algorithms import whatsapp_locations as wl  # noqa: E402
from biruni.arcgis import writer as aw  # noqa: E402

prj = QgsProject()
prj.setCrs(QgsCoordinateReferenceSystem("EPSG:32638"))
one_pt = QgsVectorLayer("Point?crs=EPSG:32638&field=a:int", "one", "memory")
f = QgsFeature(one_pt.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(667000.5, 2730000.2)))
one_pt.dataProvider().addFeatures([f])
one_pt.updateExtents()
prj.addMapLayer(one_pt)
e = mapsheet._layers_extent(prj)
check(xc.has_place(e) and abs(e.center().x() - 667000.5) < 1e-6, "map sheet: the extent of a project with one point is that point")
e = auto_layout.data_extent(prj, [one_pt], prj.crs())
check(xc.has_area(e) and e.contains(QgsPointXY(667000.5, 2730000.2)), f"map studio: one point gets a window around it ({e.width():.0f} x {e.height():.0f} m)")
two_pts = QgsVectorLayer("Point?crs=EPSG:32638&field=a:int", "two", "memory")
fs = []
for px, py in ((667000.0, 2730000.0), (667000.0, 2731000.0)):          # on one vertical line
    g = QgsFeature(two_pts.fields())
    g.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(px, py)))
    fs.append(g)
two_pts.dataProvider().addFeatures(fs)
two_pts.updateExtents()
prj.addMapLayer(two_pts)
e = auto_layout.data_extent(prj, [two_pts], prj.crs())
check(xc.has_area(e) and e.height() >= 1000, f"map studio: points on one line get a window ({e.width():.0f} x {e.height():.0f} m)")
e = mapsheet._layers_extent(prj)
check(e.yMinimum() <= 2730000.0 and e.yMaximum() >= 2731000.0, "map sheet: the point layer and the line layer combine")
# whatsapp: one location is the project area (Riyadh lon 46.65, lat 24.69)
wprj = QgsProject()
wl_layer = QgsVectorLayer("Point?crs=EPSG:4326&field=a:int", "wa", "memory")
f = QgsFeature(wl_layer.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(46.7, 24.7)))
wl_layer.dataProvider().addFeatures([f])
wl_layer.updateExtents()
wprj.addMapLayer(wl_layer)
c = wl.project_area_wgs84(wprj)
check(c is not None and abs(c[0] - 24.7) < 1e-6 and abs(c[1] - 46.7) < 1e-6, f"whatsapp: one point is the project area ({c})")
# map book: the UTM zone of one point; a vertical line still gets its pages
gprj = QgsProject()
gprj.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
gl = QgsVectorLayer("Point?crs=EPSG:4326&field=a:int", "g", "memory")
f = QgsFeature(gl.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(46.7, 24.7)))
gl.dataProvider().addFeatures([f])
gl.updateExtents()
gprj.addMapLayer(gl)
check(book.work_crs(gprj, [gl]).authid() == "EPSG:32638", f"map book: one point decides the UTM zone ({book.work_crs(gprj, [gl]).authid()})")
cover = pages.DataCover([QgsGeometry.fromWkt("LINESTRING(1000 0,1000 2500)")])
method, cells, plain = pages.grid_cells(cover, 1000.0, 1000.0)
check(len(cells) >= 3, f"map book: a straight vertical line still needs pages ({len(cells)} cells)")
cover2 = pages.DataCover([QgsGeometry.fromWkt("LINESTRING(1000 0,1000 2500)"), QgsGeometry.fromWkt("LINESTRING(3000 0,3000 2500)")])
check(cover2.extent.width() == 2000 and cover2.extent.height() == 2500, "map book: two vertical lines combine into one extent")
# ArcGIS project: the view of one point has a size
cam = aw._camera(QgsRectangle(667000, 2730000, 667000, 2730000), QgsCoordinateReferenceSystem("EPSG:32638"))
check(cam is not None and cam["viewportWidth"] > 0 and cam["viewportHeight"] > 0, "ArcGIS writer: one point gets a view with a size")
# guess_crs: an extent that is one point still ranks by distance
r, err, lines = run("biruni:guesscrs", {"TEXT": "667000.5 2730000.2", "EXTENT": "46.7,46.7,24.7,24.7 [EPSG:4326]",
                                        "ASSIGN": False, "OUTPUT": "memory:"})
gr = rows_of(r) if r else []
check(bool(gr) and gr[0]["distance_km"] is not None and gr[0]["distance_km"] < 20, f"guess_crs: an extent that is one point is used ({gr[0]['distance_km'] if gr else err})")
check(not any("No location given" in m for m in lines), "guess_crs: no 'No location given' warning for it")

# =============================================================================================================
ctx.temporaryLayerStore().removeAllMapLayers()
QgsProject.instance().clear()                     # let go of every raster and layer before the folder is removed
for name in list(globals()):                      # every name that still holds a layer, a result or its parameters
    if isinstance(globals()[name], (QgsRasterLayer, QgsVectorLayer, dict)) and not name.startswith("__"):
        globals().pop(name)
import gc as garbage  # noqa: E402

garbage.collect()
app.exitQgis()
shutil.rmtree(OWN, ignore_errors=True)
print()
if failures:
    print(f"{len(failures)} FAILED:")
    for m in failures:
        print("  -", m)
    sys.exit(1)
print("ALL PASS")
