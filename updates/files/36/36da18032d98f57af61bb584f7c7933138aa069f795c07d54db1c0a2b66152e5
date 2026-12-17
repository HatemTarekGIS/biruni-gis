"""Window layout: the modern (ribbon) interface vs. the classic QGIS menus and
toolbars. Switching never destroys QGIS UI - it only hides/shows it - so every
QGIS feature stays reachable (All Menus button, search, shortcuts)."""
from qgis.core import QgsSettings
from qgis.gui import QgsFloatingWidget, QgsStatusBar
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QLineEdit, QMenu, QToolBar, QWidget

from .command_tips import tip_for
from .commands import CATALOG
from .i18n import is_rtl, tr
from .ribbon import Ribbon, RibbonBar
from .menus import table
from .menus.host import host_for
from .menus.specs import shell as shell_menus

CLASSIC_KEY = "biruni/classic"
CLASSIC_TOOLBARS_KEY = "biruni/classic-toolbars"
DEFAULT_CLASSIC_TOOLBARS = [
    "mFileToolBar", "mDigitizeToolBar", "mMapNavToolBar", "mAttributesToolBar", "mPluginToolBar",
    "mHelpToolBar", "mLabelToolBar", "mVectorToolBar", "mWebToolBar", "mDataSourceManagerToolBar",
    "mSelectionToolBar",
]
# engine Help menu entries that speak for the QGIS project, not for Biruni (see Shell._tidy_help_menu)
HIDDEN_HELP_ACTIONS = frozenset((
    "mActionDonate", "mActionSponsors", "mActionHelpSponsors", "mActionNeedSupport", "mActionQgisHomePage",
    "mActionCheckQgisVersion", "mActionGetInvolved", "mActionReportaBug", "mActionAbout", "mActionHelpAbout",
    "mActionHelpContents", "mActionHelpAPI", "mActionHelpPyQgisAPI",
))


