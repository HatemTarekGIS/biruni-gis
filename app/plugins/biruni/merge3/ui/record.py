"""What came back (plan section 3.11): the runs, their "Undo", the questions still open; and the line "Copies that
are out" for the panels.

``open_record(plugin, target, apply=None, backend=None, facts=None)``. ``backend`` (default: ``merge3.record``) has
``runs(target)``, ``questions(target, run_id=None) -> [plan.Row]``, ``undo_plan(target, run_id, spool_dir) -> Plan``
and may have ``decide(target, qids, choice)`` (without it the questions are shown read-only). A run is read by
attribute, every one but ``run_id`` optional: ``run_id, when, by, source, to, counts, undone``. ``apply(plans,
feedback)`` writes an undo (the road's writer); without it there is no "Undo"."""
import logging
import tempfile

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ... import widgets
from ...i18n import tr
from ...project_ui.base import KitDialog, button
from ...ui_kit.dialogs import keep_one, screen_room
from ...ui_kit.states import StateStack
from . import style, words
from .cards import QuestionList, clear_layout, plain

_log = logging.getLogger("biruni.merge3")
RUNS = 10                  # runs shown at first
QUESTIONS = 500            # questions loaded at most
OUT_ROWS = 8


def run_lines(run):
    """(title, detail) of one run."""
    when = words.when(getattr(run, "when", ""))
    who = getattr(run, "to", "") or ""
    title = tr("{date}, from {name}").format(date=when, name=words.name(who)) if who else when
    if getattr(run, "is_undo", False):
        title = tr("Undo") + " · " + title
    lines = []
    source = getattr(run, "source", "")
    if source:
        lines.append(words.name(source))
    counts = getattr(run, "counts", None) or {}
    # merge3.record counts what was written ("change", "delete"); "open" is on the run itself
    parts = [(tr("Changed: {n}"), counts.get("change", counts.get("theirs", 0) + counts.get("joined", 0))),
             (tr("Added: {n}"), counts.get("add", 0)),
             (tr("Deleted: {n}"), counts.get("delete", counts.get("missing", 0))),
             (tr("Questions left open: {n}."), getattr(run, "open", 0) or counts.get("later", 0))]
    said = " · ".join(t.format(n=words.count(n)) for t, n in parts if n)
    if said:
        lines.append(said)
    by = getattr(run, "by", "")
    if by:
        lines.append(tr("Brought back by {name}").format(name=words.name(by)))
    return title, "\n".join(lines)


