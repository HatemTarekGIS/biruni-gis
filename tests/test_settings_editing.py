"""The Settings window's rows for drawing and editing (program side): written, read back in a fresh process, reset; a
new project takes the snapping the rows say; Biruni's own switches reach the module that owns them.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_editing.py
"""
import json
import os
from types import SimpleNamespace

import settings_b_lib as lib

app, PHASE, BASE = lib.start("settings_editing")
import qgis.utils  # noqa: E402
from qgis.core import Qgis, QgsProject, QgsSettings  # noqa: E402

from biruni import autosave, column_keep, edit_crs_guard, edit_journal  # noqa: E402
from biruni.settings_ui import model, pages_editing, registry  # noqa: E402

check = lib.check
STATE = os.path.join(BASE, "state.json")


def pc_rows():
    return [r for r in registry.rows() if r.page == "editing" and r.scope == model.PC and r.kind != model.DOOR]


def new_snapping():
    QgsProject.instance().clear()
    return QgsProject.instance().snappingConfig()


if PHASE == "write":
    before = lib.profile()
    check(registry.check() == [], f"registry.check() is empty: {registry.check()}")
    for r in pc_rows():
        r.store.read(), r.store.default(), r.store.changed()
    check(lib.profile() == before, "reading every row writes nothing")

    # snapping of a new project follows each row
    row = lambda i: registry.row(i).store  # noqa: E731
    row("new.snap").write(True)
    bad = []
    for word, flag, _name, _label in pages_editing.KINDS:
        row("new.snap_type").write(word)
        got = new_snapping().typeFlag()
        if got != Qgis.SnappingTypes(flag) or row("new.snap_type").read().value != word:
            bad.append((word, got))
    check(not bad, f"a new project snaps to each kind offered {bad}")
    for word, unit in (("map", Qgis.MapToolUnit.Project), ("px", Qgis.MapToolUnit.Pixels)):
        row("new.snap_unit").write(word)
        check(new_snapping().units() == unit, f"a new project takes the distance unit {word}")
    row("new.snap_tolerance").write(7.5)
    c = new_snapping()
    check(c.enabled() and c.tolerance() == 7.5, "a new project takes snapping on and the distance")
    row("new.snap").write(False)
    check(not new_snapping().enabled(), "a new project takes snapping off")
    check(row("new.snap").changed(), "snapping off is stored, although it is the engine's own default")
    row("new.snap").reset()
    check(row("new.snap").read().value is True and new_snapping().enabled(), "reset gives Biruni's default: on")

    # the running edit journal hears of its switch
    journal = edit_journal.EditJournal(os.path.join(BASE, "journal")).install()
    qgis.utils.plugins["biruni"] = SimpleNamespace(autosave=SimpleNamespace(journal=journal))
    check(row("edit.journal").write(False) and journal.on is False and not edit_journal.enabled(),
          "switching the journal off reaches the running journal")
    check(row("edit.journal").write(True) and journal.on is True, "and on again")
    journal.uninstall()
    del qgis.utils.plugins["biruni"]

    picks = {"new.snap": False, "new.snap_type": "segment", "new.snap_tolerance": 9.0, "new.snap_unit": "map",
             "edit.form": False, "edit.reuse": True, "edit.validate": "geos", "edit.crs_warn": False,
             "edit.keep_column": False, "edit.reminder": 0, "edit.journal": False}
    check(set(picks) == {r.id for r in pc_rows()}, "every program row of the page is tried")
    for row_id, value in picks.items():
        row(row_id).reset()
        check(row(row_id).write(value) and row(row_id).changed(), f"{row_id}: {value!r} written")
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(picks, f)

    before = lib.profile()
    for row_id, value in (("new.snap", 1), ("new.snap_type", "vertex_segment"), ("new.snap_type", "Vertex"),
                          ("new.snap_tolerance", float("nan")), ("new.snap_tolerance", -1.0),
                          ("new.snap_unit", "Pixels"), ("edit.validate", 2), ("edit.reminder", -5),
                          ("edit.reminder", 2.5), ("edit.journal", "no")):
        check(not row(row_id).write(value), f"{row_id}: {value!r} refused")
    check(lib.profile() == before, "a refused value writes nothing")
    lib.next_phase(__file__, "read", BASE)

elif PHASE == "read":
    with open(STATE, encoding="utf-8") as f:
        picks = json.load(f)
    for row_id, value in picks.items():
        got = registry.row(row_id).store.read()
        check(got.ok and got.value == value, f"{row_id}: {value!r} in a fresh process ({got.value!r})")
    check(not edit_crs_guard.enabled() and not column_keep.enabled() and autosave.reminder_minutes() == 0
          and not edit_journal.enabled(), "Biruni's own modules read what was written")
    s = QgsSettings()
    check(s.value("digitizing/disable-enter-attribute-values-dialog", type=bool), "the form switch is stored inverted")
    check(int(s.value("digitizing/validate-geometries")) == 2, "the check is stored as the engine's number")
    c = new_snapping()
    check(not c.enabled() and c.typeFlag() == Qgis.SnappingTypes(Qgis.SnappingType.Segment) and c.tolerance() == 9.0
          and c.units() == Qgis.MapToolUnit.Project, "a new project of a fresh process takes them")
    for row_id in picks:
        r = registry.row(row_id)
        r.store.reset()
        check(not r.store.changed() and r.store.read().value == r.store.default(), f"{row_id}: reset")

lib.finish()
