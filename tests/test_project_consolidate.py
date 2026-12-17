"""Copy All Data into Project and Package as ZIP (project.py, project_package.py).

Covers: two rasters with one file name, copying only a raster's own files, one failing layer not stopping the
others, live layers left alone, a ZIP that never holds the field team's private files and is made from a copy
(the open project is untouched), photos only when asked, stored (not deflated) rasters, relative paths, progress
and cancel, no partial ZIP, a database copied whole, and the sweep of stale temporary folders.

Run:  engine\\bin\\python-qgis.bat tests\\test_project_consolidate.py
"""
import hashlib
import os
import sqlite3
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer,  # noqa: E402
                       QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from osgeo import gdal, osr  # noqa: E402

gdal.UseExceptions()
from biruni import external_tools as xt  # noqa: E402
from biruni import project as bp  # noqa: E402
from biruni import project_package as pkg  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def mk_raster(path, val):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ds = gdal.GetDriverByName("GTiff").Create(path, 10, 10, 1, gdal.GDT_Float32)
    ds.SetGeoTransform([500000, 1, 0, 2700000, 0, -1])
    s = osr.SpatialReference()
    s.ImportFromEPSG(32637)
    ds.SetProjection(s.ExportToWkt())
    ds.GetRasterBand(1).Fill(val)
    ds = None


def value_at(path):
    r = QgsRasterLayer(path, "r")
    return r.dataProvider().sample(QgsPointXY(500005, 2699995), 1)[0]


def write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def mk_points_gpkg(path, name="pts", n=3):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lyr = QgsVectorLayer("Point?crs=EPSG:32637&field=k:int", name, "memory")
    for i in range(n):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000 + i, 2700000)))
        f.setAttributes([i])
        lyr.dataProvider().addFeature(f)
    pkg.write_layer_to_gpkg(lyr, path)


class Bar:
    def __init__(self):
        self.said = []

    def _push(self, kind, text):
        self.said.append((kind, text))

    def pushSuccess(self, t, m, *a):  # noqa: N802
        self._push("success", m)

    def pushInfo(self, t, m, *a):  # noqa: N802
        self._push("info", m)

    def pushWarning(self, t, m, *a):  # noqa: N802
        self._push("warning", m)

    def pushCritical(self, t, m, *a):  # noqa: N802
        self._push("critical", m)


class Iface:
    def __init__(self):
        self.bar = Bar()

    def messageBar(self):  # noqa: N802
        return self.bar

    def mainWindow(self):  # noqa: N802
        return None


class Plugin:
    def __init__(self):
        self.iface = Iface()


T = tempfile.mkdtemp(prefix="proj consolidate ")
tmp_root = tempfile.gettempdir()

# ---- two rasters with one name ---------------------------------------------------------------------------
a, b = os.path.join(T, "A", "ortho.tif"), os.path.join(T, "B", "ortho.tif")
mk_raster(a, 1.0)
mk_raster(b, 99.0)
write(os.path.join(T, "A", "ortho.pdf"), "pdf")
write(os.path.join(T, "A", "ortho.gpkg"), "gpkg")
write(os.path.join(T, "A", "ortho.dwg"), "dwg")
write(os.path.join(T, "A", "ortho.tfw"), "1\n0\n0\n-1\n500000\n2700000\n")
write(os.path.join(T, "A", "ortho.tif.aux.xml"), "<a/>")
write(os.path.join(T, "A", "ortho.prj"), "prj")
write(os.path.join(T, "B", "ortho.tfw"), "1\n0\n0\n-1\n500000\n2700000\n")
write(os.path.join(T, "B", "ortho.tif.aux.xml"), "<b/>")
dest = os.path.join(T, "proj0", "data")
n1 = bp.ProjectManager._copy_with_sidecars(a, dest)
n2 = bp.ProjectManager._copy_with_sidecars(b, dest)
aux2 = open(os.path.join(dest, os.path.basename(n2) + ".aux.xml")).read()   # before GDAL opens the raster
check(n1 != n2 and os.path.dirname(n2) == dest, f"the second raster of the same name gets its own name: {os.path.basename(n2)}")
check(value_at(n1) == 1.0 and value_at(n2) == 99.0, "each copy holds its own raster (1.0 and 99.0)")
files = sorted(os.listdir(dest))
check("ortho.pdf" not in files and "ortho.gpkg" not in files and "ortho.dwg" not in files,
      "files that only share the name (pdf, gpkg, dwg) are not copied")
