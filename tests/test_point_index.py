r"""Point clouds that could not be drawn (review 12-24, G3-01): the engine's indexer fails when the program folder
has a space in its path, so Biruni builds the .copc.laz index itself; PDAL's own writers with names they cannot take.

Run:  engine\bin\python-qgis.bat tests\test_point_index.py
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsMapRendererParallelJob, QgsMapSettings, QgsPointCloudLayer,  # noqa: E402
                       QgsProject)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

from biruni import safe_write  # noqa: E402
from biruni.algorithms import point_cloud as pc  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_pidx_test_")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "local")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def spin(until=lambda: False, seconds=60):
    t = time.time()
    while time.time() - t < seconds and not until():
        app.processEvents()
        time.sleep(0.02)


def drawn(layer):
    """Pixels of the layer's points in a rendered map (its colours come after its statistics)."""
    spin(lambda: layer.renderer() is not None and layer.renderer().type() != "extent", 20)
    s = QgsMapSettings()
    s.setLayers([layer])
    s.setDestinationCrs(layer.crs())
    s.setExtent(layer.extent())
    s.setOutputSize(QSize(300, 300))
    s.setBackgroundColor(QColor(255, 255, 255))
    job = QgsMapRendererParallelJob(s)
    job.start()
    job.waitForFinished()
    img = job.renderedImage()
    if os.environ.get("BIRUNI_PICTURES"):
        img.save(os.path.join(os.environ["BIRUNI_PICTURES"], layer.name() + ".png"))
    white = QColor(255, 255, 255).rgb()
    return sum(img.pixel(x, y) != white for x in range(0, 300, 2) for y in range(0, 300, 2))


# a LAS of 40,000 points on a slope
csv = os.path.join(TMP, "p.csv")
with open(csv, "w") as f:
    f.write("X,Y,Z\n" + "".join(f"{500000 + i % 200},{2700000 + i // 200},{(i % 200) / 10}\n" for i in range(40000)))
LAS = os.path.join(TMP, "p.las")
pc.run_pipeline([{"type": "readers.text", "filename": csv},
                 {"type": "writers.las", "filename": LAS, "a_srs": "EPSG:32637"}])
check(os.path.getsize(LAS) > 100000, "a LAS of 40,000 points was made")

# ---- PDAL writers and names they cannot take ----------------------------------------------------------------------
for label, folder, name in (("Arabic copc", "مشروع المياه", "نقاط.copc.laz"), ("# laz", "h#x", "out #1.laz"),
                            ("# raster", "h#x", "dsm#.tif"), ("long copc", os.path.join("x" * 120, "y" * 120), "o.copc.laz")):
    d = os.path.join(TMP, folder)
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, name)
    writer = ({"type": "writers.copc"} if name.endswith(".copc.laz") else {"type": "writers.gdal", "resolution": 5}
              if name.endswith(".tif") else {"type": "writers.las", "compression": "laszip"})
    try:
        pc.run_pipeline([LAS, dict(writer, filename=out)])
        check(os.path.isfile(out) and os.path.getsize(out) > 200, f"PDAL, {label}: the file is where it was asked for")
    except Exception as e:  # noqa: BLE001
        check(False, f"PDAL, {label}: {str(e)[-200:]}")
d = os.path.join(TMP, "x" * 120, "y" * 120)
shutil.copy(LAS, os.path.join(d, "in.las"))
try:
    check(pc.summary(os.path.join(d, "in.las"))["count"] == 40000, "PDAL reads a file on a very long path")
except Exception as e:  # noqa: BLE001
    check(False, f"PDAL, long input: {str(e)[-200:]}")

try:
    from biruni import point_index
except ImportError as e:
    check(False, f"no point_index: {e}")
    sys.exit(1)


class Bar(QgsMessageBar):
    """The message bar, noting what is pushed as text."""

    def __init__(self):
        super().__init__()
        self.said = []

    def pushMessage(self, title, text, *a):  # noqa: N802
        self.said.append(text)
        super().pushMessage(title, text, *a)


class Iface:
    def __init__(self):
        self.bar = Bar()
        self.handlers = []

    def messageBar(self):  # noqa: N802
        return self.bar

    def registerCustomDropHandler(self, h):  # noqa: N802
        self.handlers.append(h)

    def unregisterCustomDropHandler(self, h):  # noqa: N802
        self.handlers.remove(h)


class Plugin:
    iface = Iface()


project = QgsProject.instance()
undo = point_index.install(Plugin())
handler = Plugin.iface.handlers[0]
broken = point_index.engine_breaks_indexing
point_index.engine_breaks_indexing = lambda: True     # the program folder of a normal install has a space


def layers_of(name):
    return [x for x in project.mapLayers().values() if x.name() == name]


