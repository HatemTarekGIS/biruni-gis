"""A banner that says one thing about the state of a panel: info, success, warning or danger."""
from qgis.PyQt.QtCore import QEvent, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPainterPath
from qgis.PyQt.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy

from .draw import StatusGlyph, Themed, focus_ring, hairline, kind_colors, smooth, visual, widget_font

GLYPH = 20


class _Action(Themed, QAbstractButton):
    """The banner's one button: text with a border in the banner's own colour."""

    def __init__(self, text, kind, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._kbd = False
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(QFontMetrics(widget_font(self, bold=True)).horizontalAdvance(self.text()) + 24, 26)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)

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
        strong, _soft = kind_colors(t, self.kind)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["pressed"]) if self.isDown() else QColor(t["card"] if not self.underMouse() else t["hover"]))
        p.drawRoundedRect(r, 5, 5)
        hairline(p, r, strong, 5)
        p.setFont(widget_font(self, bold=True))
        p.setPen(QColor(t["text"]))
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self.text())
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 6)


class Banner(Themed, QFrame):
    """``Banner(kind, text, action_text="")``. ``kind`` is info, success, warning or danger. The bar at the
    reading start, the sign and the border carry the kind; ``action`` is emitted by the button, if any."""

    action = pyqtSignal()

    def __init__(self, kind="info", text="", action_text="", parent=None):
        super().__init__(parent)
        self.kind = kind if kind in ("info", "success", "warning", "danger") else "info"
        self.setObjectName("Banner")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(self)
        lay.setSpacing(8)
        self._glyph = StatusGlyph(self.kind, GLYPH)
        lay.addWidget(self._glyph, 0, Qt.AlignmentFlag.AlignTop)
        self._label = QLabel(text)
        self._label.setObjectName("BannerText")
        self._label.setWordWrap(True)
        self._label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        lay.addWidget(self._label, 1)
        self._button = None
        self._lay = lay
        self._margins()
        self.set_action(action_text)

    def _margins(self):
        """16 px before the text (beside the bar), 10 after: margins are physical, so they swap for right to left."""
        start, end = 16, 10
        self._lay.setContentsMargins(end if self.isRightToLeft() else start, 8, start if self.isRightToLeft() else end, 8)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.LayoutDirectionChange:
            self._margins()
        super().changeEvent(event)

    def text(self):
        return self._label.text()

    def set_text(self, text):
        self._label.setText(text)

    def set_kind(self, kind):
        self.kind = kind if kind in ("info", "success", "warning", "danger") else "info"
        self._glyph.kind = self.kind
        if self._button is not None:
            self._button.kind = self.kind
        self.update()

    def set_action(self, text):
        if self._button is not None:
            self._lay.removeWidget(self._button)
            self._button.hide()
            self._button.deleteLater()
            self._button = None
        if text:
            self._button = _Action(text, self.kind)
            self._button.clicked.connect(self._pressed)
            self._lay.addWidget(self._button, 0, Qt.AlignmentFlag.AlignTop)

    def _pressed(self, _checked=False):
        self.action.emit()

    def action_button(self):
        return self._button

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        strong, soft = kind_colors(t, self.kind)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(soft)
        p.drawRoundedRect(r, 6, 6)
        edge = QColor(strong)
        edge.setAlphaF(0.45)
        hairline(p, self.rect(), edge, 6)
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.setClipPath(path)
        p.fillRect(visual(self, QRect(0, 0, 4, self.height())), strong)
