r"""Damaged and incomplete datasets: the Add Data card says what cannot be read, a damaged arcs file beside a
shapefile is ignored, and that file travels with the shapefile it belongs to.

Run:  engine\bin\python-qgis.bat tests\test_sweep_damaged.py
"""
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from osgeo import ogr  # noqa: E402

from biruni.add_data import detect, dialog  # noqa: E402
from biruni.shparc import io  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def make(driver, path, rows=200, wkt="POINT({i} 1)"):
    ds = ogr.GetDriverByName(driver).CreateDataSource(path)
    lyr = ds.CreateLayer("a", None, ogr.wkbUnknown if driver == "GPKG" else ogr.CreateGeometryFromWkt(
        wkt.format(i=0)).GetGeometryType())
    lyr.CreateField(ogr.FieldDefn("t", ogr.OFTString))
    for i in range(rows):
        f = ogr.Feature(lyr.GetLayerDefn())
        if i != 5:   # a row without a shape is not damage
            f.SetGeometry(ogr.CreateGeometryFromWkt(wkt.format(i=i)))
        f.SetField("t", "x" * 50)
        lyr.CreateFeature(f)
    ds = None


def halve(path):
    os.truncate(path, os.path.getsize(path) // 2)


def card(path):
    items = detect.detect(path)
    return items[0], " | ".join(dialog.facts(items[0]))


# ---- G1-07: the card does not promise rows that cannot be read --------------------------------------------------------
for part in ("shp", "dbf", "gdb"):
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "a.gdb" if part == "gdb" else "a.shp")
    make("OpenFileGDB" if part == "gdb" else "ESRI Shapefile", path)
    item, text = card(path)
    check("damaged" not in text and "200" in text, f"a whole {part} is not called damaged: {text}")
    if part == "gdb":
        halve(max((os.path.join(path, f) for f in os.listdir(path) if f.endswith(".gdbtable")), key=os.path.getsize))
    else:
        halve(path[:-3] + part)
    item, text = card(path)
    check("damaged" in text, f"a cut {part} says it is damaged: {text}")
folder = tempfile.mkdtemp()
path = os.path.join(folder, "a.shp")
make("ESRI Shapefile", path)
os.remove(path[:-3] + "shx")
item, text = card(path)
check(".shx" in text, f"a missing index file is named: {text}")

# ---- G1-11: a damaged arcs file beside a shapefile ---------------------------------------------------------------------
folder = tempfile.mkdtemp()
path = os.path.join(folder, "p.shp")
make("ESRI Shapefile", path, rows=2, wkt="POLYGON(({i} 0,{i} 9,9 9,{i} 0))")
side = io.sidecar(path)
mark = io.fingerprint(next(iter(io.QgsVectorLayer(path, "p", "ogr").getFeatures())).geometry())
for label, text in (("a list", "[]"), ("a number", "5"), ("very deep", "[" * 100000 + "]" * 100000),
                    ("wrong value types", json.dumps({"format": io.FORMAT, "arcs": {mark: 5}, "fields": [1]})),
                    ("arcs not a table", json.dumps({"format": io.FORMAT, "arcs": [1], "fields": {"t": 3}})),
                    ("a point for a polygon", json.dumps({"format": io.FORMAT, "arcs": {mark: "Point (1 1)"}})),
                    ("straight shape", json.dumps({"format": io.FORMAT,
                                                   "arcs": {mark: "Polygon ((0 0, 1 0, 1 1, 0 0))"}}))):
    with open(side, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        io.remembers(path)
        layer, report = io.restore(path)
        got = next(iter(layer.getFeatures())).geometry()
        check(report["restored"] == 0 and io.fingerprint(got) != "" and got.area() > 1,
              f"an arcs file holding {label} changes nothing: {report}, {got.asWkt(1)}")
    except Exception as e:  # noqa: BLE001
        check(False, f"an arcs file holding {label} raises {type(e).__name__}: {e}")

# ---- G1-12: the arcs file travels with the shapefile ------------------------------------------------------------------
from biruni import file_locks, project_doctor  # noqa: E402
from biruni.arcpy_compat import data  # noqa: E402
from biruni.scrub import core as scrub  # noqa: E402
from biruni.team import snapshot  # noqa: E402

check(".crv" in data.SHP_SIDECARS, "script tools copy, rename and delete the arcs file")
check(".crv" in snapshot.SIDECARS, "the team gets the arcs file")

print("ALL PASSED" if not failures else f"FAILED: {len(failures)}")
sys.exit(1 if failures else 0)
