r"""Locked files after the review of 12-24: work that arrives late, after a refusal or after the keys changed, is
kept and can be applied; a locked project saves its edits and survives Save As, a second dialog and damage.

Run:  engine\bin\python-qgis.bat tests\test_lock_late_work.py      (headless: QT_QPA_PLATFORM=offscreen)

Files made by 0.5.9 (commit ac05ceb) are made with that code, taken from git, and opened with the present one.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OLD_COMMIT = "ac05ceb"
ADMIN_PW, ALI_PW, SAM_PW = "Desert-Falcon-2026!x", "Ali-Reads-Maps-42", "Sam-Edits-Roads-77"

# ---- the part run with the code of 0.5.9 ---------------------------------------------------------------------------
if len(sys.argv) > 1 and sys.argv[1] == "--old":
    sys.path.insert(0, sys.argv[2])
    sys.path.append(os.path.join(REPO, "app", "python"))
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    app.initQgis()
    from osgeo import ogr

    from biruni.secure import container, gpkg, project_lock

    job, work = sys.argv[3], sys.argv[4]
    out = {}
    if job == "make":
        code = "ABCD-EFGH-JKLM-NPQR-STUV-WXYZ-2345-6789"
        db = os.path.join(work, "old.bgpkg")
        container.create(os.path.join(work, "town.gpkg"), ["Roads"], db, "Boss", ADMIN_PW, code)
        adm = container.LockedFile(db).unlock("Boss", ADMIN_PW)
        lid = adm.layers()[0]["id"]
        adm.add_user("Sam", SAM_PW, rights={lid: "ve"})
        adm.save()
        adm.close()
        s = container.LockedFile(db).unlock("Sam", SAM_PW)
        ml = s.mount()[0]
        ds = ogr.Open(ml.path, 1)
        lyr = ds.GetLayerByName("Roads")
        f = lyr.GetFeature(2)
        f.SetField("name", "old sam")
        lyr.SetFeature(f)
        ds = None
        s.save()
        s.close()
        project_lock.lock(os.path.join(work, "old.qgz"), [os.path.join(work, "town.gpkg")],
                          os.path.join(work, "old.bproj"), ADMIN_PW)
    elif job == "open":  # a file the present code wrote: the old code opens, saves and keeps working
        db = os.path.join(work, "new.bgpkg")
        adm = container.LockedFile(db).unlock("Boss", ADMIN_PW)
        ml = adm.mount()[0]
        out["names"] = names = []
        ds = ogr.Open(ml.path)
        for f in ds.GetLayerByName("Roads"):
            names.append(f.GetField("name"))
        ds = None
        adm.set_expiry(next(u["uid"] for u in adm.users() if u["name"] == "Sam"), "2099-01-01")
        adm.save()
        adm.close()
        s = container.LockedFile(db).unlock("Sam", SAM_PW)
        out["sam"] = [ml.name for ml in s.mount()]
        s.close()
    print("OLD-RESULT " + json.dumps(out), flush=True)
    sys.exit(0)

# ---- the present code ---------------------------------------------------------------------------------------------
sys.path.insert(0, os.path.join(REPO, "app", "plugins"))
sys.path.append(os.path.join(REPO, "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_late_settings_")

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.core import (QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsSettings,  # noqa: E402
                       QgsVectorLayer)

gdal.UseExceptions()

from biruni.secure import container, door, gpkg, project_lock, runtime  # noqa: E402

failures = []
WORK = tempfile.mkdtemp(prefix="biruni_late_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def part(fn):
    print(f"--- {fn.__name__}", flush=True)
    try:
        fn()
    except Exception:  # noqa: BLE001 - one broken part must not hide the others
        traceback.print_exc()
        check(False, f"{fn.__name__} raised")
    finally:
        QgsProject.instance().clear()
        for _ in range(5):
            app.processEvents()


def folder(name):
    d = os.path.join(WORK, name)
    os.makedirs(d, exist_ok=True)
    return d


def make_roads(path, n=5, layer="Roads"):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32638)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    lyr = ds.CreateLayer(layer, srs, ogr.wkbPoint)
    lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    lyr.StartTransaction()
    for i in range(n):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({500000 + i} 2700000)"))
        f.SetField("name", f"road {i + 1}")
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None


def database(d, users, n=5):
    """A locked database with one layer and the given {name: (password, rights)}. -> (path, lid, {name: uid})"""
    src = os.path.join(d, "town.gpkg")
    make_roads(src, n)
    db = os.path.join(d, "town.bgpkg")
    container.create(src, ["Roads"], db, "Boss", ADMIN_PW, "ABCD-EFGH-JKLM-NPQR-STUV-WXYZ-2345-6789")
    adm = container.LockedFile(db).unlock("Boss", ADMIN_PW)
    lid = adm.layers()[0]["id"]
    uids = {name: adm.add_user(name, pw, rights={lid: r}) for name, (pw, r) in users.items()}
    adm.save()
    adm.close()
    return db, lid, uids


def edit(session, fid=None, value="", add=None, delete=None):
    ml = session.mount()[0]
    ds = ogr.Open(ml.path, 1)
    lyr = ds.GetLayerByName("Roads")
    if fid is not None:
        f = lyr.GetFeature(fid)
        f.SetField("name", value)
        lyr.SetFeature(f)
    if add is not None:
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(500100 2700100)"))
        f.SetField("name", add)
        lyr.CreateFeature(f)
    if delete is not None:
        lyr.DeleteFeature(delete)
    ds = None


def names(db, user="Boss", pw=ADMIN_PW):
    s = container.LockedFile(db).unlock(user, pw)
    ml = s.mount()[0]
    ds = ogr.Open(ml.path)
    out = [f.GetField("name") for f in ds.GetLayerByName("Roads")]
    ds = None
    s.close()
    return out


def boss(db, pw=ADMIN_PW):
    return container.LockedFile(db).unlock("Boss", pw)


def applied(rep):
    return sum(r["count"] for r in rep if r["ok"])


# ---- L12-05: refused now, allowed later ------------------------------------------------------------------------------
def refused_then_granted():
    d = folder("l1205")
    db, lid, u = database(d, {"Ali": (ALI_PW, "v")})
    back = os.path.join(d, "ali.bgpkg")
    shutil.copy(db, back)
    s = container.LockedFile(back).unlock("Ali", ALI_PW)
    edit(s, 1, "by ali")
    s.save()
    s.close()
    adm = boss(db)
    rep = adm.merge(back)
    check(applied(rep) == 0 and any(r["reason"] == "no_edit" for r in rep), "a view-only user's change is refused")
    adm.save()
    check(adm.merge(back) == [], "merging it again with nothing changed adds nothing")
    adm.set_rights(u["Ali"], lid, "ve")
    adm.save()
    rep = adm.merge(back)
    check(applied(rep) == 1, f"after the right is granted the same file applies ({rep})")
    adm.save()
    check(adm.merge(back) == [], "and only once")
    adm.close()
    check(names(db)[0] == "by ali", "the change is in the database")


def partly_refused():
    d = folder("partly")
    db, lid, u = database(d, {"Ali": (ALI_PW, "va")})
    back = os.path.join(d, "ali.bgpkg")
    shutil.copy(db, back)
    s = container.LockedFile(back).unlock("Ali", ALI_PW)
    edit(s, 1, "edited", add="new road")
    s.save()
    s.close()
    adm = boss(db)
    rep = adm.merge(back)
    check(applied(rep) == 1, "the add is applied, the edit refused")
    adm.save()
    adm.set_rights(u["Ali"], lid, "vae")
    adm.save()
    rep = adm.merge(back)
    check(applied(rep) == 1 and [r["op"] for r in rep if r["ok"]] == ["edit"], f"only the edit is applied now ({rep})")
    adm.save()
    adm.close()
    got = names(db)
    check(got[0] == "edited" and got.count("new road") == 1, "nothing was applied twice")


def edit_of_a_refused_add():
    """The user's own number of a refused new feature must not be used to change another one."""
    d = folder("waiting")
    db, lid, u = database(d, {"Ali": (ALI_PW, "ve")})
    back = os.path.join(d, "ali.bgpkg")
    shutil.copy(db, back)
    s = container.LockedFile(back).unlock("Ali", ALI_PW)
    edit(s, add="ali new")
    s.save()
    edit(s, 6, "ali new, corrected")
    s.save()
    s.close()
    adm = boss(db)
    edit(adm, add="boss new")             # takes number 6 in the database
    adm.save()
    adm.merge(back)
    adm.save()
    adm.close()
    check("boss new" in names(db) and "ali new, corrected" not in names(db), "another feature is not changed")
    adm = boss(db)
    adm.set_rights(u["Ali"], lid, "vae")
    adm.merge(back)
    adm.save()
    adm.close()
    got = names(db)
    check("ali new, corrected" in got and "boss new" in got, f"both arrive after the right is granted ({got})")


