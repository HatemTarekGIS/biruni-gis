"""Rename Project: the new name, what will change because of it, and the one button that does it."""
import os

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QGridLayout, QLineEdit, QVBoxLayout, QWidget

from .. import project_doctor as doc
from ..i18n import tr
from ..ui_kit.banner import Banner
from ..version import APP_NAME
from . import ask
from .base import KitDialog, button, iso, label, path_text
from ..safe_text import bar_text


def _run(text):
    return f"⁦{text}⁩"


class RenamePanel(QWidget):
    """The content of the window; the doctor shows the same panel as one of its pages. The Primary button is
    ``button``: whoever shows the panel puts it where it belongs. ``renamed(path)`` follows a rename."""

    renamed = pyqtSignal(str)

    def __init__(self, plugin, parent=None):
        super().__init__(parent)
        self.plugin = plugin
        self.setObjectName("PlainBody")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        from ..ui_kit.section import Section

        v.addWidget(Section(tr("Current name")))
        self.cur_name = label("", "Value")
        self.cur_name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.cur_name)
        v.addWidget(Section(tr("New name")))
        self.new_name = QLineEdit()
        self.new_name.textChanged.connect(self._check)
        self.new_name.returnPressed.connect(self.rename)
        v.addWidget(self.new_name)
        self.card = QFrame()
        self.card.setObjectName("Card")
        self.grid = QGridLayout(self.card)
        self.grid.setContentsMargins(12, 10, 12, 10)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        v.addWidget(self.card)
        self.note = Banner("info", "")
        v.addWidget(self.note)
        v.addStretch(1)
        self.button = button(tr("Rename the project"), "Primary", self.rename)
        self.refresh()

    # ---- the project ----------------------------------------------------------------------------------------------
    def _where(self):
        path = QgsProject.instance().fileName()
        stem = os.path.splitext(os.path.basename(path))[0] if path else ""
        root = os.path.dirname(path) if path else ""
        return path, stem, root

    def refresh(self):
        """Read the name of the open project again."""
        path, stem, _root = self._where()
        self.cur_name.setText(iso(stem) if stem else tr("(no project open)"))
        self.new_name.blockSignals(True)
        self.new_name.setText(stem)
        self.new_name.blockSignals(False)
        self.new_name.setEnabled(bool(path))
        self._check()

    def _rows(self, stem, new, root):
        """[(what, old, new)] of the names that change, from the files that are there."""
        out = []
        if os.path.basename(root) == stem:
            out.append((tr("Project folder"), stem, new))
        out.append((tr("Project file"), stem + ".qgz", new + ".qgz"))
        if os.path.exists(os.path.join(root, stem + ".gpkg")):
            out.append((tr("Project database"), stem + ".gpkg", new + ".gpkg"))
        return out

    def problem(self, new):
        """Why ``new`` cannot be the name, or ''. Nothing is touched."""
        path, stem, root = self._where()
        if not path:
            return tr("Save the map as a project first.")
        try:
            doc.check_name(new)
        except doc.RenameError as e:
            return str(e) if new else ""
        if new.lower() == stem.lower():
            return ""       # capitals only: Windows would call it the same file
        clash = os.path.join(os.path.dirname(root), new) if os.path.basename(root) == stem else \
            os.path.join(root, new + ".qgz")
        if os.path.exists(clash):
            return tr("A folder with this name already exists here. Choose another name.")
        return ""

    def _check(self, *_):
        path, stem, root = self._where()
        new = self.new_name.text().strip()
        bad = self.problem(new)
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        if path and new and new != stem and not bad:
            self.card.show()
            for i, (what, old, now) in enumerate(self._rows(stem, new, root)):
                self.grid.addWidget(label(what, "Hint"), i, 0)
                self.grid.addWidget(label(_run(f"{old}  →  {now}"), "Value"), i, 1)
        else:
            self.card.hide()
        if bad:
            self.note.set_kind("danger" if path else "info")
            self.note.set_text(bad)
        else:
            self.note.set_kind("info")
            self.note.set_text(tr("The project closes and opens again under its new name. The history is kept. If a "
                                  "step fails, everything is put back."))
        self.button.setEnabled(bool(path) and bool(new) and new != stem and not bad)

    # ---- the action -----------------------------------------------------------------------------------------------
    def rename(self):
        if not self.button.isEnabled():
            return
        name = self.new_name.text().strip()
        try:
            new = doc.rename_open_project(self.plugin.iface, name)
        except doc.RenameError as e:
            ask.notify(self, "warning", str(e), plugin=self.plugin)
            return
        self.refresh()
        self.plugin.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("The project is now {p}").format(p=path_text(new))))
        self.renamed.emit(new)


class RenameDialog(KitDialog):
    def __init__(self, plugin, parent=None):
        super().__init__(plugin, "BiruniRename", tr("Rename Project"), "cursor-text", "", parent, width=520)
        self.hint(tr("Renames the project folder, the project file and the project database together."))
        self.panel = RenamePanel(plugin)
        self.body.addWidget(self.panel, 1)
        self.panel.renamed.connect(self.accept)
        self.foot(end=[button(tr("Close"), "Secondary", self.reject), self.panel.button])
        self.finish()


def open_dialog(plugin):
    dlg = RenameDialog(plugin)
    dlg.exec()
    return dlg
