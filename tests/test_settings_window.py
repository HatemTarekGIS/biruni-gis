"""The Settings window, offscreen: every page builds from the registry, a change is written at once and can be undone,
resets and their undo, values that are not understood, a page or a row that fails, the theme switched live, right to
left, and nothing wider than a window of 1326 x 690.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_window.py
"""
import os
import sys

from settings_a_kit import ROOT, boot, profile

plugin, settings_ui = boot("ar")

from qgis.core import QgsProject, QgsSettings, QgsSettingsTree  # noqa: E402

from biruni.settings_ui import changed, model, registry, window as window_module  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
check(registry.check() == [], f"registry.check: {registry.check()}")


def pump():
    testing.pump(40)


def overflow(window):
    """Widgets of the page that reach past the visible part of the scroll area."""
    content = window.scroll.widget()
    room = window.scroll.viewport().width()
    bad = []
    if content.minimumSizeHint().width() > room:
        bad.append(("page", content.minimumSizeHint().width(), room))
    for w in window.row_widgets:
        if w.isVisible() and w.geometry().right() >= content.width():
            bad.append((w.row_data.id, w.geometry().right(), content.width()))
    return bad


w = settings_ui.create(plugin)
w.resize(1180, 640)
w.show()
pump()
for page_id in w.page_ids() + ["changed"]:
    w.show_page(page_id)
    pump()
    expected = [r for r in registry.rows() if r.scope == model.PROJECT] if page_id == "project" else \
        list(w.page(page_id).rows) if page_id != "changed" else None
    if expected is not None:
        built = [x.row_data.id for x in w.row_widgets]
        check(built == [r.id for r in expected], f"{page_id}: a row for every row of the registry ({len(built)})")
    check(not overflow(w), f"{page_id}: nothing wider than its window: {overflow(w)}")
    testing.assert_rtl(w)
w.resize(1326, 642)
w.show_page("coords")
pump()
check(w.height() <= 690 and w.width() <= 1326 and w.minimumSizeHint().height() <= 690, "fits 1326 x 690")
w.resize(980, 480)
pump()
for page_id in w.page_ids():
    w.show_page(page_id)
    pump()
    check(not overflow(w), f"{page_id} at the smallest size: {overflow(w)}")
w.resize(1180, 640)

# ---- a change, its undo, its reset
w.show_page("coords")
pump()
decimals = registry.row("measure.decimals")
before = profile()
widget = w.row_widget("measure.decimals")
start = decimals.store.read().value
widget.control.spin.setValue(start + 2)
pump()
check(decimals.store.read().value == start + 2, "a change is written at once")
check(widget.changed and widget.dot.isVisible() and widget.reset_button.isVisible(), "the dot and the reset appear")
check(w.undo_button.isVisible() and decimals.name in w.status.text(), "the line says what changed, with undo")
check(changed.count() == 1 and "1" in w.changed_button.text(), f"the header counts one: {w.changed_button.text()}")
check(set(profile()) - set(before) == {"measure/decimal-places"}, "only the row's own key")
w.undo_button.click()
pump()
check(decimals.store.read().value == start and not decimals.store.read().own, "undo removes the user's value")
check(changed.count() == 0 and not widget.dot.isVisible(), "no longer counted")
widget.control.spin.setValue(start + 3)
pump()
widget.reset_button.click()
pump()
check(decimals.store.read().value == start and not decimals.store.read().own, "reset removes the user's value")

# ---- a project row
QgsProject.instance().setDirty(False)
area = w.row_widget("project.area_unit")
index = next(i for i, (v, _l) in enumerate(area.row_data.choice_list()) if v == "ha")
area.control.combo.setCurrentIndex(index)
area.control.combo.activated.emit(index)
pump()
check(area.row_data.store.read().value == "ha" and QgsProject.instance().isDirty(), "a project row marks the project")
check(area.twin_button.isVisible(), "a project row shows what new projects take")
area.twin_button.click()
pump()
check(w.current == "coords" and w.row_widget("new.area_unit").property("found"), "the link goes to the program row")
w.undo_button.click()

# ---- several resets and the one-level undo
choose = {"measure.decimals": 5, "new.distance_unit": "km", "files.autosave": 7, "look.arabic_labels": False,
          "edit.reminder": 3}
defaults = {i: registry.row(i).store.read().value for i in choose}
for row_id, value in choose.items():
    check(registry.row(row_id).store.write(value), f"write {row_id}")