def refused_in_the_shared_file():
    d = folder("shared_refused")
    db, lid, u = database(d, {"Sam": (SAM_PW, "ve")})
    s = container.LockedFile(db).unlock("Sam", SAM_PW)
    adm = boss(db)
    adm.set_rights(u["Sam"], lid, "v")
    adm.save()
    edit(s, 2, "sam's work")
    s.save()
    s.close()
    adm.close()
    adm = boss(db)
    edit(adm, 3, "boss")
    adm.save()                            # merges what it may, refuses the rest
    adm.close()
    adm = boss(db)
    check(adm.pending() == [], "a refused change is not asked about again")
    adm.set_rights(u["Sam"], lid, "ve")
    adm.save()
    check(names(db)[1] == "road 2", "and it is not applied by a plain save")
    rep = adm.merge(db)
    check(applied(rep) == 1, f"the administrator can still apply it by choosing the file ({rep})")
    adm.save()
    adm.close()
    check(names(db)[1] == "sam's work" and not container.LockedFile(db).held, "applied, and no longer held")


# ---- L12-06: keys changed while the user had the file open ----------------------------------------------------------
def rotation_while_open():
    d = folder("rotate")
    db, lid, u = database(d, {"Sam": (SAM_PW, "ve"), "Ali": (ALI_PW, "v")})
    s = container.LockedFile(db).unlock("Sam", SAM_PW)
    edit(s, 1, "before")
    adm = boss(db)
    old_key = adm.keys[lid]
    adm.remove_user(u["Ali"])
    adm.save()
    check(adm.keys[lid] != old_key, "removing a user gives the layer a new key")
    adm.close()
    out = s.save()
    check(out and not out[0].get("reopen"), "Sam is still a user: the change is recorded with the new key")
    edit(s, 2, "after")
    s.save()
    s.close()
    adm = boss(db)
    adm.save()
    rep = adm.read_audit()
    adm.close()
    got = names(db)
    check(got[:2] == ["before", "after"], f"both changes are applied ({got[:2]})")
    check(all(e.get("signed") for e in rep), "the log stays signed")


