r"""Place Image: the saved GeoTIFF is where the user was told it is - never inside the work folders that go when the
placement ends, never over the image being placed, and "Saved" only for a file that exists.

Run:  engine\bin\python-qgis.bat tests\test_place_image_save.py
"""
import os
import shutil
import sys
import tempfile

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRectangle
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPdfWriter
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox, QWidget

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()

from biruni import quick_align as qa  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_place_test_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Bar:
    def __init__(self):
        self.msgs = []

    def pushSuccess(self, title, text):  # noqa: N802
        self.msgs.append(text)


class Iface:
    def __init__(self):
        self.w, self.bar, self.canvas = QWidget(), Bar(), QgsMapCanvas()
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32637"))
        self.canvas.setExtent(QgsRectangle(500000, 2700000, 500200, 2700100))

    def mainWindow(self):  # noqa: N802
        return self.w

    def messageBar(self):  # noqa: N802
        return self.bar

    def mapCanvas(self):  # noqa: N802
        return self.canvas


warned = []
QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]))
offered = []


def accept_offered(parent, title, path, *a, **k):
    offered.append(path)
    return path, ""


def choose(path):
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (path, ""))


pdf = os.path.join(TMP, "plan.pdf")
w = QPdfWriter(pdf)
p = QPainter(w)
p.drawText(200, 400, "plan")
p.end()
png = os.path.join(TMP, "scan.png")
img = QImage(120, 80, QImage.Format.Format_RGB32)
img.fill(QColor("white"))
img.save(png)


def place(path):
    iface = Iface()
    aligner = qa.QuickAligner(iface, path)
    return iface, aligner, qa.AlignPanel(aligner, iface.mainWindow())


# ---- the offered name is kept (a project that was never saved) ------------------------------------------------------
QFileDialog.getSaveFileName = staticmethod(accept_offered)
iface, al, panel = place(pdf)
work = [al.tmp, al._page_dir]
panel._save()
said = iface.bar.msgs[-1] if iface.bar.msgs else ""
out = os.path.join(TMP, "plan_placed.tif")
check(os.path.normcase(os.path.dirname(offered[-1])) == os.path.normcase(TMP),
      f"the name is offered beside the image, not in a work folder ({offered[-1]})")
check(os.path.isfile(out) and os.path.getsize(out) > 0, "the saved GeoTIFF exists after the placement ended")
check(out.lower() in said.lower().replace("/", "\\"), f"'Saved' names that file ({said})")
check(os.path.isfile(os.path.join(TMP, "plan_placed.tfw")), "with its world file")
check(not any(os.path.exists(d) for d in work), "the work folders are gone")
check(any(os.path.normcase(x.source()) == os.path.normcase(out) for x in QgsProject.instance().mapLayers().values()),
      "it is on the map")

# ---- the map reads that file now: it is not written over -------------------------------------------------------------
before = open(out, "rb").read()
iface, al, panel = place(pdf)
warned.clear()
choose(out)
panel._save()
check(warned and not iface.bar.msgs and open(out, "rb").read() == before,
      f"a layer of the map is not overwritten ({warned[-1:]})")
check(not al.__dict__.get("_closed"), "... and the placement stays, to save under another name")
QgsProject.instance().removeAllMapLayers()

# ---- a folder that goes with the placement is refused ----------------------------------------------------------------
for label, folder in (("page", al._page_dir), ("preview", al.tmp)):
    warned.clear()
    target = os.path.join(folder, "mine.tif")
    choose(target)
    panel._save()
    check(warned and not iface.bar.msgs and not os.path.exists(target) and not al.__dict__.get("_closed"),
          f"saving into the {label} work folder is refused and said ({warned[-1:]})")
al.close()

# ---- the image being placed is not the output ------------------------------------------------------------------------
tif = os.path.join(TMP, "survey.tif")
img.save(os.path.join(TMP, "survey.png"))
from osgeo import gdal  # noqa: E402

gdal.Translate(tif, os.path.join(TMP, "survey.png"))
original = open(tif, "rb").read()
iface, al, panel = place(tif)
warned.clear()
choose(tif)
panel._save()
check(warned and not iface.bar.msgs and open(tif, "rb").read() == original, "the image itself is never written over")

# ---- a write that produces nothing says so and keeps the old file ----------------------------------------------------
target = os.path.join(TMP, "kept.tif")
with open(target, "wb") as f:
    f.write(b"old result")
real = qa.export_geotiff
for label, fake in (("nothing", lambda *a, **k: None), ("an empty file", lambda s, pl, c, o, *a, **k: open(o, "wb").close())):
    qa.export_geotiff = fake
    warned.clear()
    choose(target)
    panel._save()
    check(warned and not iface.bar.msgs and open(target, "rb").read() == b"old result",
          f"a write that leaves {label}: no 'Saved', the old file stays")
qa.export_geotiff = real
al.close()

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
