"""Biruni's own surfaces in the whole program, on a hidden desktop: installed at start, opened by the ribbon's commands,
in both themes, and given back when the plugin is unloaded."""
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import QTimer
res = {"errors": []}

def work():
    try:
        from qgis.PyQt.QtTest import QTest
        from qgis.PyQt.QtWidgets import QApplication, QDockWidget
        from qgis.core import QgsApplication, QgsProject, QgsVectorLayer
        from biruni import surfaces
        from biruni.commands import CATALOG
        app, iface = QApplication.instance(), qgis.utils.iface
        mw, plugin = iface.mainWindow(), qgis.utils.plugins["biruni"]
        log = QgsApplication.messageLog()
        log.messageReceived[str, str, __import__("qgis.core", fromlist=["Qgis"]).Qgis.MessageLevel].connect(
            lambda text, tag, level: res["errors"].append(text[:200]) if tag == "Biruni" and level.value == 1 else None)
        iface.newProject(False)
        layer = QgsVectorLayer("Polygon?crs=EPSG:32637&field=use:string&field=area:double", "Parcels", "memory")
        from qgis.core import QgsFeature, QgsGeometry, QgsRectangle
        feats = []
        for i in range(40):
            f = QgsFeature(layer.fields())
            f.setGeometry(QgsGeometry.fromRect(QgsRectangle(i * 20, 0, i * 20 + 18, 18)))
            f.setAttributes([["park", "house"][i % 2], float(i)])
            feats.append(f)
        layer.dataProvider().addFeatures(feats)
        QgsProject.instance().addMapLayer(layer)
        iface.setActiveLayer(layer)
        QTest.qWait(500)
        mod = [o for o in mw.children() if type(o).__name__ == "Surfaces"]
        res["names"], res["installed"] = list(surfaces.NAMES), sorted(mod[0].undo) if mod else []
        for cid in ("select_location", "select_expr", "panel_styling"):
            before = {d.objectName() for d in mw.findChildren(QDockWidget) if d.isVisible()}
            plugin.runner.execute(CATALOG[cid])
            QTest.qWait(700)
            now = [d for d in mw.findChildren(QDockWidget) if d.isVisible()]
            res[cid] = sorted(type(d).__module__ for d in now if type(d).__module__.startswith("biruni.")
                              and type(d).__module__.split(".")[1] in ("select_ui", "style_ui"))
        from qgis.PyQt.QtCore import QPoint, Qt
        canvas = iface.mapCanvas()
        canvas.setExtent(layer.extent())
        canvas.refresh()
        QTest.qWait(800)
        iface.actionIdentify().trigger()
        QTest.qWait(300)
        at = canvas.getCoordinateTransform().transform(9.0, 9.0)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(int(at.x()), int(at.y())))
        QTest.qWait(700)
        res["identify"] = sorted(type(d).__module__ for d in mw.findChildren(QDockWidget) if d.isVisible()
                                 and (type(d).__module__.startswith("biruni.identify_ui") or d.objectName() == "IdentifyResultsDock"))
        table = iface.showAttributeTable(layer)
        QTest.qWait(1200)
        from qgis.PyQt.QtGui import QAction
        tables = [w for w in app.allWidgets() if w.objectName().startswith("QgsAttributeTableDialog/")]
        res["table"] = [bool(w.property("biruniTableLook") is True) for w in tables]
        res["table_title"] = [w.window().windowTitle() for w in tables]
        res["table_select"] = [a.objectName() for w in tables for a in w.findChildren(QAction)
                               if a.objectName() in ("BiruniTableSelect", "mActionExpressionSelect") and a.isVisible()]
        shot = os.environ.get("TABLE_SHOT")
        if shot:
            tables[0].window().grab().save(shot)
        for mode in ("dark", "light"):
            plugin.theme.set_mode(mode)
            QTest.qWait(300)
        res["table_lives"] = [bool(w.property("biruniTableLook") is True) for w in tables]
        for w in tables:
            w.window().close()
        tables = table = None
        QTest.qWait(300)
        res["dialogs"] = [type(w).__name__ for w in app.topLevelWidgets() if w.isVisible() and w is not mw and w.isWindow()
                          and w.windowTitle()]
        layer = None
        QgsProject.instance().clear()
        qgis.utils.unloadPlugin("biruni")
        QTest.qWait(400)
        res["left"] = sorted({type(d).__module__ for d in mw.findChildren(QDockWidget)
                              if type(d).__module__.startswith("biruni.") and d.isVisible()})
        res["unloaded"] = "biruni" not in qgis.utils.plugins
    except Exception:
        res["trace"] = traceback.format_exc()
    with open(os.environ["BG_OUT"], "w", encoding="utf-8") as fh:
        json.dump(res, fh)
    from qgis.core import QgsProject
    QgsProject.instance().clear()
    qgis.utils.iface.actionExit().trigger()

QTimer.singleShot(6000, work)
'''

fails = 0


def check(ok, text):
    global fails
    fails += not ok
    print("PASS" if ok else "FAIL", text)


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    res, shown = run_biruni(INNER, 180, os.path.join(tmp, "profile"), {"BIRUNI_NO_LIVE": "1"})
    print({k: v for k, v in (res or {}).items()})
    res = res or {}
    check("trace" not in res, "the run ended without an error")
    check(res.get("installed") == sorted(res.get("names", ["?"])), "every surface is installed")
    check(any("select_ui" in m for m in res.get("select_location", [])), "By Location opens Biruni's window")
    check(any("select_ui" in m for m in res.get("select_expr", [])), "By Attributes opens Biruni's window")
    check(any("style_ui" in m for m in res.get("panel_styling", [])), "Styling opens Biruni's panel")
    check(res.get("identify") == ["biruni.identify_ui.dock"], "a click with Identify opens Biruni's card, not the engine's results")
    check(res.get("table") == [True] and res.get("table_lives") == [True], "the attribute table wears Biruni's look, also after a theme switch")
    check("Parcels" in "".join(res.get("table_title", [])) and "40" in "".join(res.get("table_title", [])), "its title names the layer and counts")
    check(res.get("table_select") == ["BiruniTableSelect"], "its selection button opens Biruni's window")
    check(not res.get("dialogs"), "no window of the engine came up beside them")
    check(not res.get("errors"), "no warning in the log")
    check(res.get("unloaded") and not res.get("left"), "unloaded: nothing of ours is left")
    check(not shown, "nothing reached the screen")
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