def old_key_change_set():
    """An older Biruni appends with the old key: the administrator still opens it."""
    d = folder("oldkey")
    db, lid, u = database(d, {"Sam": (SAM_PW, "ve"), "Ali": (ALI_PW, "v")})
    s = container.LockedFile(db).unlock("Sam", SAM_PW)
    adm = boss(db)
    adm.remove_user(u["Ali"])
    adm.save()
    adm.close()
    edit(s, 1, "old key")
    changes = gpkg.diff(s.mounted[lid].base, s.mounted[lid].path, "Roads")
    s._append(b"C", {"type": "changes", "lid": lid, "id": "old-program", "base": 2, "ct": container.crypto.seal_json(
        s.keys[lid], changes, container._aad(s.family, "changes", lid, s.uid))})
    s.close()
    adm = boss(db)
    adm.save()
    adm.close()
    check(names(db)[0] == "old key", "a change sealed with the previous layer key is applied")


def reset_while_open():
    d = folder("reset")
    db, lid, u = database(d, {"Sam": (SAM_PW, "ve")})
    back = os.path.join(d, "sam.bgpkg")
    shutil.copy(db, back)
    s = container.LockedFile(back).unlock("Sam", SAM_PW)
    edit(s, 1, "from the copy")
    s.save()
    s.close()
    s = container.LockedFile(db).unlock("Sam", SAM_PW)
    adm = boss(db)
    adm.reset_password(u["Sam"], "Sam-New-Password-88")
    adm.save()
    adm.close()
    edit(s, 2, "while open")
    out = s.save()
    check(out and out[0].get("reopen"), "Sam is told to open the file again, and the change is stored")
    s.close()
    adm = boss(db)
    adm.save()
    check(names(db)[:2] == ["road 1", "road 2"], "work signed with the old password is not applied by itself")
    rep = adm.merge(db)
    check(applied(rep) == 1, f"the administrator applies it from the database ({rep})")
    rep = adm.merge(back)
    check(applied(rep) == 1, f"and from a copy returned from before the reset ({rep})")
    adm.save()
    adm.close()
    check(names(db, "Sam", "Sam-New-Password-88")[:2] == ["from the copy", "while open"], "both are in the database")


