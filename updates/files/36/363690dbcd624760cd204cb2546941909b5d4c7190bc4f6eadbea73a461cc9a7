"""Reversible takeover of the map controls inside QgsStatusBar."""
from qgis.core import QgsMessageLog, QgsProject, QgsSettings
from qgis.gui import QgsProjectionSelectionDialog, QgsStatusBar
from qgis.PyQt.QtCore import QEvent, QTimer
from qgis.PyQt.QtWidgets import QApplication, QBoxLayout, QLineEdit, QMenu, QMessageBox, QWidget

from .. import edit_guard, icons
from ..i18n import tr
from ..ui_kit import safe, tokens, takeover
from ..version import APP_NAME
from . import feed
from .menus import HIDDEN, Menus
from .navigation import Navigation
from .segments import ITEMS, Segment
from .selection import Selection

STOCK = ("mCoordsEdit", "mScaleWidget", "mMagnifierWidget", "mRotationLabel", "mRotationEdit",
         "mRenderSuppressionCBox", "mOntheFlyProjectionStatusButton")
CLASSES = ("QgsStatusBarCoordinatesWidget", "QgsStatusBarScaleWidget", "QgsStatusBarMagnifierWidget")


class Strip(QWidget, Navigation, Menus, Selection):
    def __init__(self, plugin):
        host = plugin.iface.statusBarIface()
        super().__init__(host)
        self.plugin, self.host, self.canvas = plugin, host, plugin.iface.mapCanvas()
        self.setObjectName("BiruniStatus")
        self.closed = self.installed = self.editable = self.offline = False
        self.dirty = self.count = 0
        self.manual, self.total = False, ""
        self.choice_menu = self.editor = self.jobs = None
        self.task_style = self.log_icon = self.message_style = None
        self.connections = safe.Connections()
        self.stock = takeover.Hidden()
        self.timers, self.parts, self.watches, self.online_layers = [], {}, {}, set()
        self.hidden = set(QgsSettings().value(HIDDEN, [], type=list) or []) - {"more"}
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(0)
        self.row.setSizeConstraint(QBoxLayout.SizeConstraint.SetNoConstraint)

    def timer(self, delay, slot):
        timer = QTimer(self)
        timer.setInterval(delay)
        timer.setSingleShot(True)
        timer.timeout.connect(slot)
        self.timers.append(timer)
        return timer

    def install(self):
        for w in self.host.findChildren(QWidget):
            if w.objectName() in STOCK or w.metaObject().className() in CLASSES:
                self.stock.hide(w)
            elif w.metaObject().className() == "QgsTaskManagerStatusBarWidget":
                self.task_style = w.styleSheet(), w.toolTip()
            elif w.objectName() == "mMessageLogViewerButton":
                self.log_icon = w.icon()
        for key in ITEMS:
            self.parts[key] = Segment(self, key)
            self.row.addWidget(self.parts[key])
        self.setup_navigation()
        self.setup_selection()
        self.edit_timer = self.timer(0, self.edits_changed)
        self.init_timer = self.timer(0, self.finish_setup)
        project = QgsProject.instance()
        for signal, slot in ((project.layersAdded, self.added), (project.layersWillBeRemoved, self.removing),
                             (project.snappingConfigChanged, self.snap_changed), (feed.bus.changed, self.published)):
            self.connections.connect(signal, slot)
        self.added(project.mapLayers().values())
        message = self.message_line()
        if message:
            self.message_style = message.styleSheet()
        self.colors = tokens.tokens(self.plugin)
        tokens.theme_listen(self.plugin, self.theme_changed)
        self.refresh(*ITEMS)
        self.host.installEventFilter(self)
        self.host.addPermanentWidget(self, 0, QgsStatusBar.Anchor.AnchorRight)
        self.installed = True
        self.show()
        self.init_timer.start()

    def task(self):
        return next((w for w in self.host.findChildren(QWidget)
                     if w.metaObject().className() == "QgsTaskManagerStatusBarWidget"), None)

    def log_button(self):
        return self.host.findChild(QWidget, "mMessageLogViewerButton")

    def message_line(self):
        return next((w for w in self.host.findChildren(QLineEdit)
                     if w.parentWidget() is self.host and not w.objectName()), None)

    def theme_changed(self):
        if self.closed:
            return
        t = self.colors = tokens.tokens(self.plugin)
        if self.message_style is not None:
            message = self.message_line()
            if message:
                message.setStyleSheet(self.message_style + f"\nQLineEdit {{ color: {t['text']}; }}")
        if self.log_icon is not None and self.log_button():
            self.log_button().setIcon(icons.icon("message-2", t["icon"]))
        if self.task_style is not None:
            task = self.task()
            if task:
                task.setToolTip(tr("Running tools"))
                task.setStyleSheet(self.task_style[0] + f"""
                    QProgressBar {{background:{t['accent_soft']}; color:{t['text']}; border:none; border-radius:3px;}}
                    QProgressBar::chunk {{background:{t['accent']}; border-radius:3px;}}""")
        self.update()

    def finish_setup(self):
        if self.closed:
            return
        from qgis.PyQt.QtNetwork import QNetworkInformation
        self.theme_changed()
        if QNetworkInformation.loadDefaultBackend():
            info = QNetworkInformation.instance()
            self.connections.connect(info.reachabilityChanged, self.network)
            self.network(info.reachability())

    def network(self, state):
        if not self.closed:
            from qgis.PyQt.QtNetwork import QNetworkInformation
            r = QNetworkInformation.Reachability
            self.offline = state in (r.Disconnected, r.Local, r.Site)
            self.refresh("offline")

    def published(self, key):
        if not self.closed:
            self.refresh(key, "offline")

    def added(self, layers):
        if self.closed:
            return
        for layer in layers:
            lid = layer.id()
            if lid in self.watches:
                continue
            hooks = self.watches[lid] = safe.Connections()
            if layer.providerType() in ("wms", "wfs", "WFS", "arcgisfeatureserver", "arcgismapserver") or any(
                    prefix in layer.source().lower() for prefix in ("http://", "https://", "https%3a", "http%3a")):
                self.online_layers.add(lid)
            if hasattr(layer, "selectionChanged"):
                hooks.connect(layer.selectionChanged, self.selection_changed)
                for signal in (layer.editingStarted, layer.editingStopped, layer.layerModified,
                               layer.afterCommitChanges, layer.afterRollBack):
                    hooks.connect(signal, self.schedule_edits)
        self.schedule_edits()
        self.selection_changed()

    def removing(self, ids):
        if self.closed:
            return
        for lid in ids:
            if lid in self.watches:
                self.watches.pop(lid).close()
            self.online_layers.discard(lid)
        self.schedule_edits()
        self.selection_changed()

    def schedule_edits(self, *_):
        if not self.closed:
            self.edit_timer.start()

    def edits_changed(self):
        if self.closed:
            return
        try:
            self.editable = any(layer.isEditable() for layer in QgsProject.instance().mapLayers().values())
            self.dirty = len(edit_guard.unsaved_edit_layers())
        except Exception as exc:
            self.disable("edits", exc)
        self.refresh("edits", "snap", "offline")

    def snap_changed(self, *_):
        if not self.closed:
            self.refresh("snap")

    def save(self):
        names = {l.id(): l.name() for l in edit_guard.unsaved_edit_layers()}
        question = tr("Save edits to these layers?") + "\n" + ", ".join(names.values())
        if names and QMessageBox.question(self.window(), APP_NAME, question) == QMessageBox.StandardButton.Yes:
            if self.closed:
                return
            _, errors = edit_guard.save_all([l for l in edit_guard.unsaved_edit_layers() if l.id() in names])
            self.schedule_edits()
            if errors:
                QMessageBox.warning(self.window(), APP_NAME, "\n".join(f"{n}: {e}" for n, e in errors))

    def activate(self, key):
        if self.closed:
            return
        try:
            if key in ("scale", "more"):
                self.popup(key)
            elif key == "coords":
                self.cycle()
            elif key == "copy":
                QApplication.clipboard().setText(self.position.strip("\u2066\u2069"))
            elif key == "goto":
                self.begin_address()
            elif key == "crs":
                dialog = QgsProjectionSelectionDialog(self)
                try:
                    dialog.setCrs(self.canvas.mapSettings().destinationCrs())
                    if dialog.exec() and not self.closed and dialog.crs().isValid():
                        QgsProject.instance().setCrs(dialog.crs())
                finally:
                    if safe.alive(dialog):
                        dialog.deleteLater()
            elif key == "rotation":
                self.rotate(0)
            elif key == "edits":
                self.save()
            elif key == "snap":
                project = QgsProject.instance()
                config = project.snappingConfig()
                config.setEnabled(not config.enabled())
                project.setSnappingConfig(config)
            elif key in ("team", "phones"):
                from ..commands import CATALOG
                self.plugin.runner.execute(CATALOG["team_room" if key == "team" else "field_photos"])
            elif key == "log" and self.log_button():
                self.log_button().click()
            elif key == "selection" and self.manual:
                self.recount(True)
            elif key in ("selection", "offline"):
                self.host.showMessage(self.parts[key].toolTip(), 5000)
        except Exception as exc:
            self.disable(key, exc)

    def disable(self, key, exc):
        if key in self.parts:
            if self.parts[key].failed:
                return
            self.parts[key].failed = True
            self.parts[key].hide()
        QgsMessageLog.logMessage(f"Status bar ({key}): {exc}", "Biruni")

    def refresh(self, *keys):
        for key in keys:
            try:
                self.parts[key].refresh()
            except Exception as exc:
                self.disable(key, exc)
        self.fit()

    def eventFilter(self, obj, event):
        if not self.closed and obj is self.host and event.type() == QEvent.Type.Resize:
            self.fit()
        return False

    def fit(self):
        if self.closed:
            return
        # Reserve room for the engine's message, task button and render progress.
        budget = max(60, self.host.width() - 210)
        height = max(28, self.fontMetrics().height() + 10)
        editing = self.editor is not None and not self.editor.isHidden()
        widths = {}
        for key, item in self.parts.items():
            item.compact = False
            if key in ("copy", "goto", "coords") and (editing or "coords" in self.hidden):
                continue
            if item.needed() and key not in self.hidden:
                widths[key] = item.width_for()
        if editing:
            widths["editor"] = min(300, budget - 36)
            self.editor.setFixedWidth(widths["editor"])
        self.overflow = []
        for key in ("phones", "team", "snap", "selection", "crs", "edits", "offline", "rotation",
                    "selection", "crs", "scale", "edits", "copy", "goto", "coords"):
            if sum(widths.values()) <= budget:
                break
            if key not in widths:
                continue
            item = self.parts[key]
            if item.short and not item.compact:
                item.compact = True
                widths[key] = item.width_for(True)
                if item.dim:
                    self.overflow.append(key)
            else:
                del widths[key]
                if key not in self.overflow and key != "goto":
                    self.overflow.append(key)
        for key, item in self.parts.items():
            if key in widths:
                item.setFixedSize(widths[key], height)
            item.setVisible(key in widths)
        self.setFixedSize(sum(widths.values()), height)
        self.update()

    def teardown(self):
        if self.closed:
            return
        self.closed = True
        tokens.theme_unlisten(self.plugin, self.theme_changed)
        if not safe.alive(self):
            return
        for timer in self.timers:
            timer.stop()
        if self.jobs:
            self.jobs.teardown()
        self.connections.close()
        for hooks in self.watches.values():
            hooks.close()
        self.watches.clear()
        for menu in self.findChildren(QMenu):
            menu.hide()
        self.stock.restore()
        if safe.alive(self.host):
            self.host.removeEventFilter(self)
            if self.message_style is not None:
                message = self.message_line()
                if message:
                    message.setStyleSheet(self.message_style)
            if self.log_icon is not None and self.log_button():
                self.log_button().setIcon(self.log_icon)
            if self.task_style is not None:
                task = self.task()
                if task:
                    task.setStyleSheet(self.task_style[0])
                    task.setToolTip(self.task_style[1])
            if self.installed:
                self.host.removeWidget(self)
        self.hide()
        self.deleteLater()
