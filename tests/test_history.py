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
# the 5 newest automatic versions are never deleted: the second one of the 3-days-old day is one of them
check(len(left) == 3 + 2 + 1 + 1 + 2, f"retention keeps 9 versions ({len(left)} left, {removed} removed)")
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

# ---- D-04: temporary layers with features are in the copy of the present state --------------------------------
r5, q5, g5 = create_folder_structure(tempfile.mkdtemp(), "Temp")
copy_vector_into_gpkg(pts, g5)
prj.addMapLayer(QgsVectorLayer(g5 + "|layername=points", "points", "ogr"))
prj.setTitle("old state")
prj.write(q5)
old5 = history.make_version(r5, q5, g5, note="old")
scratch = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", "scratch", "memory")
feats = []
for i in range(25):
    f = QgsFeature(scratch.fields())
    f.setGeometry(QgsGeometry.fromWkt(f"POINT({i} {i})"))
    f.setAttributes([f"s{i}"])
    feats.append(f)
scratch.dataProvider().addFeatures(feats)
scratch.setSubsetString("\"name\" = 'nothing'")          # a filter that hides everything does not empty it
prj.addMapLayer(scratch)
del scratch
check(hist.restore(old5) and prj.title() == "old state", "restore with a temporary layer in the map works")
present = next(v for v in history.list_versions(r5) if v["path"] != old5)
check(hist.restore(present["path"]), "the present state can be restored from the list")
back = prj.mapLayersByName("scratch")
check(len(back) == 1 and back[0].isValid(), "… and it still has the temporary layer")
if back:
    back[0].setSubsetString("")
    check(back[0].featureCount() == 25, f"… with its 25 features ({back[0].featureCount()})")
del back
prj.clear()

# the crash-recovery copy is not read over temporary features added since the offer appeared
from biruni import autosave  # noqa: E402

rec = q5[:-len(".qgz")] + autosave.SUFFIX
__import__("shutil").copy2(q5, rec)
prj.read(q5)
work = QgsVectorLayer("Point?crs=EPSG:4326", "added later", "memory")
work.dataProvider().addFeatures([QgsFeature(work.fields())])
prj.addMapLayer(work)
del work
check(autosave.AutoSaver(None).restore_all(rec, None, q5) is False and len(prj.mapLayersByName("added later")) == 1
      and os.path.exists(rec), "the automatic copy waits while temporary features are in the map")
prj.clear()

# ---- D1: the history budget, the protected versions and the free-space rule (synthetic versions) ----------------
import json as _json


def synth(folder, when, size=100, manual=False, note=""):
    """A version folder as make_version writes it, with a data file of ``size`` bytes."""
    d = os.path.join(history.history_dir(folder), when.strftime(history.STAMP))
    k = 1
    while os.path.exists(d):
        d = os.path.join(history.history_dir(folder), when.strftime(history.STAMP) + f"-{k}")
        k += 1
    os.makedirs(d)
    with open(os.path.join(d, "data.bin"), "wb") as fh:
        fh.write(b"\0" * size)
    with open(os.path.join(d, "version.json"), "w", encoding="utf-8") as fh:
        _json.dump({"time": when.isoformat(timespec="seconds"), "note": note, "manual": manual, "tables": []}, fh)
    return d


def fresh_folder():
    return tempfile.mkdtemp()


NOW = dt.datetime(2026, 12, 17, 12, 0, 0)
ago = lambda **kw: NOW - dt.timedelta(**kw)  # noqa: E731

# hand-made versions of 1 day, 100 days and 3 years survive every rule, even a budget of nothing
f1 = fresh_folder()
manual_paths = [synth(f1, ago(days=1, minutes=5), manual=True), synth(f1, ago(days=100), manual=True),
                synth(f1, ago(days=3 * 365), manual=True)]
auto_old = [synth(f1, ago(days=400 + k)) for k in range(3)]               # over a year old: the age rule takes them
saved_min, saved_times = history.BUDGET_MIN, history.BUDGET_TIMES
history.BUDGET_MIN, history.BUDGET_TIMES = 0, 0
try:
    history.prune(f1, NOW, db_size=10 ** 9)
finally:
    history.BUDGET_MIN, history.BUDGET_TIMES = saved_min, saved_times
check(all(os.path.isdir(p) for p in manual_paths), "hand-made versions of 1 day, 100 days and 3 years survive")
# the 3 oldest automatic ones are among the 5 newest here (only 3 exist): a tiny budget cannot touch them
check(all(os.path.isdir(p) for p in auto_old), "the 5 newest automatic versions survive even when they are old")

# the 5 newest survive a tiny budget, the older ones go
f2 = fresh_folder()
autos = [synth(f2, ago(days=40 + k, hours=3)) for k in range(12)]      # one per day, all unprotected but the newest 5
history.BUDGET_MIN, history.BUDGET_TIMES = 0, 0
try:
    history.prune(f2, NOW, db_size=0)
finally:
    history.BUDGET_MIN, history.BUDGET_TIMES = saved_min, saved_times
alive = [p for p in autos if os.path.isdir(p)]
check(alive == autos[:5], f"only the 5 newest survive a budget of nothing ({len(alive)} left)")

