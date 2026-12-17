r"""A layer edited in another coordinate system than the map: one warning at edit start, none for exact pairs.

Run:  engine\bin\python-qgis.bat tests\test_edit_crs_guard.py
"""
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer)
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtWidgets import QCheckBox, QPushButton  # noqa: E402

from biruni import edit_crs_guard as ecg  # noqa: E402

check, done = testing.checker()
ROOT = tempfile.mkdtemp()
CAIRO = (31.2, 30.05)
prj = QgsProject.instance()
ctx = prj.transformContext()


def crs(code):
    return QgsCoordinateReferenceSystem(f"EPSG:{code}")


class Iface(testing._Iface):
    """The kit's fake interface with a real message bar, so the items can be counted and their buttons clicked."""

    def __init__(self):
        super().__init__()
        self.bar = QgsMessageBar()

    def messageBar(self):
        return self.bar


iface = Iface()
guard = ecg.EditCrsGuard(iface, prj)
guard.install()


def reset(map_code):
    prj.removeAllMapLayers()
    testing.pump(0)
    guard.said.clear()
    guard.told.clear()
    guard.pairs.clear()
    iface.bar.clearWidgets()
    ecg.set_enabled(True)
    prj.setCrs(crs(map_code))
    here = QgsCoordinateTransform(crs(4326), crs(map_code), ctx).transform(QgsPointXY(*CAIRO))
    iface.canvas.setDestinationCrs(crs(map_code))
    iface.canvas.setCenter(here)


def layer(code, name="a", spatial=True):
    uri = f"Point?crs=EPSG:{code}&field=id:integer" if spatial else "None?field=id:integer"
    lyr = QgsVectorLayer(uri, name, "memory")
    prj.addMapLayer(lyr)
    return lyr


def edit(lyr, wait=600):
    lyr.startEditing()
    testing.pump(wait)


def trip(layer_code, map_code):
    return ecg.round_trip_m(crs(layer_code), crs(map_code), ctx, CAIRO)


# ---- the measurement and the message, pair by pair -------------------------------------------------------------
for lc, mc in ((22992, 3857), (20436, 3857), (4326, 22992)):
    r = trip(lc, mc)
    check(r is not None and 5e-5 <= r <= 1e-3, f"{lc} in {mc}: round trip {r} m in [5e-5, 1e-3]")
    reset(mc)
    edit(layer(lc))
    check(len(guard.said) == 1 and guard.said[0][0] == "snap", f"{lc} in {mc}: one snap message ({guard.said})")

for lc, mc in ((32636, 3857), (4326, 3857), (32636, 4326), (22992, 22993), (4229, 22992)):
    r = trip(lc, mc)
    check(r is not None and r < 1e-7, f"{lc} in {mc}: round trip {r} m under 1e-7")
    reset(mc)
    edit(layer(lc))
    check(not guard.said, f"{lc} in {mc}: no message ({guard.said})")

reset(3857)
edit(layer(22992, "table", spatial=False))
check(not guard.said, "a table without geometry: no message")
reset(22992)
edit(layer(22992))
check(not guard.said, "same system: no message")
reset(3857)
prj.setCrs(QgsCoordinateReferenceSystem())
edit(layer(22992))
check(not guard.said, "invalid map system: no message")
reset(3857)
lyr = layer(22992)
lyr.startEditing()
lyr.commitChanges()
testing.pump(600)
check(not guard.said, "startEditing then commitChanges in one call: no message")

# ---- once, only when switched on, one item for many -------------------------------------------------------------
reset(3857)
lyr = layer(22992)
edit(lyr)
lyr.rollBack()
edit(lyr)
check(len(guard.said) == 1, f"the same layer edited twice: one message in all ({len(guard.said)})")
check(len(iface.bar.items()) == 1, f"one item on the bar ({len(iface.bar.items())})")

reset(3857)
ecg.set_enabled(False)
edit(layer(22992))
check(not guard.said, "setting off: no message")

reset(3857)
six = [layer(22992, f"l{i}") for i in range(6)]
for lyr in six:
    lyr.startEditing()
