"""New project, and Save a temporary map as a project folder: a name, a place, and what Biruni will make there."""
import os

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtWidgets import QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit

from .. import icons
from ..i18n import tr
from ..ui_kit.banner import Banner
from ..ui_kit.chips import Segmented
from .base import KitDialog, N, button, iso, label, path_text

# what a project folder holds: (icon, what it is called, what it is for)
PARTS = (("file", "{name}.qgz", N("The map and its settings")),
         ("database", "{name}.gpkg", N("New layers are saved here")),
         ("folder", "data", N("Files copied into the project")),
         ("folder", "outputs", N("Results of tools")),
         ("folder", "exports", N("Maps, PDFs and images")))


def _p():
    from .. import project

    return project


class ProjectDialog(KitDialog):
    """``ProjectDialog(parent, save_mode, template, plugin)``; ``name()``, ``location()``, ``template()`` after exec."""

    def __init__(self, parent, save_mode=False, template="blank", plugin=None):
        p = _p()
        super().__init__(plugin, "BiruniNewProject", tr("Save as project") if save_mode else tr("New project"),
                         "folder-plus", "", parent, width=560)
        self._save_mode = save_mode
        self.hint(tr("A project is one folder. It keeps the map and all of its data together, so it can be copied or "
                     "sent as it is."))
        self.section(tr("Name"))
        title = p.safe_name(QgsProject.instance().title()) if save_mode else ""   # a new project is not the open one again
        self.name_edit = QLineEdit(p.free_name(p.default_location(), title or tr("My project")))
        self.name_edit.selectAll()
        self.body.addWidget(self.name_edit)
        self.saved_as = label("", "Hint")
        self.body.addWidget(self.saved_as)
        self.section(tr("Location"))
        row = QHBoxLayout()
        self.loc_edit = QLineEdit(p.default_location())
        row.addWidget(self.loc_edit, 1)
        row.addWidget(button(tr("Browse…"), "Secondary", self._browse))
        self.body.addLayout(row)
        self.card = QFrame()
        self.card.setObjectName("Card")
        grid = QGridLayout(self.card)
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.target = label("", "Value")
        self.target.setWordWrap(True)
        self.target.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(label(tr("Biruni will make this folder"), "Hint"), 0, 0, 1, 3)
        grid.addWidget(self.target, 1, 0, 1, 3)
        self._pics, self._names = [], []
        for i, (pic, name, why) in enumerate(PARTS, start=2):
            mark = QLabel()
            mark.setFixedSize(20, 20)
            self._pics.append((mark, pic))
            nm = QLabel()
            nm.setObjectName("Value")
            self._names.append((nm, name))
            grid.addWidget(mark, i, 0)
            grid.addWidget(nm, i, 1)
            grid.addWidget(label(tr(why), "Hint"), i, 2)
        grid.setColumnStretch(2, 1)
        self.body.addWidget(self.card)
        self.seg = Segmented()
        if not save_mode:
            self.section(tr("Start from"))
            self.seg.set_items([("blank", tr("Blank map")),
                                ("world", tr("World basemap"), tr("Map with a world basemap (OpenStreetMap)"))])
            self.seg.set_current("world" if template == "world" else "blank")
            self.body.addWidget(self.seg)
        self.note = Banner("warning", "")
        self.body.addWidget(self.note)
        self.ok = button(tr("Save project") if save_mode else tr("Create project"), "Primary", self.accept)
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), self.ok])
        self.name_edit.textChanged.connect(self._update)
        self.loc_edit.textChanged.connect(self._update)
        self._shown = None
        self._update()
        self.finish()

    # ---- the window ---------------------------------------------------------------------------------------------
    def themed(self, t):
        for mark, pic in self._pics:
            mark.setPixmap(icons.icon(pic, t["icon"]).pixmap(QSize(18, 18), self.devicePixelRatioF()))

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, tr("Location"), self.loc_edit.text())
        if d:
            self.loc_edit.setText(os.path.normpath(d))

    def _update(self, *_):
        p = _p()
        name, loc = self.name(), self.location()
        typed = self.name_edit.text().strip()
        ok = bool(name) and bool(loc)
        target = os.path.join(loc, name) if ok else ""
        exists = ok and os.path.exists(target) and (not os.path.isdir(target) or bool(p._entries(target)))
        self.ok.setEnabled(ok and not exists)
        changed = bool(typed) and name != typed
        self.saved_as.setText(tr("The name will be saved as: {n}").format(n=iso(name)) if changed and name else "")
        self.saved_as.setVisible(bool(self.saved_as.text()))
        self.target.setText(path_text(target) if ok else "…")
        for lab, pattern in self._names:
            lab.setText(f"⁦{pattern.format(name=name or '…')}⁩")
        state = "ok" if ok and not exists else ("exists" if exists else "empty")
        if state == "exists":
            self.note.set_kind("warning")
            self.note.set_text(tr("A folder with this name already exists here. Choose another name."))
        elif state == "empty":
            self.note.set_kind("info")
            self.note.set_text(tr("Enter a name and a location."))
        self.note.setVisible(state != "ok")
        key = (state, self.target.text())
        if key != self._shown:
            self._shown = key
            if self.isVisible():
                self.fit()

    def name(self):
        return _p().safe_name(self.name_edit.text())

    def location(self):
        return self.loc_edit.text().strip()

    def template(self):
        return "world" if not self._save_mode and self.seg.current() == "world" else "blank"
