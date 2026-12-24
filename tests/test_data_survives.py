r"""Data must survive: the shared helpers every writer uses (safe_write.py, stored_layer.py, the same-file guard of
algorithms/base.py, sqlite_uri). Review 12-24: D-01, L02-1, L10-01, L12-01, G1-03, D-09, L17-01, L14-01.

Run:  engine\bin\python-qgis.bat tests\test_data_survives.py
"""
import os
import shutil
import sqlite3
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-survive-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsPointXY,  # noqa: E402
                       QgsProcessingContext, QgsProcessingFeedback, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterRasterDestination, QgsProcessingParameterVectorDestination, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QUrl  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import safe_write as sw, stored_layer as st  # noqa: E402
from biruni.algorithms.base import BiruniAlgorithm  # noqa: E402
from biruni.safe_files import sqlite_uri  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni ملف #")          # a space, Arabic and a # on purpose
prj = QgsProject.instance()


def folder(name):
    d = os.path.join(work, name)
    os.makedirs(d, exist_ok=True)
    return d


def make(path, n=10, driver="GPKG", layer=None):
    m = QgsVectorLayer("Point?crs=EPSG:32638&field=name:string&field=v:integer", "m", "memory")
    fs = []
    for i in range(n):
        f = QgsFeature(m.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000 + i, 2700000)))
        f.setAttributes([f"p{i}", i])
        fs.append(f)
    m.dataProvider().addFeatures(fs)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = driver
    if layer:
        o.layerName = layer
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(m, path, QgsCoordinateTransformContext(), o)
    assert err == QgsVectorFileWriter.WriterError.NoError, msg
    return path


def count(path):
    lyr = QgsVectorLayer(path, "c", "ogr")
    return lyr.featureCount() if lyr.isValid() else -1


def text(path, value=None):
    if value is not None:
        with open(path, "w", encoding="utf-8") as f:
            f.write(value)
        return value
    with open(path, encoding="utf-8") as f:
        return f.read()


def raises(exc, fn):
    try:
        fn()
    except exc as e:
        return str(e) or type(e).__name__
    return ""


def clean(d):
    return not [n for n in os.listdir(d) if n.startswith(".biruni_tmp_") or n.endswith(".tmp")]


# ---- safe_output: a plain file
d = folder("plain")
p = os.path.join(d, "a.txt")
with sw.safe_output(p) as out:
    text(out.tmp, "one")
check(text(p) == "one" and out.path == p and clean(d), "a new file is written and nothing is left beside it")
with sw.safe_output(p) as out:
    text(out.tmp, "two")
check(text(p) == "two" and os.listdir(d) == ["a.txt"], "a second save replaces it")


def half():
    with sw.safe_output(p) as o:
        text(o.tmp, "half")
        raise RuntimeError("stop")


check(raises(RuntimeError, half) == "stop" and text(p) == "two" and clean(d), "an error in the middle keeps the old file")


def nothing():
    with sw.safe_output(p):
        pass


check(raises(OSError, nothing) and text(p) == "two" and clean(d), "a writer that wrote nothing keeps the old file")


def bad(_tmp):
    raise ValueError("bad result")


def refused():
    with sw.safe_output(p, check=bad) as o:
        text(o.tmp, "three")


check(raises(ValueError, refused) and text(p) == "two" and clean(d), "a refused check keeps the old file")

# ---- held by another program
d = folder("held")
p = make(os.path.join(d, "parcels.shp"), 10, "ESRI Shapefile")
before = {n: os.path.getsize(os.path.join(d, n)) for n in os.listdir(d)}
hold = open(os.path.join(d, "parcels.dbf"), "rb")  # noqa: SIM115 - Python opens without the right to rename


def over(numbered=False):
    with sw.safe_output(p, numbered=numbered) as o:
        make(o.tmp, 3, "ESRI Shapefile")
    return o


msg = raises(sw.OutputInUse, over)
after = {n: os.path.getsize(os.path.join(d, n)) for n in os.listdir(d)}
check(bool(msg) and after == before, "G1-03: a held .dbf: the whole old shapefile stays, every file of it")
o = over(numbered=True)
check(o.renamed and os.path.basename(o.path) == "parcels_2.shp" and count(o.path) == 3 and count(p) == 10 and clean(d),
      "with numbered=True the result gets its own name and the old one stays")
hold.close()
text(os.path.join(d, "parcels.qml"), "style")
text(os.path.join(d, "parcels.crv"), "old arcs")
o = over()
check(count(p) == 3 and text(os.path.join(d, "parcels.qml")) == "style", "a shapefile is replaced, its style is kept")
check(not os.path.exists(os.path.join(d, "parcels.crv")), "no arcs of the old shapes stay beside the new ones")

