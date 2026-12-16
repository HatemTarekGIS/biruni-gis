"""A sentence made of words and widgets: "Select from [Streets] those that [intersect] [Parcels]".

The template is translated whole, so each language puts the slots where its grammar wants them; the slots are
widgets (Slot pills, a number box, anything). Words and slots wrap like text and start at the reading start."""
import re

from qgis.PyQt.QtCore import QPoint, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter
from qgis.PyQt.QtWidgets import QAbstractButton, QFrame, QLabel, QToolButton, QVBoxLayout, QWidget

from . import tokens as tk
from .draw import Themed, chevron, focus_ring, hairline, smooth, start_align, visual, widget_font
from .flow import FlowLayout

SLOT_H = 28
_PLACEHOLDER = re.compile(r"(\{[A-Za-z_][A-Za-z_0-9]*\})")


class _Option(Themed, QAbstractButton):
    """One row of a Slot's list: the word at the reading start, a tick at the end when it is the current one."""

    picked = pyqtSignal(str, str)

    def __init__(self, key, text, current, parent=None):
        super().__init__(parent)
        self.key = key
        self._text = text
        self._current = current
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.clicked.connect(self._emit)

    def _emit(self, _checked=False):
        self.picked.emit(self.key, self._text)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def sizeHint(self):
        return QSize(QFontMetrics(self.font()).horizontalAdvance(self._text) + 44, 28)

    def keyPressEvent(self, event):
        k = event.key()
        if k == Qt.Key.Key_Down:
            self.focusNextChild()
        elif k == Qt.Key.Key_Up:
            self.focusPreviousChild()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.hasFocus() or self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["hover"]))
            p.drawRoundedRect(r, 4, 4)
        p.setPen(QColor(t["accent"] if self._current else t["text"]))
        f = widget_font(self, bold=self._current)
        p.setFont(f)
        p.setLayoutDirection(self.layoutDirection())
        text_box = visual(self, self.rect().adjusted(10, 0, -30, 0))
        p.drawText(text_box, int(start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(f).elidedText(self._text, Qt.TextElideMode.ElideRight, text_box.width()))
        if self._current:
            c = visual(self, self.rect().adjusted(self.width() - 24, 0, -8, 0))
            p.setPen(QColor(t["accent"]))
            cx, cy = c.center().x(), c.center().y()
            p.drawPolyline([QPoint(cx - 4, cy), QPoint(cx - 1, cy + 3), QPoint(cx + 4, cy - 3)])


class ChooserPopup(QFrame):
    """The panel a Slot opens under itself. Closes on a click outside and on Escape (it is a Qt popup)."""

    closed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("KitPopup")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(5, 5, 5, 5)
        self._lay.setSpacing(0)
        self._content = None

    def set_content(self, widget):
        if self._content is not None:
            self._lay.removeWidget(self._content)
            self._content.hide()
            self._content.deleteLater()
        self._content = widget
        self._lay.addWidget(widget)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.closed.emit()

    def paintEvent(self, _event):
        t = tk.ambient(self)
        p = QPainter(self)
        smooth(p)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["menu"]))
        p.drawRoundedRect(QRectF(self.rect()), 6, 6)
        hairline(p, self.rect(), QColor(t["control_border"]), 6)


