"""The small map of the chooser: the world's countries, the area a system is made for, and where the data is."""
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QSizePolicy, QWidget

from ..crs import catalog
from ..i18n import tr
from ..ui_kit import tokens

_shapes = None


def shapes():
    """[QPainterPath] of the countries in longitude and latitude, built once."""
    global _shapes
    if _shapes is None:
        _shapes = []
        geoms, _index = catalog.countries()
        for _iso, geom in geoms.values():
            parts = geom.asMultiPolygon() if geom.isMultipart() else [geom.asPolygon()]
            path = QPainterPath()
            for part in parts:
                for ring in part:
                    path.addPolygon(QPolygonF([QPointF(p.x(), p.y()) for p in ring]))
            _shapes.append((path, path.boundingRect()))
    return _shapes


class MapView(QWidget):
    """A click moves the place that the list of systems is for."""

    placed = pyqtSignal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(280, 180)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip(tr("Click on the map to see the systems made for that place"))
        self.area = []            # rectangles (west, south, east, north) of the chosen system
        self.area_name = ""
        self.data = None          # (west, south, east, north) of the data
        self.would_be = None      # (lon, lat) where the data would fall in the chosen system, when outside
        self.place = None         # (lon, lat)
        self._view = (-180.0, -90.0, 180.0, 90.0)

    def sizeHint(self):
        return QSize(520, 300)

    def show_state(self, place, data=None, area=(), area_name="", would_be=None):
        self.place, self.data, self.area, self.area_name, self.would_be = place, data, list(area), area_name, would_be
        self._frame()
        self.update()

    def _frame(self):
        """The part of the world shown: the data or the place, and the system's area near it."""
        xs, ys = [], []
        if self.data:
            xs += [self.data[0], self.data[2]]
            ys += [self.data[1], self.data[3]]
        elif self.place:
            xs.append(self.place[0])
            ys.append(self.place[1])
        if self.would_be:
            xs.append(self.would_be[0])
            ys.append(self.would_be[1])
        if not xs:                              # no data yet: the area of the system itself
            near = [box for box in self.area if 0 < box[2] - box[0] < 70]
            if not near:
                self._view = (-180.0, -60.0, 180.0, 80.0)
                return
            xs.append((near[0][0] + near[0][2]) / 2)
            ys.append((near[0][1] + near[0][3]) / 2)
        for west, south, east, north in self.area:
            if east - west < 70 and abs((west + east) / 2 - xs[0]) < 50:
                xs += [west, east]
                ys += [south, north]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        span = max(max(xs) - min(xs), (max(ys) - min(ys)) * 1.6, 8.0) * 1.35
        span = min(span, 360.0)
        self._view = (cx - span / 2, cy - span / 3.2, cx + span / 2, cy + span / 3.2)

    def _scale(self):
        west, south, east, north = self._view
        return min(self.width() / (east - west), self.height() / (north - south))

    def point(self, lon, lat):
        west, south, east, north = self._view
        k = self._scale()
        return QPointF(self.width() / 2 + (lon - (west + east) / 2) * k,
                       self.height() / 2 - (lat - (south + north) / 2) * k)

    def lonlat(self, pos):
        west, south, east, north = self._view
        k = self._scale()
        lon = (pos.x() - self.width() / 2) / k + (west + east) / 2
        lat = (self.height() / 2 - pos.y()) / k + (south + north) / 2
        return (max(-180.0, min(180.0, lon)), max(-90.0, min(90.0, lat)))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            lon, lat = self.lonlat(event.position())
            self.placed.emit(lon, lat)

    def _rect(self, box):
        return QRectF(self.point(box[0], box[3]), self.point(box[2], box[1])).normalized()

    def paintEvent(self, _event):
        t = tokens.ambient(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(frame, 8, 8)
        p.setClipPath(clip)
        p.fillRect(self.rect(), QColor(t["alt_base"]))
        k = self._scale()
        origin = self.point(0.0, 0.0)
        p.save()
        p.translate(origin)
        p.scale(k, -k)
        half_w, half_h = self.width() / 2 / k, self.height() / 2 / k
        west, south, east, north = self._view
        shown = QRectF((west + east) / 2 - half_w, (south + north) / 2 - half_h, half_w * 2, half_h * 2)
        pen = QPen(QColor(t["control_border"]), 1)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(QColor(t["panel"]))
        for path, box in shapes():
            if box.intersects(shown):
                p.drawPath(path)
        p.restore()
        accent = QColor(t["accent"])
        for box in self.area:
            if box[2] - box[0] > 300:          # the whole world: a frame round it says nothing
                continue
            r = self._rect(box)
            fill = QColor(accent)
            fill.setAlphaF(0.13)
            p.setBrush(fill)
            p.setPen(QPen(accent, 1.4, Qt.PenStyle.DashLine))
            p.drawRect(r)
        if self.data:
            brass = QColor(t["brass"])
            r = self._rect(self.data)
            if r.width() < 8 or r.height() < 8:
                c = r.center()
                r = QRectF(c.x() - 5, c.y() - 5, 10, 10)
            fill = QColor(brass)
            fill.setAlphaF(0.55)
            p.setBrush(fill)
            p.setPen(QPen(brass, 1.5))
            p.drawRect(r)
            self._label(p, t, r.center(), tr("Your data"), QColor(t["text"]), below=True)
        elif self.place:
            p.setBrush(accent)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(self.point(*self.place), 5, 5)
        if self.would_be:
            danger = QColor(t["danger"])
            there = self.point(*self.would_be)
            if self.data:
                here = self._rect(self.data).center()
                p.setPen(QPen(danger, 1.2, Qt.PenStyle.DashLine))
                p.drawLine(here, there)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(danger)
            p.drawEllipse(there, 5, 5)
            self._label(p, t, there, tr("Where this system would put it"), danger)
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(t["border"]), 1))
        p.drawRoundedRect(frame, 8, 8)

    def _label(self, p, t, at, text, colour, below=False):
        metrics = p.fontMetrics()
        w, h = metrics.horizontalAdvance(text) + 10, metrics.height() + 2
        x = max(4.0, min(self.width() - w - 4.0, at.x() - w / 2))
        y = at.y() + 10 if below else at.y() - h - 8
        y = max(4.0, min(self.height() - h - 4.0, y))
        box = QRectF(x, y, w, h)
        ground = QColor(t["base"])
        ground.setAlphaF(0.9)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ground)
        p.drawRoundedRect(box, 4, 4)
        p.setPen(colour)
        p.setLayoutDirection(self.layoutDirection())
        p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), text)