# ---- L12-09: a user saves while the administrator is saving ----------------------------------------------------------
def save_during_save():
    d = folder("race")
    db, lid, u = database(d, {"Sam": (SAM_PW, "ve")})
    s = container.LockedFile(db).unlock("Sam", SAM_PW)
    edit(s, 1, "late")
    adm = boss(db)
    edit(adm, 2, "boss")
    real, done = gpkg.strip_fields, []

    def slow(*a):
        if not done:
            done.append(1)
            s.save()                       # lands while the administrator is encrypting
        return real(*a)

    gpkg.strip_fields = slow
    try:
        adm.save()
    finally:
        gpkg.strip_fields = real
    s.close()
    check(adm.pending() != [], "the change set that arrived meanwhile is still in the file")
    adm.save()
    adm.close()
    check(names(db)[:2] == ["late", "boss"], f"and the next save applies it ({names(db)[:2]})")


def failed_save_keeps_state():
    d = folder("diskfull")
    db, lid, u = database(d, {"Ali": (ALI_PW, "v")})
    adm = boss(db)
    key, version = adm.keys[lid], adm.m["version"]
    adm.remove_user(u["Ali"])
    edit(adm, 1, "kept")
    real = os.replace

    def fail(a, b):
        raise PermissionError(13, "read-only share")

    os.replace = fail
    try:
        try:
            adm.save()
            raised = False
        except OSError:
            raised = True
    finally:
        os.replace = real
    check(raised and adm.keys[lid] == key and adm.m["version"] == version, "a failed save leaves the session as it was")
    check(not [n for n in os.listdir(d) if n.endswith(".part")], "no half file is left behind")
    other = os.path.join(d, "elsewhere.bgpkg")
    adm.save_elsewhere(other)
    adm.close()
    check(names(other)[0] == "kept", "the work can be saved to another file")


