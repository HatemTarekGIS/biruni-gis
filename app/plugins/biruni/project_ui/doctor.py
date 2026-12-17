"""Project Doctor: what is wrong in the open project, the data that cannot be found, where a file is used, and the
check before a project is packaged."""
import os

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                                 QHeaderView, QLineEdit, QListWidget, QScrollArea, QSizePolicy, QTabWidget,
                                 QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import project_doctor as doc, widgets
from ..i18n import tr
from ..ui_kit import fmt, safe
from ..ui_kit.banner import Banner
from ..ui_kit.chips import Segmented
from ..ui_kit.dialogs import run_dialog
from ..ui_kit.jobs import JobRunner
from ..ui_kit.section import Section
from ..ui_kit.states import StateStack
from .base import Finding, KitDialog, button, iso, label, names_text, path_text
from .rename import RenamePanel


def _project_folder():
    try:
        from ..project import project_folder

        return project_folder()
    except Exception:  # noqa: BLE001 - the doctor also opens with no project
        return None


def _default_folders():
    out = []
    try:
        from ..project import default_location

        pf = _project_folder()
        prj = QgsProject.instance().fileName()
        for f in (pf, os.path.dirname(prj) if prj else None, default_location(),
                  os.path.join(os.path.expanduser("~"), "Documents"), os.path.join(os.path.expanduser("~"), "Desktop")):
            if f and os.path.isdir(f) and f not in out:
                out.append(f)
    except Exception:  # noqa: BLE001
        pass
    for p in doc.recent_project_paths():
        d = os.path.dirname(os.path.dirname(p))
        if d and os.path.isdir(d) and d not in out:
            out.append(d)
    return out[:8]


