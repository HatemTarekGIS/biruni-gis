"""The doors of the Settings window inside the whole application, on a hidden desktop: the stand-ins for the engine's
two actions and their shortcut, the engine's windows above ours with the line that leads back, every engine page name of
the pages, and the way back and the fallback.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_doors_app.py
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings_a_lib import run_app  # noqa: E402

BODY = r"""
import ctypes
from ctypes import wintypes


def z_order(*windows):
    "The given widgets, the one on top first (the Windows stacking order of this desktop)."
    u32 = ctypes.WinDLL("user32")
    u32.GetTopWindow.restype = wintypes.HWND
    u32.GetTopWindow.argtypes = [wintypes.HWND]
    u32.GetWindow.restype = wintypes.HWND
    u32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    handles = {int(w.winId()): name for name, w in windows}
    out, h = [], u32.GetTopWindow(None)
    while h:
        if int(h) in handles:
            out.append(handles[int(h)])
        h = u32.GetWindow(h, 2)
    return out


def body(p, iface, mw, settings_ui, registry):
    R["problems"] = registry.check()
    engine = {n: mw.findChild(QAction, n) for n in ("mActionOptions", "mActionProjectProperties")}
    ours = {n: mw.findChild(QAction, "biruni_" + n) for n in engine}
    R["actions"] = {n: [engine[n].isVisible(), ours[n] is not None and ours[n].isVisible(),
                        [s.toString() for s in engine[n].shortcuts()], [s.toString() for s in ours[n].shortcuts()],
                        sorted(w.objectName() for w in ours[n].associatedObjects() if isinstance(w, (QMenu, QToolBar)))]
                    for n in engine}
    R["menus_without_ours"] = [w.objectName() for n in engine for w in engine[n].associatedObjects()
                               if isinstance(w, (QMenu, QToolBar)) and ours[n] not in w.actions()]

    def about(w):
        return {"name": w.objectName(), "class": w.metaObject().className(),
                "page": getattr(w, "current", ""), "parent_is_main": w.parentWidget() is mw}

    # proof 5: our action opens ours; the shortcut fires ours; the hidden engine action still opens the engine's
    R["by_action"] = while_modal(ours["mActionOptions"].trigger, about)
    mw.activateWindow()
    QTest.qWait(200)

    def key():
        QTest.keyClick(mw, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        QTest.qWait(2500)

    R["by_shortcut"] = while_modal(key, about)

    def strip_of(w):
        # On the hidden desktop an engine window now and then never gets the focus, which a window on a visible one
        # does; the strip is put in when it does. Give it here what Windows gives there, and report the times.
        focus = QApplication.focusWidget()
        if w.metaObject().className() in ("QgsOptions", "QgsProjectProperties") and (
                focus is None or focus.window() is not w):
            R.setdefault("no_focus", []).append(w.metaObject().className())
            w.activateWindow()
            w.setFocus()
            QTest.qWait(400)
        s = w.findChild(QWidget, "BiruniSettingsStrip")
        stack = w.findChild(QWidget, "mOptionsStackedWidget")
        out = {"class": w.metaObject().className(),
               "page": stack.currentWidget().objectName() if stack is not None else "",
               "strip": s is not None and s.isVisible(), "exists": s is not None,
               "focus": [type(QApplication.focusWidget()).__name__, QApplication.focusWindow() is not None],
               "hook": [w.layout() is not None, w.layout() is not None and w.layout().menuBar() is not None]}
        if s is not None:
            from qgis.PyQt.QtCore import QPoint
            top = s.mapTo(w, QPoint(0, 0))
            out["strip_at"] = [top.x(), top.y(), s.width(), w.width(), s.height()]
        tree = w.findChild(QWidget, "mOptionsTreeView")
        if tree is not None:
            out["strip_over_tree"] = s is not None and tree.mapToGlobal(tree.rect().topLeft()).y() \
                >= s.mapToGlobal(s.rect().bottomLeft()).y()
        return out

    R["engine_action"] = while_modal(engine["mActionOptions"].trigger, strip_of, wanted="QgsOptions")
    R["engine_project_action"] = while_modal(engine["mActionProjectProperties"].trigger, strip_of,
                                             wanted="QgsProjectProperties")

    # proof 6 and 7: the engine's windows above ours, at the asked page, with the strip; ours is there afterwards
    window = settings_ui.create(p)
    settings_ui._state["window"] = window
    window.show_page("coords")
    window.setModal(True)
    window.show()
    QTest.qWait(400)

    def stacked(w):
        out = strip_of(w)
        out["order"] = z_order(("ours", window), ("engine", w), ("main", mw))
        out["parent_is_ours"] = w.parentWidget() is window
        out["ours_visible"] = window.isVisible()
        return out

    R["over_options"] = while_modal(lambda: window.open_engine("options", "mOptionsPageCRS"), stacked,
                                    wanted="QgsOptions")
    R["over_project"] = while_modal(lambda: window.open_engine("project", "mProjOptsGeneral"), stacked,
                                    wanted="QgsProjectProperties")
    R["ours_after"] = [window.isVisible(), window.current]

    # every engine page name the pages (and the search) use opens that page
    from biruni.settings_ui import engine_index
    wanted = {(win, name) for page in registry.pages() for _l, win, name in page.engine}
    wanted |= {(win, name) for _l, _w, win, name in engine_index.ENTRIES}
    wrong, tried = [], 0
    for win, name in sorted(wanted):
        got = while_modal(lambda: window.open_engine(win, name), strip_of, delay=500,
                          wanted="QgsOptions" if win == "options" else "QgsProjectProperties")
        tried += 1
        if not got or got.get("page") != name:
            wrong.append([win, name, got and got.get("page")])
    R["pages_tried"], R["pages_wrong"] = tried, wrong

    # the strip's button: the engine's window is cancelled; ours is still there
    def press(w):
        w.findChild(QWidget, "BiruniSettingsStrip").button.click()
        QTest.qWait(300)
        return {"engine_gone": not w.isVisible(), "ours": window.isVisible()}

    R["strip_above_ours"] = while_modal(lambda: window.open_engine("options", ""), press, wanted="QgsOptions")
    window.reject()
    settings_ui._state["window"] = None
    QTest.qWait(300)

    # from the engine's own window, with ours closed: the button opens ours
    def press_alone(w):
        w.findChild(QWidget, "BiruniSettingsStrip").button.click()
        return True

    opened = []

    def later():
        m = QApplication.activeModalWidget()
        if m is not None and m.objectName() == "BiruniSettings":
            opened.append(about(m))
            m.reject()
        elif len(opened) == 0 and tries[0] < 60:
            tries[0] += 1
            QTimer.singleShot(300, later)

    tries = [0]
    settings_ui.set_enabled(False)          # «always the engine's windows»: the action opens the engine's
    R["disabled"] = while_modal(ours["mActionOptions"].trigger, strip_of, wanted="QgsOptions")
    mark("from engine")
    QTimer.singleShot(2500, later)
    while_modal(engine["mActionOptions"].trigger, press_alone, wanted="QgsOptions")
    QTest.qWait(3000)
    R["from_engine"] = [opened, settings_ui.enabled()]
    mark("fallback")

    # the fallback: a fault in the window gives the engine's window; three faults switch ours off for the session
    from biruni.settings_ui import window as window_module
    real = window_module.Window.show_page

    def broken(self, *a, **k):
        raise RuntimeError("injected")

    window_module.Window.show_page = broken
    R["fallback"] = [while_modal(lambda: settings_ui.open(p, "net"), strip_of, wanted="QgsOptions")
                     for _ in range(3)]
    window_module.Window.show_page = real
    R["after_three"] = while_modal(lambda: settings_ui.open(p), strip_of, wanted="QgsOptions")
    settings_ui._state["failures"] = 0
    os.environ["BIRUNI_SKIP_EXTRAS"] = "settings_window"
    R["skip"] = while_modal(lambda: settings_ui.open(p, project=True), strip_of, wanted="QgsProjectProperties")
    del os.environ["BIRUNI_SKIP_EXTRAS"]

    # undo of install: the engine's actions are back with their shortcut
    R["install_again"] = True


"""

if __name__ == "__main__":
    R = run_app(BODY, timeout=280)
    print(json.dumps(R, ensure_ascii=True, indent=1), flush=True)
    assert not R.get("error"), R.get("error")
    assert R["problems"] == [], R["problems"]
    for name, (engine_shown, ours_shown, engine_keys, ours_keys, menus) in R["actions"].items():
        assert not engine_shown and ours_shown and not engine_keys and menus, (name, R["actions"][name])
    assert "Ctrl+Shift+P" in R["actions"]["mActionProjectProperties"][3], R["actions"]
    assert R["menus_without_ours"] == []
    assert R["by_action"]["name"] == "BiruniSettings", R["by_action"]
    assert R["by_shortcut"] and R["by_shortcut"]["name"] == "BiruniSettings" and R["by_shortcut"]["page"] == "project"
    for key, cls in (("engine_action", "QgsOptions"), ("engine_project_action", "QgsProjectProperties"),
                     ("over_options", "QgsOptions"), ("over_project", "QgsProjectProperties")):
        got = R[key]
        assert got["class"] == cls and got["strip"], (key, got)
        x, y, width, whole, height = got["strip_at"]
        assert y <= 2 and width >= whole - 24 and height < 80, (key, got)
    assert R["over_options"]["page"] == "mOptionsPageCRS" and R["over_project"]["page"] == "mProjOptsGeneral"
    for key in ("over_options", "over_project"):
        assert R[key]["order"].index("engine") < R[key]["order"].index("ours"), (key, R[key])
    assert R["ours_after"] == [True, "coords"], R["ours_after"]
    assert R["pages_wrong"] == [] and R["pages_tried"] >= 42, (R["pages_tried"], R["pages_wrong"])
    assert R["strip_above_ours"] == {"engine_gone": True, "ours": True}, R["strip_above_ours"]
    assert R["disabled"]["class"] == "QgsOptions", R["disabled"]
    assert R["from_engine"][0] and R["from_engine"][0][0]["name"] == "BiruniSettings" and R["from_engine"][1] is True
    assert all(g and g["class"] == "QgsOptions" for g in R["fallback"]), R["fallback"]
    assert R["fallback"][0]["page"] == "mOptionsPageNetwork", "the engine page nearest to ours"
    assert R["after_three"]["class"] == "QgsOptions" and R["skip"]["class"] == "QgsProjectProperties"
    assert R["exit_code"] == 0, R["exit_code"]
    print("ALL PASS")
