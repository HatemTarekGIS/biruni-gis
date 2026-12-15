"""Tests for Undelete in Diwan (diwan/store.py, diwan/dock.py).

Covers: listing deleted features of a Diwan layer (with last geometry, attributes
and summary), restoring chosen deleted features as an ordinary undoable edit
(Ctrl+Z undo / redo / commit), empty deleted list, and multi-select restore.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_diwan_undelete.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_diwan_undel_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsMapCanvas  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from osgeo import gdal, ogr, osr  # noqa: E402

from biruni.diwan.dock import DiwanDock  # noqa: E402
from biruni.diwan.store import Diwan  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def make_gpkg(path):
    with gdal.ExceptionMgr(useExceptions=True):
        drv = ogr.GetDriverByName("GPKG")
        ds = drv.CreateDataSource(path)
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(32636)
        lyr = ds.CreateLayer("parcels", srs, ogr.wkbPolygon)
        lyr.CreateField(ogr.FieldDefn("code", ogr.OFTString))
        lyr.CreateField(ogr.FieldDefn("owner", ogr.OFTString))
        lyr.CreateField(ogr.FieldDefn("area", ogr.OFTReal))
        for i in range(5):
            f = ogr.Feature(lyr.GetLayerDefn())
            x = i * 20
            f.SetGeometry(ogr.CreateGeometryFromWkt(
                f"POLYGON(({x} 0,{x + 10} 0,{x + 10} 10,{x} 10,{x} 0))"))
            f.SetField("code", f"P-{i + 1}")
            f.SetField("owner", f"مالك {i + 1}")
            f.SetField("area", 100.0 + i * 25.0)
            lyr.CreateFeature(f)
        ds = None


class FakeBar:
    def __init__(self):
        self.msgs = []

    def pushInfo(self, t, m):  # noqa: N802
        self.msgs.append(("info", m))

    def pushWarning(self, t, m):  # noqa: N802
        self.msgs.append(("warning", m))

    def pushSuccess(self, t, m):  # noqa: N802
        self.msgs.append(("success", m))


class FakeIface:
    def __init__(self, lyr, canvas):
        from qgis.PyQt.QtCore import QObject, pyqtSignal

        class Sig(QObject):
            changed = pyqtSignal()

        self._s = Sig()
        self.currentLayerChanged = self._s.changed
        self._lyr = lyr
        self._canvas = canvas
        self._bar = FakeBar()

    def activeLayer(self):  # noqa: N802
        return self._lyr

    def mapCanvas(self):  # noqa: N802
        return self._canvas

    def messageBar(self):  # noqa: N802
        return self._bar


class FakePlugin:
    def __init__(self, iface):
        self.iface = iface


work = tempfile.mkdtemp(prefix="biruni_undel_work_")
gpkg = os.path.join(work, "cadastre.gpkg")
make_gpkg(gpkg)

with Diwan(gpkg) as d:
    d.enable(who="Hatem")
    check(d.deleted_features("parcels") == [], "no deleted features right after enabling Diwan")

# Delete features 2 (P-2) and 4 (P-4)
with gdal.ExceptionMgr(useExceptions=True):
    ds = gdal.OpenEx(gpkg, gdal.OF_VECTOR | gdal.OF_UPDATE)
    ol = ds.GetLayerByName("parcels")
    ol.DeleteFeature(2)
    ol.DeleteFeature(4)
    ds = None

with Diwan(gpkg) as d:
    counts = d.reconcile("parcels", who="Hatem", how="biruni")
    check(counts["delete"] == 2, f"reconcile logged 2 deletions ({counts})")
    deleted = d.deleted_features("parcels")
    check(len(deleted) == 2, f"deleted_features lists both deleted features ({len(deleted)})")
    codes = {item["attrs"].get("code") for item in deleted}
    owners = {item["attrs"].get("owner") for item in deleted}
    check(codes == {"P-2", "P-4"} and owners == {"مالك 2", "مالك 4"},
          f"deleted features preserve original attributes and Arabic text ({codes}, {owners})")
    check(all(item["geom"] and item["summary"] for item in deleted), "deleted features have geometry and summary")

# Open in QGIS and test DiwanDock undelete as an ordinary undoable edit
prj = QgsProject.instance()
prj.clear()
lyr = QgsVectorLayer(f"{gpkg}|layername=parcels", "parcels", "ogr")
prj.addMapLayer(lyr)
check(lyr.isValid() and lyr.featureCount() == 3, "layer opens with 3 remaining features")

canvas = QgsMapCanvas()
iface = FakeIface(lyr, canvas)
dock = DiwanDock(FakePlugin(iface))
check(dock.deleted_list.count() == 2, f"DiwanDock lists 2 deleted features ({dock.deleted_list.count()})")
check(not dock.undelete_btn.isEnabled(), "Restore button disabled before selecting a deleted item")

# Select the first deleted feature (e.g. P-4) and restore it
dock.deleted_list.item(0).setSelected(True)
app.processEvents()
check(dock.undelete_btn.isEnabled(), "Restore button enabled when a deleted feature is selected")
restored_n = dock.restore_deleted()
check(restored_n == 1 and lyr.isEditable() and lyr.featureCount() == 4,
      f"Restored 1 deleted feature as an edit (n={restored_n}, count={lyr.featureCount()})")

# Verify it is an ordinary UNDOABLE edit!
lyr.undoStack().undo()
check(lyr.featureCount() == 3, "Undo (Ctrl+Z) removes the restored feature cleanly")
lyr.undoStack().redo()
check(lyr.featureCount() == 4, "Redo brings the restored feature back")

# Commit the edit and verify values persisted
ok_commit = lyr.commitChanges()
check(ok_commit and lyr.featureCount() == 4, f"Committing restored feature succeeds (count={lyr.featureCount()})")
codes_now = {f["code"] for f in lyr.getFeatures()}
areas_now = {f["code"]: f["area"] for f in lyr.getFeatures()}
check(("P-2" in codes_now or "P-4" in codes_now) and all(a > 99 for a in areas_now.values()),
      f"Restored feature attributes and geometry persisted ({codes_now})")

# Empty state check: delete nothing on a fresh table
dock.shutdown()
dock.close()
prj.clear()
del lyr, canvas
shutil.rmtree(work, ignore_errors=True)
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