def user_saves_elsewhere():
    d = folder("elsewhere")
    db, lid, u = database(d, {"Sam": (SAM_PW, "ve")})
    s = container.LockedFile(db).unlock("Sam", SAM_PW)
    edit(s, 1, "rescued")
    os.remove(db)                          # the share is gone
    try:
        s.save()
        raised = False
    except OSError:
        raised = True
    other = os.path.join(d, "mine.bgpkg")
    out = s.save_elsewhere(other)
    s.close()
    check(raised and out and os.path.exists(other), "a user can write the work beside, from what was opened")
    make_roads(os.path.join(d, "unused.gpkg"))
    check(names(other, "Sam", SAM_PW)[0] == "rescued", "and it holds the change")


def commit_failure_is_reported():
    d = folder("oserr")
    db, lid, u = database(d, {"Sam": (SAM_PW, "ve")})
    s = container.LockedFile(db).unlock("Sam", SAM_PW)
    entry = runtime.attach(None, s)
    lyr = QgsProject.instance().mapLayer(next(iter(entry["layers"])))
    lyr.startEditing()
    lyr.changeAttributeValue(1, lyr.fields().indexOf("name"), "x")
    lyr.commitChanges()
    seen, real_save, real_bar = [], s.save, runtime._save_failed if hasattr(runtime, "_save_failed") else None

    def fail():
        raise PermissionError(13, "denied")

    s.save = fail
    if real_bar:
        runtime._save_failed = lambda *a: seen.append(a)
    try:
        runtime._after_commit(None, lyr)
    except OSError:
        pass
    finally:
        s.save = real_save
        if real_bar:
            runtime._save_failed = real_bar
    check(bool(seen), "a save that fails with a Windows error is reported")


# ---- locked projects ----------------------------------------------------------------------------------------------
def project(d, n=5, name="town"):
    src = os.path.join(d, "data.gpkg")
    make_roads(src, n)
    p = QgsProject()
    p.addMapLayer(QgsVectorLayer(src + "|layername=Roads", "Roads", "ogr"))
    path = os.path.join(d, name + ".qgz")
    p.write(path)
    out = os.path.join(d, name + ".bproj")
    project_lock.lock(path, [src], out, ADMIN_PW)
    return out


def open_live(bproj):
    runtime._connect(None)
    lp = project_lock.LockedProject(bproj, ADMIN_PW)
    project_lock.register(lp)
    assert QgsProject.instance().read(project_lock.uri(bproj))
    return lp, next(iter(QgsProject.instance().mapLayers().values()))


def add_point(lyr, value):
    lyr.startEditing()
    f = QgsFeature(lyr.fields())
    f.setAttribute("name", value)
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500200, 2700700)))
    lyr.addFeature(f)
    assert lyr.commitChanges()


def count(bproj):
    lp = project_lock.LockedProject(bproj, ADMIN_PW)
    ds = ogr.Open(f"{lp.root}/{lp.files[0]}")
    n = ds.GetLayer(0).GetFeatureCount()
    ds = None
    lp.close()
    return n


def edits_are_saved():                      # L13-1
    bproj = project(folder("l131"))
    lp, lyr = open_live(bproj)
    add_point(lyr, "new")
    check(count(bproj) == 6, "Save Edits in a locked project writes the .bproj")


def remove_lock_on_the_open_project():      # L13-7
    d = folder("l137")
    bproj = project(d)
    lp, lyr = open_live(bproj)
    other = project_lock.LockedProject(bproj, ADMIN_PW)
    other.close()
    check(project_lock.get(bproj) is lp and QgsProject.instance().write(), "a second copy leaves the open one alone")
    from biruni.secure import dialogs

    add_point(lyr, "live")
    dlg = dialogs.RemoveLockDialog(bproj)
    dlg.pw.setText(ADMIN_PW)
    dlg.folder.setText(os.path.join(d, "plain"))
    dlg._go()
    ds = ogr.Open(os.path.join(d, "plain", "data.gpkg"))
    n = ds.GetLayer(0).GetFeatureCount()
    ds = None
    check(n == 6 and project_lock.get(bproj) is lp and not lp.closed, "the unlocked copy has the work, still open")


