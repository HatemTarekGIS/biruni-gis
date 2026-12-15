"""What Biruni sets in the engine at start (engine_defaults.py), the quiet start page, and a normal exit.

Two starts of the whole program with one profile, on a hidden desktop: the first stores the defaults, the second shows
that they count and that a choice of the user is left alone.
"""
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import QEvent, QObject, QSettings, QTimer
res = {}

class Ticks(QObject):
    n = 0
    def eventFilter(self, o, e):
        if e.type() == QEvent.Type.Timer and o.metaObject().className() == "QDefaultAnimationDriver":
            self.n += 1
        return False

ticks = Ticks()

def work():
    try:
        from qgis.PyQt.QtTest import QTest
        from qgis.PyQt.QtWidgets import QApplication
        from qgis.core import Qgis, QgsProject, QgsSettings, QgsVectorLayer
        app, iface = QApplication.instance(), qgis.utils.iface
        app.installEventFilter(ticks)
        prj = QgsProject.instance()

        def rate():
            ticks.n = 0
            QTest.qWait(1000)
            return ticks.n

        res["start_page"] = qgis.utils.plugins["biruni"].start.isVisible()
        res["ticks"] = [rate()]
        iface.newProject(False)
        res["ticks"].append(rate())
        snap = prj.snappingConfig()
        res["snap"] = [snap.enabled(), int(snap.typeFlag().value), snap.tolerance(), snap.units().name]
        own = QSettings()
        res["check"] = str(own.value("plugin-manager/automatically-check-for-updates")).lower()
        res["feed"] = str(own.value("app/news-feed/items/httpsfeedqgisorg/disabled")).lower()
        from qgis.core import QgsSettingsTree
        if os.environ.get("BG_TURN") == "1":    # the user's own choices
            QgsSettingsTree.node("digitizing").childSetting("default-snap-enabled").setVariantValue(False)
            own.setValue("plugin-manager/automatically-check-for-updates", True)
        prj.addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "a", "memory"))
        QTest.qWait(300)
        res["page_gone"] = not qgis.utils.plugins["biruni"].start.isVisible()
        prj.setDirty(False)
        for layer in prj.mapLayers().values():   # no question about temporary layers on the way out
            layer.setCustomProperty("skipMemoryLayersCheck", 1)
    except Exception:
        res["error"] = traceback.format_exc()
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(res, f, default=str)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    qgis.utils.iface.actionExit().trigger()

qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(4000, work))
'''

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as prof:
    first, shown = run_biruni(INNER, profile=prof, env={"BG_TURN": "1"})
    second, more = run_biruni(INNER, profile=prof)
both = (first, second)
checks = [
    (not (shown + more), "no window reached the user's screen"),
    (not any("error" in r for r in both), "both starts ran to the end " + "".join(r.get("error", "") for r in both)),
    (all(r.get("ticks") == [0, 0] for r in both), f"nothing animates behind the start page {first.get('ticks')}"),
    (first.get("start_page") is True and first.get("page_gone") is True, "the start page shows and goes with a layer"),
    (first.get("snap") == [True, 1, 12.0, "Pixels"], f"a new project snaps: {first.get('snap')}"),
    (first.get("check") == "false" and first.get("feed") == "true", "no requests of its own at start"),
    (second.get("snap", [1])[0] is False and second.get("check") == "true", "what the user chose stays"),
    (all(r.get("exit_code") == 0 for r in both), f"a normal exit with a layer open {[r.get('exit_code') for r in both]}"),
]
for ok, msg in checks:
    print(f"  [{'PASS' if ok else 'FAIL'}] {msg}", flush=True)
bad = [m for ok, m in checks if not ok]
print("ALL PASSED" if not bad else f"{len(bad)} FAILED", both if bad else "", flush=True)
sys.stdout.flush()
os._exit(1 if bad else 0)
