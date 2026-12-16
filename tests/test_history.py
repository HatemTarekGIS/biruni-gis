"""Tests for project history (versions, retention, restore keeping the activity log).

Run:  engine\\bin\\python-qgis.bat tests\\test_history.py
"""
import datetime as dt
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsVectorLayer  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni import history  # noqa: E402
from biruni.activity import ActivityStore  # noqa: E402
from biruni.project import copy_vector_into_gpkg, create_folder_structure  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


tmp = tempfile.mkdtemp()
root, qgz, gpkg = create_folder_structure(tmp, "Demo")
with open(qgz, "wb") as f:
    f.write(b"v1")
pts = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", "points", "memory")
f = QgsFeature(pts.fields())
f.setGeometry(QgsGeometry.fromWkt("POINT(31 30)"))
f.setAttributes(["first"])
pts.dataProvider().addFeatures([f])
copy_vector_into_gpkg(pts, gpkg)


def count(table="points"):
    con = sqlite3.connect(gpkg)
    try:
        return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        con.close()


ActivityStore(gpkg).write([("2026-10-24 10:00:00", "s1", "u", "m", "edit", "features_added", "points", "", 1, "")],
                          None, {})
v1 = history.make_version(root, qgz, gpkg, note="first")
versions = history.list_versions(root)
check(len(versions) == 1 and versions[0]["note"] == "first" and "points" in versions[0]["tables"],
      "version stored with note and tables")
check(os.path.exists(os.path.join(v1, "Demo.gpkg")) and os.path.exists(os.path.join(v1, "Demo.qgz")),
      "version holds the project file and database")

# change the project after the version
lyr = QgsVectorLayer(f"{gpkg}|layername=points", "p", "ogr")
lyr.startEditing()
for k in range(3):
    g = QgsFeature(lyr.fields())
    g.setGeometry(QgsGeometry.fromWkt(f"POINT({32 + k} 30)"))
    lyr.addFeature(g)
lyr.commitChanges()
del lyr
with open(qgz, "wb") as f:
    f.write(b"v2")
ActivityStore(gpkg).write([("2026-10-24 11:00:00", "s2", "u", "m", "edit", "features_added", "points", "", 3, "")],
                          None, {})
check(count() == 4, "live database has 4 points before restoring")

before = history.make_version(root, qgz, gpkg, note="before", manual=True)
history.restore_files(v1, qgz, gpkg, keep_activity_from=os.path.join(before, "Demo.gpkg"))
check(count() == 1, "restored database is back to 1 point")
check(open(qgz, "rb").read() == b"v1", "restored project file")
events, _s, _a = ActivityStore(gpkg).read()
check(len(events) == 2 and events[-1]["count"] == 3, "activity log not rolled back by the restore")

# retention
now = dt.datetime(2026, 10, 24, 12, 0, 0)
fresh = tempfile.mkdtemp()
r2, q2, g2 = create_folder_structure(fresh, "Keep")
with open(q2, "wb") as f:
    f.write(b"x")
stamps = [now - dt.timedelta(hours=h) for h in (1, 2, 5)]                       # last 24 h: all kept
stamps += [now - dt.timedelta(days=3, hours=h) for h in (1, 2, 3)]               # same day: 1 kept
stamps += [now - dt.timedelta(days=10, hours=h) for h in (1, 4)]                 # same day: 1 kept
stamps += [now - dt.timedelta(days=60, hours=h) for h in (0, 24)]                # same ISO week: 1 kept
for s in stamps:
    history.make_version(r2, q2, g2, now=s)
history.make_version(r2, q2, g2, note="hand", manual=True, now=now - dt.timedelta(days=5, hours=1))
history.make_version(r2, q2, g2, now=now - dt.timedelta(days=5, hours=2))
removed = history.prune(r2, now)
left = history.list_versions(r2)
check(len(left) == 3 + 1 + 1 + 1 + 2, f"retention keeps 8 versions ({len(left)} left, {removed} removed)")
check(any(v.get("note") == "hand" for v in left), "versions saved by hand are kept")

# a real save: "saved" comes before the .qgz is written - the version is kept after, with the new file
import zipfile  # noqa: E402