QgsSettings().setValue("biruni/team/identity", "kept")
w.show_page("changed")
pump()
check(sorted(x.row_data.id for x in w.row_widgets) == sorted(choose), "what you changed: exactly those")
check(all(x.extra.text() for x in w.row_widgets), "each shows its default")
w.confirm_reset = lambda program, project: []
w.reset_all_button.click()
pump()
check(all(registry.row(i).store.read().value == v for i, v in choose.items()), "cancel resets nothing")
w.confirm_reset = lambda program, project: program
w.reset_all_button.click()
pump()
check(all(registry.row(i).store.read().value == v for i, v in defaults.items()), "reset all")
check(QgsSettings().value("biruni/team/identity") == "kept", "a key that is not a row stays")
check(w.empty_label.isVisible() and w.restore_button.isVisible(), f"nothing left, undo offered {[x.row_data.id for x in w.row_widgets]} {w.current}")
w.restore_button.click()
pump()
check(all(registry.row(i).store.read().value == v for i, v in choose.items()), "undo of reset all")
w.show_page("files")
pump()
check(w.reset_page_button.isVisible(), "the page offers its reset")
w.reset_page_button.click()
pump()
check(registry.row("files.autosave").store.read().value == defaults["files.autosave"]
      and registry.row("measure.decimals").store.read().value == 5, "reset of one page only")
dialog = changed.ResetDialog(plugin, changed.rows_changed(), [registry.row("project.snap")], w)
check(len(dialog.chosen()) == len(changed.rows_changed()), "this project's settings are not ticked by themselves")
dialog.with_project.setChecked(True)
check(len(dialog.chosen()) == len(changed.rows_changed()) + 1, "ticked, they are included")
dialog.release()
for row_id in choose:
    registry.row(row_id).store.reset()

# ---- a stored value that is not understood
QgsSettingsTree.node("measure").childSetting("decimal-places").setVariantValue(9999)
QgsSettings().setValue("app/projections/newProjectCrsBehavior", "nonsense")
before = profile()
w.show_page("coords")
pump()
for row_id in ("measure.decimals", "new.crs_rule"):
    x = w.row_widget(row_id)
    check(not x.ok and x.problem.isVisible() and x.reset_button.isVisible(), f"{row_id} is flagged")
check(profile() == before, "and nothing is rewritten")
w.row_widget("new.crs_rule").reset_button.click()
pump()
check(w.row_widget("new.crs_rule").ok, f"reset repairs it {registry.row('new.crs_rule').store.read()} {registry.row('new.crs_rule').store.default()!r}")
registry.row("measure.decimals").store.reset()

# ---- typed text is taken when the window closes
w.show_page("office")
pump()
name = w.row_widget("office.name")
name.control.edit.setFocus()
name.control.edit.insert("Nile Survey")
w.done(0)
check(registry.row("office.name").store.read().value == "Nile Survey", "a typed text is kept on closing")
registry.row("office.name").store.write("")

# ---- the theme switched while the window is open
w = settings_ui.create(plugin)
w.show()
w.show_page("coords")
pump()
light = w.styleSheet()
plugin.set_theme("dark")
pump()
check(w.styleSheet() != light and "#14171B" in w.styleSheet(), "dark after a live switch")
plugin.set_theme("light")
pump()
check(w.styleSheet() == light, "and light again")
w.done(0)

# ---- a row that fails to read, a page module that fails to load
w = settings_ui.create(plugin)
w.show()
row = registry.row("measure.decimals")
real = row.store._read


def broken():
    raise RuntimeError("injected")


row.store._read = broken
w.show_page("coords")
pump()
check(not w.row_widget("measure.decimals").ok and w.row_widget("new.crs_rule").ok, "one row flagged, the rest read")
row.store._read = real
w.done(0)
modules = registry.MODULES
registry.MODULES = modules + ("pages_no_such_thing",)
registry.reload()
w = settings_ui.create(plugin)
w.show()
w.show_page("coords")
pump()
check(len(w.page_ids()) == len(modules) + 1 and w.row_widgets, "a page module less, never no window")
w.done(0)
registry.MODULES = modules
registry.reload()

testing.assert_no_closures(os.path.join(ROOT, "app", "plugins", "biruni", "settings_ui", "window.py"))
for name in ("rows.py", "controls.py", "doors.py", "changed.py"):
    testing.assert_no_closures(os.path.join(ROOT, "app", "plugins", "biruni", "settings_ui", name))
check(True, "no closures on signals")
code = done()
sys.stdout.flush()
os._exit(code)