check({"ortho.tfw", "ortho.prj", "ortho.tif.aux.xml"} <= set(files), f"the raster's own files are copied: {files}")
check(os.path.basename(n2).replace(".tif", "") + ".tfw" in files
      and os.path.basename(n2) + ".aux.xml" in files, "the second raster's sidecars follow its new name")
check(aux2 == "<b/>", "…with its own content")
again = bp.ProjectManager._copy_with_sidecars(a, dest)
check(again == n1 and len(os.listdir(dest)) == len(files), "the same raster again is reused, not copied twice")
check(pkg.same_content(a, n1) and not pkg.same_content(a, n2), "same_content compares size and hash")

# ---- layers: per-layer results, continue after an error, live layers, external layers -------------------------
root, qgz, gpkg = bp.create_folder_structure(T, "Demo")
prj = QgsProject.instance()
prj.clear()
ra, rb = QgsRasterLayer(a, "ortho A"), QgsRasterLayer(b, "ortho B")
geo = os.path.join(T, "v.geojson")
write(geo, '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"n":1},'
           '"geometry":{"type":"Point","coordinates":[31.2,30.0]}}]}')
vec = QgsVectorLayer(geo, "ext vector", "ogr")
mem = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "scratch", "memory")
f = QgsFeature(mem.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31, 30)))
f.setAttributes([7])
mem.dataProvider().addFeature(f)
team = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "Field team (live)", "memory")
team.setCustomProperty("biruni/field-team", "x")
live_dir = os.path.join(T, "docs", "Field photos")
mk_points_gpkg(os.path.join(live_dir, "field_photos.gpkg"), "field_photos")
live_gpkg = QgsVectorLayer(os.path.join(live_dir, "field_photos.gpkg") + "|layername=field_photos", "Field photos", "ogr")
web = QgsRasterLayer("type=xyz&url=https://example.invalid/{z}/{x}/{y}.png&zmax=18&zmin=0", "basemap", "wms")
layers = [ra, rb, vec, mem, team, live_gpkg, web]
for lyr in layers:
    prj.addMapLayer(lyr)
live_before = live_gpkg.source()
res = pkg.consolidate_layers(layers, root, gpkg, os.path.join(root, "data"))
st = {r.name: r.status for r in res}
check(st.get("ortho A") == "copied" and st.get("ortho B") == "copied", f"both rasters copied: {st}")
check(os.path.dirname(ra.source()) != os.path.dirname(a) and value_at(rb.source().split("|")[0]) == 99.0,
      "ortho B still reads its own data after the copy (99.0)")
check(st.get("ext vector") == "copied" and gpkg.replace("\\", "/") in vec.source().replace("\\", "/"),
      "the vector went into the project database")
check(st.get("scratch") == "copied" and mem.providerType() == "ogr", "the temporary layer was stored")
check(st.get("Field team (live)") == "live" and team.providerType() == "memory", "the live team layer was left alone")
check(st.get("Field photos") == "live" and live_gpkg.source() == live_before,
      "the field photos layer outside the project is left where it is")
check(st.get("basemap") == "external", "a web layer is listed as staying external")

# one layer failing does not stop the rest
rc = QgsRasterLayer(os.path.join(T, "A", "ortho.tif"), "ortho again")
vec2 = QgsVectorLayer(geo, "ext vector 2", "ogr")
res2 = pkg.consolidate_layers([vec2, rc], root, os.path.join(T, "no such folder", "x.gpkg"), os.path.join(root, "data"))
st2 = {r.name: r.status for r in res2}
check(st2.get("ext vector 2") == "failed" and st2.get("ortho again") in ("copied", "reused"),
      f"a failing layer is reported and the next one is still copied: {st2}")
check(vec2.source() == geo + "|layername=v" or vec2.isValid(), "the failed layer is left as it was")

