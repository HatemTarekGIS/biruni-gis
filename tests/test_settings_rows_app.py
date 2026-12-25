"""The rows of the pages changed through their controls inside the whole application, with the real theme, language and
plugin: each row changes what it says, and every door opens its window (those that stay beside the map close the
Settings window first).

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_rows_app.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings_a_lib import run_app  # noqa: E402

BODY = r"""
from qgis.core import QgsApplication, QgsNetworkAccessManager, QgsVectorLayer
from qgis.PyQt.QtWidgets import QMessageBox


def body(p, iface, mw, settings_ui, registry):
    from biruni import autosave, i18n, performance, workbench
    from biruni.settings_ui import model
    project = QgsProject.instance()
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "points", "memory"))
    canvas = iface.mapCanvas()
    state = {}

    def open_window():
        w = settings_ui.create(p)
        settings_ui._state["window"] = w
        w.setModal(True)
        w.show()
        QTest.qWait(300)
        state["w"] = w
        return w

    w = open_window()

    def control(row_id):
        w.show_page("", row_id)
        QTest.qWait(30)
        return w.row_widget(row_id).control

    def choose(row_id, value):
        c = control(row_id)
        i = next(i for i, (v, _l) in enumerate(c.row_data.choice_list()) if v == value)
        c.combo.setCurrentIndex(i)
        c.combo.activated.emit(i)
        QTest.qWait(80)

    def tick(row_id, on):
        control(row_id).box.setChecked(on)
        QTest.qWait(80)

    def number(row_id, n):
        control(row_id).spin.setValue(n)
        QTest.qWait(80)

    def text(row_id, value):
        c = control(row_id)
        c.edit.setText(value)
        c.edit.setModified(True)
        c.edit.editingFinished.emit()
        QTest.qWait(80)

    # theme
    choose("look.theme", "dark")
    R["theme"] = [p.theme.is_dark(), "#14171B" in w.styleSheet(), mw.palette().window().color().name()]
    choose("look.theme", "light")
    R["theme_back"] = [p.theme.is_dark(), "#14171B" in w.styleSheet()]
    # map colours
    control("look.background").picked.emit("#112233")
    control("look.selection").picked.emit("#445566")
    QTest.qWait(100)
    R["colours"] = [canvas.canvasColor().name(), canvas.mapSettings().selectionColor().name(),
                    project.backgroundColor().name()]
    # table word, labels, scales, layout
    text("look.null_word", "-none-")
    R["null"] = QgsApplication.nullRepresentation()
    number("files.autosave", 7)
    R["autosave"] = autosave.minutes()
    number("edit.reminder", 4)
    R["reminder"] = autosave.reminder_minutes()
    number("net.timeout", 90)
    R["timeout"] = QgsNetworkAccessManager.timeout()
    before = canvas.antiAliasingEnabled()
    tick("speed.antialias", not before)
    R["smooth"] = [before, canvas.antiAliasingEnabled()]
    tick("speed.antialias", before)
    choose("speed.cores", 3)
    R["cores"] = QgsApplication.maxThreads()
    tick("speed.light", True)
    R["light"] = [performance.is_on(), control("speed.cores").isEnabled(),
                  w.row_widget("speed.cores").problem.text()]
    tick("speed.light", False)
    R["light_off"] = [performance.is_on(), control("speed.cores").isEnabled()]
    # the project's snapping, units and paths
    tick("project.snap", False)
    R["snap_off"] = project.snappingConfig().enabled()
    tick("project.snap", True)
    choose("project.snap_type", "segment")
    number("project.snap_tolerance", 17)
    choose("project.snap_unit", "map")
    c = project.snappingConfig()
    R["snap"] = [c.enabled(), c.typeFlag() == Qgis.SnappingTypes(Qgis.SnappingType.Segment), c.tolerance(),
                 c.units() == Qgis.MapToolUnit.Project]
    tick("project.topological", True)
    R["shared"] = project.topologicalEditing()
    choose("project.distance_unit", "ft")
    R["unit"] = project.distanceUnits() == Qgis.DistanceUnit.Feet
    choose("files.project_paths", "full")
    R["paths"] = project.filePathStorage() == Qgis.FilePathType.Absolute
    # the project's system through its own chooser, and undo
    from biruni import crs_ui
    from qgis.core import QgsCoordinateReferenceSystem
    real = crs_ui.choose
    crs_ui.choose = lambda *a, **k: QgsCoordinateReferenceSystem("EPSG:22992")
    old = project.crs().authid()
    control("project.crs").button.click()
    QTest.qWait(100)
    R["crs"] = [old, project.crs().authid(), w.undo_button.isVisible()]
    w.undo_button.click()
    QTest.qWait(100)
    R["crs_undone"] = project.crs().authid()
    crs_ui.choose = real
    R["crs_chooser"] = while_modal(lambda: control("project.crs").button.click(), wanted="ChooserDialog") \
        or while_modal(lambda: control("project.crs").button.click())
    # the workspace, and the language (which asks to restart)
    choose("office.workspace", "surveyor")
    R["workspace"] = workbench.current()
    choose("office.workspace", "all")
    asked = []
    real_q, real_i = QMessageBox.question, QMessageBox.information

    def question(*a, **k):
        asked.append(a[2])
        return QMessageBox.StandardButton.No

    QMessageBox.question = question
    QMessageBox.information = lambda *a, **k: None
    choose("look.language", "fr")
    R["language"] = [i18n.current_code(), len(asked), control("look.language").value,
                     w.row_widget("look.language").extra.text()]
    choose("look.language", "en_US")
    QMessageBox.question, QMessageBox.information = real_q, real_i
    # note with its action: flat measuring on a map in degrees
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    project.setEllipsoid("NONE")
    w.show_page("coords")
    QTest.qWait(100)
    R["notes"] = [n.label for n in w.note_actions]
    if w.note_actions:
        from qgis.PyQt.QtWidgets import QPushButton
        next(b for b in w.scroll.widget().findChildren(QPushButton) if b.property("note") == 0).click()
        QTest.qWait(100)
    R["after_note"] = project.ellipsoid()

    # the way back for all
    tick("advanced.engine_always", True)
    R["engine_always"] = settings_ui.enabled()
    tick("advanced.engine_always", False)
    R["engine_never"] = settings_ui.enabled()
    w.reject()

    # every door
    doors = [r.id for r in registry.rows() if r.kind == model.DOOR]
    opened = {}
    # the file box of the import is the system's own: not opened here
    from biruni.settings_ui import office_ui
    office_ui._ask_open = lambda parent: R.__setitem__("asked_for_file", True) or ""
    for row_id in doors:
        w = open_window()
        mark("door", row_id)
        w.show_page("", row_id)
        QTest.qWait(50)
        docks = set()

        def press():
            w.row_widget(row_id).control.button.click()
            QTest.qWait(900)

        got = while_modal(press, delay=700)
        QTest.qWait(900)
        stays = w.isVisible()
        extra = [x.metaObject().className() for x in QApplication.topLevelWidgets()
                 if x.isVisible() and x is not mw and x is not w and isinstance(x, QDialog)]
        dialogs_ = [x.metaObject().className() for x in mw.findChildren(QWidget)
                    if x.isVisible() and x.metaObject().className() in ("QDockWidget", "QgsDockWidget")
                    and ("Snapping" in x.windowTitle() or "Python" in x.windowTitle() or "Console" in x.objectName())]
        opened[row_id] = [got, stays, extra, dialogs_, w.status.text() if not w._released else ""]
        for x in QApplication.topLevelWidgets():
            if x.isVisible() and x is not mw and isinstance(x, QDialog):
                x.reject()
        if w.isVisible():
            w.reject()
        QTest.qWait(200)
    settings_ui._state["window"] = None
    R["doors"] = opened

