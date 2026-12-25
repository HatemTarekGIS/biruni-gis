"""The two office-file windows (lane C): the export shows the complete content before saving, the import shows what
would change, row by row, and applies only the ticked rows.

Every text of an imported file is shown as plain text, never as markup."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QFileDialog, QHeaderView, QLineEdit, QPlainTextEdit, QTabWidget, QTreeWidget,
                                 QTreeWidgetItem)

from ..i18n import tr
from ..project_ui import ask
from ..project_ui.base import KitDialog, button, label
from ..ui_kit import dialogs, safe
from . import model, office_file, registry, store

EXTENSION = ".json"
_LRI, _FSI, _END = "\u2066", "\u2068", "\u2069"


def _latin(text):
    """A code or a number, kept left to right inside Arabic text."""
    return _LRI + str(text) + _END


def value_text(row, value):
    """A row's value as the user reads it."""
    if value is None:
        return "\u2014"
    if row.kind == model.BOOL:
        return tr("On") if value else tr("Off")
    if row.kind == model.CHOICE:
        for v, shown in row.choice_list():
            if type(v) is type(value) and v == value:
                return _FSI + str(shown) + _END
        return _latin(value)
    if row.kind in (model.CRS_LIST, model.SCALES):
        return _latin(", ".join(value)) if value else tr("(none)")
    if value == "":
        return tr("The engine's choice") if row.kind == model.FONT else tr("(empty)")
    if row.kind in (model.TEXT, model.FONT):
        return _FSI + str(value) + _END
    if isinstance(value, float) and value.is_integer():
        value = int(value)                                   # 12, not 12.0
    text = _latin(value)
    return text + " " + row.unit if row.unit else text


def _table(columns, name):
    tree = QTreeWidget()
    tree.setObjectName(name)
    tree.setColumnCount(len(columns))
    tree.setHeaderLabels(columns)
    tree.setRootIsDecorated(False)
    tree.setWordWrap(True)
    tree.setUniformRowHeights(False)
    tree.setTextElideMode(Qt.TextElideMode.ElideNone)
    tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)    # the names are never cut
    tree.header().setStretchLastSection(True)
    return tree


def _plain(text, name="Hint"):
    lab = label("", name)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setText(text)
    return lab


def _left_out_text(pairs):
    return "\n".join(f"{name}: {why}" for name, why in pairs)


class ExportDialog(KitDialog):
    """The content of the file, then where to save it."""

    def __init__(self, parent=None, plugin=None):
        super().__init__(plugin, "BiruniOfficeExport", tr("Export the office settings"), "file-export",
                         tr("This is everything in the file. No keys, no names of people, no folders."),
                         parent, width=760)
        self.summary = None
        self.saved = None
        self.body.addWidget(label(tr("Office name"), "Value"))
        self.name_edit = QLineEdit(str(registry.row("office.name").store.read().value or ""))
        self.name_edit.setMaxLength(store.TEXT_MAX)
        self.name_edit.textChanged.connect(self._render)
        self.body.addWidget(self.name_edit)
        self.problem = _plain("")
        self.body.addWidget(self.problem)
        self.tabs = QTabWidget()
        self.table = _table([tr("Setting"), tr("Value")], "OfficeExportTable")
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.tabs.addTab(self.table, tr("Settings"))
        self.tabs.addTab(self.raw, tr("The file itself"))
        self.tabs.setMinimumHeight(330)
        self.body.addWidget(self.tabs, 1)
        self.left_out = _plain("")
        self.body.addWidget(self.left_out)
        self.save_button = button(tr("Save the file"), "Primary", self._save)
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), self.save_button])
        self._render()
        self.finish()

    def _render(self, *_):
        try:
            self.summary = office_file.render(self.name_edit.text())
        except ValueError as exc:
            self.summary = None
            self.problem.setText(str(exc))
        else:
            self.problem.setText("")
        self.problem.setVisible(self.summary is None)
        self.save_button.setEnabled(self.summary is not None and self.summary.count > 0)
        self.table.clear()
        self.raw.setPlainText("")
        if self.summary is None:
            return
        import json

        content = json.loads(self.summary.data)
        # the office's name is in the field above; the date and the version are the rest of the file
        for name, shown in ((tr("Date"), _latin(content["made"])), (tr("Biruni version"), _latin(content["biruni"]))):
            self.table.addTopLevelItem(QTreeWidgetItem([name, shown]))
        for row_id, value in content["rows"].items():
            row = registry.row(row_id)
            self.table.addTopLevelItem(QTreeWidgetItem([row.name, value_text(row, value)]))
        self.raw.setPlainText(self.summary.data.decode("utf-8"))
        left = _left_out_text(self.summary.left_out)
        self.left_out.setText(tr("Not in the file:") + "\n" + left if left else "")
        self.left_out.setVisible(bool(left))

    def _ask_path(self):
        path, _f = QFileDialog.getSaveFileName(self, tr("Export the office settings"), "biruni-office" + EXTENSION,
                                               tr("Office settings file") + " (*.json)")
        return path

    def _save(self, _checked=False):
        try:
            if self.summary is None:
                return
            path = self._ask_path()
            if not path or not safe.alive(self):
                return
            if not path.lower().endswith(EXTENSION):
                path += EXTENSION
            office_file.write(path, self.name_edit.text(), self.summary)
        except (OSError, ValueError) as exc:
            store.log("settings: export of the office file", exc)
            ask.notify(self, "danger", tr("The file could not be saved."), plugin=self.plugin)
            return
        self.saved = path
        ask.notify(self, "success", tr("The office file was saved."), plugin=self.plugin)
        self.accept()