class RunCard(QFrame):
    undo = pyqtSignal(object)

    def __init__(self, run, can_undo, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.run_id = run.run_id
        title, detail = run_lines(run)
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(4)
        col.addWidget(plain(title, "QuestionTitle"))
        for line in detail.split("\n"):
            if line:
                col.addWidget(plain(line, "QuestionNote"))
        self.button = None
        if getattr(run, "partly", 0):
            col.addWidget(plain(tr("Partly undone: Undo takes what is left."), "QuestionNote"))
        if getattr(run, "undone", False):
            col.addWidget(plain(tr("Undone"), "QuestionNote"))
        # an undo that removed added features is not taken back here: the copy has been told to offer them again, and
        # bringing it back is how they return (once)
        elif can_undo and not (getattr(run, "is_undo", False) and (getattr(run, "counts", None) or {}).get("delete")):
            row = QHBoxLayout()
            self.button = button(tr("Undo"), "Secondary", self._press)
            row.addWidget(self.button)
            row.addStretch(1)
            col.addLayout(row)
        widgets.rtl_labels(self)

    def _press(self, _checked=False):
        self.undo.emit(self.run_id)


class RecordWindow(KitDialog):
    def __init__(self, plugin, target, apply=None, backend=None, facts=None, parent=None):
        super().__init__(plugin, "BiruniMergeRecord", tr("What came back"), "history",
                         words.name(facts["name"]).replace("<", "‹") if facts and facts.get("name") else "", parent, width=520)
        if backend is None:
            from .. import record as backend
        self.target, self._apply, self.backend = target, apply, backend
        self.facts = dict(facts or {})
        self.child = None
        self.body.setContentsMargins(0, 0, 0, 0)
        self.stack = StateStack()
        self.body.addWidget(self.stack, 1)
        scroll = QScrollArea()
        scroll.setObjectName("MergeScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("MergeBody")
        self.col = QVBoxLayout(inner)
        self.col.setContentsMargins(18, 12, 18, 12)
        self.col.setSpacing(10)
        scroll.setWidget(inner)
        scroll.viewport().setAutoFillBackground(False)
        inner.setAutoFillBackground(False)
        self.stack.set_content(scroll)
        self.foot(end=[button(tr("Close"), "Secondary", self.close)])
        self.finish()
        self.load()

    def themed(self, t):
        self.setStyleSheet(self.styleSheet() + style.part_qss(t, self._name))

    def fit(self):
        self.resize(520, min(700, screen_room(self)))

    def load(self):
        """Reads the record (small: one row per run and the open questions, at most ``QUESTIONS``)."""
        clear_layout(self.col)
        self.cards = []
        self.list = None
        try:
            runs = list(self.backend.runs(self.target))
            rows = list(self.backend.questions(self.target))
            waiting = list(getattr(self.backend, "waiting_tables", lambda _t: [])(self.target))
        except Exception:  # noqa: BLE001
            _log.exception("merge3: the record could not be read")
            self.stack.show_error(tr("The record could not be read."), False)
            return
        self.answer_buttons = []
        if not runs and not rows and not waiting:
            self.stack.show_empty("history", tr("Nothing has come back yet."))
            return
        if waiting and self._apply is not None:
            self._waiting_card(waiting)
        if rows:
            self.col.addWidget(plain(tr("Open questions: {n}").format(n=words.count(len(rows))), "Headline"))
            self.list = QuestionList()
            self.list.set_rows(rows[:QUESTIONS], self.facts.get("names"),
                               read_only=not hasattr(self.backend, "decide"))
            self.list.decided.connect(self._decided)
            self.col.addWidget(self.list)
        if runs:
            self.col.addWidget(plain(tr("Copies brought back"), "Headline"))
            for run in runs[:RUNS]:
                card = RunCard(run, self._apply is not None)
                card.undo.connect(self.undo_run)
                self.col.addWidget(card)
                self.cards.append(card)
        self.col.addStretch(1)
        widgets.rtl_labels(self)
        self.stack.show_content()

    def _waiting_card(self, waiting):
        """What still waits for an answer, and the button that opens it (one per layer of a Diwan file: each is
        written on its own; a project's layers are answered together)."""
        card = QFrame()
        card.setObjectName("Card")
        col = QVBoxLayout(card)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(6)
        total = sum(n for _t, _r, n in waiting)
        col.addWidget(plain(tr("Waiting for your answer: {n}").format(n=words.count(total)), "QuestionTitle"))
        col.addWidget(plain(tr("They are kept until you answer them, and checked against the file as it is now."),
                            "QuestionNote"))
        if waiting[0][1] == "qfield":
            groups = [(tr("Answer them"), [(t, r) for t, r, _n in waiting])]
        elif len(waiting) == 1:
            groups = [(tr("Answer them"), [waiting[0][:2]])]
        else:
            groups = [(tr("Answer those of {layer} ({n})").format(layer=words.name(t), n=words.count(n)), [(t, r)])
                      for t, r, n in waiting]
        for text, tables in groups:
            row = QHBoxLayout()
            b = _Answer(text, tables)
            b.picked.connect(self.answer_waiting)
            row.addWidget(b)
            row.addStretch(1)
            col.addLayout(row)
            self.answer_buttons.append(b)
        self.col.addWidget(card)

    def answer_waiting(self, tables):
        """Open the merge window on the questions that wait."""
        try:
            from . import open_window

            build = _Waiting(self.backend, self.target, tables, tempfile.mkdtemp(prefix="biruni_merge_"),
                             self.facts.get("name", ""))
            self.child = open_window(self.plugin, tr("Questions that waited"), build, self._apply,
                                     {"background": self.facts.get("background", False)})
            self.child.applied.connect(self._answered)
            applied = self.facts.get("applied")
            if callable(applied):
                self.child.applied.connect(applied)
        except Exception:  # noqa: BLE001
            _log.exception("merge3: the waiting questions could not be opened")
            self.stack.show_error(tr("The questions could not be opened."), False)

    def _answered(self, _result):
        try:
            self.load()
        except RuntimeError:        # this window is gone
            pass

    def _decided(self, qids, choice, _like, _min_move):
        try:
            self.backend.decide(self.target, qids, choice)
        except Exception:  # noqa: BLE001
            _log.exception("merge3: a decision could not be recorded")
            self.stack.show_error(tr("The decision could not be kept."), False)

    def undo_run(self, run_id):
        """Open the merge window on the undo of one run."""
        try:
            from . import open_window

            build = _Build(self.backend, self.target, run_id, tempfile.mkdtemp(prefix="biruni_merge_"),
                           self.facts.get("name", ""))
            self.child = open_window(self.plugin, tr("Undo"), build, self._apply,
                                     {"background": self.facts.get("background", False)})
            applied = self.facts.get("applied")
            if callable(applied):
                self.child.applied.connect(applied)
        except Exception:  # noqa: BLE001
            _log.exception("merge3: the undo could not be opened")
            self.stack.show_error(tr("The run could not be undone."), False)


class _Build:
    """``build(feedback)`` of an undo, run by the window's job."""

    def __init__(self, backend, target, run_id, spool_dir, name):
        self.args = (backend, target, run_id, spool_dir, name)

    def __call__(self, _feedback):
        backend, target, run_id, spool_dir, name = self.args
        return [(name, None, backend.undo_plan(target, run_id, spool_dir))]


class _Answer(QWidget):
    picked = pyqtSignal(object)

    def __init__(self, text, tables, parent=None):
        super().__init__(parent)
        self.tables = tables
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.button = button(text, "Primary", self._press)
        lay.addWidget(self.button)

    def _press(self, _checked=False):
        self.picked.emit(self.tables)


class _Waiting:
    """``build(feedback)`` of the waiting questions, run by the window's job."""

    def __init__(self, backend, target, tables, spool_dir, name):
        self.args = (backend, target, tables, spool_dir, name)

    def __call__(self, _feedback):
        backend, target, tables, spool_dir, name = self.args
        out = []
        for table, road in tables:
            out.append((name if road == "diwan" else _layer_name(table), None,
                        backend.waiting_plan(target, table, road, spool_dir)))
        return out


def _layer_name(layer_id):
    from qgis.core import QgsProject

    layer = QgsProject.instance().mapLayer(layer_id)
    return layer.name() if layer is not None else layer_id


class OutCopies(QWidget):
    """"Copies that are out: n (size)" and, when opened, one line each with "Forget this copy".

    ``set_copies(infos)``: each read by attribute, all but ``id`` optional: ``id, made, to, copy, count, size,
    old``. ``forget(id)`` is emitted; the host asks and removes."""

    forget = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MergeOut")
        self.copies = []
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        self.head = button("", "Secondary", self._toggle)
        self.head.setObjectName("Link")
        self.head.setCheckable(True)
        col.addWidget(self.head)
        self.list = QVBoxLayout()
        self.list.setSpacing(6)
        col.addLayout(self.list)
        self.forget_buttons = []
        self._restyle()

    def _restyle(self):
        from ...ui_kit import tokens as tk

        qss = style.part_qss(tk.ambient(self), "MergeOut")
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)

    def changeEvent(self, event):
        if event.type() == event.Type.PaletteChange and hasattr(self, "forget_buttons"):
            self._restyle()
        super().changeEvent(event)

    def set_copies(self, infos):
        self.copies = list(infos)
        size = sum(getattr(i, "size", 0) or 0 for i in self.copies)
        text = tr("Copies that are out: {n}").format(n=words.count(len(self.copies)))
        if size:
            text = tr("{text} ({size})").format(text=text, size=_size(size))
        self.head.setText(words.directed(text))
        self.setVisible(bool(self.copies))
        self._fill()

    def _toggle(self, _checked=False):
        self._fill()

    def _fill(self):
        clear_layout(self.list)
        self.forget_buttons = []
        if not self.head.isChecked():
            return
        for info in self.copies[:OUT_ROWS]:
            card = QFrame()
            card.setObjectName("Card")
            col = QVBoxLayout(card)
            col.setContentsMargins(10, 8, 10, 8)
            col.setSpacing(2)
            made = words.when(getattr(info, "made", ""))
            to = getattr(info, "to", "")
            col.addWidget(plain(tr("{date}, for {name}").format(date=made, name=words.name(to)) if to else made,
                                "QuestionTitle"))
            if getattr(info, "copy", ""):
                col.addWidget(plain(words.name(info.copy), "QuestionNote"))
            if getattr(info, "count", None) is not None:
                col.addWidget(plain(tr("Features sent: {n}").format(n=words.count(info.count)), "QuestionNote"))
            if getattr(info, "old", False):
                col.addWidget(plain(tr("Out for more than a year."), "QuestionNote"))
            row = QHBoxLayout()
            b = _Forget(info.id)
            b.picked.connect(self.forget)
            row.addWidget(b)
            row.addStretch(1)
            col.addLayout(row)
            widgets.rtl_labels(card)
            self.list.addWidget(card)
            self.forget_buttons.append(b)
        left = len(self.copies) - OUT_ROWS
        if left > 0:
            self.list.addWidget(plain(tr("Older copies not listed: {n}").format(n=words.count(left)), "GroupNote"))


class _Forget(QWidget):
    picked = pyqtSignal(str)

    def __init__(self, ident, parent=None):
        super().__init__(parent)
        self.ident = ident
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.button = button(tr("Forget this copy"), "Secondary", self._press)
        self.button.setObjectName("Choice")
        lay.addWidget(self.button)

    def _press(self, _checked=False):
        self.picked.emit(self.ident)


def _size(n):
    for unit, limit in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= limit:
            return words.fmt.isolate(f"{words.format_number(n / limit, 1)} {unit}")
    return words.fmt.isolate(f"{n} B")


def open_record(plugin, target, apply=None, backend=None, facts=None):
    """-> the record window (kept on the plugin, so it is not collected)."""
    win = RecordWindow(plugin, target, apply, backend, facts)
    keep_one(plugin, "_merge_record_window", win)
    win.show()
    return win
