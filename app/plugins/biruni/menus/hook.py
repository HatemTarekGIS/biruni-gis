"""Safety boundary for stock menu providers."""
import os
from weakref import ref

from qgis.core import Qgis, QgsMessageLog, QgsProject, QgsSettings
from qgis.PyQt.QtCore import QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QCursor, QGuiApplication


def classic_mode():
    return os.getenv("BIRUNI_MENUS") == "classic" or QgsSettings().value("biruni/menus/classic", False, type=bool)


def screen_height():
    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    return screen.availableGeometry().height() if screen is not None else 1080


def shift_pressed():
    return bool(QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)


class EngineMenuHook(QObject):
    # For C++-owned popups the Python wrapper can disappear before the menu closes.
    close_native = pyqtSignal()

    def guard_native(self, menu):
        self.close_native.connect(menu.close)

    @property
    def open_menu(self):
        return self._menu() if self._menu else None

    @open_menu.setter
    def open_menu(self, menu):
        self._menu = ref(menu) if menu is not None else None

    def __init__(self, parent):
        super().__init__(parent)
        self.pending = []
        self.ids = ()
        self.open_menu = None
        self.failures = 0
        self.closed = False
        QgsProject.instance().layersWillBeRemoved.connect(self._removing)

    def _hidden(self):
        self.open_menu = None

    def teardown(self):
        self.close_native.emit()
        self.closed = True
        self.pending.clear()
        QgsProject.instance().layersWillBeRemoved.disconnect(self._removing)
        if self.open_menu is not None:
            self.open_menu.close()

    def defer(self, key, ids):
        self.pending.append((key, ids))
        QTimer.singleShot(0, self._run_pending)

    def _removing(self, ids):
        if set(self.ids).intersection(ids):
            self.close_native.emit()
        if self.open_menu is not None and set(self.ids).intersection(ids):
            self.open_menu.close()

    def prepare(self, menu):
        if self.closed or self.failures >= 3 or menu.isVisible() or classic_mode():
            return
        snapshot = None
        try:
            state = menu.styleSheet(), menu.accessibleName(), menu.separatorsCollapsible()
            snapshot = [(action, action.text(), action.icon()) for action in menu.actions()]
            self.open_menu = menu
            menu.aboutToHide.connect(self._hidden)
            menu.destroyed.connect(self._hidden)
            self.populate(menu)
        except Exception as error:  # noqa: BLE001
            self.failures += 1
            if snapshot is not None:
                for action in menu.actions():
                    menu.removeAction(action)
                for action, text, icon in snapshot:
                    if action.text() != text:
                        action.setText(text)
                    if action.icon().cacheKey() != icon.cacheKey():
                        action.setIcon(icon)
                    menu.addAction(action)
                menu.setStyleSheet(state[0])
                menu.setAccessibleName(state[1])
                menu.setSeparatorsCollapsible(state[2])
            if self.failures == 1:
                QgsMessageLog.logMessage(f"Engine menu: {error!r}", "Biruni", Qgis.MessageLevel.Warning)
