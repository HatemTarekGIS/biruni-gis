"""Biruni's own surfaces over the engine's: the status bar, the selection window, the style panel, the identify card and
the attribute table. Each is installed alone, so one that fails leaves the engine's own in its place.

Off switches, for tracking down a fault: the setting biruni/surfaces/<name> = classic, or the environment variable
BIRUNI_SURFACES=classic for all of them."""
import importlib
import os

from qgis.core import Qgis, QgsMessageLog, QgsSettings
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer

NAMES = ("statusbar", "select_ui", "style_ui", "identify_ui", "tables_ui")


def _log(text):
    QgsMessageLog.logMessage(text, "Biruni", Qgis.MessageLevel.Warning)


def wanted(name):
    if os.environ.get("BIRUNI_SURFACES", "") == "classic":
        return False
    return str(QgsSettings().value("biruni/surfaces/" + name, "") or "") != "classic"


class Surfaces(QObject):
    def __init__(self, plugin):
        super().__init__(plugin.iface.mainWindow())
        self.plugin, self.undo = plugin, {}
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.start)
        self.timer.start()

    def start(self):
        for name in NAMES:
            if name in self.undo or not wanted(name):
                continue
            try:
                self.undo[name] = importlib.import_module("biruni." + name).install(self.plugin)
            except Exception as e:  # noqa: BLE001 - the engine's own surface stays
                _log(f"{name}: {e}")

    def remove(self):
        self.timer.stop()
        for name in reversed(list(self.undo)):
            try:
                self.undo.pop(name)()
            except Exception as e:  # noqa: BLE001
                _log(f"{name}: {e}")
        if not sip.isdeleted(self):
            self.deleteLater()


def install(plugin):
    return Surfaces(plugin).remove