def save_as_keeps_the_data():               # L13-8
    d = folder("l138")
    bproj = project(d)
    lp, lyr = open_live(bproj)
    prj = QgsProject.instance()
    check(prj.write(os.path.join(d, "plain.qgz")), "Save As writes a file")
    for _ in range(5):
        app.processEvents()
    runtime._sweep()
    check(not lp.closed and lyr.isValid() and lyr.featureCount() == 5, "the data is still there afterwards")
    check(project_lock.path_of(prj.fileName()) and prj.isDirty(), "the locked project stays the open one")
    add_point(lyr, "after save as")
    check(count(bproj) == 6, "and keeps being saved")


def unlock_does_not_overwrite():            # L13-24
    d = folder("l1324")
    bproj = project(d)
    out = os.path.join(d, "plain")
    lp = project_lock.LockedProject(bproj, ADMIN_PW)
    lp.unlock_to(out)
    with open(os.path.join(out, "data.gpkg"), "wb") as f:
        f.write(b"edited since")
    try:
        lp.unlock_to(out)
        refused = False
    except project_lock.ProjectLockError as e:
        refused = e.code == "exists"
    with open(os.path.join(out, "data.gpkg"), "rb") as f:
        check(refused and f.read() == b"edited since", "earlier unlocked files are not replaced without a word")
    lp.unlock_to(out, replace=True)
    ds = ogr.Open(os.path.join(out, "data.gpkg"))
    check(ds.GetLayer(0).GetFeatureCount() == 5, "and are replaced when asked")
    ds = None
    lp.close()


def same_names():                           # L13-10
    d = folder("l1310")
    src = os.path.join(d, "prj")
    os.makedirs(src)
    paths = []
    for name, epsg in (("e1", None), ("e2", 4326)):
        e = os.path.join(d, name)
        os.makedirs(e)
        shp = os.path.join(e, "parcels.shp")
        srs = None
        if epsg:
            srs = osr.SpatialReference()
            srs.ImportFromEPSG(epsg)
        ds = ogr.GetDriverByName("ESRI Shapefile").CreateDataSource(shp)
        lyr = ds.CreateLayer("parcels", srs, ogr.wkbPoint)
        lyr.CreateField(ogr.FieldDefn(name, ogr.OFTString))
        ds = None
        with open(os.path.join(e, "parcels.backup.dbf"), "wb") as f:
            f.write(b"not part of it")
        paths.append(shp)
    p = QgsProject()
    for x in paths:
        p.addMapLayer(QgsVectorLayer(x, os.path.basename(os.path.dirname(x)), "ogr"))
    qgz = os.path.join(src, "two.qgz")
    p.write(qgz)
    out = os.path.join(d, "two.bproj")
    arcs = project_lock.lock(qgz, paths, out, ADMIN_PW)
    lp = project_lock.LockedProject(out, ADMIN_PW)
    got = {}
    for stem in ("parcels", "parcels_2"):
        ds = ogr.Open(f"{lp.root}/external/{stem}.shp")
        lyr = ds.GetLayer(0)
        got[lyr.GetLayerDefn().GetFieldDefn(0).GetName()] = lyr.GetSpatialRef() is not None
        ds = None
    lp.close()
    check(got == {"e1": False, "e2": True}, f"each shapefile keeps its own projection ({got})")
    check(not any("backup" in a for a in arcs), "a file that only shares the first word is left out")


