"""Where a user picks a value: a searchable list (fields, layers, the values found in the data, with counts) and a
small histogram of a number field. Both draw themselves from the palette in use."""
from qgis.PyQt.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import (QAbstractItemView, QLineEdit, QListWidget, QListWidgetItem, QStyle,
                                 QStyledItemDelegate, QVBoxLayout, QWidget)

from ..i18n import tr
from ..ui_kit import fmt
from ..ui_kit import tokens as tk
from ..ui_kit.draw import Themed, chevron, smooth, widget_font

ROW_H = 28
KEY, EXTRA, FRAC, ON = (Qt.ItemDataRole.UserRole + i for i in range(4))
MAX_ROWS = 8


class _Search(QLineEdit):
    down = pyqtSignal()
    enter = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Down:
            self.down.emit()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.enter.emit()
        else:
            super().keyPressEvent(event)


class _Rows(QStyledItemDelegate):
    """One row: a tick box (many choices) or a tick (the current one), the text at the reading start, and at the end
    the count of that value with a faint bar behind the row as long as its share."""

    def __init__(self, parent, multi, current):
        super().__init__(parent)
        self.multi = multi
        self.current = current

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_H)

    def paint(self, p, option, index):
        owner = self.parent().parentWidget() if self.parent() is not None else None
        t = tk.ambient(owner or option.widget)
        p.save()
        smooth(p)
        full = option.rect
        hot = bool(option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected))
        on = bool(index.data(ON)) if self.multi else index.data(KEY) == self.current
        frac = float(index.data(FRAC) or 0.0)
        rtl = option.direction == Qt.LayoutDirection.RightToLeft

        def mirror(x, w, h=None):
            """A box ``x`` px from the reading start, ``w`` wide, in screen coordinates."""
            top, height = (full.top(), full.height()) if h is None else (full.top() + (full.height() - h) / 2, h)
            logical = QRect(full.left() + x, round(top), w, round(height))
            return QRectF(QStyle.visualRect(option.direction, full, logical))

        p.setPen(Qt.PenStyle.NoPen)
        if hot:
            p.setBrush(QColor(t["hover"]))
            p.drawRoundedRect(QRectF(full).adjusted(2, 1, -2, -1), 4, 4)
        if frac > 0:
            bar = QColor(t["accent"])
            bar.setAlphaF(0.13)
            p.setBrush(bar)
            p.drawRoundedRect(mirror(2, max(3, round((full.width() - 4) * frac)), full.height() - 8), 3, 3)
        f = widget_font(option.widget, bold=on)
        p.setFont(f)
        fm = QFontMetrics(f)
        left = 10
        if self.multi:
            box = mirror(left - 2, 14, 14)
            p.setBrush(QColor(t["accent"]) if on else QColor(t["base"]))
            p.setPen(QPen(QColor(t["accent"] if on else t["control_border"]), 1.2))
            p.drawRoundedRect(box, 3, 3)
            if on:
                p.setPen(QPen(QColor(t["accent_text"]), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                              Qt.PenJoinStyle.RoundJoin))
                sx = -1 if rtl else 1
                ox = box.right() - 3.0 if rtl else box.left() + 3.0
                p.drawPolyline([QPointF(ox, box.top() + 7.2), QPointF(ox + sx * 2.8, box.top() + 10.0),
                                QPointF(ox + sx * 7.8, box.top() + 4.2)])
            left += 22
        extra = index.data(EXTRA) or ""
        extra_w = fm.horizontalAdvance(extra) + 8 if extra else 0
        text_box = mirror(left, max(10, full.width() - left - 10 - extra_w))
        p.setPen(QColor(t["accent"] if on and not self.multi else t["text"]))
        p.setLayoutDirection(option.direction)
        start = Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft
        end = Qt.AlignmentFlag.AlignLeft if rtl else Qt.AlignmentFlag.AlignRight
        p.drawText(text_box, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute | start),
                   fm.elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight,
                                 int(text_box.width())))
        if extra:
            p.setPen(QColor(t["text_dim"]))
            p.drawText(mirror(full.width() - 10 - extra_w, extra_w), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute | end), extra)
        elif on and not self.multi:
            c = mirror(full.width() - 24, 14)
            p.setPen(QPen(QColor(t["accent"]), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            cx, cy = c.center().x(), full.top() + full.height() / 2
            p.drawPolyline([QPointF(cx - 4, cy), QPointF(cx - 1, cy + 3), QPointF(cx + 4, cy - 3)])
        p.restore()


class ListChooser(QWidget):
    """A search box and a list in a popup. ``set_items([(key, text, extra, share)])`` (extra: a small text at the
    end such as a count; share: 0..1, the faint bar). With ``multi`` the rows are tick boxes and ``changed(keys)``
    follows each tick; otherwise ``picked(key)`` follows a click. Return in the search box picks the one row left,
    or gives ``typed(text)`` so a value that is not in the list can still be used."""

    picked = pyqtSignal(str)
    changed = pyqtSignal(list)
    typed = pyqtSignal(str)

    def __init__(self, multi=False, current="", parent=None):
        super().__init__(parent)
        self.multi = multi
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self.search = _Search()
        self.search.setPlaceholderText(tr("Search the values…"))
        self.search.textChanged.connect(self._filter)
        self.search.down.connect(self._to_list)
        self.search.enter.connect(self._enter)
        col.addWidget(self.search)
        self.list = QListWidget()
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setStyleSheet("QListWidget { background: transparent; border: none; } QListWidget::item { border: none; }")
        self.list.setItemDelegate(_Rows(self.list, multi, current))
        self.list.itemClicked.connect(self._clicked)
        self.list.itemActivated.connect(self._clicked)
        col.addWidget(self.list)
        self._width = 220
        self._searchable = True

    # -- items ------------------------------------------------------------------------------------------------
    def set_items(self, items, checked=(), searchable=None):
        self.list.clear()
        fm = QFontMetrics(widget_font(self, bold=True))
        width = 0
        for it in items:
            key, text = it[0], it[1]
            extra = it[2] if len(it) > 2 else ""
            share = it[3] if len(it) > 3 else 0.0
            row = QListWidgetItem(text)
            row.setData(KEY, key)
            row.setData(EXTRA, extra)
            row.setData(FRAC, share)
            row.setData(ON, key in checked)
            row.setToolTip(text if len(text) > 30 else "")
            self.list.addItem(row)
            width = max(width, fm.horizontalAdvance(text) + (fm.horizontalAdvance(extra) + 8 if extra else 0))
        self._width = max(210, min(360, width + 60))
        self._searchable = len(items) > MAX_ROWS if searchable is None else searchable
        self.search.setVisible(self._searchable)
        self._fit()

    def keys(self):
        return [self.list.item(i).data(KEY) for i in range(self.list.count())]

    def checked(self):
        return [self.list.item(i).data(KEY) for i in range(self.list.count()) if self.list.item(i).data(ON)]

    def set_current(self, key):
        self.list.itemDelegate().current = key
        self.list.viewport().update()

    def _visible_rows(self):
        return [self.list.item(i) for i in range(self.list.count()) if not self.list.item(i).isHidden()]

    def _fit(self):
        n = len(self._visible_rows())
        self.list.setFixedHeight(max(1, min(n, MAX_ROWS)) * ROW_H + 4)
        self.setMinimumWidth(self._width)
        self.adjustSize()

    def _filter(self, text):
        needle = text.strip().casefold()
        for i in range(self.list.count()):
            row = self.list.item(i)
            row.setHidden(bool(needle) and needle not in row.text().casefold())
        self._fit()

    # -- picking ----------------------------------------------------------------------------------------------
    def _to_list(self):
        rows = self._visible_rows()
        if rows:
            self.list.setCurrentItem(rows[0])
            self.list.setFocus(Qt.FocusReason.TabFocusReason)

    def _enter(self):
        text = self.search.text().strip()
        rows = self._visible_rows()
        if len(rows) == 1:
            self._clicked(rows[0])
        elif text:
            if self.multi:
                self.typed.emit(text)
                self.search.clear()
            else:
                exact = [r for r in rows if r.text().casefold() == text.casefold()]
                self._clicked(exact[0]) if exact else self.typed.emit(text)

    def _clicked(self, row):
        if self.multi:
            row.setData(ON, not row.data(ON))
            self.list.viewport().update()
            self.changed.emit(self.checked())
        else:
            self.picked.emit(row.data(KEY))

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(max(s.width(), self._width), s.height())

    def showEvent(self, event):
        super().showEvent(event)
        if self._searchable:
            self.search.setFocus(Qt.FocusReason.PopupFocusReason)


class Histogram(Themed, QWidget):
    """The shape of a number field: 24 bars, the part that a condition keeps drawn in the accent, the lowest and the
    highest value under the ends. The scale always runs left to right (numbers do)."""

    H = 44

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bins = []
        self._lo = self._hi = None
        self._keep = None
        self._partial = False
        self.setFixedHeight(self.H)

    def set_summary(self, summary):
        self._bins = list(summary.get("bins") or [])
        self._lo, self._hi = summary.get("min"), summary.get("max")
        self._partial = bool(summary.get("partial"))
        self.setVisible(bool(self._bins) and self._lo is not None and sum(self._bins) > 0)
        self.update()

    def set_keep(self, lo, hi):
        """The range the condition keeps (None for an open end); a single value draws nothing."""
        self._keep = (lo, hi) if lo is not None or hi is not None else None
        self.update()

    def has_data(self):
        return bool(self._bins) and self._lo is not None

    def _bar_x(self, i):
        w = self.width()
        n = len(self._bins)
        return round(i * w / n), round((i + 1) * w / n)

    def paintEvent(self, _event):
        if not self.has_data():
            return
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        n, top = len(self._bins), max(self._bins) or 1
        base = self.H - 14
        lo, hi = self._lo, self._hi
        span = (hi - lo) or 1.0
        for i, c in enumerate(self._bins):
            x0, x1 = self._bar_x(i)
            mid = lo + (i + 0.5) * span / n
            kept = self._keep is not None and (self._keep[0] is None or mid >= self._keep[0]) \
                and (self._keep[1] is None or mid <= self._keep[1])
            h = 0 if c == 0 else max(2.0, (base - 3) * c / top)
            colour = QColor(t["accent"]) if kept else tk.mix(t["border"], t["text_dim"], 0.35)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour)
            p.drawRoundedRect(QRectF(x0 + 0.5, base - h, max(1.0, x1 - x0 - 1.5), h), 1.5, 1.5)
        p.setPen(QPen(QColor(t["border"]), 1))
        p.drawLine(0, base + 1, self.width(), base + 1)
        f = widget_font(self, pt=max(6.5, widget_font(self).pointSizeF() - 1.5))
        p.setFont(f)
        p.setPen(QColor(t["text_dim"]))
        left, right = fmt.number(lo), fmt.number(hi)
        mark = "+" if self._partial else ""
        p.drawText(QRect(0, base + 2, self.width() // 2, 12), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter), left)
        p.drawText(QRect(self.width() // 2, base + 2, self.width() // 2, 12),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter), right + mark)


def _arrow(colour, left):
    from qgis.PyQt.QtGui import QIcon, QPixmap

    pm = QPixmap(16, 16)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    smooth(p)
    p.translate(8, 8)
    p.rotate(90 if left else -90)
    chevron(p, 0, 0, QColor(colour), 3.6, 1.6)
    p.end()
    return QIcon(pm)


def calendar_locale(code):
    """The locale of the interface for a calendar, with Latin digits (Arabic uses the Emirates, whose digits are Latin)."""
    from qgis.PyQt.QtCore import QLocale

    loc = QLocale("ar_AE" if code.startswith("ar") else code)
    return loc if loc.toString(5) == "5" else QLocale("en_US")


def style_calendar(cal, t):
    """A calendar in the colours of the window (it lives in a popup that has no stylesheet of its own)."""
    from qgis.PyQt.QtGui import QTextCharFormat
    from qgis.PyQt.QtWidgets import QCalendarWidget, QToolButton

    cal.setStyleSheet(
        f"QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {t['menu']}; }}"
        f"QCalendarWidget QToolButton {{ color: {t['text']}; background: transparent; border: none; border-radius: 4px;"
        f" padding: 3px 8px; font-weight: 600; }}"
        f"QCalendarWidget QToolButton:hover {{ background: {t['hover']}; }}"
        f"QCalendarWidget QToolButton::menu-indicator {{ image: none; }}"
        f"QCalendarWidget QMenu {{ background: {t['menu']}; color: {t['text']}; }}"
        f"QCalendarWidget QSpinBox {{ background: {t['base']}; color: {t['text']}; border: 1px solid {t['control_border']}; }}"
        f"QCalendarWidget QAbstractItemView:enabled {{ background: {t['menu']}; color: {t['text']};"
        f" selection-background-color: {t['accent']}; selection-color: {t['accent_text']}; outline: 0; }}"
        f"QCalendarWidget QAbstractItemView:disabled {{ color: {t['text_dim']}; }}")
    cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
    cal.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
    plain, dim = QTextCharFormat(), QTextCharFormat()
    plain.setForeground(QColor(t["text"]))
    dim.setForeground(QColor(t["text_dim"]))
    cal.setHeaderTextFormat(dim)
    for d in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
        cal.setWeekdayTextFormat(d, plain)
    for d in (Qt.DayOfWeek.Monday, Qt.DayOfWeek.Tuesday, Qt.DayOfWeek.Wednesday, Qt.DayOfWeek.Thursday, Qt.DayOfWeek.Friday):
        cal.setWeekdayTextFormat(d, plain)
    for name, left in (("qt_calendar_prevmonth", True), ("qt_calendar_nextmonth", False)):
        b = cal.findChild(QToolButton, name)
        if b is not None:
            rtl = cal.isRightToLeft()
            b.setIcon(_arrow(t["text"], left != rtl))
            b.setText("")
