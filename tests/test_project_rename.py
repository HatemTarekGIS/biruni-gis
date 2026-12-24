"""Renaming a project: names that XML writes differently, and files that only share the name (review 12-24,
L12-03, L12-04).

Run:  engine\\bin\\python-qgis.bat tests\\test_project_rename.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsProject, QgsVectorFileWriter, QgsVectorLayer  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni import history, project_doctor as doc  # noqa: E402

failures = []
prj = QgsProject.instance()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def write(path, name, driver):
    mem = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", name, "memory")
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName, o.fileEncoding = driver, name, "UTF-8"
    assert QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, prj.transformContext(), o)[0] == \
        QgsVectorFileWriter.WriterError.NoError


def make(base, name):
    root = os.path.join(base, name)
    os.makedirs(root)
    gpkg, qgz = os.path.join(root, name + ".gpkg"), os.path.join(root, name + ".qgz")
    write(gpkg, "wells", "GPKG")
    write(os.path.join(root, name + ".geojson"), "shapes", "GeoJSON")
    write(os.path.join(root, name + ".shp"), name, "ESRI Shapefile")
    prj.clear()
    prj.setTitle(name)
    for uri, n in ((gpkg + "|layername=wells", "wells"), (os.path.join(root, name + ".geojson"), "shapes"),
                   (os.path.join(root, name + ".shp"), "plots")):
        prj.addMapLayer(QgsVectorLayer(uri, n, "ogr"))
    assert prj.write(qgz)
    prj.clear()
    return root, qgz


def opens(qgz, name, data_name):
    prj.clear()
    if not prj.read(qgz):
        return f"not read: {prj.error()}"
    layers = {lyr.name(): lyr for lyr in prj.mapLayers().values()}
    bad = [n for n in ("wells", "shapes", "plots") if n not in layers or not layers[n].isValid()]
    if bad:
        return f"broken: {bad} {[layers[n].source() for n in bad if n in layers]}"
    if f"{name}.gpkg" not in layers["wells"].source():
        return "wrong database: " + layers["wells"].source()
    if f"{data_name}.geojson" not in layers["shapes"].source():
        return "data file renamed or repointed: " + layers["shapes"].source()
    return "" if prj.title() == name else f"title {prj.title()!r}"


NAMES = ["Roads & Water", "Ali's <ok>", 'say "x"', "طرق & مياه", "plain"]
for start, new in (("Roads", "Roads & Water"), ("A & B", "plain"), ("خطة", "طرق & مياه 'x'"),
                   ("O'Neil & co", "R&amp;D")):
    base = tempfile.mkdtemp(prefix="biruni ren &'_")          # the parents' names are written in the project too
    root, qgz = make(base, start)
    version = history.make_version(root, qgz, os.path.join(root, start + ".gpkg"), note="v", manual=True)
    try:
        renamed = doc.rename_project_files(qgz, new)
    except doc.RenameError as e:
        check(False, f"{start!r} -> {new!r}: {e}")
        continue
    nroot = os.path.dirname(renamed)
    why = opens(renamed, new, start)
    check(not why, f"{start!r} -> {new!r} opens {why}")
    check(os.path.exists(os.path.join(nroot, start + ".geojson")) and os.path.exists(os.path.join(nroot, start + ".shp")),
          f"{new!r}: data files that only share the name keep theirs")
    prj.clear()
    vdir = os.path.join(nroot, ".history", os.path.basename(version))
    history.restore_files(vdir, renamed, os.path.join(nroot, new + ".gpkg"))
    why = opens(renamed, new, start)
    check(not why, f"{new!r}: the version from before the rename opens {why}")

for bad in ('a<b', 'say "x"'):
    try:
        doc.check_name(bad)
        check(False, f"{bad!r} refused")
    except doc.RenameError:
        check(True, f"{bad!r} refused")


# the open project: the copy from before the rename stays until the project has really opened again
class Iface:
    def __init__(self, opens_):
        self.opens = opens_

    def newProject(self, ask):
        prj.clear()
        return True

    def addProject(self, path):
        return self.opens and prj.read(path)


base = tempfile.mkdtemp()
root, qgz = make(base, "Open")
prj.read(qgz)
try:
    doc.rename_open_project(Iface(False), "Shut")
    check(False, "a project that does not open again is reported")
except doc.RenameError as e:
    check(".rename-backup" in str(e) and os.path.exists(os.path.join(base, "Shut", "Shut.qgz.rename-backup")),
          "and the copy from before the rename is kept")
base = tempfile.mkdtemp()
root, qgz = make(base, "Open")
prj.read(qgz)
doc.rename_open_project(Iface(True), "Fine")
check(not [f for f in os.listdir(os.path.join(base, "Fine")) if "rename-backup" in f], "removed after a good reopen")

print("FAILED:" if failures else "ALL PASSED", failures or "")
sys.stdout.flush()
os._exit(1 if failures else 0)