# commitChanges: a layer that cannot save its edits is not copied
bad = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "unsaved", "memory")
bad.startEditing()
bad.commitChanges = lambda *a, **k: False   # a provider that refuses
res3 = pkg.consolidate_layers([bad], root, gpkg, os.path.join(root, "data"))
check(res3 and res3[0].status == "failed" and bad.providerType() == "memory", "edits that cannot be saved stop that layer only")
del bad.commitChanges
bad.rollBack()

# ProjectManager.consolidate end to end: messages
prj.clear()
prj.setFileName(qgz)
ra2 = QgsRasterLayer(os.path.join(T, "A", "ortho.tif"), "ortho X")
web2 = QgsRasterLayer("type=xyz&url=https://example.invalid/{z}/{x}/{y}.png&zmax=18&zmin=0", "basemap", "wms")
prj.addMapLayer(ra2)
prj.addMapLayer(web2)
plug = Plugin()
mgr = bp.ProjectManager(plug)
done = mgr.consolidate()
said = plug.iface.bar.said
check(done == 1 and any("Not copied" in m and "basemap" in m for _k, m in said), f"consolidate reports what stays external: {said}")

# ---- the ZIP ---------------------------------------------------------------------------------------------
prj.clear()
proot, pqgz, pgpkg = bp.create_folder_structure(T, "Pack")
prj.setFileName(pqgz)
write(os.path.join(proot, "data", "readme.txt"), "hello " * 100)
mk_raster(os.path.join(proot, "data", "inside.tif"), 5.0)
field = os.path.join(proot, "Field photos")
mk_points_gpkg(os.path.join(field, "field_photos.gpkg"), "field_photos")
for name in ("consents.jsonl", "devices.json", "blocked_devices.json", "surveyor_keys.json",
             "handover-p256.key", "drive_archive_pw.dat", "rejected.jsonl", "copies.jsonl", "mailbox_state.json"):
    write(os.path.join(field, name), "SECRET " + name)
write(os.path.join(field, "photos.jsonl"), '{"photo": "img1.jpg"}')
write(os.path.join(field, "keybackup", "backup1.bak"), "SECRET key backup")
write(os.path.join(field, "handover-p256.key.20261201-101010.old"), "SECRET old key")
write(os.path.join(field, "2026-12-15", "img1.jpg"), "jpegdata" * 50)
write(os.path.join(proot, ".history", "v1.qgz"), "history")
write(os.path.join(proot, "Pack.autosave.qgz"), "recovery")
write(os.path.join(proot, "stray.key"), "SECRET stray")

ext_tif = os.path.join(T, "outside", "dem.tif")
mk_raster(ext_tif, 42.0)
write(os.path.join(T, "outside", "dem.tfw"), "1\n0\n0\n-1\n500000\n2700000\n")
write(os.path.join(T, "outside", "dem.pdf"), "other file")
ext_geo = os.path.join(T, "outside", "parcels.geojson")
write(ext_geo, '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"n":1},'
               '"geometry":{"type":"Point","coordinates":[31.2,30.0]}}]}')
l_in = QgsRasterLayer(os.path.join(proot, "data", "inside.tif"), "inside raster")
l_ext_r = QgsRasterLayer(ext_tif, "outside raster")
l_ext_v = QgsVectorLayer(ext_geo, "outside vector", "ogr")
l_mem = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer&field=name:string", "sketch", "memory")
f = QgsFeature(l_mem.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31, 30)))
f.setAttributes([7, "kept"])
l_mem.dataProvider().addFeature(f)
l_field = QgsVectorLayer(os.path.join(field, "field_photos.gpkg") + "|layername=field_photos", "Field photos", "ogr")
l_proj = QgsVectorLayer(pgpkg + "|layername=biruni_project", "project info", "ogr")
l_team = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "Field team (live)", "memory")
l_team.setCustomProperty("biruni/field-team", "x")
layers = [l_in, l_ext_r, l_ext_v, l_mem, l_field, l_proj, l_team]
for lyr in layers:
    prj.addMapLayer(lyr)
prj.write(pqgz)
before = {"qgz": sha(pqgz), "gpkg": sha(pgpkg), "src": [lyr.source() for lyr in layers]}
mtimes = {p: os.path.getmtime(p) for p in (pqgz, pgpkg)}
leftovers = lambda: {d for d in os.listdir(tmp_root) if d.startswith("biruni_pkg_")}  # noqa: E731
temp_before = leftovers()

