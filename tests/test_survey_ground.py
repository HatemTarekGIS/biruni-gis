"""Survey tools give true figures: the side of a traverse curve, ground metres in Web Mercator, degrees and feet
(traverse, COGO panel, Subdivide Parcel, setback check), the order field and impossible radii.

Reference values: a quarter circle worked by hand below, and QgsDistanceArea / pyproj geodesics on the ellipsoid.

Run:  engine\\bin\\python-qgis.bat tests\\test_survey_ground.py
"""
import math
import os
import sys
import time

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea,
                       QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingContext, QgsProcessingException,
                       QgsProcessingFeatureSourceDefinition, QgsProcessingFeedback, QgsProject, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.survey import cogo  # noqa: E402
from biruni.survey.cogo_geom import traverse_geometry  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one broken part must not hide the others
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


class Log(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def pushWarning(self, m):  # noqa: N802
        self.lines.append(m)

    def pushInfo(self, m):  # noqa: N802
        self.lines.append(m)


ctx = QgsProcessingContext()
ctx.setProject(QgsProject.instance())


def run(alg, params, fb=None):
    res = processing.run(alg, params, context=ctx, feedback=fb or Log())
    return {k: (ctx.getMapLayer(v) or v) if isinstance(v, str) else v for k, v in res.items()}


def near(a, b, tol):
    return a is not None and abs(a - b) <= tol


def ground(crs):
    da = QgsDistanceArea()
    da.setSourceCrs(QgsCoordinateReferenceSystem(crs), QgsProject.instance().transformContext())
    da.setEllipsoid("EPSG:7030")
    return da


def move(p, frm, to):
    tr = QgsCoordinateTransform(QgsCoordinateReferenceSystem(frm), QgsCoordinateReferenceSystem(to),
                                QgsProject.instance())
    return tr.transform(QgsPointXY(*p))


def table(rows, fields="brg:string&field=dist:string&field=rad:string&field=no:string"):
    lyr = QgsVectorLayer(f"None?field={fields}", "t", "memory")
    feats = []
    for r in rows:
        f = QgsFeature(lyr.fields())
        f.setAttributes(list(r))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


def traverse(tbl, crs, start, fb=None, **more):
    params = {"INPUT": tbl, "BEARING_FIELD": "brg", "DISTANCE_FIELD": "dist", "RADIUS_FIELD": "rad",
              "START": f"{start[0]},{start[1]} [{crs}]", "CRS": crs, "CLOSED": True, "ADJUST": False, "KIND": 0,
              "OUTPUT": "memory:", "POINTS": "memory:"}
    params.update(more)
    return run("biruni:traverse", params, fb)


# ---- the side of a curve -----------------------------------------------------------------------------------------
# Deed: from (500000, 3000000), travelling north (tangent azimuth 0), "curve to the left", radius 100 m, delta 90.
#   left means the centre is 100 m west of the start: (499900, 3000000)
#   chord azimuth = tangent - delta / 2 = 315, chord = 2 R sin 45 = 141.4213562
#   end = centre + 100 m north = (499900, 3000100)
#   mid-arc = centre + 100 (cos 45, sin 45) = (499970.7106781, 3000070.7106781): right of the chord
#   then 100 m south (to the centre) and 100 m east (home): a quarter disc, area pi 100^2 / 4 = 7853.98 m2
CHORD = "141.421356237"


def curve_side():
    start = (500000.0, 3000000.0)
    for radius in ("L 100", "-100", "يسار 100"):
        courses = [cogo.course_from_text("315", CHORD, radius), cogo.course_from_text("180", "100"),
                   cogo.course_from_text("90", "100")]
        t = cogo.Traverse(start, courses)
        v = t.vertices()
        mid = [p for p in v if p[2] == "arc"][0]
        check(near(t.points[1][0], 499900, 1e-6) and near(t.points[1][1], 3000100, 1e-6)
              and near(mid[0], 499970.7106781, 1e-5) and near(mid[1], 3000070.7106781, 1e-5),
              f"curve to the left ({radius}): end and mid-arc point of the worked example ({mid[0]:.4f}, "
              f"{mid[1]:.4f})")
        g = traverse_geometry(t, True)
        check(near(t.area(), math.pi * 2500, 1e-3) and near(g.area(), math.pi * 2500, 1e-3),
              f"curve to the left ({radius}): parcel area {t.area():.4f} = quarter disc 7853.9816")
    # the mirror image: a curve to the right from the same start
    courses = [cogo.course_from_text("45", CHORD, "100"), cogo.course_from_text("180", "100"),
               cogo.course_from_text("270", "100")]
    t = cogo.Traverse(start, courses)
    mid = [p for p in t.vertices() if p[2] == "arc"][0]
    check(near(mid[0], 500029.2893219, 1e-5) and near(mid[1], 3000070.7106781, 1e-5)
          and near(t.area(), math.pi * 2500, 1e-3), f"curve to the right: mirror image ({mid[0]:.4f}, {t.area():.2f})")
    res = traverse(table([("315", CHORD, "L 100", "1"), ("180", "100", "", "2"), ("90", "100", "", "3")]),
                   "EPSG:32637", start)
    g = next(res["OUTPUT"].getFeatures()).geometry()
    check(near(res["AREA"], math.pi * 2500, 1e-3) and near(g.area(), math.pi * 2500, 1e-2),
          f"the traverse tool draws the same parcel ({res['AREA']:.4f})")


def radius_too_small():
    for radius, dist in (("40", "100"), ("R 49", "100")):
        try:
            cogo.course_from_text("0", dist, radius)
            check(False, f"radius {radius} for a chord of {dist} is refused, not made a half circle")
        except ValueError:
            check(True, f"radius {radius} for a chord of {dist} is refused, not made a half circle")
    check(cogo.course_from_text("0", "141.43", "70.71").radius == 70.71, "a half circle with rounded figures is kept")
    check(near(cogo.course_from_text("0", "20", "100 ft").radius, 30.48, 1e-9), "a radius in feet is converted")
    try:
        traverse(table([("0", "100", "40", "1"), ("90", "10", "", "2"), ("180", "100", "", "3")]),
                 "EPSG:32637", (500000, 3000000))
        check(False, "the traverse tool refuses the impossible radius")
    except QgsProcessingException as e:
        check("radius" in str(e) and "1" in str(e), "the traverse tool names the row and the radius")


def order_field():
    # 12 courses round a 30 m square (10 m each), numbered as text and given out of order
    brg = ["0"] * 3 + ["90"] * 3 + ["180"] * 3 + ["270"] * 3
    rows = [(b, "10", "", str(i + 1)) for i, b in enumerate(brg)]
    rows.sort(key=lambda r: r[3])                                   # 1, 10, 11, 12, 2, ...
    res = traverse(table(rows), "EPSG:32637", (500000, 3000000), ORDER_FIELD="no")
    check(near(res["AREA"], 900, 1e-6), f"text order field sorted as numbers (area {res['AREA']:.1f} = 900)")
    log = Log()
    traverse(table([("0", "10", "", None), ("90", "10", "", "2"), ("180", "10", "", "1")]), "EPSG:32637",
             (500000, 3000000), log, ORDER_FIELD="no")
    check(any("order field" in m for m in log.lines), "a row without an order value is reported, not a crash")


SQUARE = [("0", "100", "", "1"), ("90", "100", "", "2"), ("180", "100", "", "3"), ("270", "100", "", "4")]


def ground_traverse():
    lonlat = (31.2, 30.0)                                           # Cairo
    for crs in ("EPSG:3857", "EPSG:32636", "EPSG:22992", "EPSG:2229"):
        place = lonlat if crs != "EPSG:2229" else (-118.2, 34.0)     # a foot-based system, at home
        start = move(place, "EPSG:4326", crs)
        res = traverse(table(SQUARE), crs, (start.x(), start.y()))
        g = next(res["OUTPUT"].getFeatures()).geometry()
        da = ground(crs)
        area, perimeter = da.measureArea(g), da.measurePerimeter(g)
        check(near(area, 10000, 25) and near(perimeter, 400, 0.5),
              f"{crs}: a 100 m square is 100 m on the ground ({area:.1f} m2, {perimeter:.2f} m)")
        check(near(res["AREA"], 10000, 1e-6), f"{crs}: the reported area is that of the typed courses")
        stations = [f for f in res["POINTS"].getFeatures()]
        first = stations[0].geometry().asPoint()
        check(near(first.x(), start.x(), 1e-6) and near(first.y(), start.y(), 1e-6),
              f"{crs}: the start point is where it was given")
        second = stations[1].geometry().asPoint()
        az = math.degrees(math.atan2(second.x() - first.x(), second.y() - first.y()))
        check(near(az, 0, 0.02), f"{crs}: bearing 0 still points up the grid of the map ({az:.4f})")


def cogo_panel():
    from qgis.gui import QgsMapCanvas

    from biruni.survey.cogo_dock import CogoDock
    from biruni.theme import TOKENS

    class Theme:
        def tokens(self):
            return TOKENS["light"]

    class Iface:
        def __init__(self):
            self.canvas = QgsMapCanvas()

        def mapCanvas(self):  # noqa: N802
            return self.canvas

        def mainWindow(self):  # noqa: N802
            return None

        def activeLayer(self):  # noqa: N802
            return None

        def messageBar(self):  # noqa: N802
            class Bar:
                def pushSuccess(self, *a):  # noqa: N802
                    pass
            return Bar()

    class Plugin:
        iface = Iface()
        theme = Theme()

    Plugin.iface.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    dock = CogoDock(Plugin())
    start = move((46.7, 24.7), "EPSG:4326", "EPSG:3857")              # Riyadh
    dock.x.setText(f"{start.x():.3f}")
    dock.y.setText(f"{start.y():.3f}")
    dock.table.setRowCount(0)
    for b in ("0", "90", "180", "270"):
        dock.table.add_row((b, "100", ""))
    f = dock.create("polygon")
    area = ground("EPSG:3857").measureArea(f.geometry())
    check(near(area, 10000, 25) and near(f["area"], 10000, 1e-3) and near(f["length"], 400, 1e-3),
          f"COGO panel in Web Mercator: {area:.1f} m2 on the ground, stored {f['area']:.1f} m2 / {f['length']:.1f} m")
    dock.table.item(0, 2).setText("10")
    check("radius" in dock.result.text() and not dock.make_poly.isEnabled(), "COGO panel says the radius is too small")
    dock.shutdown()


def layer_of(crs, wkts):
    lyr = QgsVectorLayer(f"Polygon?crs={crs}&field=name:string", "p", "memory")
    feats = []
    for i, w in enumerate(wkts):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(w) if isinstance(w, str) else w)
        f.setAttributes([f"p{i}"])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


