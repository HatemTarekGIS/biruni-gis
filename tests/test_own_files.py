r"""Biruni removes only its own files (review 12-24: L10-01, L11-03, L17-02, L15-05, L15-09): map service and
portal folders, the parcel delivery ZIP, rename and delete in the Vault.

Run:  engine\bin\python-qgis.bat tests\test_own_files.py
"""
import json
import os
import shutil
import sys
import tempfile
import traceback
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-own-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProcessingContext,  # noqa: E402
                       QgsProcessingFeedback, QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import QFile  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one part must not hide the others
        traceback.print_exc()
        check(False, f"{fn.__name__} stopped: {e!r}")
    QgsProject.instance().removeAllMapLayers()


work = tempfile.mkdtemp(prefix="biruni ملف #")
prj = QgsProject.instance()


def put(path, value="user"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(value)
    return path


def get(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def raises(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return str(e) or type(e).__name__
    return ""


def tree(folder):
    out = {}
    for root, _d, names in os.walk(folder):
        for n in names:
            p = os.path.join(root, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, folder).replace("\\", "/")] = f.read()
    return out


def no_work(folder):
    return not [n for n in os.listdir(folder) if n.startswith(".biruni_tmp_")]


def points(name, n=5):
    lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", name, "memory")
    fs = []
    for i in range(n):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({45 + i * 0.001} 24.66)"))
        f.setAttributes([f"{name} {i}"])
        fs.append(f)
    lyr.dataProvider().addFeatures(fs)
    prj.addMapLayer(lyr)
    return lyr


# ---- L10-01: the map service -----------------------------------------------------------------------------------------
def map_service():
    from biruni.mapservice import core, viewer

    core._TEST_SEED.append(bytes(range(32)))
    a, b = points("wells"), points("pipes")
    opts = {"max_zoom": 6, "signer": "t"}

    d = os.path.join(work, "my project")
    put(os.path.join(d, "data", "survey.csv"))
    put(os.path.join(d, "lib", "tool.py"))
    put(os.path.join(d, "xyz", "notes.txt"))
    put(os.path.join(d, "service.json"), '{"mine": 1}')
    before = tree(d)
    msg = raises(lambda: core.publish([a], d, "t", opts))
    check(bool(msg) and tree(d) == before, "L10-01: a folder with somebody's files is refused, nothing in it changes")
    check("my project" in msg, f"the message names the folder: {msg}")
    sub = os.path.join(d, "map-service")
    core.publish([a], sub, "t", opts)
    check(core.verify(sub)["ok"] and all(get(os.path.join(d, *n.split("/"))) is not None for n in before),
          "a new subfolder of it is accepted")

    out = os.path.join(work, "svc")
    info = core.publish([a, b], out, "t", dict(opts, xyz=True))
    check(core.verify(out)["ok"] and os.path.isfile(os.path.join(out, "data", "pipes.fgb")), "published")
    mine = [put(os.path.join(out, "data", "mine.gpkg")), put(os.path.join(out, "lib", "mine.js")),
            put(os.path.join(out, "ogc", "mine.txt")), put(os.path.join(out, "xyz", "mine.txt")),
            put(os.path.join(out, "mine.docx"))]
    info = core.publish([a], out, "t", opts)
    check(all(get(p) == "user" for p in mine), "republish: the user's own files stay")
    check(not os.path.exists(os.path.join(out, "data", "pipes.fgb"))
          and not os.path.exists(os.path.join(out, "ogc", "collections", "pipes"))
          and not os.path.exists(os.path.join(out, "tiles.json")), "republish: the old service's own files go")
    with open(os.path.join(out, "manifest.json"), encoding="utf-8") as f:
        listed = set(json.load(f)["files"])
    check(not [n for n in listed if "mine" in n] and not [n for n, _s in info["files"] if "mine" in n]
          and core.verify(out)["ok"], "the user's files are not listed as part of the service, and it verifies")
    core.rebase(out, "https://x.example/m")
    with open(os.path.join(out, "manifest.json"), encoding="utf-8") as f:
        listed = set(json.load(f)["files"])
    check(not [n for n in listed if "mine" in n] and core.verify(out)["ok"] and get(mine[2]) == "user",
          "a new address signs the same files again")

    old = tree(out)
    real = viewer.write

    def boom(*_a, **_k):
        raise OSError("disk full")

    viewer.write = boom
    try:
        msg = raises(lambda: core.publish([a, b], out, "t2", opts))
    finally:
        viewer.write = real
    check(bool(msg) and tree(out) == old and no_work(out), "a publish that fails halfway leaves the old service")

    with open(os.path.join(out, "data", "wells.fgb"), "rb"):
        msg = raises(lambda: core.publish([a, b], out, "t2", opts))
    check(bool(msg) and tree(out) == old and no_work(out), "a file held open: the old service stays whole")

    served = QgsVectorLayer(os.path.join(out, "data", "wells.fgb"), "served", "ogr")
    prj.addMapLayer(served)
    msg = raises(lambda: core.publish([a], out, "t", opts))
    check("served" in msg and tree(out) == old, "a file of the service that the map reads is not replaced")
    prj.removeMapLayer(served.id())
    del served

    # a service made by an older version: no list in service.json, signed or not
    for signed in (True, False):
        out = os.path.join(work, f"old-{signed}")
        core.publish([a, b], out, "t", dict(opts, sign=signed, xyz=True))
        with open(os.path.join(out, "service.json"), encoding="utf-8") as f:
            svc = json.load(f)
        svc.pop("files", None)
        put(os.path.join(out, "service.json"), json.dumps(svc, ensure_ascii=False))
        if signed:          # an old manifest also listed whatever else was in the folder
            put(os.path.join(out, "thesis.docx"))
            put(os.path.join(out, "data", "mine.csv"))
            core._sign(out, "t", "t")
        else:
            put(os.path.join(out, "thesis.docx"))
            put(os.path.join(out, "data", "mine.csv"))
        core.publish([a], out, "t", dict(opts, sign=signed))
        check(get(os.path.join(out, "thesis.docx")) == "user" and get(os.path.join(out, "data", "mine.csv")) == "user",
              f"old service (signed={signed}): republished, the user's files stay")
        check(not os.path.exists(os.path.join(out, "data", "pipes.fgb")) and not os.path.exists(
            os.path.join(out, "xyz")) and not os.path.exists(os.path.join(out, "tiles.json"))
            and not os.path.exists(os.path.join(out, "ogc", "collections", "pipes")),
            f"old service (signed={signed}): its own files go")


# ---- L11-03: the portal -----------------------------------------------------------------------------------------------
def portal():
    from biruni.portal import core

    core._TEST_SEED.append(bytes(range(32)))
    home = os.path.join(work, "office portal")
    p = core.Portal.create(home, "n", "o")
    one = p.add_file(data=b"one", name="one.txt")
    two = p.add_file(data=b"two", name="two.txt")

    site = os.path.join(work, "my_site")
    put(os.path.join(site, "items", "survey_2025", "points.csv"))
    put(os.path.join(site, "index.html"), "my page")
    before = tree(site)
    msg = raises(lambda: p.publish(site))
    check(bool(msg) and tree(site) == before, "L11-03: publishing into somebody's folder is refused")

    pages = os.path.join(work, "gh-pages")
    put(os.path.join(pages, ".git", "HEAD"))
    put(os.path.join(pages, "CNAME"))
    p.publish(pages)
    check(core.verify_doc(core.read_doc(pages))["ok"] and get(os.path.join(pages, "CNAME")) == "user",
          "a gh-pages worktree (.git, CNAME) is accepted")

    dest = os.path.join(work, "dest")
    p.publish(dest)
    mine = [put(os.path.join(dest, "items", "survey_2025", "points.csv")), put(os.path.join(dest, "notes.txt")),
            put(os.path.join(dest, "items", one["id"], "my note.txt"))]
    put(os.path.join(home, "private.txt"))
    p.remove_item(two["id"])
    p.publish(dest)
    check(all(get(m) == "user" for m in mine), "republish: the user's files under items stay")
    check(not os.path.exists(os.path.join(dest, "items", two["id"])), "republish: a removed item goes")
    check(not os.path.exists(os.path.join(dest, "private.txt")), "only the portal's own files are copied")
    check(core.verify_doc(core.read_doc(dest))["ok"] and no_work(dest), "the published copy verifies")

    other = core.Portal.create(os.path.join(work, "other portal"), "n2", "o")
    old = tree(dest)
    check(bool(raises(lambda: other.publish(dest))) and tree(dest) == old, "another portal's folder is refused")

    p.add_file(data=b"three", name="three.txt")
    with open(os.path.join(dest, "portal.json"), "rb"):
        msg = raises(lambda: p.publish(dest))
    check(bool(msg) and tree(dest) == old and no_work(dest), "a publish that fails halfway leaves the old copy")

    for name, content in (("index.html", "my page"), ("items/a/b.txt", "user")):
        d = os.path.join(work, "create " + name.split("/")[0])
        put(os.path.join(d, *name.split("/")), content)
        before = tree(d)
        check(bool(raises(lambda: core.Portal.create(d, "n", "o"))) and tree(d) == before,
              f"a new portal never writes over somebody's {name}")


# ---- L17-02: the parcel delivery ZIP ------------------------------------------------------------------------------------
def bundle():
    import processing
    from processing.core.Processing import Processing

    from biruni.algorithms import BiruniProvider

    Processing.initialize()
    provider = BiruniProvider()
    QgsApplication.processingRegistry().addProvider(provider)
    lyr = QgsVectorLayer("Polygon?crs=EPSG:32637&field=parcel_no:string", "p", "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt("POLYGON((500000 2380000,500020 2380000,500020 2380030,500000 2380030,"
                                      "500000 2380000))"))
    f.setAttributes(["11"])
    lyr.dataProvider().addFeatures([f])
    prj.addMapLayer(lyr)
    ctx = QgsProcessingContext()
    ctx.setProject(prj)

    out = os.path.join(work, "Desktop")
    mine = [put(os.path.join(out, "private_salaries.txt")), put(os.path.join(out, "11", "my letter.docx")),
            put(os.path.join(out, "7", "7.pdf"), "an earlier run"), put(os.path.join(out, "Desktop.zip"), "my zip")]

    def run(**more):
        return processing.run("biruni:parcelbundle", dict({"INPUT": lyr, "NUMBER": "parcel_no", "OUTPUT": out},
                                                          **more), context=ctx, feedback=QgsProcessingFeedback())

    res = run()
    with zipfile.ZipFile(res["ZIP"]) as z:
        names = {n.replace("\\", "/") for n in z.namelist()}
    want = {"checks.txt"} | {f"11/11{e}" for e in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".dxf", ".kml", ".pdf",
                                                  ".txt")}
    want |= {f"11/11_points{e}" for e in (".shp", ".shx", ".dbf", ".prj", ".cpg")}
    check(names == want, f"L17-02: the ZIP holds what this run wrote, nothing else: {sorted(names ^ want)}")
    check(all(get(m) is not None for m in mine[:3]), "the other files of the folder stay")
    check(get(os.path.join(out, "Desktop.zip")) == "my zip" and res["ZIP"].endswith("Desktop_2.zip"),
          "somebody's ZIP of that name stays, ours gets a number")
    res = run(PDF=False, DXF=False)
    check(res["ZIP"].endswith("Desktop_2.zip"), "our own ZIP is replaced, not multiplied")
    with zipfile.ZipFile(res["ZIP"]) as z:
        names = {n.replace("\\", "/") for n in z.namelist()}
    check("11/11.shp" in names and "11/11.pdf" not in names and "11/11.dxf" not in names and no_work(out),
          "what an earlier run wrote and this one did not is left out")


# ---- L15-05, L15-09: rename and delete in the Vault ------------------------------------------------------------------
def vault():
    from biruni.vault import scan, usage

    def folder(name, files):
        d = os.path.join(work, name)
        for f in files:
            put(os.path.join(d, f))
        return d

    shp = ["parcels.shp", "parcels.shx", "parcels.dbf", "parcels.prj", "parcels.cpg", "parcels.shp.xml",
           "parcels.qmd", "parcels.crv"]
    tif = ["parcels.tif", "parcels.tfw", "parcels.tif.aux.xml", "parcels.ovr"]
    other = ["parcels.log", "parcels.bak", "parcels.xml", "parcels.tmp", "parcels.gpkg", "parcels.qml"]
    d = folder("v1", shp + tif + other)

    def names(path):
        return sorted(os.path.basename(p) for p in usage.parts_of(path))

    check(names(os.path.join(d, "parcels.tif")) == sorted(tif), f"L15-05: a .tif: {names(os.path.join(d, 'parcels.tif'))}")
    check(names(os.path.join(d, "parcels.shp")) == sorted(shp), f"a .shp: {names(os.path.join(d, 'parcels.shp'))}")
    check(scan.dataset_size(os.path.join(d, "parcels.tif")) == 4 * len(tif), "the size counts the same files")
    usage.delete_dataset(os.path.join(d, "parcels.tif"), trash=False)
    check(sorted(os.listdir(d)) == sorted(shp + other), "deleting the .tif leaves the shapefile and the rest whole")
    usage.rename_dataset(os.path.join(d, "parcels.shp"), "lots")
    check(sorted(os.listdir(d)) == sorted([n.replace("parcels", "lots") for n in shp] + other),
          f"renaming the .shp moves only its own files: {sorted(os.listdir(d))}")

    d = folder("v2", ["a.tif", "a.tfw", "a.prj", "a.jpg", "a.jgw", "a.wld"])
    check(sorted(os.path.basename(p) for p in usage.parts_of(os.path.join(d, "a.tif"))) == ["a.tfw", "a.tif"],
          "a .prj or .wld two pictures share stays")
    d = folder("v3", ["a.tif", "a.tfw", "a.prj"])
    check(len(usage.parts_of(os.path.join(d, "a.tif"))) == 3, "a .prj nobody else can own goes with the .tif")

    d = folder("v4", ["r.shp", "r.shx", "r.dbf"])
    with open(os.path.join(d, "r.shx"), "rb"):
        msg = raises(lambda: usage.rename_dataset(os.path.join(d, "r.shp"), "s"))
    check(bool(msg) and sorted(os.listdir(d)) == ["r.dbf", "r.shp", "r.shx"], "a rename that fails halfway is undone")

    d = folder("v5", ["b.shp", "b.shx", "b.dbf"])
    os.makedirs(os.path.join(d, "g.gdb"))
    put(os.path.join(d, "g.gdb", "x"))
    real = QFile.moveToTrash
    QFile.moveToTrash = staticmethod(lambda *_a: (False, ""))
    try:
        e1 = raises(lambda: usage.delete_dataset(os.path.join(d, "b.shp")))
        e2 = raises(lambda: usage.delete_dataset(os.path.join(d, "g.gdb")))
    finally:
        QFile.moveToTrash = real
    check(bool(e1) and bool(e2) and len(os.listdir(d)) == 4 and get(os.path.join(d, "g.gdb", "x")) == "user",
          "L15-09: no Recycle Bin means nothing is deleted without saying so")
    usage.delete_dataset(os.path.join(d, "g.gdb"), trash=False)
    check(not os.path.exists(os.path.join(d, "g.gdb")), "a permanent delete that was asked for works")


for part in (map_service, portal, bundle, vault):
    section(part)
shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