sc = pkg.scan(proot)
check(len(sc.private) >= 10 and not any(e.arc.lower().endswith("readme.txt") for e in sc.private),
      f"scan: {len(sc.private)} private files found, project files are not among them")
check(sc.field_photo_count() == 1 and any(e.arc.endswith("field_photos.gpkg") for e in sc.field),
      "scan: the photos and their layer are the optional part")

z1 = os.path.join(T, "pack_default.zip")
r1 = pkg.build_package(proot, z1, pqgz, layers, include_field=False)
with zipfile.ZipFile(z1) as z:
    names1 = z.namelist()
    infos1 = {i.filename: i for i in z.infolist()}
low = [n.lower() for n in names1]
private_bits = ("consents", "devices.json", "blocked_devices", "surveyor_keys", ".key", "drive_archive", "keybackup",
                "rejected", "copies.jsonl", "mailbox", ".history", "autosave")
check(not any(any(bit in n for bit in private_bits) for n in low), f"no private file in the default ZIP: {names1}")
check(not any("field photos" in n for n in low), "no field photos in the default ZIP")
check(any(n.endswith("data/readme.txt") for n in low) and any(n.endswith("pack.qgz") for n in low)
      and any(n.endswith("pack.gpkg") for n in low), "the project, its database and its data are in the ZIP")
tif_name = next(n for n in names1 if n.endswith("data/inside.tif"))
check(infos1[tif_name].compress_type == zipfile.ZIP_STORED, "a raster is stored, not deflated again")
check(infos1[next(n for n in names1 if n.endswith("readme.txt"))].compress_type == zipfile.ZIP_DEFLATED,
      "a text file is deflated")
check(not os.path.exists(z1 + ".part"), "no .part file is left")
check(sha(pqgz) == before["qgz"] and sha(pgpkg) == before["gpkg"], "the open project's files are not rewritten")
check([lyr.source() for lyr in layers] == before["src"], "the open project's layers still point where they did")
check(all(os.path.getmtime(p) == mtimes[p] for p in mtimes), "the project's files were not even touched")
check(sorted(r1["copied"]) == ["outside raster", "outside vector", "sketch"], f"layers whose data was copied in: {r1['copied']}")
check("Field photos" in r1["dropped"] and "Field team (live)" in r1["dropped"],
      f"layers whose data does not travel are left out of the packaged project: {r1['dropped']}")
check(leftovers() == temp_before, "the temporary copy is removed")

# open the packaged project somewhere else
out1 = os.path.join(T, "unzipped1")
with zipfile.ZipFile(z1) as z:
    z.extractall(out1)
pq = os.path.join(out1, "Pack", "Pack.qgz")
p2 = QgsProject()
check(p2.read(pq), "the packaged project opens")
got = {lyr.name(): lyr for lyr in p2.mapLayers().values()}
check(set(got) == {"inside raster", "outside raster", "outside vector", "sketch", "project info"},
      f"the packaged project holds the right layers: {sorted(got)}")
check(all(l.isValid() for l in got.values()), "…all valid")
inside_all = all(os.path.abspath(out1) in os.path.abspath(pkg.layer_file(l) or "") for n, l in got.items())
check(inside_all, "…all reading files inside the unzipped folder (relative paths)")
check(value_at(pkg.layer_file(got["outside raster"])) == 42.0, "the outside raster arrived with its data")
check(got["sketch"].featureCount() == 1 and next(got["sketch"].getFeatures())["name"] == "kept",
      "the temporary layer arrived with its features")
check(p2.filePathStorage() == p2.filePathStorage().__class__.Relative, "the packaged project stores relative paths")
check(not os.path.exists(os.path.join(out1, "Pack", "data", "dem.pdf")), "the other file called dem.* was not copied")

# photos on request, keys never
z2 = os.path.join(T, "pack_photos.zip")
pkg.build_package(proot, z2, pqgz, layers, include_field=True)
with zipfile.ZipFile(z2) as z:
    names2 = [n.lower() for n in z.namelist()]
check(any(n.endswith("img1.jpg") for n in names2) and any(n.endswith("field_photos.gpkg") for n in names2)
      and any(n.endswith("photos.jsonl") for n in names2), "with the photos option, the photos, layer and log travel")
