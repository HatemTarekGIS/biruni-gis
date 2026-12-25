r"""The faults an independent review found in the merge engine's writing side, each as it was found: undo where row
numbers move, features born in the field copy that are added twice, an undo marked done that was not, undo that does
not restore exactly, and a record that fails after the data was written.

Run:  engine\bin\python-qgis.bat tests\test_merge3_safety.py
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import check, diwan_file, done, edit_copy, section, work  # noqa: E402
from test_merge3_qfield_road import PTS, add, bring, change, field, office, package, project  # noqa: E402

from osgeo import gdal, ogr  # noqa: E402
from qgis.core import QgsDefaultValue, QgsProject  # noqa: E402

from biruni.diwan.store import Diwan  # noqa: E402
from biruni.merge3 import Refused, apply, record  # noqa: E402
from biruni.merge3.model import OURS, THEIRS  # noqa: E402
from biruni.merge3.roads import diwan_road, qfield_road as road  # noqa: E402


def table(lyr, *cols):
    return sorted(tuple(f[c] for c in cols) for f in lyr.getFeatures())


def delete(n):
    def fn(lyr):
        lyr.deleteFeature(next(x for x in lyr.getFeatures() if x["n"] == n).id())
    return fn


def undo(prj, lyr, save=True, answer=None, run=None):
    """Undo the newest run that is not an undo. -> the plan (closed; its notes and undo_items stay)."""
    run = run or next(r for r in record.runs(prj.fileName()) if not r.is_undo)
    if QgsProject.instance().mapLayer(lyr.id()) is None:
        QgsProject.instance().addMapLayer(lyr, False)
    try:
        plan = record.undo_plan(prj.fileName(), run.id, os.path.join(work, "undo"))
        if answer:
            plan.answer(answer)
        road.apply_return(prj, [(lyr.id(), plan)], who="me")
        plan.close()
        if save and lyr.isEditable():
            assert lyr.commitChanges(), lyr.commitErrors()
        return plan
    finally:
        QgsProject.instance().takeMapLayer(lyr)


def state_of(prj, i=-1):
    return [r for r in record.runs(prj.fileName()) if not r.is_undo][i]


# -- finding 1: undo on layers whose row numbers move ----------------------------------------------------------------
def undo_renumbered():
    for ext in ("shp", "geojson", "gpkg"):
        prj, lyr, out = project(f"un{ext}", "Point", PTS[:6], fields="name:string(20)&field=n:integer&field=st:string(10)",
                                values=[[f"P{i}", i, "todo"] for i in range(1, 7)], ext=ext)
        name = f"un{ext}"
        field(out, name, change(3, "st", "done"))
        field(out, name, change(4, "st", "done"))
        field(out, name, change(5, "st", "done"))
        field(out, name, delete(1))
        office(lyr, change(6, "st", "done"))
        bring(prj, out)
        undo(prj, lyr)
        check(table(lyr, "n", "st") == [(1, "todo"), (2, "todo"), (3, "todo"), (4, "todo"), (5, "todo"), (6, "done")],
              f"{ext}: undo puts back exactly what the run changed ({table(lyr, 'n', 'st')})")
        check(bool(state_of(prj).undone), f"{ext}: and the run is undone")


def undo_after_more_work():
    """The row changed since, or rows that look alike: nothing is written for it, and it is said which."""
    prj, lyr, out = project("lost", "Point", PTS[:4], ext="shp")
    field(out, "lost", change(2, "name", "field"))
    field(out, "lost", change(3, "name", "field3"))
    bring(prj, out)
    office(lyr, change(2, "name", "office"), delete(1))
    plan = undo(prj, lyr)
    check(table(lyr, "n", "name") == [(2, "office"), (3, "P3"), (4, "P4")],
          f"the office's row is left alone ({table(lyr, 'n', 'name')})")
    check(any("cannot be told apart" in t for t, _v in plan.notes), f"and named ({plan.notes})")
    run = state_of(prj)
    check(not run.undone and run.partly == 1, "the run is only partly undone")
    office(lyr, change(2, "name", "field"))             # as the run left it: now it can be finished
    undo(prj, lyr)
    check(table(lyr, "n", "name") == [(2, "P2"), (3, "P3"), (4, "P4")] and state_of(prj).undone,
          f"a partly done undo is finished later ({table(lyr, 'n', 'name')})")


def undo_twins():
    """Two features that nothing tells apart: the undo of one of them writes neither."""
    prj, lyr, out = project("twin", "Point", [PTS[0], PTS[1], PTS[1]], ext="shp", values=[["a", 1], ["b", 2], ["b", 3]])
    office(lyr, change(3, "n", 2), change(2, "name", "c"))
    out = _resend(prj, "twin")
    field(out, "twin", change_name("c", "b"))
    bring(prj, out)
    before = table(lyr, "n", "name")
    office(lyr, change_name("a", "z"))
    undo(prj, lyr)
    got = table(lyr, "n", "name")
    check(before == [(1, "a"), (2, "b"), (2, "b")] and got == [(1, "z"), (2, "b"), (2, "b")],
          f"rows that look alike are not guessed between ({before} -> {got})")


def change_name(was, to):
    def fn(lyr):
        f = next(x for x in lyr.getFeatures() if x["name"] == was)
        lyr.changeAttributeValue(f.id(), lyr.fields().indexOf("name"), to)
    return fn


def _resend(prj, name):
    return package(prj, os.path.join(work, name + "_again"))


def old_copies():
    """A copy made before tickets: what was taken in from it is not taken twice."""
    for ext in ("gpkg", "shp"):
        name = f"old{ext}"
        prj, lyr, out = project(name, "Point", PTS[:4], ticketed=False, ext=ext)
        field(out, name, add("POINT(500099 2700000)", name="born", n=50))
        bring(prj, out)
        _again(prj, lyr, out, 50, f"an older package ({ext})")
    p = diwan_file("olddw", ogr.wkbPoint, [("POINT(500000 2700000)", {"n": 1})], (("n", ogr.OFTInteger),))
    c = os.path.join(work, "olddw_copy.gpkg")
    diwan_road.export(p, "t", c)
    from biruni.diwan.store import SIDE

    side = json.load(open(c + SIDE, encoding="utf-8"))
    side.pop("ticket", None)
    json.dump(side, open(c + SIDE, "w", encoding="utf-8"))

    def born(lyr):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("n", 2)
        f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(500099 2700000)"))
        lyr.CreateFeature(f)
    edit_copy(c, born)
    a = _diwan(p, c)
    _diwan(p, c)
    check(_values(p, "n").count(2) == 1, f"an older Diwan copy brought twice ({_values(p, 'n')})")
    _diwan_undo(p, a.run_id)
    _diwan(p, c)
    check(_values(p, "n").count(2) == 1, f"and again after its undo ({_values(p, 'n')})")


def undo_already_back():
    """Nothing left to write: the window can still finish the undo, and the copy offers the feature again."""
    prj, lyr, out = project("gone", "Point", PTS[:4])
    field(out, "gone", add("POINT(500099 2700000)", name="born", n=50))
    bring(prj, out)
    office(lyr, delete(50))
    plan = undo(prj, lyr)
    check(plan.settles and state_of(prj).undone, "an add already removed is settled")
    totals, _o = bring(prj, out)
    check(totals["added"] == 1, "and after the undo it may come again")


# -- finding 4: what was born in the copy is remembered whatever its values became ---------------------------------
def _again(prj, lyr, out, n, label):
    totals, _o = bring(prj, out)
    got = [f["n"] for f in lyr.getFeatures()]
    check(totals["added"] == 0 and got.count(n) == 1, f"{label}: the same copy adds nothing again ({got})")
    check(state_of(prj, -1).counts["add"] == 1, f"{label}: the run counts the add")
    undo(prj, lyr, run=state_of(prj, -1))
    check(n not in [f["n"] for f in lyr.getFeatures()], f"{label}: and its undo removes it")
    bring(prj, out)
    check([f["n"] for f in lyr.getFeatures()].count(n) == 1, f"{label}: after the undo it comes once again")


def born_rounded():
    prj, lyr, out = project("sh", "Point", PTS[:4], fields="name:string(20)&field=n:integer&field=r:double(10,3)",
                            values=[[f"P{i}", i, 1.5] for i in range(1, 5)], ext="shp")
    field(out, "sh", add("POINT(500099 2700000)", name="born", n=50, r=12.3456))
    field(out, "sh", change(2, "r", 7.77777))
    bring(prj, out)
    _again(prj, lyr, out, 50, "a real the Shapefile rounds")


def born_default_on_update():
    prj, lyr, out = project("df", "Point", PTS[:4], fields="name:string(40)&field=n:integer&field=stamp:string(40)",
                            values=[[f"P{i}", i, ""] for i in range(1, 5)])
    lyr.setDefaultValueDefinition(lyr.fields().indexOf("stamp"),
                                  QgsDefaultValue("format_date(now(),'yyyy-MM-dd hh:mm:ss.zzz')", True))
    field(out, "df", add("POINT(500099 2700000)", name="born", n=50, stamp="field"))
    bring(prj, out)
    _again(prj, lyr, out, 50, "a last-edited column")


def born_corrected():
    for ext in ("gpkg", "shp"):
        name = f"fix{ext}"
        prj, lyr, out = project(name, "Point", PTS[:4], ext=ext)
        field(out, name, delete(1))
        field(out, name, add("POINT(500099 2700000)", name="born", n=50))
        bring(prj, out, save=False)
        f = next(x for x in lyr.getFeatures() if x["n"] == 50)
        lyr.changeAttributeValue(f.id(), lyr.fields().indexOf("name"), "born (checked)")
        assert lyr.commitChanges(), lyr.commitErrors()
        _again(prj, lyr, out, 50, f"{ext}: corrected before Save")


def born_discarded():
    prj, lyr, out = project("disc", "Point", PTS[:4], ext="shp")
    field(out, "disc", add("POINT(500099 2700000)", name="born", n=50))
    bring(prj, out, save=False)
    lyr.rollBack()
    check(not record.runs(prj.fileName()) and not glob.glob(os.path.join(work, "disc", ".sent", "*.journal")),
          "discarded: nothing is recorded and no journal stays")
    totals, _o = bring(prj, out)
    check(totals["added"] == 1, "after discard it comes again")


# -- finding 6: the same copy twice before Save ----------------------------------------------------------------------
def twice_before_save():
    prj, lyr, out = project("tw", "Point", PTS[:4])
    field(out, "tw", add("POINT(500099 2700000)", name="born", n=50))
    bring(prj, out, save=False)
    try:
        bring(prj, out, save=False)
        check(False, "a second return before Save is refused")
    except Refused:
        check(True, "a second return before Save is refused")
    lyr.undoStack().undo()
    totals, _o = bring(prj, out, save=False)
    check(totals["added"] == 1, "after Undo of the edit it may come again")
    assert lyr.commitChanges()
    check([f["n"] for f in lyr.getFeatures()].count(50) == 1 and len(record.runs(prj.fileName())) == 1,
          "once, with one run")


# -- finding 5: an undo that did nothing ------------------------------------------------------------------------------
def undo_kept():
    p = diwan_file("up", ogr.wkbPoint, [(f"POINT({500000 + i} 2700000)", {"n": i, "owner": f"o{i}"}) for i in range(5)],
                   (("n", ogr.OFTInteger), ("owner", ogr.OFTString)))
    c = os.path.join(work, "up_copy.gpkg")
    diwan_road.export(p, "t", c)

    def born(lyr):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("n", 99)
        f.SetField("owner", "new")
        f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(500099 2700000)"))
        lyr.CreateFeature(f)
    edit_copy(c, born)
    a = _diwan(p, c)

    def later(lyr):
        for f in lyr:
            if f.GetField("n") == 99:
                f.SetField("owner", "checked")
                lyr.SetFeature(f)
    edit_copy(p, later)
    with Diwan(p) as d:
        d.reconcile("t", "office", "biruni")
    _diwan_undo(p, a.run_id, OURS)
    run = next(r for r in record.runs(p) if r.id == a.run_id)
    check(not run.undone, "nothing was taken back: the run is not marked undone")
    _diwan(p, c)
    check(_values(p, "n").count(99) == 1, "and the copy does not add it a second time")
    _diwan_undo(p, a.run_id, THEIRS)
    check(99 not in _values(p, "n") and next(r for r in record.runs(p) if r.id == a.run_id).undone,
          "the undo is finished later")
    _diwan(p, c)
    check(_values(p, "n").count(99) == 1, "after it, the copy brings the feature again")


def _diwan(p, c):
    plan = diwan_road.plan_return(p, "t", c, os.path.join(work, "d_spool"))
    a = diwan_road.apply_return(p, "t", plan, "me")
    plan.close()
    return a


def _diwan_undo(p, run_id, answer=None):
    plan = record.undo_plan(p, run_id, os.path.join(work, "d_spool"))
    if answer:
        plan.answer(answer)
        for g in plan.groups():
            plan.answer(answer, like=g.like)
    a = diwan_road.apply_return(p, "t", plan, "me")
    plan.close()
    return plan, a


def _rows(p):
    ds = gdal.OpenEx(p, gdal.OF_VECTOR)
    lyr = ds.GetLayerByName("t")
    names = [lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())]
    return [(f.GetFID(), {n: f.GetField(n) for n in names}) for f in lyr]


def _values(p, column):
    return [a.get(column) for _f, a in _rows(p)]


# -- finding 8: undo restores exactly, and says what it cannot --------------------------------------------------------
def undo_exact():
    def make(name):
        p = diwan_file(name, ogr.wkbPoint,
                       [(f"POINT({500000 + i} 2700000)", {"n": i, "owner": f"o{i}"}) for i in range(8)],
                       (("n", ogr.OFTInteger), ("owner", ogr.OFTString)))
        c = os.path.join(work, name + "_copy.gpkg")
        diwan_road.export(p, "t", c)
        return p, c

    p, c = make("u1")
    before = _rows(p)
    edit_copy(c, lambda lyr: lyr.DeleteFeature(3))
    a = _diwan(p, c)
    _diwan_undo(p, a.run_id)
    check(sorted(_rows(p)) == sorted(before), f"a deleted feature comes back under its own fid ({_values(p, 'n')})")

    p, c = make("u2")

    def column(lyr):
        lyr.CreateField(ogr.FieldDefn("remark", ogr.OFTString))
        for f in lyr:
            if f.GetField("n") == 1:
                f.SetField("remark", "x")
                f.SetField("owner", "new")
                lyr.SetFeature(f)
    edit_copy(c, column)
    plan = diwan_road.plan_return(p, "t", c, os.path.join(work, "d_spool"))
    for g in plan.groups():
        plan.answer(THEIRS, like=g.like)
    a = diwan_road.apply_return(p, "t", plan, "me")
    plan.close()
    plan, _a = _diwan_undo(p, a.run_id)
    check(set(_values(p, "remark")) == {None} and "o1" in _values(p, "owner"), "the added column is emptied")
    check(any("the column stays" in t for t, _v in plan.notes), f"and said ({plan.notes})")

    p, c = make("u3")

    def owner(lyr):
        for f in lyr:
            if f.GetField("n") == 1:
                f.SetField("owner", "field")
                lyr.SetFeature(f)
    edit_copy(c, owner)
    edit_copy(c, lambda lyr: lyr.DeleteFeature(3))
    a = _diwan(p, c)

    def rename(to, was):
        def fn(lyr):
            lyr.AlterFieldDefn(lyr.GetLayerDefn().GetFieldIndex(was), ogr.FieldDefn(to, ogr.OFTString),
                               ogr.ALTER_NAME_FLAG)
        edit_copy(p, fn)
    rename("holder", "owner")
    plan, _a = _diwan_undo(p, a.run_id)
    run = next(r for r in record.runs(p) if r.id == a.run_id)
    check("field" in _values(p, "holder") and None not in _values(p, "holder") and not run.undone
          and len(plan.notes) == 2, f"a renamed column: left alone and said ({plan.notes})")
    rename("owner", "holder")
    _diwan_undo(p, a.run_id)
    run = next(r for r in record.runs(p) if r.id == a.run_id)
    check(sorted(_values(p, "owner")) == [f"o{i}" for i in range(8)] and run.undone, "renamed back: finished")


# -- finding 9: the record fails after the data is written -------------------------------------------------------------
def record_fails():
    def boom(*_a, **_k):
        raise RuntimeError("database is locked")

    p = diwan_file("cr", ogr.wkbPoint, [(f"POINT({500000 + i} 2700000)", {"n": i}) for i in range(5)],
                   (("n", ogr.OFTInteger),))
    c = os.path.join(work, "cr_copy.gpkg")
    diwan_road.export(p, "t", c)

    def born(lyr):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("n", 99)
        f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(500099 2700000)"))
        lyr.CreateFeature(f)
    edit_copy(c, born)
    real = record.write
    record.write = boom
    try:
        a = _diwan(p, c)
        check(a.warnings and not a.run_id, f"the writer says the record failed ({a.warnings})")
        try:
            _diwan(p, c)
            check(False, "while it cannot be written, the copy is not looked at")
        except Refused:
            check(True, "while it cannot be written, the copy is not looked at")
    finally:
        record.write = real
    _diwan(p, c)
    runs = record.runs(p)
    check(_values(p, "n").count(99) == 1 and [r.counts["add"] for r in runs] == [0, 1],
          f"then it is completed, not duplicated ({_values(p, 'n')})")

    for ext, killed in (("gpkg", False), ("shp", False), ("shp", True)):
        name = f"cr{ext}{int(killed)}"
        prj, lyr, out = project(name, "Point", PTS[:4], fields="name:string(20)&field=n:integer&field=r:double(10,3)",
                                values=[[f"P{i}", i, 1.5] for i in range(1, 5)], ext=ext)
        field(out, name, delete(1))
        field(out, name, add("POINT(500099 2700000)", name="born", n=50, r=2.34567))
        real, told, real_tell = record.write, [], getattr(apply, "tell", None)
        real_job = getattr(apply._Pending, "_job", None)
        apply.tell = told.append
        if killed:          # the program ends after the data, before anything else
            apply._Pending._job = boom
        else:
            record.write = boom
        try:
            bring(prj, out)
        finally:
            record.write, apply._Pending._job = real, real_job
            apply.tell = real_tell
        check(len(told) == 1, f"{name}: the user is told")
        totals, _o = bring(prj, out)
        got = [f["n"] for f in lyr.getFeatures()]
        check(totals["added"] == 0 and got.count(50) == 1, f"{name}: the next return does not duplicate ({got})")
        check(record.runs(prj.fileName())[-1].counts["add"] == 1
              and not glob.glob(os.path.join(work, name, ".sent", "*.journal")), f"{name}: and the run is recorded")


def failed_apply_keeps_backups():
    p = diwan_file("bk", ogr.wkbPoint, [("POINT(500000 2700000)", {"n": 1})], (("n", ogr.OFTInteger),))
    c = os.path.join(work, "bk_copy.gpkg")
    diwan_road.export(p, "t", c)

    def born(lyr):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("n", 2)
        f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(500099 2700000)"))
        lyr.CreateFeature(f)
    edit_copy(c, born)
    from biruni.merge3 import journal

    real = journal.write

    def fail(*_a, **_k):
        raise RuntimeError("Transaction not established")
    journal.write = fail
    try:
        _diwan(p, c)
        check(False, "a failed write is refused")
    except apply.Stale as e:
        check("in use" in e.text, f"a failed write is said in words ({e.text})")
    finally:
        journal.write = real
    check(not glob.glob(os.path.join(work, "bk.before-return-*")) and _values(p, "n") == [1],
          "no backup of it stays, nothing is written")


if __name__ == "__main__":
    for part in (undo_renumbered, undo_after_more_work, undo_twins, undo_already_back, old_copies, born_rounded, born_default_on_update, born_corrected,
                 born_discarded, twice_before_save, undo_kept, undo_exact, record_fails, failed_apply_keeps_backups):
        section(part)
    done()
