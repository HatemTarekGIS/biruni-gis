"""Cards that show a choice as a drawing with one word: PictureCard and CardGrid."""
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import QAbstractButton, QLabel, QVBoxLayout, QWidget

from . import pictures
from . import tokens as tk
from .draw import Themed, focus_ring, hairline, smooth, visual, widget_font
from .flow import FlowLayout

PIC_W, PIC_H = 60, 40
CARD_W, CARD_H = 84, 80


class PictureCard(Themed, QAbstractButton):
    """A drawing, one word, one line of hint (tooltip and the grid's hint line). Checkable; the focus ring
    shows for the keyboard only. A card with a reason is dimmed and refuses (it never becomes checked)."""

    picked = pyqtSignal(str)
    hovered = pyqtSignal(str)
    navigate = pyqtSignal(str, int, int)

    def __init__(self, key="", picture="", title="", hint="", parent=None):
        super().__init__(parent)
        self.key = key
        self._picture = picture
        self._title = title
        self._hint = hint
        self._reason = ""
        self._kbd = False
        self.setCheckable(True)
        self.setText(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setFont(widget_font(self, bold=True))
        self.clicked.connect(self._clicked)
        self._describe()

    # -- state ----------------------------------------------------------------------------------------------
    def reason(self):
        return self._reason

    def hint(self):
        return self._hint

    def set_reason(self, reason):
        self._reason = reason or ""
        self.setCursor(Qt.CursorShape.ArrowCursor if self._reason else Qt.CursorShape.PointingHandCursor)
        self._describe()
        self.update()

    def _describe(self):
        self.setToolTip(self._reason or self._hint)
        self.setAccessibleName(self._title)
        self.setAccessibleDescription(" ".join(x for x in (self._hint, self._reason) if x))

    def nextCheckState(self):
        if not self._reason:
            self.setChecked(True)

    def _clicked(self, _checked=False):
        self.picked.emit(self.key)

    # -- size and events ------------------------------------------------------------------------------------
    def sizeHint(self):
        return QSize(CARD_W, CARD_H)

    def minimumSizeHint(self):
        return QSize(CARD_W - 8, CARD_H)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.hovered.emit(self.key)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hovered.emit("")
        self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
                                       Qt.FocusReason.ShortcutFocusReason)
        self.hovered.emit(self.key)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._kbd = False
        self.hovered.emit("")

    def keyPressEvent(self, event):
        k = event.key()
        step = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1),
                Qt.Key.Key_Down: (0, 1)}.get(k)
        if step:
            self._kbd = True
            self.navigate.emit(self.key, *step)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    # -- painting -------------------------------------------------------------------------------------------
    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        blocked = bool(self._reason) or not self.isEnabled()
        checked = self.isChecked() and not self._reason
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if checked:
            bg, line, width = QColor(t["accent_soft"]), QColor(t["accent"]), 2.0
        elif self.isDown() and not blocked:
            bg, line, width = QColor(t["pressed"]), QColor(t["control_border"]), 1.0
        elif self.underMouse() and not blocked:
            bg, line, width = QColor(t["card_hover"]), tk.mix(t["border"], t["accent"], 0.55), 1.0
        else:
            bg, line, width = QColor(t["card"]), QColor(t["border"]), 1.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 6, 6)
        hairline(p, rect, line, 6, width)

        dpr = self.devicePixelRatioF()
        pm = pictures.picture(self._picture, t, (PIC_W, PIC_H), dpr, self.isRightToLeft()) if self._picture else None
        if pm is not None:
            p.setOpacity(0.38 if blocked else 1.0)
            p.drawPixmap(QPointF(rect.center().x() - PIC_W / 2, rect.top() + 7), pm)
            p.setOpacity(1.0)
        fm = QFontMetrics(self.font())
        text = fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(rect.width() - 8))
        p.setFont(self.font())
        p.setPen(QColor(t["text_disabled"] if blocked else t["text"]))
        p.setLayoutDirection(self.layoutDirection())
        area = QRectF(rect.left() + 4, rect.top() + 7 + PIC_H + 3, rect.width() - 8, fm.height() + 2)
        p.drawText(area, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), text)

        if checked:     # a tick as well as the colour: the state never rests on colour alone
            cell = visual(self, QRectF(rect.left() + 5, rect.top() + 5, 12, 12).toRect())
            c = QRectF(cell)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["accent"]))
            p.drawEllipse(c)
            p.setPen(QPen(QColor(t["accent_text"]), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(c.left() + 3.2, c.center().y() + 0.2), QPointF(c.left() + 5.3, c.center().y() + 2.4),
                            QPointF(c.left() + 8.9, c.center().y() - 2.2)])
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)


