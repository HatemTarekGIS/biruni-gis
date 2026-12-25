"""Dress the existing engine view without touching its model or delegates."""
from qgis.gui import QgsDualView
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSize, Qt
from qgis.PyQt.QtGui import QAction, QColor, QPalette
from qgis.PyQt.QtWidgets import QApplication, QAbstractButton, QDockWidget, QMainWindow, QToolButton

from .. import icons, i18n, row_count
from ..i18n import tr
from ..ui_kit import fmt, safe, taskbar, tokens
from ..ui_kit.takeover import ActionIcons
from .controls import ACTIONS, SHARED, UNNAMED, button_spec, glyph_icon

SIZE = QSize(20, 20)
DIRECT = Qt.FindChildOption.FindDirectChildrenOnly


def dual_view(table):
    view = table.findChild(QObject, "mMainView", DIRECT)
    if view and view.inherits("QgsDualView"):
        return safe.cast(view, QgsDualView)


def host(table):
    w = table
    while w is not None and not w.isWindow() and not isinstance(w, QDockWidget):
        w = w.parentWidget()
    return None if isinstance(w, QMainWindow) else w


def selector(plugin):
    state = getattr(plugin, "_select_ui", None) or {}
    standins = state.get("standins")
    if safe.alive(standins) and callable(getattr(standins, "installed", None)):
        if not any(standins.installed()):
            return None
        from .. import select_ui
        if callable(getattr(select_ui, "open", None)):
            return select_ui.open


