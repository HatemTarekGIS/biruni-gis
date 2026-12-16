"""The quick controls of the panel: a painted slider with its row, and a colour swatch that opens a small palette.

Both paint themselves from the palette in use (they follow a theme switch by themselves) and mirror for right to left."""
from qgis.PyQt.QtCore import QObject, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import (QAbstractButton, QAbstractSlider, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
                                 QWidget)

from ..i18n import tr
from ..ui_kit import fmt
from ..ui_kit import tokens as tk
from ..ui_kit.draw import Themed, chevron, focus_ring, hairline, smooth, visual, widget_font
from ..ui_kit.sentence import ChooserPopup

GROOVE = 4
HANDLE = 16
ROW_H = 28


class KitSlider(Themed, QAbstractSlider):
    """A horizontal slider: a thin groove, the part up to the handle in the accent colour, a round handle. The
    value grows toward the reading end. ``began`` and ``ended`` frame one drag (one undo step); a key press is
    its own step."""

    began = pyqtSignal()
    ended = pyqtSignal()

    def __init__(self, low=0, high=100, parent=None):
        super().__init__(parent)
        self.setOrientation(Qt.Orientation.Horizontal)
        self.setRange(low, high)
        self.setSingleStep(1)
        self.setPageStep(10)
        self._kbd = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(120, ROW_H)

    def minimumSizeHint(self):
        return QSize(60, ROW_H)

    # -- geometry -------------------------------------------------------------------------------------------
    def _track(self):
        """The groove's physical span: left and right x of the centres the handle can reach."""
        return HANDLE / 2 + 1, self.width() - HANDLE / 2 - 1

    def _fraction(self):
        span = self.maximum() - self.minimum()
        return (self.value() - self.minimum()) / span if span else 0.0

    def _x_of(self, fraction):
        left, right = self._track()
        return right - (right - left) * fraction if self.isRightToLeft() else left + (right - left) * fraction

    def _value_at(self, x):
        left, right = self._track()
        f = min(1.0, max(0.0, (x - left) / (right - left))) if right > left else 0.0
        if self.isRightToLeft():
            f = 1.0 - f
        return round(self.minimum() + f * (self.maximum() - self.minimum()))

    # -- events ---------------------------------------------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._kbd = False
        self.setSliderDown(True)
        self.began.emit()
        self.setValue(self._value_at(event.position().x()))
        self.update()

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
        self.update()

    def mouseReleaseEvent(self, event):
        if self.isSliderDown():
            self.setSliderDown(False)
            self.ended.emit()
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)

    def keyPressEvent(self, event):
        key = event.key()
        sign = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Up: 1, Qt.Key.Key_Down: -1}.get(key)
        if sign is not None:
            if self.isRightToLeft() and key in (Qt.Key.Key_Right, Qt.Key.Key_Left):
                sign = -sign
            self._kbd = True
            self.began.emit()
            self.setValue(self.value() + sign * self.singleStep())
            self.ended.emit()
        elif key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.began.emit()
            self.setValue(self.value() + (1 if key == Qt.Key.Key_PageUp else -1) * self.pageStep())
            self.ended.emit()
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            self.began.emit()
            self.setValue(self.minimum() if key == Qt.Key.Key_Home else self.maximum())
            self.ended.emit()
        else:
            super().keyPressEvent(event)

    def sliderChange(self, change):
        super().sliderChange(change)
        self.update()

    # -- painting -------------------------------------------------------------------------------------------
    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        on = self.isEnabled()
        cy = self.height() / 2
        left, right = self._track()
        groove = QRectF(left - HANDLE / 2 + 2, cy - GROOVE / 2, right - left + HANDLE - 4, GROOVE)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["border"] if on else t["window"]))
        p.drawRoundedRect(groove, GROOVE / 2, GROOVE / 2)
        x = self._x_of(self._fraction())
        if self.isRightToLeft():
            fill = QRectF(x, cy - GROOVE / 2, groove.right() - x, GROOVE)
        else:
            fill = QRectF(groove.left(), cy - GROOVE / 2, x - groove.left(), GROOVE)
        p.setBrush(QColor(t["accent"] if on else t["text_disabled"]))
        p.drawRoundedRect(fill, GROOVE / 2, GROOVE / 2)
        grow = 1.5 if (self.isSliderDown() or self.underMouse()) and on else 0.0
        r = HANDLE / 2 - 2 + grow
        p.setBrush(QColor(t["card"]))
        p.setPen(QPen(QColor(t["accent"] if on else t["text_disabled"]), 2.0))
        p.drawEllipse(QPointF(x, cy), r, r)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(x - HANDLE / 2 - 2, cy - HANDLE / 2 - 2, HANDLE + 4, HANDLE + 4), t, HANDLE / 2 + 2)


class SliderRow(QWidget):
    """A word, a slider and the number it is at. ``edited(value)`` while it moves, ``began`` and ``ended`` frame a drag."""

    edited = pyqtSignal(int)
    began = pyqtSignal()
    ended = pyqtSignal()

    def __init__(self, text, low=0, high=100, unit="%", scale=1.0, decimals=0, parent=None):
        super().__init__(parent)
        self._unit, self._scale, self._decimals = unit, scale, decimals
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.label = QLabel(text)
        self.label.setMinimumWidth(78)
        self.label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.label)
        self.slider = KitSlider(low, high)
        lay.addWidget(self.slider, 1)
        self.value_label = QLabel()
        self.value_label.setObjectName("Hint")
        self.value_label.setMinimumWidth(44)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.value_label)
        self.slider.valueChanged.connect(self._moved)
        self.slider.began.connect(self.began)
        self.slider.ended.connect(self.ended)
        self._show()

    def value(self):
        return self.slider.value()

    def set_value(self, v):
        """Show a value without telling anyone."""
        was = self.slider.blockSignals(True)
        self.slider.setValue(int(v))
        self.slider.blockSignals(was)
        self._show()

    def set_range(self, low, high):
        was = self.slider.blockSignals(True)
        self.slider.setRange(low, high)
        self.slider.blockSignals(was)
        self._show()

    def _show(self):
        v = self.slider.value() * self._scale
        text = fmt.number(v, self._decimals) + (" " + self._unit if self._unit else "")
        self.value_label.setText(fmt.isolate(text))

    def _moved(self, v):
        self._show()
        self.edited.emit(v)