check(not any(any(bit in n for bit in ("consents", "devices.json", "blocked_devices", "surveyor_keys", ".key",
                                       "drive_archive", "keybackup", "rejected", "copies.jsonl", "mailbox"))
              for n in names2), "…but never a key, consent record or device list")
with zipfile.ZipFile(z2) as z:
    secret = [n for n in z.namelist() if b"SECRET" in z.read(n)]
check(not secret, f"no file of the ZIP contains the private text: {secret}")
out2 = os.path.join(T, "unzipped2")
with zipfile.ZipFile(z2) as z:
    z.extractall(out2)
p3 = QgsProject()
p3.read(os.path.join(out2, "Pack", "Pack.qgz"))
check("Field photos" in {l.name() for l in p3.mapLayers().values()}
      and {l.name(): l for l in p3.mapLayers().values()}["Field photos"].isValid(),
      "with the photos, their layer is in the packaged project and opens")

# cancel: no ZIP, no partial file, the temporary copy removed


class CancelAt(pkg.Progress):
    def __init__(self, stage):
        self.stage, self.stop = stage, False

    def update(self, done, total, text=""):
        if text == self.stage:
            self.stop = True

    def cancelled(self):
        return self.stop


for stage in ("Copying the databases…", "Writing the ZIP…"):
    zc = os.path.join(T, "cancel.zip")
    try:
        pkg.build_package(proot, zc, pqgz, layers, False, CancelAt(stage))
        check(False, f"cancel at '{stage}' raised PackageCancelled")
    except pkg.PackageCancelled:
        check(not os.path.exists(zc) and not os.path.exists(zc + ".part") and leftovers() == temp_before,
              f"cancel at '{stage}': no ZIP, no partial file, no temporary copy")


class Boom(pkg.Progress):
    def update(self, done, total, text=""):
        if text == "Writing the ZIP…" and done > 0:
            raise OSError(28, "No space left on device")


zb = os.path.join(T, "full.zip")
try:
    pkg.build_package(proot, zb, pqgz, layers, False, Boom())
    check(False, "a write error is raised")
except OSError:
    check(not os.path.exists(zb) and not os.path.exists(zb + ".part") and leftovers() == temp_before,
          "a write error (disk full) leaves no partial ZIP and no temporary copy")
zold = os.path.join(T, "keep.zip")
write(zold, "the user's earlier ZIP")
try:
    pkg.build_package(proot, zold, pqgz, layers, False, Boom())
except OSError:
    pass
check(open(zold).read() == "the user's earlier ZIP", "an earlier ZIP of that name survives a failed run")

# ProjectManager.package: asks nothing when given the path, reports, leaves the project alone
plug = Plugin()
mgr = bp.ProjectManager(plug)
z3 = os.path.join(T, "mgr.zip")
out = mgr.package(zip_path=z3, include_field=False, confirm=False)
check(out == z3 and zipfile.is_zipfile(z3) and plug.iface.bar.said[-1][0] == "success", f"package(): {plug.iface.bar.said[-1]}")
check("Field photos" in plug.iface.bar.said[-1][1], "…and says which layers were left out")
check([lyr.source() for lyr in layers] == before["src"], "package(): the layers of the open project are unchanged")
# the zip is asked for before anything is done: a cancelled dialog changes nothing
bp.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
check(mgr.package() is None and sha(pqgz) == before["qgz"], "cancelling the file dialog stops before anything is done")

# the confirmation
dlg = bp.PackageDialog(None, sc, layers, proot, dirty=True, editing=0)
txt = " ".join(dlg.lines())
check("Never included" in txt and "outside raster" in txt and "Field photos" in txt, f"the confirmation lists what travels and what not: {dlg.lines()}")
check(dlg.photos is not None and not dlg.include_photos() and dlg.save_first(),
      "the photos option is off by default; saving first is on when there are unsaved changes")
dlg.photos.setChecked(True)
check(dlg.include_photos() and not any("Left out" in t and "Field photos" in t for t in dlg.lines()),
      "ticking the photos option brings the photo layer back")

