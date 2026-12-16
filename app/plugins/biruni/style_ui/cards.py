"""Which cards a layer gets, and the picker for colour sets."""
from qgis.PyQt.QtCore import QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import QAbstractButton, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import tr
from ..ui_kit.draw import Themed, focus_ring, hairline, smooth, start_align, visual, widget_font
from . import raster, sets

ROW_H = 36
STRIP = 76


def vector_cards(kind):
    """[(key, picture, title, hint, reason)] for "point", "line" or "polygon" layers, in reading order."""
    points = tr("For point layers")
    both = tr("For point and line layers")
    return [
        ("single", "style_single", tr("One symbol"), tr("Every feature looks the same"), ""),
        ("type", "style_type", tr("By type"), tr("A colour for each value of a field"), ""),
        ("color", "style_color", tr("Colour"), tr("By number: colour"), ""),
        ("size", "style_size", tr("Size"), tr("By number: size"), "" if kind in ("point", "line") else both),
        ("heat", "style_heat", tr("Heat map"), tr("Shows where points crowd together"), "" if kind == "point" else points),
        ("cluster", "style_cluster", tr("Clusters"), tr("Groups close points into one mark"),
         "" if kind == "point" else points),
    ]


def raster_cards(layer=None):
    why = raster.reasons(layer) if layer is not None else {}
    return [
        ("gray", "raster_gray", tr("Grey"), tr("One band in shades of grey"), why.get("gray", "")),
        ("color", "raster_color", tr("Colour"), tr("Colours by value"), why.get("color", "")),
        ("shade", "raster_shade", tr("Hillshade"), tr("Shaded relief from a height layer"), why.get("shade", "")),
        ("rgb", "raster_rgb", tr("True colours"), tr("Three bands as red, green and blue"), why.get("rgb", "")),
    ]


def cards_for(kind, layer=None):
    return raster_cards(layer) if kind == "raster" else vector_cards(kind)


class SetRow(Themed, QAbstractButton):
    """One colour set: its name at the reading start, a strip that shows the colours at the end, a tick when chosen."""

    def __init__(self, key, kind, parent=None):
        super().__init__(parent)
        self.key = key
        self._kind = kind
        self._kbd = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.retitle()

    def retitle(self):
        self.setText(sets.label(self.key))
        self.setAccessibleName(self.text())

    def set_kind(self, kind):
        self._kind = kind
        self.update()

    def sizeHint(self):
        return QSize(200, ROW_H)

    def nextCheckState(self):
        self.setChecked(True)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = self.isChecked()
        if on:
            bg, line, width = QColor(t["accent_soft"]), QColor(t["accent"]), 2.0
        elif self.isDown():
            bg, line, width = QColor(t["pressed"]), QColor(t["control_border"]), 1.0
        elif self.underMouse():
            bg, line, width = QColor(t["card_hover"]), QColor(t["control_border"]), 1.0
        else:
            bg, line, width = QColor(t["card"]), QColor(t["border"]), 1.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 6, 6)
        hairline(p, rect, line, 6, width)
        # the strip at the reading end
        strip = visual(self, QRect(self.width() - 12 - STRIP, (self.height() - 16) // 2, STRIP, 16))
        self._paint_strip(p, QRectF(strip), t)
        # the name before it, then the tick in front of the name
        f = widget_font(self)
        p.setFont(f)
        p.setPen(QColor(t["text"]))
        p.setLayoutDirection(self.layoutDirection())
        box = visual(self, QRect(34, 0, self.width() - 34 - STRIP - 12 - 10, self.height()))
        p.drawText(box, int(start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(f).elidedText(self.text(), Qt.TextElideMode.ElideRight, box.width()))
        mark = QRectF(visual(self, QRect(11, (self.height() - 14) // 2, 14, 14)))
        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["accent"]))
            p.drawEllipse(mark)
            p.setPen(QPen(QColor(t["accent_text"]), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            c = mark.center()
            p.drawPolyline([c + _pt(-3.3, 0.2), c + _pt(-0.9, 2.6), c + _pt(3.4, -2.4)])
        else:
            p.setPen(QPen(QColor(t["control_border"]), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(mark.adjusted(0.5, 0.5, -0.5, -0.5))
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)

    def _paint_strip(self, p, r, t):
        colors = sets.preview(self._kind, self.key)
        p.setPen(Qt.PenStyle.NoPen)
        rtl = self.isRightToLeft()
        n = len(colors)
        if self._kind == "type":
            gap = 2.0
            w = (r.width() - gap * (n - 1)) / n
            for i, c in enumerate(colors):
                x = r.right() - (i + 1) * w - i * gap if rtl else r.left() + i * (w + gap)
                p.setBrush(QColor(c))
                p.drawRoundedRect(QRectF(x, r.top(), w, r.height()), 3, 3)
            return
        from qgis.PyQt.QtGui import QPainterPath

        clip = QPainterPath()
        clip.addRoundedRect(r, 4, 4)
        p.save()
        p.setClipPath(clip)
        w = r.width() / n
        for i, c in enumerate(colors):
            x = r.right() - (i + 1) * w if rtl else r.left() + i * w
            p.setBrush(QColor(c))
            p.drawRect(QRectF(x, r.top(), w + 0.6, r.height()))
        p.restore()
        hairline(p, r, QColor(t["border"]), 4)


def _pt(x, y):
    from qgis.PyQt.QtCore import QPointF

    return QPointF(x, y)


class SetPicker(QWidget):
    """The three colour sets one under the other; ``chosen(key)`` follows a pick."""

    chosen = pyqtSignal(str)

    def __init__(self, kind="type", parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self._rows = []
        for key in sets.KEYS:
            row = SetRow(key, kind, self)
            row.clicked.connect(self._picked)
            col.addWidget(row)
            self._rows.append(row)

    def set_kind(self, kind):
        for r in self._rows:
            r.set_kind(kind)

    def set_current(self, key):
        for r in self._rows:
            r.setChecked(r.key == key)

    def current(self):
        return next((r.key for r in self._rows if r.isChecked()), "")

    def retitle(self):
        for r in self._rows:
            r.retitle()

    def _picked(self, _checked=False):
        row = self.sender()
        if row is not None and row.isChecked():
            self.set_current(row.key)
            self.chosen.emit(row.key)
