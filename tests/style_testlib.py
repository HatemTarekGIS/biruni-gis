"""Shared set-up of the Style tests: the kit's boot, the strings of the package merged like the integrator will, a plugin
with an iface that knows the active layer."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from biruni.ui_kit import testing  # noqa: E402


def boot(lang="en"):
    app = testing.boot(lang)
    from biruni import i18n

    path = os.path.join(HERE, "data", "strings", "style.json")
    if lang != "en" and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for key, value in (data.get(i18n._code) or data.get(i18n.lang()) or {}).items():
            i18n._strings.setdefault(key, value)      # the merge adds new keys only
    return app


def make_plugin(mode="light"):
    from qgis.PyQt.QtCore import QObject, pyqtSignal

    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)

        def __init__(self, inner):
            super().__init__()
            self.inner = inner
            self.active = None

        def mainWindow(self):
            return self.inner.mainWindow()

        def mapCanvas(self):
            return self.inner.mapCanvas()

        def messageBar(self):
            return self.inner.messageBar()

        def activeLayer(self):
            return self.active

        def setActiveLayer(self, layer):
            self.active = layer
            self.currentLayerChanged.emit(layer)

        def layerTreeView(self):
            return None

    plugin = testing.FakePlugin(mode)
    plugin.iface = Iface(plugin.iface)
    return plugin


def add_layers(*kinds, n=300):
    """Layers in the project: {kind: layer}. ``kinds`` are "point", "line", "polygon"."""
    from qgis.core import QgsProject

    out = {}
    for k in kinds:
        layer = testing.make_layer(k, n)
        layer.setName({"point": "Wells", "line": "Roads", "polygon": "Parcels"}[k])
        QgsProject.instance().addMapLayer(layer)
        out[k] = layer
    return out


def make_rasters(folder):
    """(one band float tif, three band byte tif) in ``folder``."""
    import numpy as np
    from osgeo import gdal, osr

    gdal.UseExceptions()
    paths = []
    for name, bands, dtype in (("dem", 1, gdal.GDT_Float32), ("photo", 3, gdal.GDT_Byte)):
        path = os.path.join(folder, name + ".tif")
        ds = gdal.GetDriverByName("GTiff").Create(path, 60, 40, bands, dtype)
        ds.SetGeoTransform((30.0, 0.01, 0, 30.0, 0, -0.01))
        sr = osr.SpatialReference()
        sr.ImportFromEPSG(4326)
        ds.SetProjection(sr.ExportToWkt())
        for b in range(bands):
            grid = np.add.outer(np.arange(40) * (b + 1), np.arange(60) * 2)
            ds.GetRasterBand(b + 1).WriteArray((grid % 250 if dtype == gdal.GDT_Byte else grid * 3.5).astype("uint8" if dtype == gdal.GDT_Byte else "float32"))
        ds = None
        paths.append(path)
    return paths


def wait_until(predicate, ms=4000):
    """Pump the event loop until ``predicate()`` is true or ``ms`` have passed. -> the last value."""
    import time

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        testing.pump(20)
        if predicate():
            return True
    return bool(predicate())


def open_dock(plugin, layer, width=320, height=820, profile=True):
    """The Style dock of the plugin, shown on the layer, with its first reading done."""
    import biruni.style_ui as style_ui

    mw = plugin.iface.mainWindow()
    if not mw.isVisible():
        mw.resize(900, 920)
        mw.show()
    dock = style_ui.open(plugin, layer.id())
    dock.resize(width, height)
    testing.pump(60)
    if profile and apply_kind(layer) not in ("raster", "other"):
        wait_until(lambda: bool(dock._profile), 4000)
    testing.pump(60)
    return dock


def apply_kind(layer):
    from biruni.style_ui import apply

    return apply.kind_of(layer)


def settle(dock, ms=1500):
    """Wait until the dock has no job running and nothing waits to be written."""
    wait_until(lambda: not dock._values_jobs.busy() and not dock._profile_jobs.busy() and not dock._tick.isActive()
               and not dock.later.pending(), ms)
    testing.pump(40)
