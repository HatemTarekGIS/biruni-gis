r"""Edited copies coming back, and values copied between layers (review 12-24: L22-1..3, L22-7, L22-9, L13-3,
L13-17, L20 D2, L20 D3). Nothing is overwritten or deleted that the user did not see and mean.

Run:  engine\bin\python-qgis.bat tests\test_return_copies.py
"""
import base64
import os
import sqlite3
import sys
import tempfile
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter,  # noqa: E402
                       QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtWidgets import QWidget  # noqa: E402

gdal.UseExceptions()
from biruni.conflate import fields, match, ui  # noqa: E402
from biruni.diwan.store import Diwan, DiwanError, UID_FIELD  # noqa: E402
from biruni.share import qfield  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(fn):
    print(f"-- {fn.__name__}", flush=True)
    try:
        fn()
    except Exception:  # noqa: BLE001 - one broken part must not hide the others
        traceback.print_exc()
        check(False, f"{fn.__name__} raised")


work = tempfile.mkdtemp()


def srs(code):
    s = osr.SpatialReference()
    s.ImportFromEPSG(code)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def diwan_file(name, gtype, wkts, epsg=32637, extra=()):
    path = os.path.join(work, name + ".gpkg")
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    lyr = ds.CreateLayer("t", srs(epsg), gtype)
    lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    for n, t in extra:
        lyr.CreateField(ogr.FieldDefn(n, t))
    for i, w in enumerate(wkts):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(w))
        f.SetField("name", f"n{i}")
        lyr.CreateFeature(f)
    ds = None
    with Diwan(path) as d:
        d.enable()
    return path


def read(path, layer="t"):
    """{fid: (name, iso wkt)}"""
    ds = gdal.OpenEx(path, gdal.OF_VECTOR)
    out = {}
    for f in ds.GetLayerByName(layer):
        g = f.GetGeometryRef()
        out[f.GetFID()] = (f.GetField("name"), g.ExportToIsoWkt() if g is not None else None)
    return out


def exported(path, ext):
    out = os.path.splitext(path)[0] + "_copy" + ext
    with Diwan(path) as d:
        d.export("t", out)
    return out


def edit_copy(copy, fn):
    ds = gdal.OpenEx(copy, gdal.OF_VECTOR | gdal.OF_UPDATE)
    fn(ds.GetLayer(0))
    ds = None


def back(path, copy):
    with Diwan(path) as d:
        return d.bring_back("t", copy)


def set_geom(name, wkt):
    def fn(lyr):
        for f in lyr:
            if f.GetField("name") == name:
                f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
                lyr.SetFeature(f)
    return fn


# ---- L22-1 ---------------------------------------------------------------------------------------------------
def moved_points_and_heights():
    p = diwan_file("points", ogr.wkbPoint25D, ["POINT Z (500000 2700000 10)", "POINT Z (500100 2700000 11)"])
    c = exported(p, ".gpkg")
    edit_copy(c, set_geom("n0", "POINT Z (500700 2700000 10)"))
    edit_copy(c, set_geom("n1", "POINT Z (500100 2700000 25)"))
    got = back(p, c)
    now = read(p)
    check(got["change"] == 2 and "500700" in now[1][1] and now[2][1].endswith("25)"),
          f"a moved point and a height-only edit come back ({got}, {now})")
    p = diwan_file("lines", ogr.wkbLineString25D, ["LINESTRING Z (500000 2700000 1,500100 2700000 2)"])
    for ext in (".shp", ".geojson", ".gpkg"):
        c = exported(p, ext)
        got = back(p, c)
        check(got["same"] == 1 and got["change"] == 0, f"an untouched {ext} copy is unchanged ({got})")
    c = exported(p, ".shp")
    edit_copy(c, set_geom("n0", "LINESTRING Z (500000 2700000 1,500100 2700000 9)"))
    got = back(p, c)
    check(got["change"] == 1 and read(p)[1][1].endswith("9)"), f"a height-only edit of a line comes back ({got})")
    p = diwan_file("measures", ogr.wkbLineStringM, ["LINESTRING M (500000 2700000 1,500100 2700000 2)"])
    c = exported(p, ".gpkg")
    edit_copy(c, set_geom("n0", "LINESTRING M (500000 2700000 1,500100 2700000 7)"))
    got = back(p, c)
    check(got["change"] == 1 and read(p)[1][1].endswith("7)"), f"a measure-only edit comes back ({got})")
    p = diwan_file("holes", ogr.wkbPolygon, [
        "POLYGON((500000 2700000,500100 2700000,500100 2700100,500000 2700100,500000 2700000),"
        "(500010 2700010,500020 2700010,500020 2700020,500010 2700010))"])
    for ext in (".shp", ".geojson", ".gpkg", ".kml"):
        c = exported(p, ext)
        got = back(p, c)
        check(got["same"] == 1 and got["change"] == 0, f"polygon with a hole, {ext}: unchanged ({got})")