def put(folder, name, ext=".las"):
    d = os.path.join(TMP, folder)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name + ext)
    shutil.copy(LAS, p)
    return p


# ---- dropped on the window ---------------------------------------------------------------------------------------
f = put("مشروع جديد/a b", "نقاط الأرض")
check(handler.handleFileDrop(f) is True, "a dropped LAS is taken before the engine tries it")
spin(lambda: layers_of("نقاط الأرض") and not point_index.busy())
got = layers_of("نقاط الأرض")
check(len(got) == 1 and got[0].dataProvider().hasValidIndex() and got[0].providerType() == "pdal",
      "…added as a layer of the file itself, indexed (Arabic path with spaces)")
check(os.path.isfile(f[:-4] + ".copc.laz") and sorted(os.listdir(os.path.dirname(f)))
      == ["نقاط الأرض.copc.laz", "نقاط الأرض.las"], "…the index beside it, nothing else left")
check(got and drawn(got[0]) > 2000, "…and its points are drawn")
check(handler.handleFileDrop(f) is False, "a file that has its index is left to the engine")

# ---- added by the engine (project opened, Data Source Manager) -------------------------------------------------
f = put("my data", "a b", ".laz")
pc.run_pipeline([LAS, {"type": "writers.las", "filename": f, "compression": "laszip", "a_srs": "EPSG:32637"}])
options = QgsPointCloudLayer.LayerOptions()
options.skipIndexGeneration = True          # an engine whose indexer did not start: the layer has no index
lyr = QgsPointCloudLayer(f, "engine layer", "pdal", options)
project.addMapLayer(lyr)
spin(lambda: lyr.dataProvider().hasValidIndex() and not point_index.busy())
check(lyr.dataProvider().hasValidIndex() and drawn(lyr) > 2000, "a LAZ layer the engine added is indexed and drawn")

# ---- a folder that cannot be written ---------------------------------------------------------------------------------
f = put("read only", "ro")
writable = point_index._writable
point_index._writable = lambda folder: not folder.endswith("read only") and writable(folder)
point_index.add(Plugin.iface, f, "ro")
spin(lambda: layers_of("ro") and not point_index.busy())
ro = layers_of("ro")
check(bool(ro) and ro[0].dataProvider().hasValidIndex() and ro[0].providerType() == "copc"
      and safe_write.is_inside(ro[0].source(), os.environ["LOCALAPPDATA"])
      and os.listdir(os.path.dirname(f)) == ["ro.las"], "read-only folder: the index is kept in the cache folder")
point_index._writable = writable

# ---- damaged file and Cancel ------------------------------------------------------------------------------------------
bad = os.path.join(TMP, "bad.las")
with open(bad, "wb") as fh:
    fh.write(b"not a point cloud")
del Plugin.iface.bar.said[:]
point_index.add(Plugin.iface, bad, "bad")
spin(lambda: not point_index.busy())
spin(seconds=0.3)
check(not layers_of("bad") and not os.path.exists(bad[:-4] + ".copc.laz")
      and any("bad.las" in t and "not changed" in t for t in Plugin.iface.bar.said),
      f"a damaged file: said so, nothing added or left ({Plugin.iface.bar.said[-1:]})")


class Stop:
    def isCanceled(self):  # noqa: N802
        return True


f = put("cancel", "c")
try:
    point_index.build(f, Stop())
    check(False, "Cancel not noticed")
except point_index.Cancelled:
    check(os.listdir(os.path.dirname(f)) == ["c.las"], "Cancel: no index and nothing left")

# ---- an engine without the fault indexes by itself ---------------------------------------------------------------------
point_index.engine_breaks_indexing = broken
if not broken():
    f = put("clean", "own")
    check(handler.handleFileDrop(f) is False, "no space in the program folder: the engine does it")

project.removeAllMapLayers()
undo()
check(not Plugin.iface.handlers, "unload removes the drop handler")
# the program installs it with the other file handlers
from biruni.arcgis import ui as arcgis_ui  # noqa: E402


class Iface2(Iface):
    def registerCustomProjectOpenHandler(self, h):  # noqa: N802
        pass

    def unregisterCustomProjectOpenHandler(self, h):  # noqa: N802
        pass


class Plugin2:
    iface = Iface2()


handlers = arcgis_ui.install(Plugin2())
check(any(isinstance(h, point_index._Drop) for h in Plugin2.iface.handlers), "installed with the file handlers")
arcgis_ui.uninstall(Plugin2(), handlers)
check(not Plugin2.iface.handlers, "…and removed with them")

print()
print("FAILED: %d" % len(failures) if failures else "ALL PASSED")
app.exitQgis()
sys.exit(1 if failures else 0)
