"""Small faults of the tools: field rules on a large layer, the error explainer, the placing panels, two-zone grids,
the elevation window, the step recorder, the quick map sheet and two form messages.

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_tools.py
"""
import datetime as dt
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_sweep_cfg_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from PIL import Image  # noqa: E402
from qgis.analysis import QgsNativeAlgorithms  # noqa: E402
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsFieldConstraints,  # noqa: E402
                       QgsGeometry, QgsLayoutItemMap, QgsLayoutItemMapGrid as G, QgsPointXY, QgsPrintLayout,
                       QgsProject, QgsRectangle, QgsVectorLayer, QgsVectorLayerUtils)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QPoint, Qt  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QFileDialog, QWidget  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())

from biruni import (dem_derivatives_ui, explain, georef_pdf_ui, map_grid, mapsheet, mapsheet_dialog,  # noqa: E402
                    new_layer, quick_align as qa, rules, session_script)
from biruni import project as bp  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_sweep_")
prj = QgsProject.instance()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{name}: {type(e).__name__}: {e}")
    finally:
        prj.clear()


class _Bar:
    def __init__(self):
        self.msgs = []

    def __getattr__(self, name):
        return lambda *a, **k: self.msgs.append((name, a))


class _Iface:
    def __init__(self):
        self.w, self.bar, self.canvas = QWidget(), _Bar(), QgsMapCanvas()
        self.canvas.resize(400, 300)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32637"))
        self.canvas.setExtent(QgsRectangle(500000, 2699800, 500400, 2700100))

    def mainWindow(self):  # noqa: N802
        return self.w

    def messageBar(self):  # noqa: N802
        return self.bar

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def activeLayer(self):  # noqa: N802
        return None


def _rows(layer, rows):
    feats = []
    for row in rows:
        f = QgsFeature(layer.fields())
        f.setAttributes(list(row))
        feats.append(f)
    layer.dataProvider().addFeatures(feats)


def rules_unique():
    hard = QgsFieldConstraints.ConstraintStrength.ConstraintStrengthHard
    lyr = QgsVectorLayer("NoGeometry?field=a:int&field=b:string&field=c:double", "t", "memory")
    _rows(lyr, [(1, "x", 1.0), (1, "x", -1.0), (2, "", 2.0), (None, None, None), (None, "X", 3.0), (3, "y", 3.0)])
    kinds = QgsFieldConstraints.Constraint
    for idx, flag in ((0, kinds.ConstraintUnique), (1, kinds.ConstraintUnique), (1, kinds.ConstraintNotNull),
                      (2, kinds.ConstraintUnique)):
        lyr.setFieldConstraint(idx, flag, hard)
    lyr.setConstraintExpression(2, '"c" > 0')
    lyr.setFieldConstraint(2, kinds.ConstraintExpression, hard)
    engine = {(f.id(), lyr.fields().at(i).name()) for f in lyr.getFeatures() for i in range(3)
              if not QgsVectorLayerUtils.validateAttribute(lyr, f, i)[0]}
    mine = {(fid, name) for fid, name, _m in rules.problems(lyr)}
    check(mine == engine, f"the same rows break the rules as the engine says: {sorted(mine ^ engine)}")

    big = QgsVectorLayer("NoGeometry?field=no:int&field=name:string", "big", "memory")
    _rows(big, [(k, "n") for k in range(20000)])
    big.setFieldConstraint(0, kinds.ConstraintUnique, hard)
    t = time.perf_counter()
    bad = rules.problems(big)
    took = time.perf_counter() - t
    check(not bad and took < 8, f"20,000 unique numbers are checked in {took:.1f} s")

    listed = QgsVectorLayer("NoGeometry?field=no:int&field=tags:string[]", "listed", "memory")
    _rows(listed, [(1, ["a", "b"]), (2, ["a", "b"]), (3, ["c"])])
    listed.setFieldConstraint(1, kinds.ConstraintUnique, hard)
    check(len(rules.problems(listed)) == 2, "a field that holds lists can be unique too")


