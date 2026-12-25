"""The page of one door, and the small parts every page of the panel is made of (lane A).

Text rule: whatever comes from outside (a phone, a member, a file, a project) goes through ``outside`` and is shown
only as plain text; ``tip`` makes a tooltip that cannot be read as markup."""
import html

from qgis.PyQt.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (QAbstractButton, QApplication, QBoxLayout, QHBoxLayout, QLabel, QPushButton,
                                 QSizePolicy, QVBoxLayout, QWidget)

from ... import icons
from ...commands import CATALOG
from ...i18n import tr
from ...ui_kit import tokens as tk
from ...ui_kit.draw import Themed, focus_ring, hairline, smooth, visual, widget_font
from ...ui_kit.flow import FlowLayout
from .. import registry, words

# marks that reorder text around them: never accepted from outside
_BIDI = dict.fromkeys(map(ord, "\u061c\u200b\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff"))
_LONG = 18                 # a run without a space longer than this may be broken anywhere
ICONS = {"field": "device-mobile", "team": "users", "client": "world-share"}
_ICON_PATH = {"vehicles": "biruni/vehicles"}          # pictures the catalogue keeps in a folder


# ---- text -------------------------------------------------------------------------------------------------------------
def clean(text, limit=160):
    """One line of an outside string, without control or direction marks."""
    out = "".join(c for c in " ".join(str(text or "").split()).translate(_BIDI) if c.isprintable())
    return out if len(out) <= limit else out[: limit - 1] + "\u2026"


def outside(text, limit=160):
    """An outside string that can sit inside a sentence of any direction."""
    value = clean(text, limit)
    return f"\u2068{value}\u2069" if value else ""


def soft(text):
    """Break points inside long runs, so a long file name wraps instead of widening the panel."""
    parts = str(text).split(" ")
    for i, part in enumerate(parts):
        if len(part) > _LONG:
            parts[i] = "\u200b".join(part[j:j + 10] for j in range(0, len(part), 10))
    return " ".join(parts)


def tip(text):
    """A tooltip shows markup as markup: escaped, and always read as markup, it shows the very characters."""
    return f"<qt>{html.escape(str(text))}</qt>" if text else ""


def is_rtl():
    return QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft


def directed(text):
    """An Arabic sentence that begins with a Latin name must still run from the right."""
    return "\u200f" + text if is_rtl() and text else text


