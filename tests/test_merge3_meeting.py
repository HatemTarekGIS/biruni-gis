r"""Where the questions that wait meet Undo, the journal, Save and files whose row numbers move.

Run:  engine\bin\python-qgis.bat tests\test_merge3_meeting.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import check, done, section, work, edit_copy, main_rows  # noqa
from test_merge3_waiting import add_point, bring, export, file, later, put, waiting  # noqa: E402
from test_merge3_qfield_road import PTS, bring as qbring, change, field, office, project, rows  # noqa: E402
from test_merge3_waiting_qfield import add_column  # noqa: E402

from qgis.core import QgsProject  # noqa: E402

from biruni.merge3 import Refused, apply, record  # noqa: E402
from biruni.merge3.model import THEIRS  # noqa: E402
from biruni.merge3.roads import diwan_road as road, qfield_road  # noqa: E402


def undo(target, table="t"):
    run = next(r for r in record.runs(target) if not r.undone)
    plan = record.undo_plan(target, run.run_id, work)
    for g in plan.groups():
        plan.answer(THEIRS, like=g.like)
    applied = road.apply_return(target, table, plan, "me")
    plan.close()
    check(not applied.warnings, f"undo warns of nothing {applied.warnings}")


def answered_then_undone():
    p = file("m_undo")
    c = export(p)
    edit_copy(c, put(1, "owner", "field"))
    edit_copy(p, put(1, "owner", "office"))
    bring(p, c)
    later(p, {"FIELD": THEIRS})
    check(main_rows(p)[1]["owner"] == "field" and waiting(p) == 0, "answered later: written")
    undo(p)
    check(main_rows(p)[1]["owner"] == "office" and waiting(p) == 1,
          f"the answer undone: the value is back and the question waits again ({main_rows(p)[1]['owner']}, {waiting(p)})")
    kinds, _a = bring(p, c)
    check(kinds == {"FIELD": 1} and waiting(p) == 1, f"the copy again: asked once ({kinds}, {waiting(p)})")
    later(p, {"FIELD": THEIRS})
    check(main_rows(p)[1]["owner"] == "field" and waiting(p) == 0, "and can be answered again")


def the_return_undone_while_it_waits():
    p = file("m_undo_first")
    c = export(p)
    edit_copy(c, put(1, "owner", "field"))
    edit_copy(c, put(2, "owner", "field two"))
    edit_copy(p, put(1, "owner", "office"))
    bring(p, c)
    check(waiting(p) == 1, "one waits")
    undo(p)
    check(waiting(p) == 0 and main_rows(p)[2]["owner"] == "o2", f"the return undone: nothing of it waits ({waiting(p)})")
    kinds, _a = bring(p, c)
    check(main_rows(p)[2]["owner"] == "field two" and kinds == {"FIELD": 1} and waiting(p) == 1,
          f"the copy again gives it all back ({kinds}, {waiting(p)})")


def a_new_column_taken_then_undone():
    for when in ("at once", "later"):
        p = file("m_col" + when[:2])
        c = export(p)
        edit_copy(c, put(1, "state", "done", create=True))
        if when == "at once":
            bring(p, c, {"NEW_COLUMN": THEIRS})
        else:
            bring(p, c)
            later(p, {"NEW_COLUMN": THEIRS})
        check(main_rows(p)[1]["state"] == "done", f"{when}: the column is taken")
        undo(p)
        check(main_rows(p)[1].get("state") in (None, ""), f"{when}: undone ({main_rows(p)[1]})")
        bring(p, c, {"NEW_COLUMN": THEIRS})
        if waiting(p):
            later(p, {"NEW_COLUMN": THEIRS, "FIELD": THEIRS})
        rows_ = main_rows(p)
        check(rows_[1]["state"] == "done" and waiting(p) == 0 and len(rows_) == 5,
              f"{when}: the copy again brings it back, once ({rows_[1]}, {waiting(p)})")


def a_journal_is_waiting():
    p = file("m_journal")
    c = export(p)
    edit_copy(c, put(1, "owner", "field"))
    edit_copy(c, add_point(50, 600000, owner="born"))
    edit_copy(p, put(1, "owner", "office"))
    real = record.write

    def fail(*a, **k):
        raise OSError("disk full")

    plan = road.plan_return(p, "t", c, work)
    record.write = fail
    try:
        applied = road.apply_return(p, "t", plan, "me")
    finally:
        record.write = real
    plan.close()
    check(bool(applied.warnings) and len(main_rows(p)) == 6, f"the data is in, the notes are not ({applied.warnings})")
    check(record.waiting_count(p) == 0, "nothing is counted before the notes are written")
    road.repair(p, "t")
    check(waiting(p) == 1, f"the repaired run keeps its question ({waiting(p)})")
    later(p, {"FIELD": THEIRS})
    kinds, _a = bring(p, c)
    check(main_rows(p)[1]["owner"] == "field" and len(main_rows(p)) == 6 and not kinds and waiting(p) == 0,
          f"answered after the repair; the copy adds nothing twice ({kinds}, {len(main_rows(p))})")


def a_shapefile_that_renumbers():
    saved, _l, out = project("m_shp", "Point", PTS, ext="shp")
    prj = QgsProject.instance()
    prj.clear()
    assert prj.read(saved.fileName())
    lyr = next(iter(prj.mapLayers().values()))
    field(out, "m_shp", add_column("state", {4: "done"}))
    _t, opened = qbring(prj, out)
    check(opened == 1 and record.waiting_count(prj.fileName()) == 1, f"the new column waits ({opened})")

    def delete_first(layer):
        layer.deleteFeature(next(f.id() for f in layer.getFeatures() if f["n"] == 1))

    office(lyr, delete_first)
    lyr.dataProvider().reloadData()
    plan = record.waiting_plan(prj.fileName(), lyr.id(), "qfield", work)
    kinds = [g.kind for g in plan.groups()]
    for g in plan.groups():
        plan.answer(THEIRS, like=g.like)
    qfield_road.apply_return(prj, [(lyr.id(), plan)], who="me")
    plan.close()
    if lyr.isEditable():
        assert lyr.commitChanges(), lyr.commitErrors()
    have = lyr.fields().indexOf("state") >= 0
    got = {n: (str(f["state"] or "") if have else "no column") for n, f in rows(lyr).items()}
    print(kinds, got, lyr.isEditable(), [f.name() for f in lyr.fields()], flush=True)
    check(kinds == ["NEW_COLUMN"] and got == {2: "", 3: "", 4: "done", 5: "", 6: ""},
          f"answered into the right row after the numbers moved ({kinds}, {got})")
    check(record.waiting_count(prj.fileName()) == 0, "nothing waits")
    totals, opened = qbring(prj, out)
    check(not totals["added"] and not totals["modified"] and not opened and len(rows(lyr)) == 5,
          f"the package again changes nothing and asks nothing ({totals}, {opened})")
    field(out, "m_shp", change(4, "name", "field"))
    totals, opened = qbring(prj, out)
    check(not totals["added"] and rows(lyr)[4]["name"] == "field" and len(rows(lyr)) == 5,
          f"and its row is still known: a later correction comes in ({totals}, {opened})")


def a_save_that_dies_with_a_new_column():
    saved, _l, out = project("m_die", "Point", PTS)
    prj = QgsProject.instance()
    prj.clear()
    assert prj.read(saved.fileName())
    lyr = next(iter(prj.mapLayers().values()))
    field(out, "m_die", add_column("remark", {1: "first"}))
    field(out, "m_die", change(2, "name", "two"))

    def yes(plan):
        for g in plan.groups():
            if g.kind == "NEW_COLUMN":
                plan.answer(THEIRS, like=g.like)

    real = apply._Pending._saved
    apply._Pending._saved = lambda self: self._drop()      # the program ends: the data is in, no note is written
    try:
        qbring(prj, out, yes)
    finally:
        apply._Pending._saved = real
    check(rows(lyr)[1]["remark"] == "first" and not record.runs(prj.fileName()),
          "the data is saved and the run is not recorded yet")
    check(qfield_road.repair(prj, lyr) == [lyr.id()], "the next start finds what was written")
    check(len(record.runs(prj.fileName())) == 1, "and records it")


def twice_before_save_with_questions():
    saved, _l, out = project("m_twice", "Point", PTS)
    prj = QgsProject.instance()
    prj.clear()
    assert prj.read(saved.fileName())
    lyr = next(iter(prj.mapLayers().values()))
    office(lyr, change(1, "name", "office"))
    field(out, "m_twice", change(1, "name", "field"))
    field(out, "m_twice", change(2, "name", "two"))
    qbring(prj, out, save=False)
    try:
        qbring(prj, out, save=False)
        check(False, "the same package before Save is refused")
    except Refused:
        check(True, "the same package before Save is refused")
    assert lyr.commitChanges(), lyr.commitErrors()
    check(record.waiting_count(prj.fileName()) == 1, f"one waits, once ({record.waiting_count(prj.fileName())})")
    _t, opened = qbring(prj, out)
    check(opened == 1 and record.waiting_count(prj.fileName()) == 1, "after Save: asked again, counted once")


for part in (answered_then_undone, the_return_undone_while_it_waits, a_new_column_taken_then_undone,
             a_journal_is_waiting, a_shapefile_that_renumbers, twice_before_save_with_questions,
             a_save_that_dies_with_a_new_column):
    section(part)
done()
