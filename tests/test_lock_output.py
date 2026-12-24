"""The lock dialogs never replace a locked file silently, and a copy for users never lands on the master (review
12-24, L12-07, L12-08).

Run:  engine\\bin\\python-qgis.bat tests\\test_lock_output.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter,  # noqa: E402
                       QgsVectorLayer)
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni.secure import container, dialogs, project_lock  # noqa: E402

failures = []
T = tempfile.mkdtemp(prefix="biruni_lk_")
PW = "Desert-Falcon-2026!x"
said = []
QMessageBox.information = staticmethod(lambda _p, _t, text, *a: said.append(text))
QMessageBox.warning = staticmethod(lambda _p, _t, text, *a: said.append(text))
QMessageBox.critical = staticmethod(lambda _p, _t, text, *a: said.append(text))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Discard)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


SRC = os.path.join(T, "plots.gpkg")
mem = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "plots", "memory")
f = QgsFeature(mem.fields())
f.setGeometry(QgsGeometry.fromWkt("POINT(1 1)"))
mem.dataProvider().addFeatures([f])
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName, o.layerName = "GPKG", "plots"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, SRC, QgsProject.instance().transformContext(), o)
MASTER = os.path.join(T, "plots.bgpkg")
container.create(SRC, ["plots"], MASTER, "admin", PW, container.crypto.new_recovery_code())
s = container.LockedFile(MASTER).unlock("admin", PW)
s.add_user("omar", "Omar-Maps-Riyadh-1", {})
s.save()
s.close()


def users(path):
    return len(container.LockedFile(path).manifest["users"]) if hasattr(container.LockedFile(path), "manifest") else \
        len(__import__("json").loads(container.LockedFile(path).manifest_bytes)["users"])


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def wizard(answer):
    dialogs._ask_existing = lambda _parent, _title, _path, free: {"new": free, "replace": _path, None: ""}[answer]
    w = dialogs.LockDatabaseWizard(None, None, SRC)
    w.out.setText(MASTER)
    w._next()
    if w.stack.currentIndex() == 1:
        w.admin_name.setText("admin")
        w.pw1.setText(PW)
        w.pw2.setText(PW)
        w._next()
        w.saved_it.setChecked(True)
        w._next()
    return w


before = read(MASTER)
w = wizard(None)
check(w.stack.currentIndex() == 0 and read(MASTER) == before, "an existing locked file is asked about; cancel stays")
w.close()
w = wizard("new")
other = os.path.join(T, "plots_2.bgpkg")
check(read(MASTER) == before and os.path.exists(other) and w.stack.currentIndex() == 3, "another name: both exist")
w.close()
w = wizard("replace")
kept = os.path.join(T, "plots (previous).bgpkg")
check(os.path.exists(kept) and read(kept) == before and users(MASTER) == 1 and users(kept) == 2,
      "replaced only when asked, and the old one is kept")
w.close()

# L12-08: the copy for users
s = container.LockedFile(MASTER).unlock("admin", PW)
s.add_user("omar", "Omar-Maps-Riyadh-1", {})
s.save()
ud = dialogs.UsersDialog(s, None, None)
ud.send_users.item(0).setCheckState(__import__("qgis.PyQt.QtCore", fromlist=["Qt"]).Qt.CheckState.Checked)
for target, what in ((MASTER, "the master itself"), (MASTER.upper(), "the master spelled differently")):
    before = read(MASTER)
    QFileDialog.getSaveFileName = staticmethod(lambda *a, _t=target, **k: (_t, ""))
    said.clear()
    ud._send()
    check(said and read(MASTER) == before, f"a copy over {what} is refused")
read_by_map = os.path.join(T, "shown.bgpkg")
open(read_by_map, "wb").write(b"data the map reads")
QgsProject.instance().addMapLayer(QgsVectorLayer(SRC + "|layername=plots", "shown", "ogr"))
before = read(SRC)
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (SRC, ""))
said.clear()
ud._send()
check(said and read(SRC) == before, "a copy over a file the map reads is refused")
copy = os.path.join(T, "for omar.bgpkg")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (copy, ""))
ud._send()
check(os.path.exists(copy) and users(copy) == 2 and not [n for n in os.listdir(T) if n.startswith(".biruni_tmp")],
      "a normal copy is written")
ud.close()
s.close()

# the project lock: the same question
PRJ = os.path.join(T, "town.qgz")
QgsProject.instance().clear()
QgsProject.instance().addMapLayer(QgsVectorLayer(SRC + "|layername=plots", "plots", "ogr"))
QgsProject.instance().write(PRJ)
QgsProject.instance().clear()
BPROJ = os.path.join(T, "town.bproj")
project_lock.lock(PRJ, [SRC], BPROJ, PW)


def lock_project(answer):
    dialogs._ask_existing = lambda _parent, _title, _path, free: {"new": free, "replace": _path, None: ""}[answer]
    d = dialogs.LockProjectDialog(PRJ, None, None)
    d.pw1.setText(PW)
    d.pw2.setText(PW)
    d._lock()
    return d


before = read(BPROJ)
d = lock_project(None)
check(read(BPROJ) == before and not d.password, "project lock: cancel changes nothing")
d = lock_project("new")
check(read(BPROJ) == before and d.out_path.endswith("town_2.bproj") and os.path.exists(d.out_path),
      "project lock: another name")
d = lock_project("replace")
check(read(os.path.join(T, "town (previous).bproj")) == before and read(BPROJ) != before,
      "project lock: replaced when asked, the old one kept")

print("FAILED:" if failures else "ALL PASSED", failures or "")
sys.stdout.flush()
os._exit(1 if failures else 0)