# ---- the open map
d = folder("open")
gdb = os.path.join(d, "export.gdb")
make(gdb, 10, "OpenFileGDB", "roads")
lyr = QgsVectorLayer(gdb + "|layername=roads", "الطرق", "ogr")
prj.addMapLayer(lyr)
check(lyr.isValid() and sw.loaded_sources_inside(gdb) == ["الطرق"], "a layer inside a geodatabase is found")
check(sw.loaded_sources_inside(d) == ["الطرق"] and sw.loaded_sources_inside(os.path.join(d, "exp")) == [],
      "a folder is found, a name that only starts the same is not")


def replace_gdb(**kw):
    with sw.safe_output(gdb, **kw) as o:
        make(o.tmp, 4, "OpenFileGDB", "new")
    return o


msg = raises(sw.OutputInUse, replace_gdb)
check("الطرق" in msg and lyr.featureCount() == 10 and clean(d), "D-01: a geodatabase the map reads is refused")
prj.removeAllMapLayers()
del lyr
o = replace_gdb(keep_previous=True)
check(count(gdb + "|layername=new") == 4, "once it is out of the map it is replaced")
check(os.path.basename(o.previous) == "export (previous).gdb" and count(o.previous + "|layername=roads") == 10,
      "keep_previous: the old geodatabase stays, whole and readable")
o = replace_gdb(keep_previous=True)
check(sorted(os.listdir(d)) == ["export (previous).gdb", "export.gdb"] and count(o.previous + "|layername=new") == 4,
      "one previous copy is kept, not a pile of them")

# ---- a GeoPackage takes its -wal with it
d = folder("wal")
p = make(os.path.join(d, "a.gpkg"), 5)
text(p + "-wal", "stale")
with sw.safe_output(p) as o:
    make(o.tmp, 2)
check(not os.path.exists(p + "-wal") and count(p) == 2, "a stale -wal never meets the new GeoPackage")

# ---- output is not an input
g = os.path.join(work, "x.gpkg")
for a, b, want, label in (
        (g, g, True, "the same path"),
        (g.upper(), g.lower(), True, "the same path in another case"),
        (g, g + "|layername=t", True, "a whole file over one of its tables"),
        (f"ogr:dbname='{g}' table=\"new\" (geom)", g + "|layername=t", False, "a new table beside the source"),
        (f"ogr:dbname='{g}' table=\"T\" (geom)", g + "|layername=t", True, "the source's own table"),
        (os.path.join(work, "a.shp"), os.path.join(work, "a.dbf"), True, "a shapefile over its own table"),
        (os.path.join(work, "a.gdb"), os.path.join(work, "a.gdb") + "|layername=q", True, "a geodatabase"),
        ("memory:", g, False, "a temporary output"), ("TEMPORARY_OUTPUT", g, False, "TEMPORARY_OUTPUT"),
        (os.path.join(work, "b.gpkg"), g, False, "another file")):
    if "a.shp" in a:
        text(os.path.join(work, "a.shp"), "")
        text(os.path.join(work, "a.dbf"), "")
    if a.endswith(".gdb"):
        os.makedirs(a, exist_ok=True)
    check(sw.same_data(a, b) is want, f"same_data: {label} -> {want}")


