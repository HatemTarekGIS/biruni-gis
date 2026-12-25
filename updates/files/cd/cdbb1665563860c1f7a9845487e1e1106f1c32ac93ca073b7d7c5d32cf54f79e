"""Panes at the right of the map open as tabs, one above the other, each tab with its icon and name.

Hatem 12-14: two panes opened one under the other felt "inside each other". Whatever opens a pane (a ribbon
button, a module's open_dock, a saved layout), when it is shown in the right area and is not already a tab
with a visible pane, it becomes a tab beside one: the Toolbox, else the Browser, else the pane shown last.
Panes the user drags elsewhere (left, floating, another split) are left where they are until they are
opened again. The tab bars Qt puts under tabified panes get the pane's icon.
"""

import logging

from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QDockWidget, QTabBar

from .ui_kit.tokens import theme_listen, theme_unlisten

RIGHT = Qt.DockWidgetArea.RightDockWidgetArea
DIRECT = Qt.FindChildOption.FindDirectChildrenOnly     # panes and their tab bars are children of the window itself

# pane objectName -> icon (resources/icons); panes made by QGIS keep their own icon, if any
ICONS = {
    "BiruniToolbox": "tools",
    "BiruniGps": "device-mobile-pin",
    "BiruniPhoneHub": "device-mobile",
    "BiruniFieldPhotos": "camera",
    "BiruniLiveShare": "antenna",
    "BiruniTeam": "users",
    "BiruniDashboards": "presentation-analytics",
    "BiruniDiwan": "history",
    "BiruniSharing": "share",
    "BiruniVault": "vault/vault",
    "BiruniCoords": "current-location",
    "BiruniCogo": "compass",
    "BiruniLearn": "school",
    "BiruniMapStops": "stops/map-route",
    "BiruniMapBook": "mapbook/map-book",
    "BiruniCreateFeatures": "template",
    "BiruniModifyFeatures": "edit/modify-features",
    "Browser": "folder",
    "Browser2": "folder",
}

# panes that a command opens by code (so the command has no ``dock=`` or ``watch=``): pane objectName -> command id.
# The icon is the one of that command in the ribbon (commands.CATALOG), so it is never drawn twice.
COMMANDS = {
    "BiruniSelect": "select",
    "BiruniIdentify": "identify",
    "BiruniFleet": "vehicles",
    "BiruniPeerReview": "review_mine",
}


def icon_name(object_name):
    """The icon (resources/icons name) of the pane called ``object_name``, or "" when nothing says which it is.
    One place for every pane, ours and the engine's that the ribbon has a button for: the ``ICONS`` list above,
    then the ribbon command that toggles it (``dock=`` / ``watch=``), then ``COMMANDS``."""
    if object_name in ICONS:
        return ICONS[object_name]
    try:
        from .commands import CATALOG
    except ImportError:
        return ""
    cmd = CATALOG.get(COMMANDS.get(object_name, ""))
    if cmd is None:
        cmd = next((c for c in CATALOG.values() if object_name in (c.dock, c.watch)), None)
    return cmd.icon if cmd is not None else ""


