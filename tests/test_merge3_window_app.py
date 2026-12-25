"""Proof 15: the window inside the whole program, on a hidden desktop. It opens beside the map without blocking it,
draws the three shapes on the main canvas in the layer's system and in another project system, follows a live theme
switch, and takes its shapes away on close and when the layer leaves.

Run:  engine\\bin\\python-qgis.bat tests\\test_merge3_window_app.py   (nothing reaches the screen)
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "scripts/dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r"""
import json, os, sys, traceback
import qgis.utils
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsVectorLayer


def check():
    R = {}
    try:
        sys.path.insert(0, TESTS)
        import merge3_window_fixtures as fx
        from biruni.merge3 import ui
        p = qgis.utils.plugins["biruni"]
        prj = QgsProject.instance()
        canvas = p.iface.mapCanvas()
        out = {}
        for crs in ("EPSG:32637", "EPSG:4326"):
            layer = QgsVectorLayer("Polygon?crs=EPSG:32637", "parcels", "memory")
            prj.addMapLayer(layer)
            QTest.qWait(800)      # the first layer of an empty project brings its system a moment later
            prj.setCrs(QgsCoordinateReferenceSystem(crs))      # after the layer: a first layer brings its own
            canvas.setDestinationCrs(QgsCoordinateReferenceSystem(crs))
            QTest.qWait(500)
            plan = fx.shape_clash("en")
            win = ui.open_window(p, "Bring back an edited copy", [("Parcels", layer.id(), plan)], lambda *_a: None)
            QTest.qWait(500)
            before = len(canvas.scene().items())
            card = win.questions.cards()[0]
            card.picked.emit(card)
            QTest.qWait(500)
            r = {"modeless": not win.isModal() and win.isVisible(), "system": canvas.mapSettings().destinationCrs().authid(), "bands": len(win.shapes.bands),
                 "added": len(canvas.scene().items()) - before, "width": win.width(),
                 "height_fits": win.height() <= win.screen().availableGeometry().height(),
                 "extent": canvas.extent().width()}
            sheet = win.styleSheet()
            was = p.theme.mode()
            p.theme.set_mode("light" if p.theme.is_dark() else "dark")
            QTest.qWait(400)
            r["restyled"] = win.styleSheet() != sheet
            p.theme.set_mode(was)
            prj.removeMapLayer(layer.id())
            QTest.qWait(300)
            r["gone_with_layer"] = not win.shapes.bands
            card.picked.emit(card)
            QTest.qWait(200)
            count = len(canvas.scene().items())
            win.close()
            QTest.qWait(300)
            r["gone_on_close"] = count - len(canvas.scene().items())
            out[crs] = r
        R["runs"] = out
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

result, shown = run_biruni(f"TESTS = {str(HERE)!r}\n" + INNER, timeout=150)
print(result, flush=True)
assert not shown, f"windows reached the screen: {shown}"
assert not result.get("error"), result.get("error")
for crs, r in result["runs"].items():
    assert r["modeless"] and r["bands"] == 3 and r["added"] >= 3, f"{crs}: three shapes beside a free map {r}"
    assert r["system"] == crs, f"{crs}: the map's system {r}"
    assert r["width"] == 520 and r["height_fits"], f"{crs}: size {r}"
    assert r["restyled"] and r["gone_with_layer"] and r["gone_on_close"] >= 3, f"{crs}: theme and cleanup {r}"
assert result["runs"]["EPSG:4326"]["extent"] < 1 < result["runs"]["EPSG:32637"]["extent"], "zoomed in each system"
print("ALL PASS")
