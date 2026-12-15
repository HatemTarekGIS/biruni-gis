r"""See My Map: what a share must never do (no network, no hidden page).

* removing a layer or closing the project while sharing must not end Biruni (it did: a deleted layer was touched);
* a link given out for one project never shows the next one.

Run:  engine\bin\python-qgis.bat tests\test_live_share_guard.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY,  # noqa: E402
                       QgsProject, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas  # noqa: E402

from biruni.field_photos import bridge  # noqa: E402
from biruni.live_share import server as S  # noqa: E402
from biruni.live_share import share as H  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what, flush=True)


def settle(n=15):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.02)


class FakeHost:
    """In place of the hidden page: says goodbye when the share stops, as the page does."""

    def __init__(self, _url):
        import queue

        self.events, self.log, self.alive = queue.Queue(), [], True

    def running(self):
        return self.alive

    def stop(self):
        self.alive = False


bridge.BridgeHost = FakeHost
P = QgsProject.instance()
MERC = QgsCoordinateReferenceSystem("EPSG:3857")
canvas = QgsMapCanvas()
canvas.resize(600, 400)
canvas.setDestinationCrs(MERC)
tree = QgsLayerTreeMapCanvasBridge(P.layerTreeRoot(), canvas)


def layer(name):
    lyr = QgsVectorLayer("Point?crs=EPSG:3857&field=owner:string", name, "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
    f.setAttributes([name])
    lyr.dataProvider().addFeatures([f])
    lyr.updateExtents()
    return lyr


def new_share():
    s = H.LiveShare(canvas, os.path.join(tempfile.mkdtemp(), "cert"), True, 10913)
    s.start()
    settle()
    return s


def ask(share, kind, args):
    job = S.Job(kind, args)
    share.server.jobs.put(job)
    end = time.time() + 5
    while not job.done.is_set() and time.time() < end:
        app.processEvents()
    return job.result[0] if job.done.is_set() else None


# ---- layers that leave while the map is shared ----------------------------------------------------------------
a, b = P.addMapLayer(layer("A")), P.addMapLayer(layer("B"))
settle()
share = new_share()
check(share.maps.info()["layers"] and len(share.maps._layer_links) >= 2, "the shared layers are watched")
P.removeMapLayer(a.id())
settle()
check(share.maps.info()["layers"] == ["B"], "a layer removed while sharing: Biruni goes on, the layer is gone")
v = share.server.version
b.triggerRepaint()
end = time.time() + 5
while share.server.version == v and time.time() < end:
    app.processEvents()
check(share.server.version > v, "the layers that stay are still watched")
check(ask(share, "info", {}) == 200, "and viewers are still answered")

# ---- another project --------------------------------------------------------------------------------------------
path = os.path.join(tempfile.mkdtemp(), "other.qgz")
check(not share.project_closed, "the share is for this project")
P.clear()
P.addMapLayer(layer("OTHER PROJECT"))
settle()
check(share.project_closed, "closing the project ends the share")
check(ask(share, "info", {}) == 503 and ask(share, "identify", {"x": 0, "y": 0, "r": 5}) == 503,
      "the old link gets nothing of the next project")
share.stop(wait=0.1)
check(not share.running(), "the share stops")
P.write(path)
share = new_share()
check(not share.project_closed, "saving does not end a share")
P.write(path)
check(not share.project_closed, "saving again neither")
P.read(path)
settle()
check(share.project_closed, "opening a project from a file ends it too")
share.stop(wait=0.1)

# ---- a tap returns what the viewer's map draws, and nothing else ------------------------------------------------
from qgis.core import (QgsCategorizedSymbolRenderer, QgsNullSymbolRenderer, QgsRendererCategory,  # noqa: E402
                       QgsRuleBasedRenderer, QgsSymbol)


def tap(lyr, s=1.0):
    P.clear()
    P.addMapLayer(lyr)
    settle(6)
    return len(H.MapService(canvas, None, True).identify(0, 0, 12 * s, s)["features"])


def sym(lyr):
    return QgsSymbol.defaultSymbol(lyr.geometryType())


check(tap(layer("plain")) == 1, "a drawn feature is found")
lyr = layer("A")
lyr.setRenderer(QgsCategorizedSymbolRenderer("owner", [QgsRendererCategory("A", sym(lyr), "a", False)]))
check(tap(lyr) == 0, "not one whose category is switched off")
lyr = layer("A")
lyr.setRenderer(QgsCategorizedSymbolRenderer("owner", [QgsRendererCategory("B", sym(lyr), "b")]))
check(tap(lyr) == 0, "nor one without a category")
for text, on, want in (("\"owner\"='A'", True, 1), ("\"owner\"='A'", False, 0), ("@map_scale < 10000", True, 1),
                       ("@map_scale > 10000", True, 0)):
    lyr = layer("A")
    root = QgsRuleBasedRenderer.Rule(None)
    rule = QgsRuleBasedRenderer.Rule(sym(lyr), 0, 0, text, "r")
    rule.setActive(on)
    root.appendChild(rule)
    lyr.setRenderer(QgsRuleBasedRenderer(root))
    check(tap(lyr) == want, f"rule {text} {'on' if on else 'off'}: {want}")
lyr = layer("A")
lyr.setRenderer(QgsNullSymbolRenderer())
check(tap(lyr) == 0, "nor one drawn with no symbol")
lyr = layer("A")
lyr.setOpacity(0)
check(tap(lyr) == 0, "nor one of a layer that is fully transparent")
lyr = layer("A")
lyr.setScaleBasedVisibility(True)
lyr.setMinimumScale(5000)
lyr.setMaximumScale(1)
canvas.zoomScale(1000)
check(tap(lyr, 100) == 0 and H.MapService(canvas, None, True).identify(0, 0, 12, 1)["features"],
      "the viewer's own scale decides, not this PC's")
check(S.identify_args({"x": ["0"], "y": ["0"], "r": ["1000"], "s": ["1"]}) is None
      and S.identify_args({"x": ["0"], "y": ["0"], "r": ["12"], "s": ["1"]}) and
      S.identify_args({"x": ["0"], "y": ["0"], "r": ["12"]}), "a tap is a tap, not half the country")

# ---- however much the viewers ask, Biruni's own window goes on ---------------------------------------------------
P.clear()
many = QgsVectorLayer("Point?crs=EPSG:3857&field=owner:string", "many", "memory")
fs = []
for i in range(60000):
    f = QgsFeature(many.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(50 + i * 0.001, 0)))
    fs.append(f)
many.dataProvider().addFeatures(fs)
many.setRenderer(QgsCategorizedSymbolRenderer("owner", []))   # nothing drawn: the whole layer is searched in vain
P.addMapLayer(many)
settle()
share = new_share()
H.TAP_S = 0.02
t = time.monotonic()
cut = share.maps.identify(50, 0, 3000, 250)
one = time.monotonic() - t
check(cut["more"] and one < 0.055, f"one tap over a big layer is cut short ({one:.3f} s)")
H.TAP_S = 0.15
for _ in range(200):
    share.server.jobs.put(S.Job("identify", {"x": 50, "y": 0, "r": 3000, "s": 250}))
busy = longest = 0
end = time.monotonic() + 4
while time.monotonic() < end:
    t = time.monotonic()
    app.processEvents()
    d = time.monotonic() - t
    busy, longest = busy + d, max(longest, d)
    time.sleep(0.005)
check(0.3 < busy < 2.2 and longest < 0.6, f"200 taps at once: {busy:.1f} s of 4 for the viewers, {longest:.2f} s at a time")
while not share.server.jobs.empty():
    share.server.jobs.get_nowait()
check(ask(share, "info", {}) == 200, "the share still answers")

# ---- the link's time, the port -------------------------------------------------------------------------------------
srv = share.server
share.gate.set_entry("open")
share.gate.join("v", pv=2)
check(share.gate.take("v", "info") == 200 and not share.expired(), "until it is stopped: no end")
share.set_lifetime(0.3)
time.sleep(0.4)
check(share.expired() and srv.ask("info", {}, 1, "v")[0] == 403, "after its time the link gets nothing, whatever the panel does")
check(srv.told("join", {"vid": "n", "pv": 2}) == {"s": "no", "why": "expired"}, "and lets nobody in")
r = srv.wait_change(srv.version, share.gate.version, [])
check(r["stop"] and r["why"] == "expired", "the viewers are told why")
import socket  # noqa: E402

share.stop(wait=0.1)
other = socket.socket()
other.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
other.bind(("127.0.0.1", 10913))
other.listen(1)
share = new_share()
check(share.server.port != 10913 and f":{share.server.port}/" in share.server.url(),
      f"the port is taken by another program: the share uses {share.server.port}")
share.stop(wait=0.1)

print("ALL PASS" if not fails else f"FAILED: {fails}", flush=True)
os._exit(1 if fails else 0)
