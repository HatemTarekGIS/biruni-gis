r"""Opening and saving projects made before redesign R1 moves no coordinate: nothing stored, EPSG:1111 stored, and
Kuwait's EPSG:1056 stored (in Riyadh: the old wrong button). The fixtures are written by the engine alone, before
anything of Biruni is installed.

Run:  engine\bin\python-qgis.bat tests\test_crs_no_silent_change.py
"""
import math
import os
import sys
import tempfile
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-crs-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("BIRUNI_PLUGINS") or os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem as CRS, QgsCoordinateTransform,  # noqa: E402
                       QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
prj = QgsProject.instance()
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_crs_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(title, body):
    print("\n== " + title, flush=True)
    try:
        body()
    except Exception as e:  # noqa: BLE001 - count it and go on
        import traceback

        traceback.print_exc()
        check(False, f"{title}: {type(e).__name__}: {e}")


def convert(src, dst, x, y, context=None):
    p = QgsCoordinateTransform(src, dst, context or QgsCoordinateTransformContext()).transform(QgsPointXY(x, y))
    return p.x(), p.y()


def place_in(crs, lon, lat):
    return convert(CRS("EPSG:4326"), crs, lon, lat)


def point_layer(crs, places, name="layer", add=True):
    lyr = QgsVectorLayer("Point?field=n:string", name, "memory")
    lyr.setCrs(crs)
    feats = []
    for lon, lat in places:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*place_in(crs, lon, lat))))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    if add:
        prj.addMapLayer(lyr)
    return lyr


def saved_layer(crs, places, name="layer"):
    """A point layer in a GeoPackage, so that it comes back with its features when a project is opened."""
    memory = point_layer(crs, places, name, add=False)
    path = os.path.join(TMP, name + "%d.gpkg" % len(os.listdir(TMP)))
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.layerName = name
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsCoordinateTransformContext(), options)
    lyr = QgsVectorLayer(path, name, "ogr")
    if not lyr.crs().authid():
        lyr.setCrs(crs)
    prj.addMapLayer(lyr)
    return lyr


def finish():
    print("\n%d failure(s)" % len(failures))
    for f in failures:
        print("  -", f)
    sys.stdout.flush()
    os._exit(1 if failures else 0)


RIYADH, JEDDAH, DAMMAM, JAZAN = (46.6753, 24.7136), (39.19, 21.49), (50.10, 26.43), (42.55, 16.89)
TABUK, NEOM, KUWAIT = (36.57, 28.38), (34.80, 28.10), (47.98, 29.37)

from qgis.core import QgsDatumTransform  # noqa: E402
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402

PAIRS = (("EPSG:20438", "EPSG:32638"), ("EPSG:4204", "EPSG:4326"), ("EPSG:20438", "EPSG:3857"))


def operation(src, dst, code):
    return next(o for o in QgsDatumTransform.operations(src, dst)
                if any(d.code == code and "EPSG" in d.authority for d in o.operationDetails))


def make(name, code):
    prj.clear()
    prj.setCrs(CRS("EPSG:32638"))
    saved_layer(CRS("EPSG:20438"), [RIYADH], "plan")
    saved_layer(CRS("EPSG:4204"), [RIYADH], "geographic")
    saved_layer(CRS("EPSG:4326"), [RIYADH], "new")
    if code:
        context = prj.transformContext()
        context.addCoordinateOperation(CRS("EPSG:20438"), CRS("EPSG:32638"),
                                       operation(CRS("EPSG:20438"), CRS("EPSG:32638"), code).proj)
        prj.setTransformContext(context)
    path = os.path.join(TMP, name + ".qgs")
    assert prj.write(path)
    return path


def probe():
    out = []
    for a, b in PAIRS:
        x, y = place_in(CRS(a), *RIYADH)
        out.append(convert(CRS(a), CRS(b), x, y, prj.transformContext()))
    return out


def state():
    c = prj.transformContext()
    return [(a, b, c.calculateCoordinateOperation(CRS(a), CRS(b))) for a, b in PAIRS]


def same(a, b):
    return all(math.dist(p, q) < 1e-9 for p, q in zip(a, b))


fixtures = {name: make(name, code) for name, code in (("nothing", ""), ("stored1111", "1111"), ("kuwait", "1056"))}
baseline = {}
for name, path in fixtures.items():
    prj.clear()
    assert prj.read(path)
    baseline[name] = (probe(), state())

from biruni.crs import operations, record  # noqa: E402

bar = QgsMessageBar()
plugin = types.SimpleNamespace(iface=types.SimpleNamespace(messageBar=lambda: bar))
undo = record.install(plugin)


def turn():
    for _i in range(5):
        QCoreApplication.processEvents()


def one(name):
    path = fixtures[name]
    prj.clear()
    turn()
    assert prj.read(path)
    turn()
    numbers, entries = baseline[name]
    check(same(probe(), numbers) and state() == entries and not prj.isDirty(),
          f"{name}: opening moves nothing, keeps the context and does not mark the project changed")
    check(prj.readEntry("Biruni", "crs/rules", "")[1] is False and prj.readEntry("Biruni", "crs/used", "")[1] is False,
          f"{name}: nothing is written by opening")
    copy = os.path.join(TMP, name + "_saved.qgs")
    assert prj.write(copy)
    check(not prj.isDirty() and state() == entries and same(probe(), numbers),
          f"{name}: saving keeps every number and leaves the project clean")
    check(prj.readEntry("Biruni", "crs/used", "")[1], f"{name}: the operation in use is recorded at save")
    prj.clear()
    turn()
    bar.clearWidgets()
    assert prj.read(copy)
    turn()
    items = [w.text() for w in bar.items()] if hasattr(bar, "items") else []
    check(same(probe(), numbers) and state() == entries and not prj.isDirty()
          and not any("saved" in t for t in items), f"{name}: the saved copy opens the same, with no drift message")
    # a layer added later follows no rule, because none was ever chosen
    saved_layer(CRS("EPSG:20437"), [(42.0, 24.0)], "later")
    turn()
    check(state() == entries and not prj.transformContext().calculateCoordinateOperation(CRS("EPSG:20437"), prj.crs()),
          f"{name}: a layer added later gets nothing stored")


for fixture in fixtures:
    section(fixture, lambda f=fixture: one(f))


def meeting():
    from qgis.PyQt.QtWidgets import QPushButton

    for name, asks in (("nothing", True), ("stored1111", False)):
        prj.clear()
        turn()
        undo.watch.drop_bars()
        assert prj.read(fixtures[name])
        turn()
        # the geographic layer's pair has nothing stored in either project
        check(len(undo.watch.bars) == 1, f"{name}: one question about Ain el Abd ({len(undo.watch.bars)})")


section("the question", meeting)
undo()
finish()
