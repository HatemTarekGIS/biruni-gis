"""Regression tests for the fixes made in the Edit and Quality tabs (each one failed before the fix).

Run:  engine\\bin\\python-qgis.bat tests\\test_edit_quality_fixes.py
"""
import math
import os
import random
import re
import sys
import tempfile

import pyproj
import shapely
from shapely import wkt as swkt

from qgis.core import (NULL, QgsApplication, QgsCoordinateReferenceSystem, QgsDistanceArea, QgsFeature, QgsGeometry,
                       QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import QDate

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import arabic_text_tools as att  # noqa: E402
from biruni.algorithms import clean_table as ct  # noqa: E402
from biruni.coverage import core as cov  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="eqfix_")
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


class FB(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def pushInfo(self, m):
        self.lines.append(m)

    def pushWarning(self, m):
        self.lines.append("W: " + m)


def run(alg, params):
    fb = FB()
    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    try:
        return True, processing.run(alg, params, context=ctx, feedback=fb), fb.lines
    except Exception as e:  # noqa: BLE001
        return False, str(e).strip().splitlines()[-1] if str(e).strip() else repr(e), fb.lines


def layer(uri, rows, name="t"):
    lyr = QgsVectorLayer(uri, name, "memory")
    feats = []
    for wkt, attrs in rows:
        f = QgsFeature(lyr.fields())
        if wkt:
            f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes(list(attrs))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    return lyr


def ground(crs=WGS84):
    da = QgsDistanceArea()
    da.setSourceCrs(crs, QgsProject.instance().transformContext())
    da.setEllipsoid("EPSG:7030" if crs.authid() == "EPSG:4326" else crs.ellipsoidAcronym() or "EPSG:7030")
    return da


# ---- 1. ground_grid: a single point (flat extent) used the factor of (0, 0) ------------------------------------
pt = layer("PointZ?crs=EPSG:32636&field=id:int", [("POINT Z(301500 3302000 5)", [1])])
ok, res, _ = run("biruni:groundgrid", {"INPUT": pt, "DIRECTION": 0, "FACTOR_MODE": 0, "FACTOR": 1.0, "HEIGHT": 0.0,
                                       "GEOID": 0.0, "ORIGIN_MODE": 1, "ROTATION": 0.0, "OUTPUT": "memory:"})
lon, lat = pyproj.Transformer.from_crs(32636, 4326, always_xy=True).transform(301500, 3302000)
want = pyproj.Proj(pyproj.CRS.from_epsg(32636)).get_factors(lon, lat).meridional_scale
check(ok and abs(res["SCALE_FACTOR"] - want) < 3e-7, f"ground grid, one point: factor {res['SCALE_FACTOR']:.9f} "
      f"(pyproj {want:.9f})" if ok else f"ground grid failed: {res}")
line = layer("Point?crs=EPSG:32636&field=id:int", [("POINT(301000 3302000)", [1]), ("POINT(302000 3302000)", [2])])
ok, res, _ = run("biruni:groundgrid", {"INPUT": line, "DIRECTION": 0, "FACTOR_MODE": 0, "FACTOR": 1.0, "HEIGHT": 0.0,
                                       "GEOID": 0.0, "ORIGIN_MODE": 1, "ROTATION": 0.0, "OUTPUT": "memory:"})
check(ok and abs(res["SCALE_FACTOR"] - want) < 3e-7, "ground grid, points on one line: the factor at their middle")

# ---- 2. subdivide on a layer in degrees: parts measured on the ground --------------------------------------------
sq = "POLYGON((31.0 30.0, 31.01 30.0, 31.01 30.01, 31.0 30.01, 31.0 30.0))"
geo = layer("Polygon?crs=EPSG:4326&field=id:int", [(sq, [1])])
da = ground()
total = da.measureArea(QgsGeometry.fromWkt(sq))
ok, res, _ = run("biruni:subdividepolygon", {"INPUT": geo, "MODE": 0, "PARTS": 4, "AREA": 500.0, "DIRECTION": 1,
                                             "BEARING": 0.0, "REVERSE": False, "OUTPUT": "memory:"})
areas = [da.measureArea(f.geometry()) for f in res["OUTPUT"].getFeatures()] if ok else []
check(ok and len(areas) == 4 and max(abs(a - total / 4) for a in areas) < total * 2e-5,
      f"four equal parts on the ground ({[round(a, 1) for a in areas]} of {total:.1f} m2)")
ok, res, _ = run("biruni:subdividepolygon", {"INPUT": geo, "MODE": 1, "PARTS": 4, "AREA": 100000.0, "DIRECTION": 1,
                                             "BEARING": 0.0, "REVERSE": False, "OUTPUT": "memory:"})
areas = [da.measureArea(f.geometry()) for f in res["OUTPUT"].getFeatures()] if ok else []
check(ok and len(areas) == 11 and all(abs(a - 100000.0) < 2.0 for a in areas[:10]),
      f"parts of 100000 m2 asked: {[round(a, 1) for a in areas[:3]]} ...")

# ---- 3. deed against survey on a layer in degrees ---------------------------------------------------------------
deed = "شمالاً: شارع عرض 15م بطول 20 متر\nجنوباً: قطعة 2 بطول 20 متر\nشرقاً: قطعة 3 بطول 30 متر\nغرباً: قطعة 4 بطول 30 متر"
wkt = "POLYGON((31.0 30.0, 31.0002 30.0, 31.0002 30.0003, 31.0 30.0003, 31.0 30.0))"
sg = layer("Polygon?crs=EPSG:4326&field=id:int", [(wkt, [1])])
ok, res, _ = run("biruni:deedvssurvey", {"INPUT": sg, "TEXT": deed + "\nالمساحة 600 م2", "ABS_TOL": 0.1, "PCT_TOL": 0.5,
                                         "AREA_TOL": 1.0, "SIDES": "memory:", "OUTPUT": "memory:"})
want_area = da.measureArea(QgsGeometry.fromWkt(wkt))
f = next(res["OUTPUT"].getFeatures()) if ok else None
check(ok and abs(f["survey_area"] - want_area) < 0.01 and f["survey_area"] > 100,
      f"deed against survey in degrees: area {f['survey_area'] if ok else res} m2 (on the ground {want_area:.3f})")
sides = sorted(round(s["survey_length"], 2) for s in res["SIDES"].getFeatures()) if ok else []
check(sides and abs(sides[0] - 19.30) < 0.01 and abs(sides[-1] - 33.26) < 0.01, f"... and its sides {sides}")

# ---- 4. Hijri dates: a Gregorian-looking date is not a Hijri one -----------------------------------------------
vals = ["1445/09/01", "2024/03/11", "1699/01/01", "1700/01/01", "١٤٤٦/٠١/٠١ هـ", "", NULL, "x"]
hl = layer("None?field=d:string", [(None, [v]) for v in vals])
ok, res, _ = run("biruni:hijridates", {"INPUT": hl, "FIELD": "d", "DIRECTION": 1, "NEW_FIELD": "g",
                                       "PATTERN": "yyyy/mm/dd", "ARABIC": False, "SUFFIX": True, "OUTPUT": "memory:"})
out = [(f["g"].toString("yyyy-MM-dd") if hasattr(f["g"], "toString") else None, f["g_ok"])
       for f in res["OUTPUT"].getFeatures()] if ok else []
check(ok and out[0][0] == "2024-03-11" and out[1] == (None, "not a date") and out[3] == (None, "not a date")
      and out[4][0] == "2024-07-07",
      f"Hijri to Gregorian: 1445/09/01 gives 2024-03-11, 2024/03/11 is refused ({out[:5]})")
check(ok and out[2][0] is not None and out[5] == (None, "") and out[6] == (None, "") and out[7][1] == "not a date",
      "... the last Hijri year, empty cells and text")
# the memo per distinct value gives what the plain conversion gives
rnd = random.Random(5)
gv = [f"{rnd.randint(1990, 2040)}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}" for _ in range(40)] * 5
gl = layer("None?field=d:string", [(None, [v]) for v in gv])
ok, res, _ = run("biruni:hijridates", {"INPUT": gl, "FIELD": "d", "DIRECTION": 2, "NEW_FIELD": "h",
                                       "PATTERN": "yyyy/mm/dd", "ARABIC": False, "SUFFIX": False, "OUTPUT": "memory:"})
rows = [(f["d"], f["h"], f["h_ok"]) for f in res["OUTPUT"].getFeatures()] if ok else []
plain = [att.HijriDates._convert(v, False, "yyyy/mm/dd", False, False, "exact", "approximate (±1 day)", "not a date")
         for v in gv]
check(ok and len(rows) == 200 and all(r[1] == p[0] and r[2] == p[1] for r, p in zip(rows, plain)),
      "Gregorian to Hijri on 200 rows with repeats: same as converting each one alone")

# ---- 5. clean table: Persian keeps its half-space; the fast path changes nothing else --------------------------
persian = "می‌شود"
check(ct.clean_text(persian) == (persian, []), "a Persian word keeps its zero-width non-joiner")
check(ct.clean_text("ا‌ب")[0] == "اب" and ct.clean_text("a​b")[0] == "ab",
      "... while stray invisible characters are still removed")
alphabet = ["ا", "ب", "ة", "ي", "ى", "پ", "ک", "ی", "٠", "٣", "٩", "۴", "5", "a", "Z", "é", " ", " ", "\t", " ",
            "​", "‌", "‍", "‏", "ـ", "٫", "٬", ",", ".", "-", "_", "/", "ـ", "ً"]
words = ["", "-", "--", "N/A", "na", "NULL", "none", "لا يوجد", "0", "0.0", " 0", "؟", "…", "x"]
rnd = random.Random(11)
samples = [rnd.choice(words) if rnd.random() < 0.15 else "".join(rnd.choice(alphabet) for _ in range(rnd.randint(1, 9)))
           for _ in range(4000)]
flag_sets = [dict(), dict(placeholders=False), dict(zero=True), dict(invisible=False, spaces=False),
             dict(digits=False), dict(letters=True), dict(case=1)]
fast = [[ct.clean_text(s, **kw) for s in samples] for kw in flag_sets]
saved = ct._DIRTY
ct._DIRTY = re.compile("")                  # every value takes the full path
try:
    slow = [[ct.clean_text(s, **kw) for s in samples] for kw in flag_sets]
finally:
    ct._DIRTY = saved
check(fast == slow, "clean_text: the fast path gives the full path's answer on 28,000 random cells")

# the algorithm with its memo gives the same cells as cleaning each cell alone
rnd = random.Random(3)
pool = [s for s in samples[:60]]
cells = [rnd.choice(pool) for _ in range(1500)]
tl = layer("None?field=a:string&field=b:string", [(None, [c, c]) for c in cells])
ok, res, _ = run("biruni:cleantable", {"INPUT": tl, "CONVERT": False, "OUTPUT": "TEMPORARY_OUTPUT",
                                       "CHANGES": "TEMPORARY_OUTPUT"})
o = res["OUTPUT"] if ok else None
if isinstance(o, str):
    o = QgsProcessingContext().getMapLayer(o)
got = [f["a"] for f in o.getFeatures()] if o is not None else []
want_cells = [ct.clean_text(c)[0] for c in cells]
check(len(got) == 1500 and [None if g in (NULL, None) else g for g in got] == want_cells,
      "clean table on 1,500 rows with repeats: the same cells as cleaning each alone")

# ---- 6. arabic text doctor: the memo does not change an answer -----------------------------------------------
moj = "شارع الملك فهد".encode("utf-8").decode("cp1252", errors="ignore")
texts = ["شارع ١٥ مايو", "ﺍﻟﻘﺎﻫﺮﺓ", "ةرهاقلا", "مـــرحبا", "Straße 12", "", moj, "شارع ١٥ مايو"] * 25
al = layer("None?field=t:string", [(None, [t]) for t in texts])
ok, res, _ = run("biruni:arabictextdoctor", {"INPUT": al, "FIELDS": ["t"], "MOJIBAKE": True, "REVERSED": True,
                                             "FORMS": True, "DIGITS": 1, "TATWEEL": True, "OUTPUT": "memory:"})
if ok:
    got = [f["t"] for f in res["OUTPUT"].getFeatures()]
    alone = [att._repair(t, False, True, True, True, 1, True)[0] if t else t for t in texts]
    check(got == alone, "Arabic text doctor on 200 rows with repeats: the same texts as repairing each alone")
else:
    check(False, f"Arabic text doctor: {res}")

# ---- 7. field to finish: a point without a height is still a point -------------------------------------------
csvp = os.path.join(TMP, "pts.csv")
with open(csvp, "w", encoding="utf-8") as fh:
    fh.write("1,3300000,300000,10.5,BLDG B\n2,3300000,300020,10.6,BLDG\n3,3300010,300020,10.7,BLDG\n"
             "4,3300010,300000,10.5,BLDG CLO\n5,3300050,300050,12.0,TREE\n6,3300060,300060,,KERB1 B\n7,3300070,300070,1,KERB1 E\n")
lib = os.path.join(TMP, "codes.csv")
with open(lib, "w", encoding="utf-8") as fh:
    fh.write("code,layer,description,type\nBLDG,Buildings,Building,polygon\nKERB,Kerbs,Kerb line,line\nTREE,Trees,Tree,point\n")
ok, res, _ = run("biruni:fieldtofinish", {"INPUT": csvp, "FORMAT": 1, "CODES": lib, "CRS": QgsCoordinateReferenceSystem("EPSG:32636"),
                                          "POINTS": "memory:", "LINES": "memory:", "POLYGONS": "memory:"})
pts = [f["point"] for f in res["POINTS"].getFeatures()] if ok else []
lines = [(f["points"], round(f["length"], 3)) for f in res["LINES"].getFeatures()] if ok else []
check(ok and len(pts) == 7 and "6" in pts and lines == [(2, 14.142)],
      f"field to finish: 7 points kept (the one without a height too), kerb of 2 points {lines}")

# ---- 8. coverage doctor: cleaning keeps the heights --------------------------------------------------------------
zl = layer("PolygonZ?crs=EPSG:32636&field=id:int", [
    ("POLYGON Z((0 0 70, 10 0 70, 10 10 70, 0 10 70, 0 0 70))", [1]),
    ("POLYGON Z((9.8 0 20, 20 0 20, 20 10 20, 9.8 10 20, 9.8 0 20))", [2])])
QgsProject.instance().addMapLayer(zl)
r = cov.clean(zl, gap_width=0.5)
heights = {f["id"]: sorted({round(v.z(), 3) for v in f.geometry().vertices()}) for f in zl.getFeatures()}
check(r.changed >= 1 and heights == {1: [70.0], 2: [20.0]}, f"coverage doctor keeps each parcel's height {heights}")
zl.rollBack()

# ---- 9. compare layers ---------------------------------------------------------------------------------------------
oz = layer("PointZ?crs=EPSG:32636&field=k:string", [("POINT Z(0 0 5)", ["a"])])
nz = layer("PointZ?crs=EPSG:32636&field=k:string", [("POINT Z(0 0 9)", ["a"])])
ok, res, _ = run("biruni:comparelayers", {"OLD": oz, "NEW": nz, "KEY": "k", "TOLERANCE": 0.05, "SEARCH": 5.0,
                                          "UNCHANGED": True, "OUTPUT": "memory:", "REPORT": ""})
f = next(res["OUTPUT"].getFeatures()) if ok else None
check(ok and f["change_type"] == "reshaped", "compare: the same place at another height is a change")
fs = "Point?crs=EPSG:32636&field=k:string&field=owner:string"
old = layer(fs, [("POINT(0 0)", ["P1", "Ali"]), ("POINT(40 0)", [NULL, "y"]), ("POINT(60 0)", [NULL, "z"])])
new = layer(fs, [("POINT(0 0)", ["P1", "Ali"]), ("POINT(40 0)", [NULL, "y"]), ("POINT(90 0)", [NULL, "q"])])
ok, res, _ = run("biruni:comparelayers", {"OLD": old, "NEW": new, "KEY": "k", "TOLERANCE": 0.05, "SEARCH": 5.0,
                                          "UNCHANGED": True, "OUTPUT": "memory:", "REPORT": ""})
kinds = sorted(f["change_type"] for f in res["OUTPUT"].getFeatures()) if ok else []
check(ok and kinds == ["added", "deleted", "unchanged", "unchanged"],
      f"compare: features without a key are matched by place, not all deleted and added ({kinds})")
ok, res, _ = run("biruni:comparelayers", {"OLD": old, "NEW": new, "KEY": "nokey", "OUTPUT": "memory:", "REPORT": ""})
check(not ok and "nokey" in str(res), "compare: a key missing in a layer is said so")

# ---- 10. overlaps and gaps: same overlaps as a brute-force check; metres on the ground in degrees --------------
rnd = random.Random(21)
rects = []
for i in range(400):
    x, y = rnd.randint(0, 60) * 5.0, rnd.randint(0, 60) * 5.0
    rects.append((x, y, x + rnd.choice([5.0, 10.0, 15.0]), y + rnd.choice([5.0, 10.0])))
rl = layer("Polygon?crs=EPSG:32636&field=id:int", [
    (f"POLYGON(({a} {b},{c} {b},{c} {d},{a} {d},{a} {b}))", [i]) for i, (a, b, c, d) in enumerate(rects)])
ok, res, _ = run("biruni:overlapsgaps", {"INPUT": rl, "MIN_AREA": 0.0, "MAX_GAP": 0.0, "OVERLAPS": "memory:", "GAPS": "memory:"})
fid = {f["id"]: f.id() for f in rl.getFeatures()}
brute = {}
boxes = [shapely.box(*r) for r in rects]
for i in range(len(boxes)):
    for j in range(i + 1, len(boxes)):
        a = boxes[i].intersection(boxes[j]).area
        if a > 1e-9:
            brute[(fid[i], fid[j])] = a
got = {(f["a_fid"] if "a_fid" in f.fields().names() else f.attributes()[0], f.attributes()[1]): f.attributes()[2]
       for f in res["OVERLAPS"].getFeatures()} if ok else {}
check(ok and set(got) == set(brute) and all(abs(got[k] - brute[k]) < 1e-6 for k in brute),
      f"overlaps: the {len(brute)} overlapping pairs of 400 rectangles, areas the same as shapely")
g2 = layer("Polygon?crs=EPSG:4326&field=id:int", [
    ("POLYGON((31.0 30.0, 31.001 30.0, 31.001 30.001, 31.0 30.001, 31.0 30.0))", [1]),
    ("POLYGON((31.0005 30.0, 31.0015 30.0, 31.0015 30.001, 31.0005 30.001, 31.0005 30.0))", [2])])
ok, res, _ = run("biruni:overlapsgaps", {"INPUT": g2, "MIN_AREA": 0.0, "MAX_GAP": 0.0, "OVERLAPS": "memory:", "GAPS": "memory:"})
inter = QgsGeometry.fromWkt("POLYGON((31.0005 30.0, 31.001 30.0, 31.001 30.001, 31.0005 30.001, 31.0005 30.0))")
f = next(res["OVERLAPS"].getFeatures()) if ok else None
check(ok and abs(f.attributes()[2] - da.measureArea(inter)) < 0.01 and f.attributes()[2] > 1000,
      f"overlaps in degrees: {f.attributes()[2] if ok else res} m2 on the ground ({da.measureArea(inter):.2f})")

# ---- 11. traverse: rows left out are said ----------------------------------------------------------------------
tbl = layer("None?field=o:int&field=b:string&field=d:double",
            [(None, [1, "N 0 E", 100.0]), (None, [2, NULL, 50.0]), (None, [3, "N 90 E", 100.0]), (None, [4, "S 0 E", 100.0]),
             (None, [5, "N 0 E", NULL]), (None, [6, "S 90 W", 100.0])])
ok, res, log = run("biruni:traverse", {"INPUT": tbl, "BEARING_FIELD": "b", "DISTANCE_FIELD": "d", "ORDER_FIELD": "o",
                                       "START": "0,0 [EPSG:32636]", "OUTPUT": "memory:"})
check(ok and any("2 rows without a bearing or a distance" in m for m in log), f"traverse: the 2 skipped rows are reported {log[:2]}")

# ---- 12. no layer object lives in a closure: the guard looks the layer up when it needs it -------------------------
from biruni.georules import guard as gd  # noqa: E402

gl = layer("Polygon?crs=EPSG:32636&field=id:int", [("POLYGON((0 0,1 0,1 1,0 1,0 0))", [1])])
QgsProject.instance().addMapLayer(gl)
g = gd.Guard(None)
g.watch(gl)
lid = gl.id()
check(lid in g.watched and g.watched[lid] is True, "the guard keeps the layer's id, not the layer")
QgsProject.instance().removeMapLayer(lid)
for _ in range(3):
    app.processEvents()
g._later.append(gd._Later(g, lid, ({}, {}, {}, [])))
g._later[-1].run()                       # a restore for a layer that is gone: nothing happens, nothing is raised
check(not g._later, "a set-aside edit for a layer that is gone is dropped quietly")
g.uninstall()

# ---- 13. the Charter window: a theme change after the window was destroyed is harmless ------------------------
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QMainWindow  # noqa: E402
from biruni.charter import dialog as cw  # noqa: E402
from biruni.theme import TOKENS  # noqa: E402


class Bar:
    def __getattr__(self, name):
        return lambda *a, **k: None


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.active = None

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return Bar()

    def activeLayer(self):
        return self.active


class Theme:
    mode = "light"

    def __init__(self):
        self._listeners = []

    def tokens(self):
        return TOKENS[self.mode]

    def on_change(self, fn):
        self._listeners.append(fn)

    def fire(self):
        for fn in list(self._listeners):
            fn()


class Plugin:
    def __init__(self):
        self.iface = Iface()
        self.theme = Theme()


plugin = Plugin()
pl = layer("Polygon?crs=EPSG:32636&field=id:int", [("POLYGON((0 0,1 0,1 1,0 1,0 0))", [1])], name="parcels")
QgsProject.instance().addMapLayer(pl)
plugin.iface.active = pl
w = cw.open_charter(plugin, "fields", pl)
w.ask = False
plugin.theme.fire()
check(True, "theme change with the Charter window open")
sip.delete(w)                            # destroyed without a close event: what raised "wrapped C/C++ object ... deleted"
try:
    plugin.theme.fire()
    check(True, "theme change after the Charter window was destroyed: no error")
except RuntimeError as e:
    check(False, f"theme change after the window was destroyed raised {e}")
check(not plugin.theme._listeners, "... and the dead window left the theme's listeners")
w2 = cw.open_charter(plugin, "fields", pl)
w2.ask = False
check(w2 is not w and len(plugin.theme._listeners) == 1, "the next button opens a new window with one listener")
w2.close()
app.processEvents()
check(not cw._WINDOWS and not plugin.theme._listeners, "closing forgets the window and its listener")

print()
if failures:
    print(f"{len(failures)} FAILED:")
    for m in failures:
        print("  -", m)
    sys.exit(1)
print("ALL PASS")
