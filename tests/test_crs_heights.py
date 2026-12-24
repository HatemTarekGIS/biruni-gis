"""The bundled EGM96 grid (crs/heights.py): it is installed whole or not at all, in a profile whose folder has Arabic
letters and spaces; the engine converts with it; a project that holds EGM96 heights is told once and can keep the old
numbers, also after saving and opening again.

Run:  PYTHONUTF8=1 QT_QPA_PLATFORM=offscreen engine/bin/python-qgis.bat tests/test_crs_heights.py
"""
import os
import shutil
import sys
import tempfile
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

TMP = tempfile.mkdtemp(prefix="biruni_heights_")
CFG = os.path.join(TMP, "profile with spaces")
ARABIC = os.path.join(TMP, "ملف المستخدم مع مسافات", "proj")
os.makedirs(CFG)
os.makedirs(ARABIC)
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CFG        # Qt reads it in the ANSI code page: no Arabic here
os.environ["PROJ_USER_WRITABLE_DIRECTORY"] = os.path.join(TMP, "projuser")

from osgeo import osr  # noqa: E402
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,  # noqa: E402
                       QgsFeature, QgsFeatureRequest, QgsGeometry, QgsPoint, QgsProject, QgsSettings, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow, QPushButton  # noqa: E402

from biruni import proj_grids  # noqa: E402
from biruni.crs import heights  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# lat, lon, EGM96 undulation of GeographicLib's GeoidEval (NGA 5' grid, cubic): an independent reference
CITIES = {"Cairo": (30.0444, 31.2357, 15.3997), "Alexandria": (31.2001, 29.9187, 15.4412),
          "Aswan": (24.0889, 32.8998, 10.4994), "Riyadh": (24.7136, 46.6753, -7.5470),
          "Jeddah": (21.4858, 39.1925, 4.3895), "Dammam": (26.4207, 50.0888, -25.9508)}
C = QgsCoordinateReferenceSystem
GRID = heights.GRID_NAMES[heights.EGM96]


def z_of(src, dst, lon, lat, context, z=100.0):
    xf = QgsCoordinateTransform(src, dst, context)
    g = QgsGeometry(QgsPoint(lon, lat, z))
    g.transform(xf, Qgis.TransformDirection.Forward, True)
    return g.constGet().z()


def requested_z(layer, project):
    request = QgsFeatureRequest().setDestinationCrs(C("EPSG:4979"), project.transformContext())
    return [f.geometry().constGet().z() for f in layer.getFeatures(request)][0]


def point_layer(crs, x, y, name="heights", vertical=None):
    layer = QgsVectorLayer("PointZ", name, "memory")
    layer.setCrs(crs)
    if vertical:
        layer.setVerticalCrs(C(vertical))
    f = QgsFeature()
    f.setGeometry(QgsGeometry(QgsPoint(x, y, 100.0)))
    layer.dataProvider().addFeatures([f])
    layer.updateExtents()
    return layer


def parts(folder):
    return [n for n in os.listdir(folder) if n.endswith(".part")]