def explainer():
    for text, want in (("Field 'Area' does not exist", "field_not_found"),
                       ("band 4 does not exist", "raster_band"),
                       ("fid 12 already exists", "unique_constraint"),
                       ("Error 407 from proxy", "proxy"),
                       ("HTTP error 407", "proxy"),
                       ("D:/old/roads.shp does not exist", "file_not_found"),
                       ("Layer 'parcels' already exists in D:/p/p.gpkg", "output_exists")):
        got = (explain.find(text) or {}).get("id")
        check(got == want, f"{text!r} -> {want} (got {got})")
    got = (explain.find("Skipping feature 407") or {}).get("id")
    check(got != "proxy", f"a number 407 alone is not a proxy problem (got {got})")


def placing_panels():
    png = os.path.join(TMP, "plan.png")
    Image.new("RGB", (200, 100), "white").save(png)
    for name, make in (("Place Image", lambda a, i: qa.AlignPanel(a)),
                       ("Georeference", lambda a, i: georef_pdf_ui.GeorefPdfPanel(a, parent=i.w))):
        iface = _Iface()
        aligner = qa.QuickAligner(iface, png, 1, None)
        panel = make(aligner, iface)
        panel.show()
        QTest.keyClick(panel, Qt.Key.Key_Escape)
        check(not panel.isVisible() and not prj.mapLayers() and iface.canvas.mapTool() is not aligner.tool,
              f"{name}: Escape leaves placing mode ({len(prj.mapLayers())} layers left)")
        aligner.close()
        prj.clear()
    # the same image point clicked twice
    iface = _Iface()
    aligner = qa.QuickAligner(iface, png, 1, None)
    tool = aligner.tool
    tool.set_two_point(True)

    class Click:
        def __init__(self, x, y):
            self._p = QPoint(x, y)

        def pos(self):
            return self._p

        def button(self):
            return Qt.MouseButton.LeftButton

    for x, y in ((200, 150), (100, 80), (200, 150), (300, 200)):
        tool.canvasPressEvent(Click(x, y))
    check(len(tool.pairs) == 1, f"the same point twice is refused, not an error ({len(tool.pairs)} pairs)")
    aligner.close()


def zone_labels():
    crs = QgsCoordinateReferenceSystem("EPSG:32636")
    prj.setCrs(crs)
    layout = QgsPrintLayout(prj)
    layout.initializeDefaults()
    mp = QgsLayoutItemMap(layout)
    mp.attemptSetSceneRect(mp.sceneBoundingRect().__class__(0, 0, 200, 120))
    layout.addLayoutItem(mp)
    mp.setCrs(crs)
    mp.zoomToExtent(QgsRectangle(700000, 3300000, 900000, 3400000))   # 36E, the zone line, is inside
    grids = map_grid.add_grid(mp, style="projected", zone_mode="per_zone")
    check(len(grids) == 2, f"two grids across the zone line ({len(grids)})")
    shown = [[s for s in (G.BorderSide.Left, G.BorderSide.Right, G.BorderSide.Top, G.BorderSide.Bottom)
              if g.annotationDisplay(s) != G.DisplayMode.HideAll] for g in grids]
    check(not set(shown[0]) & set(shown[1]), f"no side of the frame carries both zones' labels {shown}")