def damaged_is_not_wrong_password():        # L13-23
    d = folder("l1323")
    bproj = project(d)
    with open(bproj, "rb") as f:
        data = f.read()

    def code(blob):
        bad = os.path.join(d, "bad.bproj")
        with open(bad, "wb") as f:
            f.write(blob)
        try:
            project_lock.LockedProject(bad, ADMIN_PW).close()
        except project_lock.ProjectLockError as e:
            return e.code
        except Exception as e:  # noqa: BLE001
            return type(e).__name__
        return "opened"

    check(code(data[:-40]) == "damaged", f"a cut file is called damaged ({code(data[:-40])})")
    broken = data[:len(project_lock.MAGIC) + 4] + b"{{{{" + data[len(project_lock.MAGIC) + 8:]
    check(code(broken) == "damaged", f"a broken header is called damaged ({code(broken)})")
    # staying in the current project leaves nothing decrypted in memory
    from biruni import open_project as opener
    from biruni.secure import widgets

    class Iface:
        def mainWindow(self):
            return None

    class Plugin:
        iface = Iface()

    before = set(gdal.ReadDir(gpkg.ROOT) or [])
    real_ask, real_leave = widgets.ask_password, opener.leave_current
    widgets.ask_password, opener.leave_current = lambda *a: ADMIN_PW, lambda iface: False
    try:
        check(runtime.open_project(Plugin(), bproj) is None, "the user stays")
    finally:
        widgets.ask_password, opener.leave_current = real_ask, real_leave
    left = [n for f in set(gdal.ReadDir(gpkg.ROOT) or []) - before for n in (gdal.ReadDirRecursive(f"{gpkg.ROOT}/{f}") or [])]
    check(not left, f"nothing decrypted stays behind ({left})")


def storage_metadata():                     # G5-07
    bproj = project(folder("g507"))
    lp, _ = open_live(bproj)
    st = project_lock.ensure_storage()
    ok, meta = QgsApplication.projectStorageRegistry().projectStorageFromType(project_lock.SCHEME) \
        .readProjectStorageMetadata(project_lock.uri(bproj))
    check(st is not None and ok and meta.name == "town", "the engine's call for the project's details works")


# ---- L13-20 and L12-19 ------------------------------------------------------------------------------------------------
def door_http_error():
    asked = []

    def fetch(url, timeout):
        raise urllib.error.HTTPError(url, 500, "boom", {}, None)

    site = next(iter(door.SITES))
    door.forget()
    v = door.check_door(site + "p/index.html", fetch=fetch, fresh=True)
    check(v["state"] == "unsigned" and v.get("answer") == 500, f"an error answer of the site is not 'offline' ({v})")
    check(not door._cache, "and is not remembered")
    real, door.ask_owner = door.ask_owner, lambda parent, v: asked.append(v) or False
    try:
        check(door.door_ok(None, site + "p/index.html", check=lambda u: v) is False and asked, "the owner is asked")
    finally:
        door.ask_owner = real

    def offline(url, timeout):
        raise urllib.error.URLError("no network")

    door.forget()
    check(door.check_door(site + "p/index.html", fetch=offline, fresh=True)["state"] == "offline", "no network: offline")


def seal_key_is_not_lost():
    from biruni.field_photos import tunnel
    from biruni.seal import core

    s = QgsSettings()
    seed, pub = core.key_pair()
    stored = s.value(core.KEY + "key")
    real = tunnel.unprotect
    tunnel.unprotect = lambda text: ""          # Windows cannot decrypt it just now
    try:
        _, other = core.key_pair()
    finally:
        tunnel.unprotect = real
    check(other != pub and s.value(core.KEY + "key_previous") == stored, "the old key is set aside, not overwritten")
    check(core.key_pair()[1] == pub, "and comes back as soon as it can be read")


# ---- files of 0.5.9 ---------------------------------------------------------------------------------------------------
def old_program(job, d, old):
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--old", old, job, d], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=200)
    line = next((x for x in r.stdout.splitlines() if x.startswith("OLD-RESULT ")), None)
    if line is None:
        print(r.stdout[-2000:], r.stderr[-4000:])
        raise RuntimeError("the old code failed")
    return json.loads(line[11:])