"""

if __name__ == "__main__":
    R = run_app(BODY, timeout=280)
    print(json.dumps(R, ensure_ascii=True, indent=1), flush=True)
    assert not R.get("error"), (R.get("error"), R.get("progress"))
    assert R["theme"][:2] == [True, True] and R["theme_back"] == [False, False], R["theme"]
    assert R["colours"] == ["#112233", "#445566", "#112233"], R["colours"]
    assert R["null"] == "-none-" and R["autosave"] == 7 and R["reminder"] == 4 and R["timeout"] == 90000
    assert R["smooth"][0] != R["smooth"][1] and R["cores"] == 3, (R["smooth"], R["cores"])
    assert R["light"][0] is True and R["light"][1] is False and R["light"][2] and R["light_off"] == [False, True]
    assert R["snap_off"] is False and R["snap"] == [True, True, 17.0, True] and R["shared"] and R["unit"] and R["paths"]
    assert R["crs"] == [R["crs"][0], "EPSG:22992", True] and R["crs_undone"] == R["crs"][0] != "EPSG:22992", R["crs"]
    assert R["workspace"] == "surveyor"
    assert R["language"][0] == "fr" and R["language"][1] == 1 and R["language"][2] == "fr", R["language"]
    assert R["notes"] and R["after_note"] not in ("", "NONE"), (R["notes"], R["after_note"])
    assert R["engine_always"] is False and R["engine_never"] is True
    # a modal window of a door leaves the settings window under it; a door to the map's side closes it first
    stay = {k: v[1] for k, v in R["doors"].items()}
    assert all(stay[k] for k in ("office.identity", "office.export", "office.import", "coords.why",
                                  "advanced.shortcuts", "advanced.custom_crs", "advanced.plugins")), stay
    silent = [k for k, v in R["doors"].items() if not (v[0] or v[2] or v[3]) and k != "office.import"]
    assert R["asked_for_file"], "the import asks for a file"
    assert not silent, ("doors that opened nothing", silent)
    assert R["exit_code"] == 0, R["exit_code"]
    print("ALL PASS")