class ImportDialog(KitDialog):
    """Before and after, a tick per row; nothing is written until «Apply»."""

    def __init__(self, offer, parent=None, plugin=None):
        super().__init__(plugin, "BiruniOfficeImport", tr("Import office settings"), "file-import",
                         tr("Nothing changes until you press Apply. Undo stays available afterwards."),
                         parent, width=760)
        self.offer = offer
        self.changed = False
        self.result_of_apply = None
        if offer.name or offer.made:
            self.body.addWidget(_plain(tr("From: {name}, made on {date}").format(
                name=_FSI + (offer.name or tr("(no name)")) + _END, date=_latin(offer.made or "\u2014")), "Value"))
        self.same = []                                       # ids whose value is already the file's
        self.table = _table([tr("Setting"), tr("Now on this computer"), tr("In the file")], "OfficeImportTable")
        for row, before, after in office_file.preview(offer):
            item = QTreeWidgetItem([row.name, value_text(row, before), value_text(row, after)])
            item.setData(0, Qt.ItemDataRole.UserRole, row.id)
            if before is not None and store.same(before, after):
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)      # nothing to choose: no tick
                item.setText(2, tr("The same"))
                self.same.append(row.id)
            else:
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Checked)
            self.table.addTopLevelItem(item)
        self.table.setMinimumHeight(320)
        self.table.itemChanged.connect(self._ticked)
        self.body.addWidget(self.table, 1)
        notes = _left_out_text(offer.skipped)
        if offer.unknown:
            notes = "\n".join(filter(None, (notes, tr("{n} settings of a newer version are ignored.").format(
                n=offer.unknown))))
        self.skipped = _plain(tr("Left out:") + "\n" + notes if notes else "")
        self.skipped.setVisible(bool(notes))
        self.body.addWidget(self.skipped)
        self.apply_button = button(tr("Apply"), "Primary", self._apply)
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), self.apply_button])
        self._ticked()
        self.finish()

    def ticked(self):
        items = (self.table.topLevelItem(i) for i in range(self.table.topLevelItemCount()))
        return [it.data(0, Qt.ItemDataRole.UserRole) for it in items if it.checkState(0) == Qt.CheckState.Checked]

    def _ticked(self, *_):
        self.apply_button.setEnabled(bool(self.ticked()) or len(self.same) == self.table.topLevelItemCount() > 0)

    def _apply(self, _checked=False):
        try:
            done = office_file.apply(self.offer, self.ticked() + self.same)
        except Exception as exc:  # noqa: BLE001 - a slot Qt calls
            store.log("settings: import of the office file", exc)
            ask.notify(self, "danger", tr("The settings could not be applied."), plugin=self.plugin)
            return
        self.result_of_apply = done
        self.changed = bool(done.done or done.unchanged)
        if done.failed:
            names = [(registry.row(i).name, why) for i, why in done.failed]
            ask.notify(self, "warning", tr("Some settings could not be changed."), _left_out_text(names),
                       plugin=self.plugin)
        else:
            ask.notify(self, "success", tr("{n} settings were changed.").format(n=len(done.done)),
                       plugin=self.plugin)
        self.accept()


def export_dialog(parent, plugin):
    """Shows the complete content of the file, then saves it."""
    dialogs.run_dialog(ExportDialog(parent, plugin))


def _ask_open(parent):
    path, _f = QFileDialog.getOpenFileName(parent, tr("Import office settings"), "",
                                           tr("Office settings file") + " (*.json)")
    return path


def import_dialog(parent, plugin):
    """Shows what a file would change, row by row, and applies the ticked rows. -> True when something changed"""
    path = _ask_open(parent)
    if not path:
        return False
    try:
        offer = office_file.read(path)
    except ValueError as exc:
        ask.notify(parent, "danger", str(exc), plugin=plugin)
        return False
    if not offer.items:
        ask.notify(parent, "info", tr("This file holds nothing that can be applied here."),
                   _left_out_text(offer.skipped), plugin=plugin)
        return False
    dialog = ImportDialog(offer, parent, plugin)
    dialogs.run_dialog(dialog)
    return dialog.changed
