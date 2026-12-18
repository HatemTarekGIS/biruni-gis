"""Things that froze the program on big layers or a dead network place (review of 2026-12-17)."""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransformContext,  # noqa: E402
                       QgsFeature, QgsFeedback, QgsGeometry, QgsPointXY, QgsProcessingContext, QgsProject,
                       QgsRectangle, QgsVectorFileWriter, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication, QEvent  # noqa: E402
from qgis.PyQt.QtWidgets import QDialog, QSpinBox, QWidget  # noqa: E402

from biruni import spatial_filter as sf  # noqa: E402
from biruni.fingerprint import ui as fp  # noqa: E402
from biruni.insight import spellcheck  # noqa: E402
from biruni.map_studio import thematic, thematic_dialog  # noqa: E402
from biruni.quality import health  # noqa: E402
from biruni.startpage import PathProbe  # noqa: E402
from biruni.ui_kit.dialogs import run_dialog  # noqa: E402

T = tempfile.mkdtemp()
failures = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


def timed(fn):
    t = time.perf_counter()
    r = fn()
    return r, time.perf_counter() - t


# ---- show only inside an area ---------------------------------------------------------------------------------
SIDE = 350        # 122,500 points
mem = QgsVectorLayer("Point?crs=EPSG:32636&field=val:integer&field=name:string", "mem", "memory")
feats = []
for i in range(SIDE * SIDE):
    f = QgsFeature(mem.fields())
    f.setAttributes([i % 100, "a" if i % 3 else "b"])
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(i % SIDE, i // SIDE)))
    feats.append(f)
mem.dataProvider().addFeatures(feats)


def saved(driver, name):
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = driver
    path = os.path.join(T, name)
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
    lyr = QgsVectorLayer(path, name, "ogr")
    assert lyr.isValid()
    return lyr


gpkg, shp = saved("GPKG", "big.gpkg"), saved("ESRI Shapefile", "big.shp")
QgsProject.instance().addMapLayers([mem, gpkg, shp])
crs = QgsCoordinateReferenceSystem("EPSG:32636")
# a diamond: no long runs of neighbouring numbers are a whole file, about half of the points are inside
half = QgsGeometry.fromWkt("POLYGON((175 -1, 351 175, 175 351, -1 175, 175 -1))")
want = sum(1 for f in feats if half.intersects(f.geometry()))
for lyr in (mem, gpkg):
    res, s = timed(lambda: sf.apply_to_layers([lyr], half, crs))
    n, s2 = timed(lambda: sum(1 for _ in lyr.getFeatures()))
    check(res["filtered"] == {lyr.id(): want} and n == want, f"{lyr.name()}: {n} of {want} features")
    check(s + s2 < 15, f"{lyr.name()}: {s:.1f} + {s2:.1f} s")
    sf.clear_layers()
    check(lyr.featureCount() == SIDE * SIDE and lyr.subsetString() == "", f"{lyr.name()}: back")
mem_ids = sorted(mem.allFeatureIds())
check(not sf.too_many(mem, "expression", mem_ids) and not sf.too_many(gpkg, "ogr", mem_ids), "databases take any number")
scattered = sorted(shp.allFeatureIds())[::10]
check(sf.too_many(shp, "ogr", scattered), "a shapefile does not take a long list")
real = sf.matching
sf.matching = lambda *a, **k: (scattered, [])
res = sf.apply_to_layers([shp], half, crs)
sf.matching = real
check(not res["filtered"] and len(res["skipped"]) == 1 and res["skipped"][0][1] != sf.tr("the filter was refused") and shp.subsetString() == "",
      "it is skipped with the reason")
low = QgsGeometry.fromRect(QgsRectangle(-1, -1, SIDE + 1, 99.5))      # one unbroken run of numbers
res = sf.apply_to_layers([shp], low, crs)
check(res["filtered"] == {shp.id(): SIDE * 100} and shp.featureCount() == SIDE * 100, "a run of rows works on a shapefile")
sf.clear_layers()
check(sf.id_clause(shp, "ogr", [1, 2, 9]) == "FID IN (1,2,9)" and sf.id_clause(gpkg, "ogr", []) == '"fid" IN (-1)',
      "short lists as before")

# ---- thematic maps --------------------------------------------------------------------------------------------
full = thematic.analyse(mem, "val")
part = thematic.analyse(mem, "val", thematic._values(mem, "val", thematic.SAMPLE))
check(full["kind"] == part["kind"] and (full["min"], full["max"]) == (part["min"], part["max"]), "same kind from a part")
reads = []
keep = thematic._values
thematic._values = lambda *a: (reads.append(a), keep(*a))[1]
dlg = thematic_dialog.ThematicDialog(None, mem)
reads.clear()
dlg.refresh()
thematic._values = keep
check(len(reads) == 1 and reads[0][2] == thematic.SAMPLE, f"one reading for each refresh ({len(reads)})")
dlg.deleteLater()

# ---- check my data: progress and cancel while polygons are compared -------------------------------------------------
poly = QgsVectorLayer("Polygon?crs=EPSG:32636", "poly", "memory")
fs = []
for i in range(3000):
    f = QgsFeature()
    x, y = i % 60, i // 60
    f.setGeometry(QgsGeometry.fromRect(QgsRectangle(x, y, x + 1.2, y + 1.2)))
    fs.append(f)
poly.dataProvider().addFeatures(fs)
fb = QgsFeedback()
seen = []
fb.progressChanged.connect(seen.append)
health.scan_layer(poly, QgsProject.instance(), fb, 0.0, 100.0)
check(len([v for v in seen if v > 85]) > 5 and seen == sorted(seen), "progress goes on while overlaps are looked for")

# ---- spelling marks --------------------------------------------------------------------------------------------


class Found:
    def __init__(self, fid):
        self.layer_id, self.field, self.fid = mem.id(), "name", fid


n = spellcheck.mark_table(mem, [Found(i) for i in mem_ids[:20000]])
check(n == spellcheck.MAX_MARKS, f"{n} cells marked")
spellcheck.clear_marks(mem)

# ---- the certificate --------------------------------------------------------------------------------------------


class Bar:
    def pushMessage(self, *a):
        self.last = a[1]


class Iface:
    bar = Bar()

    def messageBar(self):
        return self.bar

    def mainWindow(self):
        return None


class Plugin:
    iface = Iface()


fp._chosen = lambda plugin: [gpkg]
path = os.path.join(T, "d" + fp.PROOF)
real_feedback = fp.Progress.feedback
fp.Progress.feedback = lambda self, p: False
check(fp.certificate_ui(Plugin(), path) is None and not os.path.exists(path), "cancelled: nothing written")
fp.Progress.feedback = real_feedback
cert = fp.certificate_ui(Plugin(), path)
check(cert and cert["code"] == fp.core.read_json(path)["code"] if hasattr(fp.core, "read_json") else bool(cert), "written")
plain = fp.core.build(gpkg, commit=True, sums=True)
with fp.Progress(None, "x") as p:
    check(fp.core.build(gpkg, commit=True, sums=True, feedback=p.feedback).root == plain.root, "the same codes")

# ---- a dead network place ---------------------------------------------------------------------------------------
probe = PathProbe()
answers = []
probe.answer.connect(lambda p, ok: answers.append((p, ok)))
exists = os.path.exists
os.path.exists = lambda p: (time.sleep(1.0), False)[1]
got, s = timed(lambda: [probe.ask(p) for p in ("//dead/a.qgz", "//dead/b.qgz")])
check(got == [None, None] and s < 0.3, f"asking does not wait ({s:.2f} s)")
end = time.time() + 5
while len(answers) < 2 and time.time() < end:
    QCoreApplication.processEvents()
    time.sleep(0.02)
os.path.exists = exists
check(sorted(answers) == [("//dead/a.qgz", False), ("//dead/b.qgz", False)], "the answers come later")
check(probe.ask("//dead/a.qgz") is False and not probe.waiting, "and are remembered")

# ---- dialogs are let go -----------------------------------------------------------------------------------------
owner = QWidget()


class D(QDialog):
    def __init__(self):
        super().__init__(owner)
        self.box = QSpinBox(self)
        self.box.setValue(7)

    def exec(self):
        return 1


d = D()
check(run_dialog(d) == 1 and d.box.value() == 7, "values can be read after the dialog")
QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
QCoreApplication.processEvents()
check(not sip.isdeleted(d) and d.box.value() == 7 and d not in owner.findChildren(QDialog),
      "the owner lets go of it, and an event loop before the values are read does not delete it")
box = d.box
del d
import gc  # noqa: E402
gc.collect()
check(sip.isdeleted(box), "and it is deleted once the caller lets go of it")

# ---- side roads --------------------------------------------------------------------------------------------------
from biruni.algorithms.network_od import RoadNetwork  # noqa: E402


class Says(QgsFeedback):
    def __init__(self):
        super().__init__()
        self.said = []

    def pushInfo(self, text):
        self.said.append(text)


def roads(*wkts):
    lyr = QgsVectorLayer("LineString?crs=EPSG:32636", "r", "memory")
    out = []
    for w in wkts:
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromWkt(w))
        out.append(f)
    lyr.dataProvider().addFeatures(out)
    lyr.sourceCrs = lyr.crs
    return lyr


