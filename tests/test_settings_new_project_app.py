"""The rows of lane B inside the whole application, on a hidden desktop: a new project takes what the program rows say,
a layer without a system is treated as the row says, an open measure window takes new decimals and units, the project
rows reach the map, and the doors open.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_new_project_app.py   (a hidden Windows desktop; nothing reaches
the screen). The engine is the one the test itself runs on.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/dev"))
from hidden_app import HiddenApp, on_screen  # noqa: E402

INNER = r"""
import json, os, tempfile, traceback
import qgis.utils
from qgis.PyQt.QtCore import Qt, QTimer, QPoint
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QDialog, QTreeWidget, QWidget, QDockWidget
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsProject, QgsRectangle, QgsVectorFileWriter,
                       QgsVectorLayer)


def check():
    R = {}
    try:
        from biruni.settings_ui import project_rows, registry
        p = qgis.utils.plugins["biruni"]
        iface, mw = p.iface, p.iface.mainWindow()
        project = QgsProject.instance()
        row = lambda i: registry.row(i).store
        R["problems"] = registry.check()
        base = tempfile.mkdtemp(prefix="biruni_b_app_")

        def shapefile(name, crs):
            path = os.path.join(base, name + ".shp")
            memory = QgsVectorLayer("Point?crs=" + crs, name, "memory")
            options = QgsVectorFileWriter.SaveVectorOptions()
            options.driverName = "ESRI Shapefile"
            QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, project.transformContext(), options)
            assert QgsVectorLayer(path, name, "ogr").isValid(), path
            return path

        def new_project():
            project.setDirty(False)
            iface.newProject(False)
            QTest.qWait(400)

        def state():
            c = project.snappingConfig()
            return [project.crs().authid(), project.distanceUnits() == Qgis.DistanceUnit.Feet,
                    project.areaUnits() == Qgis.AreaUnit.Acres, project.ellipsoid(), c.enabled(),
                    int(c.typeFlag().value), c.tolerance(), c.units() == Qgis.MapToolUnit.Pixels]

        R["fresh_snap"] = [row("new.snap").read().value, row("new.snap").changed()]

        # ---- proof 8: a new project takes the program rows; the open one does not change
        new_project()
        before = state()
        for row_id, value in (("new.crs_rule", "fixed"), ("new.crs", "EPSG:22992"), ("new.distance_unit", "ft"),
                              ("new.area_unit", "ac"), ("new.measuring", "flat"), ("new.snap_type", "segment"),
                              ("new.snap_tolerance", 9.0)):
            row(row_id).write(value)
        QTest.qWait(200)
        R["open_unchanged"] = state() == before
        new_project()
        R["new_flat"] = state()
        row("new.measuring").write("ellipsoid")
        new_project()
        R["new_ellipsoid"] = project.ellipsoid()
        iface.addVectorLayer(shapefile("utm", "EPSG:32636"), "utm", "ogr")
        QTest.qWait(600)
        R["fixed_after_layer"] = project.crs().authid()
        row("new.crs_rule").write("first_layer")
        new_project()
        R["first_before_layer"] = project.crs().authid()
        iface.addVectorLayer(shapefile("utm2", "EPSG:32636"), "utm2", "ogr")
        QTest.qWait(600)
        R["first_after_layer"] = project.crs().authid()

        # ---- a layer without a system
        bare = shapefile("bare", "EPSG:4326")
        os.remove(bare[:-4] + ".prj")
        if os.path.exists(bare[:-4] + ".qpj"):
            os.remove(bare[:-4] + ".qpj")
        row("layer.default_crs").write("EPSG:32637")
        asked = []

        def answer():
            w = QApplication.activeModalWidget()
            if w is not None:
                asked.append(w.metaObject().className())
                w.reject()

        for mode in ("leave", "map", "fixed", "ask"):
            row("layer.no_crs").write(mode)
            timer = QTimer()
            timer.timeout.connect(answer)
            timer.start(300)
            layer = iface.addVectorLayer(bare, "bare_" + mode, "ogr")
            QTest.qWait(900)
            timer.stop()
            R["no_crs_" + mode] = layer.crs().authid() if layer is not None else None
        R["asked"] = asked
        R["project_crs"] = project.crs().authid()

        # ---- the project rows reach the map
        row("project.crs").write("EPSG:22992")
        QTest.qWait(300)
        canvas = iface.mapCanvas()
        R["canvas_crs"] = canvas.mapSettings().destinationCrs().authid()
        project_rows.change(lambda prj: (project_rows.set_background_colour(prj, "#112233"),
                                         project_rows.set_selection_colour(prj, "#445566")))
        QTest.qWait(300)
        R["canvas_colour"] = canvas.canvasColor().name()
        R["selection_colour"] = canvas.mapSettings().selectionColor().name()

        # ---- proof 9: decimals and units while a measurement is on the screen
        row("project.measuring").write("flat")
        row("project.distance_unit").write("m")
        project.removeAllMapLayers()
        canvas.setExtent(QgsRectangle(615000, 810000, 616000, 811000))
        canvas.refresh()
        QTest.qWait(500)
        row("measure.decimals").write(3)
        mw.findChild(QAction, "mActionMeasure").trigger()
        QTest.qWait(500)
        port = canvas.viewport()
        w, h = port.width(), port.height()
        def move(point):
            from qgis.PyQt.QtCore import QEvent, QPointF
            from qgis.PyQt.QtGui import QMouseEvent
            at = QPointF(point)
            QApplication.sendEvent(port, QMouseEvent(QEvent.Type.MouseMove, at, QPointF(port.mapToGlobal(point)),
                                                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                                                     Qt.KeyboardModifier.NoModifier))

        for point in (QPoint(w // 4, h // 2), QPoint(w // 2, h // 2), QPoint(w // 2, h // 3)):
            move(point)
            QTest.mouseClick(port, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            QTest.qWait(300)
        dialog = next((x for x in QApplication.allWidgets()
                       if x.metaObject().className() == "QgsMeasureDialog" and x.isVisible()), None)

        def table():
            tree = dialog.findChildren(QTreeWidget)[0]
            n = range(tree.columnCount())
            rows = [[tree.headerItem().text(c) for c in n]]
            rows += [[tree.topLevelItem(i).text(c) for c in n] for i in range(tree.topLevelItemCount())]
            from qgis.PyQt.QtWidgets import QLineEdit
            return rows + [[e.text() for e in dialog.findChildren(QLineEdit) if e.text()]]

        R["measure_open"] = dialog is not None
        move(QPoint(w // 2, h // 4))
        QTest.qWait(300)
        R["m0"] = table()
        # the control: the tool left and chosen again with nothing changed
        mw.findChild(QAction, "mActionPan").trigger()
        QTest.qWait(300)
        mw.findChild(QAction, "mActionMeasure").trigger()
        QTest.qWait(600)
        R["m0_control"] = table()
        row("measure.decimals").write(1)
        row("project.distance_unit").write("km")
        QTest.qWait(500)
        R["m1_after_write"] = table()
        mw.findChild(QAction, "mActionMeasure").trigger()
        QTest.qWait(300)
        R["m2_same_tool_again"] = table()
        mw.findChild(QAction, "mActionPan").trigger()
        QTest.qWait(300)
        mw.findChild(QAction, "mActionMeasure").trigger()
        QTest.qWait(600)
        R["m3_chosen_again"] = table()
        move(QPoint(w // 2, h // 4))
        QTest.qWait(300)
        R["m4_after_move"] = table()
        QTest.mouseClick(port, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, QPoint(w // 2, h // 4))
        QTest.qWait(300)
        R["m5_finished"] = table()
        row("measure.decimals").write(2)
        row("project.distance_unit").write("m")
        mw.findChild(QAction, "mActionPan").trigger()
        QTest.qWait(300)
        mw.findChild(QAction, "mActionMeasure").trigger()
        QTest.qWait(600)
        R["m6_finished_chosen_again"] = table()
        mw.findChild(QAction, "mActionPan").trigger()
        QTest.qWait(300)

        # ---- the status bar takes the form of positions at once
        strip = mw.findChild(QWidget, "BiruniStatus")
        strip.xy = (615500.0, 810500.0)
        strip.tick()
        first = strip.position
        row("coords.format").write("utm")
        R["strip"] = [first, strip.position, strip.style]
        row("coords.format").reset()
        R["strip_reset"] = strip.style

        # ---- the running journal
        row("edit.journal").write(False)
        R["journal_off"] = p.autosave.journal.on
        row("edit.journal").write(True)
        R["journal_on"] = p.autosave.journal.on

        # ---- the doors, from a modal window as the settings window is
        def seen(store_to, name):
            def look():
                w = QApplication.activeModalWidget()
                if w is not None and w is not parent:
                    R[store_to] = [w.windowTitle(), w.parentWidget() is parent]
                    w.reject()
                else:
                    QTimer.singleShot(300, look)
            QTimer.singleShot(1200, look)

        for row_id in ("coords.truth", "coords.why"):
            parent = QDialog(mw)
            parent.setModal(True)
            parent.show()
            seen(row_id, row_id)
            registry.row(row_id).run(p, parent)
            QTest.qWait(2500)
            parent.close()
        parent = QDialog(mw)
        parent.setModal(True)
        parent.show()
        registry.row("edit.snapping").run(p, parent)
        QTest.qWait(1200)
        R["snap_parent_closed"] = not parent.isVisible()
        R["snap_panel"] = [x.metaObject().className() for x in QApplication.allWidgets()
                           if "Snapping" in x.metaObject().className() and x.isVisible()][:3]
    except Exception:
        R["error"] = traceback.format_exc()
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(R, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    QgsProject.instance().clear()
    QgsProject.instance().setDirty(False)
    QApplication.instance().quit()


def ready():
    QTimer.singleShot(3500, check)


qgis.utils.iface.initializationCompleted.connect(ready)
"""


def run(timeout=200):
    """``hidden_app.run_biruni`` for this copy of Biruni on the engine that runs the test."""
    eng = os.environ.get("OSGEO4W_ROOT") or str(ROOT / "engine")
    tmp = tempfile.mkdtemp(prefix="biruni_b_hidden_")
    code, out, shown = os.path.join(tmp, "inner.py"), os.path.join(tmp, "out.json"), []
    try:
        with open(code, "w", encoding="utf-8") as f:
            f.write(INNER)
        e = {k: v for k, v in os.environ.items() if k not in ("BIRUNI_LAUNCHER", "QT_QPA_PLATFORM")}
        for name in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "QGIS_CUSTOM_CONFIG_PATH"):
            e[name] = os.path.join(tmp, name.lower())
            os.makedirs(e[name])
        bins = [os.path.join(eng, *p) for p in (("apps", "qgis", "bin"), ("apps", "qt6", "bin"), ("apps", "Python312"),
                                                ("bin",))]
        e.update(OSGEO4W_ROOT=eng, QGIS_PREFIX_PATH=eng.replace("\\", "/") + "/apps/qgis",
                 PYTHONHOME=os.path.join(eng, "apps", "Python312"),
                 PYTHONPATH=os.path.join(eng, "apps", "qgis", "python"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                 BIRUNI_NO_LIVE="1", BIRUNI_NO_UPDATES="1", BIRUNI_NO_SPLASH="1",
                 QGIS_PLUGINPATH=str(ROOT / "app" / "plugins"), BIRUNI_HOME=str(ROOT / "app"), BIRUNI_ROOT=str(ROOT),
                 BG_OUT=out, BG_CODE=code, PROJ_LIB=os.path.join(eng, "share", "proj"),
                 QT_PLUGIN_PATH=os.path.join(eng, "apps", "qgis", "qtplugins") + ";"
                 + os.path.join(eng, "apps", "qt6", "plugins"),
                 PATH=";".join(bins + [r"C:\Windows\System32", r"C:\Windows"]))
        cmd = [os.path.join(eng, "bin", "qgis-bin.exe"), "--profiles-path", os.path.join(tmp, "prof"),
               "--globalsettingsfile", str(ROOT / "app" / "config" / "qgis_global_settings.ini"), "--nologo",
               "--noversioncheck", "--code", code]
        with HiddenApp(cmd, env=e) as app:
            end = time.time() + timeout
            while time.time() < end and app.poll() is None and not os.path.exists(out):
                shown += on_screen(app.pid)
                time.sleep(0.2)
            if os.path.exists(out):
                app.wait(20)
            result = {"error": f"no result (windows {app.windows()})"}
            if os.path.exists(out):
                with open(out, encoding="utf-8") as f:
                    result = json.load(f)
            result["exit_code"] = app.poll()
        return result, shown
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


R, shown = run()
print(json.dumps(R, ensure_ascii=True, indent=1), flush=True)
assert not shown, f"windows reached the screen: {shown}"
assert not R.get("error"), R.get("error")
assert R["problems"] == [], R["problems"]
assert R["fresh_snap"] == [True, False], "Biruni's own default: snapping on, and it is not a change of the user"
assert R["open_unchanged"], "the rows for new projects do not touch the open project"
assert R["new_flat"] == ["EPSG:22992", True, True, "NONE", True, 2, 9.0, True], R["new_flat"]
assert R["new_ellipsoid"] == "EPSG:7020", "on the ellipsoid of the office's system"
assert R["fixed_after_layer"] == "EPSG:22992" and R["first_after_layer"] == "EPSG:32636", "the system rule"
assert R["no_crs_leave"] == "" and R["no_crs_map"] == R["project_crs"] and R["no_crs_fixed"] == "EPSG:32637"
assert R["asked"], "«ask me» opens a chooser"
assert R["canvas_crs"] == "EPSG:22992" and R["canvas_colour"] == "#112233" and R["selection_colour"] == "#445566"
# proof 9. The window keeps its figures after a write, and after the same tool is chosen again; it takes the new ones
# when another tool was chosen in between, and the points stay (the total is the same length in the new unit).
assert R["measure_open"] and R["m1_after_write"] == R["m0_control"] and R["m2_same_tool_again"] == R["m0_control"]
assert R["m3_chosen_again"][0][2] == "Segments [kilometers]" and R["m6_finished_chosen_again"][0][2].endswith("[meters]")
assert R["m3_chosen_again"][2][2] == "0.4" and R["m6_finished_chosen_again"][2][2] == "401.51", "new decimals"
assert R["m6_finished_chosen_again"][-1] == ["568.32 m"], "the measurement is still there"
assert R["strip"][0] != R["strip"][1] and R["strip"][2] == "utm" and R["strip_reset"] == "dd", R["strip"]
assert R["journal_off"] is False and R["journal_on"] is True
assert R.get("coords.truth") and R.get("coords.why") and R["coords.why"][1], "the two panels open from the window"
assert R["snap_parent_closed"] and R["snap_panel"], "the snapping panel opens once the window is closed"
assert R["exit_code"] == 0, R["exit_code"]
print("ALL PASS")
