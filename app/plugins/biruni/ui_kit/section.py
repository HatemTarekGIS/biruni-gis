"""A section heading: brass text and a fine brass rule running to the end of the line."""
from qgis.PyQt.QtCore import QPointF, QRect, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import QWidget

from .draw import Themed, smooth, start_align, visual, widget_font


class Section(Themed, QWidget):
    """``Section(text)``: a heading for a group of controls. The rule is the instrument's own brass."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = text
        self.setFixedHeight(24)

    def text(self):
        return self._text

    def set_text(self, text):
        self._text = text
        self.update()

    def sizeHint(self):
        return QSize(QFontMetrics(widget_font(self, bold=True)).horizontalAdvance(self._text) + 40, 24)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        f = widget_font(self, bold=True)
        p.setFont(f)
        p.setPen(QColor(t["brass_text"]))
        p.setLayoutDirection(self.layoutDirection())
        w = QFontMetrics(f).horizontalAdvance(self._text)
        box = visual(self, QRect(0, 0, min(w + 2, self.width()), self.height()))
        p.drawText(box, int(start_align(self) | Qt.AlignmentFlag.AlignVCenter), self._text)
        rule = QColor(t["brass"])
        rule.setAlphaF(0.45)
        p.setPen(QPen(rule, 1))
        gap = w + 10
        if gap < self.width() - 4:
            r = visual(self, QRect(gap, 0, self.width() - gap, self.height()))
            y = self.height() // 2 + 0.5
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
