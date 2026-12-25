r"""The whole program: the engine's window that asks for the coordinate system of a layer without one is closed, again
and again. The engine deletes it itself, and Biruni (which had put its strip in it) must know that it is gone.
0.8.0 ended here with an access violation.

Run:  engine\bin\python-qgis.bat tests\test_engine_dialog_gone_app.py   (a hidden Windows desktop, an empty profile)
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
from qgis.core import QgsProject, QgsSettingsTree, QgsVectorFileWriter, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QFrame, QPushButton

R = {"rounds": 0, "asked": [], "chosen": 0, "crs": []}
way = "strip"


def say():
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(R, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])


def click(button):
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def answer():
    w = QApplication.activeModalWidget()
    if w is None:
        return
    name = w.metaObject().className()
    if type(w).__name__ == "ChooserDialog":             # Biruni's own window, above the engine's
        if not w.search.text():
            w.search.setText("32636")
        elif w.selected is not None and w.selected.code == "EPSG:32636":
            R["chosen"] += 1
            QTimer.singleShot(0, lambda: click(w.ok))
        else:
            w.select("EPSG:32636")
        return
    if name != "QgsProjectionSelectionDialog":
        return
    R["asked"].append(name)
    strip = [f for f in w.findChildren(QFrame) if f.objectName() == "BiruniCrsStrip"]
    if way == "strip" and strip:                        # as the user does: "Choose with Biruni", a system, OK
        button = strip[0].findChild(QPushButton)
        QTimer.singleShot(0, lambda: click(button))     # not from here: a timer does not fire inside itself
    else:
        w.reject()


def check():
    global way
    try:
        iface = qgis.utils.iface
        path = os.path.join(os.environ["TEMP"], "bare.shp")
        memory = QgsVectorLayer("Point?crs=EPSG:4326", "bare", "memory")
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "ESRI Shapefile"
        QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
        os.remove(path[:-4] + ".prj")
        QgsSettingsTree.node("crs").childSetting("unknown-crs-behavior").setVariantValue("PromptUserForCrs")
        for i in range(10):
            way = "strip" if i < 6 else "close"
            timer = QTimer()
            timer.timeout.connect(answer)
            timer.start(400 if way == "strip" else 1)       # 1 ms: closed before anything else had its turn
            layer = iface.addVectorLayer(path, f"bare {i}", "ogr")
            timer.stop()
            QTest.qWait(500)
            R["crs"].append(layer.crs().authid())
            R["rounds"] += 1
    except Exception:
        R["error"] = traceback.format_exc()
    QgsProject.instance().clear()
    QgsProject.instance().setDirty(False)
    say()
    QApplication.instance().quit()


qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(3500, check))
'''

base = tempfile.mkdtemp(prefix="biruni_gone_")
env = {}
for name in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "QGIS_CUSTOM_CONFIG_PATH"):
    env[name] = os.path.join(base, name.lower())
    os.makedirs(env[name], exist_ok=True)
R, shown = run_biruni(INNER, timeout=120, env=env)
print(R, flush=True)
assert not shown, f"windows reached the screen: {shown}"
assert not R.get("error"), R["error"]
assert R["rounds"] == 10 and R["chosen"] >= 6 and len(R["asked"]) >= 10, R
assert R["crs"][:6] == ["EPSG:32636"] * 6, R
print("ALL PASS")
