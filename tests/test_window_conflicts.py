"""Keys, toolbars and settings that Biruni shares with the engine's other windows and with other plugins.

Runs the whole program with Biruni on a hidden desktop and an empty profile: Ctrl+S in the layout window, Ctrl+M, a
plugin that arrives after start (its toolbar and its menu shortcut), light mode, and Restart now when closing is
cancelled.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import Qt, QTimer
res = {}

def work():
    try:
        from qgis.PyQt.QtGui import QAction, QKeySequence
        from qgis.PyQt.QtTest import QTest
        from qgis.PyQt.QtWidgets import QApplication, QMenu, QToolBar
        from qgis.core import QgsPrintLayout, QgsProject, QgsSettings
        iface = qgis.utils.iface
        mw, plug = iface.mainWindow(), qgis.utils.plugins["biruni"]
        C, S, A = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier

        def settle(ms=600):
            QTest.qWait(ms)

        def press(w, key, mods):
            w.activateWindow()
            settle(200)
            QTest.keyClick(w, key, mods)
            settle(200)

        # only counted, never carried out (a save would ask for a file name)
        counts = {"biruni_save": 0, "layout_save": 0, "map_view": 0, "late": 0, "starts": 0}

        def watch(action, name):
            try:
                action.triggered.disconnect()
            except TypeError:
                pass
            action.triggered.connect(lambda *_: counts.__setitem__(name, counts[name] + 1))

        own = [a for a in plug._own_actions if a.shortcut() == QKeySequence("Ctrl+S")]
        res["own_save_actions"] = len(own)
        watch(own[0], "biruni_save")
        press(mw, Qt.Key.Key_S, C)
        res["main_window_save"] = counts["biruni_save"]

        view = plug.runner.qaction("mActionNewMapCanvas")
        res["map_view_key"] = view.shortcut().toString() if view else None
        watch(view, "map_view")
        press(mw, Qt.Key.Key_M, C)
        res["map_view"] = counts["map_view"]

        layout = QgsPrintLayout(QgsProject.instance())
        layout.initializeDefaults()
        layout.setName("L")
        QgsProject.instance().layoutManager().addLayout(layout)
        win = iface.openLayoutDesigner(layout).window()
        settle()
        save = win.findChild(QAction, "mActionSaveProject")
        res["layout_key"] = save.shortcut().toString() if save else None
        watch(save, "layout_save")
        before = counts["biruni_save"]
        press(win, Qt.Key.Key_S, C)
        res["layout_save"], res["leaked_to_main"] = counts["layout_save"], counts["biruni_save"] - before
        win.close()
        mw.activateWindow()
        settle()

        # a plugin that arrives now
        bar = QToolBar("Late", mw)
        bar.setObjectName("LateBar")
        bar.addAction("x")
        mw.addToolBar(bar)
        bar.show()
        menu = QMenu("Late menu", mw)
        mw.menuBar().addMenu(menu)
        act = QAction("Late action", mw)
        act.setShortcut(QKeySequence("Ctrl+Alt+F8"))
        watch(act, "late")
        menu.addAction(act)
        settle(800)
        res["late_bar_hidden"] = not bar.isVisible()
        press(mw, Qt.Key.Key_F8, C | A)
        res["late"] = counts["late"]
        bar.show()                     # the user asks for it: it stays
        QMenu("another", mw)
        settle(800)
        res["shown_bar_stays"] = bar.isVisible()
        plug.shell.set_classic(True)
        settle()
        res["classic_has_late_bar"] = bar.isVisible()
        bar.hide()                     # hidden by the user in classic mode: stays hidden after a round trip
        plug.shell.set_classic(False)
        plug.shell.set_classic(True)
        res["hidden_bar_stays"] = not bar.isVisible()
        plug.shell.set_classic(False)

        from biruni import performance
        s = QgsSettings()
        s.setValue("qgis/max_threads", 4)
        s.setValue("qgis/map_update_interval", 260)
        performance.apply(iface, True)
        s.setValue("qgis/max_threads", 7)
        performance.apply(iface, False)
        res["user_choice_kept"] = int(s.value("qgis/max_threads"))
        res["old_value_back"] = int(s.value("qgis/map_update_interval"))

        # Restart now, closing cancelled, then a normal exit later
        from biruni import support
        support.start_launcher = lambda *_: counts.__setitem__("starts", counts["starts"] + 1)
        os.environ["BIRUNI_LAUNCHER"] = __file__ if "__file__" in globals() else os.environ["BG_CODE"]
        sup = plug.support

        class Exit:
            def trigger(self):
                pass

        class Face:
            def actionExit(self):
                return Exit()

        real, sup.iface = sup.iface, Face()
        res["restart_asked"] = sup.restart()
        sup._start_again()
        res["restart_starts"] = counts["starts"]
        settle(2500)
        sup._start_again()
        res["starts_after_cancel"] = counts["starts"]
        sup.iface = real
        sup._restart_with = None
    except Exception:
        res["error"] = traceback.format_exc()
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(res, f, default=str)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    os._exit(0)

qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(4000, work))
'''
r, shown = run_biruni(INNER)
checks = [
    (not shown, f"no window reached the user's screen {shown[:2]}"),
    ("error" not in r, "the program ran to the end " + r.get("error", "")),
    (r.get("main_window_save") == 1, "Ctrl+S saves the project in the main window"),
    (r.get("layout_key") == "Ctrl+S" and r.get("layout_save") == 1 and r.get("leaked_to_main") == 0,
     "Ctrl+S works in the layout window"),
    (r.get("map_view_key") == "Ctrl+M" and r.get("map_view") == 1, "Ctrl+M opens a new map view"),
    (r.get("late_bar_hidden") is True, "the toolbar of a plugin that arrives later goes to the ribbon"),
    (r.get("late") == 1, "the shortcut of its menu entry works"),
    (r.get("shown_bar_stays") is True, "a toolbar that the user shows stays"),
    (r.get("classic_has_late_bar") is True, "it is there in classic mode"),
    (r.get("hidden_bar_stays") is True, "a toolbar hidden in classic mode stays hidden after a round trip"),
    (r.get("user_choice_kept") == 7, "light mode keeps a setting changed meanwhile"),
    (r.get("old_value_back") == 260, "light mode gives the other settings back"),
    (r.get("restart_asked") is True and r.get("restart_starts") == 1, "Restart now opens Biruni again"),
    (r.get("starts_after_cancel") == 1, "after a cancelled close, a later exit does not open it again"),
]
for ok, msg in checks:
    print(f"  [{'PASS' if ok else 'FAIL'}] {msg}", flush=True)
bad = [m for ok, m in checks if not ok]
print("ALL PASSED" if not bad else f"{len(bad)} FAILED", r if bad else "", flush=True)
sys.stdout.flush()
os._exit(1 if bad else 0)
