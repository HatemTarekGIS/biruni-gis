r"""Sweep of review 12-24, part 2: Add Data while files are still read, tracks with a blank time, GNSS antenna and
units, Field to finish, the Arabic join, date conversions, EUDR and the ArcGIS export (L16-04, L16-08 to L16-12).

Run:  engine\bin\python-qgis.bat tests\test_sweep_field_import.py
"""
import json
import math
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-sweep-field-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsFeature, QgsProcessingContext, QgsProcessingFeedback,  # noqa: E402
                       QgsProject, QgsVectorLayer)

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


def layer(res, ctx_value):
    return ctx_value if not isinstance(ctx_value, str) else QgsVectorLayer(ctx_value, "o", "ogr")


def write(name, text):
    p = os.path.join(work, name)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


def memory(uri, rows):
    """A memory layer from [(wkt or None, [attributes])]."""
    from qgis.core import QgsGeometry

    lyr = QgsVectorLayer(uri, "m", "memory")
    feats = []
    for wkt, attrs in rows:
        f = QgsFeature(lyr.fields())
        if wkt:
            f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes(attrs)
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


# ---- Add Data --------------------------------------------------------------------------------------------------------
def add_while_reading():
    from qgis.PyQt.QtWidgets import QMainWindow

    from biruni import add_data
    from biruni.add_data import dialog as dm

    class Bar:
        def __getattr__(self, n):
            return lambda *a, **k: None

    class Iface:
        def __init__(self):
            self.win = QMainWindow()

        def mainWindow(self):  # noqa: N802
            return self.win

        def messageBar(self):  # noqa: N802
            return Bar()

        def __getattr__(self, n):
            return lambda *a, **k: None

    class Plugin:
        iface = Iface()

    geo = '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},"geometry":' \
          '{"type":"Point","coordinates":[45,24]}}]}'
    one, two = write("one.geojson", geo), write("two.geojson", geo)

    dlg = add_data.open_dialog(Plugin())
    dlg.clear()
    ready = dm.detect.detect(one, dlg.project_crs)
    dlg._add_card(ready[0])
    held = []
    real = dlg.worker.submit
    dlg.worker.submit = lambda job, fn, *a: held.append((job, fn, a))    # the reading has not finished yet
    dlg.add_paths([two])
    check(dlg.busy() and held, "one file ready, one still being read")
    dlg.add_checked()                                                   # the Add button
    check(not QgsProject.instance().mapLayers(), "Add waits for the file that is still being read")
    for job, fn, a in held:
        dlg._job_done(job, fn(*a), 0)
    names = sorted(lyr.name() for lyr in QgsProject.instance().mapLayers().values())
    check(len(names) == 2, f"then both are added: {names}")
    dlg.worker.submit = real
    dlg.close()


