"""Biruni GIS plugin entry: wires theme, branding, ribbon shell and start page."""
import os

from .update import boot as _update_boot

_update_boot.begin()     # first: a copy on trial counts this start before anything that could fail

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsDataSourceUri, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsSettings)
from qgis.PyQt.QtCore import QObject, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QAction, QKeySequence
from qgis.PyQt.QtWidgets import (QApplication, QDockWidget, QLabel, QMenu, QMessageBox, QToolBar,
                                 QToolButton, QWidgetAction)

from . import import_guard

import_guard.install()      # first: nothing below may be loaded from a project's folder, Documents or the start folder

from . import engine_icons, i18n, icons  # noqa: E402
from .activity import ActivityLogger
from .algorithms import BiruniProvider
from .branding import Branding
from .commands import CATALOG, CommandRunner
from .i18n import tr
from .project import ProjectManager
from .ribbon import CORE_TOOLBARS, PLUGIN_HOST_TOOLBARS
from .safe_text import bar_text
from .shell import Shell
from .startpage import StartPage
from .theme import ThemeManager
from .menus.built import BuiltMenu, fill_plain
from .menus.host import host_for
from .toolbox import ToolboxDock
from .tracking import TrackingDock
from .history import ProjectHistory
from .support import Support
from .version import APP_NAME

BASEMAPS = [
    ("osm", "OpenStreetMap", "https://tile.openstreetmap.org/{z}/{x}/{y}.png", 19,
     "© OpenStreetMap contributors"),
    ("opentopomap", "OpenTopoMap", "https://tile.opentopomap.org/{z}/{x}/{y}.png", 17,
     "© OpenStreetMap contributors, SRTM | Map style © OpenTopoMap (CC-BY-SA)"),
]


