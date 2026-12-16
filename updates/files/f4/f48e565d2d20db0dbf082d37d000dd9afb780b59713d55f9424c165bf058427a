"""The map tool of the Identify card. It listens to the release of the left mouse button and nothing else (no move
event, so no Python runs while the mouse travels over the map). One click calls the engine's own identify, turns every
result into a plain record at once and drops the results; what it emits holds no engine object."""
import time

from qgis.core import QgsApplication, QgsMapLayer
from qgis.gui import QgsMapToolIdentify
from qgis.PyQt.QtCore import Qt, pyqtSignal

from . import measures, records

ONLINE = frozenset({"wms", "wfs", "wcs", "oapif", "arcgisfeatureserver", "arcgismapserver", "vectortile"})


class BiruniIdentifyTool(QgsMapToolIdentify):
    identified = pyqtSignal(object)         # the payload dict of one click
    asking = pyqtSignal()                   # a map service will be asked: the card shows it once before the call blocks
    failed = pyqtSignal(str)                # the text of an error, never the error object

    def __init__(self, canvas, iface, action=None):
        super().__init__(canvas)
        self._iface = iface
        if action is not None:
            self.setAction(action)
        self.setCursor(QgsApplication.getThemeCursor(QgsApplication.Cursor.Identify))

    @staticmethod
    def _online(canvas):
        for layer in canvas.layers():
            try:
                if not layer.flags() & QgsMapLayer.LayerFlag.Identifiable:
                    continue
                if layer.providerType() in ONLINE and "type=xyz" not in layer.source():
                    return True
            except (AttributeError, RuntimeError):
                continue
        return False

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        try:
            pixel, point = event.pixelPoint(), event.mapPoint()
            payload = self.run(pixel.x(), pixel.y(), (point.x(), point.y()))
        except Exception as e:  # noqa: BLE001 - counted by the controller, three of them hand the click to the engine
            self.failed.emit(f"{type(e).__name__}: {e}")
            return
        self.identified.emit(payload)

    def run(self, x, y, click):
        """Identify at pixel (x, y); ``click`` is the same point in map units. -> the payload dict."""
        t0 = time.perf_counter()
        canvas = self.canvas()
        crs_key = records.crs_key(canvas.mapSettings().destinationCrs())
        if self._online(canvas):
            self.asking.emit()
        results = self.identify(x, y, QgsMapToolIdentify.IdentifyMode.TopDownAll, QgsMapToolIdentify.Type.AllLayers)
        layer = self._iface.activeLayer() if self._iface is not None else None
        active_id = layer.id() if layer is not None else ""
        layer = None
        recs, refs, total = records.from_results(results, active_id, click, crs_key)
        results = None
        for rec in recs:
            if rec.kind != "vector" and "lonlat" not in rec.measures:
                ll = measures.lonlat(click, crs_key)
                if ll is not None:
                    rec.measures["lonlat"] = ll
        return {"records": recs, "refs": refs, "total": total, "click": tuple(click), "crs": crs_key,
                "ms": (time.perf_counter() - t0) * 1000.0}
