"""A single receiver for application-owned actions. Only value data crosses the timer."""
from qgis.core import Qgis, QgsMessageLog, QgsProject
from qgis.PyQt.QtCore import QObject, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QMenu

from ..commands import CATALOG
from ..i18n import tr
from ..version import APP_NAME


class MenuHost(QObject):
    variant_changed = pyqtSignal()

    def __init__(self, plugin):
        super().__init__(getattr(plugin, "mw", None))
        self.plugin = plugin
        self.owners = {"app": self, "plugin": plugin}
        self.pending = []
        self.variants = {}
        self.glyphs = {}
        self.generation = 0
        self.country_code = ""
        self.country_tools = ()
        self.country_timer = QTimer(self)
        self.country_timer.setSingleShot(True)
        self.country_timer.timeout.connect(self.cache_country)
        QgsProject.instance().layersAdded.connect(self.schedule_country)
        QgsProject.instance().layersRemoved.connect(self.schedule_country)
        self.schedule_country()
        self.closed = False
        if hasattr(plugin.theme, "on_change"):
            plugin.theme.on_change(self.invalidate)
        QgsProject.instance().layersWillBeRemoved.connect(self.removing)

    def schedule_country(self, *args):
        self.country_timer.start(500)

    def cache_country(self):
        from ..regions import current_country, toolbox_entries

        try:
            self.country_code = current_country()
            self.country_tools = tuple(toolbox_entries(self.country_code))
        except Exception as error:
            self.country_tools = ()
            QgsMessageLog.logMessage(f"My Country: {error!r}", APP_NAME, Qgis.MessageLevel.Warning)

    def refresh_native(self):
        child = self.sender()
        if child.isVisible():
            return
        source = self.plugin.mw.findChild(QMenu, child.source_name)
        child.clear()
        if source is not None:
            if not source.isVisible():
                source.aboutToShow.emit()
            child.addActions(source.actions())

    def invalidate(self, *args):
        self.glyphs.clear()
        self.generation += 1

    def removing(self, ids):
        from .built import BuiltMenu

        if self.parent():
            for menu in self.parent().findChildren(BuiltMenu):
                if menu.isVisible():
                    menu.close()

    def teardown(self):
        self.closed = True
        self.country_timer.stop()
        QgsProject.instance().layersAdded.disconnect(self.schedule_country)
        QgsProject.instance().layersRemoved.disconnect(self.schedule_country)
        self.pending.clear()
        self.removing(())
        QgsProject.instance().layersWillBeRemoved.disconnect(self.removing)
        listeners = getattr(self.plugin.theme, "_listeners", [])
        if self.invalidate in listeners:
            listeners.remove(self.invalidate)
        self.owners.clear()
        self.deleteLater()

    def _on_triggered(self, checked=False):
        action = self.sender()
        menu, _ = action.data()
        if not hasattr(action, "menu_row"):
            action.menu_row = action.property("biruniMenuRow")
        row = action.menu_row
        self.pending.append((menu, row, checked))
        QTimer.singleShot(0, self._dispatch)

    def _dispatch(self):
        if self.closed or not self.pending:
            return
        menu, row, checked = self.pending.pop(0)
        try:
            self.execute(menu, row, checked)
        except Exception as error:
            QgsMessageLog.logMessage(f"{menu}/{row.key}: {error!r}", APP_NAME, Qgis.MessageLevel.Warning)

    def execute(self, menu, row, checked):
        p = self.plugin
        if row.cid:
            command = CATALOG[row.cid]
            if menu in ("select", "measure") and row.cid in CATALOG[menu].menu:
                self.variants[menu] = row.cid
                self.variant_changed.emit()
            p.runner.execute(command)
        elif row.run == "toggle":
            self.toggle(*row.args, checked)
        elif row.run:
            owner, _, method = row.run.rpartition(".")
            getattr(self.owners[owner or "app"], method)(*row.args)
        elif row.native:
            action = p.runner.qaction(row.native)
            if action is not None and action.isEnabled():
                action.trigger()

    def toggle(self, key, checked):
        if key == "record":
            self.plugin.activity.set_enabled(checked)
        else:
            self.plugin.support.set_auto(checked)

    def classic(self):
        self.plugin.shell.set_classic(True)

    def theme(self, mode):
        self.plugin.theme.set_mode(mode)

    def url(self, url):
        QDesktopServices.openUrl(QUrl(url))

    def recent(self, path):
        from ..open_project import open_project
        open_project(self.plugin.iface, path, self.plugin)

    def country(self):
        from ..regions import open_dialog
        open_dialog(self.plugin)
        self.cache_country()

    def algorithm(self, tid):
        self.plugin.runner.open_algorithm(tid)

    def product(self, key):
        from ..map_studio.tools_ui import PRODUCT_CALLS
        PRODUCT_CALLS[key](self.plugin)

    def autosave(self, minutes):
        from ..autosave import set_minutes
        set_minutes(minutes)

    def selection(self, lid, op, name=""):
        from .. import selection_sets as sets
        layer = QgsProject.instance().mapLayer(lid)
        if layer is None or layer != self.plugin.iface.activeLayer():
            self.plugin.iface.messageBar().pushInfo(APP_NAME, tr("Layer no longer available."))
        elif op in ("save_selection", "select_previous", "select_next"):
            getattr(sets, op)(self.plugin)
        elif op == "delete":
            sets.delete_set(layer, name)
        else:
            sets._restore(self.plugin, layer, name, op)

    def stop(self, op):
        from .. import stops
        getattr(stops, op)(self.plugin)


def host_for(plugin):
    host = getattr(plugin, "menu_host", None)
    if host is None or host.closed:
        host = plugin.menu_host = MenuHost(plugin)
    return host
