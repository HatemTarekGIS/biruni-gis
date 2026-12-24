r"""Pictures of the tool window, and what a picture cannot show by itself: right to left, a live theme switch, nothing
wider than its window. The check strip is fed sample findings here: the rules have their own tests.

Run:  set BIRUNI_SHOTS=<folder>, then engine\bin\python-qgis.bat tests\test_tool_window_shots.py [en|ar] [light|dark]
"""
import os
import sys

import tool_window_testlib as lib

lang = sys.argv[1] if len(sys.argv) > 1 else "ar"
mode = sys.argv[2] if len(sys.argv) > 2 else "light"
plugin, check, done = lib.boot(lang, mode)

from biruni import tool_window  # noqa: E402
from biruni.i18n import tr  # noqa: E402
from biruni.tool_window import findings as fd, rules  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget, QWidget  # noqa: E402

SHOTS = os.environ.get("BIRUNI_SHOTS") or lib.folder("shots_")
AR = lang == "ar"
SAMPLES = {
    "green": [fd.Finding("all", fd.OK, "412 عنصراً، النظام بالمتر، كل الأشكال صالحة." if AR else
                         "412 features, the system is in metres, every shape is valid."),
              fd.Finding("output", fd.INFO, "الناتج المتوقع: 412 مضلعاً." if AR else "Expected result: 412 polygons.")],
    "degrees": [fd.Finding("degrees", fd.STOP,
                           "هذه المسافة درجات لا أمتار: 10 درجات تساوي نحو 1113 كم." if AR else
                           "This distance is in degrees, not metres: 10 degrees are about 1113 km.", "DISTANCE",
                           (fd.Fix("metres", "احسب 10 أمتار (تحويل مؤقت إلى المنطقة 36)" if AR else
                                   "Compute 10 metres (temporary conversion to zone 36)", fd.SIDE_RUN),)),
                fd.Finding("apart", fd.WARN, "لا تتلامس «قطع» و«شوارع»: سيكون الناتج فارغاً." if AR else
                           "'parcels' and 'roads' do not touch: the result will be empty."),
                fd.Finding("output", fd.INFO, "الناتج المتوقع: 412 مضلعاً." if AR else "Expected result: 412 polygons.")],
}
sample = []
rules.check = lambda facts, deep=None: list(sample)

parcels = lib.make_file("polygon", 412, name="قطع" if AR else "parcels")
roads = lib.make_file("line", 60, name="شوارع" if AR else "roads")
lib.set_active(parcels)


def open_tool(alg_id, parameters=None, size=(900, 640)):
    w = tool_window.open(alg_id, parameters or {})
    w.window().resize(*size)
    testing.pump(50)
    d = tool_window.dressing(w)
    if d is not None:
        d.check_now()
    testing.pump(100)
    return w, d


def shot(widget, name):
    testing.grab(widget, os.path.join(SHOTS, f"{name}_{lang}_{mode}.png"))


def fits(w, d, what):
    """Nothing of the window hangs outside it, and Run and the strip are in sight."""
    top = w.window()
    inside = True
    for part in (w.runButton(), d.view, d.header):
        if part.isVisible():
            corner = part.mapTo(top, part.rect().bottomRight())
            start = part.mapTo(top, part.rect().topLeft())
            inside = inside and start.x() >= -1 and corner.x() <= top.width() + 1 and corner.y() <= top.height() + 1
    check(inside, f"{what}: the header, the strip and Run are inside the window {top.width()}x{top.height()}")


# 1 ready, all green
sample[:] = SAMPLES["green"]
w, d = open_tool("native:buffer", {"INPUT": parcels.id(), "DISTANCE": 10})
check(d is not None and d.view.isVisible(), "buffer opens dressed, with the strip")
check(w.runButton().isEnabled(), "Run is enabled with nothing against it")
check(w.runButton().text() == tr("Run now"), "Run carries our word")
if AR:
    try:
        testing.assert_rtl(d.header)
        testing.assert_rtl(d.view)
        check(True, "header and strip run from the right")
    except AssertionError as e:
        check(False, str(e))
fits(w, d, "ready")
shot(w.window(), "1_ready")
d._unfold_help()
testing.pump(50)
shot(w.window(), "1b_help")
w.close()

