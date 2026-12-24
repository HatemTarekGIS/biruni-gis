"""The Field Photos panel around a server a test made, without the rest of Biruni (used by the test_office_* files)."""
import sys


def map_dock(srv):
    from qgis.core import QgsSettings
    from qgis.PyQt.QtWidgets import QMainWindow, QWidget

    from biruni.field_photos import dock as fd
    from biruni.theme import TOKENS

    class Bar:
        def __getattr__(self, _n):
            return lambda *a, **k: QWidget()

        def createMessage(self, *_a):
            from qgis.gui import QgsMessageBarItem

            return QgsMessageBarItem("x")

    class Iface:
        win = QMainWindow()

        def mainWindow(self):
            return self.win

        def messageBar(self):
            return Bar()

        def mapCanvas(self):
            from qgis.gui import QgsMapCanvas

            self.__dict__.setdefault("canvas", QgsMapCanvas())
            return self.canvas

        def addDockWidget(self, *_a):
            pass

        def __getattr__(self, _n):
            return lambda *a, **k: None

    class Plugin:
        iface = Iface()
        theme = type("T", (), {"tokens": lambda self: TOKENS["light"]})()
        activity = type("A", (), {"log": lambda *a: print(*a[1:], file=sys.stderr, flush=True)})()
        toolbox = None

    QgsSettings().setValue(fd.KEY + "mode", "bridge")
    d = fd.open_dock(Plugin())
    d.server = srv
    return d
