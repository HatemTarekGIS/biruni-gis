"""Painted text for the card. A label and its value share one row that wraps by itself, even inside a word (a path or an
address never widens the dock), starts at the reading start whatever the words are, and keeps numbers, dates and
coordinates left to right. Everything is drawn as plain text from the value: nothing here is rich text."""
import unicodedata

from qgis.PyQt.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen, QTextLayout, QTextOption
from qgis.PyQt.QtWidgets import QApplication, QMenu, QSizePolicy, QWidget

from ..i18n import tr
from ..ui_kit.draw import Themed, focus_ring, smooth, visual, widget_font
from . import values

PAD = 6                 # above and below a row
GAP = 12                # between the label and the value
STACK_BELOW = 190       # narrower than this the label sits above the value
LABEL_FRACTION = 0.38


def first_strong_rtl(text):
    """True when the first letter that has a direction is right to left (Arabic, Persian, Hebrew)."""
    for ch in text:
        d = unicodedata.bidirectional(ch)
        if d in ("R", "AL"):
            return True
        if d == "L":
            return False
    return None


def lay_out(text, font, width, rtl, ui_rtl):
    """(QTextLayout, height, widest line) for ``text`` wrapped to ``width``. ``rtl`` is the paragraph direction (how
    the words and the punctuation run), ``ui_rtl`` the interface's. A single line sits at the reading start of the
    interface, so a value stays beside its label; a text of several lines in the other direction than the interface
    follows its own, so a paragraph does not end up ragged on the wrong side."""
    text = text.replace("\n", "\u2028")
    lay = QTextLayout(text, font)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    opt.setTextDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
    lay.setTextOption(opt)
    lines = []
    lay.beginLayout()
    while True:
        line = lay.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max(8, width))
        lines.append(line)
    lay.endLayout()
    right = ui_rtl if len(lines) <= 1 else rtl
    y, widest = 0.0, 0.0
    for line in lines:
        w = line.naturalTextWidth()
        line.setPosition(QPointF(max(0.0, width - w) if right else 0.0, y))
        y += line.height()
        widest = max(widest, w)
    return lay, int(y + 0.999), widest


def text_direction(text, ui_rtl, numeric=False):
    """The paragraph direction of a value: by its own first letter, or the interface's for numbers and neutral text."""
    if numeric:
        return False
    strong = first_strong_rtl(text)
    return ui_rtl if strong is None else strong


def _hfw_policy():
    sp = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    sp.setHeightForWidth(True)
    return sp


class WrapText(Themed, QWidget):
    """A block of plain text that wraps and sits at the reading start. ``role`` is a token name for its colour."""

    def __init__(self, text="", role="text", bold=False, delta=0.0, parent=None):
        super().__init__(parent)
        self._text = text
        self._role = role
        self._bold = bold
        self._delta = delta
        self.setSizePolicy(_hfw_policy())

    def setText(self, text):
        self._text = text or ""
        self.updateGeometry()
        self.update()

    def text(self):
        return self._text

    def _font(self):
        return widget_font(self, bold=self._bold, delta=self._delta)

    def _layout(self, width):
        rtl = self.isRightToLeft()
        return lay_out(self._text, self._font(), width, text_direction(self._text, rtl), rtl)

    def heightForWidth(self, width):
        return self._layout(width)[1] if self._text else 0

    def sizeHint(self):
        w = QFontMetrics(self._font()).horizontalAdvance(self._text.split("\n")[0]) + 2
        w = min(w, 280)
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self):
        return QSize(40, QFontMetrics(self._font()).height() if self._text else 0)

    def paintEvent(self, _event):
        if not self._text:
            return
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        p.setPen(QColor(t[self._role]))
        lay, _h, _w = self._layout(self.width())
        lay.draw(p, QPointF(0, 0))


