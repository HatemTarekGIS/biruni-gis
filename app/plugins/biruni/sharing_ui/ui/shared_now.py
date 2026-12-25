"""The list of what is shared now (lane A).

The sources touch live panels, so they are read on the window's thread, one source per turn of the event loop: the
window answers between them. A source that once took long is asked again only when the user asks or opens a page."""
import datetime
import logging
import time

from qgis.PyQt.QtCore import QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ...i18n import tr
from ...ui_kit import fmt
from ...ui_kit.draw import Themed, smooth
from ...ui_kit.flow import FlowLayout
from .. import registry
from ..model import StopResult
from ..sources import base
from .door_page import KeyButton, Label, Page, clear, clean, link, outside, tip

SLOW_S = 0.4
LIVE = ("open", "online", "paused")
_log = logging.getLogger("biruni.sharing")


# ---- words ------------------------------------------------------------------------------------------------------------
def reach_word(reach):
    return {"open": tr("Open now"), "online": tr("Online"), "paused": tr("Paused"), "out": tr("Sent out"),
            "back": tr("Came back"), "stopped": tr("Stopped sharing")}.get(reach, tr("Not checked"))


def reach_kind(reach):
    return {"open": "success", "online": "success", "paused": "warning", "unknown": "warning",
            "stopped": "text_dim"}.get(reach, "info")


def who_word(cls):
    return {"code": tr("Holders of the code"), "members": tr("Room members"), "approved": tr("People you let in"),
            "link": tr("Anyone with the link"), "file": tr("Whoever has the file"),
            "link_code": tr("Anyone with the link and the code")}.get(cls, "")


def stop_word(stop):
    return {"stop": tr("Stop"), "revoke": tr("Cancel the code"), "pause": tr("Pause"),
            "remove": tr("Remove from the internet"), "leave": tr("Leave the room"),
            "forget": tr("Forget this line")}.get(stop, "")


def since_word(since):
    """"since 10:42" today, else the date; "" when it cannot be read."""
    try:
        then = datetime.datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return ""
    then = then.astimezone()
    today = datetime.datetime.now().astimezone().date()
    if then.date() == today:
        return tr("since {time}").format(time=fmt.isolate(then.strftime("%H:%M")))
    day = fmt.date(then.date())
    if then.year == today.year:
        day = day.rsplit(" ", 1)[0]          # "12 March": the year is this one
    return tr("since {date}").format(date=day)


def result_text(item, result):
    """What to say after a button: the truth of the check, never of the press."""
    why = clean(result.message, 900)
    if result.ok and result.reach == "stopped":
        if item.stop == "forget":
            return "success", tr("Removed from this list. A file that has left cannot be taken back.")
        # the source's own sentences: they name what stays reachable and how to close it
        return "success", why or tr("Stopped. Checked: it can no longer be reached.")
    if result.ok:                       # done as asked: a check, a new code, a part switched off
        return "info", why or reach_word(result.reach)
    if result.reach in ("open", "online"):
        return "danger", tr("Still open: {why}").format(why=why) if why else tr("It is still open.")
    return "danger", tr("It could not be stopped: {why}").format(why=why or tr("no reason was given"))