class Slot(Themed, QToolButton):
    """A pill inside a sentence. Click opens its chooser: a list given with ``set_items`` or any widget given
    with ``set_chooser`` (which calls ``pick`` or ``close_popup`` when done). ``chosen(key)`` follows a pick."""

    chosen = pyqtSignal(str)
    opened = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = text
        self._key = ""
        self._items = []
        self._popup = None
        self._popup_dirty = True
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self._kbd = False
        self.clicked.connect(self.open_popup)

    # -- value ----------------------------------------------------------------------------------------------
    def value_key(self):
        return self._key

    def set_value(self, text, key=""):
        self._text, self._key = text, key
        self._popup_dirty = True
        self.setText(text)
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def set_items(self, items, current=None):
        """[(key, text)]: the chooser is a list of these. ``current`` sets the shown value."""
        self._items = list(items)
        self._popup_dirty = True
        if current is not None:
            self.set_current(current)

    def set_current(self, key):
        for k, text in self._items:
            if k == key:
                self.set_value(text, key)
                return

    def set_chooser(self, widget):
        self._items = []
        self._popup_for().set_content(widget)
        self._popup_dirty = False

    def pick(self, key, text=None):
        """Set the value (the text of the item when none is given), close the chooser, emit ``chosen``."""
        if text is None:
            text = next((x for k, x in self._items if k == key), self._text)
        self.set_value(text, key)
        self.close_popup()
        self.chosen.emit(key)

    # -- the popup ------------------------------------------------------------------------------------------
    def _popup_for(self):
        if self._popup is None:
            self._popup = ChooserPopup(self)
            self._popup.closed.connect(self._popup_closed)
        return self._popup

    def _fill_list(self):
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for key, text in self._items:
            opt = _Option(key, text, key == self._key, holder)
            opt.picked.connect(self.pick)
            lay.addWidget(opt)
        self._popup_for().set_content(holder)
        self._popup_dirty = False

    def open_popup(self):
        if self._items and self._popup_dirty:
            self._fill_list()
        pop = self._popup
        if pop is None or pop._content is None or not self.isEnabled():
            return
        pop.setLayoutDirection(self.layoutDirection())
        pop.adjustSize()
        w = max(pop.sizeHint().width(), self.width())
        h = pop.sizeHint().height()
        screen = QGuiApplication.screenAt(self.mapToGlobal(QPoint(0, 0))) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = self.mapToGlobal(QPoint(self.width() - w, 0)).x() if self.isRightToLeft() else self.mapToGlobal(QPoint(0, 0)).x()
        y = self.mapToGlobal(QPoint(0, self.height() + 2)).y()
        if y + h > area.bottom():
            y = self.mapToGlobal(QPoint(0, -h - 2)).y()
        x = max(area.left(), min(x, area.right() - w))
        pop.setGeometry(x, y, w, h)
        pop.show()
        first = next((o for o in pop.findChildren(_Option) if o.key == self._key), None) or pop.findChild(_Option)
        if first is not None:
            first.setFocus(Qt.FocusReason.PopupFocusReason)
        self.opened.emit()
        self.update()

    def close_popup(self):
        if self._popup is not None and self._popup.isVisible():
            self._popup.hide()

    def is_open(self):
        return self._popup is not None and self._popup.isVisible()

    def _popup_closed(self):
        self.closed.emit()
        self.update()

    # -- look -----------------------------------------------------------------------------------------------
    def sizeHint(self):
        fm = QFontMetrics(widget_font(self, bold=True))
        return QSize(min(280, max(56, fm.horizontalAdvance(self._text) + 40)), SLOT_H)

    def minimumSizeHint(self):
        return QSize(56, SLOT_H)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open_popup()
        else:
            super().keyPressEvent(event)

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
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        soft = QColor(t["accent_soft"])
        if on and (self.underMouse() or self.isDown() or self.is_open()):
            soft = tk.mix(soft, t["accent"], 0.14)
        edge = tk.mix(soft, t["accent"], 0.55 if self.is_open() else 0.35) if on else QColor(t["border"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(soft if on else QColor(t["window"]))
        p.drawRoundedRect(rect, 6, 6)
        hairline(p, rect, edge, 6)
        colour = QColor(t["accent"] if on else t["text_disabled"])
        f = widget_font(self, bold=True)
        p.setFont(f)
        p.setPen(colour)
        p.setLayoutDirection(self.layoutDirection())
        box = visual(self, self.rect().adjusted(12, 0, -26, 0))
        p.drawText(box, int(start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(f).elidedText(self._text, Qt.TextElideMode.ElideRight, box.width()))
        end = visual(self, self.rect().adjusted(self.width() - 22, 0, -6, 0))
        chevron(p, end.center().x(), end.center().y(), colour)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)


class Sentence(QWidget):
    """``Sentence(template, slots)``: the template has ``{name}`` places, ``slots`` maps each name to its widget.
    Translate the template as a whole before it comes here."""

    def __init__(self, template, slots, parent=None):
        super().__init__(parent)
        self._slots = dict(slots)
        self._words = []
        self.flow = FlowLayout(self, hspacing=6, vspacing=6)
        self.flow.setContentsMargins(0, 0, 0, 0)
        self.set_template(template)

    def slot(self, name):
        return self._slots[name]

    def set_template(self, template):
        names = [m[1:-1] for m in _PLACEHOLDER.findall(template)]
        missing = [n for n in names if n not in self._slots]
        unused = [n for n in self._slots if n not in names]
        if missing or unused:
            raise ValueError(f"template and slots differ: missing {missing}, unused {unused}")
        for w in self._words:
            self.flow.removeWidget(w)
            w.hide()
            w.deleteLater()
        self._words = []
        for w in self._slots.values():
            self.flow.removeWidget(w)
        for part in _PLACEHOLDER.split(template):
            if _PLACEHOLDER.fullmatch(part):
                w = self._slots[part[1:-1]]
                w.setParent(self)
                self.flow.addWidget(w)
                w.show()
            else:
                for word in part.split():
                    lab = QLabel(word, self)
                    lab.setObjectName("SentenceWord")
                    self._words.append(lab)
                    self.flow.addWidget(lab)
        self.updateGeometry()
