"""STYLE in the whole application, on a hidden desktop: opening the engine's Layer Styling dock shows ours, a card styles the
layer and undo takes it back, "Advanced options" shows the stock dock, unload gives the stock dock back, the program ends cleanly.

Run:  engine\\bin\\python-qgis.bat tests\\test_style_app.py   (a hidden Windows desktop; nothing reaches the screen)
Set STYLE_SHOTS to a folder to keep pictures of the real dock.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/dev"))
from hidden_app import run_biruni

SHOTS = os.environ.get("STYLE_SHOTS", "")
INNER = r"""
import json, os, time, traceback
import qgis.utils
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QDockWidget
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer

SHOTS = __SHOTS__


def parcels():
    lyr = QgsVectorLayer("Polygon?crs=EPSG:32636&field=id:integer&field=use:string&field=area:double", "Parcels", "memory")
    feats = []
    for i in range(300):
        x, y = (i % 20) * 100, (i // 20) * 100
        f = QgsFeature(lyr.fields())
        f.setAttributes([i, ("park", "road", "school", "market")[i % 4], float(i % 37) * 10])
        f.setGeometry(QgsGeometry.fromWkt("POLYGON((%d %d,%d %d,%d %d,%d %d,%d %d))" % (x, y, x + 80, y, x + 80, y + 80, x, y + 80, x, y)))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def until(pred, limit=6000):
    waited = 0
    while waited < limit and not pred():
        QTest.qWait(50)
        waited += 50
    return pred()


def check():
    R = {}
    try:
        from biruni import style_ui
        p = qgis.utils.plugins["biruni"]
        mw = p.iface.mainWindow()
        stock = mw.findChild(QDockWidget, "LayerStyling")
        R["stock_exists"] = stock is not None
        R["stock_was_visible"] = bool(stock is not None and stock.isVisible())
        lyr = parcels()
        p.iface.setActiveLayer(lyr)
        QTest.qWait(400)
        t0 = time.perf_counter()
        undo = style_ui.install(p)
        R["install_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        QTest.qWait(300)
        R["heavy_imported_by_install"] = "biruni.style_ui.dock" in __import__("sys").modules
        stock.show()
        until(lambda: mw.findChild(QDockWidget, "BiruniStyle") is not None and mw.findChild(QDockWidget, "BiruniStyle").isVisible())
        QTest.qWait(300)
        dock = mw.findChild(QDockWidget, "BiruniStyle")
        R["ours_shown"] = bool(dock is not None and dock.isVisible())
        R["stock_closed"] = stock.isHidden()
        until(lambda: bool(dock._profile))
        R["layer"] = dock.layer_id() == lyr.id()
        R["suggestions"] = [(s.card, s.field) for s in dock.suggestions()]
        before = lyr.renderer().type()
        t0 = time.perf_counter()
        dock.choose("type", "use")
        until(lambda: lyr.renderer().type() == "categorizedSymbol")
        R["card_ms"] = round((time.perf_counter() - t0) * 1000)
        R["renderer"] = [before, lyr.renderer().type(), len(lyr.renderer().categories())]
        QTest.qWait(300)
        if SHOTS:
            dock.grab().save(os.path.join(SHOTS, "app_type_light.png"))
        p.theme.set_mode("dark")
        QTest.qWait(300)
        if SHOTS:
            dock.grab().save(os.path.join(SHOTS, "app_type_dark.png"))
        p.theme.set_mode("light")
        QTest.qWait(200)
        dock.undo_last()
        QTest.qWait(300)
        R["undo"] = lyr.renderer().type()
        dock.advanced_btn.click()
        QTest.qWait(400)
        R["advanced_stock_visible"] = stock.isVisible()
        stock.hide()
        QTest.qWait(400)
        R["stock_closed_again"] = stock.isHidden()
        undo()
        QTest.qWait(400)
        style_ui.close(p)
        QTest.qWait(300)
        R["dock_gone_after_unload"] = mw.findChild(QDockWidget, "BiruniStyle") is None
        R["stock_same_object"] = mw.findChild(QDockWidget, "LayerStyling") is stock
        stock.show()
        QTest.qWait(500)
        R["stock_opens_after_unload"] = bool(stock.isVisible()) and mw.findChild(QDockWidget, "BiruniStyle") is None
        stock.setVisible(R["stock_was_visible"])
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
""".replace("__SHOTS__", repr(SHOTS))

result, shown = run_biruni(INNER, timeout=150)
print(result, flush=True)
assert not shown, f"windows reached the screen: {shown}"
assert not result.get("error"), result.get("error")
assert result["stock_exists"], "the engine has its Layer Styling dock"
assert result["ours_shown"] and result["stock_closed"], "opening the stock dock shows ours and closes it"
assert result["layer"], "ours opened on the active layer"
assert result["renderer"][1] == "categorizedSymbol" and result["renderer"][2] >= 4, result["renderer"]
assert result["undo"] == result["renderer"][0], "undo gives the first renderer back"
assert result["advanced_stock_visible"] and result["stock_closed_again"], "Advanced options shows the stock dock, it closes again"
assert result["dock_gone_after_unload"] and result["stock_same_object"], "unload removes ours, the stock dock is the same object"
assert result["stock_opens_after_unload"], "after unload the stock dock opens and stays"
assert result["exit_code"] == 0, f"exit code {result['exit_code']}"
print("ALL PASS")