class Label(QLabel):
    """A wrapping plain-text label at the reading start; it never widens the panel."""

    def __init__(self, text="", name="", parent=None):
        super().__init__(parent)
        if name:
            self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setMinimumWidth(1)
        side = Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft
        self.setAlignment(side | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.set_text(text)

    def set_text(self, text):
        text = str(text or "")
        self.setAccessibleName(text)
        self.setText(directed(soft(text)))


# ---- buttons ----------------------------------------------------------------------------------------------------------
class KeyButton(QPushButton):
    """A button that says which one it is: ``picked(key, action)``."""

    picked = pyqtSignal(str, str)

    def __init__(self, text, key="", action="", name="Secondary", parent=None):
        super().__init__(text.replace("&", "&&"), parent)
        self.key, self.action_id = key, action
        self.setObjectName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(True)
        self.setAccessibleName(text)
        self.clicked.connect(self._pressed)

    def _pressed(self, _checked=False):
        self.picked.emit(self.key, self.action_id)


def link(text, key="", action=""):
    b = KeyButton(text, key, action, "Link")
    b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return b


class LineRow(Themed, QAbstractButton):
    """One full-width row: an icon, the words (they wrap, they are never cut), an arrow. ``picked(key)``.
    A row with a ``note`` shows it under the title; ``enabled(False)`` rows keep the note readable."""

    picked = pyqtSignal(str)
    looked = pyqtSignal(str)          # the hint of the row under the pointer or the keyboard

    ICON, ARROW, PAD = 20, 8, 10

    def __init__(self, key, title, icon="", hint="", note="", parent=None, flat=False):
        super().__init__(parent)
        self.key, self._title, self._hint, self._note = key, title, hint, note
        self._icon = _ICON_PATH.get(icon, icon)
        self._flat = flat             # a link that wraps: no card, no arrow
        self._kbd = False
        self.setText(title.replace("&", "&&"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAccessibleName(title)
        self.setAccessibleDescription(" ".join(x for x in (hint, note) if x))
        self.clicked.connect(self._clicked)

    def title(self):
        return self._title

    def note(self):
        return self._note

    def _clicked(self, _checked=False):
        self.picked.emit(self.key)

    # -- size -------------------------------------------------------------------------------------------------------
    def _text_width(self, width):
        if self._flat:
            return max(40, width - 8)
        used = 2 * self.PAD + self.ARROW + 8 + (self.ICON + 10 if self._icon else 0)
        return max(40, width - used)

    def _heights(self, width):
        flags = int(Qt.TextFlag.TextWordWrap)
        box = QRect(0, 0, self._text_width(width), 2000)
        h1 = QFontMetrics(self.font()).boundingRect(box, flags, self._title).height()
        h2 = QFontMetrics(self.font()).boundingRect(box, flags, self._note).height() if self._note else 0
        return h1, h2

    def hasHeightForWidth(self):   # noqa: N802
        return True

    def heightForWidth(self, width):   # noqa: N802
        h1, h2 = self._heights(width)
        return h1 + h2 + 8 if self._flat else max(38, h1 + h2 + 18)

    def sizeHint(self):   # noqa: N802
        return QSize(260, self.heightForWidth(self.width() if self.width() > 100 else 260))

    def minimumSizeHint(self):   # noqa: N802
        return QSize(160, self.heightForWidth(self.width() if self.width() > 100 else 260))

    def resizeEvent(self, event):   # noqa: N802
        super().resizeEvent(event)
        self.updateGeometry()

    # -- events -----------------------------------------------------------------------------------------------------
    def enterEvent(self, event):   # noqa: N802
        super().enterEvent(event)
        self.looked.emit(self._hint)
        self.update()

    def leaveEvent(self, event):   # noqa: N802
        super().leaveEvent(event)
        self.update()

    def focusInEvent(self, event):   # noqa: N802
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
                                       Qt.FocusReason.ShortcutFocusReason)
        self.looked.emit(self._hint)

    def focusOutEvent(self, event):   # noqa: N802
        super().focusOutEvent(event)
        self._kbd = False
        self.update()

    def keyPressEvent(self, event):   # noqa: N802
        k = event.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        elif k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            self._kbd = True
            self.focusNextPrevChild(k == Qt.Key.Key_Down)
        else:
            super().keyPressEvent(event)

    # -- painting ---------------------------------------------------------------------------------------------------
    def paintEvent(self, _event):   # noqa: N802
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        if self._flat:
            self._paint_link(p, t)
            return
        on = self.isEnabled()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        fill = t["pressed"] if self.isDown() else t["card_hover"] if (self.underMouse() and on) else t["card"]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill if on else t["window"]))
        p.drawRoundedRect(r, 6, 6)
        hairline(p, r, tk.mix(t["border"], t["accent"], 0.55) if (self.underMouse() and on) else QColor(t["border"]), 6)
        x = self.PAD
        if self._icon:
            ratio = self.devicePixelRatioF()
            pm = icons.icon(self._icon, t["icon"] if on else t["text_disabled"]).pixmap(
                QSize(self.ICON, self.ICON), ratio)
            cell = visual(self, QRect(x, (self.height() - self.ICON) // 2, self.ICON, self.ICON))
            p.drawPixmap(cell.topLeft(), pm)
            x += self.ICON + 10
        width = self._text_width(self.width())
        h1, h2 = self._heights(self.width())
        top = (self.height() - h1 - h2) // 2
        p.setLayoutDirection(self.layoutDirection())
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter
                    | (Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft)
                    | Qt.AlignmentFlag.AlignAbsolute)
        p.setFont(self.font())
        p.setPen(QColor(t["text"] if on else t["text_disabled"]))
        p.drawText(visual(self, QRect(x, top, width, h1)), flags, directed(self._title))
        if self._note:
            p.setPen(QColor(t["text_dim"]))
            p.drawText(visual(self, QRect(x, top + h1, width, h2)), flags, directed(self._note))
        if on:
            self._arrow(p, t)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 7)

    def _paint_link(self, p, t):
        font = self.font()
        font.setUnderline(self.underMouse())
        p.setFont(font)
        p.setPen(QColor(t["accent"]))
        p.setLayoutDirection(self.layoutDirection())
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
                    | (Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft))
        p.drawText(self.rect().adjusted(4, 0, -4, 0), flags, directed(self._title))
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 5)

    def set_title(self, title):
        self._title = title
        self.setText(title.replace("&", "&&"))
        self.setAccessibleName(title)
        self.updateGeometry()
        self.update()

    def _arrow(self, p, t):
        right = self.width() - self.PAD
        cy = self.height() / 2
        d = 1 if not is_rtl() else -1
        cx = (right - self.ARROW / 2) if d == 1 else (self.PAD + self.ARROW / 2)
        path = QPainterPath(QPointF(cx - 2 * d, cy - 4))
        path.lineTo(cx + 2 * d, cy)
        path.lineTo(cx - 2 * d, cy + 4)
        p.setPen(QPen(QColor(t["text_dim"]), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)


# ---- pages ------------------------------------------------------------------------------------------------------------
class Page(QWidget):
    """One page of the panel. ``go(page, argument)`` asks for another; ``footer`` is its fixed bottom part."""

    go = pyqtSignal(str, str)
    back = True                  # shows the Back link

    def __init__(self, dock, parent=None):
        super().__init__(parent)
        self.dock = dock
        self.plugin = dock.plugin
        self.footer = None
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(8)

    def header(self):
        """-> (title, subtitle) of the panel's header."""
        return tr("Share"), ""

    def add(self, widget):
        self.col.addWidget(widget)
        return widget

    def heading(self, text):
        return self.add(Label(text, "Heading"))

    def section(self, text):
        label = Label(text, "Section")
        label.setContentsMargins(0, 6, 0, 0)
        return self.add(label)

    def row(self, key, title, icon="", hint="", note="", slot=None):
        row = LineRow(key, title, icon, hint, note)
        if slot is not None:
            row.picked.connect(slot)
        self.add(row)
        return row

    def items_changed(self):
        """The list of what is shared now has changed."""


def clear(layout):
    """Empty a layout; what was in it is gone after this turn of the event loop."""
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear(item.layout())


def focus_chain(widget):
    """The widgets that take the keyboard, in the order they are read."""
    out = []

    def walk_layout(layout):
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.widget() is not None:
                walk(item.widget())
            elif item.layout() is not None:
                walk_layout(item.layout())

    def walk(w):
        # hidden on purpose; a widget that was only never shown yet is still part of the page
        if w.isHidden() and w.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
            return
        if w.focusPolicy() & Qt.FocusPolicy.TabFocus:
            out.append(w)
        elif w.layout() is not None:
            walk_layout(w.layout())

    walk(widget)
    return out


class DoorPage(Page):
    """The purposes behind one door, what of it is running, and the old tools under "Advanced"."""

    command = pyqtSignal(str)

    def __init__(self, dock, door, items, advanced_open=False, parent=None):
        super().__init__(dock, parent)
        self.door = door
        self.items = items             # an ItemList of this door's running things
        self.heading(tr("What do you want to do?"))
        self.rows = []
        for p in registry.purposes(door):
            if not p.advanced:
                self.rows.append(self.row(p.id, p.title, p.picture, p.hint, slot=self._purpose))
        self.hint = self.add(Label(registry.purposes(door)[0].hint, "Hint"))
        self.hint.setMinimumHeight(2 * QFontMetrics(self.hint.font()).height() + 2)
        for r in self.rows:
            r.looked.connect(self.hint.set_text)
        self.running = self.section(tr("Running now"))
        self.add(items)
        self.toggle = link(tr("Advanced"), door, "advanced")
        self.toggle.setCheckable(True)
        self.toggle.picked.connect(self._toggle)
        line = QHBoxLayout()
        line.addWidget(self.toggle)
        line.addStretch(1)
        self.col.addLayout(line)
        self.advanced = QWidget()
        col = QVBoxLayout(self.advanced)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        self.advanced_rows = []
        for p in registry.purposes(door):
            if p.advanced:
                r = LineRow(p.id, p.title, p.picture, p.hint, p.hint)
                r.picked.connect(self._purpose)
                col.addWidget(r)
                self.advanced_rows.append(r)
        for cid in registry.advanced_commands(door):
            cmd = CATALOG.get(cid)
            if cmd is None:
                continue
            r = LineRow(cid, tr(cmd.label).replace("\n", " "), cmd.icon)
            r.picked.connect(self._command)
            col.addWidget(r)
            self.advanced_rows.append(r)
        self.add(self.advanced)
        self._open(advanced_open)
        self.items_changed()

    def header(self):
        return words.door(self.door)[0], ""

    def _purpose(self, pid):
        self.go.emit("plan", pid)

    def _command(self, cid):
        self.command.emit(cid)

    def _toggle(self, _key, _action):
        self._open(self.toggle.isChecked())
        self.dock.order_focus()

    def _open(self, on):
        self.toggle.setChecked(on)
        self.toggle.setText(("\u2212  " if on else "+  ") + tr("Advanced"))
        self.advanced.setVisible(on)
        self.dock.advanced[self.door] = on

    def items_changed(self):
        self.items.refresh_rows()
        self.running.setVisible(self.items.count() > 0)
        self.items.setVisible(self.items.count() > 0)
