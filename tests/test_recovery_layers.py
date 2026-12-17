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
print("test_recovery_layers: OK")
