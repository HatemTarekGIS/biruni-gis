"""Chip (a small tag that can be clicked, ticked or removed) and Segmented (one choice out of a few, side by side)."""
import math

from qgis.PyQt.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QFontMetricsF, QPainter
from qgis.PyQt.QtWidgets import QAbstractButton, QSizePolicy, QToolTip, QWidget

from ..i18n import tr
from .draw import Themed, cross, focus_ring, hairline, smooth, start_align, visual, widget_font

CHIP_H = 26
SEG_H = 28


class Chip(Themed, QAbstractButton):
    """A tag with text. ``clicked`` when pressed; with ``checkable`` it keeps a ticked look (fill, border and bold
    text); with ``removable`` a small cross at the end emits ``removed`` (so does the Delete key)."""

    removed = pyqtSignal()

    def __init__(self, text="", removable=False, checkable=False, parent=None):
        super().__init__(parent)
        self._removable = removable
        self._x_hover = False
        self._x_down = False
        self._kbd = False
        self.setText(text)
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.toggled.connect(self._weight_changed)

    def _weight_changed(self, _on):
        self.updateGeometry()         # a ticked chip is bold, so wider: without this its text is cut

    def removable(self):
        return self._removable

    def _font(self):
        return widget_font(self, bold=self.isChecked())

    def sizeHint(self):
        # rounded up: the whole-number width is rounded down, and eliding to it cut the last letters off («خطوط المـ…»)
        w = math.ceil(QFontMetricsF(self._font()).horizontalAdvance(self.text())) + 20 + (18 if self._removable else 0)
        return QSize(min(260, max(36, w)), CHIP_H)

    def minimumSizeHint(self):
        return self.sizeHint()

    def is_cut(self):
        """True when the chip is too narrow for its words (a very long name); the tooltip then gives them."""
        room = self.width() - 10 - (26 if self._removable else 10)
        return QFontMetricsF(self._font()).horizontalAdvance(self.text()) > room

    def _x_rect(self):
        return visual(self, QRect(self.width() - 24, 0, 22, self.height())) if self._removable else QRect()

    # -- events ---------------------------------------------------------------------------------------------
    def mousePressEvent(self, event):
        if self._removable and self._x_rect().contains(event.position().toPoint()):
            self._x_down = True
            self.update()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._x_down:
            self._x_down = False
            inside = self._x_rect().contains(event.position().toPoint())
            self.update()
            if inside:
                self.removed.emit()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        over = self._removable and self._x_rect().contains(event.position().toPoint())
        if over != self._x_hover:
            self._x_hover = over
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._x_hover = False
        super().leaveEvent(event)
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)

    def keyPressEvent(self, event):
        if self._removable and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.removed.emit()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip and self._removable and self._x_rect().contains(e.pos()):
            QToolTip.showText(e.globalPos(), tr("Remove"), self)
            return True
        if e.type() == QEvent.Type.ToolTip and not self.toolTip() and self.is_cut():
            QToolTip.showText(e.globalPos(), self.text(), self)
            return True
        return super().event(e)

    # -- painting -------------------------------------------------------------------------------------------
    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        on = self.isEnabled()
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked():
            bg, edge, ink = QColor(t["accent_soft"]), QColor(t["accent"]), QColor(t["accent"])
        elif self.isDown() and not self._x_down:
            bg, edge, ink = QColor(t["pressed"]), QColor(t["control_border"]), QColor(t["text"])
        elif self.underMouse():
            bg, edge, ink = QColor(t["hover"]), QColor(t["control_border"]), QColor(t["text"])
        else:
            bg, edge, ink = QColor(t["button"]), QColor(t["border"]), QColor(t["text"])
        if not on:
            bg, edge, ink = QColor(t["window"]), QColor(t["border"]), QColor(t["text_disabled"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 6, 6)
        hairline(p, rect, edge, 6)
        f = self._font()
        p.setFont(f)
        p.setPen(ink)
        p.setLayoutDirection(self.layoutDirection())
        pad_end = 26 if self._removable else 10
        box = visual(self, QRect(10, 0, self.width() - 10 - pad_end, self.height()))
        p.drawText(box, int(start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(f).elidedText(self.text(), Qt.TextElideMode.ElideRight, box.width()))
        if self._removable:
            x = self._x_rect()
            if self._x_hover or self._x_down:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t["pressed"] if self._x_down else t["border"]))
                p.drawEllipse(QRectF(x.center().x() - 8, x.center().y() - 8, 16, 16))
            cross(p, x.center().x(), x.center().y(), QColor(t["text_dim"] if on else t["text_disabled"]), 3.0, 1.5)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)


