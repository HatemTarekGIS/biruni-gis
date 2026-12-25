"""``QuestionList``: the questions of a comparison as cards, grouped by "like this". The merge window hosts it, and
so can the Team Room tab and the record.

Only the visible page of an open group is built (``PAGE_ROWS`` cards), and the groups after ``PAGE_GROUPS`` wait
behind a button, so a plan with 10,000 questions costs the same as one with ten.

``decided(qids, choice, all_like, min_move)``: ``all_like`` is the group's "like" key when the whole group is meant
(``qids`` then holds the visible cards' ids for hosts that have no plan), "" for single questions. ``min_move`` (main
layer units, or None): only the shapes that moved more get the choice. ``picked(row)``: a card was selected."""
from qgis.PyQt.QtCore import QEvent, QRegularExpression, Qt, pyqtSignal
from qgis.PyQt.QtGui import QRegularExpressionValidator
from qgis.PyQt.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                                 QSizePolicy, QVBoxLayout, QWidget)

from ... import widgets
from ...i18n import tr
from ...ui_kit import tokens as tk
from ...ui_kit.flow import FlowLayout
from ...ui_kit.sentence import Sentence
from .. import model
from ..plan import MIXED, Group, Row
from . import style, words

PAGE_ROWS = 5
PAGE_GROUPS = 12
OPEN_ALL = 8          # with this many questions or fewer every group starts open


def plain(text="", name="", wrap=True):
    """A label that never reads outside text as rich text."""
    lab = QLabel()
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setText(words.directed(text))
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    if wrap:
        lab.setMinimumWidth(40)
    return lab


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


class ChoiceButton(QPushButton):
    pressed_choice = pyqtSignal(str)

    def __init__(self, choice, text, parent=None):
        super().__init__(text, parent)
        self.choice = choice
        self.setObjectName("Choice")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._emit)

    def _emit(self, _checked=False):
        self.pressed_choice.emit(self.choice)


