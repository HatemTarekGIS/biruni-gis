"""The features of temporary layers come back from a recovery copy, or the copy is kept."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from biruni import autosave, open_project, project_doctor  # noqa: E402

T = tempfile.mkdtemp()
prj = QgsProject.instance()


def layer(uri, name, rows):
    lyr = QgsVectorLayer(uri, name, "memory")
    assert lyr.isValid(), uri
    feats = []
    for wkt, vals in rows:
        f = QgsFeature(lyr.fields())
        f.setAttributes(vals)
        if wkt:
            f.setGeometry(QgsGeometry.fromWkt(wkt))
        feats.append(f)
    assert lyr.dataProvider().addFeatures(feats)[0]
    assert lyr.featureCount() == len(rows)
    prj.addMapLayer(lyr)
    return lyr


def look(lyr):
    return [(f.attributes(), f.geometry().asWkt(3) if f.hasGeometry() else "") for f in lyr.getFeatures()]


layer("Point?crs=EPSG:4326&field=id:integer&field=name:string&field=when:date&field=ok:bool", "نقاط",
      [(f"Point ({i} {i})", [i, f"اسم {i}", None, i % 2 == 0]) for i in range(1000)])
layer("LineStringZ?crs=EPSG:32636&field=fid:integer&field=v:double", "own fid repeated",
      [("LineStringZ (0 0 1, 5 5 2)", [7, 1.5]), ("LineStringZ (0 0 1, 5 6 2)", [7, None])])
layer("None?field=a:string&field=tags:string[0,0]", "table", [("", ["x", None]), ("", [None, "q"])])
layer("Polygon?crs=EPSG:4326&field=id:integer", "no shape",
      [("", [1]), ("Polygon ((0 0, 1 0, 1 1, 0 0))", [2])])
layer("Point?crs=EPSG:4326&field=id:integer", "empty", [])
want = {lyr.name(): look(lyr) for lyr in prj.mapLayers().values()}

saver = autosave.AutoSaver(None, temp_dir=T)
rec = autosave.write_recovery(prj, T)
assert rec and os.path.exists(rec)
prj.clear()
assert saver.restore(rec, "")
got = {lyr.name(): look(lyr) for lyr in prj.mapLayers().values()}
assert got.keys() == want.keys(), got.keys()
for name in want:
    assert got[name] == want[name], (name, want[name][:2], got[name][:2])
assert not os.path.exists(rec) and os.listdir(T) == [], os.listdir(T)

# a layer that does not come back in full: the features stay on disk
rec = autosave.write_recovery(prj, T)
real, autosave._refill = autosave._refill, lambda lyr, src: False
try:
    assert saver.restore(rec, "")
finally:
    autosave._refill = real
left = os.listdir(T)
assert len(left) == 1 and left[0].endswith(".gpkg") and left[0] != "temporary.autosave.memory.gpkg", left
assert QgsVectorLayer(os.path.join(T, left[0]) + "|layername=layer_1", "k", "ogr").isValid()

# renaming refuses while temporary layers hold features
prj.clear()
layer("Point?crs=EPSG:4326&field=id:integer", "نقاط", [("Point (1 1)", [1])])
layer("Point?crs=EPSG:4326&field=id:integer", "empty", [])
assert open_project.temporary_with_features() == ["نقاط"]
p = os.path.join(T, "one.qgz")
assert prj.write(p)
try:
    project_doctor.rename_open_project(None, "two")
    raise SystemExit("rename must refuse")
except project_doctor.RenameError as e:
    assert "نقاط" in str(e)


# opening another project asks first
class Iface:
    def __init__(self, go):
        self.go, self.calls = go, []

    def newProject(self, ask):
        self.calls.append(("new", ask))
        return self.go

    def addProject(self, path):
        self.calls.append(("open", path))
        return True

    def mainWindow(self):
        return None


i = Iface(False)
assert not open_project.open_project(i, p) and i.calls == [("new", True)]
i = Iface(True)
assert open_project.open_project(i, p) and i.calls == [("new", True), ("open", p)]
i = Iface(True)
assert not open_project.open_project(i, p + "x") and i.calls == []

# ---- the copy does not write again what did not change (big temporary layers) -------------------------------------
import datetime as dt  # noqa: E402

prj.clear()
saved_skip, saved_minutes, saved_write = autosave.SKIP_MIN_FEATURES, autosave.minutes, autosave._write_table
autosave.SKIP_MIN_FEATURES = 100          # "big" for this test: 3000 features are enough
autosave.minutes = lambda: 1              # not the real setting of this PC
URI = "Point?crs=EPSG:4326&field=id:integer&field=name:string"
big1 = layer(URI, "big one", [(f"Point ({i} 1)", [i, f"a{i}"]) for i in range(3000)])
big2 = layer(URI, "big two", [(f"Point ({i} 2)", [i, f"b{i}"]) for i in range(3000)])
small = layer(URI, "small", [(f"Point ({i} 3)", [i, f"c{i}"]) for i in range(10)])
T2 = tempfile.mkdtemp()
now = [dt.datetime(2026, 12, 17, 9, 0)]
saver = autosave.AutoSaver(None, clock=lambda: now[0], temp_dir=T2)
saver.install()
saver.timer.stop()
calls = []


def spy(prj_, lyr, gpkg, table):
    calls.append(lyr.name())
    return saved_write(prj_, lyr, gpkg, table)


autosave._write_table = spy


def tick():
    now[0] += dt.timedelta(minutes=2)
    prj.setDirty(True)
    calls.clear()
    return saver.tick()


saver.tick()                                     # starts the clock
rec2 = tick()
assert rec2 and sorted(calls) == ["big one", "big two", "small"], calls            # the first copy of a session is whole
gpkg2 = autosave._sidecars(rec2)[0]
stamp = os.path.getmtime(gpkg2)
rec2 = tick()                                    # the project is "unsaved" but no temporary layer changed
assert rec2 and calls == [], calls
assert os.path.getmtime(gpkg2) == stamp, "the file of features must not be written again"
big1.startEditing()                              # one feature of one big layer changes
big1.changeAttributeValue(5, 1, "changed")
big1.commitChanges()
rec2 = tick()
assert rec2 and "big one" in calls and "big two" not in calls, calls                # only that layer (and the small one)
assert set(calls) <= {"big one", "small"}, calls
rec2 = tick()
assert calls == [], calls                        # and quiet again
# a change nobody was told of (a tool writing straight into the provider): the number of features gives it away
f = QgsFeature(big2.fields())
f.setAttributes([9999, "late"])
f.setGeometry(QgsGeometry.fromWkt("Point (5 5)"))
big2.dataProvider().addFeatures([f])
rec2 = tick()
assert "big two" in calls and "big one" not in calls, calls
# every 12th copy writes everything, whatever was seen
saver._since_full = autosave.FULL_EVERY
rec2 = tick()
assert sorted(calls) == ["big one", "big two", "small"], calls
# a removed layer: everything is written again and the copy holds no table of the removed one
prj.removeMapLayer(small.id())
rec2 = tick()
assert sorted(calls) == ["big one", "big two"], calls
want2 = {lyr.name(): look(lyr) for lyr in prj.mapLayers().values()}
rec2 = tick()
assert calls == []
saver.copies.clear()                             # as if Biruni had crashed: closing normally would remove the copy
prj.clear()
autosave._write_table = saved_write
assert saver.restore(rec2, "")
got2 = {lyr.name(): look(lyr) for lyr in prj.mapLayers().values()}
assert got2.keys() == want2.keys() and all(got2[n] == want2[n] for n in want2), "a restore must return every feature"
assert len(got2["big one"]) == 3000 and len(got2["big two"]) == 3001
assert any(a[1] == "changed" for a, _w in got2["big one"]) and any(a[1] == "late" for a, _w in got2["big two"])
saver.uninstall()
autosave.SKIP_MIN_FEATURES, autosave.minutes = saved_skip, saved_minutes
prj.clear()

# a temporary map's copy belongs to the run that wrote it: a second window never takes it, nor removes it
import subprocess  # noqa: E402

from biruni import edit_journal  # noqa: E402

M = tempfile.mkdtemp()
other12 = "9" * 12
copy2 = os.path.join(M, f"temporary.{other12}.autosave.qgz")
with open(copy2, "wb") as f:
    f.write(b"z")
assert os.path.basename(autosave.recovery_path("", M)) == f"temporary.{edit_journal.SESSION[:12]}.autosave.qgz"
assert autosave.check_recovery("", M) == copy2                 # nobody holds a marker: its run is gone
holder = subprocess.Popen([sys.executable, "-c", (
    "import sys,os\n"
    "d=os.path.join(sys.argv[1],'instances'); os.makedirs(d,exist_ok=True)\n"
    "f=open(os.path.join(d,sys.argv[2]+'x'*20+'.alive'),'wb'); print('ready',flush=True); sys.stdin.read()"), M, other12],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
try:
    assert holder.stdout.readline().strip() == "ready"
    assert autosave.check_recovery("", M) is None               # its run is alive: not offered
    assert autosave.AutoSaver(None, temp_dir=M).offer_recovery("") is None and os.path.exists(copy2)
finally:
    holder.kill()
    holder.wait()
    holder.stdin.close()
    holder.stdout.close()
import time  # noqa: E402

time.sleep(0.2)
assert autosave.check_recovery("", M) == copy2                 # killed: offered
autosave.discard(copy2)
assert autosave.check_recovery("", M) is None
print("test_recovery_layers: OK")
