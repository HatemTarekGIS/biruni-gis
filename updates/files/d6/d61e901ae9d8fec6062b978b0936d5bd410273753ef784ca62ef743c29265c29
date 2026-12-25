"""Lazy application menus with native Qt navigation and deferred dispatch."""
from qgis.core import Qgis, QgsMessageLog, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QMenu

from .. import icons
from ..commands import CATALOG
from ..i18n import tr
from . import plate
from .hook import screen_height
from .host import host_for
from .keys import mnemonic, shortcut
from .spec import Row
from .specs.app_file import file_spec
from .specs.app_ribbon import ribbon_spec

try:
    from ..command_needs import needs_for
except ModuleNotFoundError:  # P2 can be installed before the optional catalogue-wide P3 table.
    def needs_for(cid):
        return {"wrong_place": ("vector",), "ground_grid": ("vector",), "ortho_tiles": ("raster",),
                "project_folder": ("saved_project",), "history_versions": ("saved_project",),
                "package": ("saved_project",), "consolidate": ("saved_project", "layers_any")}.get(cid, ())


SHORTCUTS = {"save": "BiruniSave", "new_project": "BiruniNew"}
FILL_NAMES = {"fill_workbench_menu": "workspace", "fill_theme_menu": "theme",
              "fill_language_menu": "language", "fill_help_menu": "help", "fill_all_menus": "all"}


def glyph(name, tokens):
    return icons.icon(name, tokens["icon"], tokens["icon_disabled"]) if name else QIcon()


def live(plugin, row):
    cmd = CATALOG.get(row.cid)
    name = row.native or (cmd.action if cmd else None) or SHORTCUTS.get(row.cid)
    return plugin.runner.qaction(name) if name else None


class NativeFlyout(QMenu):
    """Mirror availability without keeping the source menu or changing its title."""

    def __init__(self, parent, source, host):
        super().__init__(parent)
        self.source_name = source.objectName()
        self.available = source.menuAction().isEnabled()
        source.menuAction().changed.connect(self.source_changed)
        source.destroyed.connect(self.source_gone)
        self.aboutToShow.connect(host.refresh_native)

    def source_changed(self):
        self.available = self.sender().isEnabled()

    def source_gone(self):
        self.available = False


def requirement(cid):
    """Native actions decide their own state. Check inputs for application commands."""
    project = QgsProject.instance()
    for need in needs_for(cid):
        if need == "saved_project" and (not project.fileName() or project.projectStorage()):
            # This fix can create the folder itself. Keep it usable on a temporary map.
            if cid != "store_temporary":
                return tr("Save the project first.")
        if need == "layers_any" and not project.count():
            return tr("no layers")
        if need in ("vector", "raster"):
            kind = QgsVectorLayer if need == "vector" else QgsRasterLayer
            if not any(isinstance(layer, kind) and layer.isValid() for layer in project.mapLayers().values()):
                return tr("Needs a vector layer") if need == "vector" else tr("Needs a raster layer")
    if cid == "store_temporary" and not any(layer.providerType() == "memory" for layer in project.mapLayers().values()):
        return tr("There are no temporary layers.")
    return ""


def update(action, plugin, used, plain=False):
    row = action.menu_row
    cmd = CATALOG.get(row.cid)
    qa = live(plugin, row)
    label = row.text or tr(cmd.label).replace("\n", " ")
    reason = row.reason
    checked = row.checked
    if qa is not None:
        if qa.isCheckable():
            checked = qa.isChecked()
        if not qa.isEnabled() or not qa.isVisible():
            reason = tr("Needs a vector layer") if row.cid.startswith("select") else qa.statusTip() or tr("Unavailable")
    elif row.native or (cmd and not plugin.runner.available(cmd)):
        reason = tr("Unavailable")
    elif cmd and not reason:
        reason = requirement(cmd.id)
    if row.submenu and not action.menu().available:
        reason = tr("Unavailable")
    text = label if plain else mnemonic(label, used)
    if reason and reason != label and not plain:
        text += "  ·  " + reason
    action.setText(text + ("" if plain else shortcut(qa)))
    action.setToolTip(reason or row.tip or label)
    action.setEnabled(not reason)
    action.setCheckable(checked is not None)
    action.setChecked(bool(checked))


def add_row(menu, host, key, row, tokens, used, plain=False):
    cmd = CATALOG.get(row.cid)
    qa = live(host.plugin, row)
    if row.native and qa is None:
        return None
    if row.submenu:
        source = host.plugin.mw.findChild(QMenu, row.submenu)
        if source is None:
            return None
    icon = row.icon or (cmd.icon if cmd else "")
    if row.children or row.submenu:
        child = NativeFlyout(menu, source, host) if row.submenu else QMenu(menu)
        menu.addMenu(child)
        action = child.menuAction()
        child.title_action = action  # Retain Python metadata on the Qt-owned action.
        if row.children:
            add_rows(child, host, key, row.children, tokens, set(), plain)
    else:
        action = menu.addAction("")
        action.triggered.connect(host._on_triggered)
    action.setIcon(glyph(icon, tokens))
    action.setData((key, row.key))
    # A native popup can lose its Python wrappers between the provider signal and exec().
    if key in ("canvas", "table"):
        action.setProperty("biruniMenuRow", row)
    action.menu_row = row
    update(action, host.plugin, used, plain)
    return action


