"""Reset of one row, of a page and of all, with its restore point: after «all» every key that is not a row is as it
was, and undo puts the rows back.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_reset.py
"""
import os
import sys

import settings_c_testlib as lib

base = lib.boot()

from qgis.core import QgsApplication, QgsProject, QgsSettings  # noqa: E402

from biruni.settings_ui import model, office_file, registry, store  # noqa: E402

plug = lib.plugin()
check, done = lib.checker()
OTHER = {"biruni/dashboard/key": "secret", "biruni/team/identity": "me", "biruni/allowed-commands": "a;b",
         "biruni/backup/folder": "D:/x", "proxy/proxy-password": "p", "biruni/lightmode/suggested": "true",
         "biruni/crs/engine-list-not-a-row": "1", "UI/lastProjectDir": "D:/p"}
for key, value in OTHER.items():
    QgsSettings().setValue(key, value)


def rows():
    return [r for r in registry.rows() if r.store is not None and r.is_available() and r.id != "speed.light"]


def values():
    return {r.id: r.store.read().value for r in rows()}


def others():
    q = lib.profile()
    return {k: q.get(k) for k in OTHER}


first = values()
for row in rows():
    new = base if row.kind == model.FOLDER else lib.other_value(row)
    row.store.write(new)
changed = values()
check(changed != first, "the rows were changed")
keys_before = others()

# one row
one = registry.row("files.autosave")
check(office_file.reset([one]) == 1 and one.store.read().value == one.store.default(), "one row")
check(office_file.undo_last() == 1 and one.store.read().value == changed["files.autosave"], "and its undo")

# one page
page = next(p for p in registry.pages() if p.id == "look")
mine = [r for r in rows() if r.page == "look"]
office_file.reset(mine)
check(all(store.same(r.store.read().value, r.store.default()) for r in mine), "a page")
check({k: v for k, v in values().items() if not k.startswith("look.")}
      == {k: v for k, v in changed.items() if not k.startswith("look.")}, "the other pages are left")
office_file.undo_last()
check(values() == changed, f"page undone: {set(map(str, values().items())) ^ set(map(str, changed.items()))}")

# all: the program rows, the project rows only when ticked
program = [r for r in rows() if r.scope == model.PC]
project_before = {r.id: values()[r.id] for r in rows() if r.scope == model.PROJECT}
profile_changed = lib.profile()
n = office_file.reset(program)
check(n > 10, f"all: {n} rows reset")
not_default = [r.id for r in program if not store.same(r.store.read().value, r.store.default())]
check(not not_default, f"every program row is at its default: {not_default}")
check(not any(r.store.changed() for r in program), "nothing counts as changed")
check({k: v for k, v in values().items() if k in project_before} == project_before, "the project rows were not ticked")
check(others() == keys_before, f"every key that is not a row is byte-identical: {others()}")
office_file.undo_last()
check(values() == changed, f"all undone: {set(map(str, values().items())) ^ set(map(str, changed.items()))}")
after = lib.profile()
after.pop(office_file.RESTORE_KEY, None)
check(after == profile_changed, f"and the profile is as it was: {set(after.items()) ^ set(profile_changed.items())}")
check(others() == keys_before, "other keys still")
check(QgsApplication.nullRepresentation() == changed["look.null_word"], "memory follows the undo")

# the project rows, and a restore point of another project leaves this one alone
project_rows = [r for r in rows() if r.scope == model.PROJECT]
office_file.reset(project_rows)
left = [r.id for r in project_rows if not store.same(r.store.read().value, r.store.default())]
# these two have no default on purpose: nobody can say what the system of an open project "should" be
check(set(left) <= {"project.crs", "project.topological"}, f"project rows reset: {left}")
check(all(registry.row(i).store.default() is None for i in left), "only rows without a default are left")
office_file.undo_last()
check(values() == changed, "and undone")
office_file.reset(project_rows)
reset_values = values()
QgsProject.instance().setFileName(os.path.join(base, "another.qgz"))
office_file.undo_last()
check({k: values()[k] for k in project_before} == {k: reset_values[k] for k in project_before},
      "undo does not write one project's values into another")
sys.exit(done())