class BiruniPlugin(QObject):
    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self.mw = iface.mainWindow()
        self.theme = None
        self.runner = None
        self.branding = None
        self.shell = None
        self.start = None
        self.project = None
        self.activity = None
        self.provider = None
        self.toolbox = None
        self.tracking = None
        self.history = None
        self.support = None
        self.docks = []
        self.locator_filter = None
        self.drop_handler = None
        self.arcgis_handlers = None
        self._restart_cmd = None

    # ---- lifecycle -----------------------------------------------------
    def initGui(self):  # noqa: N802
        if os.environ.get("BIRUNI_PROFILE_START"):  # developers: where the start-up time goes
            from . import devtools

            devtools.profile_start(self)
        self._crashed_before = self._optional("crash log", self._start_crash_log)
        self._optional("message bar", lambda: __import__("biruni.bar_guard", fromlist=["x"]).hold(self.iface))  # first: see there
        i18n.init()
        # before any handler of Biruni's own: the engine puts each opened project's folder on Python's search path
        self._undo_guard = self._optional("import guard", lambda: import_guard.watch(QgsProject.instance()))
        # the bundled libraries are reachable from the start, whichever window needs them first
        self._optional("bundled libraries", lambda: __import__("biruni.vendor", fromlist=["x"]).ensure_vendor())
        self._optional("project trust default", lambda: __import__("biruni.project_doctor", fromlist=["x"]).apply_trust_default())
        self._optional("engine defaults", lambda: __import__("biruni.engine_defaults", fromlist=["x"]).apply())
        # before any widget of Biruni's own is made: it rewrites words on the widgets it finds
        self._undo_texts = self._optional("engine texts", lambda: __import__("biruni.engine_texts", fromlist=["x"]).install(self))
        self._read_once = self._optional("quick start", lambda: __import__("biruni.quick_start", fromlist=["x"]).install())
        self.runner = CommandRunner(self)
        self.theme = ThemeManager(self.mw)
        self.branding = Branding(self)
        self.shell = Shell(self)
        self.start = StartPage(self)

        self.project = ProjectManager(self)
        self.activity = ActivityLogger(self)
        # Keep a Python reference: the provider's virtual methods live in Python.
        self.provider = BiruniProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)
        self.toolbox = ToolboxDock(self)
        self.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.toolbox)
        self.toolbox.hide()
        self.tracking = TrackingDock(self)
        self.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.tracking)
        self.mw.tabifyDockWidget(self.toolbox, self.tracking)
        self.tracking.hide()
        self.history = ProjectHistory(self)
        self.support = Support(self)
        self._add_docks()
        self._optional("panes", lambda: setattr(self, "pane_tabs", __import__("biruni.panes", fromlist=["x"]).PaneTabs(self)))

        self.theme.apply()
        self.branding.install()
        self.shell.install()
        self.start.install()
        self.project.install()
        self.activity.install()
        self.history.install()
        self.support.install()
        self._install_handlers()
        self._install_shortcuts()
        self._install_extras()
        self.theme.on_change(self._on_theme_changed)
        self._on_theme_changed()
        self.iface.initializationCompleted.connect(self._on_initialized)
        if getattr(self, "_profile_done", None):
            self._profile_done()

        if os.environ.get("BIRUNI_SELFTEST"):
            from . import devtools
            devtools.schedule(self)

    def _on_initialized(self):
        # Other plugins (e.g. Processing) are loaded after Biruni: rebuild the
        # ribbon so their actions and panels get buttons, and re-apply the
        # theme because QGIS resets the application stylesheet during startup.
        if getattr(self, "_read_once", None) is not None:
            self._read_once.stop()
        self.runner.forget_misses()
        self.build_ribbon(self.shell.ribbon)
        self.theme.apply()
        self._optional("engine icon theme", engine_icons.keep_theme)    # QGIS resets this one too
        self.shell.apply()
        self.start.sync()
        self.toolbox.load()
        self._optional("tool guard", lambda: __import__("biruni.tool_guard", fromlist=["x"]).install())
        if self.toolbox.isFloating():  # a toolbox left floating comes back beside the map
            from .commands import dock_beside_map

            dock_beside_map(self.mw, self.toolbox)
        self.support.auto_check()
        if getattr(self, "_crashed_before", None):
            from . import crashlog

            crashlog.offer(self.iface, self._crashed_before)
        self._optional("status words",
                       lambda: __import__("biruni.engine_defaults", fromlist=["x"]).status_words(self.mw))
        self._optional("start time", lambda: __import__("biruni.from_pro", fromlist=["x"]).record_start())
        from qgis.PyQt.QtCore import QTimer

        # the Vault replaces the classic Browser; built a moment after start so start-up stays quick
        QTimer.singleShot(1500, lambda: self._optional(
            "vault", lambda: __import__("biruni.commands", fromlist=["x"]).vault_for_browser(self)))
        QTimer.singleShot(4000, lambda: self._optional(
            "system health", lambda: __import__("biruni.health.dialog", fromlist=["x"]).check_on_startup(self)))
        QTimer.singleShot(6000, lambda: self._optional(    # backups and a backup PC's intake: only while Biruni is open
            "backup", lambda: __import__("biruni.backup.schedule", fromlist=["x"]).start(self)))
        self._optional("light mode", lambda: __import__("biruni.performance", fromlist=["x"])
                       .suggest_on_first_run(self))
        self._optional("light mode", self._light_mode_at_start)
        s = QgsSettings()
        if not s.value("biruni/first-run-done", False, type=bool):
            s.setValue("biruni/first-run-done", True)
            self._first_run_layout()
            self.mw.showMaximized()

    def _light_mode_at_start(self):
        from . import performance

        performance.at_start(self)

    def _add_docks(self):
        """Panels added in 0.2; each is optional so one failing import never
        takes the program down."""
        def coords():
            from .coords_dock import CoordinatesDock

            return CoordinatesDock(self)

        def cogo():
            from .survey.cogo_dock import CogoDock

            return CogoDock(self)

        def learn():
            from .learn.lessons import LearnDock

            return LearnDock(self)

        for key, make in (("coords", coords), ("cogo", cogo), ("learn", learn)):
            try:
                dock = make()
            except Exception as e:  # noqa: BLE001
                from qgis.core import QgsMessageLog

                QgsMessageLog.logMessage(f"{key}: {e}", APP_NAME)
                continue
            self.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            self.mw.tabifyDockWidget(self.toolbox, dock)  # a tab beside the toolbox, not a stacked panel
            dock.hide()
            self.docks.append(dock)

    def _install_handlers(self):
        """Drag and drop of ArcGIS Pro files and of spreadsheets with
        coordinates, and ArcGIS tool names in the search box."""
        try:
            from .arcgis import ui as arcgis_ui

            self.arcgis_handlers = arcgis_ui.install(self)
        except Exception as e:  # noqa: BLE001
            from qgis.core import QgsMessageLog

            QgsMessageLog.logMessage(f"arcgis: {e}", APP_NAME)
        from .smart_table_dialog import TableDropHandler

        self.drop_handler = TableDropHandler(self)
        self.iface.registerCustomDropHandler(self.drop_handler)
        from .learn.locator import ArcGISNamesFilter

        self.locator_filter = ArcGISNamesFilter(self)
        self.iface.registerLocatorFilter(self.locator_filter)

    @staticmethod
    def _optional(what, fn):
        """Run a part added in 0.3; one failing part must never take the program down."""
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            from qgis.core import QgsMessageLog

            QgsMessageLog.logMessage(f"{what}: {e}", APP_NAME)
            return None

    def open_layer_charter(self):
        from .charter.dialog import open_charter

        open_charter(self, None, self.iface.activeLayer())

    def _install_extras(self):
        """Autosave, the area filter banner and error explanations."""
        from qgis.core import QgsProject

        def autosave():
            from .autosave import AutoSaver

            self.autosave = AutoSaver(self)
            self.autosave.install()
            return self.autosave.uninstall

        def area_filter():
            from . import spatial_filter

            def on_read(*_):
                spatial_filter.check_on_open(self.iface)

            QgsProject.instance().readProject.connect(on_read)
            return lambda: QgsProject.instance().readProject.disconnect(on_read)

        def arabic():
            from . import arabic_labels

            arabic_labels.install(self.iface)
            return arabic_labels.uninstall

        def selections():
            from . import selection_sets

            selection_sets.install(self.iface)
            return selection_sets.uninstall

        def table_functions():
            from . import table_tools

            table_tools.register_functions()
            return table_tools.unregister_functions

        def surfaces():
            from . import surfaces as mod

            return mod.install(self)

        def window_look():
            from . import window_look as mod

            return mod.install(self)

        def bar_look():
            from . import bar_look as mod

            return mod.install(self)

        def no_engine_help():
            from . import no_engine_help as guard

            return guard.install(self)

        def edit_guard():
            from . import edit_guard as guard

            guard.install(self)
            return guard.uninstall

        def spatial_rules():
            from .georules import guard as rules_guard

            rules_guard.install(self)
            return rules_guard.uninstall

        def shapefile_guard():  # two people on one shapefile, or a file replaced while it is being edited
            from . import shapefile_guard as guard

            guard.install(self)
            return guard.uninstall

        def dead_places():  # a project with layers on a computer that is off opens at once
            from . import dead_places as guard

            guard.install(self)
            return guard.uninstall

        def edit_crs_guard():  # a layer edited in another coordinate system than the map
            from . import edit_crs_guard as guard

            return guard.install(self)

        def column_keep():  # the values of a deleted field can be brought back
            from . import column_keep as guard

            return guard.install(self)

        def expression_mirror():  # Arabic in the engine's expression editor
            from .expr_mirror import hook

            return hook.install(self)

        def wheel_guard():  # scrolling a page never changes a drop-down or a number under the pointer
            from . import wheel_guard as guard

            return guard.install(self)

        def explain():
            from . import explain as explainer

            explainer.install(self)
            return explainer.uninstall

        def centred_windows():
            from . import centering

            return centering.install(self.iface)

        def vault():
            from . import vault as _vault

            return _vault.install(self)

        def locked_files():  # opens .bgpkg / .bproj (drag and drop, Open Project); the rest loads on first use
            from . import secure

            handlers = secure.install(self)
            return lambda: secure.uninstall(self, handlers)

        def layers_panel():
            from . import layers_panel as _layers

            return _layers.install(self)

        def map_stops():
            from . import stops

            return stops.install(self)

        def charter_language():
            def on_read(*_):
                if any(lyr.customProperty("biruni/charter", "") for lyr in QgsProject.instance().mapLayers().values()):
                    from .charter.apply import sync_language

                    sync_language()

            QgsProject.instance().readProject.connect(on_read)
            return lambda: QgsProject.instance().readProject.disconnect(on_read)

        def service_sign_in():
            def on_read(*_):
                from qgis.PyQt.QtCore import QTimer

                if any(lyr.customProperty("biruni/arcgis-connection", "") for lyr in QgsProject.instance().mapLayers().values()):
                    QTimer.singleShot(0, lambda: __import__("biruni.arcgis_services.layers", fromlist=["x"])
                                      .refresh_tokens(background=True))

            QgsProject.instance().readProject.connect(on_read)
            return lambda: QgsProject.instance().readProject.disconnect(on_read)

        def team_rooms():
            def on_read(*_):
                from qgis.PyQt.QtCore import QTimer

                if any(lyr.customProperty("biruni/team-layer", "") for lyr in QgsProject.instance().mapLayers().values()):
                    QTimer.singleShot(0, lambda: __import__("biruni.team.dock", fromlist=["x"]).on_project_read(self))

            def on_clear(*_):
                import sys

                team = sys.modules.get(f"{__package__}.team")
                if team is not None and team.current() is not None:
                    dock = sys.modules.get(f"{__package__}.team.dock")
                    if dock is not None and id(self) in dock._DOCK:
                        dock._DOCK[id(self)].attach(None)
                    from .team import session

                    session.close_room(team.current())

            QgsProject.instance().readProject.connect(on_read)
            # before the layers are deleted ("cleared" comes after: the room then let go of deleted layers and the
            # program crashed when it was closed with a room open)
            QgsProject.instance().aboutToBeCleared.connect(on_clear)

            def undo():
                QgsProject.instance().readProject.disconnect(on_read)
                QgsProject.instance().aboutToBeCleared.disconnect(on_clear)
            return undo

        def diwan():   # saves logged, and edits made by other programs found, in Diwan files
            from .diwan import live

            return live.install(self)

        def shapefile_arcs():   # a shapefile added with its arcs kept beside it: offer to bring them back
            from .shparc import ui

            return ui.install(self)

        def astrolabe():   # the disc of three rings: the map's right-click menu and F9
            from . import astrolabe as mod

            return mod.install(self)

        def field_photos_drive():
            def on_change(*_):
                import sys

                m = sys.modules.get(f"{__package__}.field_photos.dock")
                if m is not None:
                    m.on_project_changed(self)

            def resume(*_):
                from .field_photos import resume as mod

                mod.after_open(self)

            proj = QgsProject.instance()
            proj.readProject.connect(on_change)
            proj.cleared.connect(on_change)
            proj.readProject.connect(resume)
            resume()   # Biruni was started with a project file

            def undo():
                proj.readProject.disconnect(on_change)
                proj.cleared.disconnect(on_change)
                proj.readProject.disconnect(resume)

            return undo

        def received_commands():  # layer actions that came with a file wait for the user's "Allow"
            from . import received_commands as mod

            return mod.install(self)

        def symbol_paths():  # Biruni's symbols in a saved map still draw after its own folder was updated away
            from .map_studio import symbols

            return symbols.install()

        def python_gdal_tools():  # merge, polygonize ... also in an engine whose scripts were never written
            from . import gdal_tools

            return gdal_tools.install()

        def height_grid():  # Biruni's sea level model, before anything asks for a conversion of heights
            from .crs import heights

            return heights.install(self)

        def coordinate_record():  # which operation a project was saved with, and the question about Ain el Abd
            from .crs import record

            return record.install(self)

        def coordinate_doors():  # the engine's buttons for choosing a system open Biruni's window
            from .crs_ui import hook

            return hook.install(self)

        def tool_window():  # the window of a tool: Biruni's look, a check before the run, a result page after it
            from . import tool_window as mod

            return mod.install(self)

        def merge_engine():  # work that comes back from somebody else: one comparison for every road
            from . import merge3

            return merge3.install(self)

        def settings_window():  # Biruni's own Settings, for the program and the project
            from . import settings_ui

            return settings_ui.install(self)

        def sharing_doors():  # the three doors of sharing and the list of what is shared now
            from . import sharing_ui

            return sharing_ui.install(self)

        skip = set(filter(None, os.environ.get("BIRUNI_SKIP_EXTRAS", "").split(",")))  # for tracking down issues
        parts = (("height grid", height_grid), ("symbol paths", symbol_paths), ("received commands", received_commands), ("dead places", dead_places),
                 ("gdal tools", python_gdal_tools),
                 ("no engine help", no_engine_help), ("message bar look", bar_look),
                 ("window look", window_look),
                 ("engine icon theme", engine_icons.install_theme), ("engine icons", self._install_engine_icons),
                 ("menus", self._install_menus), ("autosave", autosave), ("area filter", area_filter),
                 ("explain", explain), ("arabic labels", arabic), ("selection sets", selections),
                 ("table functions", table_functions), ("edit guard", edit_guard), ("spatial rules", spatial_rules),
                 ("shapefile guard", shapefile_guard), ("wheel guard", wheel_guard), ("edit crs guard", edit_crs_guard),
                 ("column keep", column_keep), ("expression mirror", expression_mirror),
                 ("charter language", charter_language),
                 ("map stops", map_stops), ("centred windows", centred_windows), ("vault", vault),
                 ("layers panel", layers_panel), ("surfaces", surfaces), ("locked files", locked_files),
                 ("service sign-in", service_sign_in), ("team rooms", team_rooms), ("diwan", diwan),
                 ("astrolabe", astrolabe), ("shapefile arcs", shapefile_arcs),
                 ("field photos drive", field_photos_drive), ("coordinate record", coordinate_record),
                 ("coordinate doors", coordinate_doors), ("tool window", tool_window),
                                ("settings window", settings_window),
                 ("merge engine", merge_engine), ("sharing doors", sharing_doors))
        self._extra_unloads = [u for u in (self._optional(name, fn) for name, fn in parts
                                           if name.replace(" ", "_") not in skip) if u]
        for undo in (getattr(self, "_undo_texts", None), getattr(self, "_undo_guard", None)):
            if undo:
                self._extra_unloads.insert(0, undo)

    def _first_run_layout(self):
        """Contents (layers) on one side, catalogue (browser) on the other -
        the arrangement most desktop-GIS users already know."""
        layers = self.mw.findChild(QDockWidget, "Layers")
        browser = self.mw.findChild(QDockWidget, "Browser")
        if layers is None or browser is None:
            return
        self.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, browser)
        self.mw.tabifyDockWidget(browser, self.toolbox)
        layers.show()
        browser.show()  # the Vault takes its place a moment later (vault_for_browser)
        self.toolbox.show()
        browser.raise_()
        self.mw.resizeDocks([layers, browser], [320, 320], Qt.Orientation.Horizontal)

    def _install_shortcuts(self):
        """Ctrl+N / Ctrl+S go through Biruni so new and temporary maps become
        project folders (the QGIS actions keep working from the menus)."""
        self._shortcut_backup = {}
        self._own_actions = []
        for qgis_name, key, fn in (("mActionNewProject", "Ctrl+N", self.project.new_project),
                                   ("mActionSaveProject", "Ctrl+S", self.project.save)):
            qa = self.runner.qaction(qgis_name)
            seq = QKeySequence(key)
            if qa is not None:
                self._shortcut_backup[qa] = qa.shortcut()
                if not qa.shortcut().isEmpty():
                    seq = qa.shortcut()   # the user's own key for it
                qa.setShortcut(QKeySequence())
            own = QAction(self.mw)
            own.setObjectName("BiruniNew" if key == "Ctrl+N" else "BiruniSave")
            own.setShortcut(seq)
            # the main window only: an application-wide Ctrl+S makes the same key of the layout, model and
            # georeferencer windows ambiguous, and Qt then runs neither
            own.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            own.triggered.connect(lambda _=False, f=fn: f())
            self.mw.addAction(own)
            self._own_actions.append(own)
            self.runner.register_action(own)
        # F10 (as in Windows programs): the keyboard goes to the ribbon - ← / → tabs, Enter into the page,
        # Tab through its buttons, Esc back to the map
        f10 = QAction(self.mw)
        f10.setShortcut(QKeySequence("F10"))
        f10.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        f10.triggered.connect(lambda: self.shell.ribbon.focus_tabs() if self.shell and self.shell.ribbon else None)
        self.mw.addAction(f10)
        self._own_actions.append(f10)
        # a hidden engine action without a job of its own holds Ctrl+M too, so New Map View never opened
        catch = self.mw.findChild(QAction, "actionActionCatchForCustomization")
        if catch is not None and not catch.shortcut().isEmpty():
            self._shortcut_backup[catch] = catch.shortcut()
            catch.setShortcut(QKeySequence())

    def _start_crash_log(self):
        from . import crashlog

        found = crashlog.start()
        QgsApplication.instance().aboutToQuit.connect(crashlog.stop)  # a normal exit, even without unload
        return found

    def unload(self):
        from . import crashlog
        from .support import quiet_updates

        quiet_updates()   # first: a late import while closing must not touch the updates (support.quiet_updates)
        crashlog.stop()
        self._optional("backup", lambda: __import__("biruni.backup.schedule", fromlist=["x"]).stop(self))

        for name in ("_locks_window", "_system_health_dialog"):      # windows that stay open beside the map
            win = getattr(self, name, None)
            if win is not None:
                self._optional(name, win.close)
        if getattr(self, "pane_tabs", None) is not None:
            self.pane_tabs.unload()
        try:
            self.iface.initializationCompleted.disconnect(self._on_initialized)
        except TypeError:
            pass
        for qa, seq in getattr(self, "_shortcut_backup", {}).items():
            qa.setShortcut(seq)
        for a in getattr(self, "_own_actions", []):
            self.mw.removeAction(a)
            a.deleteLater()
        for undo in reversed(getattr(self, "_extra_unloads", [])):
            self._optional("unload", undo)
        for part in (self.activity, self.start, self.shell, self.branding, self.project, self.history,
                     self.support):
            if part is not None:
                part.unload()
        if self.drop_handler is not None:
            self.iface.unregisterCustomDropHandler(self.drop_handler)
        if self.locator_filter is not None:
            self.iface.deregisterLocatorFilter(self.locator_filter)
        if self.arcgis_handlers is not None:
            from .arcgis import ui as arcgis_ui

            arcgis_ui.uninstall(self, self.arcgis_handlers)
        for dock in self.docks:
            if hasattr(dock, "shutdown"):
                dock.shutdown()
            self.mw.removeDockWidget(dock)
            dock.deleteLater()
        import sys

        field_photos = sys.modules.get(f"{__package__}.field_photos.dock")  # only when it was opened
        if field_photos is not None:
            field_photos.close_dock(self)
        create_pane = sys.modules.get(f"{__package__}.editing.create_pane")
        if create_pane is not None:
            create_pane.close_pane(self)
        modify_pane = sys.modules.get(f"{__package__}.editing.modify_pane")
        if modify_pane is not None:
            modify_pane.close_pane(self)
        live_share = sys.modules.get(f"{__package__}.live_share.dock")
        if live_share is not None:
            live_share.close_dock(self)
        fleet_dock = sys.modules.get(f"{__package__}.fleet.dock")
        if fleet_dock is not None:
            fleet_dock.close_dock(self)
        phone_hub = sys.modules.get(f"{__package__}.phone_hub.dock")
        if phone_hub is not None:
            phone_hub.close_dock(self)
        diwan_dock = sys.modules.get(f"{__package__}.diwan.dock")
        if diwan_dock is not None:
            diwan_dock.close_dock(self)
        team_dock = sys.modules.get(f"{__package__}.team.dock")
        if team_dock is not None:
            team_dock.close_dock(self)
        verify_file = sys.modules.get(f"{__package__}.verify_file")
        if verify_file is not None:
            verify_file.close_ui(self)
        if self.tracking is not None:
            self.tracking.shutdown()
            self.mw.removeDockWidget(self.tracking)
            self.tracking.deleteLater()
        if self.toolbox is not None:
            self.mw.removeDockWidget(self.toolbox)
            self.toolbox.deleteLater()
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)

    def _on_theme_changed(self):
        if self.shell and self.shell.ribbon:
            self.shell.ribbon.refresh_theme()
        if self.start:
            self.start.refresh_theme()
        if self.toolbox:
            self.toolbox.refresh_theme()
        if self.tracking:
            self.tracking.refresh_theme()
        # every panel, also the ones that open later and are not in self.docks (Field Photos, Phone, Team...): they
        # kept their light cards under the dark theme's pale text
        from qgis.PyQt.QtWidgets import QDockWidget

        done = {id(self.toolbox), id(self.tracking), id(self.start)}
        for dock in list(self.docks) + self.mw.findChildren(QDockWidget):
            if id(dock) in done or not hasattr(dock, "refresh_theme"):
                continue
            done.add(id(dock))
            self._optional("theme", dock.refresh_theme)

    # ---- ribbon layout -------------------------------------------------
    def rebuild_sharing_ribbon(self):
        """Build the ribbon again after the choice "doors / the old buttons" changed."""
        r = self.shell.ribbon
        self.build_ribbon(r)
        r.keep_shown_tab()
        r.refresh_theme()

    def build_ribbon(self, r):
        # the sharing buttons: three doors (redesign R5), or the buttons of before, exactly
        try:
            from . import sharing_ui

            doors = sharing_ui.enabled() and sharing_ui.ribbon_mode() == "doors"
        except Exception:  # noqa: BLE001 - the old buttons always work
            doors = False
        home = r.add_tab("home", "Home")
        g = r.group(home, "Project")
        g.large("new_project")
        g.smalls("open", "save", "project_folder")
        g.smalls("history_versions", "rename_project")
        g.smalls("project_doctor", "system_health", "who_locks")
        g = r.group(home, "Navigate")
        for cid in ("pan", "zoom_in", "zoom_out", "full_extent", "zoom_layer"):
            g.large(cid)
        g.smalls("zoom_selection", "zoom_prev", "zoom_next")
        g.large("map_stops")
        g.smalls("refresh", "new_stop", "manage_stops")
        g = r.group(home, "Layers")
        g.large("add_data")
        g.large("basemap")
        g.large("vault")
        g = r.group(home, "Selection")
        g.large("select")
        g.smalls("select_expr", "select_location", "select_all")
        g.smalls("invert_selection", "clear_selection")
        g.large("saved_selections")
        g.smalls("select_previous", "select_next")
        g.large("spatial_filter")
        g.smalls("spatial_filter_clear", "feature_counts")
        g = r.group(home, "Astrolabe")
        g.large("astrolabe")
        g.smalls("astrolabe_repeat")
        g = r.group(home, "Inquiry")
        g.large("identify")
        g.large("measure")
        g.large("attribute_table")
        g.smalls("statistics", "map_tips", "coords")
        g = r.group(home, "Coordinates")
        g.large("map_crs")
        g.large("crs_truth")
        g.smalls("layer_crs", "convert_crs", "crs_doctor")
        g = r.group(home, "Learn")
        g.large("learn")

        data = r.add_tab("data", "Data")
        g = r.group(data, "Add")
        g.large("add_data")
        g.large("smart_table")
        g.large("my_country")
        g.smalls("add_postgis", "add_wms", "add_wfs")
        g.smalls("add_xyz", "open_arcgis", "import_kml")
        g = r.group(data, "Field work")          # near the start: the groups at the end fold first
        if doors:
            g.large("share_field")
        else:
            g.large("phone_hub")
            g.large("phone_gps")
            g.large("field_photos")
            g.large("vehicles")
        g.smalls("import_track", "export_track", "gnss_post")
        g.smalls("gnss_quality", "photos_to_points", "whatsapp_points")
        if not doors:
            g.smalls("qfield_send", "qfield_back")
        g = r.group(data, "From ArcGIS")
        for cid in ("from_pro", "migrate_scan", "import_models", "run_arcpy", "export_aprx", "arcgis_services"):
            if cid in CATALOG:  # parts still being added are left out
                g.large(cid)
        g.smalls("export_mapx", "export_lyrx", "import_pagx")
        g.smalls("arcgis_sync", "arcgis_signin")
        g.smalls("repair_sources", "export_gdb")
        g = r.group(data, "Open Data")
        g.large("open_data")
        g.smalls("osm_download", "overture", "dem_download")
        g.smalls("public_services", "custom_cadastre")
        g = r.group(data, "Create")
        g.large("new_layer")
        g = r.group(data, "CAD & Imagery")
        g.large("cad_to_gis")
        g.large("georeferencer")
        g.smalls("dwg_import", "cad_georef", "georef_pdf")
        g.smalls("dwg_open", "dwg_save", "dwg_save_dxf")
        g.smalls("quick_align", "lines_to_plots", "scan_parcels")
        g.smalls("indoor_map", "indoor_route")
        g.smalls("indoor_send", "indoor_codes", "import_fieldbook")
        g.large("cad_more")
        g = r.group(data, "Project Data")
        g.large("diwan")
        g.smalls("returns_record")
        g.smalls("store_temporary", "consolidate", "package")
        g.smalls("package_health")

        edit = r.add_tab("edit", "Edit")
        g = r.group(edit, "Session")
        g.large("toggle_edit")
        g.large("save_edits")
        g.large("undo")
        g.smalls("redo", "review_save")
        g = r.group(edit, "Features")
        g.large("create_features")
        g.large("modify_features")
        g.large("delete")
        g.smalls("vertex_tool", "move", "more_edit")
        g = r.group(edit, "Geometry")
        g.smalls("split", "merge", "reshape")
        g.smalls("shape_tools")
        g = r.group(edit, "Snapping")
        g.large("snapping")
        g = r.group(edit, "Precision")
        g.large("cad_tools")
        g = r.group(edit, "Attributes")
        g.large("field_calc")
        g.large("table_tools")
        g.smalls("multi_edit")
        g = r.group(edit, "Data Charter")
        g.large("data_charter")
        g.smalls("charter_learn", "geo_rules")
        g = r.group(edit, "Survey")
        g.large("cogo")
        g.large("parcel_tools")
        g.smalls("subdivide", "traverse_table", "survey_more")

        ana = r.add_tab("analysis", "Analysis")
        g = r.group(ana, "Geoprocessing")
        g.large("toolbox")
        g.smalls("vector_tools", "join_tools", "number_features")
        g = r.group(ana, "Measure")
        g.large("geometry_attributes")
        g.smalls("volume_tools", "dem_contours_slope", "raster_calc")
        g = r.group(ana, "Spatial Statistics")
        g.large("ss_advisor")
        g.large("ss_hotspots")
        g.smalls("ss_patterns", "ss_regression")
        g = r.group(ana, "Networks & Water")
        g.large("closest_facility")
        g.smalls("network_tools", "water_tools")
        g = r.group(ana, "Engineering Office")
        g.large("quantities")
        g.large("guess_crs")
        g.smalls("setbacks", "arabic_join")
        g = r.group(ana, "Automation")
        g.large("model_designer")
        g.large("history_tools")

        qa = r.add_tab("quality", "Quality")
        g = r.group(qa, "Check")
        g.large("check_data")
        g.large("charter_health")
        g.large("more_checks")
        g = r.group(qa, "Clean")
        g.large("clean_table")
        g.large("arabic_text_doctor")
        g.large("convert_dates")
        g.large("spell_values")
        g = r.group(qa, "Compare & Deliver")
        g.large("compare_layers")
        g.large("delivery_check")
        g = r.group(qa, "Geometry")
        g.large("check_validity")
        g.large("fix_geometries")
        g.smalls("remove_duplicates", "remove_null")
        g = r.group(qa, "Coverage")
        g.large("overlaps_gaps")
        g.large("coverage_doctor")
        g = r.group(qa, "Topology")
        g.large("topology_rules")
        g = r.group(qa, "Peer Review")
        g.large("review_draw")
        g.smalls("review_mine", "review_results")

        share = r.add_tab("share", "Share")
        g = r.group(share, "Picture or PDF")
        g.large("map_studio")
        g.large("map_book")
        g.large("map_picture")
        g.smalls("map_sheet", "layout_manager", "live_qr")
        g = r.group(share, "Map Design")
        g.large("thematic")
        g.smalls("map_products", "label_tools", "style_tools")
        if doors:
            g = r.group(share, "Share with")
            for cid in ("share_field", "share_team", "share_client", "shared_now"):
                g.large(cid)
        else:
            g = r.group(share, "Interactive Map")
            g.large("publish_map")
            g.large("live_share")
            g.large("web_map")
        g = r.group(share, "Dashboard")
        g.large("dashboard")
        g = r.group(share, "Export Data")
        g.large("export_layers")
        g = r.group(share, "Reports")
        g.smalls("activity_report", "timesheet")

        team = r.add_tab("team", "Teamwork")
        g = r.group(team, "Team Room")
        if doors:
            g.large("share_team")
            g.smalls("shared_now")
        else:
            g.large("team_room")
            g.smalls("team_pigeon", "team_vault")
        g = r.group(team, "Review & Match")
        if doors:
            g.large("conflate_match")
        else:
            g.large("review_send")
            g.smalls("sales_map", "conflate_match")
            g = r.group(team, "Publish Services")
            g.large("map_service")
        g = r.group(team, "Protect")
        g.large("lock_data")
        g.smalls("open_locked")
        g = r.group(team, "Delivery & Verify")
        g.large("copies_compare")
        g.large("copies_certificate")
        g.large("verify_file")
        g.large("seal_files")

        view = r.add_tab("view", "View")
        g = r.group(view, "Panels")
        g.smalls("panel_layers", "panel_vault", "panel_styling")
        g.smalls("panels_more")
        g = r.group(view, "Display")
        g.large("full_screen")
        g.large("map_only")
        g = r.group(view, "Performance")
        g.large("light_mode")
        g.smalls("autosave", "free_memory")
        g = r.group(view, "Interface")
        g.large("options")
        g.large("advanced")
        g = r.group(view, "Help")
        g.smalls("report_problem", "check_updates", "about")

        r.add_tab("plugins", "Plugins")
        self.build_plugins_tab(r)

    def build_plugins_tab(self, r=None):
        r = r or self.shell.ribbon
        r.clear_page("plugins")
        page = r.pages["plugins"]
        g = r.group(page, "Manage")
        g.large("plugins")
        g.large("python")
        known = {CATALOG[c].action for c in CATALOG if CATALOG[c].action}
        found = False
        for tb in [t for t in self.mw.findChildren(QToolBar) if t.parent() is self.mw]:
            name = tb.objectName()
            if name == "BiruniRibbonBar" or (name in CORE_TOOLBARS and name not in PLUGIN_HOST_TOOLBARS):
                continue
            # Core QGIS actions are named "mAction…"; plugin actions are not.
            acts = [a for a in tb.actions()
                    if not a.isSeparator() and not isinstance(a, QWidgetAction)
                    and a.objectName() not in known and not a.objectName().startswith("mAction")]
            if not acts:
                continue
            found = True
            grp = r.group(page, tb.windowTitle() or name)
            for a in acts:
                b = QToolButton()
                b.setObjectName("RibbonLarge")
                b.setDefaultAction(a)
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                b.setIconSize(QSize(24, 24))
                b.setMaximumWidth(96)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                grp.custom(b)
        if not found:
            grp = r.group(page, "Installed")
            hint = QLabel(tr("Tools from plugins you install will appear here."))
            hint.setObjectName("RibbonCaption")
            hint.setContentsMargins(8, 0, 8, 0)
            grp.custom(hint)
        r.refresh_theme()

    def on_tab_shown(self, key):
        if key == "plugins":
            self.build_plugins_tab()

    # ---- menus ---------------------------------------------------------
    def _install_engine_icons(self):
        return engine_icons.install(self)

    def _install_menus(self):
        return host_for(self).teardown

    def build_file_menu(self):
        return BuiltMenu(self, "file", self.mw)

    def fill_theme_menu(self, m):
        fill_plain(self, m, "theme")

    def fill_workbench_menu(self, m):
        fill_plain(self, m, "workspace")

    def choose_workbench(self, name):
        """Rebuild the ribbon at once with the workspace ``name``, and remember it."""
        from . import workbench

        workbench.set_current(name)
        r = self.shell.ribbon
        r.use_workbench(name)
        self.build_ribbon(r)
        r.keep_shown_tab()
        r.refresh_theme()

    def fill_language_menu(self, m):
        fill_plain(self, m, "language")

    def fill_help_menu(self, m):
        fill_plain(self, m, "help")

    def fill_all_menus(self, m):
        fill_plain(self, m, "all")

    def fill_basemap_menu(self, m):
        fill_plain(self, m, "basemap")

    # ---- basemaps ------------------------------------------------------
    def add_basemap(self, key, zoom_world=False):
        spec = next((b for b in BASEMAPS if b[0] == key), None)
        if spec is None:
            return None
        _, name, url, zmax, attribution = spec
        uri = QgsDataSourceUri()
        uri.setParam("type", "xyz")
        uri.setParam("url", url)
        uri.setParam("zmin", "0")
        uri.setParam("zmax", str(zmax))
        layer = QgsRasterLayer(bytes(uri.encodedUri()).decode(), name, "wms")
        if not layer.isValid():
            self.iface.messageBar().pushWarning(APP_NAME, bar_text(
                tr("Could not load the basemap {n}.").format(n=name)))
            return None
        try:
            layer.serverProperties().setAttribution(attribution)
        except AttributeError:
            pass
        prj = QgsProject.instance()
        first = not prj.mapLayers()
        # an empty map with no system (or degrees) takes the basemap's; one the user set up in metres is kept
        switch = first and (not prj.crs().isValid() or prj.crs().isGeographic())
        if switch:
            prj.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
            self.iface.messageBar().pushInfo(APP_NAME, tr(
                "The map now uses Web Mercator for the basemap: distances and areas on it read too large. After "
                "adding your data, choose the right zone with «Why Don't My Layers Line Up?»."))
        prj.addMapLayer(layer, False)
        prj.layerTreeRoot().addLayer(layer)  # bottom of the layer list
        if (zoom_world or first) and prj.crs().authid() == "EPSG:3857":   # the numbers below are Web Mercator
            canvas = self.iface.mapCanvas()
            canvas.setExtent(QgsRectangle(-17000000, -7000000, 17000000, 11500000))
            canvas.refresh()
        return layer

    # ---- language / restart --------------------------------------------
    def change_language(self, code):
        if code == i18n.current_code():
            return
        i18n.set_language(code)
        if self.start and getattr(self.start, "lang_combo", None) is not None:
            self.start.lang_combo.setCurrentIndex(max(0, self.start.lang_combo.findData(code)))
        if not i18n.has_qgis_translation(code):
            QMessageBox.information(self.mw, APP_NAME, tr("Some menus and dialogs of the engine have no translation in this "
                                                          "language and will stay in English."))
        r = QMessageBox.question(
            self.mw, APP_NAME, tr("The new language will be used after Biruni GIS restarts. Restart now?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r == QMessageBox.StandardButton.Yes:
            self.restart()

    def restart(self):
        launcher = os.environ.get("BIRUNI_LAUNCHER")
        if not launcher or not os.path.exists(launcher):
            return
        self._restart_cmd = launcher
        app = QApplication.instance()
        app.aboutToQuit.connect(self._spawn_launcher)
        ex = self.runner.qaction("mActionExit")
        if ex is not None:
            ex.trigger()
        # If the user cancelled the exit (e.g. at the save prompt), forget the restart.
        QTimer.singleShot(2000, self._cancel_restart)

    def _spawn_launcher(self):
        if self._restart_cmd:
            from .support import start_launcher   # without the closing process's no-updates mark

            start_launcher(self._restart_cmd)

    def _cancel_restart(self):
        try:
            QApplication.instance().aboutToQuit.disconnect(self._spawn_launcher)
        except TypeError:
            pass
        self._restart_cmd = None
