r"""Two editors on one shapefile, and a shapefile replaced while it is edited: nothing is written on other features.

Run:  engine\bin\python-qgis.bat tests\test_shapefile_guard.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter,  # noqa: E402
                       QgsVectorLayer)

if len(sys.argv) > 1 and sys.argv[1] == "--hold":      # the second program: holds the mark until it is killed
    from biruni import shapefile_guard
    print("held" if shapefile_guard.take_mark(sys.argv[2])[0] else "no", flush=True)
    time.sleep(60)
    sys.exit(0)

app = QgsApplication([], True)
app.initQgis()
from biruni import shapefile_guard as sg  # noqa: E402

failures = []
ROOT = tempfile.mkdtemp()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def make(name, n=30):
    folder = os.path.join(ROOT, name)
    os.makedirs(folder)
    src = QgsVectorLayer("Polygon?crs=EPSG:32638&field=code:integer&field=owner:string", "s", "memory")
    feats = []
    for i in range(n):
        f = QgsFeature(src.fields())
        f.setAttributes([i, f"مالك {i}"])
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0,{i}.8 0,{i}.8 1,{i} 1,{i} 0))"))
        feats.append(f)
    src.dataProvider().addFeatures(feats)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.fileEncoding = "ESRI Shapefile", "UTF-8"
    path = os.path.join(folder, "parcels.shp")
    QgsVectorFileWriter.writeAsVectorFormatV3(src, path, QgsProject.instance().transformContext(), o)
    return path


def spin():
    for _ in range(5):
        app.processEvents()


def codes(path):
    return [(f["code"], f["owner"], f.hasGeometry()) for f in QgsVectorLayer(path, "x", "ogr").getFeatures()]


def edit(lyr, code, text):
    f = next(f for f in lyr.getFeatures() if f["code"] == code)
    lyr.changeAttributeValue(f.id(), lyr.fields().indexOf("owner"), text)


sg.copies_dir = lambda: os.path.join(ROOT, "copies")
prj = QgsProject.instance()
guard = sg.ShapefileGuard(None, prj)
guard.install()


def opened(path, name):
    lyr = QgsVectorLayer(path, name, "ogr")
    prj.addMapLayer(lyr)
    return lyr


# ---- 1. one person: never a word ----------------------------------------------------------------------------
p = make("alone")
a = opened(p, "a")
a.startEditing()
for step in range(3):                       # save and go on, with deletions (the file is packed) and new features
    edit(a, 10 + step, f"new {step}")
    a.deleteFeatures([next(a.getFeatures()).id()])
    f = QgsFeature(a.fields())
    f.setAttributes([100 + step, "added"])
    f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0,1 0,1 1,0 0))"))
    a.addFeature(f)
    check(a.commitChanges(False), f"save {step + 1} of an edit session that goes on")
    spin()
edit(a, 20, "last")
check(a.commitChanges() and not a.isEditable(), "the last save ends the session")
spin()
a.startEditing()
a.rollBack()
got = dict((c, o) for c, o, _g in codes(p))
check(got.get(20) == "last" and got.get(12) == "new 2" and len(got) == 30 and not guard.said,
      f"everything was saved, nothing was said {guard.said}")
check(not guard.sessions, "no session is left behind")

# ---- 2. two people: A deletes and saves, B's save would land elsewhere --------------------------------------------
p = make("two")
a, b = opened(p, "a2"), opened(p, "b2")
a.startEditing()
b.startEditing()
check(guard.said == [("busy", b.id())], "the second editor is told at once")
edit(b, 7, "from B")
b.deleteFeatures([f.id() for f in b.getFeatures() if f["code"] == 9])
a.deleteFeatures([f.id() for f in a.getFeatures() if f["code"] < 5])
check(a.commitChanges(), "A saves")
spin()
before = codes(p)
b.commitChanges()
spin()
check(guard.said[-1] == ("held", b.id()) and codes(p) == before, "B's save did not touch the file")
check(b.isEditable() and b.isModified() and len(b.deletedFeatureIds() if hasattr(b, "deletedFeatureIds") else
                                                b.editBuffer().deletedFeatureIds()) == 1, "B's edits are still there")
b.commitChanges()
spin()
check(codes(p) == before and guard.said[-1][0] == "held", "a second try is held back too")
b.rollBack()
spin()
check([c for c, _o, _g in codes(p)] == [f["code"] for f in b.getFeatures()] and not guard.sessions,
      "after cancelling, B sees A's file")
b.startEditing()
edit(b, 7, "from B")
check(b.commitChanges() and dict((c, o) for c, o, _g in codes(p))[7] == "from B", "done again on the new file, it lands right")

# ---- 3. the file is replaced while it is edited (a sync program) ------------------------------------------------
p = make("synced")
other = make("other", 12)
a = opened(p, "a3")
a.startEditing()
edit(a, 25, "mine")
for ext in (".shp", ".dbf"):
    shutil.copy(os.path.splitext(other)[0] + ext, os.path.splitext(p)[0] + ext)
size = {e: os.path.getsize(os.path.splitext(p)[0] + e) for e in (".shp", ".dbf")}
a.commitChanges()
spin()
check(guard.said[-1] == ("held", a.id()) and size == {e: os.path.getsize(os.path.splitext(p)[0] + e) for e in size},
      "a replaced file is not written to")
guard.save_anyway(a)
spin()
check(guard.said[-1][0] == "saved" and os.path.isdir(sg.copies_dir()) and len(os.listdir(sg.copies_dir())) == 1,
      "Save anyway: a copy of the file is kept first")
a.rollBack()

# ---- 4. fields added: cannot be held back, so a copy is kept ------------------------------------------------------
from qgis.core import QgsField  # noqa: E402
from qgis.PyQt.QtCore import QMetaType  # noqa: E402

p = make("fields")
a, b = opened(p, "a4"), opened(p, "b4")
b.startEditing()
b.addAttribute(QgsField("note", QMetaType.Type.QString, "", 20))
a.startEditing()
edit(a, 3, "from A")
a.commitChanges()
b.commitChanges()
spin()
check(guard.said[-1] == ("saved", b.id()) and len(os.listdir(sg.copies_dir())) == 2, "a copy is kept for a save with new fields")
for _ in range(7):
    sg.keep_copy(p)
check(len(os.listdir(sg.copies_dir())) == sg.COPIES, "only the last copies are kept")

# ---- 5. another program, killed ------------------------------------------------------------------------------------
p = make("process")
helper = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--hold", p], stdout=subprocess.PIPE, text=True,
                          env=dict(os.environ), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
check(helper.stdout.readline().strip() == "held", "another program holds the mark")
a = opened(p, "a5")
a.startEditing()
check(guard.said[-1] == ("busy", a.id()), "it is seen from here")
edit(a, 1, "x")
check(a.commitChanges(), "the mark stops nobody from saving")
helper.kill()
helper.wait()
time.sleep(0.3)
n = len(guard.said)
a.startEditing()
check(len(guard.said) == n, "a killed program leaves no mark")
a.rollBack()

# ---- 6. what it leaves alone -----------------------------------------------------------------------------------------
m = QgsVectorLayer("Point?field=a:int", "m", "memory")
prj.addMapLayer(m)
m.startEditing()
check(m.id() not in guard.sessions, "other layers are not touched")
m.rollBack()
check(sg.file_state(r"Z:\no\such.shp") == {".shp": None, ".shx": None, ".dbf": None} and
      sg.take_mark(os.path.join(ROOT, "none.shp")) == (None, ""), "a missing file raises nothing")
a.startEditing()
prj.removeMapLayer(a.id())
check(not guard.sessions, "a removed layer lets go of its mark")
guard.uninstall()
prj.clear()
shutil.rmtree(ROOT, ignore_errors=True)
print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
