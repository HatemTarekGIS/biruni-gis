r"""The whole program with its real tool window: tools opened from Biruni's own door, checked, run, their result page
used, the window closed; again and again, in English and Arabic. Pictures go to the folder in SHOTS, when it is set.

Run:  engine\bin\python-qgis.bat tests\test_tool_window_app.py   (a hidden Windows desktop, an empty profile)
"""
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import gc, json, os, traceback, time, sys
import qgis.utils
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QAbstractButton, QApplication

R = {"errors": [], "steps": [], "names": [], "messages": []}
SHOTS = os.environ.get("BG_SHOTS", "")
hook0 = sys.excepthook


def hook(kind, value, tb):
    R["errors"].append("".join(traceback.format_exception(kind, value, tb))[-900:])


def say():
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(R, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])


def spin(seconds):
    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def until(what, seconds=30):
    end = time.time() + seconds
    while time.time() < end and not what():
        spin(0.05)
    return bool(what())


def shot(widget, name):
    if SHOTS:
        widget.grab().save(os.path.join(SHOTS, name + ".png"))


def polygons(name, bad=False):
    layer = QgsVectorLayer("Polygon?crs=EPSG:32636&field=id:integer&field=owner:string(40)", name, "memory")
    rows = []
    for i in range(12):
        x = 330000 + (i % 4) * 60
        y = 3300000 + (i // 4) * 60
        ring = [(x, y), (x + 50, y), (x + 50, y + 50), (x, y + 50), (x, y)]
        if bad and i == 5:
            ring = [(x, y), (x + 50, y + 50), (x + 50, y), (x, y + 50), (x, y)]
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt("POLYGON((" + ",".join(f"{a} {b}" for a, b in ring) + "))"))
        f.setAttributes([i, f"owner {i}"])
        rows.append(f)
    layer.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(layer)
    return layer


def go():
    try:
        sys.excepthook = hook
        QgsApplication.messageLog().messageReceived.connect(
            lambda m, t, level, *a: int(getattr(level, "value", level)) in (1, 2) and R["messages"].append([t, m[:300]]))
        from biruni import tool_window
        plugin = qgis.utils.plugins["biruni"]
        window = qgis.utils.iface.mainWindow()
        window.resize(1600, 900)
        good, bad = polygons("parcels"), polygons("old < plan", bad=True)
        plain = QgsVectorLayer("Point?field=id:integer", "no system", "memory")
        point = QgsFeature(plain.fields())
        point.setGeometry(QgsGeometry.fromWkt("POINT(330000 3300000)"))
        plain.dataProvider().addFeatures([point])
        plain.setCrs(QgsCoordinateReferenceSystem())
        QgsProject.instance().addMapLayer(plain)
        plain.setCrs(QgsCoordinateReferenceSystem())
        qgis.utils.iface.setActiveLayer(good)
        qgis.utils.iface.mapCanvas().setExtent(good.extent())
        R["enabled"] = tool_window.enabled()

        def opened(tool):
            before = QApplication.allWidgets()          # held: the number of a wrapper that is gone is given again
            plugin.runner.open_algorithm(tool)
            gc.collect()
            spin(0.8)
            found = [w for w in QApplication.allWidgets() if w not in before and w.isVisible()
                     and tool_window.dressing(w) is not None]
            if not found:
                R["messages"].append(["new windows", str([(type(w).__name__, w.metaObject().className(), w.windowTitle())
                                      for w in QApplication.topLevelWidgets() if w not in before and w.isVisible()])])
            return found[0] if found else None

        plans = [("native:buffer", good, {"DISTANCE": 5}), ("native:centroids", bad, {}), ("native:buffer", plain, {}),
                 ("gdal:hillshade", None, {}), ("biruni:numberfeatures", good, {}), ("native:dissolve", good, {})]
        for turn in range(2):
            for k, (tool, layer, values) in enumerate(plans):
                w = opened(tool)
                if w is None:
                    R["steps"].append([tool, "no window"])
                    continue
                d = tool_window.dressing(w)
                if layer is not None:
                    d.host.set_value("INPUT", layer.id())
                for name, value in values.items():
                    d.host.set_value(name, value)
                spin(1.2)
                found = [f.id for f in d.findings]
                if turn == 0:
                    shot(w.window(), f"{k}_form")
                step = [tool, layer.name() if layer else "", found]
                if w.runButton().isEnabled() and layer is not None and "invalid-shapes" not in found:
                    count = len(QgsProject.instance().mapLayers())
                    w.runAlgorithm()
                    until(lambda: not w.isRunning() and d.record is not None, 40)
                    spin(0.8)
                    step += [bool(d.record and d.record.ok), len(QgsProject.instance().mapLayers()) - count]
                    if turn == 0:
                        shot(w.window(), f"{k}_result")
                R["steps"].append(step)
                w.close()
                del w, d
                gc.collect()
                spin(0.4)
        R["names"] = sorted(x.name() for x in QgsProject.instance().mapLayers().values())
        dock = plugin.toolbox
        if dock is not None:
            dock.show()
            dock.raise_()
            spin(2)
            R["recent"] = len(getattr(dock, "_runs", []))
            shot(dock, "toolbox")
        shot(window, "window")
    except Exception:
        R["errors"].append(traceback.format_exc()[-1500:])
    QgsProject.instance().clear()
    QgsProject.instance().setDirty(False)
    say()
    QApplication.instance().quit()


qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(4000, go))
'''

for lang in ("en", "ar"):
    base = tempfile.mkdtemp(prefix="biruni_tool_")
    env = {}
    for name in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        env[name] = os.path.join(base, name.lower())
        os.makedirs(env[name], exist_ok=True)
    profile = os.path.join(base, "profile")
    ini = os.path.join(profile, "profiles", "default", "QGIS")
    os.makedirs(ini)
    with open(os.path.join(ini, "QGIS4.ini"), "w") as f:
        f.write(f"[locale]\noverrideFlag=true\nuserLocale={lang}\n")
    if os.environ.get("SHOTS"):
        env["BG_SHOTS"] = os.path.join(os.path.abspath(os.environ["SHOTS"]), lang)
        os.makedirs(env["BG_SHOTS"], exist_ok=True)
    R, shown = run_biruni(INNER, timeout=200, env=env, profile=profile)
    print(lang, R, flush=True)
    assert not shown, f"windows reached the screen: {shown}"
    assert not R.get("errors"), R["errors"]
    assert R["enabled"] and len(R["steps"]) == 12, R["steps"]
    for tool, _layer, found, *ran in R["steps"]:
        if _layer == "no system":
            assert "no-crs" in found and not ran, (tool, found)
        elif _layer == "old < plan":
            assert "invalid-shapes" in found, (tool, found)
        elif _layer:
            assert ran == [True, 1], (tool, _layer, found, ran)
    assert len(set(R["names"])) == len(R["names"]), R["names"]
print("ALL PASS")