# ---- the data ---------------------------------------------------------------------------------------------------------
class Lister(QObject):
    """Every source's items; ``changed`` when they differ from the last time."""

    changed = pyqtSignal()

    def __init__(self, plugin, parent=None):
        super().__init__(parent)
        self.plugin = plugin
        self.items = []
        self.loaded = False
        self.notices = {}              # key -> (kind, text, title) after a button was pressed
        self.presses = 0               # the rows are made again after a press, so its button works again
        self._sources = None
        self._got = {}                 # source name -> its last items
        self._queue = []
        self._again = False
        self._slow = set()
        self._step_timer = QTimer(self)
        self._step_timer.setSingleShot(True)
        self._step_timer.timeout.connect(self._step)

    def sources(self):
        if self._sources is None:
            try:
                self._sources = list(registry.sources())
            except Exception:  # noqa: BLE001 - a broken part: an empty list with a line about it, never a crash
                _log.exception("sharing: the list's parts could not be made")
                self._sources = []
        return self._sources

    def busy(self):
        return self._step_timer.isActive() or bool(self._queue)

    def refresh(self, all_sources=True):
        if self.busy():
            self._again = self._again or all_sources
            return
        self._queue = [s for s in self.sources() if all_sources or s.name not in self._slow]
        self._step_timer.start(0)

    def stop_timer(self):
        self._queue = []
        self._step_timer.stop()

    def _step(self):
        if self._queue:
            source = self._queue.pop(0)
            began = time.monotonic()
            try:
                from ..ledger import Ledger

                self._got[source.name] = list(source.items(self.plugin, Ledger()))
            except Exception:  # noqa: BLE001 - one broken part never empties the list
                _log.exception("sharing: the part %s could not be read", source.name)
                self._got[source.name] = [base.unreadable(source)]
            if time.monotonic() - began > SLOW_S:
                self._slow.add(source.name)
            else:
                self._slow.discard(source.name)
            self._step_timer.start(0)
            return
        items = [i for s in self.sources() for i in self._got.get(s.name, ())]
        items.sort(key=lambda i: (not i.here, i.reach not in LIVE))
        if items != self.items or not self.loaded:
            self.items, self.loaded = items, True
            self.changed.emit()
        if self._again:
            self._again = False
            self.refresh(True)

    def item(self, key):
        return next((i for i in self.items if i.key == key), None)

    def source(self, name):
        return next((s for s in self.sources() if s.name == name), None)

    def stop(self, key, action="", parent=None):
        """Press the button of an item, say what is true afterwards, read the list again."""
        item = self.item(key)
        source = self.source(item.source) if item is not None else None
        if source is None:
            return None
        try:
            result = source.stop(self.plugin, item, parent, action)
        except Exception as e:  # noqa: BLE001 - a stop that raised is a stop that did not happen
            _log.exception("sharing: %s could not be stopped", item.source)
            result = StopResult(False, "unknown", type(e).__name__)
        self.presses += 1
        if result is not None and not result.cancelled:
            kind, text = result_text(item, result)
            if action == "" or clean(result.message):
                self.notices[key] = (kind, text, item.title)
        self.changed.emit()
        self.refresh(True)
        return result

    def show(self, key):
        item = self.item(key)
        source = self.source(item.source) if item is not None else None
        if source is None:
            return
        try:
            source.show(self.plugin, item)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: %s could not be opened", item.source)


_NOTICE = {"danger": "Error", "success": "Good", "info": "Hint"}


# ---- one row ----------------------------------------------------------------------------------------------------------
class Dot(Themed, QWidget):
    """The sign beside the word of reach (the word says it; the colour only helps)."""

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(10, 14)

    def paintEvent(self, _event):   # noqa: N802
        p = QPainter(self)
        smooth(p)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.tk()[self.kind]))
        p.drawEllipse(1, 3, 8, 8)


class ItemRow(QFrame):
    """One thing that is open or out. Compact: the stop button stands beside the words; full: under them, with the
    other buttons."""

    act = pyqtSignal(str, str)          # key, action ("" the stop button, "__show__", or one of item.more)

    def __init__(self, item, compact=False, notice=None, parent=None):
        super().__init__(parent)
        self.item = item
        self.setObjectName("Card")
        self.buttons = []
        title = clean(item.title) or tr("Without a name")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(8)
        col = QVBoxLayout()
        col.setSpacing(2)
        outer.addLayout(col, 1)
        self.title = Label(outside(item.title) or title, "Value")
        self.title.setToolTip(tip(clean(item.title, 500)))
        col.addWidget(self.title)
        if item.kind != "unreadable":
            state = QHBoxLayout()
            state.setSpacing(6)
            state.addWidget(Dot(reach_kind(item.reach)), 0, Qt.AlignmentFlag.AlignTop)
            parts = [reach_word(item.reach), who_word(item.who_can)]
            if item.who:
                parts.append(tr("For {who}").format(who=outside(item.who, 60)))
            if not compact:
                parts.append(since_word(item.since))
            self.meta = Label("  \u00b7  ".join(x for x in parts if x), "Hint")
            state.addWidget(self.meta, 1)
            col.addLayout(state)
        if item.detail and not compact:
            col.addWidget(Label(outside(item.detail, 300), "Hint"))
        if notice:
            col.addWidget(Label(notice[1], _NOTICE[notice[0]]))
        word = stop_word(item.stop)
        stop = None
        if word and item.kind != "unreadable":
            stop = KeyButton(word, item.key, "")
            stop.setAccessibleName(f"{word}: {title}")
            stop.picked.connect(self._pressed)
        if compact:
            if stop is not None:
                if len(word) <= 14:
                    outer.addWidget(stop, 0, Qt.AlignmentFlag.AlignVCenter)
                else:
                    line = QHBoxLayout()
                    line.addStretch(1)
                    line.addWidget(stop)
                    col.addLayout(line)
                self.buttons.append(stop)
            return
        holder = QWidget()
        flow = FlowLayout(holder, 8, 4)
        flow.setContentsMargins(0, 2, 0, 0)
        if stop is not None:
            flow.addWidget(stop)
            self.buttons.append(stop)
        for action, label in item.more:
            b = KeyButton(clean(label, 60), item.key, action)
            b.setAccessibleName(f"{clean(label, 60)}: {title}")
            b.picked.connect(self._pressed)
            flow.addWidget(b)
            self.buttons.append(b)
        if item.kind != "unreadable":
            b = link(tr("Open"), item.key, "__show__")
            b.setAccessibleName(f"{tr('Open')}: {title}")
            b.picked.connect(self._pressed)
            flow.addWidget(b)
            self.buttons.append(b)
        col.addWidget(holder)

    def _pressed(self, key, action):
        self.sender().setEnabled(False)           # no second press while the first is on its way
        self.act.emit(key, action)


