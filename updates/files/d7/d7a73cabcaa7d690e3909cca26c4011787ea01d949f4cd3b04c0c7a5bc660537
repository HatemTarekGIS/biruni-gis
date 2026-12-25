"""«What you changed», reset of a page or of all, and its restore point (lane A).

The restore point and the reset itself are the office file's (``office_file.reset`` and ``undo_last``), so that an
import and a reset share one level of undo. Only rows of the registry are ever touched: never a key that is not a
row."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QCheckBox, QHeaderView, QTreeWidget, QTreeWidgetItem

from ..i18n import tr
from ..project_ui.base import KitDialog, button
from . import model, office_file, office_ui, project_rows, registry


def rows_changed(scope=model.PC, among=None):
    """The rows the user changed, in the order of the pages. ``among``: only these."""
    out = []
    for row in (registry.rows() if among is None else among):
        if row.scope != scope or row.store is None or not row.is_available():
            continue
        if row.store.changed() and row.store.default() is not None:
            out.append(row)
    if scope == model.PROJECT and project_rows.lock_reason():
        return []
    return out


def count():
    return len(rows_changed())


def reset(rows):
    """These rows back to their defaults, after a restore point. -> how many changed"""
    return office_file.reset(rows) if rows else 0


def undo():
    return office_file.undo_last()


def can_undo():
    return office_file.can_undo()


class ResetDialog(KitDialog):
    """What a reset will change, before it changes it."""

    def __init__(self, plugin, rows, project_rows_=(), parent=None):
        super().__init__(plugin, "BiruniSettingsReset", tr("Reset to the defaults"), "arrow-back-up",
                         tr("These settings will change. Nothing else is touched, and you can undo this."), parent,
                         width=640)
        self.program = list(rows)
        self.project = list(project_rows_)
        self.table = QTreeWidget()
        self.table.setColumnCount(3)
        self.table.setHeaderLabels([tr("Setting"), tr("Now"), tr("After")])
        self.table.setRootIsDecorated(False)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(260)
        self.body.addWidget(self.table, 1)
        self.with_project = None
        if self.project:
            self.with_project = QCheckBox(tr("Also this project's settings"))
            self.with_project.toggled.connect(self._fill)
            self.body.addWidget(self.with_project)
        self.ok = button(tr("Reset"), "Primary", self.accept)
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), self.ok])
        self._fill()
        self.finish()

    def chosen(self):
        extra = self.project if self.with_project is not None and self.with_project.isChecked() else []
        return self.program + extra

    def _fill(self, *_):
        self.table.clear()
        for row in self.chosen():
            read = row.store.read()
            now = office_ui.value_text(row, read.value) if read.ok else tr("(not understood)")
            self.table.addTopLevelItem(QTreeWidgetItem(
                [row.name, now, office_ui.value_text(row, row.store.default())]))
        self.ok.setEnabled(bool(self.chosen()))
