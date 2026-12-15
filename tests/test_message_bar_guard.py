"""A button in a message stays safe to press after Python's cycle collector has run (bar_guard.py).

Runs the real program (qgis-bin on a hidden desktop, an empty profile): only there is the message bar made by the engine, which
is what the crash needs. Nothing is clicked before its handler is known to be alive, so a failure is reported, not a
crash. The first check shows that the danger is real without the guard: if it ever stops being true (a fixed PyQt), the
guard can go.
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ENG = os.path.join(ROOT, "engine")
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import HiddenApp, on_screen  # noqa: E402

shown = []  # windows that reached the user's screen: none may

INNER = r'''
import gc, json, os, sys, time, traceback, weakref
res = {}
try:
    sys.path.insert(0, os.path.join(os.environ["BG_ROOT"], "app", "plugins"))
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QPushButton
    from qgis.core import Qgis
    from qgis.utils import iface
    from biruni import bar_guard
    from biruni.i18n import tr
    from biruni.support import Support

    def message(name, hits):
        bar = iface.messageBar()
        item = bar.createMessage("T", "x")
        b = QPushButton("Go")
        b.setObjectName(name)
        f = lambda: (hits.append(name), bar.popWidget(item))
        b.clicked.connect(f)
        item.layout().addWidget(b)
        bar.pushWidget(item, Qgis.MessageLevel.Info, 0)
        return weakref.ref(f)

    def button(name):
        return next((w for w in QApplication.allWidgets() if isinstance(w, QPushButton) and w.objectName() == name), None)

    def settle():
        for _ in range(3):
            gc.collect()
            QApplication.processEvents()

    hits = []
    gc.collect()
    ref = message("bare", hits)
    settle()
    res["bare_button_on_screen"] = button("bare") is not None
    res["bare_handler_alive"] = ref() is not None

    bar_guard.hold(iface)
    bar_guard.hold(iface)
    res["held_once"] = len(bar_guard._held)
    ref = message("held", hits)
    settle()
    res["held_handler_alive"] = ref() is not None
    if res["held_handler_alive"]:
        button("held").click()
        settle()
    res["held_hits"] = hits

    class Plugin:
        pass
    pl = Plugin()
    pl.iface = iface
    os.environ["BIRUNI_LAUNCHER"] = sys.executable
    s = Support(pl)
    calls = []
    s.restart = lambda: calls.append("restart")
    s.check = lambda manual=True: calls.append("check")

    def press(ev, text):
        s._on_update(ev)
        settle()
        next(w for w in iface.messageBar().findChildren(QPushButton) if w.text() == tr(text)).click()
        for _ in range(10):      # the handler defers its work by one turn of the event loop
            QApplication.processEvents()
            time.sleep(0.02)
        settle()
    press({"kind": "ready", "manifest": {"version": "9.9.9", "notes": {}}}, "Restart now")
    press({"kind": "error", "error": "x", "net": True, "manual": True}, "Try again")
    res["support_calls"] = calls

    # the same danger on a layer the engine made (a project that was opened), guarded when its editing starts
    from qgis.core import QgsProject, QgsVectorLayer
    from biruni.arcgis_services import layers
    tmp = os.path.dirname(os.environ["BG_OUT"])
    gj = os.path.join(tmp, "p.geojson")
    with open(gj, "w") as fo:
        fo.write('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"a":1},'
                 '"geometry":{"type":"Point","coordinates":[31,30]}}]}')
    proj = QgsProject.instance()
    proj.addMapLayer(QgsVectorLayer(gj, "p", "ogr"))
    proj.write(os.path.join(tmp, "p.qgs"))
    proj.clear()
    proj.read(os.path.join(tmp, "p.qgs"))
    layers.rights = lambda lyr: {"add": True, "update": True, "delete": False}
    told = []
    lid = next(iter(proj.mapLayers()))
    layers.guard(proj.mapLayer(lid), lambda text, level: told.append(level))
    settle()
    proj.mapLayer(lid).startEditing()
    res["layer_told"] = told
except Exception:
    res["error"] = traceback.format_exc()
with open(os.environ["BG_OUT"], "w", encoding="utf-8") as fo:
    json.dump(res, fo)
os._exit(0)
'''


def run():
    tmp = tempfile.mkdtemp(prefix="biruni_bar_")
    try:
        code, out = os.path.join(tmp, "inner.py"), os.path.join(tmp, "out.json")
        with open(code, "w", encoding="utf-8") as f:
            f.write(INNER)
        env = dict(os.environ)
        env.update(OSGEO4W_ROOT=ENG, QGIS_PREFIX_PATH=ENG.replace("\\", "/") + "/apps/qgis",
                   PYTHONHOME=os.path.join(ENG, "apps", "Python312"),
                   PYTHONPATH=os.path.join(ENG, "apps", "qgis", "python"), PYTHONUTF8="1",
                   QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR="C:/Windows/Fonts", BIRUNI_NO_LIVE="1",
                   QT_PLUGIN_PATH=";".join([os.path.join(ENG, "apps", "qgis", "qtplugins"),
                                            os.path.join(ENG, "apps", "qt6", "plugins")]),
                   PROJ_LIB=os.path.join(ENG, "share", "proj"), BG_ROOT=ROOT, BG_OUT=out,
                   PATH=";".join([os.path.join(ENG, *p) for p in (("apps", "qgis", "bin"), ("apps", "qt6", "bin"),
                                                                   ("apps", "Python312"), ("bin",))]
                                 + [r"C:\Windows\System32", r"C:\Windows"]))
        with HiddenApp([os.path.join(ENG, "bin", "qgis-bin.exe"), "--profiles-path", os.path.join(tmp, "prof"),
                        "--nologo", "--noversioncheck", "--noplugins", "--code", code], env=env) as p:
            end = time.time() + 120
            while time.time() < end and p.poll() is None and not os.path.exists(out):
                shown.extend(on_screen(p.pid))
                time.sleep(0.1)
            time.sleep(0.5)
        if not os.path.exists(out):
            return {"error": f"no result (exit code {p.poll()})"}
        with open(out, encoding="utf-8") as f:
            return json.load(f)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


r = run()
checks = [
    (not shown, f"no window reached the user's screen {shown[:2]}"),
    ("error" not in r, "the program ran to the end" + (": " + r["error"] if "error" in r else "")),
    (r.get("bare_button_on_screen") is True and r.get("bare_handler_alive") is False,
     "without the guard the handler is gone while its button is still on the screen (the danger is real)"),
    (r.get("held_once") == 1, "holding twice keeps one reference"),
    (r.get("held_handler_alive") is True and r.get("held_hits") == ["held"], "with the guard the button works after collections"),
    (r.get("support_calls") == ["restart", "check"], "Restart now and Try again work after collections"),
    (r.get("layer_told") == [1], "an opened service layer still answers when its editing starts"),
]
for ok, msg in checks:
    print(f"  [{'PASS' if ok else 'FAIL'}] {msg}", flush=True)
bad = [m for ok, m in checks if not ok]
print("ALL PASSED" if not bad else f"{len(bad)} FAILED", r if bad else "", flush=True)
sys.stdout.flush()
os._exit(1 if bad else 0)
