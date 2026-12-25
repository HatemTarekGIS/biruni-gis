"""The three shapes of one feature on the main map: here (solid), in the copy (dashed), when the copy was made
(dotted). Rubber bands only: nothing is added to the project, and ``teardown`` takes them off the canvas."""
import logging

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject,
                       QgsRectangle)
from qgis.gui import QgsRubberBand
from qgis.PyQt.QtCore import QObject, Qt

from ...ui_kit import safe, tokens as tk
from . import style

_log = logging.getLogger("biruni.merge3")
SIDES = (style.BASE, style.HERE, style.THEIRS)      # drawn in this order: what was, then what is, then the copy


class Shapes(QObject):
    """``show(base, ours, theirs, layer_id, crs="")``: WKB or None each, in the layer's system (or ``crs``, WKT, when
    there is no layer). The bands are removed by ``clear``, when their layer leaves the project and by
    ``teardown``."""

    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.bands = {}
        self._layer_id = ""
        self._wkb = None
        self._crs = ""
        self._closed = False
        self._conns = safe.Connections()
        self._conns.connect(QgsProject.instance().layersWillBeRemoved, self._removing)
        self._conns.connect(canvas.destinationCrsChanged, self._redraw)

    def _system(self, layer_id, crs):
        layer = safe.layer(layer_id)
        if layer is not None:
            return layer.crs()
        return QgsCoordinateReferenceSystem.fromWkt(crs) if crs else QgsCoordinateReferenceSystem()

    def show(self, base, ours, theirs, layer_id="", crs="", zoom=True, covered=(0.0, 0.0)):
        """-> True when something was drawn. ``covered``: the parts of the canvas's width (at the left, at the right)
        that a window lies over; the shapes are centred in what stays visible."""
        if self._closed or not safe.alive(self.canvas):
            return False
        self.clear()
        self._layer_id, self._wkb, self._crs = layer_id or "", (base, ours, theirs), crs
        extent = self._draw()
        if zoom and extent is not None:
            self.zoom_to(extent, covered)
        return bool(self.bands)

    def _draw(self):
        source = self._system(self._layer_id, self._crs)
        dest = self.canvas.mapSettings().destinationCrs()
        transform = None
        if source.isValid() and dest.isValid() and source != dest:
            transform = QgsCoordinateTransform(source, dest, QgsProject.instance())
        base, ours, theirs = self._wkb
        t = tk.ambient()
        extent = None
        for side, data in zip(SIDES, (base, ours, theirs)):
            if not data:
                continue
            try:
                geom = QgsGeometry()
                geom.fromWkb(data)
                if geom.isNull() or geom.isEmpty():
                    continue
                if transform is not None and geom.transform(transform) != Qgis.GeometryOperationResult.Success:
                    continue
                self.bands[side] = self._band(side, geom, t)
                box = geom.boundingBox()
                if extent is None:
                    extent = QgsRectangle(box)
                else:
                    extent.combineExtentWith(box)
            except Exception:  # noqa: BLE001 - a shape that cannot be drawn is left out, the others stay
                _log.warning("merge3: a shape could not be drawn", exc_info=True)
        return extent

    def _band(self, side, geom, t):
        _token, pen, width = style.LINES[side]
        band = QgsRubberBand(self.canvas, geom.type())
        color = style.line_color(t, side)
        band.setColor(color)
        fill = style.line_color(t, side)
        fill.setAlpha(0)
        band.setFillColor(fill)
        band.setStrokeColor(color)
        band.setWidth(int(round(width)))
        band.setLineStyle(pen)
        if geom.type() == Qgis.GeometryType.Point:
            band.setIcon({style.HERE: QgsRubberBand.IconType.ICON_CIRCLE,
                          style.THEIRS: QgsRubberBand.IconType.ICON_BOX,
                          style.BASE: QgsRubberBand.IconType.ICON_X}[side])
            band.setIconSize({style.HERE: 10, style.THEIRS: 14, style.BASE: 9}[side])
            band.setFillColor(color if side == style.HERE else fill)
        band.setToGeometry(geom, None)
        band.setBrushStyle(Qt.BrushStyle.NoBrush)
        return band

    def zoom_to(self, extent, covered=(0.0, 0.0)):
        box = QgsRectangle(extent)
        left, right = covered
        free = max(0.25, 1.0 - left - right)
        if box.width() <= 0 and box.height() <= 0:
            self.canvas.setCenter(box.center())
            box = QgsRectangle(self.canvas.extent())
        else:
            box.scale(1.6)
            wide = box.width() / free
            x = box.xMinimum() - wide * left
            box = QgsRectangle(x, box.yMinimum(), x + wide, box.yMaximum())
            self.canvas.setExtent(box)
        self.canvas.refresh()

    def _redraw(self):
        if self._wkb is not None and self.bands and not self._closed:
            self._remove_bands()
            self._draw()

    def _remove_bands(self):
        bands, self.bands = self.bands, {}
        if not safe.alive(self.canvas):
            return
        scene = self.canvas.scene()
        for band in bands.values():
            if safe.alive(band):
                scene.removeItem(band)

    def clear(self):
        self._remove_bands()
        self._wkb = None
        self._layer_id = ""

    def _removing(self, ids):
        if self._layer_id and self._layer_id in ids:
            self.clear()

    def teardown(self):
        if self._closed:
            return
        self._closed = True
        self.clear()
        self._conns.close()