def add_rows(menu, host, key, rows, tokens, used, plain=False, title=""):
    page = 19 if len(rows) > 20 else len(rows)
    for row in rows[:page]:
        action = add_row(menu, host, key, row, tokens, used, plain)
        if action is not None and title:
            action.setWhatsThis(title + " · " + action.toolTip())
            action.setProperty("accessibleDescription", title + " · " + action.toolTip())
            title = ""
    if page < len(rows):
        more = Row("more", tr("More"), "dots-circle-horizontal", children=rows[page:])
        add_row(menu, host, key, more, tokens, used, plain)


def populate(menu, host, key, spec, plain=False):
    t = plate.colours(host.plugin.theme)
    if not plain:
        plate.style(menu, t)
    menu.setToolTipsVisible(True)
    if spec.header and not plain:
        name = spec.header.glyph
        if name not in host.glyphs:
            host.glyphs[name] = icons.icon(name, t["accent"]).pixmap(18, 18)
        pixmap = host.glyphs[name]
        plate.header(menu, spec.header, t, spec.compact, {name: pixmap})
    if key == "all":
        for action in host.plugin.mw.menuBar().actions():
            if action.menu() is not None:
                menu.addAction(action)
        menu.addSeparator()
    used = set()
    for index, section in enumerate(spec.sections):
        if section.folded:
            row = Row(section.title, section.title, section.icon, children=section.rows)
            add_row(menu, host, key, row, t, used, plain)
            continue
        if section.title and not plain:
            plate.heading(menu, section.title, t, section.problem)
        elif index:
            menu.addSeparator()
        add_rows(menu, host, key, section.rows, t, used, plain, section.title)


def fill_plain(plugin, menu, key):
    if menu.isVisible():
        return
    host = host_for(plugin)
    populate(menu, host, key, ribbon_spec(plugin, key), True)


def refresh(menu, plugin):
    used = set()
    for action in menu.actions():
        if hasattr(action, "menu_row"):
            update(action, plugin, used)
            if action.menu() and action.menu_row.children:
                refresh(action.menu(), plugin)


class BuiltMenu(QMenu):
    def __init__(self, plugin, key, parent):
        super().__init__(parent)
        self.host = host_for(plugin)
        self.key = key
        self.signature = None
        self.failures = 0
        self.aboutToShow.connect(self.prepare)

    def reset_hidden(self):
        if self.isVisible():
            return
        for action in self.actions():
            child = action.menu()
            if child is not None and child.parent() is self:
                self.removeAction(action)
                child.deleteLater()
        self.clear()
        self.setAccessibleName("")
        self.setStyleSheet("")

    def prepare(self):
        if self.isVisible() or self.host.closed or any(m.isVisible() for m in self.findChildren(QMenu)):
            return
        p = self.host.plugin
        try:
            if self.key.startswith("share_"):        # the arrow of a door: what runs, the purposes, the old commands
                from .. import sharing_ui

                self.reset_hidden()
                plate.style(self, plate.colours(p.theme))
                sharing_ui.old_menu(p, self.key[len("share_"):], self)
                return
            if self.failures >= 3:
                self._fallback_fill()
                return
            if self.key == "map_stops":
                from ..stops.gallery import fill_menu
                if self.signature != self.host.generation:
                    self.reset_hidden()
                    plate.style(self, plate.colours(p.theme))
                    self.gallery = fill_menu(p, self)
                    self.signature = self.host.generation
                else:
                    self.gallery.refresh()
                    self.gallery.refresh_actions()
                return
            spec = file_spec(p, min(768, screen_height())) if self.key == "file" else ribbon_spec(p, self.key)
            signature = (self.host.generation, spec)
            if self.key == "all":
                signature += (tuple(id(a) for a in p.mw.menuBar().actions() if a.menu()),)
            if self.signature == signature:
                refresh(self, p)
                return
            self.reset_hidden()
            populate(self, self.host, self.key, spec)
            self.signature = signature
        except Exception as error:
            self.failures += 1
            QgsMessageLog.logMessage(f"{self.key}: {error!r}", "Biruni", Qgis.MessageLevel.Warning)
            try:
                self._fallback_fill()
            except Exception as fallback_error:
                QgsMessageLog.logMessage(str(fallback_error), "Biruni", Qgis.MessageLevel.Warning)

    def _fallback_fill(self):
        self.reset_hidden()
        self.signature = None
        p = self.host.plugin
        if self.key == "file":
            from .specs.app_file import plain_file
            populate(self, self.host, self.key, plain_file(p), True)
        elif self.key == "map_stops":
            from ..stops.gallery import fill_menu
            fill_menu(p, self)
        else:
            fill_plain(p, self, self.key)