class ItemList(QWidget):
    """Rows of the items a filter keeps. Built again only when they differ, and the keyboard stays where it was."""

    act = pyqtSignal(str, str)

    def __init__(self, lister, keep=None, compact=False, limit=None, notices=True, parent=None):
        super().__init__(parent)
        self.lister = lister
        self.keep = keep                # a bound method or plain function item -> bool
        self.compact, self.limit, self.with_notices = compact, limit, notices
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(6)
        self.rows = []
        self._shown = None

    def items(self):
        items = [i for i in self.lister.items if self.keep is None or self.keep(i)]
        return items if self.limit is None else items[: self.limit]

    def count(self):
        return len(self.items()) + len(self._gone())

    def _gone(self):
        """Notices of rows that are no longer listed."""
        if not self.with_notices:
            return []
        have = {i.key for i in self.lister.items}
        return [(k, v) for k, v in self.lister.notices.items() if k not in have]

    def refresh_rows(self):
        items, gone = self.items(), self._gone()
        state = (items, gone, {i.key: self.lister.notices.get(i.key) for i in items}, self.lister.presses)
        if state == self._shown:
            return
        self._shown = state
        held = self._focused()
        clear(self.col)
        self.rows = []
        for _key, (kind, text, title) in gone:
            self.col.addWidget(Label(f"{outside(title)}: {text}" if title else text,
                                     _NOTICE[kind]))
        for item in items:
            row = ItemRow(item, self.compact, self.lister.notices.get(item.key))
            row.act.connect(self._act)
            self.col.addWidget(row)
            self.rows.append(row)
        self._focus(held)

    def _focused(self):
        for row in self.rows:
            for b in row.buttons:
                if b.hasFocus():
                    return b.key, b.action_id
        return None

    def _focus(self, held):
        for row in self.rows:
            for b in row.buttons:
                if held == (b.key, b.action_id):
                    b.setFocus(Qt.FocusReason.OtherFocusReason)

    def _act(self, key, action):
        self.act.emit(key, action)


def here(item):
    return item.here


def elsewhere(item):
    return not item.here


# ---- the page ---------------------------------------------------------------------------------------------------------
class SharedNow(Page):
    """Every row, the open project's first, the others folded."""

    def __init__(self, dock, lister, parent=None):
        super().__init__(dock, parent)
        self.lister = lister
        self.note = self.add(Label("", "Hint"))
        self.mine = self.add(ItemList(lister, here))
        self.other_toggle = link("", "", "others")
        self.other_toggle.setCheckable(True)
        self.other_toggle.picked.connect(self._toggle)
        line = QHBoxLayout()
        line.addWidget(self.other_toggle)
        line.addStretch(1)
        self.col.addLayout(line)
        self.others = self.add(ItemList(lister, elsewhere, notices=False))
        self.others.hide()
        self.mine.act.connect(dock.item_act)
        self.others.act.connect(dock.item_act)
        again = link(tr("Look again"), "", "refresh")
        again.picked.connect(self._again)
        line = QHBoxLayout()
        line.addWidget(again)
        line.addStretch(1)
        self.col.addLayout(line)
        self.add(Label(tr("Files sent before this version are not listed."), "Caption"))
        self.items_changed()

    def header(self):
        return tr("Share"), tr("What is shared now")

    def _again(self, _key, _action):
        self.lister.notices.clear()
        self.lister.refresh(True)
        self.items_changed()

    def _toggle(self, _key, _action):
        self.others.setVisible(self.other_toggle.isChecked())
        self._label_toggle()
        self.dock.order_focus()

    def _label_toggle(self):
        n = len(self.others.items())
        arrow = "\u2212  " if self.other_toggle.isChecked() else "+  "
        self.other_toggle.setText(arrow + tr("Other projects ({n})").format(n=n))
        self.other_toggle.setAccessibleName(tr("Other projects ({n})").format(n=n))
        self.other_toggle.setVisible(n > 0)

    def items_changed(self):
        self.mine.refresh_rows()
        self.others.refresh_rows()
        self._label_toggle()
        if not self.lister.loaded:
            self.note.set_text(tr("Looking\u2026"))
        else:
            self.note.set_text("" if self.lister.items or self.lister.notices
                               else tr("Nothing of yours is shared or open now."))
        self.note.setVisible(bool(self.note.accessibleName()))
        self.mine.setVisible(self.mine.count() > 0)