class PaneTabs(QObject):
    def __init__(self, plugin):
        super().__init__(plugin.mw)
        self.plugin = plugin
        self.mw = plugin.mw
        self.order = []          # right-area panes, most recently shown last
        self.active = False      # off while QGIS restores the saved layout at start
        self.mw.installEventFilter(self)
        for d in self.mw.findChildren(QDockWidget):
            d.installEventFilter(self)
        self._soon = QTimer(self)            # several panes shown together: the icons are set once
        self._soon.setSingleShot(True)
        self._soon.setInterval(0)
        self._soon.timeout.connect(self.icons)
        theme_listen(plugin, self._theme_changed)      # an icon is drawn in one ink: a switch needs new ones
        QTimer.singleShot(3000, self._activate)

    def _theme_changed(self):
        self._soon.start()

    def _activate(self):
        self.active = True
        self.icons()

    def unload(self):
        theme_unlisten(self.plugin, self._theme_changed)
        try:
            self.mw.removeEventFilter(self)
            for d in self.mw.findChildren(QDockWidget):
                d.removeEventFilter(self)
        except RuntimeError:
            pass

    # ---- events ------------------------------------------------------------
    def eventFilter(self, obj, ev):  # noqa: N802
        t = ev.type()
        if obj is self.mw:
            # ChildAdded comes while the child is still a bare QWidget (inside its constructor); ChildPolished
            # comes when it is complete and about to be shown, before its Show event
            if t == QEvent.Type.ChildPolished:
                c = ev.child()
                if isinstance(c, QDockWidget):
                    c.removeEventFilter(self)   # never twice
                    c.installEventFilter(self)
                elif isinstance(c, QTabBar):
                    self._soon.start()
            return False
        if t == QEvent.Type.Show and isinstance(obj, QDockWidget) and not ev.spontaneous():
            QTimer.singleShot(0, lambda d=obj: self._shown(d))
        return False

    def _shown(self, dock):
        try:
            if not dock.isVisible():
                return
        except RuntimeError:  # deleted meanwhile
            return
        if dock in self.order:
            self.order.remove(dock)
        if self.active and not dock.isFloating() and self.mw.dockWidgetArea(dock) == RIGHT:
            if not any(o.isVisible() for o in self.mw.tabifiedDockWidgets(dock)):
                other = self._partner(dock)
                if other is not None:
                    self.mw.tabifyDockWidget(other, dock)
                    dock.show()
                    dock.raise_()
        if self.mw.dockWidgetArea(dock) == RIGHT:
            self.order.append(dock)
        self._soon.start()
        self._line(dock)

    def _line(self, dock):
        """"Part of: ... - What is shared now" at the top of an old sharing panel (sharing_ui.ui.strip)."""
        try:
            from . import sharing_ui

            sharing_ui.strip(self.plugin, dock)
        except Exception:  # noqa: BLE001 - a panel is never broken by the line
            logging.getLogger("biruni.sharing").exception("the line of a sharing panel failed")

    def _partner(self, dock):
        """The visible right-area pane to sit beside: the Toolbox, else the Browser, else the last shown."""
        def ok(o):
            try:
                return (o is not None and o is not dock and o.isVisible() and not o.isFloating()
                        and self.mw.dockWidgetArea(o) == RIGHT)
            except RuntimeError:
                return False

        for o in (getattr(self.plugin, "toolbox", None), self.mw.findChild(QDockWidget, "Browser")):
            if ok(o):
                return o
        for o in reversed(self.order):
            if ok(o):
                return o
        for o in self.mw.findChildren(QDockWidget):
            if ok(o):
                return o
        return None

    # ---- tab icons ---------------------------------------------------------
    def _tab_changed(self, _index):
        self._soon.start()

    def icons(self):
        from . import icons, theme

        try:
            color = self.plugin.theme.tokens()["icon"]
        except Exception:  # noqa: BLE001
            color = theme.TOKENS["light"]["icon"]
        by_title = {}
        for d in self.mw.findChildren(QDockWidget, options=DIRECT):
            name = icon_name(d.objectName())
            if name:
                try:
                    ic = icons.icon(name, color)
                except OSError:
                    continue
                if d.windowIcon().cacheKey() != ic.cacheKey():
                    d.setWindowIcon(ic)
                by_title[d.windowTitle().replace("&", "")] = ic
            elif not d.windowIcon().isNull():
                by_title[d.windowTitle().replace("&", "")] = d.windowIcon()
        for bar in self.mw.findChildren(QTabBar, options=DIRECT):
            for i in range(bar.count()):
                ic = by_title.get(bar.tabText(i).replace("&", ""))
                if ic is not None:
                    bar.setTabIcon(i, ic)
            if not bar.property("biruniIcons"):
                bar.setProperty("biruniIcons", True)
                bar.currentChanged.connect(self._tab_changed)