testing.pump(600)
check(len(guard.said) == 1 and len(guard.said[0][1]) == 6, f"six layers in one turn: one item ({guard.said})")
check(len(iface.bar.items()) == 1, "six layers: one item on the bar")

reset(3857)
a, b = layer(22992, "a"), layer(20436, "b")
edit(a)
edit(b)
check(len(guard.said) == 2, "two layers in two turns: two messages, each once")
edit(layer(22992, "c"))
check(len(guard.said) == 2, "a third layer in a system already named: nothing more")

# a system whose datum grid is not there cannot be converted exactly
GRIDLESS = QgsCoordinateReferenceSystem.fromProj("+proj=tmerc +lat_0=0 +lon_0=33 +k=0.9996 +x_0=500000 +y_0=0 "
                                                 "+ellps=clrk80 +nadgrids=nosuchgrid.gsb +units=m +no_defs")
check(ecg.verdict(GRIDLESS, crs(3857), ctx, CAIRO) == ("convert", None), "a missing grid: verdict is convert")
reset(3857)
lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=id:integer", "grid", "memory")
lyr.setCrs(GRIDLESS)
prj.addMapLayer(lyr)
edit(lyr)
check(guard.said == [("convert", [lyr.id()])], f"a missing grid: one convert message ({guard.said})")
text = iface.bar.items()[0].text() if iface.bar.items() else ""
check("cannot be converted exactly" in text and "custom system" in text, f"the convert text: {text}")

real = ecg.round_trip_m


def ballpark(_a, _b, _c, _d, info=None):
    info["ballpark"] = True
    return 0.0


ecg.round_trip_m = ballpark
check(ecg.verdict(crs(22992), crs(3857), ctx, CAIRO) == ("convert", None), "a ballpark transformation: convert")
ecg.round_trip_m = real

reset(3857)
many = [QgsVectorLayer("Point?crs=EPSG:4326&field=id:integer", f"g{i}", "memory") for i in range(3)]
for m in many:
    m.setCrs(GRIDLESS)
    prj.addMapLayer(m)
    m.startEditing()
testing.pump(600)
check(len(guard.said) == 1 and guard.said[0][0] == "convert" and len(guard.said[0][1]) == 3,
      "three unconvertible layers: one convert item")

# ---- the buttons ------------------------------------------------------------------------------------------------
shp = os.path.join(ROOT, "parcels.shp")
src = QgsVectorLayer("Polygon?crs=EPSG:22992&field=code:integer", "s", "memory")
feats = []
for i in range(5):
    f = QgsFeature(src.fields())
    f.setAttributes([i])
    f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({600000 + i * 10} 800000,{600005 + i * 10} 800000,"
                                      f"{600005 + i * 10} 800005,{600000 + i * 10} 800000))"))
    feats.append(f)
src.dataProvider().addFeatures(feats)
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "ESRI Shapefile"
QgsVectorFileWriter.writeAsVectorFormatV3(src, shp, ctx, o)


def snapshot(path):
    lyr = QgsVectorLayer(path, "x", "ogr")
    wkb = [bytes(f.geometry().asWkb()) for f in lyr.getFeatures()]
    return wkb, [os.stat(path[:-4] + e).st_mtime_ns for e in (".shp", ".dbf")]


def click(label):
    for item in iface.bar.items():
        for b in item.findChildren(QPushButton):
            if b.text() == label:
                b.click()
                testing.pump(0)
                return True
    return False


reset(3857)
before = snapshot(shp)
disk = QgsVectorLayer(shp, "parcels", "ogr")
prj.addMapLayer(disk)
edit(disk)
check(len(guard.said) == 1, "a shapefile in 3857: one message")
check(click("Match"), "the bar item has a Match button")
check(prj.crs() == disk.crs(), "Match: map system equals the layer's")
check(ecg.round_trip_m(disk.crs(), prj.crs(), ctx, CAIRO) == 0.0, "Match: round trip is exactly 0.0")
disk.rollBack()
check(snapshot(shp) == before, "Match: feature WKB and file times unchanged")
check(click("Undo"), "the next item has an Undo button")
check(prj.crs() == crs(3857), "Undo: the previous system is back")