class PalettePopup(QObject):
    """The small palette: a few colours, "Automatic" when allowed, and "More colours…". It opens under any rectangle of
    any widget; ``picked(hex)``, ``more`` and ``automatic`` follow the choice."""

    picked = pyqtSignal(str)
    more = pyqtSignal()
    automatic = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._popup = None

    def open(self, widget, rect, colors, current, allow_auto=False):
        self.close()
        pop = ChooserPopup(widget)
        pop.setLayoutDirection(widget.layoutDirection())
        holder = _Palette(colors, current, allow_auto, pop)
        holder.chosen.connect(self._chosen)
        holder.more.connect(self._more)
        holder.automatic.connect(self._auto)
        pop.set_content(holder)
        pop.adjustSize()
        w, h = pop.sizeHint().width(), pop.sizeHint().height()
        rtl = widget.isRightToLeft()
        x = widget.mapToGlobal(rect.bottomRight()).x() - w if rtl else widget.mapToGlobal(rect.bottomLeft()).x()
        y = widget.mapToGlobal(rect.bottomLeft()).y() + 2
        pop.setGeometry(x, y, w, h)
        pop.closed.connect(self._gone)
        self._popup = pop
        pop.show()

    def is_open(self):
        return self._popup is not None and self._popup.isVisible()

    def close(self):
        if self._popup is not None:
            self._popup.hide()

    def _gone(self):
        pop, self._popup = self._popup, None
        if pop is not None:
            pop.deleteLater()

    def _chosen(self, color):
        self.close()
        self.picked.emit(color)

    def _more(self):
        self.close()
        self.more.emit()

    def _auto(self):
        self.close()
        self.automatic.emit()


class ColorSwatch(Themed, QAbstractButton):
    """A small colour tile that opens the palette. ``picked(hex)`` follows a choice."""

    picked = pyqtSignal(str)
    more = pyqtSignal()
    automatic = pyqtSignal()

    def __init__(self, color="#2a9d8f", parent=None):
        super().__init__(parent)
        self._color = color
        self._auto = False
        self._colors = []
        self._allow_auto = False
        self._kbd = False
        self._pal = PalettePopup(self)
        self._pal.picked.connect(self.picked)
        self._pal.more.connect(self.more)
        self._pal.automatic.connect(self.automatic)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.clicked.connect(self.open_palette)

    def sizeHint(self):
        return QSize(54, ROW_H - 2)

    def color(self):
        return self._color

    def set_color(self, color, auto=False):
        self._color, self._auto = color, auto
        self.update()

    def set_palette_colors(self, colors, allow_auto=False):
        self._colors = list(colors)
        self._allow_auto = allow_auto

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
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["button"]))
        p.drawRoundedRect(rect, 6, 6)
        hairline(p, rect, QColor(t["control_border"] if self.underMouse() else t["border"]), 6)
        tile = visual(self, QRect(8, 7, 24, self.height() - 14))
        p.setPen(QPen(QColor(t["control_border"]), 1.0))
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(QRectF(tile), 4, 4)
        end = visual(self, QRect(self.width() - 18, 0, 12, self.height()))
        chevron(p, end.center().x(), end.center().y(), QColor(t["text_dim"]), 3.2, 1.4)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)

    def open_palette(self):
        if self.isEnabled():
            self._pal.open(self, self.rect(), self._colors, self._color, self._allow_auto)

    def palette_open(self):
        return self._pal.is_open()


class _Dot(Themed, QAbstractButton):
    def __init__(self, color, current, parent=None):
        super().__init__(parent)
        self._color = color
        self._current = current
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(color.upper())
        self.setAccessibleName(color.upper())
        self.setFixedSize(26, 26)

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
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        p.setPen(QPen(QColor(t["control_border"]), 1.0))
        p.setBrush(QColor(self._color))
        p.drawEllipse(r)
        if self._current or self.underMouse() or self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(t["accent"]), 2.0))
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))


class _Palette(QWidget):
    chosen = pyqtSignal(str)
    more = pyqtSignal()
    automatic = pyqtSignal()
    PER_ROW = 6

    def __init__(self, colors, current, allow_auto, parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(4, 4, 4, 4)
        col.setSpacing(2)
        row = None
        shown = list(dict.fromkeys([c.lower() for c in colors] + ["#ffffff", "#bdbdbd", "#666666", "#000000"]))
        for i, c in enumerate(shown):
            if i % self.PER_ROW == 0:
                row = QHBoxLayout()
                row.setSpacing(2)
                col.addLayout(row)
            dot = _Dot(c, c == current.lower(), self)
            dot.clicked.connect(self._dot)
            row.addWidget(dot)
        if row is not None:
            row.addStretch(1)
        if allow_auto:
            auto = QPushButton(tr("Automatic"))
            auto.setObjectName("Secondary")
            auto.clicked.connect(self.automatic)
            col.addWidget(auto)
        more = QPushButton(tr("More colours…"))
        more.setObjectName("Secondary")
        more.clicked.connect(self.more)
        col.addWidget(more)

    def _dot(self):
        dot = self.sender()
        if dot is not None:
            self.chosen.emit(dot._color)