class Shell(QObject):
    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin
        self.iface = plugin.iface
        self.mw = self.iface.mainWindow()
        self.ribbon = None
        self.bar = None
        self._bound_actions = []
        self._known_bars = []
        self._catch_up_timer = QTimer(self)
        self._catch_up_timer.setSingleShot(True)
        self._catch_up_timer.setInterval(200)
        self._catch_up_timer.timeout.connect(self._catch_up)
        self._classic_action = None
        self._locator_placeholder = None

    # ---- lifecycle -----------------------------------------------------
    def install(self):
        self.ribbon = Ribbon(self.plugin)
        self.plugin.build_ribbon(self.ribbon)
        self.bar = RibbonBar(self.ribbon, self.mw)
        first = next((t for t in self._main_toolbars() if t is not self.bar), None)
        if first is not None:
            self.mw.insertToolBar(first, self.bar)
            self.mw.insertToolBarBreak(first)
        else:
            self.mw.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.bar)
        self._install_view_menu_toggle()
        self._tidy_help_menu()
        host_for(self.plugin).owners["shell"] = self
        self._undo_table = table.install(self.plugin)
        self.mw.installEventFilter(self)
        self.apply()

    def unload(self):
        self.mw.removeEventFilter(self)
        self._undo_table()
        self.plugin.menu_host.owners.pop("shell", None)
        self._catch_up_timer.stop()
        self._untidy_help_menu()
        self._restore_classic()
        for a in self._bound_actions:
            if not sip.isdeleted(a):
                self.mw.removeAction(a)
        self._bound_actions = []
        if self._classic_action is not None:
            for m in self.mw.findChildren(QMenu, "mViewMenu"):
                m.removeAction(self._classic_action)
        if self.bar is not None:
            self.mw.removeToolBar(self.bar)
            self.bar.deleteLater()

    # ---- the engine's Help menu (classic menus) --------------------------
    def _tidy_help_menu(self):
        """The engine's Help menu speaks for QGIS: donate to QGIS, its sponsors, commercial support, its home
        page, a check for new QGIS versions, its bug tracker and its About box. In Biruni these mislead (a bug
        report would go to QGIS, a "new version" to an engine Biruni does not update that way), so they are
        hidden and Biruni's own Help entries (report a problem, updates, About with the credit to QGIS) take
        their place. The developer manuals stay. Nothing is deleted: unload shows them again."""
        self._help_hidden, self._help_added, self._help_holder = [], [], None
        menu = next(iter(self.mw.findChildren(QMenu, "mHelpMenu")), None)
        if menu is None:
            return
        for a in menu.actions():
            if a.objectName() in HIDDEN_HELP_ACTIONS and a.isVisible():
                a.setVisible(False)
                self._help_hidden.append(a)
        holder = QMenu(self.mw)
        self.plugin.fill_help_menu(holder)
        first = next((a for a in menu.actions() if a.isVisible()), None)
        engine_dupes = (tr("Full Reference Manual (online)"), tr("Keyboard Shortcuts"))   # already in this menu
        for a in holder.actions():
            if a.text() in engine_dupes:
                continue
            menu.insertAction(first, a)
            self._help_added.append(a)
        sep = menu.insertSeparator(first) if first is not None else menu.addSeparator()
        self._help_added.append(sep)
        self._help_holder = holder   # keeps the moved actions alive

    def _untidy_help_menu(self):
        menu = next(iter(self.mw.findChildren(QMenu, "mHelpMenu")), None)
        for a in getattr(self, "_help_added", ()):
            if menu is not None and not sip.isdeleted(a):
                menu.removeAction(a)
        for a in getattr(self, "_help_hidden", ()):
            if not sip.isdeleted(a):
                a.setVisible(True)
        self._help_hidden, self._help_added = [], []
        if getattr(self, "_help_holder", None) is not None:
            self._help_holder.deleteLater()
            self._help_holder = None

    # ---- mode ----------------------------------------------------------
    def is_classic(self):
        return QgsSettings().value(CLASSIC_KEY, False, type=bool)

    def set_classic(self, classic):
        leaving = self.is_classic() and not classic
        QgsSettings().setValue(CLASSIC_KEY, bool(classic))
        if leaving:   # what the user sees now is what classic mode shows next time
            QgsSettings().setValue(CLASSIC_TOOLBARS_KEY, [])
        self.apply()

    def apply(self):
        if self.is_classic():
            self._restore_classic()
        else:
            self._apply_modern()
        if self._classic_action is not None:
            self._classic_action.blockSignals(True)
            self._classic_action.setChecked(not self.is_classic())
            self._classic_action.blockSignals(False)
        if self.ribbon is not None:   # the Classic Menus button shows the mode
            self.ribbon.sync_buttons()

    def _main_toolbars(self):
        return self.mw.findChildren(QToolBar, options=Qt.FindChildOption.FindDirectChildrenOnly)

    def _apply_modern(self):
        self.mw.menuBar().setVisible(False)
        hidden = set(QgsSettings().value(CLASSIC_TOOLBARS_KEY, [], type=list) or [])
        for tb in self._main_toolbars():
            if tb is self.bar:
                continue
            if tb.isVisible() and tb.objectName():
                hidden.add(tb.objectName())
            tb.setVisible(False)
        self._known_bars = self._main_toolbars()
        if hidden:
            QgsSettings().setValue(CLASSIC_TOOLBARS_KEY, sorted(hidden))
        self.bar.setVisible(True)
        self._bind_shortcuts()
        self._move_locator(into_ribbon=True)

    def _restore_classic(self):
        self.mw.menuBar().setVisible(True)
        names = QgsSettings().value(CLASSIC_TOOLBARS_KEY, [], type=list) or DEFAULT_CLASSIC_TOOLBARS
        for tb in self._main_toolbars():
            if tb.objectName() in names:
                tb.setVisible(True)
        if self.bar is not None:
            self.bar.setVisible(False)
        self._move_locator(into_ribbon=False)

    # ---- keyboard shortcuts --------------------------------------------
    def _bind_shortcuts(self):
        """Actions only reachable through the (hidden) menu bar or toolbars are
        also attached to the main window so their shortcuts keep working."""
        existing = set(self.mw.actions())
        for a in self._all_ui_actions():
            if a in existing or a.shortcut().isEmpty():
                continue
            self.mw.addAction(a)
            existing.add(a)
            self._bound_actions.append(a)

    def _all_ui_actions(self):
        seen, out = set(), []

        def walk_menu(menu):
            for a in menu.actions():
                if id(a) in seen:
                    continue
                seen.add(id(a))
                if a.menu() is not None:
                    walk_menu(a.menu())
                elif not a.isSeparator():
                    out.append(a)

        walk_menu(self.mw.menuBar())
        for tb in self._main_toolbars():
            for a in tb.actions():
                if id(a) not in seen and not a.isSeparator():
                    seen.add(id(a))
                    out.append(a)
        return out

    # ---- search (QGIS locator) -----------------------------------------
    def _locator(self):
        # QGIS 4 does not expose the locator's concrete type to Python, so look
        # it up by its object name.
        return self.mw.findChild(QWidget, "LocatorWidget")

    def _move_locator(self, into_ribbon):
        loc = self._locator()
        if loc is None or self.ribbon is None:
            return
        holder = self.ribbon.search_holder
        edit = loc.findChild(QLineEdit)
        if into_ribbon and loc.parentWidget() is not holder:
            holder.layout().addWidget(loc)
            loc.show()
        elif not into_ribbon and loc.parentWidget() is holder:
            holder.layout().removeWidget(loc)
            self.iface.statusBarIface().addPermanentWidget(loc, 0, QgsStatusBar.Anchor.AnchorLeft)
            loc.show()
        if edit is not None:
            if self._locator_placeholder is None:
                self._locator_placeholder = edit.placeholderText()
            edit.setPlaceholderText(tr("Search tools, layers and places…  (Ctrl+K)") if into_ribbon
                                    else self._locator_placeholder)
        self._anchor_locator_results(loc, below=into_ribbon)

    def _anchor_locator_results(self, loc, below):
        A = QgsFloatingWidget.AnchorPoint
        for w in self.mw.findChildren(QWidget):
            if w.metaObject().className() != "QgsLocatorResultsView" or w.parentWidget() is None:
                continue
            fw = sip.cast(w.parentWidget(), QgsFloatingWidget)
            if below:
                fw.setAnchorPoint(A.TopRight if is_rtl() else A.TopLeft)
                fw.setAnchorWidgetPoint(A.BottomRight if is_rtl() else A.BottomLeft)
            else:
                fw.setAnchorPoint(A.BottomLeft)
                fw.setAnchorWidgetPoint(A.TopLeft)

    def explain(self, cid):
        """The sentence of the tooltip, long enough on the screen to be read; Learn when there is none."""
        cmd = CATALOG.get(cid)
        if cmd is None:
            return
        tip = tip_for(cmd)
        if tip:
            self.iface.messageBar().pushInfo(tr(cmd.label).replace("\n", " "), tr(tip))
        else:
            self.plugin.runner.execute(CATALOG["learn"])

    def hide_button(self, cid):
        self.ribbon.hidden_buttons.add(cid)
        self._save_buttons()

    def restore_buttons(self):
        self.ribbon.hidden_buttons.clear()
        self._save_buttons()

    def _save_buttons(self):
        QgsSettings().setValue(shell_menus.HIDDEN, sorted(self.ribbon.hidden_buttons))
        self.plugin.choose_workbench(self.ribbon.workbench)

    def toggle_ribbon(self):
        self.ribbon.toggle_collapsed()

    def panel(self, name, title):
        for dock in shell_menus.docks(self.mw):
            if dock.objectName() == name and (name or dock.windowTitle() == title):
                dock.toggleViewAction().trigger()
                return
        self.iface.messageBar().pushInfo("Biruni", tr("Unavailable"))

    # ---- plugin toolbars that appear later -----------------------------
    def eventFilter(self, obj, ev):
        if obj is self.mw and ev.type() == QEvent.Type.ContextMenu and not self.is_classic():
            shell_menus.popup(self.plugin, ev.globalPos())
            return True
        # (the child is not looked at: it is still being made, so it is not yet known as a toolbar or an action)
        if obj is self.mw and ev.type() == QEvent.Type.ChildAdded and not self._catch_up_timer.isActive():
            self._catch_up_timer.start()
        return False

    def _catch_up(self):
        """A plugin switched on after start: its new toolbar goes to the ribbon's Plugins tab, and the shortcuts
        of its menu entries work although the menu bar is hidden. A toolbar that the user shows stays."""
        if self.is_classic() or self.bar is None:
            return
        known = [t for t in self._known_bars if not sip.isdeleted(t)]
        late = [t for t in self._main_toolbars() if t is not self.bar and t not in known]
        names = {t.objectName() for t in late if t.isVisible() and t.objectName()}
        for tb in late:
            tb.setVisible(False)
        self._known_bars = known + late
        if names:
            s = QgsSettings()
            s.setValue(CLASSIC_TOOLBARS_KEY, sorted(names | set(s.value(CLASSIC_TOOLBARS_KEY, [], type=list) or [])))
        self._bind_shortcuts()

    # ---- way back from classic mode ------------------------------------
    def _install_view_menu_toggle(self):
        view = self.mw.findChild(QMenu, "mViewMenu")
        if view is None:
            return
        self._classic_action = QAction(tr("Biruni Ribbon Interface"), self.mw)
        self._classic_action.setCheckable(True)
        self._classic_action.toggled.connect(lambda on: self.set_classic(not on))
        view.addSeparator()
        view.addAction(self._classic_action)