class QuestionCard(QFrame):
    """One question: its sentence, the values of each side, and at most three decisions."""

    chosen = pyqtSignal(object, str)          # this card, choice
    picked = pyqtSignal(object)               # this card
    all_like = pyqtSignal(bool)

    def __init__(self, row, names=None, schema=None, like_count=0, like_checked=False, read_only=False, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.row = row
        self.buttons = []
        self.check = None
        title, detail, choices = words.question(row, names, schema)
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(6)
        self.title = plain(title, "QuestionTitle")
        col.addWidget(self.title)

        pairs = words.sides(row, schema)
        lines = [x for x in detail.split("\n") if x]
        for key, text in pairs:            # shown in the grid instead
            line = tr("{field}: {value}").format(field=key, value=text)
            if line in lines:
                lines.remove(line)
        self.values = []
        if pairs:
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(2)
            for i, (key, text) in enumerate(pairs):
                k = plain(key, "QuestionKey", wrap=False)
                v = plain(text, "QuestionValue")
                grid.addWidget(k, i, 0, Qt.AlignmentFlag.AlignTop)
                grid.addWidget(v, i, 1)
                self.values.append(v)
            grid.setColumnStretch(1, 1)
            col.addLayout(grid)
        for line in lines:
            col.addWidget(plain(line, "QuestionNote"))
        who = words.who_line(row)
        if who:
            col.addWidget(plain(who, "QuestionNote"))

        if choices and not read_only:
            holder = QWidget()
            holder.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            flow = FlowLayout(holder, hspacing=6, vspacing=6)
            flow.setContentsMargins(0, 2, 0, 0)
            for choice, text in choices:
                b = ChoiceButton(choice, text, holder)
                b.pressed_choice.connect(self._choose)
                flow.addWidget(b)
                self.buttons.append(b)
            col.addWidget(holder)
            if like_count > 1:
                self.check = QCheckBox(tr("Apply to all like this ({n})").format(n=words.count(like_count)))
                self.check.setChecked(like_checked)
                self.check.toggled.connect(self.all_like.emit)
                col.addWidget(self.check)
        self.set_choice(row.choice)
        widgets.rtl_labels(self)

    def set_choice(self, choice):
        """"" (open) shows no button down; "Decide later" is what an open question already is."""
        self.row.choice = choice
        for b in self.buttons:
            b.setChecked(b.choice == choice)

    def set_selected(self, on):
        if bool(self.property("selected")) == on:
            return
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def _choose(self, choice):
        self.set_choice("" if choice == model.LATER else choice)
        self.picked.emit(self)
        self.chosen.emit(self, choice)

    def mousePressEvent(self, event):
        self.picked.emit(self)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.picked.emit(self)
        else:
            super().keyPressEvent(event)


class Pager(QWidget):
    """"1-5 of 3,000" with Previous and Next; hidden while everything fits on one page."""

    moved = pyqtSignal(int)          # the new offset

    def __init__(self, size, parent=None):
        super().__init__(parent)
        self.size, self.offset, self.total = size, 0, 0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.text = plain("", "GroupNote", wrap=False)
        self.back = QPushButton(tr("Previous"))
        self.next = QPushButton(tr("Next"))
        for b in (self.back, self.next):
            b.setObjectName("Link")
            b.setAutoDefault(False)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back.clicked.connect(self._back)
        self.next.clicked.connect(self._next)
        lay.addWidget(self.text)
        lay.addStretch(1)
        lay.addWidget(self.back)
        lay.addWidget(self.next)

    def set(self, offset, total):
        self.offset, self.total = offset, total
        last = min(offset + self.size, total)
        self.text.setText(tr("{range} of {total}").format(
            range=words.fmt.isolate(f"{words.fmt.count(offset + 1)}-{words.fmt.count(last)}"), total=words.count(total)))
        self.back.setEnabled(offset > 0)
        self.next.setEnabled(last < total)
        self.setVisible(total > self.size)

    def _back(self, _checked=False):
        self.moved.emit(max(0, self.offset - self.size))

    def _next(self, _checked=False):
        self.moved.emit(self.offset + self.size)


class HeadButton(QPushButton):
    """A group's heading: its words (cut with an ellipsis if need be), the count at the far end, a chevron."""

    def __init__(self, title, note, parent=None):
        super().__init__(parent)
        self.setObjectName("GroupHead")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 4, 2, 6)
        lay.setSpacing(8)
        self.arrow = QLabel()
        self.arrow.setFixedSize(12, 12)
        self.title = plain(title, "Headline")
        self.note = plain(note, "GroupNote", wrap=False)
        for w in (self.arrow, self.title, self.note):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.arrow, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.title, 1)
        lay.addWidget(self.note, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setAccessibleName(title)
        self.toggled.connect(self._draw_arrow)
        self._draw_arrow(False)

    def _draw_arrow(self, on):
        from qgis.PyQt.QtGui import QColor, QPainter, QPixmap

        from ...ui_kit.draw import smooth

        t = tk.ambient(self)
        ratio = self.devicePixelRatioF()
        pm = QPixmap(int(12 * ratio), int(12 * ratio))
        pm.setDevicePixelRatio(ratio)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        smooth(p)
        from qgis.PyQt.QtCore import QPointF
        from qgis.PyQt.QtGui import QPen

        p.setPen(QPen(QColor(t["text_dim"]), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if on:
            pts = [(2.5, 4.5), (6, 8), (9.5, 4.5)]
        elif self.isRightToLeft():
            pts = [(7.5, 2.5), (4, 6), (7.5, 9.5)]
        else:
            pts = [(4.5, 2.5), (8, 6), (4.5, 9.5)]
        p.drawPolyline([QPointF(*c) for c in pts])
        p.end()
        self.arrow.setPixmap(pm)

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.layout().totalHeightForWidth(width)

    def changeEvent(self, event):
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.LayoutDirectionChange) and hasattr(self, "arrow"):
            self._draw_arrow(self.isChecked())
        super().changeEvent(event)


class GroupBox(QWidget):
    """One "like this": heading, the move sentence for shapes, the page of cards, the pager."""

    decided = pyqtSignal(object, str, str, object)
    picked = pyqtSignal(object)

    def __init__(self, group, fetch, options, parent=None):
        super().__init__(parent)
        self.group = group
        self._fetch = fetch            # (offset, limit) -> [Row]; called, never connected
        self._o = options
        self.like_all = False
        self.cards = []
        self.number = None
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.head = HeadButton(words.group_title(group, options.names), self._note())
        self.head.toggled.connect(self._toggled)
        col.addWidget(self.head)
        self.body = QWidget()
        inner = QVBoxLayout(self.body)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(8)
        self.move_box = None
        if group.moved_max > 0 and group.count > 1 and not group.field and not options.read_only:
            self.move_box = self._move_box()
            inner.addWidget(self.move_box)
        if group.kind == model.NO_BASE:
            inner.addWidget(plain(tr("This copy was made by an older version of Biruni, so it is not known which "
                                     "side changed these."), "GroupNote"))
        self.list = QVBoxLayout()
        self.list.setSpacing(8)
        inner.addLayout(self.list)
        self.pager = Pager(options.page_rows)
        self.pager.moved.connect(self.show_page)
        inner.addWidget(self.pager)
        col.addWidget(self.body)
        self.body.hide()

    def _note(self):
        g = self.group
        text = words.count(g.count)
        if self._o.read_only:
            return text
        if g.choice == MIXED:
            return tr("{n}, partly decided").format(n=text)
        if g.choice:
            return tr("{n}, decided").format(n=text)
        return text

    def _move_box(self):
        g, scale = self.group, self._o.metres_per_unit
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        col.addWidget(plain(tr("Largest move: {a} m. Median move: {b} m.").format(
            a=_metres(g.moved_max * scale), b=_metres(g.moved_median * scale)), "GroupNote"))
        self.number = QLineEdit("0.10")
        self.number.setObjectName("Distance")
        self.number.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,7}([.,]\d{0,4})?"), self))
        self.number.setFixedWidth(72)
        self.number.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(Sentence(tr("Take the shapes that moved more than {distance} m; leave the others."),
                               {"distance": self.number}))
        row = QHBoxLayout()
        go = QPushButton(tr("Take them"))
        go.setObjectName("Choice")
        go.setAutoDefault(False)
        go.clicked.connect(self._take_far)
        row.addWidget(go)
        row.addStretch(1)
        col.addLayout(row)
        return box

    def _take_far(self, _checked=False):
        try:
            metres = float(self.number.text().replace(",", "."))
        except ValueError:
            self.number.setFocus()
            return
        self.decided.emit([], model.THEIRS, self.group.like, metres / self._o.metres_per_unit)

    def open(self, on=True):
        self.head.setChecked(on)

    def is_open(self):
        return self.head.isChecked()

    def _toggled(self, on):
        if on and not self.cards:
            self.show_page(0)
        self.body.setVisible(on)

    def show_page(self, offset):
        clear_layout(self.list)
        self.cards = []
        o = self._o
        for row in self._fetch(offset, o.page_rows):
            card = QuestionCard(row, o.names, o.schema, self.group.count if o.bulk else 0, self.like_all, o.read_only)
            card.chosen.connect(self._chosen)
            card.picked.connect(self._picked)
            card.all_like.connect(self._set_like_all)
            self.list.addWidget(card)
            self.cards.append(card)
        self.pager.set(offset, self.group.count)

    def update_from(self, group):
        """After an answer: the heading and the visible cards' buttons, without building anything again."""
        self.group = group
        self.head.note.setText(self._note())
        if self.cards:
            rows = {r.qid: r for r in self._fetch(self.pager.offset, self._o.page_rows)}
            for card in self.cards:
                if card.row.qid in rows:
                    card.set_choice(rows[card.row.qid].choice)

    def _set_like_all(self, on):
        self.like_all = on
        for card in self.cards:
            if card.check is not None and card.check.isChecked() != on:
                card.check.blockSignals(True)
                card.check.setChecked(on)
                card.check.blockSignals(False)

    def _chosen(self, card, choice):
        if self.like_all and self.group.count > 1:
            for other in self.cards:
                if choice in (b.choice for b in other.buttons):
                    other.set_choice("" if choice == model.LATER else choice)
            self.decided.emit([c.row.qid for c in self.cards], choice, self.group.like, None)
        else:
            self.decided.emit([card.row.qid], choice, "", None)

    def _picked(self, card):
        self.picked.emit(card)


class DeleteBox(QFrame):
    """The features that were sent and are not in the copy: one tick for all of them."""

    decided = pyqtSignal(object, str, str, object)
    picked = pyqtSignal(object)

    def __init__(self, group, fetch, options, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.group = group
        self._fetch = fetch
        self._o = options
        self.cards = []
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(6)
        col.addWidget(plain(tr("Features that were sent and are not in the copy: {n}").format(
            n=words.count(group.count)), "QuestionTitle"))
        if options.partial:
            col.addWidget(plain(tr("The copy looks like only a part of what was sent, so nothing is deleted unless "
                                   "you tick the box."), "QuestionNote"))
        self.tick = QCheckBox(tr("Delete them here"))
        self.tick.setChecked(group.choice == model.THEIRS)
        self.tick.setEnabled(not options.read_only)
        self.tick.toggled.connect(self._ticked)
        col.addWidget(self.tick)
        self.show_button = QPushButton(tr("Show them"))
        self.show_button.setObjectName("Link")
        self.show_button.setAutoDefault(False)
        self.show_button.setCheckable(True)
        self.show_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_button.toggled.connect(self._show)
        row = QHBoxLayout()
        row.addWidget(self.show_button)
        row.addStretch(1)
        col.addLayout(row)
        self.list = QVBoxLayout()
        self.list.setSpacing(4)
        col.addLayout(self.list)
        self.pager = Pager(options.page_rows)
        self.pager.moved.connect(self.show_page)
        col.addWidget(self.pager)
        self.pager.hide()
        widgets.rtl_labels(self)

    def _ticked(self, on):
        self.decided.emit([], model.THEIRS if on else model.OURS, self.group.like, None)

    def _show(self, on):
        if on:
            self.show_page(0)
        else:
            clear_layout(self.list)
            self.cards = []
            self.pager.hide()

    def show_page(self, offset):
        clear_layout(self.list)
        self.cards = []
        o = self._o
        for row in self._fetch(offset, o.page_rows):
            state = row.base or row.ours
            text = words.name(row.label)
            extra = words.contents(state, o.names, o.schema, 2)
            if extra:
                text = tr("{feature}: {text}").format(feature=text, text=" · ".join(extra))
            b = RowButton(row, text)
            b.picked.connect(self.picked)
            self.list.addWidget(b)
            self.cards.append(b)
        self.pager.set(offset, self.group.count)

    def update_from(self, group):
        self.group = group
        self.tick.blockSignals(True)
        self.tick.setChecked(group.choice == model.THEIRS)
        self.tick.blockSignals(False)

    def is_open(self):
        return self.show_button.isChecked()

    def open(self, on=True):
        self.show_button.setChecked(on)


class RowButton(QFrame):
    """One feature in a read-only list; selecting it shows its shapes."""

    picked = pyqtSignal(object)

    def __init__(self, row, text, detail=(), parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.row = row
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 6, 10, 6)
        col.setSpacing(2)
        col.addWidget(plain(text, "QuestionValue"))
        for line in detail:
            col.addWidget(plain(line, "QuestionNote"))
        widgets.rtl_labels(self)

    def set_selected(self, on):
        QuestionCard.set_selected(self, on)

    def mousePressEvent(self, event):
        self.picked.emit(self)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.picked.emit(self)
        else:
            super().keyPressEvent(event)


def _metres(v):
    return words.fmt.isolate(words.format_number(v, 2 if v >= 0.01 or v == 0 else 4))


class Options:
    def __init__(self, names=None, schema=None, metres_per_unit=1.0, partial=False, read_only=False,
                 page_rows=PAGE_ROWS, bulk=True):
        self.names, self.schema = names or {}, schema
        self.bulk = bulk                  # "Apply to all like this" is offered
        self.metres_per_unit = metres_per_unit or 1.0
        self.partial, self.read_only, self.page_rows = partial, read_only, page_rows


def said(qid, title, lines=(), choices=()):
    """A question whose words the host wrote: ``choices`` [(choice, label)]."""
    return Row(qid, qid, title, "said", "", None, list(lines), None, "", "", "said", "", "", tuple(choices))


class QuestionList(QWidget):
    """See the module's text. ``set_rows(rows, names)`` for a host that holds its rows; ``set_groups`` for a plan."""

    decided = pyqtSignal(object, str, str, object)
    picked = pyqtSignal(object)          # plan.Row

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MergeList")
        self.boxes = []
        self._groups = []
        self._fetch = None
        self._options = Options()
        self._shown = 0
        self._selected = None
        self._more = None
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(12)
        self._restyle()

    def _restyle(self):
        qss = style.part_qss(tk.ambient(self), "MergeList")
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "boxes"):
            self._restyle()
        super().changeEvent(event)

    # -- filling ----------------------------------------------------------------------------------------------
    def set_rows(self, rows, names=None, schema=None, read_only=False):
        """``rows``: [plan.Row], grouped here by kind, column and whether the column is empty on a side."""
        by = {}
        for r in rows:
            like = f"{r.kind}|{r.field}|{r.note if r.note in ('overwritten', 'room') else ''}"
            by.setdefault(like, []).append(r)
        groups = []
        for like, got in by.items():
            chosen = {r.choice for r in got}
            groups.append(Group(like, got[0].kind, got[0].field, len(got),
                                chosen.pop() if len(chosen) == 1 else MIXED))
        self._rows = by
        self.set_groups(groups, self._own_rows, Options(names, schema, read_only=read_only))

    def set_said(self, groups):
        """For a host that says its questions in its own words: [(key, heading, count, fetch)] with
        ``fetch(offset, limit) -> [said(...)]``. Only the page shown is asked for. No "all like this"."""
        by = {key: fetch for key, _heading, _count, fetch in groups}
        self.set_groups([Group(key, "said", heading, count, "") for key, heading, count, _f in groups],
                        lambda like, offset, limit: by[like](offset, limit), Options(bulk=False))

    def _own_rows(self, like, offset, limit):
        return self._rows.get(like, [])[offset:offset + limit]

    def set_groups(self, groups, rows_of, options=None):
        """``rows_of(like, offset, limit) -> [plan.Row]`` (``Plan.rows``)."""
        clear_layout(self._col)
        self.boxes, self._selected, self._more = [], None, None
        self._groups = list(groups)
        self._fetch = rows_of
        self._options = options or Options()
        self._shown = 0
        self._add_groups()
        small = sum(g.count for g in self._groups if g.kind != model.NOT_IN_COPY) <= OPEN_ALL
        first = True
        for box in self.boxes:
            if isinstance(box, GroupBox) and (small or first):
                box.open()
                first = False

    def _add_groups(self, _checked=False):
        if self._more is not None:
            self._col.removeWidget(self._more)
            self._more.hide()
            self._more.deleteLater()
            self._more = None
        for group in self._groups[self._shown:self._shown + PAGE_GROUPS]:
            cls = DeleteBox if group.kind == model.NOT_IN_COPY else GroupBox
            box = cls(group, _Fetch(self._fetch, group.like), self._options)
            box.decided.connect(self.decided)
            box.picked.connect(self._picked)
            self._col.addWidget(box)
            self.boxes.append(box)
        self._shown = min(len(self._groups), self._shown + PAGE_GROUPS)
        left = len(self._groups) - self._shown
        if left:
            self._more = QPushButton(tr("Show more kinds of questions ({n})").format(n=words.count(left)))
            self._more.setObjectName("Choice")
            self._more.setAutoDefault(False)
            self._more.clicked.connect(self._add_groups)
            self._col.addWidget(self._more)

    def update_groups(self, groups):
        """After answers: headings and buttons follow the plan."""
        by = {g.like: g for g in groups}
        self._groups = [by.get(g.like, g) for g in self._groups]
        for box in self.boxes:
            if box.group.like in by:
                box.update_from(by[box.group.like])

    def cards(self):
        return [c for box in self.boxes for c in box.cards]

    def select(self, card):
        """Mark a card (or a row button) as the one whose shapes are shown, and say so."""
        self._picked(card)

    def _picked(self, card):
        old = self._selected
        if old is not None and old is not card:
            try:
                old.set_selected(False)
            except RuntimeError:        # its page is gone
                pass
        self._selected = card
        card.set_selected(True)
        self.picked.emit(card.row)


class _Fetch:
    """``fetch(offset, limit)`` of one group."""

    def __init__(self, rows_of, like):
        self._rows_of, self._like = rows_of, like

    def __call__(self, offset, limit):
        return self._rows_of(self._like, offset, limit)


__all__ = ["QuestionList", "QuestionCard", "GroupBox", "DeleteBox", "RowButton", "Pager", "Options", "Row", "plain",
           "clear_layout", "PAGE_ROWS", "PAGE_GROUPS"]
