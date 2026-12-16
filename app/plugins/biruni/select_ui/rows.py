"""The condition cards of the Data tab: a row is one sentence ("use  is one of  residential, commercial") with the
right editor for the kind of field, and a group is a card that holds rows and answers "all" or "any"."""
import datetime

from qgis.PyQt.QtCore import QDate, QRegularExpression, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QRegularExpressionValidator
from qgis.PyQt.QtWidgets import (QAbstractButton, QCalendarWidget, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                                 QSizePolicy, QVBoxLayout, QWidget)

from .. import i18n, icons
from ..i18n import tr
from ..ui_kit import fmt, safe, sources, stats
from ..ui_kit import tokens as tk
from ..ui_kit.draw import Themed, cross, smooth
from ..ui_kit.flow import FlowLayout
from ..ui_kit.jobs import JobRunner
from ..ui_kit.sentence import Sentence, Slot
from .spec import Condition, Group, NO_VALUE, ops_for, value_count
from .values import Histogram, ListChooser, calendar_locale, style_calendar

DIGITS = {ord("٠") + i: ord("0") + i for i in range(10)}
DIGITS.update({ord("۰") + i: ord("0") + i for i in range(10)})
DIGITS[ord("٫")] = ord(".")
SHORT = 28


def op_text(op, n=30):
    """The words of an operator, translated here so each stays a plain literal for the string tools."""
    return {"is": tr("is"), "is_not": tr("is not"), "one_of": tr("is one of"), "contains": tr("contains"),
            "starts_with": tr("starts with"), "gt": tr("is greater than"), "lt": tr("is less than"),
            "between": tr("is between"), "empty": tr("is empty"), "not_empty": tr("is not empty"),
            "before": tr("before"), "after": tr("after"),
            "last_days": tr("last {n} days").format(n=n)}.get(op, op)


def clean_number(text):
    """The text as a plain number with Latin digits, or "" when it is not one."""
    t = (text or "").strip().translate(DIGITS).replace(",", "")
    try:
        float(t)
        return t
    except ValueError:
        return ""


def fit_chip(chip, widest=380):
    """The kit caps a chip at 260 px whatever the font; a long text gets the room it needs (never more than ``widest``)."""
    from qgis.PyQt.QtGui import QFontMetrics

    from ..ui_kit.draw import widget_font

    chip.setMinimumWidth(min(widest, QFontMetrics(widget_font(chip, bold=True)).horizontalAdvance(chip.text()) + 34))
    return chip


def short(text, n=26):
    return text if len(text) <= n else text[:n - 1] + "…"


def values_work(args, feedback):
    """The worker of a row: the values of a text field with their counts, or the shape of a number field."""
    if args["what"] == "values":
        out = stats.distinct_counts(args, feedback)
    else:
        out = stats.number_summary(args, feedback)
    out["what"] = args["what"]
    out["field"] = args["field"]
    return out