class FolderList(QWidget):
    """The folders to look in: a list, with Add and Remove beside it."""

    def __init__(self, folders, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.list = QListWidget()
        self.list.setMaximumHeight(92)
        self.list.setMinimumHeight(60)
        self.list.addItems(folders)
        h.addWidget(self.list, 1)
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addWidget(button(tr("Add folder…"), "Secondary", self._add))
        col.addWidget(button(tr("Remove"), "Secondary", self._remove))
        col.addStretch(1)
        h.addLayout(col)

    def _add(self, _checked=False):
        d = QFileDialog.getExistingDirectory(self, tr("Look in this folder too"))
        if d:
            self.list.addItem(d)

    def _remove(self, _checked=False):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def folders(self):
        return [self.list.item(i).text() for i in range(self.list.count())]


# ---- background work (plain data in, plain data out) -----------------------------------------------------------
def _search_work(args, feedback):
    broken, folders = args
    index = doc.build_index(folders, should_stop=feedback.isCanceled)
    return doc.suggest_fixes(broken, folders, index)


def _used_work(args, feedback):
    target, folders, history = args
    return doc.where_used(target, folders, history, should_stop=feedback.isCanceled)


class FixRow(QFrame):
    """A layer that lost its data: where it was, and where its file is now (a choice, or none)."""

    def __init__(self, fix, parent=None):
        super().__init__(parent)
        self.fix = fix
        self.setObjectName("Finding")
        g = QGridLayout(self)
        g.setContentsMargins(4, 8, 4, 8)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        self.title = label(iso(fix["name"]), "FindingTitle")
        g.addWidget(self.title, 0, 0, 1, 3)
        g.addWidget(label(tr("Was at"), "Key", False), 1, 0)
        was = label(path_text(fix["path"]) if fix["path"] else tr("File not found"), "Hint")
        was.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        g.addWidget(was, 1, 1, 1, 2)
        self.combo = None
        self.pick = None
        if "best" in fix:             # a search has been made for this layer
            g.addWidget(label(tr("Found at"), "Key", False), 2, 0)
            self.combo = QComboBox()
            self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.combo.setMinimumContentsLength(18)
            self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            options = ([fix["choice"]] if fix.get("choice") else []) + ([fix["best"]] if fix.get("best") else []) + \
                list(fix.get("alternatives", []))
            seen = []
            for o in options:
                if o and o not in seen:
                    seen.append(o)
                    self.combo.addItem(path_text(o), o)
                    self.combo.setItemData(self.combo.count() - 1, o, Qt.ItemDataRole.ToolTipRole)
            self.combo.addItem(tr("(leave as it is)"), "")
            self.found = bool(seen)
            self.combo.currentIndexChanged.connect(self._changed)
            g.addWidget(self.combo, 2, 1)
            self.pick = button(tr("Choose the file by hand…"), "Secondary", None)
            g.addWidget(self.pick, 2, 2)
        g.setColumnStretch(1, 1)
        widgets.rtl_labels(self)

    def _changed(self, _index):
        data = self.combo.currentData()
        self.fix["choice"] = data or None
        self.fix["skip"] = not data

    def choose(self, path):
        """Use a file picked by hand."""
        self.fix["choice"], self.fix["skip"] = path, False
        self.combo.insertItem(0, path_text(path), path)
        self.combo.setCurrentIndex(0)


class ProjectDoctorDialog(KitDialog):
    TABS = ("overview", "broken", "used", "rename")

    def __init__(self, plugin, tab="overview", parent=None):
        super().__init__(plugin, "BiruniProjectDoctor", tr("Project doctor"), "heart-rate-monitor", "", parent,
                         width=700)
        self.resize(780, 620)
        self.fixes = []
        self._broken = []
        self.seg = Segmented()
        self.seg.set_items([("overview", tr("Overview"), tr("Overview")),
                            ("broken", tr("Missing data"), tr("Broken data paths")),
                            ("used", tr("Where it is used"), tr("Where is this data used?")),
                            ("rename", tr("Rename"), tr("Rename the project"))])
        self.seg.changed.connect(self._segment)
        self.body.addWidget(self.seg)
        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._overview_tab(), tr("Overview"))
        self.tabs.addTab(self._broken_tab(), tr("Broken data paths"))
        self.tabs.addTab(self._used_tab(), tr("Where is this data used?"))
        self.tabs.addTab(self._rename_tab(), tr("Rename the project"))
        self.body.addWidget(self.tabs, 1)
        self.foot(end=[button(tr("Close"), "Secondary", self.reject)])
        self._search = JobRunner(self, 0)
        self._search.done.connect(self._searched)
        self._search.failed.connect(self._search_failed)
        self._finder = JobRunner(self, 0)
        self._finder.done.connect(self._found)
        self._finder.failed.connect(self._find_failed)
        self.go(tab if tab in self.TABS else "overview")
        self.finish()
        self.refresh_overview()
        self.load_broken()

    def go(self, tab):
        self.tabs.setCurrentIndex(self.TABS.index(tab))
        self.seg.set_current(tab)

    def _segment(self, key):
        self.tabs.setCurrentIndex(self.TABS.index(key))

    @staticmethod
    def _scroller(inner):
        scroll = QScrollArea()
        scroll.setObjectName("Plain")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        return scroll

    @staticmethod
    def _page():
        w = QWidget()
        w.setObjectName("PlainBody")
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 8, 0, 0)
        v.setSpacing(10)
        return w, v

    # ---- overview ----------------------------------------------------------------------------------------------
    def _overview_tab(self):
        page, v = self._page()
        self.unsaved = Banner("info", tr("This map is not saved as a project yet."))
        v.addWidget(self.unsaved)
        self.summary = Banner("success", "")
        v.addWidget(self.summary)
        self.found_box = QWidget()
        self.found_box.setObjectName("PlainBody")
        self.found = QVBoxLayout(self.found_box)
        self.found.setContentsMargins(0, 0, 0, 0)
        self.found.setSpacing(0)
        v.addWidget(self._scroller(self.found_box), 1)
        self.relative = QCheckBox(tr("Store data paths relative to the project (the folder can be moved or "
                                     "copied to another computer)"))
        self.relative.toggled.connect(self._relative)
        v.addWidget(self.relative)
        row = QHBoxLayout()
        row.addWidget(button(tr("Before packaging…"), "Secondary", self._open_package_health))
        row.addStretch(1)
        row.addWidget(button(tr("Check again"), "Primary", self.refresh_overview))
        v.addLayout(row)
        return page

    def _relative(self, on):
        doc.set_relative_paths(on)

    def refresh_overview(self, *_):
        rep = doc.health_report(project_folder=_project_folder())
        self.relative.blockSignals(True)
        self.relative.setChecked(rep["relative"])
        self.relative.blockSignals(False)
        self.unsaved.setVisible(not QgsProject.instance().fileName())

        rows = [
            _row("broken", rep["broken"], tr("Every layer finds its data."), tr("{n} layers cannot find their data"),
                tr("Fix broken paths…")),
            _row("no_crs", rep["no_crs"], tr("Every layer has a coordinate system."),
                tr("{n} layers have no coordinate system")),
            _row("temporary", rep["temporary"], tr("No temporary layers."),
                tr("{n} temporary layers will be lost when Biruni closes"),
                tr("Save temporary layers into the project")),
            _row("outside", rep["outside"], tr("All data is inside the project folder."),
                tr("{n} layers are stored outside the project folder"), tr("Copy all data into the project folder")),
            _row("web", rep["web_services"], tr("No online / database layers."),
                tr("{n} web or database layers need a live connection")),
            _row("fonts", rep["fonts"], tr("Only standard fonts are used."),
                tr("{n} non-standard fonts may not be installed on another computer")),
            _row("svgs", rep["svgs"], tr("No external SVG symbols or pictures."),
                tr("{n} external SVG files will not travel unless embedded")),
            _row("big", rep["big"], tr("No very large layers."), tr("{n} very large layers may make the map slow")),
        ]
        if rep.get("code"):
            rows.append((0, Finding("code", "warn", tr("This project contains code ({what}). Biruni does not run it "
                                                       "unless you trust the project.").format(
                what=doc.code_summary(rep["code"])), tip=tr("Attention"))))
        else:
            rows.append((1, Finding("code", "ok", tr("No code inside the project."), bold=False, tip=tr("No problem"))))
        while self.found.count():
            w = self.found.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        problems = [r for first, r in rows if first == 0]
        for _first, r in sorted(rows, key=_by_first):
            r.activated.connect(self._act)
            self.found.addWidget(r)
        self.found.addStretch(1)
        if problems:
            self.summary.set_kind("warning")
            self.summary.set_text(tr("Needs attention: {n}").format(n=fmt.count(len(problems))))
        else:
            self.summary.set_kind("success")
            self.summary.set_text(tr("No problems were found in this project."))

    def _act(self, key):
        if key == "broken":
            self.go("broken")
        elif key == "temporary":
            self.plugin.project.store_temporary_layers()
            self.refresh_overview()
        elif key == "outside":
            self.plugin.project.consolidate()
            self.refresh_overview()

    def _open_package_health(self, _checked=False):
        dlg = PackageHealthDialog(self.plugin, folder=_project_folder(), parent=self)
        if run_dialog(dlg) == QDialog.DialogCode.Accepted:
            if self.plugin is not None and getattr(self.plugin, "project", None) is not None:
                self.plugin.project.package()

    def overview_text(self):
        """What the overview says, row by row (the tests and a screen reader read this)."""
        parts = [self.summary.text()]
        for i in range(self.found.count()):
            w = self.found.itemAt(i).widget()
            if isinstance(w, Finding):
                parts.append(w.text())
        return "\n".join(parts)

    # ---- the data that cannot be found -----------------------------------------------------------------------------
    def _broken_tab(self):
        page, v = self._page()
        v.addWidget(label(tr("Biruni looks for the missing files by name in these folders:"), "Hint"))
        self.br_folders = FolderList(_default_folders())
        v.addWidget(self.br_folders)
        self.br_stack = StateStack()
        self.br_stack.cancel.connect(self._cancel_search)
        self.br_stack.retry.connect(self.search_broken)
        self.br_box = QWidget()
        self.br_box.setObjectName("PlainBody")
        self.br_rows = QVBoxLayout(self.br_box)
        self.br_rows.setContentsMargins(0, 0, 0, 0)
        self.br_rows.setSpacing(0)
        self.br_stack.set_content(self._scroller(self.br_box))
        v.addWidget(self.br_stack, 1)
        self.br_note = label("", "Hint")
        v.addWidget(self.br_note)
        row = QHBoxLayout()
        self.br_again = button(tr("Search"), "Secondary", self.search_broken)
        row.addWidget(self.br_again)
        row.addStretch(1)
        self.br_search = button(tr("Search for the missing files"), "Primary", self.search_broken)
        self.fix_btn = button(tr("Fix all"), "Primary", self._fix_all)
        row.addWidget(self.br_search)
        row.addWidget(self.fix_btn)
        v.addLayout(row)
        return page

    def load_broken(self):
        """The layers that lost their data, as they are now; nothing is searched yet."""
        self._broken = [{k: b[k] for k in ("id", "name", "path", "provider")} for b in doc.broken_layers()]
        self.fixes = []
        self._fill_broken()

    def _fill_broken(self):
        while self.br_rows.count():
            w = self.br_rows.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        searched = bool(self.fixes)
        items = self.fixes if searched else self._broken
        if not items:
            self.br_stack.show_empty("check", tr("Every layer finds its data."), "")
            self.br_note.setText("")
        else:
            for it in items:
                r = FixRow(it)
                if r.pick is not None:
                    r.pick.clicked.connect(self._pick_file)
                self.br_rows.addWidget(r)
            self.br_rows.addStretch(1)
            self.br_stack.show_content()
            if searched:
                n = sum(1 for f in self.fixes if f.get("best") or f.get("choice"))
                self.br_note.setText(tr("Found {f} of {n} missing files.").format(f=fmt.count(n),
                                                                                    n=fmt.count(len(self.fixes))))
            else:
                self.br_note.setText("")
        self.br_search.setVisible(bool(items) and not searched)
        self.br_again.setVisible(searched)
        self.fix_btn.setVisible(searched)
        widgets_fix = [f for f in self.fixes if f.get("best") or f.get("choice")]
        self.fix_btn.setEnabled(bool(widgets_fix))

    def search_broken(self, _checked=False):
        broken = self._broken or [{k: b[k] for k in ("id", "name", "path", "provider")} for b in doc.broken_layers()]
        if not broken:
            self.load_broken()
            return
        self._broken = broken
        self.br_stack.show_loading(tr("Looking for the missing files…"))
        self._search.submit(_search_work, (broken, self.br_folders.folders()), layer_ids=[b["id"] for b in broken])

    def _cancel_search(self):
        self._search.cancel()
        self._fill_broken()

    def _searched(self, _gen, fixes):
        self.fixes = fixes
        self._fill_broken()

    def _search_failed(self, _gen, text):
        self.br_stack.show_error(tr("The search could not be finished: {e}").format(e=text))

    def _pick_file(self, _checked=False):
        row = self.sender().parent()
        while row is not None and not isinstance(row, FixRow):
            row = row.parent()
        if row is None:
            return
        f = row.fix
        path, _ = QFileDialog.getOpenFileName(self, tr("Where is {n} now?").format(n=f["name"]),
                                              os.path.dirname(f["path"]))
        if path:
            row.choose(path)
            self.fix_btn.setEnabled(True)

    def _fix_all(self, _checked=False):
        todo = []
        for f in self.fixes:
            lyr = safe.layer(f["id"])
            if lyr is not None and not f.get("skip") and (f.get("choice") or f.get("best")):
                todo.append(dict(f, layer=lyr))
        fixed, failed = doc.fix_all(todo)
        del todo
        msg = tr("{n} layers fixed.").format(n=fmt.count(len(fixed)))
        if failed:
            msg += " " + tr("These still do not load: {l}").format(l=names_text(failed, 99))
        self.plugin.iface.mapCanvas().refreshAllLayers()
        if fixed:
            QgsProject.instance().setDirty(True)
        self.load_broken()
        self.br_note.setText(msg)
        self.refresh_overview()

    # ---- where a file is used --------------------------------------------------------------------------------------
    def _used_tab(self):
        page, v = self._page()
        v.addWidget(Section(tr("Data")))
        row = QHBoxLayout()
        self.used_target = QLineEdit()
        self.used_target.setPlaceholderText(tr("A data file, or a folder / .gdb"))
        self.used_target.returnPressed.connect(self.search_used)
        row.addWidget(self.used_target, 1)
        row.addWidget(button(tr("File…"), "Secondary", self._pick_file_target))
        row.addWidget(button(tr("Folder…"), "Secondary", self._pick_folder_target))
        v.addLayout(row)
        v.addWidget(Section(tr("Look for projects in these folders:")))
        self.used_folders = FolderList(_default_folders())
        v.addWidget(self.used_folders)
        self.used_history = QCheckBox(tr("Also look in old versions of projects (history)"))
        v.addWidget(self.used_history)
        self.used_tree = QTreeWidget()
        self.used_tree.setHeaderLabels([tr("Project"), tr("Layer"), tr("Data source")])
        self.used_tree.setRootIsDecorated(False)
        self.used_tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.used_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.used_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.used_tree.itemDoubleClicked.connect(self._open_hit)
        self.used_stack = StateStack()
        self.used_stack.cancel.connect(self._cancel_used)
        self.used_stack.set_content(self.used_tree)
        v.addWidget(self.used_stack, 1)
        self.used_note = label("", "Hint")
        v.addWidget(self.used_note)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button(tr("Search"), "Primary", self.search_used))
        v.addLayout(row)
        try:
            lyr = self.plugin.iface.activeLayer()
            if lyr is not None:
                self.used_target.setText(doc.source_path(lyr))
        except Exception:  # noqa: BLE001
            pass
        return page

    def _pick_file_target(self, _checked=False):
        p, _ = QFileDialog.getOpenFileName(self, tr("Choose the data file"), self.used_target.text())
        if p:
            self.used_target.setText(p)

    def _pick_folder_target(self, _checked=False):
        p = QFileDialog.getExistingDirectory(self, tr("Choose the folder"), self.used_target.text())
        if p:
            self.used_target.setText(p)

    def search_used(self, _checked=False):
        target = self.used_target.text().strip()
        if not target:
            return
        self.used_stack.show_loading(tr("Looking in the projects…"))
        self._finder.submit(_used_work, (target, self.used_folders.folders(), self.used_history.isChecked()))

    def _cancel_used(self):
        self._finder.cancel()
        self.used_stack.show_content()

    def _found(self, _gen, hits):
        self.used_tree.clear()
        by_project = {}
        for h in hits:
            by_project.setdefault(h["project"], []).append(h)
        for project, items in by_project.items():
            top = QTreeWidgetItem([path_text(project), "", ""])
            top.setData(0, Qt.ItemDataRole.UserRole, project)
            top.setToolTip(0, project)
            self.used_tree.addTopLevelItem(top)
            top.setFirstColumnSpanned(True)
            top.setTextAlignment(0, Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignVCenter)
            for h in items:
                child = QTreeWidgetItem(["", iso(h["layer"]), path_text(h["source"])])
                child.setToolTip(2, h["source"])
                top.addChild(child)
            top.setExpanded(True)
        self.used_stack.show_content()
        self.used_note.setText(tr("Used by {l} layers in {p} projects.").format(
            l=fmt.count(len(hits)), p=fmt.count(len(by_project))) if hits
            else tr("No project in these folders uses this data."))

    def _find_failed(self, _gen, text):
        self.used_stack.show_content()
        self.used_note.setText(tr("The search could not be finished: {e}").format(e=text))

    def _open_hit(self, item, _col):
        path = (item.parent() or item).data(0, Qt.ItemDataRole.UserRole)
        if path and os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    # ---- rename ----------------------------------------------------------------------------------------------------
    def _rename_tab(self):
        page, v = self._page()
        v.addWidget(label(tr("Renames the project folder, the project file and the project database together."),
                          "Hint"))
        self.rename = RenamePanel(self.plugin)
        self.rename.renamed.connect(self.refresh_overview)
        v.addWidget(self.rename, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.rename.button)
        v.addLayout(row)
        return page