try:
    check("profile with spaces" in proj_grids.install_dir(), f"own profile: {proj_grids.install_dir()}")

    # ---- 1) before the grid: heights pass unchanged (another thread: PROJ remembers a missing grid per thread) ----
    before = []
    worker = threading.Thread(target=lambda: before.append(
        z_of(C("EPSG:9707"), C("EPSG:4979"), 31.2357, 30.0444, QgsProject.instance().transformContext())))
    worker.start()
    worker.join()
    engine_has_it = heights.sample_grid(heights.grid_path(), 30.0444, 31.2357) is not None \
        and GRID in proj_grids.installed_grids()
    check(engine_has_it or (before and abs(before[0] - 100.0) < 1e-6), f"before: EGM96 100 m stays {before}")

    # ---- 2) the copy, in a folder with Arabic letters and spaces ----
    real_install_dir = proj_grids.install_dir
    proj_grids.install_dir = lambda: ARABIC
    target = os.path.join(ARABIC, GRID)
    real_copy = shutil.copyfile

    def half(source, dest, *a, **k):
        with open(source, "rb") as f, open(dest, "wb") as out:
            out.write(f.read(1000000))
        raise OSError("disk full")

    shutil.copyfile = half
    check(not heights.ensure_bundled() and not os.path.exists(target) and not parts(ARABIC),
          "a failed copy returns False and leaves neither a grid nor a part")
    shutil.copyfile = real_copy

    # a truncated grid and an abandoned part from a killed run are replaced
    with open(os.path.join(heights.BUNDLED_DIR, GRID), "rb") as f:
        data = f.read()
    check(len(data) == heights.GRID_SIZES[heights.EGM96], f"the bundled grid is {len(data)} bytes")
    with open(target, "wb") as f:
        f.write(data[:700000])
    with open(os.path.join(ARABIC, ".egm96-dead.part"), "wb") as f:
        f.write(b"x")
    check(heights.ensure_bundled(), "ensure_bundled() succeeds")
    with open(target, "rb") as f:
        check(f.read() == data and not parts(ARABIC), "the grid is whole and no part is left")
    stamp = os.path.getmtime(target)
    check(heights.ensure_bundled() and os.path.getmtime(target) == stamp, "a second run copies nothing")

    # PROJ itself finds it by name in that folder
    old_paths = osr.GetPROJSearchPaths()
    osr.SetPROJSearchPaths([ARABIC] + old_paths)
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    options = osr.CoordinateTransformationOptions()
    options.SetOperation("+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad +step +proj=vgridshift "
                         f"+grids={GRID} +multiplier=1 +step +proj=unitconvert +xy_in=rad +xy_out=deg")
    seen = osr.CoordinateTransformation(wgs, wgs, options).TransformPoint(30.0444, 31.2357, 100.0)[2]        # a written operation takes (y, x) here
    check(abs(seen - 115.398) < 0.01, f"PROJ reads the grid from the Arabic folder ({seen:.3f})")
    osr.SetPROJSearchPaths(old_paths)
    check(heights.sample_grid(target, 30.0444, 31.2357) is not None, "GDAL reads it there too")
    proj_grids.install_dir = real_install_dir
    check(heights.ensure_bundled() and not parts(proj_grids.install_dir()), "installed in the profile")

    # ---- 3) the engine converts, and the numbers agree with an independent source ----
    context = QgsProject.instance().transformContext()
    for city, (lat, lon, reference) in CITIES.items():
        n = heights.undulation(lat, lon)
        engine = z_of(C("EPSG:9707"), C("EPSG:4979"), lon, lat, context) - 100.0
        check(n is not None and abs(n - reference) < 0.5 and abs(engine - n) < 0.05,
              f"{city}: N = {n:.3f} m, engine {engine:.3f}, GeographicLib {reference:.3f} "
              f"(diff {n - reference:+.3f})")
    check(heights.undulation(95, 0) is None and heights.undulation(float("nan"), 0) is None, "no number off the earth")
    edge = [heights.undulation(10.0, lon) for lon in (-180.0, 180.0, 179.99999, -179.99999)]
    check(max(edge) - min(edge) < 0.01, f"the same value on both sides of the date line {edge}")
    info = {g["model"]: g for g in heights.grids()}
    check(info[heights.EGM96]["here"] and info[heights.EGM96]["url"].endswith(GRID)
          and set(info[heights.EGM96]) == {"model", "name", "size", "here", "url", "note"}, "grids() lists both models")

    # ---- 4) the notice and "keep the previous behaviour" ----
    window = QMainWindow()
    bar = QgsMessageBar(window)

    class Iface:
        def mainWindow(self):
            return window

        def messageBar(self):
            return bar

    class Plugin:
        iface = Iface()

    prj = QgsProject.instance()
    prj.clear()
    QgsSettings().remove(heights.TOLD_KEY)
    undo = heights.install(Plugin())
    watcher = Plugin._heights_watcher if hasattr(Plugin, "_heights_watcher") else None
    watcher = watcher or window.findChild(type(undo.__self__))
    shown = []
    real_show = watcher.show_notice
    watcher.show_notice = lambda layer: (shown.append(layer.name()), real_show(layer))

    def settle():
        for _ in range(5):
            QCoreApplication.processEvents()

    prj.addMapLayer(point_layer(C("EPSG:4326"), 31.2357, 30.0444, "flat"))
    settle()
    check(not shown, "no notice without EGM96 heights")

    prj.clear()
    prj.setCrs(C("EPSG:4326"))
    layer = point_layer(C("EPSG:9707"), 31.2357, 30.0444, "bench marks")
    compound, _err = QgsCoordinateReferenceSystem.createCompoundCrs(C("EPSG:32636"), C("EPSG:5773"))
    custom = point_layer(compound, 329899.643, 3325016.736, "custom compound")
    prj.addMapLayers([layer, custom])
    path = os.path.join(TMP, "مشروع.qgs")
    prj.write(path)
    check(abs(requested_z(layer, prj) - 115.4) < 0.1, "with the grid the heights are converted")
    settle()
    check(shown == ["bench marks"], f"one notice {shown}")
    check(not prj.isDirty(), "being told does not mark the project as changed")
    text = heights.notice_text(layer, heights.difference_at(layer, prj))
    check("bench marks" in text and "+15.4" in text, text)
    buttons = {b.objectName(): b for b in watcher.widget.findChildren(QPushButton)}
    check({"BiruniHeightsDetails", "BiruniHeightsKeep"} <= set(buttons), "the bar has Details and Keep")
    buttons["BiruniHeightsDetails"].click()
    check(watcher.details is not None and "EPSG:4979" in watcher.details.text(), "Details opens")
    watcher.details.close()
    prj.addMapLayer(point_layer(C("EPSG:9707"), 31.3, 30.1, "more"))
    settle()
    check(len(shown) == 1, "not told a second time")

    buttons["BiruniHeightsKeep"].click()
    check(heights.keeps_previous(prj) and prj.isDirty(), "Keep is recorded in the project")
    for lyr in (layer, custom):
        got = requested_z(lyr, prj)
        check(abs(got - 100.0) < 1e-9, f"{lyr.name()}: the old number is back ({got})")
    back = z_of(C("EPSG:4979"), C("EPSG:9707"), 31.2357, 30.0444, prj.transformContext())
    check(abs(back - 100.0) < 1e-9, f"and in the other direction ({back})")

    prj.write(path)
    prj.clear()
    check(not heights.keeps_previous(prj), "a new project keeps nothing")
    prj.read(path)
    settle()
    check(heights.keeps_previous(prj), "kept after opening again")
    for lyr in prj.mapLayers().values():
        if lyr.name() in ("bench marks", "custom compound"):
            # memory layers come back empty: ask the context of the opened project with the layer's own system
            x, y = (31.2357, 30.0444) if lyr.name() == "bench marks" else (329899.643, 3325016.736)
            got = z_of(lyr.crs3D(), C("EPSG:4979"), x, y, prj.transformContext())
            check(abs(got - 100.0) < 1e-9, f"reopened, {lyr.name()}: {got}")
    check(not prj.isDirty() and len(shown) == 1, "opening it neither dirties it nor tells again")

    on_layer = point_layer(C("EPSG:32636"), 329899.643, 3325016.736, "vertical on the layer", "EPSG:5773")
    prj.addMapLayer(on_layer)
    settle()
    check(heights.kind_of(on_layer)[0] == heights.EGM96 and abs(requested_z(on_layer, prj) - 100.0) < 1e-9,
          f"a vertical system set on the layer is seen and kept ({requested_z(on_layer, prj)})")
    prj.setCrs(C("EPSG:4937"))
    settle()
    got = z_of(C("EPSG:9707"), C("EPSG:4937"), 31.2357, 30.0444, prj.transformContext())
    check(abs(got - 100.0) < 0.01, f"a 3D map system chosen afterwards keeps the old numbers too ({got})")
    prj.setCrs(C("EPSG:4326"))

    removed = heights.keep_previous(prj, False)
    check(removed > 0 and abs(z_of(C("EPSG:9707"), C("EPSG:4979"), 31.2357, 30.0444,
                                   prj.transformContext()) - 115.4) < 0.1, f"the choice can be taken back ({removed})")

    # a choice the user made for a pair is never overwritten
    prj.clear()
    ours = prj.transformContext()
    mine = "+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad +step +proj=vgridshift " \
           "+grids=us_nga_egm96_15.tif +multiplier=1 +step +proj=unitconvert +xy_in=rad +xy_out=deg"
    ours.addCoordinateOperation(C("EPSG:9707"), C("EPSG:4979"), mine)
    prj.setTransformContext(ours)
    prj.addMapLayer(point_layer(C("EPSG:9707"), 31.2357, 30.0444))
    heights.keep_previous(prj, True)
    check(prj.transformContext().calculateCoordinateOperation(C("EPSG:9707"), C("EPSG:4979")) == mine,
          "a stored choice stays")

    undo()
    prj.clear()
    settle()
    check(True, "undo")
finally:
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(TMP, ignore_errors=True)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"))
sys.exit(1 if failures else 0)
