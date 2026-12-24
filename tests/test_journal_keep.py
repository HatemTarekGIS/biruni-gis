"""After a crash, "Restore" removes only the journal entries of the layers that really got their edits back
(review 12-24, L11-02).

Run:  engine\\bin\\python-qgis.bat tests\\test_journal_keep.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter,  # noqa: E402
                       QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from biruni import autosave, edit_journal as ej  # noqa: E402

failures = []
T = tempfile.mkdtemp(prefix="biruni_jk_")
prj = QgsProject.instance()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def point(layer, x):
    f = QgsFeature(layer.fields())
    f.setGeometry(QgsGeometry.fromWkt(f"POINT({x} {x})"))
    f.setAttribute("n", x)
    return f


def make(name):
    mem = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", name, "memory")
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", name
    path = os.path.join(T, name + ".gpkg")
    assert QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, prj.transformContext(), o)[0] == \
        QgsVectorFileWriter.WriterError.NoError
    return path


paths = {n: make(n) for n in ("stays", "moves")}
for n, p in paths.items():
    prj.addMapLayer(QgsVectorLayer(f"{p}|layername={n}", n, "ogr"))
qgz = os.path.join(T, "map.qgz")
assert prj.write(qgz)

# a session that "crashed": its journal holds 120 new features in each layer
old = "a" * 12
ej_session, ej.SESSION = ej.SESSION, old + "0" * 20
writer = ej.EditJournal().install()
for n in paths:
    lyr = prj.mapLayersByName(n)[0]
    lyr.startEditing()
    lyr.addFeatures([point(lyr, i) for i in range(120)])
writer.flush()
jpath = writer.current_path()
writer.written.clear()
writer.file.close()
writer.file = None
writer.uninstall()
ej.SESSION = ej_session
for lyr in prj.mapLayers().values():
    lyr.rollBack()
prj.clear()
# an even older journal that nobody has read yet
older = ej.journal_path(qgz, session="b" * 12)
with open(older, "wb") as f:
    f.write(b"never read")
os.utime(older, (1, 1))

os.rename(paths["moves"], paths["moves"] + ".away")
prj.read(qgz)
saver = autosave.AutoSaver(None, temp_dir=None)
saver.journal = ej.EditJournal().install()
report = saver.restore_all(None, jpath, qgz)
check(report["missing"] == ["moves"] and prj.mapLayersByName("stays")[0].editBuffer() is not None,
      f"one layer restored, the other reported missing {report}")
left = [e["name"] for e in ej.read_journal(jpath)]
check(left == ["moves"], f"the journal keeps exactly the layer that was not restored: {left}")
check(os.path.exists(older), "a journal that was not read stays")
own = [e["name"] for e in ej.read_journal(saver.journal.current_path())]
check(own == ["stays"], f"the restored edits are journaled by this session: {own}")
for lyr in prj.mapLayers().values():
    if lyr.isEditable():
        lyr.rollBack()
prj.clear()

# the drive is back: offered again and restored in full
os.rename(paths["moves"] + ".away", paths["moves"])
prj.read(qgz)
check(os.path.normpath(ej.check_journal(qgz) or "x") == os.path.normpath(jpath), "offered again next time")
report = saver.restore_all(None, jpath, qgz)
lyr = prj.mapLayersByName("moves")[0]
check(report["layers"][0][1]["added"] == 120 and lyr.featureCount() == 120, "the 120 features come back")
check(not os.path.exists(jpath) and os.path.exists(older), "then that journal is gone, and only that one")

# the journal still hears the layers after Python's collector has run
prj.clear()
for n, p in paths.items():
    prj.addMapLayer(QgsVectorLayer(f"{p}|layername={n}", n, "ogr"))
watch = ej.EditJournal(temp_dir=T).install()
__import__("gc").collect()
lyr = prj.mapLayersByName("stays")[0]
lyr.startEditing()
lyr.addFeature(point(lyr, 1))
check(lyr.id() in watch.states and bool(watch.states[lyr.id()].fids),
      "edits are still noticed after a garbage collection")
lyr.rollBack()

print("FAILED:" if failures else "ALL PASSED", failures or "")
sys.stdout.flush()
os._exit(1 if failures else 0)