# 2 a stop with its fix, and a warning
sample[:] = SAMPLES["degrees"]
w, d = open_tool("native:buffer", {"INPUT": parcels.id(), "DISTANCE": 10})
check(not w.runButton().isEnabled(), "a stop disables Run")
check(d.view.anyway.isVisible(), "a soft stop offers to run anyway")
check(d.view.notes and d.view.notes[0].buttons, "the fix has its button")
fits(w, d, "stopped")
shot(w.window(), "2_stop")
w.window().resize(620, 520)
testing.pump(100)
fits(w, d, "stopped, small")
shot(w.window(), "2b_stop_small")

# a live theme switch
other = "dark" if mode == "light" else "light"
plugin.set_theme(other)
testing.pump(100)
shot(w.window(), "2c_switched")
check(("#14171B" in w.styleSheet()) == (other == "dark"), "the window follows a live theme switch")
plugin.set_theme(mode)
testing.pump(50)
w.close()

# 3 running
sample[:] = SAMPLES["green"]
w, d = open_tool("native:randompointsinextent", {"EXTENT": "0,1000000,0,1000000 [EPSG:32636]",
                                                 "POINTS_NUMBER": 3000000, "MIN_DISTANCE": 0})
w.runAlgorithm()
testing.pump(150)
if w.isRunning():
    shot(w.window(), "3_running")
    check(w.tabWidget().currentWidget() is d._running, "the running page is in front")
    w.cancelButton().click()
    lib.wait(lambda: not w.isRunning(), 60)
else:
    check(False, "the long tool ended before its picture")
check(not w.isRunning() and d._running is None, "after a cancel the running page is gone")
w.close()
QgsProject.instance().removeMapLayers([i for i in QgsProject.instance().mapLayers()
                                       if i not in (parcels.id(), roads.id())])

# 6 docked at 380 px
plugin.mw.resize(1326, 690)
plugin.mw.show()
tool_window.set_docked(True)
sample[:] = SAMPLES["degrees"]
w, d = open_tool("native:buffer", {"INPUT": parcels.id(), "DISTANCE": 10}, size=(1326, 690))
dock = w.parentWidget()
if check(isinstance(dock, QDockWidget), "the choice to dock is kept"):
    plugin.mw.resizeDocks([dock], [380], Qt.Orientation.Horizontal)
    testing.pump(200)
    check(dock.width() <= 392, f"the docked pane stays narrow ({dock.width()} px, needs {w.minimumSizeHint().width()})")
    shot(plugin.mw, "6_docked")
w.close()
tool_window.set_docked(False)
plugin.mw.hide()

# 7 a long form on the small screen
sample[:] = SAMPLES["green"]
w, d = open_tool("native:joinattributesbylocation", {"INPUT": parcels.id(), "JOIN": roads.id()}, size=(900, 648))
fits(w, d, "long form")
shot(w.window(), "7_long")
w.close()

# 8 a GDAL tool with its command preview
dem = os.path.join(lib.folder(), "dem.tif")
from osgeo import gdal, osr  # noqa: E402

ds = gdal.GetDriverByName("GTiff").Create(dem, 200, 200, 1, gdal.GDT_Float32)
ds.SetGeoTransform((300000, 10, 0, 3300000, 0, -10))
srs = osr.SpatialReference()
srs.ImportFromEPSG(32636)
ds.SetProjection(srs.ExportToWkt())
ds.GetRasterBand(1).Fill(5)
ds = None
raster = QgsRasterLayer(dem, "dem")
QgsProject.instance().addMapLayer(raster)
sample[:] = SAMPLES["green"][:1]
w, d = open_tool("gdal:slope", {"INPUT": raster.id()}, size=(900, 648))
check(d is not None, "a GDAL tool is dressed")
fits(w, d, "gdal")
shot(w.window(), "8_gdal")
w.close()

# 9 the engine's plain window and the batch window, to compare
w = tool_window.engine_window("native:buffer", {"INPUT": parcels.id()})
w.window().resize(900, 640)
testing.pump(100)
check(tool_window.dressing(w) is None, "the engine's window is plain")
shot(w.window(), "9_engine")
w.close()
from processing.gui.BatchAlgorithmDialog import BatchAlgorithmDialog  # noqa: E402

batch = BatchAlgorithmDialog(QgsApplication.processingRegistry().createAlgorithmById("native:buffer"), plugin.mw)
batch.resize(900, 500)
batch.show()
testing.pump(100)
shot(batch, "9b_batch")

print("shots in", SHOTS)
lib.finish(done())