def dem_window():
    dlg = dem_derivatives_ui.DemDerivativesDialog()

    class Task:
        cancelled = False

        def cancel(self):
            self.cancelled = True

    task = dlg._task = Task()
    dlg.show()
    QTest.keyClick(dlg, Qt.Key.Key_Escape)
    check(task.cancelled and not dlg.isVisible(), "closing the elevation window stops the job")
    dlg._on_finished(True, {"contours": {"path": "x.gpkg", "interval": 1}}, None, False)
    check(not prj.mapLayers(), "and nothing is added afterwards")
    seen = []
    original = dem_derivatives_ui.DemDerivativesDialog.exec
    dem_derivatives_ui.DemDerivativesDialog.exec = lambda self: seen.append(True)
    dem = os.path.join(TMP, "dem.tif")
    from osgeo import gdal

    ds = gdal.GetDriverByName("GTiff").Create(dem, 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((500000, 1, 0, 2700000, 0, -1))
    ds = None
    from qgis.core import QgsRasterLayer

    prj.addMapLayer(QgsRasterLayer(dem, "dem", "gdal"))
    try:
        opened = dem_derivatives_ui.open_dialog(None)
        check(not seen and opened.isVisible() and not opened.isModal(), "the window does not block the map")
        opened.close()
    finally:
        dem_derivatives_ui.DemDerivativesDialog.exec = original


def recorded_script():
    def step(alg, inputs, results, python=""):
        return {"time": dt.datetime(2026, 12, 24, 10, 0), "alg": alg, "inputs": inputs, "results": results,
                "python": python}

    one, two, out = "C:/tmp/a/OUTPUT.gpkg", "C:/tmp/b/OUTPUT.gpkg", "TEMPORARY_OUTPUT"
    steps = [step("native:buffer", {"INPUT": "D:/d/roads.shp", "DISTANCE": 5, "OUTPUT": out}, {"OUTPUT": one}),
             step("native:buffer", {"INPUT": "D:/d/wells.shp", "DISTANCE": 9, "OUTPUT": out}, {"OUTPUT": two}),
             step("native:mergevectorlayers", {"LAYERS": [one, two, "D:/d/extra.shp"], "OUTPUT": out},
                  {"OUTPUT": "C:/tmp/c/OUTPUT.gpkg"})]
    text = session_script.make_script(steps)
    check("C:/tmp/a" not in text and "step1['OUTPUT']" in text and "step2['OUTPUT']" in text,
          "results used inside a list are linked to their steps")
    check(text.count("D:/d/extra.shp") == 1 and "= 'D:/d/extra.shp'" in text,
          "a file inside a list is an input of the script")
    compile(text, "recorded", "exec")
    model = session_script.make_model(steps)
    merge = [c for c in model.childAlgorithms().values() if c.algorithmId() == "native:mergevectorlayers"][0]
    check(len(merge.parameterSources()["LAYERS"]) == 3, "the model carries the three links")
    bad = [step("native:buffer", {"INPUT": object(), "DISTANCE": 5, "OUTPUT": out}, {"OUTPUT": one})]
    text = session_script.make_script(bad)
    check("processing.run" not in text, "a step that cannot be written is left out, not half written")
    compile(text, "recorded", "exec")


def map_sheet():
    root, qgz, _gpkg = bp.create_folder_structure(TMP, "Sheet")
    prj.setFileName(qgz)
    crs = QgsCoordinateReferenceSystem("EPSG:32637")
    prj.setCrs(crs)
    square = QgsGeometry.fromPolygonXY([[QgsPointXY(500000, 2700000), QgsPointXY(500100, 2700000),
                                         QgsPointXY(500100, 2700100), QgsPointXY(500000, 2700000)]])
    iface = _Iface()
    iface.openLayoutDesigner = lambda layout: None
    dlg = mapsheet_dialog.MapSheetDialog(type("P", (), {"iface": iface})())
    dlg.parcel = (square, crs)
    was = QFileDialog.getSaveFileName
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
    try:
        dlg._make(True)
    finally:
        QFileDialog.getSaveFileName = was
    check(not prj.layoutManager().layouts() and not prj.mapLayers(),
          f"a cancelled save leaves nothing behind ({len(prj.layoutManager().layouts())} layouts)")
    mapsheet.build_layout(prj, mapsheet.SheetOptions(title="T", parcel=(square, crs)))
    corners = [lyr for lyr in prj.mapLayers().values() if lyr.name().startswith("Corners")]
    check(corners and corners[0].providerType() == "ogr" and corners[0].featureCount() == 3
          and corners[0].labelsEnabled(), "the numbered corners are saved in the project's database")
    prj.setDirty(False)


def field_names():
    for name in ("fid", "geom"):
        try:
            new_layer.fields_of([(name, "text")])
            check(False, f"{name} refused")
        except new_layer.Refused as e:
            check("same name" not in str(e) and name in str(e), f"the message for {name!r} says why: {e}")


for name, fn in (("rules", rules_unique), ("explainer", explainer), ("panels", placing_panels),
                 ("zones", zone_labels), ("dem", dem_window), ("script", recorded_script), ("sheet", map_sheet),
                 ("names", field_names)):
    attempt(name, fn)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"), flush=True)
app.exitQgis()
sys.exit(1 if failures else 0)