def route(lyr, a, b, tolerance=0.0):
    says = Says()
    net = RoadNetwork(lyr, QgsProcessingContext(), says, tolerance=tolerance)
    va, vb = net.build([QgsPointXY(*a), QgsPointXY(*b)])
    tree, _cost = net.solve(va, 0)
    return net.path(tree, va, vb), says.said


r, said = route(roads("LINESTRING(500000 3000000, 500100 3000000)", "LINESTRING(500050 3000000, 500050 3000080)"),
                (500000, 3000000), (500050, 3000080))
check(r is not None and abs(r[1] - 130) < 0.5 and not said, f"a side road is joined: {r and round(r[1], 2)} m")
gap = roads("LINESTRING(500000 3000000, 500100 3000000)", "LINESTRING(500050 3000002, 500050 3000080)")
r, said = route(gap, (500000, 3000000), (500050, 3000080))
check(r is None and len(said) == 1 and "2" in said[0], "a gap of 2 m is not, and the parts are told")
r, said = route(gap, (500000, 3000000), (500050, 3000080), tolerance=3)
check(r is not None and not said, "with a tolerance of 3 m it is")
r, said = route(roads("LINESTRING(500000 3000000, 500100 3000000)", "LINESTRING(500050 2999900, 500050 3000080)"),
                (500000, 3000000), (500050, 3000080))
check(r is None and said, "roads that only cross stay apart (a bridge)")

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.stdout.flush()
os._exit(1 if failures else 0)