from qgis.core import QgsProject  # noqa: E402


class _Bar:
    said = []

    def pushWarning(self, *a):
        _Bar.said.append(a)


class _Iface:
    def messageBar(self):
        return _Bar()


class _Plugin:
    iface = _Iface()


saved = tempfile.mkdtemp()
r3, q3, g3 = create_folder_structure(saved, "First save")
prj = QgsProject.instance()
prj.addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "pts", "memory"))
hist = history.ProjectHistory(_Plugin())
hist.install()
check(prj.write(q3), "the project is written")
from biruni import background  # noqa: E402

app.processEvents()
check(background.busy(), "the version is copied in the background (the save does not wait for it)")
for _ in range(300):
    app.processEvents()
    if not background.busy():
        break
    __import__("time").sleep(0.02)
first = history.list_versions(r3)
check(not _Bar.said, f"no warning on the first save ({_Bar.said})")
check(len(first) == 1 and zipfile.is_zipfile(os.path.join(first[0]["path"], "First save.qgz")),
      "the first save keeps a version holding the written project")
check(all(os.path.exists(os.path.join(history.history_dir(r3), n, "version.json"))
          for n in os.listdir(history.history_dir(r3))), "no empty version folders")
hist.unload()
prj.clear()

# ---- restoring with unsaved work, and a restore that fails ---------------------------------------------------
from biruni.project_ui import ask as _ask  # noqa: E402


class _Said(list):
    """What the program told the user, as ("warning" | "critical", detail), read from the message window's record."""

    def __bool__(self):
        return bool(_ask.sent)

    def __getitem__(self, i):
        kind, headline, detail = _ask.sent[i]
        return ({"danger": "critical"}.get(kind, kind), headline + " " + detail)


said = _Said()


class _Canvas:
    pushSuccess = pushWarning = staticmethod(lambda *a: None)


class _RestorePlugin:
    class iface:
        mainWindow = staticmethod(lambda: None)
        messageBar = staticmethod(lambda: _Canvas)
        addProject = staticmethod(lambda path: prj.read(path))

    class activity:
        flush = log = staticmethod(lambda *a, **k: None)


r4, q4, g4 = create_folder_structure(tempfile.mkdtemp(), "Restore")
copy_vector_into_gpkg(pts, g4)
prj.addMapLayer(QgsVectorLayer(g4 + "|layername=points", "points", "ogr"))
prj.setTitle("old state")
prj.write(q4)
old = history.make_version(r4, q4, g4, note="old")
hist = history.ProjectHistory(_RestorePlugin())
prj.setTitle("not saved yet")
prj.setDirty(True)
check(hist.restore(old) and prj.title() == "old state", "the old version is back")
kept = [v for v in history.list_versions(r4) if v["path"] != old]
with zipfile.ZipFile(os.path.join(kept[0]["path"], "Restore.qgz")) as z:
    text = z.read(next(i for i in z.namelist() if i.endswith(".qgs"))).decode("utf-8")
check(len(kept) == 1 and "not saved yet" in text, "what was on the screen, not saved, is kept as a version")

lyr = next(iter(prj.mapLayers().values()))
lyr.startEditing()
lyr.addFeature(QgsFeature(lyr.fields()))
check(hist.restore(old) is False and said and "points" in said[-1][1] and lyr.isEditable(),
      "layers with unsaved edits stop the restore and are named")
try:
    hist.save_version("x")
    check(False, "a version of a layer being edited is refused")
except OSError:
    check(True, "a version of a layer being edited is refused")
lyr.rollBack()
del lyr

prj.setTitle("before the failure")
prj.setDirty(True)
real = history.shutil.copy2


def fails(src, dst):
    if os.path.normpath(dst) == os.path.normpath(q4) and os.path.normpath(os.path.dirname(src)) == os.path.normpath(old):
        raise OSError("disk full")
    return real(src, dst)


history.shutil.copy2 = fails
done = hist.restore(old)
history.shutil.copy2 = real
check(done is False and said[-1][0] == "critical", "a restore that fails says so")
check(prj.title() == "before the failure" and len(prj.mapLayers()) == 1,
      f"… and the project is open again as it was ({prj.title()})")
prj.clear()

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
