"""Project History: the saved copies of the project day by day, and one way back."""
import os
import shutil
import sqlite3

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from .. import i18n
from ..i18n import tr
from ..ui_kit import fmt
from ..ui_kit.banner import Banner
from ..ui_kit.jobs import JobRunner
from ..ui_kit.states import StateStack
from . import ask
from .base import KitDialog, button, iso, label
from .when import clock, day_title, moment_text, size_text

OPEN_DAYS = 3        # the newest days start open; older ones are one click away


def _read_work(args, feedback):
    """Worker: the versions on disk, newest first (plain dicts)."""
    from ..history import list_versions

    return list_versions(args[0])


def _write_work(args, feedback):
    """Worker: make a version by hand, or delete one. Plain data in and out."""
    op = args[0]
    if op == "delete":
        shutil.rmtree(args[1], ignore_errors=True)
        return {"op": op}
    from ..history import make_version

    _op, folder, qgz, gpkg, note = args
    return {"op": op, "path": make_version(folder, qgz, gpkg, note=note, manual=True)}


class HistoryDialog(KitDialog):
    def __init__(self, history):
        super().__init__(getattr(history, "plugin", None), "BiruniHistory", tr("Project History"), "history", "",
                         history.iface.mainWindow(), width=640)
        self.history = history
        self.versions = {}
        self._days = []
        self.resize(660, 560)
        self.hint(tr("Biruni keeps a copy of the project every time it is saved. Choose a moment, then go back "
                     "to it."))
        top = QHBoxLayout()
        from ..ui_kit.section import Section

        top.addWidget(Section(tr("Saved copies")), 1)
        self.keep = button(tr("Save a version now…"), "Secondary", self._save_now)
        top.addWidget(self.keep)
        self.body.addLayout(top)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Saved"), tr("Note"), tr("Size")])
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumHeight(180)
        head = self.tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemSelectionChanged.connect(self._sel)
        self.stack = StateStack()
        self.stack.set_content(self.tree)
        self.stack.act.connect(self._save_now)
        self.stack.retry.connect(self.load)
        self.body.addWidget(self.stack, 1)
        self.total = label("", "Hint")
        self.total.setWordWrap(True)
        self.total.hide()
        self.body.addWidget(self.total)

        self.card = QFrame()
        self.card.setObjectName("Card")
        col = QVBoxLayout(self.card)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(4)
        self.when = label("", "Value")
        self.facts = label("", "Hint")
        col.addWidget(self.when)
        col.addWidget(self.facts)
        self.body.addWidget(self.card)
        self.what = Banner("info", tr("Going back replaces the project with this copy. What you have now is kept as "
                                      "a new copy first, so you can return to it."))
        self.body.addWidget(self.what)

        self.delete_btn = button(tr("Delete"), "Secondary", self._delete)
        self.restore_btn = button(tr("Restore this version"), "Primary", self._restore)
        self.foot(start=[self.delete_btn], end=[button(tr("Close"), "Secondary", self.reject), self.restore_btn])

        self._reader = JobRunner(self, 0)
        self._reader.done.connect(self._loaded)
        self._reader.failed.connect(self._load_failed)
        self._writer = JobRunner(self, 0)
        self._writer.done.connect(self._written)
        self._writer.failed.connect(self._write_failed)
        self._sel()
        self.finish()
        self.load()

    # ---- reading ----------------------------------------------------------------------------------------------
    def load(self):
        from ..project import project_folder

        folder = project_folder()
        self.stack.show_loading(tr("Reading the saved copies…"), False)
        if not folder:
            self._loaded(0, [])
            return
        self._reader.submit(_read_work, (folder,))

    def _loaded(self, _gen, versions):
        self.tree.clear()
        self.versions = {v["path"]: v for v in versions}
        self._days = []
        from ..history import MAX_AUTO_BYTES, summary_line, too_big_text

        size = self._db_size()
        big = [too_big_text()] if size > MAX_AUTO_BYTES else []
        self.total.setText("\n".join(([summary_line("", size, versions)] if versions else []) + big))
        self.total.setVisible(bool(versions or big))
        if not versions:
            self.stack.show_empty("history", tr("No copies yet"),
                                  tr("A copy is kept every time the project is saved."), tr("Save a version now…"))
            self._sel()
            return
        t = self.tokens()
        by_day = {}
        for v in versions:
            by_day.setdefault(v["when"].date(), []).append(v)
        for n, day in enumerate(sorted(by_day, reverse=True)):
            head = QTreeWidgetItem([day_title(day), "", ""])
            head.setTextAlignment(0, self._lead())
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            f = QFont(self.font())
            f.setBold(True)
            head.setFont(0, f)
            head.setForeground(0, QColor(t["brass_text"]))
            self.tree.addTopLevelItem(head)
            head.setFirstColumnSpanned(True)
            self._days.append(head)
            for v in by_day[day]:        # newest first, as list_versions gives them
                note = v.get("note") or (tr("Saved by hand") if v.get("manual") else tr("Automatic"))
                it = QTreeWidgetItem([clock(v["when"]), note, size_text(v["size"])])
                it.setData(0, Qt.ItemDataRole.UserRole, v["path"])
                it.setTextAlignment(0, self._lead())
                it.setTextAlignment(1, self._lead())
                it.setTextAlignment(2, self._lead())
                head.addChild(it)
            head.setExpanded(n < OPEN_DAYS)
        self.stack.show_content()
        self._sel()

    @staticmethod
    def _db_size():
        """The size of the project database, which the space for automatic copies follows."""
        try:
            return os.path.getsize(os.path.splitext(QgsProject.instance().fileName())[0] + ".gpkg")
        except OSError:
            return 0

    @staticmethod
    def _lead():
        """The start edge of the text; item views mirror Qt's leading flag by themselves."""
        return Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignVCenter

    def _load_failed(self, _gen, text):
        self.stack.show_error(tr("The saved copies could not be read: {e}").format(e=text))

    def themed(self, t):
        for head in self._days:
            head.setForeground(0, QColor(t["brass_text"]))

    # ---- the selection ------------------------------------------------------------------------------------------
    def _current(self):
        """The version chosen in the list: its dict, or None."""
        items = self.tree.selectedItems()
        path = items[0].data(0, Qt.ItemDataRole.UserRole) if items else None
        return self.versions.get(path)

    def _sel(self):
        v = self._current()
        self.restore_btn.setEnabled(v is not None)
        self.delete_btn.setEnabled(v is not None)
        self.what.setVisible(v is not None)
        if v is None:
            self.when.setText(tr("Choose a copy from the list."))
            self.facts.setText("")
            self.facts.setVisible(False)
            return
        facts = [tr("Layers: {n}").format(n=fmt.count(len(v.get("tables", [])))), tr("Size: {s}").format(
            s=size_text(v["size"]))]
        if v.get("user"):
            facts.append(tr("Saved by: {u}").format(u=iso(v["user"])))
        self.when.setText(moment_text(v["when"]))
        self.facts.setText(("، " if i18n.is_rtl() else ", ").join(facts))
        self.facts.setVisible(True)

    # ---- the actions --------------------------------------------------------------------------------------------
    def _restore(self):
        v = self._current()
        if v is None:
            return
        when = moment_text(v["when"])
        if not ask.confirm(
                self, tr("Go back to the copy of {when}?").format(when=when),
                tr("What you have now is saved as a new copy first. Then the project closes and opens again as it "
                   "was at that moment. You can return to the present from this same list. Layers with edits that "
                   "are not saved must be saved or discarded first."), tr("Restore this version"), kind="info",
                plugin=self.plugin):
            return
        if self.history.restore(v["path"]):
            self.accept()

    def _delete(self):
        v = self._current()
        if v is None:
            return
        if not ask.confirm(self, tr("Delete this copy?"),
                           tr("Only the copy of {when} is deleted. The project and the other copies stay.").format(
                               when=moment_text(v["when"])), tr("Delete"), kind="warning", plugin=self.plugin):
            return
        self.stack.show_loading(tr("Deleting…"), False)
        self._writer.submit(_write_work, ("delete", v["path"]))

    def _save_now(self):
        text, ok = ask.ask_text(self, tr("Save a version now…"), tr("Note (optional)"), plugin=self.plugin)
        if not ok:
            return
        try:
            plan = self.history.prepare_version()
        except (OSError, sqlite3.Error) as e:
            ask.notify(self, "warning", tr("Could not keep a version of the project: {e}").format(e=e),
                       plugin=self.plugin)
            return
        if plan is None:
            return
        self.stack.show_loading(tr("Saving a copy…"), False)
        self._writer.submit(_write_work, ("save",) + tuple(plan) + (text,))

    def _written(self, _gen, result):
        if result.get("op") == "save":
            self.history.version_kept()
        self.load()

    def _write_failed(self, _gen, text):
        ask.notify(self, "warning", tr("Could not keep a version of the project: {e}").format(e=text),
                   plugin=self.plugin)
        self.load()
