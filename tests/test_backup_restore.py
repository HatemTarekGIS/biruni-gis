"""Restoring one layer's table backup brings back that layer only, and backups expire (review 12-24, D-02, D-14,
L12-11).

Run:  engine\\bin\\python-qgis.bat tests\\test_backup_restore.py
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from osgeo import ogr  # noqa: E402
from qgis.core import (QgsApplication, QgsConditionalStyle, QgsFeature, QgsFeatureRequest, QgsGeometry,  # noqa: E402
                       QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtGui import QColor  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni import table_tools as tt  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_br_")
prj = QgsProject.instance()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def mem(n, kind="Point"):
    lyr = QgsVectorLayer(f"{kind}?crs=EPSG:32637&field=a:string(20)&field=b:integer", "m", "memory")
    feats = []
    for i in range(n):
        f = QgsFeature(lyr.fields())
        f.setAttributes([f"r{i}", i])
        x, y = i % 200 * 10, i // 200 * 10
        wkt = f"POINT({x} {y})" if kind == "Point" else f"POLYGON(({x} {y},{x + 5} {y},{x + 5} {y + 5},{x} {y}))"
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


def write(src, path, name, driver="GPKG"):
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName, o.fileEncoding = driver, name, "UTF-8"
    if os.path.exists(path):
        o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
    res = QgsVectorFileWriter.writeAsVectorFormatV3(src, path, prj.transformContext(), o)
    assert res[0] == QgsVectorFileWriter.WriterError.NoError, res


def open_(path, name=None, add=True):
    lyr = QgsVectorLayer(f"{path}|layername={name}" if name else path, name or "layer", "ogr")
    assert lyr.isValid(), path
    if add:
        prj.addMapLayer(lyr)
    return lyr


def add(lyr, n, start=10000):
    feats = []
    for i in range(n):
        f = QgsFeature(lyr.fields())
        f["a"], f["b"] = f"new{i}", start + i
        f.setGeometry(QgsGeometry.fromWkt("POINT(5000 5000)" if lyr.geometryType().value == 0
                                          else "POLYGON((0 0,900 0,900 900,0 0))"))
        feats.append(f)
    assert lyr.dataProvider().addFeatures(feats)[0]


def values(lyr):
    return sorted(f["b"] for f in lyr.getFeatures())


def names(lyr):
    return [f.name() for f in lyr.dataProvider().fields()]


def in_box(lyr, box):
    return sum(1 for _ in lyr.getFeatures(QgsFeatureRequest().setFilterRect(box)))


# ---- D-02: two layers in one GeoPackage ---------------------------------------------------------------------------
gpkg = os.path.join(TMP, "project.gpkg")
write(mem(30, "Polygon"), gpkg, "parcels")
write(mem(10), gpkg, "pipes")
parcels, pipes = open_(gpkg, "parcels"), open_(gpkg, "pipes")
parcels.renderer().symbol().setColor(QColor("#ff0000"))
parcels.saveStyleToDatabase("mine", "", True, "")
before = values(parcels)
tt.rewrite_fields(parcels, ["b", "a"], {"a": "name"})
entry = tt.backups(parcels)[-1]
add(pipes, 40)                                # the neighbour moves on, and stays open
pipes.getFeature(1)
it = pipes.getFeatures()
next(it)
present = None
try:
    tt.restore_backup(parcels, entry)
    ok = True
except Exception as e:  # noqa: BLE001
    ok = False
    print("     ", e)
del it
check(ok, "restore works while another layer of the file is open")
fresh = open_(gpkg, "pipes", add=False)
check(fresh.featureCount() == 50 and pipes.featureCount() == 50, f"the neighbour keeps its 50 ({fresh.featureCount()})")
check(names(parcels) == ["fid", "a", "b"] and values(parcels) == before and parcels.featureCount() == 30,
      f"the restored layer has its old fields and rows {names(parcels)}")
check(in_box(parcels, QgsRectangle(0, 0, 45, 4)) == 5, "its spatial index works")
check(parcels.renderer().symbol().color().name() == "#ff0000", "its colour is kept")
_n, _i, styles, _d, _e = parcels.listStylesInDatabase()
check("mine" in list(styles), "the saved style row is untouched")
add(parcels, 1)
check(parcels.featureCount() == 31 and in_box(parcels, QgsRectangle(100, 100, 800, 800)) >= 1,
      "new features can be added and indexed afterwards (the triggers are back)")
states = tt.backups(parcels)
check(len(states) == 2, "the state before restoring was backed up")
tt.restore_backup(parcels, states[-1])
check(names(parcels) == ["fid", "b", "name"] and parcels.featureCount() == 30, "and it can be brought back")

# a writer holds the file: refuse, nothing changed
import sqlite3  # noqa: E402

lock = sqlite3.connect(gpkg)
lock.execute("BEGIN IMMEDIATE")
t = time.time()
try:
    tt.restore_backup(parcels, entry)
    refused = False
except Exception:  # noqa: BLE001
    refused = True
lock.rollback()
lock.close()
check(refused and names(parcels) == ["fid", "b", "name"] and parcels.featureCount() == 30
      and open_(gpkg, "pipes", add=False).featureCount() == 50,
      f"a busy file is refused, unchanged ({time.time() - t:.0f} s)")

# unsaved edits on the same table through another layer
twin = open_(gpkg, "parcels")
twin.startEditing()
twin.deleteFeature(1)
try:
    tt.restore_backup(parcels, entry)
    refused = False
except RuntimeError:
    refused = True
check(refused and twin.isModified(), "unsaved edits of the same table in another layer stop the restore")
twin.rollBack()
prj.removeAllMapLayers()

# ---- L12-11: shapefile, whole files, style kept --------------------------------------------------------------------
shp = os.path.join(TMP, "plots.shp")
write(mem(20, "Polygon"), shp, "plots", "ESRI Shapefile")
plots = open_(shp)
plots.renderer().symbol().setColor(QColor("#ff0000"))
plots.conditionalStyles().setRowStyles([QgsConditionalStyle("\"b\" > 3")])
tt.backup(plots)
entry = tt.backups(plots)[-1]
add(plots, 5)
plots.setFieldAlias(1, "Number")
tt.restore_backup(plots, entry)
check(plots.featureCount() == 20, "shapefile restored")
check(plots.renderer().symbol().color().name() == "#ff0000" and plots.attributeAlias(1) == "Number"
      and len(plots.conditionalStyles().rowStyles()) == 1, "shapefile keeps colour, alias and row styles")
check(len(tt.backups(plots)) == 2, "and the state before is backed up")
prj.removeAllMapLayers()

# ---- File Geodatabase with two feature classes ---------------------------------------------------------------------
drv = ogr.GetDriverByName("OpenFileGDB")
gdb = os.path.join(TMP, "data.gdb")
ds = drv.CreateDataSource(gdb)
for name in ("one", "two"):
    lyr = ds.CreateLayer(name, geom_type=ogr.wkbPoint)
    lyr.CreateField(ogr.FieldDefn("b", ogr.OFTInteger))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("b", 1)
    f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(1 1)"))
    lyr.CreateFeature(f)
ds = lyr = f = None
one, two = open_(gdb, "one"), open_(gdb, "two")
tt.backup(one)
entry = tt.backups(one)[-1]
f = QgsFeature(two.fields())
f["b"] = 2
assert two.dataProvider().addFeatures([f])[0]
try:
    tt.restore_backup(one, entry)
    refused = False
except tt.SeparateCopyOnly as e:
    refused = True
    print("     ", e)
check(refused and open_(gdb, "two", add=False).featureCount() == 2, "a geodatabase with other layers is left alone")
source = tt.backup_as_copy(one, entry)
copy = QgsVectorLayer(source, "copy", "ogr")
check(copy.isValid() and copy.featureCount() == 1 and source.split("|")[0] != gdb,
      "the backup opens as a separate copy")
copy = None
prj.removeAllMapLayers()

# ---- D-14: backups expire ------------------------------------------------------------------------------------------
folder = os.path.join(TMP, "expire")
os.makedirs(folder)
db = os.path.join(folder, "big.gpkg")
write(mem(100), db, "a")
write(mem(100), db, "c")
a, c = open_(db, "a"), open_(db, "c")
root = os.path.join(folder, ".biruni-backup")
tt.backup(c)
foreign = os.path.join(root, "my own folder")
os.makedirs(foreign)
for _i in range(9):
    tt.backup(a)


def made(table):
    return [n for n in os.listdir(root) if n != "my own folder"
            and tt.safe_write.read_marker(os.path.join(root, n), tt.BACKUP_INFO)["table"] == table]


check(len(made("a")) == 5 and len(made("c")) == 1, f"the newest 5 of each layer stay ({len(made('a'))})")
check(all(os.path.isdir(e["dir"]) for e in tt.backups(a)) and len(tt.backups(a)) == 5, "and the list matches")
tt.BACKUP_MAX_BYTES = 1
tt.backup(a)
check(len(made("a")) == 1 and len(made("c")) == 1,
      "over the size limit the last copy of each layer changed in this session stays")
tt._made_now.clear()        # another day: nothing here was made in this session
tt.backup(a)
check(len(made("c")) == 1, "the only backup of another layer is never removed for space")
check(os.path.isdir(foreign), "a folder that is not Biruni's is not touched")

# ---- speed ----------------------------------------------------------------------------------------------------------
big = os.path.join(TMP, "speed.gpkg")
write(mem(20000, "Polygon"), big, "s")
s = open_(big, "s")
tt.BACKUP_MAX_BYTES = 2 * 1024 ** 3
tt.backup(s)
t = time.time()
tt.restore_backup(s, tt.backups(s)[-1])
t = time.time() - t
check(s.featureCount() == 20000 and t < 5, f"20,000 rows restored in {t:.2f} s")

print("FAILED:" if failures else "ALL PASSED", failures or "")
prj.removeAllMapLayers()
sys.stdout.flush()
os._exit(1 if failures else 0)
