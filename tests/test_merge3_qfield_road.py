r"""The QField road of merge3 on real packages made by share/qfield.py, edited as QField would, brought back into
real layers: per field merge, height, several parts, the hostile manifest, the second return, save and discard,
cancel in the middle of a write, child rows, old packages and photos.

Run:  engine\bin\python-qgis.bat tests\test_merge3_qfield_road.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, section, work, Feedback, srs  # noqa

import glob  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402

from osgeo import ogr  # noqa: E402
from qgis.core import (QgsFeature, QgsGeometry, QgsProject, QgsRelation, QgsRelationContext, QgsVectorFileWriter,  # noqa: E402
                       QgsVectorLayer)

from biruni import merge3  # noqa: E402
from biruni.merge3 import model, record  # noqa: E402
from biruni.merge3.model import OURS, THEIRS  # noqa: E402
from biruni.merge3.roads import qfield_road as road  # noqa: E402
from biruni.share import qfield  # noqa: E402


def project(name, kind, wkts, fields="name:string(20)&field=n:integer", values=None, ticketed=True, ext="gpkg"):
    folder = os.path.join(work, name)
    os.makedirs(folder)
    mem = QgsVectorLayer(f"{kind}?crs=EPSG:32637&field={fields}", "m", "memory")
    for i, w in enumerate(wkts):
        f = QgsFeature(mem.fields())
        f.setGeometry(QgsGeometry.fromWkt(w))
        f.setAttributes(values[i] if values else [f"P{i + 1}", i + 1])
        mem.dataProvider().addFeatures([f])
    path = os.path.join(folder, f"{name}.{ext}")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = {"gpkg": "GPKG", "geojson": "GeoJSON"}.get(ext, "ESRI Shapefile")
    opts.layerName = name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsProject.instance().transformContext(), opts)
    prj = QgsProject()
    lyr = QgsVectorLayer(f"{path}|layername={name}" if ext == "gpkg" else path, name, "ogr")
    prj.addMapLayer(lyr)
    prj.write(os.path.join(folder, name + ".qgz"))
    out = package(prj, folder, ticketed)
    return prj, lyr, out


def package(prj, folder, ticketed=True):
    merge3.set_enabled("qfield", ticketed)       # off: a package as an older version made it
    try:
        out = qfield.package_for_qfield(prj, os.path.join(folder, "out"))
    finally:
        merge3.set_enabled("qfield", True)
    with open(os.path.join(out, qfield.MANIFEST), encoding="utf-8") as fh:
        manifest = json.load(fh)
    check(bool(manifest.get("ticket")) == ticketed, "a ticket is made with the package" if ticketed else
          "the previous way makes no ticket")
    return out


def field_gpkg(out):
    return [p for p in glob.glob(os.path.join(out, "*.gpkg"))][0]


def field(out, table, fn):
    lyr = QgsVectorLayer(f"{field_gpkg(out)}|layername={table}", "f", "ogr")
    lyr.startEditing()
    fn(lyr)
    assert lyr.commitChanges(), lyr.commitErrors()


def change(n, column, value):
    def fn(lyr):
        f = next(x for x in lyr.getFeatures() if x["n"] == n)
        lyr.changeAttributeValue(f.id(), lyr.fields().indexOf(column), value)
    return fn


def move(n, wkt):
    def fn(lyr):
        f = next(x for x in lyr.getFeatures() if x["n"] == n)
        lyr.changeGeometry(f.id(), QgsGeometry.fromWkt(wkt))
    return fn


def add(wkt, **attrs):
    def fn(lyr):
        f = QgsFeature(lyr.fields())
        if wkt:
            f.setGeometry(QgsGeometry.fromWkt(wkt))
        for k, v in attrs.items():
            f[k] = v
        lyr.addFeature(f)
    return fn


def office(lyr, *fns):
    lyr.startEditing()
    for fn in fns:
        fn(lyr)
    assert lyr.commitChanges(), lyr.commitErrors()


def rows(lyr):
    return {f["n"]: f for f in lyr.getFeatures()}


def bring(prj, out, answers=None, save=True):
    plans = road.plan_return(prj, out, work)
    for _lid, p in plans:
        if answers:
            answers(p)
    totals = road.apply_return(prj, plans, who="me")
    opened = sum(p.open() for _l, p in plans)
    plans.close()
    if save:
        for lyr in prj.mapLayers().values():
            if lyr.isEditable():
                assert lyr.commitChanges(), lyr.commitErrors()
    return totals, opened


PTS = [f"POINT({500000 + 10 * i} 2700000)" for i in range(6)]


def per_field():
    prj, lyr, out = project("fields", "Point", PTS)
    plans = road.plan_return(prj, out, work)
    p = plans[0][1]
    check(p.open() == 0 and not p.patch().sets and not p.patch().adds and not p.patch().dels,
          f"an untouched package changes nothing ({p.counts})")
    plans.close()
    office(lyr, change(1, "name", "office"))
    field(out, "fields", change(1, "n", 100))
    field(out, "fields", add("POINT(500099 2700000)", name="born", n=50))
    totals, opened = bring(prj, out)
    got = rows(lyr)
    check(opened == 0 and got[100]["name"] == "office" and 50 in got and totals["added"] == 1,
          f"office changed one field, the field another: both kept ({totals}, {opened})")
    runs = record.runs(prj.fileName())
    check(len(runs) == 1 and runs[0].counts == {**runs[0].counts, "add": 1, "change": 1},
          f"the record is written when saved ({runs[0].counts if runs else None})")
    # second return: two more edits, only they show (G8)
    field(out, "fields", change(2, "name", "day2"))
    field(out, "fields", change(50, "name", "born, day2"))
    plans = road.plan_return(prj, out, work)
    patch = plans[0][1].patch()
    check(len(patch.sets) == 2 and not patch.adds and not patch.dels and plans[0][1].open() == 0,
          f"the second return shows only what is new ({len(patch.sets)}, {len(patch.adds)}, {plans[0][1].open()})")
    plans.close()
    bring(prj, out)
    check(rows(lyr)[50]["name"] == "born, day2" and lyr.featureCount() == 7, "no duplicate of the born feature")


def height():
    prj, lyr, out = project("height", "PointZ", ["POINT Z (500000 2700000 10)"])
    field(out, "height", move(1, "POINT Z (500000 2700000 25)"))
    totals, _o = bring(prj, out)
    check(totals["modified"] == 1 and next(lyr.getFeatures()).geometry().constGet().z() == 25,
          "a height-only edit is applied (G3)")


def parts():
    prj, lyr, out = project("parts", "Point", PTS[:2])
    path = field_gpkg(out)
    ds = ogr.Open(path, 1)
    ds.ExecuteSQL("UPDATE gpkg_geometry_columns SET geometry_type_name='GEOMETRY'")
    table = ds.GetLayerByName("parts")
    f = table.GetNextFeature()
    f.SetGeometry(ogr.CreateGeometryFromWkt("MULTIPOINT((500000 2700000),(500050 2700000))"))
    table.SetFeature(f)
    ds = table = None
    plans = road.plan_return(prj, out, work)
    p = plans[0][1]
    check([g.kind for g in p.groups()] == ["PARTS"] and not p.patch().sets,
          f"several parts for a single-part layer is a question (G4) ({[g.kind for g in p.groups()]})")
    plans.close()


def manifest():
    prj, lyr, out = project("hostile", "Point", PTS[:2])
    shutil.copy(field_gpkg(out), os.path.join(os.path.dirname(out), "elsewhere.gpkg"))
    man = os.path.join(out, qfield.MANIFEST)
    data = json.load(open(man, encoding="utf-8"))
    data["gpkg"] = "..\\elsewhere.gpkg"
    entry = next(iter(data["layers"].values()))
    entry["table"] = "other"
    entry["features"] = {}
    json.dump(data, open(man, "w", encoding="utf-8"))
    plans = road.plan_return(prj, out, work)
    check(plans[0][1].open() == 0 and not plans[0][1].patch().dels,
          "with a ticket the names in the package's list are not used (G1)")
    plans.close()
    del data["ticket"]
    json.dump(data, open(man, "w", encoding="utf-8"))
    for bad in ({"gpkg": "..\\elsewhere.gpkg"}, {"gpkg": "C:\\x.gpkg"}, {"gpkg": "a|b.gpkg"}):
        json.dump({**data, **bad}, open(man, "w", encoding="utf-8"))
        try:
            road.plan_return(prj, out, work)
            check(False, f"refused {bad}")
        except merge3.Refused:
            check(True, f"refused {bad}")
    entry["table"] = "x|layername=y"
    data["gpkg"] = os.path.basename(field_gpkg(out))
    json.dump(data, open(man, "w", encoding="utf-8"))
    try:
        road.plan_return(prj, out, work)
        check(False, "a table name with | is refused")
    except merge3.Refused:
        check(True, "a table name with | is refused")


def saving():
    prj, lyr, out = project("saving", "Point", PTS)
    field(out, "saving", change(2, "name", "x"))
    field(out, "saving", add("POINT(500099 2700000)", name="born", n=50))
    bring(prj, out, save=False)
    lyr.rollBack()
    check(not record.runs(prj.fileName()), "discarded: nothing is recorded")
    plans = road.plan_return(prj, out, work)
    patch = plans[0][1].patch()
    check(len(patch.sets) == 1 and len(patch.adds) == 1, "and the package can be brought back again")
    road.apply_return(prj, plans, who="me")
    plans.close()
    lyr.undoStack().undo()                      # the user undoes the whole command, then saves
    lyr.commitChanges()
    plans = road.plan_return(prj, out, work)
    patch = plans[0][1].patch()
    check(len(patch.sets) == 1 and len(patch.adds) == 1, "undone before Save: still offered, nothing was lost")
    plans.close()


def cancel():
    n = 4500
    prj, lyr, out = project("cancel", "Point", [f"POINT({500000 + i} 2700000)" for i in range(n)],
                            values=[[f"P{i}", i] for i in range(n)])

    def every(layer):
        for f in layer.getFeatures():
            layer.changeAttributeValue(f.id(), layer.fields().indexOf("name"), "z")
            layer.changeGeometry(f.id(), QgsGeometry.fromWkt(f"POINT({f.geometry().asPoint().x()} 2700005)"))

    field(out, "cancel", every)

    def digest():
        return sorted((f.id(), f["name"], f.geometry().asWkt()) for f in lyr.getFeatures())

    before = digest()
    plans = road.plan_return(prj, out, work)
    try:
        road.apply_return(prj, plans, Feedback(cancel_after=3), who="me")     # in the middle of the write
        check(False, "cancel in the middle of a sliced write")
    except merge3.Cancelled:
        check(digest() == before and not lyr.isEditable(),
              "cancel in the middle of a sliced write restores every value and shape (proof 11)")
    lyr.startEditing()
    lyr.changeAttributeValue(1, lyr.fields().indexOf("n"), -5)          # an edit of the user's own
    before = digest()
    plans.close()
    plans = road.plan_return(prj, out, work)     # compared again: it sees the user's edit
    fb = Feedback(cancel_after=3)
    try:
        road.apply_return(prj, plans, fb, who="me")
        check(False, "cancel with an edit already open")
    except merge3.Cancelled:
        check(digest() == before and lyr.isEditable(), "cancel keeps the user's own edit and only that")
    lyr.rollBack()
    plans.close()


def shapefile():
    prj, lyr, out = project("shp", "Point", PTS, ext="shp")
    office(lyr, lambda l: l.deleteFeature(0))              # the shapefile renumbers
    field(out, "shp", change(4, "name", "field"))
    field(out, "shp", change(1, "name", "gone here"))
    plans = road.plan_return(prj, out, work)
    p = plans[0][1]
    patch = p.patch()
    check(len(patch.sets) == 1 and not patch.adds and not patch.dels,
          f"a renumbered shapefile: found by its fingerprint ({len(patch.sets)}, {[g.kind for g in p.groups()]})")
    road.apply_return(prj, plans, who="me")
    plans.close()
    lyr.commitChanges()
    check(rows(lyr)[4]["name"] == "field" and rows(lyr)[5]["name"] == "P5", "the right feature was changed")


def children():
    folder = os.path.join(work, "family")
    os.makedirs(folder)
    gpkg = os.path.join(folder, "family.gpkg")
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(gpkg)
    par = ds.CreateLayer("parent", srs(), ogr.wkbPoint)
    par.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    for i in range(2):
        f = ogr.Feature(par.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({500000 + i} 2700000)"))
        f.SetField("name", f"p{i}")
        par.CreateFeature(f)
    ch = ds.CreateLayer("child", None, ogr.wkbNone)
    ch.CreateField(ogr.FieldDefn("parent_fid", ogr.OFTInteger64))
    ds = par = ch = None
    prj = QgsProject()
    parent = QgsVectorLayer(f"{gpkg}|layername=parent", "parent", "ogr")
    child = QgsVectorLayer(f"{gpkg}|layername=child", "child", "ogr")
    prj.addMapLayers([parent, child])
    rel = QgsRelation(QgsRelationContext(prj))
    rel.setReferencedLayer(parent.id())
    rel.setReferencingLayer(child.id())
    rel.addFieldPair("parent_fid", "fid")
    rel.setId("r")
    rel.setName("r")
    prj.relationManager().addRelation(rel)
    check(rel.isValid() or prj.relationManager().relations(), "a relation by row number")
    prj.write(os.path.join(folder, "family.qgz"))
    out = package(prj, folder)
    field(out, "parent", add("POINT(500077 2700000)", name="born parent"))
    born = max(f.id() for f in QgsVectorLayer(f"{field_gpkg(out)}|layername=parent", "x", "ogr").getFeatures())
    field(out, "child", add(None, parent_fid=born))
    office(parent, add("POINT(500555 2700000)", name="office parent"))
    totals, _o = bring(prj, out)
    check(child.featureCount() == 0 and parent.featureCount() == 4,
          f"the child of a parent born in the field is not tied to another feature (G9) ({child.featureCount()})")


def old_package():
    prj, lyr, out = project("old", "Point", PTS, ticketed=False)
    office(lyr, change(1, "name", "office"), change(3, "name", "office3"))
    field(out, "old", change(2, "name", "field2"))
    field(out, "old", change(3, "name", "field3"))
    field(out, "old", change(1, "n", 1))
    plans = road.plan_return(prj, out, work)
    p = plans[0][1]
    patch = p.patch()
    kinds = sorted(g.kind for g in p.groups())
    check([a.a["name"] for _k, _f, _b, a, _c in patch.sets] == ["field2"] and kinds == ["NO_BASE"] and p.open() == 1,
          f"an older package: the field-only change applies, both changed asks ({kinds}, {len(patch.sets)})")
    plans.close()
    prj, lyr, out = project("old2", "Point", PTS, ticketed=False)
    plans = road.plan_return(prj, out, work)
    p = plans[0][1]
    check(p.open() == 0 and not p.patch().sets and not p.patch().dels, f"untouched older package ({p.counts})")
    plans.close()


def photos():
    prj, lyr, out = project("photo", "Point", PTS[:2], fields="name:string(40)&field=n:integer")
    os.makedirs(os.path.join(out, "DCIM"))
    open(os.path.join(out, "DCIM", "a.jpg"), "wb").write(b"jpeg")
    open(os.path.join(out, "evil.exe"), "wb").write(b"no")
    field(out, "photo", change(1, "name", "DCIM/a.jpg"))
    field(out, "photo", change(2, "name", "evil.exe"))
    totals, _o = bring(prj, out)
    folder = os.path.dirname(prj.fileName())
    check(totals["files"] == 1 and os.path.isfile(os.path.join(folder, "DCIM", "a.jpg"))
          and not os.path.exists(os.path.join(folder, "evil.exe")), f"the photo is copied, the program is not ({totals})")


def zipped():
    prj, lyr, out = project("zip", "Point", PTS)
    field(out, "zip", change(2, "name", "zipped"))
    z = shutil.make_archive(os.path.join(work, "zip_back"), "zip", out)
    totals, _o = bring(prj, z)
    check(totals["modified"] == 1 and rows(lyr)[2]["name"] == "zipped", "a ZIP comes back")
    applied = record.runs(prj.fileName())[0]
    plan = record.undo_plan(prj.fileName(), applied.id, work) if False else None
    old = QgsProject.instance()
    old.addMapLayer(lyr, False)
    plan = record.undo_plan(prj.fileName(), applied.id, work)
    check(plan.open() == 0, f"undo of a saved return ({[g.kind for g in plan.groups()]})")
    road.apply_return(prj, [(lyr.id(), plan)], who="me")
    plan.close()
    lyr.commitChanges()
    check(rows(lyr)[2]["name"] == "P2", "undo puts it back")
    old.takeMapLayer(lyr)


if __name__ == "__main__":
    for part in (per_field, height, parts, manifest, saving, cancel, shapefile, children, old_package, photos,
                 zipped):
        section(part)
    done()
