"""Transient ribbon and panel menus. Persist only command IDs."""
from qgis.core import QgsSettings
from qgis.PyQt.QtWidgets import QDockWidget, QMenu

from ...i18n import tr
from ..built import populate
from ..hook import classic_mode
from ..host import host_for
from ..plate import isolate
from ..spec import MenuSpec, Row, Section
from .app_ribbon import workspace

HIDDEN = "biruni/ribbon/hidden-buttons"


def hidden_buttons():
    return set(QgsSettings().value(HIDDEN, [], type=list) or [])


def ribbon_spec(plugin, cid):
    ribbon = plugin.shell.ribbon
    rows = []
    if cid:
        rows.append(Row("explain", tr("What does this do?"), "info-circle", run="shell.explain", args=(cid,)))
        rows.append(Row("hide", tr("Hide this button"), "eye-off", run="shell.hide_button", args=(cid,)))
    if ribbon.hidden_buttons:
        rows.append(Row("restore", tr("Restore hidden buttons"), "arrow-back", run="shell.restore_buttons"))
    label = tr("Expand the ribbon") if ribbon._collapsed else tr("Collapse the ribbon")
    rows.append(Row("collapse", label, "chevron-down" if ribbon._collapsed else "chevron-up",
                    run="shell.toggle_ribbon"))
    rows.append(Row("workspace", tr("Workspace"), "layout-board", children=workspace(plugin).sections[0].rows))
    return MenuSpec((Section("", tuple(rows)),))


def docks(window):
    for dock in window.findChildren(QDockWidget):
        if dock.parentWidget() is window and dock.toggleViewAction().isVisible() and dock.windowTitle():
            yield dock


def panels_spec(window):
    rows = []
    for dock in docks(window):
        action = dock.toggleViewAction()
        title = dock.windowTitle()
        rows.append(Row(str(len(rows)), isolate(title), checked=action.isChecked(), run="shell.panel",
                        args=(dock.objectName(), title), reason="" if action.isEnabled() else tr("Unavailable")))
    return MenuSpec((Section(tr("Panels"), tuple(rows)),))


def popup(plugin, pos, cid=None):
    menu = QMenu(plugin.mw)
    menu.aboutToHide.connect(menu.deleteLater)
    try:
        spec = panels_spec(plugin.mw) if cid is None else ribbon_spec(plugin, cid)
        populate(menu, host_for(plugin), "panels" if cid is None else "ribbon_context", spec, classic_mode())
        menu.popup(pos)
    except Exception:
        menu.deleteLater()
        raise
