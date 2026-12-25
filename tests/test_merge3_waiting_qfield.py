r"""The QField road after a first return: a question left for later is answered from the record into the edit
session, a column added in the field is followed and can wait, a pasted feature is a feature of its own.

Run:  engine\bin\python-qgis.bat tests\test_merge3_waiting_qfield.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import check, done, section, work  # noqa
from test_merge3_qfield_road import PTS, bring, change, field, office, project, rows  # noqa: E402

from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QMetaType  # noqa: E402

from biruni.merge3 import Refused, record  # noqa: E402
from biruni.merge3.model import OURS, THEIRS  # noqa: E402
from biruni.merge3.roads import qfield_road as road  # noqa: E402


def opened_project(name):
    """The project open in the program, as the record window finds its layers there."""
    saved, _lyr, out = project(name, "Point", PTS)
    prj = QgsProject.instance()
    prj.clear()
    assert prj.read(saved.fileName())
    return prj, next(iter(prj.mapLayers().values())), out


def waiting(prj):
    return record.waiting_count(prj.fileName())


def later(prj, lyr, answers, save=True):
    """Answer the waiting questions from the record. -> [(kind, field, ours, theirs)] that were asked."""
    plan = record.waiting_plan(prj.fileName(), lyr.id(), "qfield", work)
    asked = []
    for g in plan.groups():
        for r in plan.rows(g.like, 0, 50):
            asked.append((r.kind, r.field, r.ours, r.theirs))
        choice = answers.get(g.kind)
        if choice:
            plan.answer(choice, like=g.like)
    road.apply_return(prj, [(lyr.id(), plan)], who="me")
    plan.close()
    if save and lyr.isEditable():
        assert lyr.commitChanges(), lyr.commitErrors()
    return asked


def a_value_that_waits():
    prj, lyr, out = opened_project("qw_value")
    office(lyr, change(1, "name", "office"), change(2, "name", "office2"))
    field(out, "qw_value", change(1, "name", "field"))
    field(out, "qw_value", change(2, "name", "field2"))
    _t, opened = bring(prj, out)
    check(opened == 2 and waiting(prj) == 2, f"both left for later wait ({opened}, {waiting(prj)})")
    check([(t, r, n) for t, r, n in record.waiting_tables(prj.fileName())] == [(lyr.id(), "qfield", 2)],
          f"under their layer ({record.waiting_tables(prj.fileName())})")
    _t, opened = bring(prj, out)
    check(opened == 2 and waiting(prj) == 2, f"the package again: asked again, counted once ({opened}, {waiting(prj)})")
    office(lyr, change(1, "name", "office again"))
    asked = later(prj, lyr, {})
    check(("FIELD", "name", "office again", "field") in asked and waiting(prj) == 2,
          f"asked again with the value the file holds now ({asked})")
    later(prj, lyr, {"FIELD": THEIRS})
    got = rows(lyr)
    check(got[1]["name"] == "field" and got[2]["name"] == "field2" and waiting(prj) == 0,
          f"answered from the record, into the file ({got[1]['name']}, {got[2]['name']}, {waiting(prj)})")
    totals, opened = bring(prj, out)
    check(opened == 0 and not totals["modified"] and not totals["added"], f"and the package adds nothing ({totals})")
    office(lyr, change(1, "name", "after"))
    field(out, "qw_value", change(1, "name", "field, day 3"))
    _t, opened = bring(prj, out)
    check(opened == 1 and waiting(prj) == 1, "a later correction of an answered value is a new question")


def unsaved_edits_first():
    prj, lyr, out = opened_project("qw_pending")
    office(lyr, change(1, "name", "office"))
    field(out, "qw_pending", change(1, "name", "field"))
    bring(prj, out)
    field(out, "qw_pending", change(2, "name", "other"))
    bring(prj, out, save=False)
    try:
        record.waiting_plan(prj.fileName(), lyr.id(), "qfield", work)
        check(False, "a layer with a return not saved yet refuses")
    except Refused:
        check(True, "a layer with a return not saved yet refuses")
    assert lyr.commitChanges(), lyr.commitErrors()
    later(prj, lyr, {"FIELD": THEIRS}, save=False)
    check(rows(lyr)[1]["name"] == "field" and lyr.isModified() and waiting(prj) == 1,
          "answered into the edit session: it waits until the layer is saved")
    lyr.rollBack()
    check(waiting(prj) == 1 and rows(lyr)[1]["name"] == "office", "discarded: the question still waits")
    later(prj, lyr, {"FIELD": THEIRS})
    check(waiting(prj) == 0 and rows(lyr)[1]["name"] == "field", "saved: decided")


def add_column(name, values):
    def fn(lyr):
        assert lyr.addAttribute(QgsField(name, QMetaType.Type.QString, "string", 30))
        lyr.updateFields()
        for f in list(lyr.getFeatures()):
            if f["n"] in values:
                lyr.changeAttributeValue(f.id(), lyr.fields().indexOf(name), values[f["n"]])
    return fn


def a_column_added_in_the_field():
    prj, lyr, out = opened_project("qw_column")
    field(out, "qw_column", add_column("state", {1: "done", 2: "open"}))
    _t, opened = bring(prj, out)
    check(opened == 1 and waiting(prj) == 1 and lyr.fields().indexOf("state") < 0,
          f"the new column waits ({opened}, {waiting(prj)})")
    later(prj, lyr, {"NEW_COLUMN": THEIRS})
    got = rows(lyr)
    check(lyr.fields().indexOf("state") >= 0 and got[1]["state"] == "done" and got[2]["state"] == "open"
          and waiting(prj) == 0, f"answered: the column and its values ({waiting(prj)})")
    field(out, "qw_column", change(1, "state", "checked"))
    _t, opened = bring(prj, out)
    check(opened == 0 and rows(lyr)[1]["state"] == "checked",
          f"a later correction in the added column comes in ({opened}, {rows(lyr)[1]['state']})")
    office(lyr, change(2, "state", "mine"))
    field(out, "qw_column", change(2, "state", "theirs"))
    _t, opened = bring(prj, out)
    check(opened == 1 and rows(lyr)[2]["state"] == "mine", "changed on both sides: asked")
    later(prj, lyr, {"FIELD": OURS})
    check(waiting(prj) == 0 and rows(lyr)[2]["state"] == "mine", "kept: decided")


def a_pasted_feature():
    prj, lyr, out = opened_project("qw_paste")

    def paste(layer):
        src = next(f for f in layer.getFeatures() if f["n"] == 1)
        f = QgsFeature(layer.fields())
        f.setAttributes(src.attributes())
        f.setAttribute(layer.fields().indexOf("fid"), None)
        f.setGeometry(QgsGeometry.fromWkt("POINT(500099 2700000)"))
        assert layer.addFeature(f)

    field(out, "qw_paste", paste)
    totals, opened = bring(prj, out)
    got = sorted((f["n"], f["name"], round(f.geometry().asPoint().x())) for f in lyr.getFeatures())
    check(totals["added"] == 1 and not totals["modified"] and not totals["deleted"] and not opened
          and len(got) == 7 and (1, "P1", 500000) in got and (1, "P1", 500099) in got,
          f"a pasted feature is added, the original stays ({totals}, {got})")
    field(out, "qw_paste", change(1, "name", "corrected"))
    totals, opened = bring(prj, out)
    check(lyr.featureCount() == 7 and not totals["added"], f"and is not added twice ({totals})")


if __name__ == "__main__":
    for part in (a_value_that_waits, unsaved_edits_first, a_column_added_in_the_field, a_pasted_feature):
        section(part)
    done()