# ---- L22-2 ---------------------------------------------------------------------------------------------------
def split_and_copied():
    p = diwan_file("split", ogr.wkbLineString, ["LINESTRING(500000 2700000,500100 2700000)"])
    c = exported(p, ".gpkg")

    def split(lyr):
        f = next(iter(lyr))
        g = f.Clone()
        g.SetFID(-1)
        f.SetGeometry(ogr.CreateGeometryFromWkt("LINESTRING(500000 2700000,500040 2700000)"))
        lyr.SetFeature(f)
        g.SetGeometry(ogr.CreateGeometryFromWkt("LINESTRING(500040 2700000,500100 2700000)"))
        lyr.CreateFeature(g)
    edit_copy(c, split)
    got = back(p, c)
    now = read(p)
    check(len(now) == 2 and got["add"] == 1 and got["change"] == 1,
          f"a split line keeps both parts ({got}, {now})")

    p = diwan_file("copied", ogr.wkbPoint, ["POINT(500000 2700000)"])
    c = exported(p, ".gpkg")

    def copy_first(lyr):
        f = next(iter(lyr))
        g = f.Clone()
        g.SetFID(-1)
        g.SetGeometry(ogr.CreateGeometryFromWkt("POINT(500500 2700000)"))
        lyr.CreateFeature(g)
        orig = f.Clone()               # the copy stands first in the file, the untouched original second
        lyr.DeleteFeature(f.GetFID())
        orig.SetFID(-1)
        lyr.CreateFeature(orig)
    edit_copy(c, copy_first)
    got = back(p, c)
    check(read(p)[1][1] == "POINT (500000 2700000)" and got["add"] == 1 and got["change"] == 0,
          f"the untouched one of two rows keeps the identity ({got}, {read(p)})")


