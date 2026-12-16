r"""IDENTIFY in the whole program, on a hidden Windows desktop (scripts\dev\hidden_app.py): the package installs on the live
plugin, the engine's real identify tool arrives under the class name the controller waits for and is swapped for ours,
a real mouse click on the map gives the card, the engine's results dock is hidden again, "Detailed results" brings the
engine's tool back, the card follows a theme switch, unload gives the canvas to Pan, and the program ends with code 0
with no window on the user's desktop.

Run:  python tests\test_identify_app.py      (starts qgis-bin.exe on its own hidden desktop; one run at a time)
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import Qt, QTimer, QPoint
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDockWidget
res = {"classes": []}

def finish():
    from qgis.core import QgsProject
    QgsProject.instance().clear()
    out = os.environ["BG_OUT"]
    with open(out + ".tmp", "w", encoding="utf-8") as f:
        json.dump(res, f)
    os.replace(out + ".tmp", out)
    qgis.utils.iface.actionExit().trigger()

def work():
    try:
        from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer
        iface = qgis.utils.iface
        plugin = qgis.utils.plugins["biruni"]
        mw, canvas = iface.mainWindow(), iface.mapCanvas()
        res["boot_time_ms"] = None

        def cls():
            t = canvas.mapTool()
            return t.metaObject().className() if t is not None else ""

        def seen(new, old):
            res["classes"].append(new.metaObject().className() if new is not None else "")
        canvas.mapToolSet.connect(seen)

        layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string&field=built:date&field=price:double", "Parcels", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(30, 30), QgsPointXY(30.001, 30), QgsPointXY(30.001, 30.001), QgsPointXY(30, 30.001), QgsPointXY(30, 30)]]))
        from qgis.PyQt.QtCore import QDate
        f.setAttributes(["Parcel 1042", QDate(2026, 3, 12), 1250.5])
        layer.dataProvider().addFeatures([f])
        QgsProject.instance().addMapLayer(layer)
        canvas.setExtent(QgsRectangle(29.9995, 29.9996, 30.0016, 30.0014))
        canvas.refresh()
        QTest.qWait(800)

        from biruni import identify_ui
        undo = identify_ui.install(plugin)
        controller = plugin.__dict__["_identify_ui"]["controller"]
        QTest.qWait(200)

        iface.actionIdentify().trigger()
        QTest.qWait(500)
        res["engine_class_seen"] = res["classes"][:1]
        res["after_swap"] = cls()
        res["swaps"] = controller.swaps()
        stock = mw.findChild(QDockWidget, "IdentifyResultsDock")
        res["stock_exists"] = stock is not None
        res["stock_visible_after_swap"] = bool(stock is not None and stock.isVisible())
        res["action_checked"] = iface.actionIdentify().isChecked()

        p = canvas.mapSettings().mapToPixel().transform(QgsPointXY(30.0005, 30.0005))
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(p.x()), int(p.y())))
        QTest.qWait(600)
        dock = plugin.__dict__["_identify_ui"]["dock"]
        res["dock"] = dock is not None
        res["count"] = dock.count() if dock is not None else -1
        res["title"] = dock.card.title.text() if dock is not None and dock.card is not None else ""
        res["rows"] = [(r.label, r.value_text()) for r in dock.card.rows] if dock is not None and dock.card is not None else []
        res["dock_visible"] = bool(dock is not None and dock.isVisible())
        res["tabbed_with"] = [d.objectName() for d in mw.tabifiedDockWidgets(dock)] if dock is not None else []
        res["stock_visible_after_click"] = bool(stock is not None and stock.isVisible())
        res["card_png"] = None

        plugin.theme.set_mode("dark")
        QTest.qWait(300)
        res["dark_sheet_ok"] = "#1B1F24".lower() in dock.root.styleSheet().lower()
        plugin.theme.set_mode("light")
        QTest.qWait(200)
        res["light_sheet_ok"] = "#F3F5F7".lower() in dock.root.styleSheet().lower()

        dock.detailed_button.click()
        QTest.qWait(500)
        res["after_detailed"] = cls()
        iface.actionPan().trigger()
        QTest.qWait(200)
        iface.actionIdentify().trigger()
        QTest.qWait(500)
        res["after_second_identify"] = cls()
        res["swaps_final"] = controller.swaps()

        undo()
        QTest.qWait(300)
        res["after_unload"] = cls()
        res["dock_gone"] = mw.findChild(QDockWidget, "BiruniIdentify") is None
        res["state_cleared"] = plugin.__dict__["_identify_ui"]["controller"] is None
        QgsProject.instance().clear()
        QTest.qWait(200)
    except Exception:
        res["error"] = traceback.format_exc()
    QTimer.singleShot(100, finish)

qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(3500, work))
'''

if __name__ == "__main__":
    result, shown = run_biruni(INNER, timeout=120)
    print(result)
    bad = 0

    def check(ok, what):
        global bad
        print(("PASS " if ok else "FAIL ") + what, flush=True)
        bad += not ok

    check("error" not in result, f"no error in the program ({result.get('error', '')[-300:]})")
    check(result.get("engine_class_seen") == ["QgsMapToolIdentifyAction"], f"the engine's real tool arrives as QgsMapToolIdentifyAction ({result.get('engine_class_seen')})")
    check(result.get("after_swap") == "BiruniIdentifyTool" and result.get("swaps") == 1, f"and is swapped for ours, once ({result.get('after_swap')}, {result.get('swaps')})")
    check(result.get("action_checked") is True, "the identify action stays checked")
    check(result.get("stock_visible_after_swap") is False, f"the engine's results dock does not show (exists: {result.get('stock_exists')})")
    check(result.get("count") == 1 and result.get("title") == "Parcel 1042", f"a real click gives the card ({result.get('count')}, {result.get('title')!r})")
    check(("Built", "12 March 2026") in [tuple(r) for r in result.get("rows", [])], f"with the values as a person reads them ({result.get('rows')})")
    check(result.get("dock_visible") is True and result.get("stock_visible_after_click") is False, "the card is open and the engine's dock stays closed")
    check(result.get("dark_sheet_ok") and result.get("light_sheet_ok"), "the card follows a live theme switch")
    check(result.get("after_detailed") == "QgsMapToolIdentifyAction", f"Detailed results brings the engine's tool back ({result.get('after_detailed')})")
    check(result.get("after_second_identify") == "BiruniIdentifyTool", f"the next identify is ours again ({result.get('after_second_identify')})")
    check(result.get("after_unload") == "QgsMapToolPan" or result.get("after_unload", "").startswith("QgsMapToolPan"), f"unload hands the canvas to Pan ({result.get('after_unload')})")
    check(result.get("dock_gone") and result.get("state_cleared"), "the card's dock is gone after unload")
    check(result.get("exit_code") == 0, f"the program ends with code 0 ({result.get('exit_code')})")
    check(not shown, f"no window reached the user's desktop ({shown})")
    print("ALL PASSED" if not bad else f"{bad} FAILED", flush=True)
    sys.exit(bool(bad))