class CardGrid(QWidget):
    """Cards in rows of equal width that wrap with the panel, one of them current. ``chosen(key)`` when the user
    picks a usable card; ``refused(key, reason)`` when they pick a dimmed one. Under the cards one line shows the
    hint of the card the pointer or the keyboard is on (its reason when dimmed)."""

    chosen = pyqtSignal(str)
    refused = pyqtSignal(str, str)
    card_class = PictureCard                # a window with bigger cards gives its own class and its own layout

    def make_flow(self, holder):
        return FlowLayout(holder, equal=True)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cards = []
        self._current = ""
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self.holder = QWidget()
        self.flow = self.make_flow(self.holder)
        self.flow.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self.holder)
        self.line = QLabel()
        self.line.setObjectName("Hint")
        self.line.setWordWrap(True)
        self.line.setMinimumHeight(QFontMetrics(self.line.font()).height() + 2)
        col.addWidget(self.line)

    def set_cards(self, cards):
        """[(key, picture_name, title, hint, reason_if_disabled)]; the reason may be left out."""
        for card in self._cards:
            self.flow.removeWidget(card)
            card.hide()
            card.deleteLater()
        self._cards = []
        for entry in cards:
            key, picture, title, hint = entry[:4]
            card = self.card_class(key, picture, title, hint, self.holder)
            card.set_reason(entry[4] if len(entry) > 4 else "")
            card.picked.connect(self._picked)
            card.hovered.connect(self._hover)
            card.navigate.connect(self._navigate)
            self.flow.addWidget(card)
            self._cards.append(card)
        self.set_current(self._current)

    def keys(self):
        return [c.key for c in self._cards]

    def card(self, key):
        return next((c for c in self._cards if c.key == key), None)

    def current(self):
        return self._current

    def set_current(self, key):
        self._current = key if self.card(key) is not None else ""
        for c in self._cards:
            c.setChecked(c.key == self._current)
        self._hover("")

    def set_reason(self, key, reason):
        c = self.card(key)
        if c is not None:
            c.set_reason(reason)
            self._hover("")

    # -- slots ----------------------------------------------------------------------------------------------
    def _picked(self, key):
        c = self.card(key)
        if c is None:
            return
        if c.reason():
            c.setChecked(c.key == self._current)
            self.refused.emit(key, c.reason())
            self._hover(key)
            return
        if key != self._current:
            self.set_current(key)
            self.chosen.emit(key)

    def _hover(self, key):
        c = self.card(key) or self.card(self._current)
        self.line.setText((c.reason() or c.hint()) if c is not None else "")

    def _navigate(self, key, dx, dy):
        here = self.card(key)
        if here is None:
            return
        c0 = here.geometry().center()
        best, best_cost = None, None
        for c in self._cards:
            if c is here:
                continue
            d = c.geometry().center() - c0
            along, across = (d.x() * dx, abs(d.y())) if dx else (d.y() * dy, abs(d.x()))
            if along <= 0:
                continue
            cost = across * 4 + along
            if best_cost is None or cost < best_cost:
                best, best_cost = c, cost
        if best is not None:
            best.setFocus(Qt.FocusReason.TabFocusReason)