class Eraser(BiruniAlgorithm):
    ID = "eraser"
    NAME = "Eraser"

    def initAlgorithm(self, _config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFeatureSource("INPUT", "in"))
        self.addParameter(QgsProcessingParameterVectorDestination("OUTPUT", "out"))
        self.addParameter(QgsProcessingParameterRasterDestination("R", "r", optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        path = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        with open(path, "wb"):
            pass
        return {"OUTPUT": path}


src = make(os.path.join(work, "dem in.gpkg"), 7)
size = os.path.getsize(src)
ctx = QgsProcessingContext()
ctx.setProject(prj)
alg = Eraser().create()
ok, msg = alg.checkParameterValues({"INPUT": src, "OUTPUT": src}, ctx)
check(not ok and "dem in.gpkg" in msg, "D-09: a tool refuses its own input as the output, by name")
res, ok = alg.run({"INPUT": src, "OUTPUT": src}, ctx, QgsProcessingFeedback(), {}, False)
check(not ok and os.path.getsize(src) == size and count(src) == 7, "inside a model too: the input is untouched")
ok, msg = alg.checkParameterValues({"INPUT": src, "OUTPUT": os.path.join(work, "other.gpkg")}, ctx)
check(ok, f"another name is accepted {msg}")
ok, msg = alg.checkParameterValues({"INPUT": src, "OUTPUT": "TEMPORARY_OUTPUT"}, ctx)
check(ok, f"a temporary output is accepted {msg}")

# ---- the layer as stored
p = make(os.path.join(work, "flt.gpkg"), 10)
lyr = QgsVectorLayer(p, "flt", "ogr")
prj.addMapLayer(lyr)
lyr.setSubsetString("v < 3")
lyr.selectByIds([1])
with st.unfiltered(lyr) as whole:
    n = len(list(whole.getFeatures()))
check(n == 10 and lyr.featureCount() == 3 and lyr.subsetString() == "v < 3" and lyr.selectedFeatureCount() == 1,
      "L12-01: every stored row is read, the map keeps its filter and selection")
check(st.stored_count(lyr) == 10 and st.has_filter(lyr), "stored_count")
check(lyr.featureCount() == 3 and len(list(lyr.getFeatures())) == 3, "the layer in the map still reads and counts")
for label, uri, prov in (
        ("CSV", bytes(QUrl.fromLocalFile(os.path.join(work, "t.csv")).toEncoded()).decode() + "?delimiter=,&detectTypes=yes", "delimitedtext"),
        ("shapefile", make(os.path.join(folder("shp"), "s.shp"), 10, "ESRI Shapefile"), "ogr"),
        ("geodatabase", make(os.path.join(folder("gdb"), "s.gdb"), 10, "OpenFileGDB", "s") + "|layername=s", "ogr")):
    if label == "CSV":
        text(os.path.join(work, "t.csv"), "name,v\n" + "".join(f"p{i},{i}\n" for i in range(10)))
    x = QgsVectorLayer(uri, label, prov)
    x.setSubsetString("\"v\" < 3")
    with st.unfiltered(x) as whole:
        n = len(list(whole.getFeatures()))
    check((n, len(list(x.getFeatures())), x.featureCount()) == (10, 3, 3), f"unfiltered: {label}")
    del x, whole
m = QgsVectorLayer("Point?field=v:integer", "mem", "memory")
fs = []
for i in range(10):
    f = QgsFeature(m.fields())
    f.setAttributes([i])
    fs.append(f)
m.dataProvider().addFeatures(fs)
m.setSubsetString("v < 3")
with st.unfiltered(m) as whole:
    n = len(list(whole.getFeatures()))
check((n, len(list(m.getFeatures()))) == (10, 3), "unfiltered: a memory layer")
check(not st.has_unsaved(lyr) and not raises(st.UnsavedEdits, lambda: st.guard_rewrite(lyr)), "a clean layer passes")
lyr.startEditing()
lyr.changeAttributeValue(1, lyr.fields().indexOf("name"), "changed")
check(st.has_unsaved(lyr) and "flt" in raises(st.UnsavedEdits, lambda: st.guard_rewrite(lyr)), "unsaved edits stop it")
lyr.rollBack()
prj.removeAllMapLayers()
del lyr

# ---- folders
d = folder("publish")
check(sw.folder_state(os.path.join(work, "missing"), "service.json", bool) == "new", "a missing folder is new")
check(sw.folder_state(d, "service.json", bool) == "new", "an empty folder is new")
os.makedirs(os.path.join(d, "data", "mine"))
text(os.path.join(d, "data", "mine", "survey.txt"), "user")
text(os.path.join(d, "data", "ours.fgb"), "old")
os.makedirs(os.path.join(d, "xyz", "3"))
text(os.path.join(d, "xyz", "3", "1.png"), "t")
check(sw.folder_state(d, "service.json", bool) == "foreign", "a folder with somebody's files is foreign")
text(os.path.join(d, "service.json"), "[1]")
check(sw.folder_state(d, "service.json", bool) == "foreign", "a marker that is no marker does not make it ours")
text(os.path.join(d, "service.json"), '{"format": "BMS1"}')
check(sw.folder_state(d, "service.json", lambda m: m["format"] == "BMS1") == "ours", "our own marker does")
text(os.path.join(work, "outside.txt"), "keep")
left = sw.clear_owned(d, ["data/ours.fgb", "xyz/3/1.png", "../outside.txt", "data", "", "gone.txt"])
check(not left and text(os.path.join(d, "data", "mine", "survey.txt")) == "user" and not os.path.exists(
    os.path.join(d, "xyz")) and not os.path.exists(os.path.join(d, "data", "ours.fgb")),
    "L10-01: only the listed files go, the user's stay, emptied folders go")
check(os.path.exists(os.path.join(work, "outside.txt")), "a listed name that leaves the folder is ignored")

# ---- small files
p = os.path.join(work, "index.json")
sw.write_small(p, "a")
sw.write_small(p, b"b")
check(text(p) == "b" and clean(work), "write_small")

# ---- SQLite addresses
for name in ("job #3 100%20", "a?b" if os.name != "nt" else "a&b=c", "مشروع 5%"):
    db = os.path.join(folder(name), "x.db")
    con = sqlite3.connect(db)
    con.execute("create table t(a)")
    con.execute("insert into t values (7)")
    con.commit()
    con.close()
    con = sqlite3.connect(sqlite_uri(db), uri=True)
    got = con.execute("select a from t").fetchone()
    denied = raises(sqlite3.OperationalError, lambda: con.execute("insert into t values (8)"))
    con.close()
    check(got == (7,) and bool(denied), f"L14-01: read-only address in the folder {name!r}")
check(sqlite_uri(r"\\server\share\a b#.gpkg") == "file:////server/share/a%20b%23.gpkg?mode=ro",
      "a network path has no host part (SQLite refuses one)")
check(raises(sqlite3.OperationalError, lambda: sqlite3.connect(sqlite_uri(os.path.join(work, "no.db")), uri=True)),
      "a missing database is an error, never a new empty one")

shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