def box(crs, lon, lat, w_m=100.0, h_m=40.0, dx_m=0.0):
    """A rectangle of about w x h ground metres, in `crs`."""
    dlat, dlon = 1 / 110850, 1 / (111320 * math.cos(math.radians(lat)))
    x0 = lon + dx_m * dlon
    ring = [(x0, lat), (x0 + w_m * dlon, lat), (x0 + w_m * dlon, lat + h_m * dlat), (x0, lat + h_m * dlat)]
    pts = [move(p, "EPSG:4326", crs) for p in ring]
    return QgsGeometry.fromPolygonXY([pts + [pts[0]]])


def subdivide():
    for crs, lon, lat in (("EPSG:3857", 31.2, 30.0), ("EPSG:4326", 46.7, 24.7), ("EPSG:32638", 46.7, 24.7),
                          ("EPSG:2229", -118.2, 34.0)):
        parent = box(crs, lon, lat)
        res = run("biruni:subdividepolygon", {"INPUT": layer_of(crs, [parent]), "MODE": 2, "AREA": 500,
                                              "DIRECTION": 1, "OUTPUT": "memory:"})
        parts = [f.geometry() for f in res["OUTPUT"].getFeatures()]
        da = ground(crs)
        got = min(da.measureArea(g) for g in parts)
        check(len(parts) == 2 and near(got, 500, 1.0), f"{crs}: cut off 500 m2 is {got:.2f} m2 on the ground")
        total = sum(da.measureArea(g) for g in parts)
        check(near(total, da.measureArea(parent), 0.01), f"{crs}: the parts add up to the parcel")
        pts = [{(v.x(), v.y()) for v in g.vertices()} for g in parts]
        corners = {(v.x(), v.y()) for v in parent.vertices()}
        check(len(pts[0] & pts[1]) == 2 and corners <= pts[0] | pts[1],
              f"{crs}: the parts share the cut exactly and keep the corners bit for bit")
    many = layer_of("EPSG:3857", [box("EPSG:3857", 31.2, 30.0, dx_m=100 * i) for i in range(2000)])
    t = time.time()
    res = run("biruni:subdividepolygon", {"INPUT": many, "MODE": 0, "PARTS": 2, "DIRECTION": 1, "OUTPUT": "memory:"})
    check(res["PARTS_CREATED"] == 4000, f"2000 parcels in {time.time() - t:.1f} s")


