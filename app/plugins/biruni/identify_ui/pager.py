"""Previous, "2 of 5", next: the way through the things under one click. The arrows point to the start and to the end of
the reading direction, so in Arabic Previous is on the right and points right."""
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QSizePolicy, QWidget

from ..i18n import tr
from ..ui_kit import fmt
from ..ui_kit.draw import Themed, focus_ring, hairline, smooth


class Arrow(Themed, QAbstractButton):
    """A round button with a chevron. ``toward_end`` False points to the reading start."""

    def __init__(self, toward_end, accessible, parent=None):
        super().__init__(parent)
        self.toward_end = toward_end
        self._kbd = False
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(accessible)
        self.setToolTip(accessible)

    def sizeHint(self):
        return QSize(30, 30)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        on = self.isEnabled()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["pressed"] if self.isDown() else t["hover"] if (self.underMouse() and on) else t["card"]))
        p.drawEllipse(r)
        hairline(p, self.rect(), QColor(t["border"]), 15)
        points_right = self.toward_end != self.isRightToLeft()
        cx, cy, s = self.width() / 2, self.height() / 2, 4.5
        dx = s if points_right else -s
        path = QPainterPath(QPointF(cx - dx / 2, cy - s))
        path.lineTo(cx + dx / 2, cy)
        path.lineTo(cx - dx / 2, cy + s)
        p.setPen(QPen(QColor(t["icon"] if on else t["text_disabled"]), 1.8, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 15)


class Pager(QWidget):
    previous = pyqtSignal()
    next = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.prev_button = Arrow(False, tr("Previous"))
        self.next_button = Arrow(True, tr("Next"))
        self.label = QLabel()
        self.label.setObjectName("Hint")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.prev_button)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.next_button)
        self.prev_button.clicked.connect(self._prev)
        self.next_button.clicked.connect(self._next)

    def _prev(self, _checked=False):
        self.previous.emit()

    def _next(self, _checked=False):
        self.next.emit()

    def set_position(self, index, count):
        """``index`` counts from 0."""
        self.label.setText(tr("{i} of {n}").format(i=fmt.count(index + 1), n=fmt.count(count)))
        self.prev_button.setEnabled(index > 0)
        self.next_button.setEnabled(index < count - 1)
        self.setAccessibleName(self.label.text())
