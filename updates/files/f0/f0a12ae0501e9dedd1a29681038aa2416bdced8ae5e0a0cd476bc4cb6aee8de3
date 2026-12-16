"""The engine's "Select by Expression" and "Select by Value" actions, replaced by ours wherever they sit (menus,
toolbars, shortcuts) and given back on unload."""
from qgis.PyQt.QtCore import QObject

from .. import icons
from ..i18n import tr
from ..ui_kit import takeover as tv
from ..ui_kit import tokens as tk
from ..ui_kit.safe import alive


class Standins(QObject):
    def __init__(self, plugin):
        super().__init__(plugin.iface.mainWindow())
        self.plugin = plugin
        self._closed = False
        self._items = [tv.ActionStandIn(plugin, "mActionSelectByExpression", tr("Select by data"), self._icon(), self.open_data),
                       tv.ActionStandIn(plugin, "mActionSelectByForm", tr("Select by values"), self._icon(), self.open_data)]
        tk.theme_listen(plugin, self.refresh_theme)

    def _icon(self):
        t = tk.tokens(self.plugin)
        return icons.icon("list-search", t["icon"], t["icon_disabled"], t["accent"])

    def installed(self):
        return [s.installed for s in self._items]

    def reinstall(self):
        """Cover menus and toolbars the engine made after us."""
        for s in self._items:
            s.install()

    def open_data(self):
        if self._closed:
            return
        from . import open as open_window

        open_window(self.plugin, "data")

    def refresh_theme(self):
        if self._closed:
            return
        for s in self._items:
            if alive(s) and alive(s.action):
                s.action.setIcon(self._icon())

    def teardown(self):
        if self._closed:
            return
        self._closed = True
        tk.theme_unlisten(self.plugin, self.refresh_theme)
        for s in self._items:
            s.teardown()
        self._items = []
        self.deleteLater()