def _by_first(item):
    return item[0]


def _row(key, names, ok, problem, action=""):
    """(0, a warning row) when there are ``names`` to name, else (1, a quiet row that says all is well)."""
    if not names:
        return (1, Finding(key, "ok", ok, bold=False, tip=tr("No problem")))
    return (0, Finding(key, "warn", problem.format(n=fmt.count(len(names))), names_text(names), action,
                       tip=tr("Attention")))


# ---- before packaging ------------------------------------------------------------------------------------------------
def _fill_travel_tree(tree, health):
    tree.clear()
    groups = [
        (tr("Web and database services ({n})"),
         [(w["name"], tr("Provider: {p}. Needs a live connection.").format(p=w["provider"]))
          for w in health.get("web_services", [])]),
        (tr("Files outside the project folder ({n})"),
         [(f["name"], (tr("Will be copied into the ZIP: {p}") if f.get("will_copy")
                       else tr("Cannot be copied into the ZIP: {p}")).format(p=path_text(f["path"])))
          for f in health.get("files_outside", [])]),
        (tr("Missing data sources ({n})"),
         [(b["name"], path_text(b["path"]) if b["path"] else tr("File not found")) for b in health.get("broken", [])]),
        (tr("Non-standard fonts ({n})"),
         [(f["font"], tr("Used in: {w}").format(w=", ".join(f["where"]))) for f in health.get("fonts", [])]),
        (tr("External SVG files ({n})"),
         [(os.path.basename(s["path"]),
           (tr("Missing file. Used in {w}: {p}") if s.get("missing")
            else tr("Used in {w} (embed or copy into project): {p}")).format(w=s["where"], p=path_text(s["path"])))
          for s in health.get("svgs", [])]),
    ]
    for title_tpl, entries in groups:
        if not entries:
            continue
        top = QTreeWidgetItem([title_tpl.format(n=fmt.count(len(entries))), ""])
        for name, detail in entries:
            QTreeWidgetItem(top, [iso(name), detail])
        tree.addTopLevelItem(top)
        top.setFirstColumnSpanned(True)
        top.setExpanded(True)
    tree.resizeColumnToContents(0)


