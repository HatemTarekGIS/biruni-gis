"""Small faults of the office side: saved cadastre services, the activity log, country detection, the packaging
window, contours, "Check my data" and a handful of one-line ones.

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_cadastre_log.py
"""
import os
import sys
import tempfile
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_sweep_cfg_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from osgeo import gdal, osr  # noqa: E402
from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsFeedback, QgsField, QgsGeometry, QgsPointXY,  # noqa: E402
                       QgsProject, QgsRasterLayer, QgsSettings, QgsVectorLayer)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QMetaType, Qt  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QFileDialog  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import activity, cartography, create_layers, project_doctor  # noqa: E402
from biruni.project_ui import package  # noqa: E402
from biruni.quality import health, health_dialog  # noqa: E402
from biruni.regions import custom_cadastre as cc, detect  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_sweep_")
prj = QgsProject.instance()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def attempt(name, fn):
    """One area failing with an exception must not hide the others."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{name}: {type(e).__name__}: {e}")
    finally:
        prj.clear()


def layer(uri, name, wkts=(), attrs=None):
    lyr = QgsVectorLayer(uri, name, "memory")
    feats = []
    for k, wkt in enumerate(wkts):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        if attrs:
            f.setAttributes(attrs[k])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    return lyr


def cadastre_names():
    QgsSettings().remove(cc.SETTINGS_KEY)
    make = lambda name, sid="": cc.CustomService(id=sid, name=name, kind=cc.KIND_ARCGIS,  # noqa: E731
                                                 url="https://example.org/FeatureServer/0", ref_field="ref")
    a = cc.upsert_service(make("بلدية الجيزة"))
    b = cc.upsert_service(make("بلدية القاهرة"))
    check([s.name for s in cc.load_services()] == ["بلدية الجيزة", "بلدية القاهرة"] and a.id != b.id,
          "two Arabic-named services are both kept")
    cc.upsert_service(make("Town"))
    cc.upsert_service(make("Town"))
    check(len(cc.load_services()) == 4, "two new services with one English name are both kept")
    cc.upsert_service(make("بلدية الجيزة ٢", a.id))
    names = [s.name for s in cc.load_services()]
    check(len(names) == 4 and names[0] == "بلدية الجيزة ٢", "saving an existing service still replaces it")
    QgsSettings().remove(cc.SETTINGS_KEY)


def cadastre_error_reply():
    reply = b'{"error": {"code": 400, "message": "Invalid URL"}}'
    try:
        got = cc.inspect_fields("https://example.org/FeatureServer/0", cc.KIND_ARCGIS, get=lambda _u: reply)
        check(False, f"a server error must not read as {len(got)} fields")
    except RuntimeError as e:
        check("Invalid URL" in str(e), "the server's own error message is shown")


def activity_log():
    canvas = QgsMapCanvas()
    log = activity.ActivityLogger(SimpleNamespace(iface=SimpleNamespace(mapCanvas=lambda: canvas)))
    log.install()
    try:
        # a temporary map that is closed leaves nothing behind for the next project
        prj.addMapLayer(layer("Point?crs=EPSG:4326", "Secret"))
        prj.clear()
        check(not log.pending and not log.minutes, "closing a temporary map drops its events")
        a, c = os.path.join(TMP, "a.qgz"), os.path.join(TMP, "c.qgz")
        prj.addMapLayer(layer("Point?crs=EPSG:4326", "Wells"))
        prj.write(a)
        prj.clear()
        for name in ("a", "c"):
            path = os.path.join(TMP, name + ".activity.sqlite")
            if os.path.exists(path):
                os.remove(path)
        activity._READY.clear()
        prj.read(a)
        events, sessions, _ = activity.ActivityStore(os.path.join(TMP, "a.activity.sqlite")).read()
        kinds = [(e["category"], e["action"], e["target"]) for e in events]
        check(len(sessions) == 1, f"opening a project is one session ({len(sessions)})")
        check(not [k for k in kinds if k[0] == "layer"], f"opening does not count layers as added: {kinds}")
        # an idle minute writes nothing
        log._tick()
        before = open(os.path.join(TMP, "a.activity.sqlite"), "rb").read()
        log._tick()
        check(open(os.path.join(TMP, "a.activity.sqlite"), "rb").read() == before,
              "an idle minute does not rewrite the database")
        # Save As: what happens next belongs to the new project
        prj.write(c)
        prj.addMapLayer(layer("Point?crs=EPSG:4326", "Later"))
        log.flush()
        in_a = [e["target"] for e in activity.ActivityStore(os.path.join(TMP, "a.activity.sqlite")).read()[0]]
        c_path = os.path.join(TMP, "c.activity.sqlite")
        in_c = [e["target"] for e in activity.ActivityStore(c_path).read()[0]] if os.path.exists(c_path) else []
        check("Later" in in_c and "Later" not in in_a, f"after Save As the events go to the new project {in_c}")
        # closing does not log the layers as removed
        prj.clear()
        events = activity.ActivityStore(c_path).read()[0]
        check(not [e for e in events if e["action"] == "removed"], "closing a project does not count removals")
        # a layer removed by hand is still logged
        prj.read(a)
        prj.removeMapLayer(prj.mapLayersByName("Wells")[0].id())
        log.flush()
        events = activity.ActivityStore(os.path.join(TMP, "a.activity.sqlite")).read()[0]
        check([e["target"] for e in events if e["action"] == "removed"] == ["Wells"], "a real removal is logged")
    finally:
        log.unload()


def country_with_basemap():
    QgsSettings().remove(detect.SETTING)
    prj.addMapLayer(layer("Point?crs=EPSG:4326", "Cairo", ["POINT(31.24 30.04)"]))
    check(detect.from_project(prj) == "EG", "data in Cairo gives Egypt")
    base = QgsRasterLayer("type=xyz&url=file:///no-such-tiles/{z}/{x}/{y}.png&zmin=0&zmax=19", "Basemap", "wms")
    check(base.isValid(), "the test basemap loads")
    prj.addMapLayer(base)
    check(detect.from_project(prj) == "EG", f"a world basemap does not hide the country: {detect.from_project(prj)!r}")
    prj.addMapLayer(layer("Polygon?crs=EPSG:4326", "World", ["POLYGON((-179 -80,179 -80,179 80,-179 80,-179 -80))"]))
    check(detect.from_project(prj) == "EG", "nor does a world-wide vector layer")


def package_escape():
    win = package.ProgressWindow(None)
    QTest.keyClick(win.dlg, Qt.Key.Key_Escape)
    check(win.cancelled(), "Escape on the packaging window cancels the packaging")
    check(win.dlg.isVisible(), "and the window stays until the work has stopped")
    win.close()
    check(not win.dlg.isVisible(), "close() still closes it")
    other = package.ProgressWindow(None)
    other.dlg.close()
    check(other.cancelled(), "the window's close button cancels too")
    other.close()


def _dem(path, epsg, origin, pixel):
    ds = gdal.GetDriverByName("GTiff").Create(path, 200, 200, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((origin[0], pixel, 0, origin[1], 0, -pixel))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    import numpy as np

    ds.GetRasterBand(1).WriteArray(np.repeat(np.arange(200, 0, -1, dtype="float32")[:, None], 200, axis=1))  # up = north
    ds = None
    return QgsRasterLayer(path, "dem", "gdal")


def contours_uphill():
    dem = _dem(os.path.join(TMP, "dem.tif"), 32637, (500000, 2700200), 1)
    # westwards has the higher (north) side on its right: it must be turned
    for wkt in ("LineStringZ(500150 2700100 7, 500100 2700100 8, 500050 2700100 9)",
                "MultiLineStringZ((500150 2700100 7, 500100 2700100 8),(500090 2700100 1, 500050 2700100 2))",
                "LineStringM(500150 2700100 7, 500050 2700100 9)"):
        kind = wkt.split("(")[0].strip()
        lyr = layer(f"{kind}?crs=EPSG:32637", "c", [wkt])
        turned = cartography.orient_uphill(lyr, dem)
        g = next(lyr.getFeatures()).geometry()
        lyr.rollBack()
        first = next(g.vertices())
        value = first.m() if kind.endswith("M") else first.z()
        check(turned == 1 and g.wkbType() == lyr.wkbType() and value != 7,
              f"{kind}: turned, heights kept ({g.asWkt(0)[:60]})")
    # the same lines in degrees over the metre DEM: the sampling distance must be in the line's units
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform

    to_geo = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32637"),
                                    QgsCoordinateReferenceSystem("EPSG:4326"), prj)
    g = QgsGeometry.fromWkt("LineString(500150 2700100, 500140 2700100, 500130 2700100)")
    g.transform(to_geo)
    lyr = layer("LineString?crs=EPSG:4326", "geo", [g.asWkt()])
    check(cartography.orient_uphill(lyr, dem) == 1, "lines in degrees over a metre DEM are turned")
    lyr.rollBack()


def check_data_survives_removal():
    a = layer("Point?crs=EPSG:4326", "a", ["POINT(1 1)"])
    b = layer("Point?crs=EPSG:4326", "b", ["POINT(2 2)"])
    c = layer("Point?crs=EPSG:4326", "c", ["POINT(3 3)"])
    for lyr in (a, b, c):
        prj.addMapLayer(lyr)
    ids = [b.id(), c.id()]
    feedback = QgsFeedback()
    done = []

    def remove(_v):
        if not done:
            done.append(True)
            prj.removeMapLayers([a.id(), b.id()])

    feedback.progressChanged.connect(remove)
    issues = health.scan_project(prj, feedback)
    check({i.layer_id for i in issues} <= set(ids), "removed layers leave no rows")
    check(any(i.layer_id == ids[1] for i in issues), "the other layers are still checked")


def overlap_caps():
    squares = [f"POLYGON(({k} 0,{k + 2} 0,{k + 2} 2,{k} 2,{k} 0))" for k in range(6)]
    lyr = layer("Polygon?crs=EPSG:32637", "p", squares)
    prj.addMapLayer(lyr)
    was = health.MAX_OVERLAP_CHECKS, health.MAX_OVERLAP_POLYGONS
    try:
        check(not [i for i in health.scan_project(prj) if i.kind == "overlap_capped"], "no note below the limits")
        health.MAX_OVERLAP_CHECKS = 2
        check([i for i in health.scan_project(prj) if i.kind == "overlap_capped"], "the check limit is said")
        health.MAX_OVERLAP_CHECKS, health.MAX_OVERLAP_POLYGONS = was[0], 3
        check([i for i in health.scan_project(prj) if i.kind == "overlap_capped"], "the polygon limit is said")
    finally:
        health.MAX_OVERLAP_CHECKS, health.MAX_OVERLAP_POLYGONS = was


class _Bar:
    def __init__(self):
        self.msgs = []

    def __getattr__(self, name):
        return lambda *a, **k: self.msgs.append((name, a))


def export_to_locked_file():
    bar = _Bar()
    dlg = health_dialog.HealthDialog(SimpleNamespace(iface=SimpleNamespace(
        mainWindow=lambda: None, messageBar=lambda: bar), theme=None))
    target = os.path.join(TMP, "open.csv")
    os.makedirs(target)          # open() raises PermissionError, as for a file held by Excel
    was = QFileDialog.getSaveFileName
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (target, ""))
    try:
        dlg.export_csv()
    finally:
        QFileDialog.getSaveFileName = was
    check([m for m, _a in bar.msgs] == ["pushWarning"], f"a file that cannot be written is said {bar.msgs}")


def contour_style_error():
    from biruni import commands

    lyr = layer("LineString?crs=EPSG:32637", "plain", ["LineString(0 0, 1 1)"])
    prj.addMapLayer(lyr)
    bar = _Bar()
    iface = SimpleNamespace(activeLayer=lambda: lyr, messageBar=lambda: bar,
                            layerTreeView=lambda: SimpleNamespace(selectedLayers=lambda: []))
    commands._contour_style(SimpleNamespace(iface=iface))
    check([m for m, _a in bar.msgs] == ["pushWarning"], f"a layer with no heights gets a message {bar.msgs}")


def case_only_rename():
    folder = os.path.join(TMP, "ren")
    os.makedirs(folder)
    qgz = os.path.join(folder, "proj.qgz")
    prj.write(qgz)
    prj.clear()
    new = project_doctor.rename_project_files(qgz, "Proj", check_locks=False)
    check("Proj.qgz" in os.listdir(folder) and new.endswith("Proj.qgz"), "a change of capitals only is a rename")
    from biruni.project_ui import rename

    prj.read(new)
    panel = SimpleNamespace(_where=lambda: (new, "Proj", folder))
    check(rename.RenamePanel.problem(panel, "PROJ") == "", "and the window does not refuse it")


def empty_copy_virtual_field():
    lyr = layer("Point?crs=EPSG:4326&field=a:int", "src")
    lyr.addExpressionField('"a" * 2', QgsField("twice", QMetaType.Type.Int))
    out = create_layers.create_empty_copy(lyr, gpkg="", project=prj, add_to_project=False)
    idx = out.fields().indexOf("twice")
    check(idx >= 0 and out.fields().fieldOrigin(idx) == Qgis.FieldOrigin.Expression,
          "a virtual field stays virtual in an empty copy")


def arabic_pdf_link():
    from qgis.PyQt.QtGui import QPainter, QPdfWriter

    path = os.path.join(TMP, "link.pdf")
    writer = QPdfWriter(path)
    p = QPainter(writer)
    p.drawLine(0, 0, 100, 100)
    p.end()
    n = cartography.add_pdf_links(path, [(0, (10, 10, 30, 8), "https://example.org/خريطة?q=a%20b&x=(1)")], [(210, 297)])
    data = open(path, "rb").read()
    check(n == 1 and b"https://example.org/%D8%AE%D8%B1%D9%8A%D8%B7%D8%A9?q=a%20b&x=\\(1\\))" in data,
          "a link with Arabic letters is percent-encoded")


for name, fn in (("cadastre names", cadastre_names), ("cadastre error", cadastre_error_reply),
                 ("activity", activity_log), ("country", country_with_basemap), ("package", package_escape),
                 ("contours", contours_uphill), ("removal", check_data_survives_removal), ("caps", overlap_caps),
                 ("export", export_to_locked_file), ("contour style", contour_style_error),
                 ("rename", case_only_rename), ("empty copy", empty_copy_virtual_field), ("pdf", arabic_pdf_link)):
    attempt(name, fn)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"), flush=True)
app.exitQgis()
sys.exit(1 if failures else 0)