# ---- L22-3 ---------------------------------------------------------------------------------------------------
def other_crs():
    wkt = "POLYGON((500000 2700000,500100 2700000,500100 2700100,500000 2700100,500000 2700000))"
    p = diwan_file("kml", ogr.wkbPolygon, [wkt])
    c = exported(p, ".kml")
    got = back(p, c)
    g = ogr.CreateGeometryFromWkt(read(p)[1][1])
    check(got["change"] == 0 and abs(g.GetEnvelope()[0] - 500000) < 0.01, f"an untouched KML changes nothing ({got})")
    # a really edited KML comes back in metres
    ds = ogr.GetDriverByName("KML").CreateDataSource(os.path.join(work, "moved.kml"))
    lyr = ds.CreateLayer("t", srs(4326), ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    g = ogr.CreateGeometryFromWkt(wkt.replace("500100", "500150"))
    g.Transform(osr.CoordinateTransformation(srs(32637), srs(4326)))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(g)
    f.SetField("name", "added")
    lyr.CreateFeature(f)
    ds = None
    got = back(p, os.path.join(work, "moved.kml"))
    added = [ogr.CreateGeometryFromWkt(w) for n, w in read(p).values() if n == "added"]
    check(len(added) == 1 and abs(added[0].GetEnvelope()[1] - 500150) < 0.01, f"degrees are turned into metres ({got})")

    # a shapefile without a .prj, in degrees: refused
    p = diwan_file("noprj", ogr.wkbPoint, ["POINT(500000 2700000)", "POINT(500100 2700100)"])
    c = os.path.join(work, "noprj_far.shp")
    ds = ogr.GetDriverByName("ESRI Shapefile").CreateDataSource(c)
    lyr = ds.CreateLayer("noprj_far", None, ogr.wkbPoint)
    lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(39.0 24.4)"))
    f.SetField("name", "far")
    lyr.CreateFeature(f)
    ds = None
    before = read(p)
    try:
        back(p, c)
        check(False, "a copy with no coordinate system, far from the data, is refused")
    except DiwanError as e:
        check(read(p) == before, f"a copy with no coordinate system, far from the data, is refused ({e})")


# ---- L22-9, L22-7 --------------------------------------------------------------------------------------------
def table_without_geometry():
    p = diwan_file("nogeom", ogr.wkbPoint, ["POINT(500000 2700000)", "POINT(500100 2700000)"])
    with Diwan(p) as d:
        uids = [d.uid_of("t", 1), d.uid_of("t", 2)]
    c = os.path.join(work, "nogeom.csv")
    with open(c, "w", encoding="utf-8") as fh:
        fh.write(f"name,{UID_FIELD}\nrenamed,{uids[0]}\nn1,{uids[1]}\n")
    got = back(p, c)
    now = read(p)
    check(got["change"] == 1 and now[1] == ("renamed", "POINT (500000 2700000)") and now[2][1],
          f"a table without geometry changes values only ({got}, {now})")


def typed_values():
    """An untouched copy of a table with dates, booleans and binary values changes nothing."""
    p = diwan_file("typed", ogr.wkbPoint, ["POINT(500000 2700000)"],
                   extra=[("day", ogr.OFTDate), ("when", ogr.OFTDateTime), ("pic", ogr.OFTBinary),
                          ("v", ogr.OFTReal)])
    ds = gdal.OpenEx(p, gdal.OF_VECTOR | gdal.OF_UPDATE)
    lyr = ds.GetLayerByName("t")
    f = lyr.GetFeature(1)
    f.SetField("day", "2026/03/04")
    f.SetField("when", "2026/03/04 10:11:12+00")
    f.SetFieldBinaryFromHexString("pic", "00ff10")
    f.SetField("v", 2.5)
    lyr.SetFeature(f)
    lyr = ds = None
    for ext in (".gpkg", ".geojson"):
        c = exported(p, ext)
        with Diwan(p) as d:
            plan = d.plan_bring_back("t", c)
            print("     ", ext, plan.sets)
            got = d.apply_bring_back(plan)
        check(got["change"] == 0 and got["same"] == 1, f"untouched {ext} copy of typed values ({got})")
    pic = sqlite3.connect(p).execute("SELECT pic FROM t").fetchone()[0]
    check(bytes(pic) == b"\x00\xff\x10", f"the binary value is intact ({pic!r})")


# ---- preview, deletions, warning -----------------------------------------------------------------------------
def preview_and_deletions():
    p = diwan_file("part", ogr.wkbPoint, [f"POINT({500000 + i * 10} 2700000)" for i in range(10)])
    c = exported(p, ".gpkg")
    edit_copy(c, lambda lyr: [lyr.DeleteFeature(i) for i in range(3, 11)])
    with Diwan(p) as d:
        plan = d.plan_bring_back("t", c)
        check(plan.counts["delete"] == 8 and plan.partial and len(read(p)) == 10,
              f"the plan counts before writing and sees a part ({plan.counts}, {plan.partial})")
        check(not plan.main_changed, "the main file did not change since the copy")
        got = d.bring_back("t", c)
    check(got["delete"] == 0 and len(read(p)) == 10, f"a part of the data deletes nothing by default ({got})")
    with Diwan(p) as d:
        got = d.bring_back("t", c, delete=True)
    check(got["delete"] == 8 and len(read(p)) == 2, f"deleted when chosen ({got})")
    check(got.get("backup") and len(read(got["backup"])) == 10, "a backup of the file is kept beside it")

    p = diwan_file("later", ogr.wkbPoint, ["POINT(500000 2700000)", "POINT(500100 2700000)"])
    c = exported(p, ".gpkg")
    edit_copy(p, set_geom("n1", "POINT(500200 2700000)"))     # the office works on, in another program
    with Diwan(p) as d:
        plan = d.plan_bring_back("t", c)
        check(plan.main_changed, "a main file changed since the copy is said")
        edit_copy(p, set_geom("n1", "POINT(500300 2700000)"))  # again, while the question is on the screen
        try:
            d.apply_bring_back(plan)
            check(False, "a file changed while the question was open is not written")
        except DiwanError:
            check("500300" in read(p)[2][1], "a file changed while the question was open is not written")


def older_copy_and_question():
    import json

    p = diwan_file("older", ogr.wkbPoint, [f"POINT({500000 + i * 10} 2700000)" for i in range(4)])
    c = exported(p, ".gpkg")
    with open(c + ".diwan.json", encoding="utf-8") as fh:
        side = json.load(fh)
    side.pop("state")                                   # a copy made by the previous version
    with open(c + ".diwan.json", "w", encoding="utf-8") as fh:
        json.dump(side, fh)
    edit_copy(c, lambda lyr: [lyr.DeleteFeature(i) for i in (2, 3)])
    with Diwan(p) as d:
        check(not d.plan_bring_back("t", c).main_changed, "an older copy of an unchanged file: no warning")
    edit_copy(p, set_geom("n0", "POINT(500001 2700000)"))
    with Diwan(p) as d:
        plan = d.plan_bring_back("t", c)
    check(plan.main_changed, "an older copy of a file changed since: said")

    from biruni.diwan import dock as ddock
    from qgis.PyQt.QtCore import QObject, pyqtSignal

    class Iface2(QObject):
        currentLayerChanged = pyqtSignal(object)
        canvas = QgsMapCanvas()

        def mapCanvas(self):  # noqa: N802
            return self.canvas

        def activeLayer(self):  # noqa: N802
            return None

    class Plugin:
        iface = Iface2()

    dock = ddock.DiwanDock(Plugin())
    box, tick = dock.return_question(plan)
    check(tick is not None and not tick.isChecked() and box.defaultButton() is box.go and "2" in box.text(),
          f"the counts are asked first and deleting is off for a part: {box.text()}")
    dock.shutdown()


def panel():
    from qgis.PyQt.QtCore import QByteArray, QObject, pyqtSignal
    from biruni.diwan import dock as ddock

    p = diwan_file("blob", ogr.wkbPoint, ["POINT(500000 2700000)"], extra=[("pic", ogr.OFTBinary)])
    ql = QgsVectorLayer(p + "|layername=t", "t", "ogr")
    QgsProject.instance().addMapLayer(ql)
    i = ql.fields().indexOf("pic")
    ql.startEditing()
    ql.changeAttributeValue(1, i, QByteArray(b"abc"))
    ql.commitChanges()
    with Diwan(p) as d:
        d.reconcile("t")

    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)
        canvas = QgsMapCanvas()

        def mapCanvas(self):  # noqa: N802
            return self.canvas

        def activeLayer(self):  # noqa: N802
            return ql

        def messageBar(self):  # noqa: N802
            class Bar:
                def pushInfo(self, *a):  # noqa: N802
                    pass
                pushSuccess = pushWarning = pushInfo
            return Bar()

    class Plugin:
        iface = Iface()

    ql.startEditing()
    ql.changeAttributeValue(1, i, QByteArray(b"zzz"))
    ql.commitChanges()
    with Diwan(p) as d:
        d.reconcile("t")
    dock = ddock.DiwanDock(Plugin())
    ql.selectByIds([1])
    dock.versions.setCurrentRow(1)
    dock.restore()
    value = ql.getFeature(1).attribute(i)
    check(bytes(value or b"") == b"abc", f"putting a version back keeps a binary value ({value!r})")
    ql.rollBack()
    dock.shutdown()
    QgsProject.instance().removeAllMapLayers()


