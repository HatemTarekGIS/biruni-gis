r"""Sweep of review 12-24, part 3: labels, the LiDAR tool's place, the volume report, Arabic areas in words, LandXML,
Google Maps links, ArcGIS addresses with Arabic names, centre and spread, and the small ones of L18-17
(L17-13 to L17-17, L18-10, L18-13, L18-16, L18-17).

Run:  engine\bin\python-qgis.bat tests\test_sweep_survey_stats.py
"""
import http.server
import json
import math
import os
import sys
import tempfile
import threading
import traceback
import urllib.parse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-sweep-survey-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProcessingContext,  # noqa: E402
                       QgsProcessingFeedback, QgsProject, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)

failures = []
work = tempfile.mkdtemp(prefix="biruni كنس ")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def case(fn):
    QgsProject.instance().removeAllMapLayers()
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


class Log(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def pushWarning(self, s):  # noqa: N802
        self.lines.append(s)

    def pushInfo(self, s):  # noqa: N802
        self.lines.append(s)

    def reportError(self, s, fatal=False):  # noqa: N802
        self.lines.append(s)


def run(alg, params):
    log, ctx = Log(), QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    res = processing.run("biruni:" + alg, params, context=ctx, feedback=log)
    return res, log.lines


def write(name, text):
    p = os.path.join(work, name)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


def memory(uri, rows):
    lyr = QgsVectorLayer(uri, "m", "memory")
    feats = []
    for wkt, attrs in rows:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes(attrs)
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


# ---- labels ---------------------------------------------------------------------------------------------------------
def labels_avoid_unlabelled_features():
    from biruni.algorithms import label_cluster as lc

    rows = [("Point(500000 2700000)", ["well"]), ("Point(500004 2700000)", ["well"])]
    # features without a name exactly where the labels of the first ring would go (centre 500002, reach 2)
    for ang in range(0, 360, 15):
        rows.append((f"Point({500002 + 8 * math.cos(math.radians(ang))} {2700000 + 8 * math.sin(math.radians(ang))})",
                     [""]))
    lyr = memory("Point?crs=EPSG:32638&field=name:string", rows)
    res, _ = run("labelcluster", {"INPUT": lyr, "FIELD": "name", "DISTANCE": 10, "HEIGHT": 1, "OFFSET": 6,
                                  "LABELS": "memory:", "LEADERS": "memory:"})
    f = next(res["LABELS"].getFeatures())
    box = lc.label_box(f.geometry().asPoint(), f["label"], 1.0)
    under = [w for w, a in rows if box.contains(QgsGeometry.fromWkt(w).asPoint())]
    check(not under, f"the label does not sit on features that have no name: {len(under)} under it")

    # nowhere free: the labels already placed are still respected
    wall = [QgsGeometry.fromWkt("Polygon((-500 -500, 500 -500, 500 500, -500 500, -500 -500))")]
    from qgis.core import QgsSpatialIndex

    index = QgsSpatialIndex()
    index.addFeature(1, wall[0].boundingBox())
    placed = []
    for _ in range(3):
        _p, b = lc.choose_position([QgsGeometry.fromWkt("Point(0 0)")], "name", 1.0, 3.0, (index, {1: wall[0]}),
                                   placed)
        placed.append(b)
    check(not any(a.intersects(b) for n, a in enumerate(placed) for b in placed[n + 1:]),
          "inside a parcel fabric the labels do not sit on each other")


def lidar_tool_is_hidden():
    from qgis.core import Qgis

    alg = QgsApplication.processingRegistry().algorithmById("biruni:lasground")
    flags = alg.flags()
    check(bool(flags & Qgis.ProcessingAlgorithmFlag.HideFromToolbox)
          and bool(flags & Qgis.ProcessingAlgorithmFlag.HideFromModeler), "the LiDAR ground tool stays hidden")


def volume_report_no_formulas():
    import openpyxl

    from biruni.algorithms import point_cloud as pc

    row = {"name": "=1+1", "area": 1.0, "base": 0.0, "above": 1.0, "below": 0.0, "net": 1.0, "sigma": 0.1,
           "sigma95": 0.2, "covered": 100.0}
    out = os.path.join(work, "v.xlsx")
    pc.write_volume_xlsx(out, [row, dict(row, name="=HYPERLINK(1)")],
                         {"surface": "=cmd", "crs": "x", "base": "y", "cell": 1.0, "sigma_z": 0.1})
    ws = openpyxl.load_workbook(out).active
    bad = [c.coordinate for r in ws.iter_rows() for c in r if c.data_type == "f"
           and not str(c.value).startswith(("=SUM", "=SQRT", "=1.96"))]
    check(not bad, f"no name is written as a live formula: {bad}")
    check(any(c.value == "=1+1" or c.value == "'=1+1" for r in ws.iter_rows() for c in r), "the name is still there")


def areas_in_arabic_words():
    from biruni.algorithms.parcel_description import area_words

    for area, want in ((200, "مائتا متر مربع"), (2000, "ألفا متر مربع"), (2200, "ألفان ومائتا متر مربع"),
                       (200000, "مائتا ألف متر مربع"), (2000000, "مليونا متر مربع"), (1200, "ألف ومائتا متر مربع"),
                       (202000, "مائتان واثنان ألفاً متر مربع"), (201, "مائتان وواحد متر مربع")):
        got = area_words(area)
        if area in (202000, 201):       # the dual is not the last word before the noun: it keeps its ending
            check("مائتان" in got, f"{area}: {got}")
        else:
            check(got == f"فقط {want} لا غير", f"{area}: {got}")


def landxml_curves_and_units():
    xml = """<?xml version="1.0"?><LandXML><Units><Imperial linearUnit="USSurveyFoot"/></Units><Parcels>
<Parcel name="p"><CoordGeom>
<Line><Start>0 0</Start><End>0 100</End></Line>
<Curve rot="ccw"><Start>0 100</Start><End>100 100</End></Curve>
<IrregularLine><Start>100 100</Start><End>100 0</End><PntList2D>100 100 130 50 100 0</PntList2D></IrregularLine>
<Spiral><Start>100 0</Start><End>0 0</End></Spiral>
</CoordGeom></Parcel></Parcels></LandXML>"""
    res, log = run("landxmlimport", {"INPUT": write("l.xml", xml), "CRS": "EPSG:32638", "POINTS": "memory:",
                                     "TRIANGLES": "memory:", "PARCELS": "memory:"})
    f = next(res["PARCELS"].getFeatures())
    ys = [v.y() for v in f.geometry().vertices()]
    check(max(ys) == 130, f"an irregular line keeps its own points: top {max(ys)}")
    said = " ".join(log).lower()
    check("straight" in said and "2" in said, f"curves drawn straight are counted: {log}")
    check("feet" in said, f"feet in a metre system are warned about: {log}")


# ---- links, ArcGIS addresses, statistics ----------------------------------------------------------------------------
def google_place_link():
    from biruni.algorithms import whatsapp_locations as w

    url = ("https://www.google.com/maps/place/Masjid/@24.7,46.6,17z/data=!3m1!4b1!4m6!3m5!1s0x0:0x1!8m2"
           "!3d24.7136!4d46.6753!16s")
    name = next(n for n in ("location_of", "find_location", "parse_location", "locations_in") if hasattr(w, n))
    got = getattr(w, name)(url)
    check(got[:2] == (24.7136, 46.6753), f"the pin of a place link is taken, not the view: {got[:2]}")


def arabic_service_names():
    from biruni.arcgis_services import connections, rest

    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append(self.path)
            body = json.dumps({"ok": 1}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}/arcgis/rest/services"
        client = rest.Client(connections.Connection(name="t", url=base)) if hasattr(connections, "Connection") \
            else rest.Client({"name": "t", "url": base, "auth": "none"})
        got = client.raw(base + "/خدمات المياه/FeatureServer", {"f": "json"})
        got2 = client.raw(base + "/" + urllib.parse.quote("شبكة") + "/FeatureServer")
        check(got == {"ok": 1} and got2 == {"ok": 1}, "a service with an Arabic name is reached")
        check(urllib.parse.unquote(seen[0]).startswith("/arcgis/rest/services/خدمات المياه/FeatureServer")
              and "%25" not in seen[1], f"its address is encoded once: {seen}")
    finally:
        srv.shutdown()
        srv.server_close()


def centre_and_spread_odd_groups():
    pts = []
    for year, x, weight in (("2024", 0, 1.0), ("2025", 500, 1.0), (None, 4000, 1.0), ("2030", 900, 0.0)):
        for i in range(4):
            pts.append((f"Point({500000 + x + i} {2700000 + i})", [year, weight]))
    lyr = memory("Point?crs=EPSG:32638&field=year:string&field=w:double", pts)
    res, log = run("sscentre", {"INPUT": lyr, "CASE_FIELD": "year", "WEIGHT": "w", "CENTRES": "memory:",
                                       "SHAPES": "memory:", "PERMUTATIONS": 0})
    said = str(res["ANSWER"])
    check("None" not in said, f"a group without a value is not a period: {said[:600]}")
    check("2024" in said and "2025" in said, "the movement is between the two real periods")


def zero_weights_alone():
    lyr = memory("Point?crs=EPSG:32638&field=w:double",
                 [(f"Point({500000 + i} 2700000)", [0.0]) for i in range(4)])
    try:
        run("sscentre", {"INPUT": lyr, "WEIGHT": "w", "CENTRES": "memory:", "SHAPES": "memory:"})
        check(False, "weights that are all zero are refused in words")
    except Exception as e:  # noqa: BLE001
        check("KeyError" not in f"{type(e).__name__} {e}" and "weight" in str(e).lower(),
              f"weights that are all zero are refused in words: {e}")


# ---- L18-17 ---------------------------------------------------------------------------------------------------------
def control_points_with_numbers():
    from biruni.algorithms.scan_to_parcels import parse_control_points as parse

    got = parse("1 120 340 500000 2700000\n2 900 340 500100 2700000\n3 900 800 500100 2699940")
    check(got[0] == (120.0, 340.0, 500000.0, 2700000.0) and len(got) == 3, f"a point number is not a pixel: {got[:1]}")
    got = parse("120 340 500000 2700000 612\n900 340 500100 2700000 613")
    check(got[0] == (120.0, 340.0, 500000.0, 2700000.0), f"a height after the four numbers is still left: {got[:1]}")


def depth_over_the_dem():
    from osgeo import gdal

    p = os.path.join(work, "dem_in.tif")
    ds = gdal.GetDriverByName("GTiff").Create(p, 10, 10, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((500000, 1, 0, 2700010, 0, -1))
    ds = None
    for alg_id, key, extra in (("biruni:pondingspots", "DEPTH", {"OUTPUT": "memory:"}),
                               ("biruni:floodzone", "HAND", {"ZONE": "memory:", "STREAMS": "memory:"})):
        alg = QgsApplication.processingRegistry().algorithmById(alg_id)
        if alg is None:
            alg = next(a for a in provider.algorithms() if key in [d.name() for d in a.parameterDefinitions()])
        ctx = QgsProcessingContext()
        ok, msg = alg.checkParameterValues(dict({"INPUT": p, key: p}, **extra), ctx)
        check(not ok and "dem_in" in msg, f"{alg.name()}: the output is not allowed over the DEM: {msg}")


def gdal_stays_as_it_was():
    from osgeo import gdal

    from biruni import whitebox as _wbt  # noqa: F401
    from biruni.algorithms import whitebox_hydro as wh

    before = gdal.GetUseExceptions()
    gdal.DontUseExceptions()
    try:
        alg = wh._WhiteboxAlgorithm.__subclasses__()[0]()
        alg._run = lambda *a: {"x": gdal.GetUseExceptions()}
        inside = alg.processAlgorithm({}, QgsProcessingContext(), Log())["x"]
        check(inside and not gdal.GetUseExceptions(),
              "the hydrology tools use GDAL errors only while they run, not for the whole program")
    finally:
        if before:
            gdal.UseExceptions()


for fn in (labels_avoid_unlabelled_features, lidar_tool_is_hidden, volume_report_no_formulas, areas_in_arabic_words,
           landxml_curves_and_units, google_place_link, arabic_service_names, centre_and_spread_odd_groups,
           zero_weights_alone, control_points_with_numbers, depth_over_the_dem, gdal_stays_as_it_was):
    print(f"== {fn.__name__}", flush=True)
    case(fn)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures)))
QgsProject.instance().removeAllMapLayers()
sys.stdout.flush()
app.exitQgis()
sys.exit(1 if failures else 0)
