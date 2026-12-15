"""Exercise real menu bindings and the engine's map tool group on a hidden desktop."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/dev"))
from hidden_app import run_biruni

INNER = r"""
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMenu
from qgis.core import QgsProject, QgsVectorLayer
from time import perf_counter


def check():
    result = {}
    try:
        from biruni.menus.built import BuiltMenu, live
        from biruni.menus.keys import shortcut
        from biruni.menus.testing import rows, timings, trigger
        p = qgis.utils.plugins["biruni"]
        window = p.iface.mainWindow()
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "Points", "memory")
        QgsProject.instance().addMapLayer(layer)
        p.iface.setActiveLayer(layer)
        QTest.qWait(800)
        tools, errors, stats = [], [], {}
        result["errors"], result["menus"], result["tools"] = errors, stats, tools
        pan = p.runner.qaction("mActionPan")
        pan.trigger()
        pan_tool = p.iface.mapCanvas().mapTool()
        for key in ("file", "help", "workspace", "language", "all", "select", "measure", "cad_more", "open_data",
                    "new_layer", "map_stops", "saved_selections", "my_country", "basemap", "map_products",
                    "autosave", "check_updates"):
            menu = BuiltMenu(p, key, window)
            start = perf_counter()
            menu.prepare()
            cold = round((perf_counter() - start) * 1000, 2)
            menu.ensurePolished()
            warm = timings(menu, 49)
            stats[key] = [cold, round(max(warm), 2), menu.sizeHint().height(), len(menu.actions()), menu.failures]
            if menu.failures or not menu.actions() or menu.sizeHint().height() > 768 or cold >= 50 or max(warm) >= 8:
                errors.append(key)
            for action in rows(menu):
                row = action.menu_row
                if row.submenu:
                    original = window.findChild(QMenu, row.submenu)
                    before = original.title()
                    action.menu().aboutToShow.emit()
                    if original.title() != before or action.menu().actions() != original.actions():
                        errors.append(row.submenu)
                    continue
                qa = live(p, row)
                if action.shortcut().toString() or not action.text().endswith(shortcut(qa)):
                    errors.append("key " + row.key)
                if key in ("select", "measure") and qa and qa.isEnabled():
                    trigger(action)
                    QTest.qWait(50)
                    if not qa.isChecked():
                        errors.append("active " + row.key)
                    pan.trigger()
                    QTest.qWait(50)
                    if qa.isChecked() or not pan.isChecked() or p.iface.mapCanvas().mapTool() != pan_tool:
                        errors.append("pan " + row.key)
                    tools.append(row.key)
        for group in ("measure", "select"):
            button = next(b for b in p.shell.ribbon.buttons if b.cmd.id == group)
            if button.variant().id != p.menu_host.variants[group]:
                errors.append("variant " + group)
            button.click()
            QTest.qWait(50)
            if not p.runner.qaction(button.variant().action).isChecked():
                errors.append("split " + group)
            pan.trigger()
        placed = {b.cmd.id for b in p.shell.ribbon.buttons}
        result["missing"] = sorted({"activity_report", "timesheet", "smart_table", "open_arcgis", "my_country"} - placed)
        keys = {}
        for action in window.actions():
            if action.isEnabled() and action.isVisible():
                for seq in action.shortcuts():
                    if not seq.isEmpty():
                        keys.setdefault(seq.toString(), []).append(action.objectName() or action.text())
        result["duplicates"] = {key: names for key, names in keys.items() if len(names) > 1}
    except Exception:
        result["error"] = traceback.format_exc()
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(result, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    os._exit(0)


def ready():
    QTimer.singleShot(3500, check)


qgis.utils.iface.initializationCompleted.connect(ready)
"""

result, shown = run_biruni(INNER)
print(result, flush=True)
assert not shown and not result.get("error") and not result["errors"] and not result["duplicates"]
assert len(result["tools"]) == 8 and not result["missing"]
print("ALL PASS")