# ---- tracks and GNSS -------------------------------------------------------------------------------------------------
def track_with_a_blank_time():
    path = write("t.csv", "lat,lon,time\n24.0000,45.0000,2026-12-24T10:00:00Z\n24.0010,45.0000,\n"
                          "24.0020,45.0000,2026-12-24T10:02:00Z\n24.0030,45.0000,2026-12-24T10:03:00Z\n")
    res, log = run("analysetrack", {"INPUT": path, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
    f = next(res["TRACK"].getFeatures())
    check(f["duration_min"] == 3.0 and str(f["start"]) not in ("NULL", ""), f"the times stay: {f['duration_min']}")
    check(abs(f["distance_km"] - 0.332) < 0.01 and res["POINTS"].featureCount() == 4, "and every point")
    empty = [p for p in res["POINTS"].getFeatures() if str(p["time"]) == "NULL" or p["time"] is None]
    check(len(empty) == 1, "the point without a time is not given one in the table")
    check(any("1" in s and "time" in s for s in log), f"and it is said: {log}")


def gnss_antenna_and_units():
    from biruni.algorithms.gnss_quality import to_metres

    for cell, column, want in (("1.4 cm", "hrms", 0.014), ("14mm", "hrms", 0.014), ("0.5 m", "hrms_cm", 0.5),
                               ("2 سم", "hrms", 0.02), ("14", "hrms_mm", 0.014), ("1,5 cm", "", 0.015),
                               ("0.02", "hrms", 0.02)):
        got = to_metres(cell, column)
        check(got is not None and math.isclose(got, want), f"accuracy {cell!r} in {column!r} is {want} m: {got}")
    lyr = memory("Point?crs=EPSG:4326&field=hrms:double&field=height:double&field=antenna_height:double",
                 [("POINT(45 24)", [0.01, 600.0, 2.0])])
    res, log = run("gnssquality", {"INPUT": lyr, "OUTPUT": "memory:", "GEOID_MODE": _none_mode(),
                              "ANTENNA": 2.0, "MAX_H": 0.05})
    said = " ".join(log).lower()
    check("antenna" in said and "not" in said, f"an antenna height that is not applied is said so: {log}")


def _none_mode():
    from biruni.algorithms import gnss_quality as g

    return g.GEOID_NONE


# ---- Field to finish -------------------------------------------------------------------------------------------------
def field_to_finish_dxf_and_heights():
    from osgeo import ogr

    src = write("s.csv", "point,northing,easting,height,code\n1,2700000,500000,10,B KERB\n2,2700010,500000,,KERB\n"
                         "3,2700020,500000,12,E KERB\n")
    lib = write("codes.csv", "code,layer,description,type\nKERB,KERB,kerb,line\n")
    dxf = os.path.join(work, "out.dxf")
    res, log = run("fieldtofinish", {"INPUT": src, "FORMAT": 0, "CODES": lib, "CRS": "EPSG:32638", "POINTS": "memory:",
                                     "LINES": "memory:", "POLYGONS": "memory:", "DXF": dxf})
    ds = ogr.Open(dxf)
    layers = {f.GetField("Layer") for f in ds.GetLayer(0)}
    ds = None
    check("B" not in layers and "KERB" in layers, f"B KERB points are on layer KERB in the DXF: {sorted(layers)}")
    pts = {f["point"]: f for f in res["POINTS"].getFeatures()}
    check(pts["2"]["height"] is None or str(pts["2"]["height"]) == "NULL", "a point without a height has none")
    zs = [v.z() for v in next(res["LINES"].getFeatures()).geometry().vertices()]
    check(len(zs) == 3 and math.isclose(zs[1], 11.0), f"the line through it does not dip to zero: {zs}")
    check(any("height" in s.lower() and "2" in s for s in log), f"and the log names it: {log}")
    for ext in ("gpkg", "shp", "geojson"):
        out = os.path.join(work, "pts." + ext)
        r, _ = run("fieldtofinish", {"INPUT": src, "FORMAT": 0, "CODES": lib, "CRS": "EPSG:32638", "POINTS": out,
                                     "LINES": os.path.join(work, "ln." + ext), "POLYGONS": "memory:"})
        a = QgsVectorLayer(out, "p", "ogr")
        b = QgsVectorLayer(os.path.join(work, "ln." + ext), "l", "ogr")
        check(a.featureCount() == 3 and b.featureCount() == 1
              and all(not f.geometry().isNull() for f in a.getFeatures()),
              f"the result is written to {ext}: {a.featureCount()} points, {b.featureCount()} line")


# ---- join, dates, EUDR, export ---------------------------------------------------------------------------------------
def join_on_a_missing_field():
    a = memory("None?field=name:string", [(None, ["x"])])
    b = memory("None?field=title:string&field=last:string", [(None, ["x", "y"])])
    for field, join in (("nom", "title"), ("name", "titel")):
        try:
            run("arabicjoin", {"INPUT": a, "FIELD": field, "JOIN": b, "JOIN_FIELD": join, "OUTPUT": "memory:",
                                    "REVIEW": "memory:"})
            check(False, f"a field that does not exist is refused ({field}, {join})")
        except Exception as e:  # noqa: BLE001
            check("nom" in str(e) or "titel" in str(e), f"a field that does not exist is named: {e}")


def two_date_conversions():
    lyr = memory("None?field=hijri_date_a:string&field=hijri_date_b:string", [(None, ["1447/01/01", "1447/02/01"])])
    first, _ = run("hijridates", {"INPUT": lyr, "FIELD": "hijri_date_a", "OUTPUT": "memory:"})
    second, _ = run("hijridates", {"INPUT": first["OUTPUT"], "FIELD": "hijri_date_b", "OUTPUT": "memory:"})
    names = [f.name() for f in second["OUTPUT"].fields()]
    check(len(names) == len(set(names)) == len(first["OUTPUT"].fields()) + 2,
          f"two conversions keep both date and status columns: {names}")


def eudr_point_without_area():
    lyr = memory("Point?crs=EPSG:4326&field=producer:string&field=country:string&field=commodity:string"
                 "&field=area_ha:string",
                 [("POINT(-5.5 6.5)", ["A", "CI", "cocoa", ""]), ("POINT(-5.6 6.6)", ["", "CI", "cocoa", "2"])])
    out = os.path.join(work, "eudr.geojson")
    res, log = run("eudrcheck", {"INPUT": lyr, "GEOJSON": out, "PRODUCER": "producer", "COUNTRY_FIELD": "country",
                                  "COMMODITY_FIELD": "commodity", "AREA_FIELD": "area_ha",
                                  "PROBLEMS": "memory:", "OUTPUT": "memory:"})
    with open(out, encoding="utf-8") as f:
        props = [x["properties"] for x in json.load(f)["features"]]
    check("Area" not in props[0] and props[1]["Area"] == 2.0, f"no area is written where none was given: {props}")
    check(any("upload" in s.lower() or "GeoJSON" in s for s in log if "error" in s.lower()),
          f"the log says the file holds plots with errors: {log}")


def export_changes_the_extension():
    memory("Point?crs=EPSG:4326&field=n:string", [("POINT(45 24)", ["a"])])
    taken = write("map.mapx", "keep me")
    try:
        run("exporttoarcgispro", {"FORMAT": 1, "OUTPUT": os.path.join(work, "map.aprx")})
    except Exception as e:  # noqa: BLE001
        check("map.mapx" in str(e), f"an existing file is not replaced without a question: {e}")
    else:
        check(False, "an existing file is not replaced without a question")
    with open(taken, encoding="utf-8") as f:
        check(f.read() == "keep me", "and is still there")


def add_keeps_the_good_card():
    from types import SimpleNamespace

    from biruni.add_data import dialog as dm

    items = [{"name": "same", "kind": "vector", "n": 1}, {"name": "same", "kind": "vector", "n": 2}]
    gone = []
    cards = [SimpleNamespace(item=i, hide=lambda: None, deleteLater=lambda i=i: gone.append(i["n"])) for i in items]
    me = SimpleNamespace(
        browser=None, add_pending=False, busy=lambda: False, addable=lambda: list(cards), cards=list(cards), jobs={},
        indexing=0, _key=lambda c: c, update_counts=lambda: None, accept=lambda: None,
        keep_open=SimpleNamespace(isChecked=lambda: True))
    me.failed_items = [items[0]]
    me.add_items = lambda its: ([object()], ["same"])
    for c in cards:
        c.item["source"] = str(c.item["n"])
    dm.AddDataDialog.add_checked(me, keep_open=True)
    check(gone == [2], f"a good card with the name of a failed one leaves the list: {gone}")


def cadastre_answer_that_is_not_json():
    from biruni.algorithms import cadastre_lookup as c

    try:
        c.parse_geojson(b"<html>maintenance</html>")
        check(False, "a page instead of an answer is an error in words")
    except c.CadastreError as e:
        check(True, f"a page instead of an answer is an error in words: {e}")


for fn in (add_while_reading, track_with_a_blank_time, gnss_antenna_and_units, field_to_finish_dxf_and_heights,
           join_on_a_missing_field, two_date_conversions, eudr_point_without_area, export_changes_the_extension,
           add_keeps_the_good_card, cadastre_answer_that_is_not_json):
    print(f"== {fn.__name__}", flush=True)
    case(fn)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures)))
QgsProject.instance().removeAllMapLayers()
sys.stdout.flush()
app.exitQgis()
sys.exit(1 if failures else 0)
