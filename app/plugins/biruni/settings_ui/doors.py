"""The stand-ins for the engine's actions and the strip in the engine's windows (lane A).

The two engine actions (Options, Project Properties) are replaced in every menu and toolbar by ours, with their
shortcuts; the hidden engine actions can still be triggered. The engine's windows that are opened from inside the engine
get a line at the top that leads to Biruni's Settings. They are looked at when they open (a modal window blocks the main
window at that moment) and, as in ``crs_ui.hook``, when they get the focus."""
from qgis.PyQt.QtCore import QEvent, QObject, QTimer
from qgis.PyQt.QtWidgets import QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from .. import icons
from ..i18n import tr
from ..ui_kit import safe, tokens as tk
from ..ui_kit.takeover import ActionStandIn
from . import store

STRIP = "BiruniSettingsStrip"
WINDOWS = {"QgsOptions": False, "QgsProjectProperties": True}      # class of the engine's window -> a project's


def _strip_qss(t):
    return (f"QFrame#{STRIP} {{ background: {t['accent_soft']}; border: none; "
            f"border-bottom: 1px solid {t['border']}; }} QFrame#{STRIP} QLabel {{ color: {t['text']}; "
            f"background: transparent; }}")


class Strip(QFrame):
    """One line at the top of an engine window."""

    def __init__(self, dialog, plugin, project):
        super().__init__(dialog)
        self.setObjectName(STRIP)
        self.plugin = plugin
        self.project = project
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        text = QLabel(tr("This is the engine's own window. Press OK to keep what you change here."))
        text.setWordWrap(True)
        lay.addWidget(text, 1)
        self.button = QPushButton(tr("Cancel and open Biruni's Settings"))
        self.button.setAutoDefault(False)
        self.button.setToolTip(tr("Closes this window without saving its changes."))
        self.button.clicked.connect(self.go)
        lay.addWidget(self.button)
        self.setStyleSheet(_strip_qss(tk.tokens(plugin)))

    def go(self, _checked=False):
        from . import back_to_ours

        try:
            back_to_ours(self.plugin, self.window(), self.project)
        except Exception as exc:  # noqa: BLE001 - the engine's window stays as it is
            store.log("settings: strip", exc)


def add_strip(dialog, plugin, project):
    """Puts the line into an engine window, once. -> True when it has one."""
    if dialog.findChild(QFrame, STRIP) is not None:
        return True
    layout = dialog.layout()
    if layout is None or layout.menuBar() is not None:
        return False
    strip = Strip(dialog, plugin, project)
    layout.setMenuBar(strip)            # above the content, whatever kind of layout it is
    strip.show()                        # the window may be on the screen already
    layout.invalidate()
    layout.activate()
    return True


class _Blocked(QObject):
    """Tells when a modal window opens over the main window, whether or not that window gets the focus."""

    def __init__(self, parent, then):
        super().__init__(parent)
        self.then = then

    def eventFilter(self, _obj, event):  # noqa: N802
        if event.type() == QEvent.Type.WindowBlocked:
            QTimer.singleShot(0, self.then)
        return False


class Doors(QObject):
    def __init__(self, plugin):
        mw = plugin.iface.mainWindow()
        super().__init__(mw)
        self.plugin = plugin
        self.stand_ins = []
        for engine_name, text, icon, slot in (
                ("mActionOptions", tr("Settings"), "settings", self.open_settings),
                ("mActionProjectProperties", tr("Project settings"), "adjustments-horizontal", self.open_project)):
            try:
                ink = tk.tokens(plugin)["icon"]
                stand = ActionStandIn(plugin, engine_name, text, icons.icon(icon, ink), slot)
                stand.icon_name = icon
                self.stand_ins.append(stand)
            except Exception as exc:  # noqa: BLE001 - the engine's entry stays
                store.log("settings: stand-in " + engine_name, exc)
        self.blocked = _Blocked(self, self.look_all)
        mw.winId()                                   # the native window is what Qt tells, not the widget
        self.handle = mw.windowHandle()
        self.handle.installEventFilter(self.blocked)
        QApplication.instance().focusWindowChanged.connect(self.on_window)
        QApplication.instance().focusChanged.connect(self.on_focus)     # a window that is not activated still
        tk.theme_listen(plugin, self.recolour)

    def open_settings(self):
        from . import open as open_window

        open_window(self.plugin)

    def open_project(self):
        from . import open as open_window

        open_window(self.plugin, project=True)

    def recolour(self):
        try:
            t = tk.tokens(self.plugin)
            for stand in self.stand_ins:
                stand.action.setIcon(icons.icon(stand.icon_name, t["icon"]))
            for top in QApplication.topLevelWidgets():
                strip = top.findChild(QFrame, STRIP)
                if strip is not None:
                    strip.setStyleSheet(_strip_qss(t))
        except Exception as exc:  # noqa: BLE001
            store.log("settings: theme of the doors", exc)

    def on_window(self, win):
        """``win``: the QWindow that got the focus."""
        if win is None:
            return
        try:
            widget = QWidget.find(int(win.winId()))
            if widget is not None:
                self._look(widget)
        except Exception as exc:  # noqa: BLE001 - a slot must not raise into Qt
            store.log("settings: engine window", exc)

    def on_focus(self, _old, new):
        if new is None:
            return
        try:
            self._look(new.window())
        except Exception as exc:  # noqa: BLE001
            store.log("settings: engine window", exc)

    def look_all(self):
        """Every engine window that is open now."""
        try:
            for top in QApplication.topLevelWidgets():
                if top.isVisible():
                    self._look(top)
        except Exception as exc:  # noqa: BLE001 - a slot must not raise into Qt
            store.log("settings: engine window", exc)

    def _look(self, widget):
        project = WINDOWS.get(widget.metaObject().className())
        if project is not None:
            add_strip(widget, self.plugin, project)

    def remove(self):
        try:
            self.handle.removeEventFilter(self.blocked)
        except (AttributeError, RuntimeError):
            pass
        try:
            QApplication.instance().focusWindowChanged.disconnect(self.on_window)
            QApplication.instance().focusChanged.disconnect(self.on_focus)
        except (TypeError, RuntimeError):
            pass
        tk.theme_unlisten(self.plugin, self.recolour)
        stand_ins, self.stand_ins = self.stand_ins, []
        for stand in stand_ins:
            stand.teardown()
        for top in QApplication.topLevelWidgets():
            strip = top.findChild(QFrame, STRIP)
            if strip is not None:
                strip.hide()
                strip.deleteLater()
        self.setParent(None)
        self.deleteLater()