class FieldRow(Themed, QWidget):
    """One attribute: its human name at the reading start, its value after it, a fine rule below. A link or a file
    shows in the accent colour and opens on a click (and on Enter); a long value is folded behind "Show all"."""

    activated = pyqtSignal(str, str)         # kind ("link" or "path"), target

    def __init__(self, label, text, kind="text", target="", bold=False, rule=True, parent=None):
        super().__init__(parent)
        self.label = label
        self.kind = kind
        self.target = target
        self._full = text
        self._bold = bold
        self._rule = rule
        self._open = False
        self._shown, self._foldable = values.fold(text)
        self._fold_rect = QRect()
        self._link_rect = QRect()
        self._kbd = False
        self.setSizePolicy(_hfw_policy())
        self.setAccessibleName(label)
        self.setAccessibleDescription(text if len(text) < 600 else text[:600])
        if kind in ("link", "path"):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setToolTip(target if kind == "link" else f"{tr('Open the link')}: {target}")

    # ---- text ----------------------------------------------------------------------------------------------
    def value_text(self):
        return self._full

    def search_text(self):
        return f"{self.label} {self._full}".lower()

    def _shown_text(self):
        return self._full if self._open or not self._foldable else self._shown

    def _fonts(self):
        value = widget_font(self, bold=self._bold)
        value.setUnderline(self.kind in ("link", "path"))
        return widget_font(self), value

    def _plan(self, width):
        """Layouts for a width: (label layout, value layout, boxes (label, value, fold) as plain LTR rects, height)."""
        rtl = self.isRightToLeft()
        lf, vf = self._fonts()
        numeric = self.kind == "number"
        text = self._shown_text()
        vrtl = text_direction(text, rtl, numeric)
        lrtl = text_direction(self.label, rtl)
        stacked = width < STACK_BELOW
        if stacked:
            lw = vw = width
        else:
            lw = int(min(max(width * LABEL_FRACTION, 72), 130))
            vw = width - lw - GAP
        lay_l, lh, _w1 = lay_out(self.label, lf, lw, lrtl, rtl)
        lay_v, vh, _w2 = lay_out(text, vf, vw, vrtl, rtl)
        fold_h = QFontMetrics(lf).height() + 4 if self._foldable else 0
        if stacked:
            label_box = QRect(0, PAD, lw, lh)
            value_box = QRect(0, PAD + lh + 2, vw, vh)
            body = lh + 2 + vh
        else:
            label_box = QRect(0, PAD, lw, lh)
            value_box = QRect(lw + GAP, PAD, vw, vh)
            body = max(lh, vh)
        fold_box = QRect(value_box.left(), value_box.top() + vh + 2, vw, fold_h) if fold_h else QRect()
        height = PAD + body + (fold_h + 2 if fold_h else 0) + PAD + (1 if self._rule else 0)
        return lay_l, lay_v, label_box, value_box, fold_box, height

    def heightForWidth(self, width):
        return self._plan(max(60, width))[5]

    def sizeHint(self):
        return QSize(220, self.heightForWidth(220))

    def minimumSizeHint(self):
        return QSize(60, 2 * PAD + QFontMetrics(self.font()).height())

    # ---- painting ------------------------------------------------------------------------------------------
    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        lay_l, lay_v, lb, vb, fb, height = self._plan(self.width())
        lb, vb = visual(self, lb), visual(self, vb)
        p.setPen(QColor(t["text_dim"]))
        lay_l.draw(p, QPointF(lb.left(), lb.top()))
        link = self.kind in ("link", "path")
        p.setPen(QColor(t["accent"] if link else t["text"]))
        lay_v.draw(p, QPointF(vb.left(), vb.top()))
        self._link_rect = vb if link else QRect()
        self._fold_rect = QRect()
        if self._foldable:
            fb = visual(self, fb)
            self._fold_rect = fb
            p.setFont(self._fonts()[0])
            p.setPen(QColor(t["accent"]))
            align = (Qt.AlignmentFlag.AlignRight if self.isRightToLeft() else Qt.AlignmentFlag.AlignLeft)
            p.drawText(QRectF(fb), int(align | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute),
                       tr("Show less") if self._open else tr("Show all"))
        if self._rule:
            c = QColor(t["border"])
            p.setPen(QPen(c, 1))
            p.drawLine(0, height - 1, self.width(), height - 1)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 4)

    # ---- the mouse and the keyboard ------------------------------------------------------------------------
    def mouseReleaseEvent(self, event):
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton:
            if self._foldable and self._fold_rect.contains(pos):
                self._toggle()
                return
            if self.kind in ("link", "path") and self._link_rect.contains(pos):
                self.activated.emit(self.kind, self.target)
                return
        super().mouseReleaseEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.kind in ("link", "path"):
            self.activated.emit(self.kind, self.target)
            return
        super().keyPressEvent(event)

    def _toggle(self):
        self._open = not self._open
        self.updateGeometry()
        self.update()

    def toggle_fold(self):
        if self._foldable:
            self._toggle()

    def is_folded(self):
        return self._foldable and not self._open

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        act = menu.addAction(tr("Copy"))
        act.triggered.connect(self._copy)
        menu.popup(event.globalPos())

    def _copy(self, _checked=False):
        QApplication.clipboard().setText(self._full.replace("⁦", "").replace("⁩", ""))
