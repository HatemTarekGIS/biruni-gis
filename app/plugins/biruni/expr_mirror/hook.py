"""Finds the engine's expression editors as their windows open."""
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QApplication, QMainWindow

from ..ui_kit import safe

DONE = "biruniExprMirror"


class Watcher(QObject):
    def __init__(self, scintilla, parent=None):
        super().__init__(parent)
        self.scintilla = scintilla
        self.links = []
        self._windows = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._look)

    def install(self):
        QApplication.instance().focusChanged.connect(self._focus)

    def uninstall(self):
        try:
            QApplication.instance().focusChanged.disconnect(self._focus)
        except TypeError:
            pass
        self._timer.stop()
        for link in self.links:
            if safe.alive(link) and safe.alive(link.sci):
                link.sci.setProperty(DONE, None)
                link.close()
        self.links = []

    def _focus(self, _old, new):
        if new is None:
            return
        top = new.window()
        if isinstance(top, QMainWindow):        # big: look only around the control that has the focus
            top = new
            while top is not None and top.metaObject().className() != "QgsExpressionBuilderWidget":
                top = top.parentWidget()
        if top is not None and not any(w is top for w in self._windows):
            self._windows.append(top)
            self._timer.start(0)

    def _look(self):
        windows, self._windows = self._windows, []
        for w in windows:
            if safe.alive(w):
                self.look_in(w)

    def look_in(self, window):
        from .link import Link, parts

        n = 0
        for sci in window.findChildren(self.scintilla):
            if sci.metaObject().className() != "QgsCodeEditorExpression" or sci.property(DONE):
                continue
            found = parts(sci)
            if found is None:
                continue
            sci.setProperty(DONE, True)
            try:
                self.links = [k for k in self.links if safe.alive(k)] + [Link(sci, *found)]
                n += 1
            except Exception:  # noqa: BLE001 - the engine's editor stays as it is
                import traceback

                from qgis.core import Qgis, QgsMessageLog

                QgsMessageLog.logMessage(traceback.format_exc(), "Biruni", Qgis.MessageLevel.Warning)
        return n

    def restyle(self):
        for link in self.links:
            if safe.alive(link):
                link.restyle()


def install(plugin):
    """Returns the undo. Without the engine's editor classes in Python there is nothing to do."""
    try:
        from qgis.PyQt.Qsci import QsciScintilla
    except ImportError:
        return None
    watcher = Watcher(QsciScintilla, QApplication.instance())
    watcher.install()
    theme = getattr(plugin, "theme", None)
    if theme is not None:
        theme.on_change(lambda *_: QTimer.singleShot(0, watcher.restyle) if safe.alive(watcher) else None)
    return watcher.uninstall