def files_of_059():
    import io
    import tarfile

    d = folder("old")
    old = os.path.join(d, "code")
    git = shutil.which("git") or os.path.join(os.environ.get("ProgramFiles", "C:/Program Files"), "Git", "cmd", "git.exe")
    tar = subprocess.run([git, "-C", REPO, "archive", OLD_COMMIT, "app/plugins/biruni"], capture_output=True,
                         check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        t.extractall(old, filter="data")
    old = os.path.join(old, "app", "plugins")
    make_roads(os.path.join(d, "town.gpkg"))
    p = QgsProject()
    p.addMapLayer(QgsVectorLayer(os.path.join(d, "town.gpkg") + "|layername=Roads", "Roads", "ogr"))
    p.write(os.path.join(d, "old.qgz"))
    old_program("make", d, old)
    lp = project_lock.LockedProject(os.path.join(d, "old.bproj"), ADMIN_PW)
    check(lp.files == ["town.gpkg"], "a locked project of 0.5.9 opens")
    lp.close()
    db = os.path.join(d, "old.bgpkg")
    check(names(db, "Sam", SAM_PW)[1] == "old sam", "a locked database of 0.5.9 opens for its user")
    adm = boss(db)
    adm.save()
    adm.close()
    check(names(db)[1] == "old sam", "its waiting change is applied")
    # the other way: a new file with a held change, opened and saved by 0.5.9
    new = os.path.join(d, "new.bgpkg")
    shutil.copy(db, new)
    s = container.LockedFile(new).unlock("Sam", SAM_PW)
    lid = next(iter(s.keys))
    adm = boss(new)
    adm.set_rights(s.uid, lid, "v")
    adm.save()
    edit(s, 3, "held")
    s.save()
    adm.save()
    adm.set_rights(s.uid, lid, "ve")
    adm.save()
    adm.close()
    s.close()
    check(len(container.LockedFile(new).held) == 1, "the refused change is held in the file")
    out = old_program("open", d, old)
    check(out["sam"] == ["Roads"] and "held" not in out["names"], f"0.5.9 opens it and saves it ({out})")


def twenty_thousand():
    d = folder("big")
    db, lid, u = database(d, {"Ali": (ALI_PW, "v")}, n=20000)
    back = os.path.join(d, "ali.bgpkg")
    shutil.copy(db, back)
    s = container.LockedFile(back).unlock("Ali", ALI_PW)
    ml = s.mount()[0]
    ds = ogr.Open(ml.path, 1)
    lyr = ds.GetLayerByName("Roads")
    lyr.StartTransaction()
    for i in range(1, 20001):
        f = lyr.GetFeature(i)
        f.SetField("name", "all")
        lyr.SetFeature(f)
    lyr.CommitTransaction()
    ds = None
    s.save()
    s.close()
    adm = boss(db)
    t = time.perf_counter()
    adm.merge(back)
    adm.save()
    adm.set_rights(u["Ali"], lid, "ve")
    rep = adm.merge(back)
    adm.save()
    adm.close()
    t = time.perf_counter() - t
    check(applied(rep) == 20000 and t < 60, f"20,000 refused edits, then granted and merged ({t:.1f} s)")


ALL = [refused_then_granted, partly_refused, edit_of_a_refused_add, refused_in_the_shared_file, rotation_while_open,
       old_key_change_set, reset_while_open, save_during_save, failed_save_keeps_state, user_saves_elsewhere,
       commit_failure_is_reported, edits_are_saved, remove_lock_on_the_open_project, save_as_keeps_the_data,
       unlock_does_not_overwrite, same_names, damaged_is_not_wrong_password, storage_metadata, door_http_error,
       seal_key_is_not_lost, files_of_059, twenty_thousand]
for fn in ALL:
    if len(sys.argv) < 2 or fn.__name__ in sys.argv[1:]:
        part(fn)

shutil.rmtree(WORK, ignore_errors=True)
print(f"\n{len(failures)} failure(s)", flush=True)
for f in failures:
    print("  - " + f, flush=True)
os._exit(1 if failures else 0)
