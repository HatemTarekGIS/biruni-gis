"""SELECT in the whole application, on a hidden desktop: the window opens beside the toolbox, counts, selects, the engine's
select actions are ours until unload, and the program ends cleanly.

Run:  engine\\bin\\python-qgis.bat tests\\test_select_app.py   (a hidden Windows desktop; nothing reaches the screen)
Set SELECT_SHOTS to a folder to keep two pictures of the real window.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/dev"))
from hidden_app import run_biruni

SHOTS = os.environ.get("SELECT_SHOTS", "")
INNER = r"""
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QDockWidget
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer

SHOTS = __SHOTS__


def layer(kind, name, wkts):
    lyr = QgsVectorLayer(kind + "?crs=EPSG:32636&field=id:integer&field=use:string", name, "memory")
    feats = []
    for i, w in enumerate(wkts):
        f = QgsFeature(lyr.fields())
        f.setAttributes([i, "park" if i % 2 else "road"])
        f.setGeometry(QgsGeometry.fromWkt(w))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def wait_fresh(dock, limit=8000):
    waited = 0
    while waited < limit and not (dock._fresh and not dock._jobs.busy()):
        QTest.qWait(50)
        waited += 50
    return waited


def check():
    R = {"steps": []}
    try:
        from biruni import select_ui
        from biruni.select_ui.spec import Condition, Group
        p = qgis.utils.plugins["biruni"]
        mw = p.iface.mainWindow()
        polys = ["POLYGON((%d 0,%d 0,%d 90,%d 90,%d 0))" % (x, x + 90, x + 90, x, x) for x in range(0, 1000, 100)]
        lines = ["LINESTRING(%d 45,%d 45)" % (x + 20, x + 60) if i % 3 else "LINESTRING(%d 500,%d 600)" % (x, x) for i, x in enumerate(range(0, 1000, 100))]
        parcels = layer("Polygon", "Parcels", polys)
        roads = layer("LineString", "Roads", lines)
        p.iface.setActiveLayer(roads)
        QTest.qWait(500)
        R["engine_actions"] = [mw.findChild(QAction, n) is not None for n in ("mActionSelectByExpression", "mActionSelectByForm")]
        undo = select_ui.install(p)
        st = p.__dict__["_select_ui"]["standins"]
        R["standins"] = st.installed()
        R["engine_hidden"] = [not mw.findChild(QAction, n).isVisible() for n in ("mActionSelectByExpression", "mActionSelectByForm")]
        ours = st._items[1].action
        ours.trigger()
        QTest.qWait(600)
        dock = p.__dict__["_select_ui"]["dock"]
        R["opened"] = dock is not None and dock.isVisible()
        R["tab"] = dock.tabs.current()
        R["target"] = dock.spec.target == roads.id()
        R["docks"] = sorted(d.objectName() for d in mw.findChildren(QDockWidget) if d.objectName() in ("BiruniSelect", "BiruniToolbox") and d.isVisible())
        dock.data_tab.set_group(Group("all", [Condition("use", "is", ["park"])]))
        dock._data_changed()
        wait_fresh(dock)
        R["data_count"] = list(dock._last)
        dock._apply()
        QTest.qWait(200)
        R["selected_data"] = roads.selectedFeatureCount()
        select_ui.open(p, "location", roads.id())
        QTest.qWait(300)
        dock.data_tab.clear()
        dock.location_tab.cards.chosen.emit("intersect")
        wait_fresh(dock)
        R["loc_count"] = list(dock._last)
        if SHOTS:
            dock.root.grab().save(os.path.join(SHOTS, "app_location.png"))
        dock.show_map.setChecked(True)
        p.theme.set_mode("dark")
        QTest.qWait(300)
        if SHOTS:
            dock.root.grab().save(os.path.join(SHOTS, "app_location_dark.png"))
        p.theme.set_mode("light")
        QTest.qWait(200)
        roads.removeSelection()
        select_ui.close(p)
        QTest.qWait(300)
        R["after_unload"] = {"dock_gone": mw.findChild(QDockWidget, "BiruniSelect") is None,
                             "engine_back": [mw.findChild(QAction, n).isVisible() for n in ("mActionSelectByExpression", "mActionSelectByForm")]}
        undo()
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
assert result["engine_actions"] == [True, True], "the engine's select actions exist"
assert result["standins"] == [True, True], "both covered"
assert result["engine_hidden"] == [True, True]
assert result["opened"] and result["tab"] == "data" and result["target"], "Select by values opens the Data tab on the active layer"
assert result["data_count"] == [5, 10], result["data_count"]
assert result["selected_data"] == 5, result["selected_data"]
assert result["loc_count"][1] == 10 and 0 < result["loc_count"][0] <= 10, result["loc_count"]
assert result["after_unload"]["dock_gone"] and result["after_unload"]["engine_back"] == [True, True], result["after_unload"]
assert result["exit_code"] == 0, f"exit code {result['exit_code']}"
print("ALL PASS")
