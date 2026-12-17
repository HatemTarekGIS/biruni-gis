"""Parts of the Location tab's numbered steps: the block of a step, a full-width layer field, a tick option that wraps."""
from qgis.PyQt.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import format_number
from ..ui_kit.draw import Themed, chevron, focus_ring, hairline, smooth, start_align, visual, widget_font
from ..ui_kit.sentence import Slot

HEAD = 38           # the header of a block: the number and the title
BADGE = 24
PAD = 12
FIELD_H = 36


class StepBlock(Themed, QFrame):
    """A full-width block: a round number, a short title, the controls below. ``set_state``: "active" (the step to do
    next: a teal frame and a filled number), "done" (calm, a tick at the end of the header) or "todo" (calm).
    The number is always there, so the order 1, 2, 3 can be read at any moment."""

    def __init__(self, number, title, parent=None):
        super().__init__(parent)
        self._number = number
        self._title = title
        self._state = "todo"
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)       # as tall as its content, never more
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(PAD, HEAD, PAD, PAD)
        self.body.setSpacing(8)

    def state(self):
        return self._state

    def set_state(self, state):
        if state != self._state:
            self._state = state
            self.update()

    def title(self):
        return self._title

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        p.setOpacity(1.0 if self.isEnabled() else 0.5)
        active = self._state == "active"
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["card"]))
        p.drawRoundedRect(rect, 8, 8)
        hairline(p, self.rect(), QColor(t["accent"] if active else t["border"]), 8, 2.0 if active else 1.0)

        badge = QRectF(visual(self, QRect(PAD, (HEAD - BADGE) // 2 + 2, BADGE, BADGE)))
        if self._state == "active":
            p.setBrush(QColor(t["accent"]))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(badge)
            ink = QColor(t["accent_text"])
        elif self._state == "done":
            p.setBrush(QColor(t["accent_soft"]))
            p.setPen(QPen(QColor(t["accent"]), 1.2))
            p.drawEllipse(badge.adjusted(0.6, 0.6, -0.6, -0.6))
            ink = QColor(t["accent"])
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(t["control_border"]), 1.2))
            p.drawEllipse(badge.adjusted(0.6, 0.6, -0.6, -0.6))
            ink = QColor(t["text_dim"])
        f = widget_font(self, bold=True)
        p.setFont(f)
        p.setPen(QPen(ink, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawText(badge, int(Qt.AlignmentFlag.AlignCenter.value), format_number(self._number, 0))
        if self._state == "done":        # the state never rests on colour alone
            c = QRectF(visual(self, QRect(self.width() - PAD - BADGE, (HEAD - BADGE) // 2 + 2, BADGE, BADGE))).center()
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline([c + QPointF(-4.5, 0.2), c + QPointF(-1.4, 3.3), c + QPointF(4.6, -3.0)])

        p.setLayoutDirection(self.layoutDirection())
        tf = widget_font(self, delta=1.0, bold=True)
        p.setFont(tf)
        p.setPen(QColor(t["text"]))
        box = visual(self, QRect(PAD + BADGE + 10, 2, max(10, self.width() - 2 * PAD - 2 * BADGE - 20), HEAD))
        p.drawText(box, int(start_align(self).value) | int(Qt.AlignmentFlag.AlignVCenter.value),
                   QFontMetrics(tf).elidedText(self._title, Qt.TextElideMode.ElideRight, box.width()))


class LayerField(Slot):
    """A Slot that looks like a field of a form and takes the whole width: the layer's name at the reading start,
    a chevron at the end. The popup, the list and the signals are the Slot's."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(200, FIELD_H)

    def minimumSizeHint(self):
        return QSize(100, FIELD_H)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        on = self.isEnabled()
        hot = on and (self.underMouse() or self.isDown())
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["base"] if on else t["window"]))
        p.drawRoundedRect(rect, 6, 6)
        edge = QColor(t["accent"] if self.is_open() else t["text_dim"] if hot else t["control_border"] if on else t["border"])
        hairline(p, self.rect(), edge, 6, 2.0 if self.is_open() else 1.0)
        f = widget_font(self, bold=False)
        p.setFont(f)
        p.setPen(QColor(t["text"] if on else t["text_disabled"]))
        p.setLayoutDirection(self.layoutDirection())
        box = visual(self, self.rect().adjusted(12, 0, -34, 0))
        p.drawText(box, int(start_align(self).value) | int(Qt.AlignmentFlag.AlignVCenter.value),
                   QFontMetrics(f).elidedText(self._text, Qt.TextElideMode.ElideRight, box.width()))
        end = visual(self, self.rect().adjusted(self.width() - 28, 0, -8, 0))
        chevron(p, end.center().x(), end.center().y(), QColor(t["text_dim"] if on else t["text_disabled"]), 4.5, 1.7)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)

    def set_value(self, text, key=""):
        super().set_value(text, key)
        self.setToolTip(text)


class _Words(QLabel):
    clicked = pyqtSignal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class CheckOption(QWidget):
    """An ordinary tick box whose text wraps (a layer's name can be long) and can be clicked. ``toggled(bool)``."""

    toggled = pyqtSignal(bool)

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.box = QCheckBox()
        self.box.toggled.connect(self.toggled)
        row.addWidget(self.box, 0, Qt.AlignmentFlag.AlignTop)
        self.words = _Words()
        self.words.setWordWrap(True)
        self.words.setMinimumWidth(60)
        self.words.setCursor(Qt.CursorShape.PointingHandCursor)
        self.words.clicked.connect(self.box.toggle)
        row.addWidget(self.words, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setText(text)

    def setText(self, text):
        self.words.setText(text)
        self.box.setAccessibleName(text)

    def text(self):
        return self.words.text()

    def setToolTip(self, tip):
        self.box.setToolTip(tip)
        self.words.setToolTip(tip)

    def setChecked(self, on):
        self.box.setChecked(on)

    def isChecked(self):
        return self.box.isChecked()