def streets_and_setbacks():
    from biruni.algorithms.setback_check import _Streets

    near_one = QgsGeometry.fromWkt("LINESTRING(-500 6, 500 6)")
    far = [QgsGeometry.fromWkt(w) for w in (
        "LINESTRING(-200 -90, 90 200)", "LINESTRING(-90 -200, 200 90)",
        "LINESTRING(-200 90, 90 -200)", "LINESTRING(-90 200, 200 -90)")]
    s = _Streets(dict(enumerate(far + [near_one], 1)))
    d = s.distance(QgsPointXY(0, 0))
    check(near(d, 6, 1e-9), f"the adjacent street is found among diagonal ones ({d:.2f} m)")
    # setbacks in Web Mercator are ground metres: a building 2.7 m inside a lot breaks a 3 m setback
    lot = box("EPSG:3857", 46.7, 24.7, 30, 30)
    inner = box("EPSG:3857", 46.7 + 2.7 / (111320 * math.cos(math.radians(24.7))), 24.7 + 10 / 110850, 10, 10)
    parcels = layer_of("EPSG:3857", [lot, box("EPSG:3857", 46.7, 24.7, 30, 30, dx_m=100)])
    other = box("EPSG:3857", 46.7 + 110 / (111320 * math.cos(math.radians(24.7))), 24.7 + 10 / 110850, 10, 10)
    buildings = layer_of("EPSG:3857", [inner, other])
    params = {"PARCELS": parcels, "BUILDINGS": buildings, "FRONT": 3, "SIDE": 3, "REAR": 3, "COVERAGE": 0,
              "VIOLATIONS": "memory:", "SUMMARY": "memory:"}
    res = run("biruni:setbackcheck", params)
    actual = sorted(round(f["actual"], 1) for f in res["VIOLATIONS"].getFeatures() if f["actual"] is not None)
    check(actual == [2.7], f"setback in Web Mercator measured on the ground (actual {actual})")
    QgsProject.instance().addMapLayer(parcels)
    parcels.selectByIds([next(parcels.getFeatures()).id()])
    log = Log()
    res = run("biruni:setbackcheck", dict(params, PARCELS=QgsProcessingFeatureSourceDefinition(parcels.id(), True)),
              log)
    check(res["NO_PARCEL_COUNT"] == 0 and any("selected parcels" in m for m in log.lines),
          "with selected parcels only, a neighbour's building is not called 'No parcel'")
    QgsProject.instance().removeMapLayer(parcels.id())


for part in (curve_side, radius_too_small, order_field, ground_traverse, cogo_panel, subdivide, streets_and_setbacks):
    section(part)
print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.stdout.flush()
os._exit(1 if failures else 0)
