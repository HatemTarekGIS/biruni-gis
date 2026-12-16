"""Drawing helpers shared by the painted kit widgets: tokens, reading direction, focus ring, status glyphs."""
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, QSize
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import QLabel, QSizePolicy, QStyle, QWidget

from . import tokens as tk

KINDS = ("info", "success", "warning", "danger")
UNIT = 8      # the spacing rhythm; half steps (4) are used inside small controls


class Themed:
    """Mixin: ``self.tk()`` gives the tokens (ambient from the palette unless ``set_tokens`` was called)."""
    _tokens = None

    def set_tokens(self, t):
        self._tokens = t
        self.update()

    def tk(self):
        return self._tokens or tk.ambient(self)


def kind_colors(t, kind):
    """(strong colour, soft fill) of a status kind."""
    if kind not in KINDS:
        kind = "info"
    return QColor(t[kind]), QColor(t[kind + "_soft"])


def visual(widget, rect):
    """``rect`` (laid out from the left) mirrored for the widget's layout direction."""
    return QStyle.visualRect(widget.layoutDirection(), widget.rect(), rect)


def start_align(widget):
    """The horizontal alignment of the reading start (right in Arabic)."""
    return QStyle.visualAlignment(widget.layoutDirection(), Qt.AlignmentFlag.AlignLeft)


def end_align(widget):
    return QStyle.visualAlignment(widget.layoutDirection(), Qt.AlignmentFlag.AlignRight)


def smooth(p):
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)


def hairline(p, rect, color, radius=0.0, width=1.0):
    """A 1 px border drawn inside ``rect`` so it is never clipped."""
    p.setPen(QPen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    h = width / 2
    p.drawRoundedRect(QRectF(rect).adjusted(h, h, -h, -h), radius, radius)


def focus_ring(p, rect, t, radius=6.0):
    """The keyboard focus ring: 2 px teal, one pixel off the control, never colour alone (it is a new outline)."""
    p.setPen(QPen(QColor(t["accent"]), 2.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), radius, radius)


def chevron(p, cx, cy, color, size=4.0, width=1.6):
    """A small down chevron centred on (cx, cy)."""
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(cx - size, cy - size / 2))
    path.lineTo(cx, cy + size / 2)
    path.lineTo(cx + size, cy - size / 2)
    p.drawPath(path)


def cross(p, cx, cy, color, size=3.2, width=1.6):
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(cx - size, cy - size), QPointF(cx + size, cy + size))
    p.drawLine(QPointF(cx - size, cy + size), QPointF(cx + size, cy - size))


def status_glyph(p, kind, rect, color, ground):
    """A status sign with a shape of its own, so the kind never rests on colour alone: info is a circle with an
    i, success a circle with a tick, warning a triangle with a bar, danger an octagon with a cross."""
    r = QRectF(rect)
    c = r.center()
    s = min(r.width(), r.height()) / 2 - 0.5
    pen = QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "warning":
        tri = QPainterPath(QPointF(c.x(), c.y() - s))
        tri.lineTo(c.x() + s, c.y() + s * 0.82)
        tri.lineTo(c.x() - s, c.y() + s * 0.82)
        tri.closeSubpath()
        p.drawPath(tri)
        p.drawLine(QPointF(c.x(), c.y() - s * 0.25), QPointF(c.x(), c.y() + s * 0.2))
        p.drawPoint(QPointF(c.x(), c.y() + s * 0.52))
    elif kind == "danger":
        k = s * 0.42
        oct_ = QPainterPath(QPointF(c.x() - k, c.y() - s))
        for dx, dy in ((k, -s), (s, -k), (s, k), (k, s), (-k, s), (-s, k), (-s, -k)):
            oct_.lineTo(c.x() + dx, c.y() + dy)
        oct_.closeSubpath()
        p.drawPath(oct_)
        d = s * 0.38
        p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
        p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))
    elif kind == "success":
        p.drawEllipse(c, s, s)
        tick = QPainterPath(QPointF(c.x() - s * 0.42, c.y() + s * 0.02))
        tick.lineTo(c.x() - s * 0.1, c.y() + s * 0.36)
        tick.lineTo(c.x() + s * 0.46, c.y() - s * 0.32)
        p.drawPath(tick)
    else:
        p.drawEllipse(c, s, s)
        p.drawLine(QPointF(c.x(), c.y() - s * 0.08), QPointF(c.x(), c.y() + s * 0.42))
        p.drawPoint(QPointF(c.x(), c.y() - s * 0.42))


class StatusGlyph(Themed, QWidget):
    """A status sign as a widget (see status_glyph) in the kind's own colour."""

    def __init__(self, kind="info", size=20, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        strong, soft = kind_colors(t, self.kind)
        status_glyph(p, self.kind, QRectF(self.rect()).adjusted(1, 1, -1, -1), strong, soft)


class ElidedLabel(QLabel):
    """A one-line label that shortens with an ellipsis instead of widening its panel; the full text is the tooltip
    when it was cut. Placed at the reading start whatever its words are."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    def set_full_text(self, text):
        self._full = text or ""
        self.setText(self._full)
        self._tip()
        self.updateGeometry()
        self.update()

    def _tip(self):
        cut = QFontMetrics(self.font()).horizontalAdvance(self._full) > self.contentsRect().width()
        self.setToolTip(self._full if cut else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._tip()

    def full_text(self):
        return self._full

    def minimumSizeHint(self):
        return QSize(16, QFontMetrics(self.font()).height())

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        return QSize(fm.horizontalAdvance(self._full) + 2, fm.height())

    def paintEvent(self, _event):
        p = QPainter(self)
        smooth(p)
        p.setLayoutDirection(self.layoutDirection())
        r = self.contentsRect()
        text = QFontMetrics(self.font()).elidedText(self._full, Qt.TextElideMode.ElideRight, r.width())
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(r, int(start_align(self) | Qt.AlignmentFlag.AlignVCenter), text)


def widget_font(widget, pt=None, bold=None, delta=0.0):
    f = widget.font()
    if pt is not None:
        f.setPointSizeF(pt)
    elif delta:
        f.setPointSizeF(f.pointSizeF() + delta)
    if bold is not None:
        f.setBold(bold)
    return f