# ---- a database that is open and in WAL mode is copied whole ----------------------------------------------------
wal = os.path.join(T, "wal.gpkg")
con = sqlite3.connect(wal)
con.execute("PRAGMA journal_mode=WAL")
con.execute("CREATE TABLE t(a INTEGER)")
con.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(100)])
con.commit()
check(os.path.exists(wal + "-wal") and os.path.getsize(wal + "-wal") > 0, "the test database has an unfolded write-ahead log")
snap = os.path.join(T, "snap", "wal_copy.gpkg")
pkg.snapshot_sqlite(wal, snap)
c2 = sqlite3.connect(snap)
check(c2.execute("SELECT count(*) FROM t").fetchone()[0] == 100 and not os.path.exists(snap + "-wal"),
      "the copy holds all rows and is one single file")
c2.close()
con.close()

# ---- the sweep of stale temporary folders ---------------------------------------------------------------------------
base = os.path.join(T, "sweepbase")
os.makedirs(base)
marks = os.path.join(T, "sweep_marks")         # where the runs of Biruni claim a marker (not the real %APPDATA%)
old, young, other, odd = (os.path.join(base, n) for n in ("biruni_ground_old", "biruni_pdal_young", "mine_old", "biruni_other_old"))
for d in (old, young, other, odd):
    os.makedirs(d)
    write(os.path.join(d, "x.bin"), "x")
past = time.time() - 3 * 86400
for d in (old, other, odd):
    os.utime(d, (past, past))
n_removed = xt.sweep_stale_temp(base=base, marker_dir=marks)
check(n_removed == 1 and not os.path.exists(old) and os.path.exists(young) and os.path.exists(other) and os.path.exists(odd),
      "the sweep removes only old folders with the tools' own prefixes")

# every tool that makes a work folder is in the list, and a name that only starts alike is not touched
tool_prefixes = ["arcpy", "clip", "cut", "dem_drv", "dem_task", "drive", "gb", "gnss", "mapservice", "ocr", "osm", "pack",
                 "photos", "portal", "pubmap", "s2", "scan", "site", "charter"]
check(all(f"biruni_{n}_" in xt.STALE_TEMP_PREFIXES for n in tool_prefixes), "the sweep knows the 19 prefixes added")
base2 = os.path.join(T, "sweepbase2")
os.makedirs(base2)
for n in tool_prefixes:
    os.makedirs(os.path.join(base2, f"biruni_{n}_abc"))
    os.utime(os.path.join(base2, f"biruni_{n}_abc"), (past, past))
for n in ("biruni_other", "biruni_", "biruni", "biruni_oc", "biruni_ocrx_1"):
    os.makedirs(os.path.join(base2, n))
    os.utime(os.path.join(base2, n), (past, past))
check(xt.sweep_stale_temp(base=base2, marker_dir=marks) == len(tool_prefixes), "an old folder of each new prefix goes")
check(sorted(os.listdir(base2)) == sorted(["biruni_other", "biruni_", "biruni", "biruni_oc", "biruni_ocrx_1"]),
      "…and a name that only begins like a prefix stays")

# nothing is swept while another run holds a marker (a second window can have a job older than a day)
import subprocess  # noqa: E402

os.makedirs(os.path.join(base2, "biruni_ocr_job"))
os.utime(os.path.join(base2, "biruni_ocr_job"), (past, past))
holder = subprocess.Popen([sys.executable, "-c", (
    "import sys,os\n"
    "d=os.path.join(sys.argv[1],'instances'); os.makedirs(d,exist_ok=True)\n"
    "f=open(os.path.join(d,'e'*32+'.alive'),'wb'); print('ready',flush=True); sys.stdin.read()"), marks],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
try:
    check(holder.stdout.readline().strip() == "ready", "another run holds a marker")
    check(xt.sweep_stale_temp(base=base2, marker_dir=marks) == 0 and os.path.isdir(os.path.join(base2, "biruni_ocr_job")),
          "the sweep does nothing while a marker is held")
finally:
    holder.kill()
    holder.wait()
    holder.stdin.close()
    holder.stdout.close()
time.sleep(0.2)
check(xt.sweep_stale_temp(base=base2, marker_dir=marks) == 1 and not os.path.exists(os.path.join(base2, "biruni_ocr_job")),
      "…and works again once that run is gone")

print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILED"))
app.exitQgis()
sys.exit(1 if failures else 0)