reset(3857)
edit(layer(22992))
check(click("Do not warn again"), "the bar item has a silence button")
check(not ecg.enabled(), "Do not warn again: the setting is off")
ecg.set_enabled(True)

# a second layer in another system, edited after a Match, warns once
reset(3857)
a, b = layer(22992, "a"), layer(4326, "b")
edit(a)
guard.match(a)
edit(b)
check(len(guard.said) == 3 and guard.said[-1][0] == "snap" and guard.said[-1][1] == [b.id()],
      f"Match then a layer of another system: it warns once ({guard.said})")

# ---- cost and safety --------------------------------------------------------------------------------------------
reset(3857)
lyr = layer(22992)
relay = guard.relays[lyr.id()]
t0 = time.perf_counter()
relay.started()
cost = (time.perf_counter() - t0) * 1000
check(cost < 1.0, f"the signal handler costs {cost:.3f} ms (< 1 ms)")
guard._timer.stop()
guard._queue.clear()

reset(3857)
first = layer(22992, "first")
guard._queue.append(first.id())
first.startEditing()
guard._timer.stop()
t0 = time.perf_counter()
guard._look()
t_first = (time.perf_counter() - t0) * 1000
many = [layer(code, f"m{i}") for i, code in enumerate((20436, 22992, 20437, 22993, 20436, 22992))]
for lyr in many:
    lyr.startEditing()
guard._timer.stop()
guard._queue[:] = [lyr.id() for lyr in many]
t0 = time.perf_counter()
guard._look()
per = (time.perf_counter() - t0) * 1000 / len(many)
check(per < 50, f"looking costs {per:.1f} ms per layer after the first ({t_first:.1f} ms for the first)")

reset(3857)
real = ecg.round_trip_m


def boom(*_a, **_k):
    raise RuntimeError("probe")


ecg.round_trip_m = boom
try:
    edit(layer(22992))
    ok = True
except Exception:  # noqa: BLE001
    ok = False
finally:
    ecg.round_trip_m = real
check(ok and not guard.said, "round_trip_m raising: no exception leaves the slot, no message")

check(ecg.round_trip_m(crs(22992), crs(3857), ctx, None) is not None, "no sample point: the area centre is used")
check(ecg.round_trip_m(crs(22992), crs(3857), ctx, (-150.0, -80.0)) is not None, "outside the area: centre used")
try:
    testing.assert_no_closures(os.path.join(HERE, "..", "app", "plugins", "biruni", "edit_crs_guard.py"))
    check(True, "no closure is connected to a signal")
except AssertionError as e:
    check(False, str(e))

# ---- the switch in the CRS doctor window --------------------------------------------------------------------------
from biruni.trends_ui import CrsDoctorDialog  # noqa: E402

ecg.set_enabled(True)
plugin = testing.FakePlugin()
dlg = CrsDoctorDialog(plugin)
box = [c for c in dlg.findChildren(QCheckBox) if "another coordinate system" in c.text()]
check(len(box) == 1 and box[0].isChecked(), "the window has the switch, on")
box[0].setChecked(False)
check(not ecg.enabled(), "the switch writes the setting")
box[0].setChecked(True)
check(ecg.enabled(), "the switch writes it back")

# right to left: the full stop must not jump to the front, and the window must lay out from the right
testing.boot("ar")
reset(3857)
edit(layer(22992))
text = iface.bar.items()[0].text() if iface.bar.items() else ""
check(text.endswith("\u200f"), "Arabic: the bar text ends with the right-to-left mark")
dlg = CrsDoctorDialog(testing.FakePlugin())
try:
    testing.assert_rtl(dlg)
    check(True, "Arabic: the CRS window runs from the right")
except AssertionError as e:
    check(False, f"Arabic: the CRS window runs from the right ({e})")

guard.uninstall()
reset(3857)
edit(layer(22992))
check(not guard.said, "uninstalled: no message")
shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(done())
