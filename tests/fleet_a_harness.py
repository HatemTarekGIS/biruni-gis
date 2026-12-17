"""What test_fleet_look.py and test_fleet_trail.py share: an offscreen QGIS app, the Arabic right-to-left setting, a fake
main window and field photos panel, and eight vehicles. Not a test itself."""
import json
import math
import os
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(1, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsMapRendererSequentialJob, QgsMapSettings, QgsProject, QgsRectangle  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QSize, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QFont  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni import i18n  # noqa: E402

i18n.init("ar")
STRINGS = ""                               # (the texts are in i18n/ar.json now)
if os.path.exists(STRINGS):                      # the Arabic of this package, until it is merged into i18n/ar.json
    with open(STRINGS, encoding="utf-8") as fh:
        i18n._strings.update(json.load(fh)["ar"])
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
from biruni.theme import ThemeManager  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def settle(s=0.3):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def finish():
    print("\n%d failed" % len(FAILS) if FAILS else "\nALL PASS", flush=True)
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)


class Bar:
    def __init__(self):
        self.said = []

    def pushWarning(self, title, text):  # noqa: N802
        self.said.append(("warn", text))

    def pushSuccess(self, title, text):  # noqa: N802
        self.said.append(("ok", text))

    def __getattr__(self, _n):
        return lambda *a, **k: None


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)
        self.bar = Bar()

    def mainWindow(self):  # noqa: N802
        return self.mw

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def messageBar(self):  # noqa: N802
        return self.bar


class FakePresence:
    def __init__(self, names):
        self.names = names

    def rows(self):
        return [{"dev": d, "name": n} for d, n in self.names.items()]


class FakeFP:
    def __init__(self, folder, names=None):
        self.server = types.SimpleNamespace(watching=False, store=types.SimpleNamespace(folder=folder))
        self.folder, self.names = folder, names or {}

    def _active_folder(self):
        return self.folder

    def _cert_folder(self):
        return self.folder

    def _get_presence(self):
        return FakePresence(self.names)


def make_plugin():
    iface = Iface()
    mw = iface.mw
    plugin = types.SimpleNamespace(iface=iface, mw=mw, theme=ThemeManager(mw), toolbox=None, tracking=None, start=None,
                                   shell=None, docks=[], activity=Bar())
    plugin.theme.set_mode("light")
    mw.resize(1400, 900)
    mw.show()
    iface.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    return plugin


DEVS = [("dev-aaaa-0001", "شاحنة 12 - محمد"), ("dev-aaaa-0002", "Truck 4"), ("dev-aaaa-0003", "ونش 7"),
        ("dev-aaaa-0004", "Pickup 3 - Ahmed"), ("dev-aaaa-0005", "مركبة المشرف"), ("dev-aaaa-0006", "Bus 2"),
        ("dev-aaaa-0007", "حفار 5"), ("dev-aaaa-0008", "Water Tanker 9")]
LAT, LON = 30.0444, 31.2357
KM = 111320.0 * math.cos(math.radians(LAT))


def item(dev, name, t, east_m=0.0, north_m=0.0, st="m", speed=10.0, cog=90.0, vm=None, acc=5.0, **kw):
    d = {"id": dev, "name": name, "lat": LAT + north_m / 111320.0, "lon": LON + east_m / KM, "t": t, "st": st, "speed": speed,
         "cog": cog, "pe": 30.0, "acc": acc, "sh": "Shift123", "src": "app", "bat": 0.8}
    if vm is not None:
        d["vm"] = vm
    d.update(kw)
    return d


# who moves where: (state, speed m/s, course, east m, north m)
PLAN = [("m", 16.0, 90.0, 1500, 600), ("m", 9.0, 0.0, -800, 1500), ("m", 22.0, 200.0, 3000, -400), ("s", 0.0, None, 100, 100),
        ("p", 0.0, None, -2000, -900), ("p", 0.0, None, 800, -1500), ("m", 12.0, 270.0, -3000, 500), ("m", 8.0, 45.0, 2000, 2200)]


def eight(model, now_ms, store=None, history=True):
    """Eight vehicles in plausible states; the moving ones with a way behind them (an hour at the speed they go)."""
    for i, ((dev, name), (st, sp, cog, e, n)) in enumerate(zip(DEVS, PLAN)):
        t = now_ms - (4 * 60_000 if i == 6 else 20_000 + i * 3000) if i != 7 else now_ms - 50 * 60_000
        if history and st == "m" and cog is not None:
            for j in range(60, 0, -1):          # one fix per 15 s, going on in a gentle bend
                tj = t - j * 15_000
                back = j * 15.0 * sp
                c = math.radians((cog - j * 0.6) % 360.0)
                it = item(dev, name, tj, e - math.sin(c) * back, n - math.cos(c) * back, speed=sp, cog=cog, vm=sp * 1.2)
                model.feed(it, arrival_ms=tj + 800, replay=True)
                if store is not None:
                    store.add_pos(dict(it))
        it = item(dev, name, t, e, n, st=st, speed=sp, cog=cog, vm=sp * 1.2, bat=0.5 + i * 0.05)
        model.feed(it, arrival_ms=t + 800)
        if store is not None:
            store.add_pos(dict(it))


def render(layers, extent, size=(900, 420), bg="#F3F1EC", dpi=96, crs="EPSG:4326"):
    ms = QgsMapSettings()
    ms.setLayers(layers)
    ms.setDestinationCrs(QgsCoordinateReferenceSystem(crs))
    ms.setBackgroundColor(QColor(bg))
    ms.setOutputSize(QSize(*size))
    ms.setOutputDpi(dpi)
    ms.setExtent(extent)
    job = QgsMapRendererSequentialJob(ms)
    job.start()
    job.waitForFinished()
    return job.renderedImage(), ms.scale()


def differs(a, b):
    return a.size() != b.size() or a != b


def painted(img, bg="#F3F1EC"):
    """How many pixels are not the background."""
    bgc = QColor(bg).rgb()
    n = 0
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 2):
            if img.pixel(x, y) != bgc:
                n += 1
    return n


def vehicle_view(i, dev=None, lon=31.2, lat=30.0, **kw):
    v = {"dev": dev or f"veh-{i:06d}", "label": f"V{i}", "lat": lat, "lon": lon, "status": "moving", "source": "measured",
         "cog": 0.0, "vtype": "", "color": "#1F77B4", "offset_ms": 0.0}
    v.update(kw)
    return v


def project_clean():
    return QgsProject.instance().isDirty() is False


__all__ = ["app", "check", "settle", "finish", "FAILS", "make_plugin", "FakeFP", "eight", "item", "render", "differs", "painted",
           "vehicle_view", "DEVS", "LAT", "LON", "KM", "QgsRectangle", "i18n", "HERE"]
