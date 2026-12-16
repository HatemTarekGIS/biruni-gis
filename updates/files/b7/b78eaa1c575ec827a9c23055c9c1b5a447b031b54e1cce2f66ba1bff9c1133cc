"""Preview: the geometries a panel wants to show on the map (matches, the current record), owned in one place."""
from qgis.core import Qgis, QgsGeometry, QgsProject
from qgis.gui import QgsRubberBand
from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtGui import QColor

from . import tokens as tk
from .safe import Connections, alive

LAYER_KINDS = {Qgis.GeometryType.Point: "point", Qgis.GeometryType.Line: "line", Qgis.GeometryType.Polygon: "polygon"}
MAX_GEOMS = 2000


class Preview(QObject):
    """``show(geoms_in_map_crs, kind)`` draws geometries that are already in the map's CRS (a rubber band takes a
    layer, not a CRS, so the caller transforms them and they are added with no layer). ``kind`` is the role:
    "preview" (teal, thin, soft fill: what a selection would match) or "current" (brass, heavier: the record
    being read). One rubber band per role and geometry type lives here and nowhere else; ``clear`` removes them
    from the scene, as do a project clear, removing the layer the preview came from, and ``teardown``."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self._canvas = canvas
        self._bands = {}          # (kind, geometry type) -> QgsRubberBand
        self._layer_id = ""
        self._conns = Connections()
        self._closed = False
        proj = QgsProject.instance()
        self._conns.connect(proj.cleared, self.clear)
        self._conns.connect(proj.layersWillBeRemoved, self._layers_removing)

    def band_count(self):
        return len(self._bands)

    def show(self, geoms_in_map_crs, kind="preview", layer_id=""):
        """Replaces what this ``kind`` showed. At most 2,000 geometries are drawn."""
        if self._closed or not alive(self._canvas):
            return
        self._drop(kind)
        self._layer_id = layer_id or self._layer_id
        groups = {}
        for g in list(geoms_in_map_crs)[:MAX_GEOMS]:
            if g is not None and not g.isNull() and not g.isEmpty():
                groups.setdefault(g.type(), []).append(g)
        t = tk.ambient()
        for gtype, geoms in groups.items():
            band = QgsRubberBand(self._canvas, gtype)
            self._style(band, gtype, kind, t)
            merged = QgsGeometry.collectGeometry(geoms)
            band.setToGeometry(merged, None)
            self._bands[(kind, gtype)] = band

    @staticmethod
    def _style(band, gtype, kind, t):
        current = kind == "current"
        stroke = QColor(t["brass"] if current else t["accent"])
        band.setColor(stroke)
        band.setStrokeColor(stroke)
        fill = QColor(stroke)
        fill.setAlpha(0 if current else 70)
        band.setFillColor(fill)
        band.setWidth(3 if current else 2)
        if gtype == Qgis.GeometryType.Point:
            band.setIcon(QgsRubberBand.IconType.ICON_CIRCLE)
            band.setIconSize(11 if current else 8)

    def _drop(self, kind=None):
        for key in [k for k in self._bands if kind is None or k[0] == kind]:
            band = self._bands.pop(key)
            if not alive(self._canvas):
                continue
            try:
                band.reset()
                scene = self._canvas.scene()
                if scene is not None and band.scene() is scene:
                    scene.removeItem(band)
            except RuntimeError:
                pass

    def clear(self, kind=None):
        self._drop(kind if isinstance(kind, str) else None)
        if not self._bands:
            self._layer_id = ""

    def _layers_removing(self, ids):
        if self._layer_id and self._layer_id in ids:
            self.clear()

    def teardown(self):
        self._closed = True
        self._conns.close()
        self._drop()