class Segmented(Themed, QWidget):
    """A few choices side by side, exactly one chosen. ``set_items([(key, text)])`` or with a tooltip as a third
    part; ``changed(key)`` follows a pick. Texts shorten with an ellipsis when the width is short (the tooltip
    keeps the whole text). The left and right keys move the choice the way the eye sees it."""

    changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []    # (key, text, tip)
        self._current = ""
        self._hover = -1
        self._kbd = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_items(self, items):
        self._items = [(i[0], i[1], i[2] if len(i) > 2 else "") for i in items]
        if self._current not in [k for k, _t, _p in self._items]:
            self._current = self._items[0][0] if self._items else ""
        self.updateGeometry()
        self.update()

    def current(self):
        return self._current

    def set_current(self, key):
        if key != self._current and key in [k for k, _t, _p in self._items]:
            self._current = key
            self.update()

    def _natural(self):
        fm = QFontMetrics(widget_font(self, bold=True))
        return [max(52, fm.horizontalAdvance(text) + 24) for _k, text, _p in self._items]

    def sizeHint(self):
        return QSize(sum(self._natural()) or 80, SEG_H)

    def minimumSizeHint(self):
        return QSize(max(60, 40 * len(self._items)), SEG_H)

    def _rects(self):
        """Segment rectangles from the left edge; ``visual`` mirrors them for right to left."""
        n = len(self._items)
        if not n:
            return []
        nat = self._natural()
        total = self.width()
        scale = total / sum(nat)
        out, x = [], 0
        for i, w in enumerate(nat):
            wi = round(w * scale)
            if i == n - 1:
                wi = total - x
            out.append(QRect(x, 0, wi, self.height()))
            x += wi
        return out

    def _index_at(self, pos):
        for i, r in enumerate(self._rects()):
            if visual(self, r).contains(pos):
                return i
        return -1

    # -- events ---------------------------------------------------------------------------------------------
    def mouseMoveEvent(self, event):
        i = self._index_at(event.position().toPoint())
        if i != self._hover:
            self._hover = i
            self.setToolTip(self._items[i][2] or self._items[i][1] if i >= 0 else "")
            self.update()

    def leaveEvent(self, event):
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        i = self._index_at(event.position().toPoint())
        if i >= 0:
            self._pick(self._items[i][0])

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
            return
        keys = [k for k, _t, _p in self._items]
        if not keys:
            return
        i = keys.index(self._current) if self._current in keys else 0
        j = i + (-step if self.isRightToLeft() else step)
        if 0 <= j < len(keys):
            self._kbd = True
            self._pick(keys[j])

    def _pick(self, key):
        if key != self._current:
            self._current = key
            self.update()
            self.changed.emit(key)

    # -- painting -------------------------------------------------------------------------------------------
    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        on = self.isEnabled()
        whole = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["button"] if on else t["window"]))
        p.drawRoundedRect(whole, 6, 6)
        hairline(p, whole, QColor(t["control_border"] if on else t["border"]), 6)
        rects = self._rects()
        for i, (key, text, _tip) in enumerate(self._items):
            r = QRectF(visual(self, rects[i]))
            cell = r.adjusted(3, 4, -3, -4)
            chosen = key == self._current
            if chosen:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t["accent_soft"] if on else t["mid"]))
                p.drawRoundedRect(cell, 4, 4)
                hairline(p, cell, QColor(t["accent"] if on else t["border"]), 4)
            elif i == self._hover and on:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t["hover"]))
                p.drawRoundedRect(cell, 4, 4)
            if i < len(self._items) - 1 and key != self._current and self._items[i + 1][0] != self._current:
                x = r.left() if self.isRightToLeft() else r.right()      # the divider between two plain segments
                p.setPen(QColor(t["border"]))
                p.drawLine(QPointF(round(x) + 0.5, r.top() + 7), QPointF(round(x) + 0.5, r.bottom() - 7))
            f = widget_font(self, bold=chosen)
            p.setFont(f)
            p.setPen(QColor((t["accent"] if chosen else t["text"]) if on else t["text_disabled"]))
            p.setLayoutDirection(self.layoutDirection())
            box = cell.adjusted(8, 0, -8, 0).toRect()
            p.drawText(box, int(Qt.AlignmentFlag.AlignCenter),
                       QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, box.width()))
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)