class Cross(Themed, QAbstractButton):
    """A small cross that removes the thing it sits on."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(24, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(tr("Remove"))
        self.setAccessibleName(tr("Remove"))

    def sizeHint(self):
        return QSize(24, 24)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        if self.underMouse() or self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["pressed"] if self.isDown() else t["hover"]))
            p.drawEllipse(self.rect().adjusted(2, 2, -2, -2))
        cross(p, self.width() / 2, self.height() / 2, QColor(t["text_dim"]), 3.4, 1.6)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


def pill(slot):
    """A Slot that may shrink with its row and elides its text."""
    slot.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    return slot


class ConditionRow(QFrame):
    """One condition. ``changed`` follows every edit; ``removed`` the cross. ``condition()`` is the state."""

    changed = pyqtSignal()
    removed = pyqtSignal()

    def __init__(self, fields, lid, cond=None, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self._fields = list(fields)
        self._lid = lid
        self._field = ""
        self._op = "is"
        self._vals = []
        self._cache = {}
        self._closed = False
        self._edits = []
        self._jobs = JobRunner(self, debounce_ms=0)
        self._jobs.done.connect(self._job_done)
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 8, 6, 10)
        col.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.field_slot = pill(Slot(""))
        self.op_slot = pill(Slot(""))
        head.addWidget(self.field_slot, 3)
        head.addWidget(self.op_slot, 2)
        self.cross = Cross()
        self.cross.clicked.connect(self._remove)
        head.addWidget(self.cross, 0, Qt.AlignmentFlag.AlignVCenter)
        col.addLayout(head)
        self.host = QWidget()
        self.vals = QVBoxLayout(self.host)
        self.vals.setContentsMargins(0, 0, 4, 0)
        self.vals.setSpacing(6)
        col.addWidget(self.host)
        self.hist = Histogram()
        self.hist.hide()
        col.addWidget(self.hist)
        self.field_slot.set_chooser(self._chooser_for_fields())
        if cond is not None and cond.field in self.names():
            self._field, self._op, self._vals = cond.field, cond.op, list(cond.values)
        else:
            self._field = self._default_field()
        self._sync_all()

    # -- facts ------------------------------------------------------------------------------------------------
    def names(self):
        return [f[0] for f in self._fields]

    def kind(self):
        return next((k for n, k, _a in self._fields if n == self._field), "other")

    def _default_field(self):
        for n, k, _a in self._fields:
            if k in ("text", "int", "float", "date"):
                return n
        return self._fields[0][0] if self._fields else ""

    def condition(self):
        return Condition(self._field, self._op, list(self._vals))

    def set_fields(self, fields, lid):
        self._fields = list(fields)
        self._lid = lid
        self.field_slot.set_chooser(self._chooser_for_fields())
        self._cache.clear()
        if self._field not in self.names():
            self._field, self._op, self._vals = self._default_field(), "is", []
        self._sync_all()

    def teardown(self):
        self._closed = True
        self._jobs.teardown()

    # -- the field and the operator --------------------------------------------------------------------------
    def _chooser_for_fields(self):
        chooser = ListChooser(current=self._field)
        chooser.set_items([(n, a or n) for n, _k, a in self._fields], searchable=len(self._fields) > 8)
        chooser.picked.connect(self._field_picked)
        self._field_list = chooser
        return chooser

    def _op_chooser(self):
        ops = ops_for(self.kind())
        chooser = ListChooser(current=self._op)
        chooser.set_items([(o, op_text(o, int(self._vals[0]) if o == "last_days" and self._vals and str(self._vals[0]).isdigit() else 30))
                           for o in ops], searchable=False)
        chooser.picked.connect(self._op_picked)
        return chooser

    def _field_picked(self, key):
        if key != self._field:
            old = self.kind()
            self._field = key
            if self.kind() != old or self._op not in ops_for(self.kind()):
                self._op = ops_for(self.kind())[0]
            self._vals = []
            self._sync_all()
            self.changed.emit()
        self.field_slot.close_popup()

    def _op_picked(self, key):
        if key != self._op:
            same = value_count(key) == value_count(self._op) and "last_days" not in (key, self._op)
            self._op, self._vals = key, (list(self._vals) if same else [])
            self._sync_values()
            self.changed.emit()
        self.op_slot.close_popup()

    def _sync_all(self):
        alias = next((a or n for n, _k, a in self._fields if n == self._field), self._field)
        self.field_slot.set_value(alias, self._field)
        self._field_list.set_current(self._field)
        if self._op not in ops_for(self.kind()):
            self._op, self._vals = ops_for(self.kind())[0], []
        self.hist.set_summary({})
        self._sync_values()

    def _sync_values(self):
        self.op_slot.set_value(op_text(self._op, self._days()), self._op)
        self.op_slot.set_chooser(self._op_chooser())
        self._rebuild()

    def _days(self):
        try:
            return max(0, int(float(self._vals[0])))
        except (IndexError, ValueError, TypeError):
            return 30

    # -- the editors ------------------------------------------------------------------------------------------
    def _clear_host(self):
        while self.vals.count():
            item = self.vals.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
            elif item.layout() is not None:
                sub = item.layout()
                while sub.count():
                    sw = sub.takeAt(0).widget()
                    if sw is not None:
                        sw.hide()
                        sw.deleteLater()
        self._edits = []
        self._val_slots = []
        self._val_list = None

    def _line(self, text="", numeric=False, tip=""):
        e = QLineEdit(text)
        if numeric:
            e.setValidator(QRegularExpressionValidator(QRegularExpression(r"^-?[\d٠-٩۰-۹]*[.٫]?[\d٠-٩۰-۹]*$"), e))
        e.setToolTip(tip)
        return e

    def _labelled(self, word, widget):
        box = QHBoxLayout()
        box.setSpacing(6)
        lab = QLabel(word)
        lab.setObjectName("Hint")
        box.addWidget(lab)
        box.addWidget(widget, 1)
        return box

    def _rebuild(self):
        self._clear_host()
        kind, op = self.kind(), self._op
        self.host.setVisible(op not in NO_VALUE)
        if op in NO_VALUE:
            self._vals = []
        elif kind == "date" and op != "last_days":
            n = 2 if op == "between" else 1
            today = datetime.date.today().isoformat()
            self._vals = [(self._vals[i] if i < len(self._vals) and self._vals[i] else today) for i in range(n)]
            if n == 2:
                row = QHBoxLayout()
                row.setSpacing(6)
                for word, i in ((tr("From"), 0), (tr("To"), 1)):
                    lab = QLabel(word)
                    lab.setObjectName("Hint")
                    row.addWidget(lab)
                    row.addWidget(self._date_slot(i), 1)
                self.vals.addLayout(row)
            else:
                self.vals.addWidget(self._date_slot(0))
        elif op == "last_days":
            self._vals = [str(self._days())]
            e = self._line(self._vals[0], True)
            e.textChanged.connect(self._days_edited)
            self._edits = [e]
            self.vals.addLayout(self._labelled(tr("Days"), e))
        elif kind == "bool":
            self._vals = [self._vals[0] if self._vals and str(self._vals[0]).lower() in ("true", "false") else "true"]
            s = pill(Slot(""))
            s.set_items([("true", tr("Yes")), ("false", tr("No"))], self._vals[0])
            s.chosen.connect(self._bool_chosen)
            self._val_slots = [s]
            self.vals.addWidget(s)
        elif kind == "text" and op in ("is", "is_not", "one_of"):
            self._value_slot(op == "one_of")
        elif kind == "text":        # contains, starts with
            e = self._line(str(self._vals[0]) if self._vals else "")
            e.textChanged.connect(self._text_edited)
            self._edits = [e]
            self.vals.addWidget(e)
        elif op == "between":
            self._vals = (list(self._vals) + ["", ""])[:2]
            a, b = self._line(str(self._vals[0]), True), self._line(str(self._vals[1]), True)
            a.textChanged.connect(self._number_edited)
            b.textChanged.connect(self._number_edited)
            self._edits = [a, b]
            row = QHBoxLayout()
            row.setSpacing(6)
            for word, w in ((tr("From"), a), (tr("To"), b)):
                lab = QLabel(word)
                lab.setObjectName("Hint")
                row.addWidget(lab)
                row.addWidget(w, 1)
            self.vals.addLayout(row)
        else:                       # a number against one value
            e = self._line(str(self._vals[0]) if self._vals else "", True)
            e.textChanged.connect(self._number_edited)
            self._edits = [e]
            self.vals.addWidget(e)
        self.hist.setVisible(kind in ("int", "float") and op not in NO_VALUE and self.hist.has_data())
        self._keep()
        self._ask()

    def _value_slot(self, many):
        s = pill(Slot(tr("Choose…")))
        chooser = ListChooser(multi=many, current=str(self._vals[0]) if self._vals and not many else "")
        if many:
            chooser.changed.connect(self._many_changed)
            chooser.typed.connect(self._many_typed)
        else:
            chooser.picked.connect(self._one_picked)
            chooser.typed.connect(self._one_picked)
        s.set_chooser(chooser)
        self._val_slots = [s]
        self._val_list = chooser
        self._show_values()
        self.vals.addWidget(s)
        self._show_choice()

    def _date_slot(self, i):
        s = pill(Slot(fmt.date(self._vals[i])))
        cal = QCalendarWidget()
        cal.setGridVisible(False)
        cal.setLocale(calendar_locale(i18n.language_info().qgis_locale))
        if i18n.is_rtl():
            cal.setFirstDayOfWeek(Qt.DayOfWeek.Saturday)
        style_calendar(cal, tk.ambient(self))
        d = QDate.fromString(str(self._vals[i])[:10], Qt.DateFormat.ISODate)
        if d.isValid():
            cal.setSelectedDate(d)
        cal.clicked.connect(self._date_a if i == 0 else self._date_b)
        s.set_chooser(cal)
        self._val_slots.append(s)
        return s

    # -- edits ------------------------------------------------------------------------------------------------
    def _remove(self, _checked=False):
        self.removed.emit()

    def _bool_chosen(self, key):
        self._vals = [key]
        self.changed.emit()

    def _text_edited(self, text):
        self._vals = [text] if text else []
        self.changed.emit()

    def _number_edited(self, _text=""):
        self._vals = [clean_number(e.text()) for e in self._edits]
        if self._op != "between":
            self._vals = [v for v in self._vals if v != ""]
        self._keep()
        self.changed.emit()

    def _days_edited(self, text):
        n = clean_number(text)
        self._vals = [str(int(float(n)))] if n else []
        self.op_slot.set_value(op_text("last_days", self._days() if n else 30), "last_days")
        self.changed.emit()

    def _one_picked(self, text):
        self._vals = [text]
        self._show_choice()
        self._val_slots[0].close_popup()
        self.changed.emit()

    def _many_changed(self, keys):
        self._vals = list(keys)
        self._show_choice()
        self.changed.emit()

    def _many_typed(self, text):
        if text not in self._vals:
            self._vals.append(text)
        self._show_values()
        self._show_choice()
        self.changed.emit()

    def _date_a(self, d):
        self._set_date(0, d)

    def _date_b(self, d):
        self._set_date(1, d)

    def _set_date(self, i, d):
        iso = d.toString(Qt.DateFormat.ISODate)
        self._vals[i] = iso
        self._val_slots[i].set_value(fmt.date(iso), iso)
        self._val_slots[i].close_popup()
        self.changed.emit()

    def _show_choice(self):
        if not self._val_slots or self._val_list is None or self.kind() != "text":
            return
        s = self._val_slots[0]
        if self._vals:
            text = ", ".join(str(v) for v in self._vals)
            s.set_value(text if text else tr("Choose…"), "x")
        else:
            s.set_value(tr("Choose…"), "")

    # -- values from the data ---------------------------------------------------------------------------------
    def _ask(self):
        """Prefetch what the editors need: the values of a text field, the shape of a number field."""
        kind, op = self.kind(), self._op
        if kind == "text" and op in ("is", "is_not", "one_of"):
            what = "values"
        elif kind in ("int", "float") and op not in NO_VALUE:
            what = "range"
        else:
            return
        key = (self._field, what)
        if key in self._cache:
            self._take(self._cache[key])
            return
        lyr = safe.layer(self._lid)
        if lyr is None or not self._field:
            return
        self._jobs.submit(values_work, {"snap": sources.snapshot(lyr), "field": self._field, "what": what, "limit": 200},
                          (self._lid,))
        lyr = None

    def _job_done(self, _gen, result):
        if self._closed or not isinstance(result, dict) or result.get("field") != self._field:
            return
        self._cache[(self._field, result["what"])] = result
        self._take(result)

    def _take(self, result):
        if result.get("what") == "range":
            self.hist.set_summary(result)
            self.hist.setVisible(self._op not in NO_VALUE and self.hist.has_data())
            self._keep()
        else:
            self._show_values()

    def _show_values(self):
        result = self._cache.get((self._field, "values"))
        chooser = self._val_list
        if chooser is None or not safe.alive(chooser):
            return
        rows = list(result["values"]) if result else []
        known = {v for v, _c in rows}
        top = max([c for _v, c in rows] or [1])
        items = [(v, v, fmt.count(c), c / top) for v, c in rows]
        items += [(v, str(v), "", 0.0) for v in self._vals if str(v) not in known and not isinstance(v, bool)]
        chooser.set_items(items, checked=[str(v) for v in self._vals])
        if result and result.get("partial"):
            chooser.search.setPlaceholderText(tr("Search the values…"))

    def _keep(self):
        if self.kind() not in ("int", "float") or not self.hist.has_data():
            return
        nums = []
        for v in self._vals:
            try:
                nums.append(float(v))
            except (TypeError, ValueError):
                nums.append(None)
        op = self._op
        if op == "between" and len(nums) == 2 and None not in nums:
            self.hist.set_keep(min(nums), max(nums))
        elif op == "gt" and nums and nums[0] is not None:
            self.hist.set_keep(nums[0], None)
        elif op == "lt" and nums and nums[0] is not None:
            self.hist.set_keep(None, nums[0])
        elif op in ("is", "is_not") and nums and nums[0] is not None:
            self.hist.set_keep(nums[0], nums[0])
        else:
            self.hist.set_keep(None, None)


class GroupView(QFrame):
    """Rows and, at the top level, groups. ``to_group()`` is the state, ``changed`` follows any edit."""

    changed = pyqtSignal()
    removed = pyqtSignal()

    def __init__(self, fields, lid, level=0, mode="all", parent=None):
        super().__init__(parent)
        self._fields = list(fields)
        self._lid = lid
        self.level = level
        self.mode = mode
        self._items = []
        col = QVBoxLayout(self)
        col.setSpacing(8)
        if level:
            self.setObjectName("Card")
            col.setContentsMargins(10, 8, 6, 10)
            top = QHBoxLayout()
            self.mode_slot = pill(Slot(""))
            self.mode_slot.set_items([("all", tr("all conditions")), ("any", tr("any condition"))], mode)
            self.mode_slot.chosen.connect(self._mode_chosen)
            top.addWidget(Sentence(tr("Those that meet {mode}"), {"mode": self.mode_slot}), 1)
            cross_btn = Cross()
            cross_btn.clicked.connect(self._remove)
            top.addWidget(cross_btn, 0, Qt.AlignmentFlag.AlignTop)
            col.addLayout(top)
        else:
            self.setObjectName("GroupRoot")
            col.setContentsMargins(0, 0, 0, 0)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        col.addLayout(self.rows)
        self.empty = QLabel(tr("No conditions yet. Add one to narrow the selection."))
        self.empty.setObjectName("Hint")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(40)
        col.addWidget(self.empty)
        self.buttons = QWidget()
        flow = FlowLayout(self.buttons)
        flow.setContentsMargins(0, 0, 0, 0)
        self.add_cond = QPushButton(tr("Add a condition"))
        self.add_cond.setObjectName("Secondary")
        self.add_cond.clicked.connect(self._add_clicked)
        flow.addWidget(self.add_cond)
        self.add_grp = None
        if level == 0:
            self.add_grp = QPushButton(tr("Add a group"))
            self.add_grp.setObjectName("Secondary")
            self.add_grp.clicked.connect(self._add_group_clicked)
            flow.addWidget(self.add_grp)
        col.addWidget(self.buttons)
        self.recolor(tk.ambient(self))
        self._sync_empty()

    def recolor(self, t):
        plus = icons.icon("plus", t["icon"])
        self.add_cond.setIcon(plus)
        if self.add_grp is not None:
            self.add_grp.setIcon(plus)

    # -- the tree ---------------------------------------------------------------------------------------------
    def set_mode(self, mode):
        self.mode = "any" if mode == "any" else "all"
        if self.level:
            self.mode_slot.set_current(self.mode)

    def _mode_chosen(self, key):
        self.mode = key
        self.changed.emit()

    def to_group(self):
        return Group(self.mode, [i.to_group() if isinstance(i, GroupView) else i.condition() for i in self._items])

    def set_group(self, group):
        self.clear()
        self.set_mode(group.mode)
        for item in group.items:
            if isinstance(item, Group):
                if self.level == 0:
                    self.add_group(item, notify=False)
            else:
                self.add_condition(item, notify=False)
        self._sync_empty()

    def clear(self):
        for item in self._items:
            self._drop(item)
        self._items = []
        self._sync_empty()

    def _drop(self, item):
        self.rows.removeWidget(item)
        item.hide()
        if isinstance(item, GroupView):
            item.clear()
        else:
            item.teardown()
        item.deleteLater()

    def add_condition(self, cond=None, notify=True):
        if not self._fields:
            return None
        row = ConditionRow(self._fields, self._lid, cond)
        row.changed.connect(self._child_changed)
        row.removed.connect(self._child_removed)
        self.rows.addWidget(row)
        self._items.append(row)
        self._sync_empty()
        if notify:
            self.changed.emit()
        return row

    def add_group(self, group=None, notify=True):
        sub = GroupView(self._fields, self._lid, 1, group.mode if group else "all")
        sub.changed.connect(self._child_changed)
        sub.removed.connect(self._child_removed)
        self.rows.addWidget(sub)
        self._items.append(sub)
        if group is not None:
            sub.set_group(group)
        elif self._fields:
            sub.add_condition(None, notify=False)
        self._sync_empty()
        if notify:
            self.changed.emit()
        return sub

    def set_fields(self, fields, lid):
        self._fields, self._lid = list(fields), lid
        for item in self._items:
            item.set_fields(fields, lid)

    def count_items(self):
        return len(self._items)

    def _add_clicked(self, _checked=False):
        self.add_condition()

    def _add_group_clicked(self, _checked=False):
        self.add_group()

    def _remove(self, _checked=False):
        self.removed.emit()

    def _child_changed(self):
        self.changed.emit()

    def _child_removed(self):
        who = self.sender()
        if who in self._items:
            self._items.remove(who)
            self._drop(who)
            self._sync_empty()
            self.changed.emit()

    def _sync_empty(self):
        self.empty.setVisible(not self._items and self.level == 0)

    def teardown(self):
        self.clear()