# a version older than 52 weeks goes, the newest of each week stays, week 60 goes (with enough newer ones to be unprotected)
f3 = fresh_folder()
newer = [synth(f3, ago(hours=2 + k)) for k in range(5)]
wk10 = synth(f3, ago(weeks=10))
wk10b = synth(f3, ago(weeks=10, hours=5))             # same ISO week as wk10 unless the week border falls between
wk51 = synth(f3, ago(weeks=51, days=1))
wk60 = synth(f3, ago(weeks=60))
history.prune(f3, NOW, db_size=0)
check(os.path.isdir(wk10) and os.path.isdir(wk51) and not os.path.exists(wk60), "week 60 goes, week 51 stays")
check(all(os.path.isdir(p) for p in newer), "everything within 24 hours stays")
same_week = ago(weeks=10).isocalendar()[:2] == ago(weeks=10, hours=5).isocalendar()[:2]
check(os.path.isdir(wk10b) != same_week, f"one version per week (same week: {same_week})")

# the order of the budget rule: the smallest gap to the next newer version goes first; a tie goes to the older one
def V(path, when, size=100, manual=False):
    return {"path": path, "when": when, "size": size, "manual": manual}


prot = [V(f"p{k}", ago(hours=1 + k)) for k in range(5)]                      # the 5 newest: protected
rest = [V("a200", ago(days=200)), V("a199", ago(days=199)), V("a190", ago(days=190)), V("a150", ago(days=150))]
total = sum(v["size"] for v in prot + rest)
order = [v["path"] for v in history.plan_budget(prot + rest, NOW, total - 200)]
check(order == ["a200", "a199"], f"smallest gap goes first ({order})")
order = [v["path"] for v in history.plan_budget(prot + rest, NOW, total)]
check(order == [], "under the budget: nothing goes")
order = [v["path"] for v in history.plan_budget(prot + rest, NOW, 0)]
check(sorted(order) == ["a150", "a190", "a199", "a200"], "only protected versions remain when the budget is nothing")
tie = [V("t100", ago(days=100)), V("t99", ago(days=99)), V("t98", ago(days=98))]
order = [v["path"] for v in history.plan_budget(prot + tie, NOW, sum(v["size"] for v in prot + tie) - 100)]
check(order == ["t100"], f"a tie goes to the older one ({order})")
# hand-made versions are not counted against the budget and never chosen
mixed = prot + rest + [V("m", ago(days=300), size=10 ** 6, manual=True)]
order = [v["path"] for v in history.plan_budget(mixed, NOW, total)]
check(order == [], "hand-made versions do not count against the budget")
check(history.budget_for(0) == history.BUDGET_MIN and history.budget_for(3 * 1024 ** 3) == 30 * 1024 ** 3,
      "the budget is 2 GiB or 10 times the database")

# a database that shrank, a clock moved back, unreadable or foreign folders: nothing more is deleted
f4 = fresh_folder()
future = synth(f4, NOW + dt.timedelta(days=3))                              # a clock that was set forward
bad1 = os.path.join(history.history_dir(f4), "20200101-000000")
os.makedirs(bad1)
with open(os.path.join(bad1, "version.json"), "w") as fh:
    fh.write("{not json")
bad2 = os.path.join(history.history_dir(f4), "20200102-000000")
os.makedirs(bad2)
with open(os.path.join(bad2, "version.json"), "w") as fh:
    fh.write('{"time": "garbage", "manual": false}')
bad3 = os.path.join(history.history_dir(f4), "by-hand-copy")
os.makedirs(bad3)
open(os.path.join(bad3, "notes.txt"), "w").close()
history.prune(f4, NOW, db_size=0)
check(os.path.isdir(future) and os.path.isdir(bad1) and os.path.isdir(bad2) and os.path.isdir(bad3),
      "unreadable versions, a folder without version.json and a version from the future are never deleted")
check(len(history.list_versions(f4)) == 1, "…and only the readable one is listed")

# the summary line of the window
s = history.summary(f1, 0)
check(s["count"] == 6 and 300 <= s["manual"] < s["bytes"] and s["budget"] == history.BUDGET_MIN,
      f"summary of the history ({s})")
check(history.summary_line(f1, 0) != "" and history.summary_line(fresh_folder(), 0) == "", "the window's line")

# the free-space rule
check(history.enough_space(f1, 0) in (True, False), "enough_space answers")
real_free = history._free_bytes
history._free_bytes = lambda p: 900 * 1024 ** 2                      # 900 MB: under the 1 GiB floor
check(not history.enough_space(f1, 0), "under 1 GiB free: not enough")
history._free_bytes = lambda p: 5 * 1024 ** 3
check(history.enough_space(f1, 0) and not history.enough_space(f1, 2 * 1024 ** 3), "3 times the database is needed")
history._free_bytes = lambda p: None
check(history.enough_space(f1, 0), "free space that cannot be read does not stop the copies")

r5, q5, g5 = create_folder_structure(tempfile.mkdtemp(), "Low")
copy_vector_into_gpkg(pts, g5)
with open(q5, "wb") as fh:
    fh.write(b"low")
warned = []


class _LowBar:
    @staticmethod
    def pushWarning(*a):
        warned.append(a)


class _LowIface:
    messageBar = staticmethod(lambda: _LowBar)


class _LowPlugin:
    iface = _LowIface()


low = history.ProjectHistory(_LowPlugin())
low._paths = lambda: (r5, q5, g5)
history._free_bytes = lambda p: 100 * 1024 ** 2
low._keep_version()
low._last = None
low._keep_version()
check(not history.list_versions(r5), "no automatic version is made when the drive is nearly full")
check(len(warned) == 1, f"…and the warning is shown once per session ({len(warned)})")
manual_v = history.make_version(r5, q5, g5, manual=True)
check(os.path.isdir(manual_v), "a version made by hand is still attempted")
history._free_bytes = real_free
low._keep_version()
for _ in range(300):
    app.processEvents()
    if not background.busy():
        break
    __import__("time").sleep(0.02)
check(len([v for v in history.list_versions(r5) if not v.get("manual")]) == 1, "with room again, the automatic version is made")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