class TableLook(QObject):
    def __init__(self, table, plugin):
        super().__init__(table)
        self.plugin = plugin
        self.lid = table.objectName().split("/", 1)[1]
        self.closed = self.writing = False
        self.links = safe.Connections()
        self.titles = safe.Connections()
        self.images = ActionIcons()
        self.original = {}
        self.specs = {}
        self.wrapper = None
        self.replacement = None

    def put(self, obj, **changes):
        # Key by C++ identity. A temporary PyQt wrapper can disappear between calls.
        saved = self.original.setdefault(sip.unwrapinstance(obj), {})
        for key, value in changes.items():
            if key not in saved:
                saved[key] = obj.property(key)
            obj.setProperty(key, value)

    def install(self):
        table = self.parent()
        dual = dual_view(table)
        if dual:
            self.links.connect(dual.formModeChanged, self.form)
            self.links.connect(dual.filterChanged, self.title)
        layer = safe.layer(self.lid)
        if layer:
            self.links.connect(layer.selectionChanged, self.title)
            self.links.connect(layer.nameChanged, self.title)
        bar = table.findChild(QObject, "mToolbar", DIRECT)
        if bar:
            self.margins = bar.contentsMargins()
            self.put(bar, iconSize=SIZE)
            old = table.findChild(QObject, "mActionExpressionSelect", DIRECT)
            if old and old in bar.actions() and old.isVisible() and selector(self.plugin):
                self.replacement = QAction(tr("Select by data"), self)
                self.replacement.setObjectName("BiruniTableSelect")
                self.replacement.setShortcuts(old.shortcuts())
                self.replacement.setShortcutContext(old.shortcutContext())
                self.links.connect(self.replacement.triggered, self.select)
                bar.insertAction(old, self.replacement)
                self.put(old, visible=False)
        self.bind()
        self.refresh()

    def select(self):
        if self.closed:
            return
        try:
            launch = selector(self.plugin)
            if launch and launch(self.plugin, "data", self.lid) is not None:
                return
        except Exception:
            pass
        self.restore_select()
        old = self.parent().findChild(QAction, "mActionExpressionSelect")
        if old:
            old.trigger()

    def restore_select(self):
        if safe.alive(self.replacement):
            for widget in self.replacement.associatedObjects():
                widget.removeAction(self.replacement)
            self.replacement.deleteLater()
            self.replacement = None
            old = self.parent().findChild(QAction, "mActionExpressionSelect")
            if old:
                old.setVisible(True)

    def bind(self):
        if self.closed:
            return
        window = host(self.parent())
        if window is None or self.wrapper == sip.unwrapinstance(window):
            return
        self.titles.close()
        self.wrapper = sip.unwrapinstance(window)
        self.stock_title = window.windowTitle()
        self.stock_icon = window.windowIcon()
        self.titles.connect(window.windowTitleChanged, self.changed)
        handle = window.windowHandle()
        app_icon = QApplication.windowIcon()
        if window.isWindow() and (not handle or app_icon.isNull()):
            taskbar.give_identity(window)
        else:
            window.setWindowIcon(icons.app_icon() if app_icon.isNull() else app_icon)
            if window.isWindow():
                taskbar.give_identity(handle)
        self.title()

    def changed(self, text):
        if self.closed or self.writing:
            return
        self.stock_title = text
        self.title()

    def title(self, *_):
        if self.closed or self.writing:
            return
        layer = safe.layer(self.lid)
        window = host(self.parent())
        if layer is None or window is None:
            return
        dual = dual_view(self.parent())
        total = dual.featureCount() if dual else row_count.shown(layer)
        pattern = "{layer}: {n} features, {s} selected" if total else "{layer}: {n} features"
        n, s = "-" if total is None else fmt.count(total), fmt.count(layer.selectedFeatureCount())
        if i18n.is_rtl():
            n, s = fmt.isolate(n), fmt.isolate(s)
        self.writing = True
        try:
            window.setWindowTitle(tr(pattern).format(layer=layer.name(), n=n, s=s))
        finally:
            self.writing = False

    def docked(self):
        if self.closed:
            return
        self.bind()
        # Reparenting the dialog under the main window resets the view palette.
        self.refresh()

    def controls(self, t):
        if self.replacement and not selector(self.plugin):
            self.restore_select()
        controls = self.parent().findChildren((QAction, QAbstractButton))
        actions, glyphs = {}, {}
        for action in controls:
            if not isinstance(action, QAction):
                continue
            key = sip.unwrapinstance(action)
            name = action.objectName()
            spec = ACTIONS.get(name.removeprefix("mAction"))
            if action is self.replacement:
                spec = ("list-search", "Select by data")
            elif not name:
                parent = action.parent()
                if parent is self.parent() and not action.icon().isNull():
                    if key not in self.specs:
                        self.links.connect(action.triggered, self.docked)
                    spec = ("window", "Undock table") if isinstance(host(parent), QDockWidget) else (
                        "layout-navbar", "Dock table")
                elif parent and parent.objectName() in ("mFeatureListPreviewButton", "mFilterButton"):
                    if not action.icon().isNull():
                        spec = ("columns", "")
                else:
                    spec = self.specs.get(key) or UNNAMED.get(action.text().replace("&", "").rstrip(".…"))
            if not spec:
                continue
            self.specs[key] = spec
            # The common edit actions are already cached by the main window.
            if name in SHARED:
                actions[key], glyphs[key] = action, spec[0]
            else:
                self.put(action, icon=glyph_icon(spec[0], t["icon"], t["icon_disabled"], t["accent"]))
            if spec[1]:
                text = tr(spec[1])
                shortcut = action.shortcut().toString()
                tip = f"{text} ({shortcut})" if shortcut else text
                self.put(action, text=text, toolTip=tip)
        self.images.apply_theme(actions, glyphs, t)

        for button in controls:
            if not isinstance(button, QAbstractButton):
                continue
            key = sip.unwrapinstance(button)
            if button.objectName() == "SearchWidgetToolButton":
                if button.text() == "Exclude Field":
                    self.put(button, text=tr("Exclude field"))
                continue
            spec = self.specs.get(key) or button_spec(button)
            if not spec:
                continue
            self.specs[key] = spec
            glyph, label = spec
            search = button.parentWidget().objectName() == "searchButtonBox"
            if label:
                text = tr(label)
                self.put(button, toolTip=text, accessibleName=text)
                if search or button.text():
                    self.put(button, text="" if search else text)
            if glyph:
                self.put(button, icon=glyph_icon(glyph, t["icon"], t["icon_disabled"], t["accent"]), iconSize=SIZE)
            if search and isinstance(button, QToolButton):
                self.put(button, toolButtonStyle=Qt.ToolButtonStyle.ToolButtonIconOnly)

    def form(self, *_):
        if self.closed:
            return
        t = tokens.tokens(self.plugin)
        self.controls(t)
        bar = self.parent().findChild(QObject, "mToolbar", DIRECT)
        if bar:
            bar.setContentsMargins(6, 6, 6, 6)

    def refresh(self):
        if self.closed:
            return
        t = tokens.tokens(self.plugin)
        self.controls(t)
        table = self.parent()
        dual = dual_view(table)
        view = dual.tableView() if dual else table.findChild(QObject, "mTableView")
        if view:
            # A view stylesheet re-polishes both headers and all their sections.
            pal, role = view.palette(), QPalette.ColorRole
            for slot, token in ((role.Base, "base"), (role.AlternateBase, "alt_base"), (role.Text, "text"),
                                (role.Mid, "border"), (role.Highlight, "accent_soft"), (role.HighlightedText, "text")):
                pal.setColor(slot, QColor(t[token]))
            self.put(view, alternatingRowColors=True, palette=pal)
            header = ("QHeaderView::section { background: %(window)s; color: %(text_dim)s;"
                      " border: none; border-bottom: 1px solid %(border)s; padding: 4px 7px; " % t)
            self.put(view.horizontalHeader(), styleSheet=header + "font-weight: 600; height: 24px; }")
            self.put(view.verticalHeader(), styleSheet=header + "min-width: 22px; }",
                     defaultSectionSize=max(32, view.fontMetrics().height() + 12))
        bar = table.findChild(QObject, "mToolbar", DIRECT)
        buttons = ("QToolButton { border: 1px solid transparent; border-radius: 5px; padding: 4px; }"
                   " QToolButton#qt_toolbar_ext_button { padding: 0; border: none; background: %(hover)s; }"
                   " QToolButton::menu-button { border: none; width: 10px; }"
                   " QToolButton:hover { background: %(hover)s; }"
                   " QToolButton:checked, QToolButton:pressed { background: %(accent_soft)s;"
                   " border-color: %(accent)s; color: %(accent)s; }" % t)
        if bar:
            self.put(bar, styleSheet=("QToolBar { background: %(panel)s; spacing: 2px; border: none; }"
                                     " QToolBar::separator { background: %(border)s; width: 1px;"
                                     " margin: 5px 6px; } " % t) + buttons)
            bar.setContentsMargins(6, 6, 6, 6)
        for name in ("mTableViewButton", "mAttributeViewButton", "mFilterButton"):
            root = table.findChild(QObject, "mFeatureFilterWidget", DIRECT) if name == "mFilterButton" else table
            button = root.findChild(QObject, name, DIRECT) if root else None
            if button:
                self.put(button, styleSheet=buttons + " QToolButton:!checked { background: %(panel)s;"
                         " border-color: %(border)s; color: %(text)s; }" % t)

    def teardown(self):
        if self.closed:
            return
        self.closed = True
        self.links.close()
        self.titles.close()
        self.restore_select()
        self.images.restore()
        table = self.parent()
        window = host(table)
        if window and sip.unwrapinstance(window) == self.wrapper:
            window.setWindowTitle(self.stock_title)
            window.setWindowIcon(self.stock_icon)
        bar = table.findChild(QObject, "mToolbar")
        for obj in table.findChildren(QObject):
            if safe.alive(obj):
                for key, value in self.original.get(sip.unwrapinstance(obj), {}).items():
                    obj.setProperty(key, value)
        if safe.alive(bar) and hasattr(self, "margins"):
            bar.setContentsMargins(self.margins)
        table.setProperty("biruniTableLook", None)
        self.deleteLater()