def big():
    wkts = [f"POLYGON(({x} {y},{x + 8} {y},{x + 8} {y + 8},{x} {y + 8},{x} {y}))"
            for x, y in ((500000 + (i % 200) * 10, 2700000 + (i // 200) * 10) for i in range(20000))]
    p = diwan_file("big", ogr.wkbPolygon, wkts)
    c = exported(p, ".shp")
    t = time.time()
    got = back(p, c)
    took = time.time() - t
    check(got["same"] == 20000 and took < 30, f"20,000 polygons compared in {took:.1f} s ({got['same']})")
    # the identities lost on the way and nothing to tell the features apart but their shapes
    def lose(lyr):
        lyr.ResetReading()
        for f in lyr:
            f.SetFieldNull("name")
            f.SetFieldNull(UID_FIELD)
            lyr.SetFeature(f)
    ds = gdal.OpenEx(p, gdal.OF_VECTOR | gdal.OF_UPDATE)
    ds.ExecuteSQL("UPDATE t SET name = NULL", dialect="SQLITE")
    ds = None
    with Diwan(p) as d:
        d.reconcile("t")
        d.export("t", c)
    edit_copy(c, lose)
    t = time.time()
    with Diwan(p) as d:
        plan = d.plan_bring_back("t", c)
    took = time.time() - t
    check(plan.same == 20000 and not plan.adds and took < 30, f"matched by shape alone in {took:.1f} s ({plan.counts})")


# ---- L13-3, L13-17 -------------------------------------------------------------------------------------------
def shapefile_project(name, n=5, size=10):
    folder = os.path.join(work, name)
    os.makedirs(folder)
    mem = QgsVectorLayer("Point?crs=EPSG:32637&field=name:string(20)", "m", "memory")
    for i in range(n):
        f = QgsFeature(mem.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({500000 + i * size} 2700000)"))
        f.setAttributes([f"P{i + 1}"])
        mem.dataProvider().addFeatures([f])
    shp = os.path.join(folder, "pts.shp")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "ESRI Shapefile"
    opts.fileEncoding = "UTF-8"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, shp, QgsProject.instance().transformContext(), opts)
    prj = QgsProject.instance()
    prj.clear()
    lyr = QgsVectorLayer(shp, "pts", "ogr")
    prj.addMapLayer(lyr)
    prj.write(os.path.join(folder, name + ".qgz"))
    return prj, lyr, qfield.package_for_qfield(prj, folder), shp


def field_edit(folder, delete=(), rename=None):
    g = next(os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".gpkg"))
    fl = QgsVectorLayer(g + "|layername=pts", "f", "ogr")
    by = {f["name"]: f.id() for f in fl.getFeatures()}
    fl.startEditing()
    for n in delete:
        fl.deleteFeature(by[n])
    for old, new in (rename or {}).items():
        fl.changeAttributeValue(by[old], fl.fields().indexOf("name"), new)
    assert fl.commitChanges()


def office_delete(shp, name):
    """The office deletes a feature and the shapefile is packed: the numbers behind it shift."""
    lyr = QgsVectorLayer(shp, "o", "ogr")
    lyr.startEditing()
    lyr.deleteFeature(next(f.id() for f in lyr.getFeatures() if f["name"] == name))
    assert lyr.commitChanges()
    del lyr


def names_of(lyr):
    return sorted(f["name"] for f in lyr.getFeatures())


def shifted_numbers():
    prj, lyr, folder, shp = shapefile_project("shift")
    field_edit(folder, delete=["P4"], rename={"P3": "P3 field"})
    office_delete(shp, "P1")
    lyr.dataProvider().reloadData()
    assert names_of(lyr) == ["P2", "P3", "P4", "P5"], names_of(lyr)
    diff = qfield.compare_field_copy(prj, folder)
    qfield.apply_field_changes(prj, diff, include_conflicts=True, commit=True)
    check(names_of(lyr) == ["P2", "P3 field", "P5"], f"the right features are changed and deleted ({names_of(lyr)})")


def changed_on_both_sides():
    prj, lyr, folder, shp = shapefile_project("both")
    field_edit(folder, delete=["P4"], rename={"P3": "P3 field"})
    office_delete(shp, "P1")
    lyr.dataProvider().reloadData()
    lyr.startEditing()
    for f in list(lyr.getFeatures()):
        if f["name"] in ("P3", "P4"):
            lyr.changeAttributeValue(f.id(), lyr.fields().indexOf("name"), f["name"] + " office")
    lyr.commitChanges()
    diff = qfield.compare_field_copy(prj, folder)
    d = diff.layers[0]
    check(len(d.unsure) == 2 and not d.deleted and not d.modified, f"what is not certain is listed ({d.unsure})")
    check("P4" in " ".join(u["label"] for u in d.unsure), "the list names the features")
    from biruni.share import qfield_dialog

    class Plugin:
        iface = Iface(lyr)
    from biruni import merge3

    merge3.set_enabled("qfield", False)         # the previous way's window
    dlg = qfield_dialog.BringBackDialog(Plugin())
    dlg.path.setText(folder)
    dlg._compare()
    merge3.set_enabled("qfield", True)
    check(dlg.unsure.count() == 2 and not dlg.apply_btn.isEnabled(), "the window lists them and has nothing to apply")
    dlg.done(0)
    qfield.apply_field_changes(prj, diff, include_conflicts=True, commit=True)
    check(names_of(lyr) == ["P2", "P3 office", "P4 office", "P5"], f"nothing is overwritten ({names_of(lyr)})")


def shifted_after_compare():
    prj, lyr, folder, shp = shapefile_project("after")
    field_edit(folder, delete=["P4"])
    diff = qfield.compare_field_copy(prj, folder)
    office_delete(shp, "P1")
    lyr.dataProvider().reloadData()
    qfield.apply_field_changes(prj, diff, commit=True)
    check("P5" in names_of(lyr), f"numbers that moved after the comparison delete nothing else ({names_of(lyr)})")


def applied_zip_remembered():
    prj, lyr, folder, shp = shapefile_project("zip")
    field_edit(folder, rename={"P2": "P2 field"})
    import shutil
    z = shutil.make_archive(folder, "zip", os.path.dirname(folder), os.path.basename(folder))
    diff = qfield.compare_field_copy(prj, z)
    qfield.apply_field_changes(prj, diff, commit=True)
    again = qfield.compare_field_copy(prj, z)
    check(bool(again.already_applied()), "the same ZIP a second time is known")
    tmp = again.folder
    again.close()
    diff.close()
    from qgis.PyQt.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(2500, loop.quit)
    loop.exec()
    check(not os.path.exists(tmp) and os.path.exists(folder), "the extracted folder is removed, the user's is not")


# ---- L20 D2, D3 ----------------------------------------------------------------------------------------------
def parcels(name, owners):
    lyr = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", name, "memory")
    for i, o in enumerate(owners):
        f = QgsFeature(lyr.fields())
        x = 500000 + i * 50
        f.setGeometry(QgsGeometry.fromWkt(
            f"POLYGON(({x} 2700000,{x + 20} 2700000,{x + 20} 2700020,{x} 2700020,{x} 2700000))"))
        f.setAttributes([o])
        lyr.dataProvider().addFeatures([f])
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def owners(lyr):
    return [f["owner"] for f in sorted(lyr.getFeatures(), key=lambda f: f.id())]


def empty_values():
    QgsProject.instance().clear()
    a, b = parcels("A", ["a", "b", "c"]), parcels("B", ["x", None, "  "])
    pairs = [(f, f, 1.0) for f in (1, 2, 3)]
    p = fields.Proposal("owner", "owner", 1.0)
    stats = {}
    n = fields.copy_values(a, b, pairs, [p], stats=stats)
    check(owners(a) == ["x", "b", "c"] and n == 1 and stats["skipped"] == 2,
          f"B's empty values do not erase ({owners(a)})")
    a.rollBack()
    n = fields.copy_values(a, b, pairs, [p], blanks=True)
    check(n == 3 and owners(a)[0] == "x" and fields._null(owners(a)[1]), f"they do when asked ({owners(a)})")
    a.rollBack()


class Iface:
    w = None

    def __init__(self, a):
        self.w, self.a = QWidget(), a

    def mainWindow(self):  # noqa: N802
        return self.w

    def activeLayer(self):  # noqa: N802
        return self.a

    def messageBar(self):  # noqa: N802
        class Bar:
            def pushMessage(self, *a, **k):  # noqa: N802
                pass
        return Bar()


def ticked_dialog(a):
    class Plugin:
        iface = Iface(a)
    dlg = ui.MatchDialog(Plugin())
    dlg.a.setCurrentIndex(dlg.a.findData(a.id()))
    return dlg


def tick_all(dlg):
    for i in range(dlg.tree.topLevelItemCount()):
        dlg.tree.topLevelItem(i).setCheckState(0, ui.Qt.CheckState.Checked)


def the_layers_of_the_run():
    QgsProject.instance().clear()
    a = parcels("A", [f"o{i}" for i in range(8)])
    b = parcels("B", [f"o{i}" for i in range(8)])
    c = parcels("C", [f"keep{i}" for i in range(8)])
    dlg = ticked_dialog(a)
    dlg.b.setCurrentIndex(dlg.b.findData(b.id()))
    dlg.run()
    tick_all(dlg)
    dlg.a.setCurrentIndex(dlg.a.findData(c.id()))
    n = dlg.copy()
    check(n == 0 and owners(c)[0] == "keep0" and not c.isEditable() and not dlg.copy_btn.isEnabled(),
          "another layer chosen after the run receives nothing")

    def fresh():
        dlg = ticked_dialog(a)
        dlg.b.setCurrentIndex(dlg.b.findData(b.id()))
        dlg.run()
        tick_all(dlg)
        return dlg
    dlg = fresh()
    g = a.getFeature(3).geometry()
    g.translate(200, 0)
    a.dataProvider().changeGeometryValues({3: g})
    check(dlg.copy() == 0 and not a.isEditable(), f"a feature moved since the run stops the copy: {dlg.summary.text()}")
    dlg = fresh()
    b.dataProvider().deleteFeatures([2])
    check(dlg.copy() == 0 and not a.isEditable(), "a feature deleted since the run stops the copy")
    dlg = fresh()
    check(dlg.copy() > 0 and a.isEditable(), "an unchanged pair of layers is copied")
    a.rollBack()
    dlg = fresh()
    QgsProject.instance().removeMapLayer(b.id())
    check(dlg.copy() == 0 and not a.isEditable(), "a layer removed since the run stops the copy")
    QgsProject.instance().clear()


for fn in (moved_points_and_heights, split_and_copied, other_crs, table_without_geometry, typed_values,
           preview_and_deletions, older_copy_and_question, panel, big, shifted_numbers, changed_on_both_sides, shifted_after_compare,
           applied_zip_remembered, empty_values, the_layers_of_the_run):
    section(fn)

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