def _travel_summary(health):
    if not health.get("has_issues"):
        return tr("Everything in this project is ready to travel in a ZIP package.")
    total = (len(health.get("web_services", [])) + len(health.get("files_outside", []))
             + len(health.get("broken", [])) + len(health.get("fonts", [])) + len(health.get("svgs", [])))
    return tr("{n} item(s) will not travel or need attention before packaging.").format(n=fmt.count(total))


class PackageHealthDialog(KitDialog):
    """The check shown before a project ZIP is written: what will not travel."""

    def __init__(self, plugin=None, folder=None, parent=None, health=None):
        win = parent
        super().__init__(plugin, "BiruniPackageHealth", tr("Project Health Before Packaging"), "file-zip", "", win,
                         width=640)
        self.health = health if health is not None else doc.travel_health(project_folder=folder)
        self.resize(740, 520)
        self.hint(tr("Review what will not travel in the ZIP (web services, files outside the project folder, missing "
                     "data, non-standard fonts and external SVG files) before writing the archive."))
        self.summary = Banner("warning" if self.health.get("has_issues") else "success", _travel_summary(self.health))
        self.body.addWidget(self.summary)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Item"), tr("Detail")])
        self.tree.setRootIsDecorated(False)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        _fill_travel_tree(self.tree, self.health)
        self.body.addWidget(self.tree, 1)
        self.proceed = button(tr("Continue to Package…"), "Primary", self.accept)
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), self.proceed])
        self.finish()


def open_dialog(plugin, tab="overview"):
    """Rename Project is its own small window; every other tab is the doctor."""
    if tab == "rename":
        from .rename import RenameDialog

        dlg = RenameDialog(plugin)
    else:
        dlg = ProjectDoctorDialog(plugin, tab)
    dlg.exec()
    return dlg
