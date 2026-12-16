"""The whole program on a hidden desktop, the leftovers of the identity overhaul: a layer's Information page and the map
canvases of the coordinate-system chooser and the georeferencer are dark in the dark theme (and the page follows a live
switch), a processing tool's log is readable and a print layout has a dark desk, the style manager gives a waiting
cursor, the catalogue fits a 320 px dock, and five windows of ours that stay open while the theme is switched (Add Data,
the lock wizard, repair sources, the new layer from a charter, About) look like the same window opened in the new theme.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import json, os, sys, time, traceback
import numpy as np
from qgis.PyQt.QtCore import QTimer, Qt
from qgis.PyQt.QtWidgets import QApplication, QDialog, QListWidget, QMainWindow, QTextBrowser, QWidget, QGraphicsView
from qgis.PyQt.QtGui import QImage
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer, QgsPrintLayout, QgsLayoutItemMap, QgsCoordinateReferenceSystem
from qgis.gui import QgsMapCanvas, QgsProjectionSelectionDialog
R = {"live": {}}
H = {}

def _hook(t, v, tb):
    R.setdefault("errors", []).append("".join(traceback.format_exception(t, v, tb)))
sys.excepthook = _hook      # a modal "error" window would stop the whole run

def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.02)

def pixels(img):
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    bits = img.constBits(); bits.setsize(img.sizeInBytes())
    return np.frombuffer(bytes(bits), dtype=np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, :img.width(), :3].astype(int)

def diff(a, b):
    if a.size() != b.size():
        return 100.0
    d = np.abs(pixels(a) - pixels(b)).max(axis=2) > 24
    return round(100.0 * d.mean(), 2)

def tops():
    out = []
    for w in QApplication.topLevelWidgets():
        try:
            if w.isVisible() and w is not MW and w.width() > 80 and w.height() > 80:
                out.append(w)
        except RuntimeError:        # a menu that was deleted while we looked
            pass
    return out

def scene(opener, capture, delay=2.0):
    """open something (a modal dialog blocks in `opener`) and look at the new window from a timer; then close it."""
    before = set(QApplication.topLevelWidgets())
    st = {"done": False}
    def go():
        try:
            new = [w for w in tops() if w not in before]
            if not new:
                R.setdefault("errors", []).append("no window for " + getattr(opener, "__name__", "?"))
            else:
                capture(new[0])
        except BaseException:
            R.setdefault("errors", []).append(traceback.format_exc())
        finally:
            for w in tops():
                if w not in before:
                    try:
                        w.reject() if isinstance(w, QDialog) else w.close()
                    except RuntimeError:
                        pass
            st["done"] = True
    QTimer.singleShot(int(delay * 1000), go)
    try:
        opener()
    except BaseException:
        R.setdefault("errors", []).append("opener " + traceback.format_exc())
    t = time.time()
    while not st["done"] and time.time() - t < delay + 30:
        QApplication.processEvents(); time.sleep(0.02)
    pump(0.3)

def command(cid):
    from biruni.commands import CATALOG
    return lambda: PLUG.runner.execute(CATALOG[cid])

def run():
    try:
        body()
    except BaseException:
        R.setdefault("errors", []).append(traceback.format_exc())
        p = os.environ["BG_OUT"]
        open(p + ".t", "w", encoding="utf-8").write(json.dumps(R)); os.replace(p + ".t", p)
        QgsApplication.instance().quit()

def body():
    global MW, PLUG
    from qgis.utils import iface, plugins
    MW, PLUG = iface.mainWindow(), plugins["biruni"]
    MW.resize(1400, 850)
    from biruni import theme as thm
    tk = thm.TOKENS
    R["dark_base"] = tk["dark"]["base"].lower()
    lyr = QgsVectorLayer("Polygon?crs=EPSG:32636&field=name:string", "P", "memory")
    QgsProject.instance().addMapLayer(lyr)
    iface.setActiveLayer(lyr)
    PLUG.theme.set_mode("dark"); pump(1.0)

    # a layer's Information page
    def info(w):
        w.findChild(QListWidget, "mOptionsListWidget").setCurrentRow(0); pump(1.0)
        v = w.findChild(QTextBrowser, "teMetadataViewer")
        R["info_dark"] = v.toHtml().lower()
        PLUG.theme.set_mode("light"); pump(1.0)
        R["info_light"] = v.toHtml().lower()
        PLUG.theme.set_mode("dark"); pump(0.5)
    scene(lambda: iface.showLayerProperties(lyr), info, 2.5)

    # canvases
    def crs_cap(w):
        R["crs_canvas"] = [c.canvasColor().name() for c in w.findChildren(QgsMapCanvas) if c.objectName() == "mAreaCanvas"]
    def crs_open():
        d = QgsProjectionSelectionDialog(MW); d.setCrs(QgsCoordinateReferenceSystem("EPSG:32636")); d.exec()
    scene(crs_open, crs_cap, 2.0)
    scene(command("georeferencer"), lambda w: R.__setitem__("georef_canvas", [c.canvasColor().name() for c in w.findChildren(QgsMapCanvas) if c.objectName() == "georefCanvas"]), 2.5)

    # processing tool
    import processing
    def proc_open():
        dlg = processing.createAlgorithmDialog("native:buffer", {})
        H["dlg"] = dlg
        dlg.show()
    def proc_cap(w):
        dlg = H["dlg"]
        dlg.reportError("boom", False); dlg.pushWarning("careful"); dlg.pushDebugInfo("dbg"); pump(0.6)
        log = w.findChild(QTextBrowser, "txtLog")
        html = log.toHtml().lower()
        R["proc_log"] = [("#ff0000" in html), ("#b85a20" in html), ("#777777" in html), (tk["dark"]["danger"].lower() in html)]
        form = w.findChild(QWidget, "QgsProcessingDialogBase")
        R["proc_margin"] = form.layout().contentsMargins().left() if form is not None else None
        PLUG.theme.set_mode("light"); pump(1.0)
        R["proc_log_light"] = tk["light"]["danger"].lower() in log.toHtml().lower()
        PLUG.theme.set_mode("dark"); pump(0.5)
    scene(proc_open, proc_cap, 2.5)

    # print layout
    prj = QgsProject.instance()
    lay = QgsPrintLayout(prj); lay.initializeDefaults(); lay.setName("L"); prj.layoutManager().addLayout(lay)
    def lay_cap(w):
        R["desk"] = [v.backgroundBrush().color().name() for v in w.findChildren(QGraphicsView) if v.metaObject().className() == "QgsLayoutView"]
    scene(lambda: iface.openLayoutDesigner(lay), lay_cap, 3.0)

    # style manager: waiting cursor
    t0 = time.time()
    command("style_manager")()
    c = QApplication.overrideCursor()
    R["busy_after_click"] = None if c is None else int(c.shape().value)
    pump(9.0)
    c = QApplication.overrideCursor()
    R["busy_after_9s"] = None if c is None else int(c.shape().value)
    for w in tops():
        if w.windowType() == Qt.WindowType.Dialog:
            w.close()

    # the catalogue in a dock 320 px wide
    from biruni.vault.dock import open_dock
    dk = open_dock(PLUG); dk.setFloating(True); dk.resize(320, 800); dk.show(); pump(3.0)
    R["vault_min_width"] = dk.minimumSizeHint().width()
    dk.hide()

    # five windows that stay open while the theme is switched
    for cid in ("add_data", "lock_database", "repair_sources", "create_from_charter", "about"):
        shots = {}
        def live(w, cid=cid):
            w.resize(900, 640); pump(0.4)
            PLUG.theme.set_mode("dark"); pump(1.2)
            shots["live"] = w.grab().toImage()
        def fresh(w, cid=cid):
            w.resize(900, 640); pump(0.9)
            shots["fresh"] = w.grab().toImage()
        PLUG.theme.set_mode("light"); pump(1.0)
        scene(command(cid), live, 2.0)
        scene(command(cid), fresh, 2.0)
        R["live"][cid] = diff(shots["live"], shots["fresh"]) if len(shots) == 2 else None
    PLUG.theme.set_mode("light")
    QgsProject.instance().clear()
    p = os.environ["BG_OUT"]
    open(p + ".t", "w", encoding="utf-8").write(json.dumps(R)); os.replace(p + ".t", p)
    QgsApplication.instance().quit()

QTimer.singleShot(9000, run)
'''

res, seen = run_biruni(INNER, 280, env={"BIRUNI_NO_LIVE": "1"})
res, fails = res or {}, 0


def check(ok, text):
    global fails
    fails += not ok
    print("PASS" if ok else "FAIL", text)


BASE = res.get("dark_base", "?")
check(not res.get("errors") and "error" not in res, "no error " + str(res.get("errors") or res.get("error") or ""))
dark_page, light_page = res.get("info_dark", ""), res.get("info_light", "")
check(BASE in dark_page and "589632" not in dark_page, "the Information page is dark in the dark theme")
check('bgcolor="#ffffff"' in light_page and BASE not in light_page,
      "and follows a switch to the light theme while it is open")
check(res.get("crs_canvas") == [BASE], "the map of the coordinate-system chooser is dark " + str(res.get("crs_canvas")))
check(res.get("georef_canvas") == [BASE], "so is the georeferencer's " + str(res.get("georef_canvas")))
check(res.get("proc_log") == [False, False, False, True], "the log of a processing tool has no red, brown or grey of the engine "
      + str(res.get("proc_log")))
check(res.get("proc_log_light") is True, "and its colours follow a switch to the light theme")
check(res.get("proc_margin") == 14, "the form of a processing tool has room around it " + str(res.get("proc_margin")))
check(res.get("desk") and all(c == BASE for c in res["desk"]), "a print layout has a dark desk " + str(res.get("desk")))
check(res.get("busy_after_click") == 3, "the style manager gives a waiting cursor " + str(res.get("busy_after_click")))
check(res.get("busy_after_9s") is None, "and gives it back")
check((res.get("vault_min_width") or 999) <= 320, "the catalogue fits a 320 px dock " + str(res.get("vault_min_width")))
for cid, pct in (res.get("live") or {}).items():
    check(pct is not None and pct < 1.5, f"{cid}: switched while open it looks like a fresh one ({pct} % of the pixels differ)")
check(len(res.get("live") or {}) == 5, "all five windows were looked at")
check(not seen, "nothing reached the screen")
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
