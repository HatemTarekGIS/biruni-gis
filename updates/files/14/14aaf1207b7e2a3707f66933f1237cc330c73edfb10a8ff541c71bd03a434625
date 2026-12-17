"""Turning the mouse wheel to go down a page must not change the settings under the pointer.

The engine's windows change a drop-down, a number or a slider that the pointer happens to be over while the page is
scrolled: a colour ramp, a unit or a width is different and nobody saw it (qgis/QGIS #38572, #68200). Here a control
takes the wheel only after it was clicked (it has the keyboard focus); until then the turn goes to the page.

The filter sits on those controls only, never on the whole program. Windows are looked at when they get the focus
and when one of their pages changes; tool bars and the status bar (the scale box) are left as they are.
"""
from qgis.PyQt.QtCore import QEvent, QObject, QPointF, Qt, QTimer
from qgis.PyQt.QtGui import QWheelEvent
from qgis.PyQt.QtWidgets import (QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox,
                                 QDialog, QDockWidget, QScrollBar, QStackedWidget, QStatusBar, QToolBar, QWidget)

from .ui_kit import safe

DONE = "biruni_wheel"
WAIT = 60      # ms: several changes of focus are one look


def _guarded(w):
    """Is this control on a page (a dialog, a panel, a scrolling area) and not on a bar?"""
    p = w.parentWidget()
    while p is not None:
        if isinstance(p, (QToolBar, QStatusBar)):
            return False
        if isinstance(p, (QDialog, QDockWidget, QAbstractScrollArea)):
            return True
        p = p.parentWidget()
    return False


class WheelGuard(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._windows = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(WAIT)
        self._timer.timeout.connect(self._look)

    def install(self):
        QApplication.instance().focusChanged.connect(self._focus)

    def uninstall(self):
        self._timer.stop()
        try:
            QApplication.instance().focusChanged.disconnect(self._focus)
        except TypeError:
            pass

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Wheel and not obj.hasFocus() \
                and not ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            page = obj.parentWidget()
            while page is not None and not (isinstance(page, QAbstractScrollArea)
                                            and page.verticalScrollBar().maximum() > 0):
                page = page.parentWidget()
            if page is not None:
                view = page.viewport()
                QApplication.sendEvent(view, QWheelEvent(
                    QPointF(view.mapFromGlobal(ev.globalPosition().toPoint())), ev.globalPosition(), ev.pixelDelta(),
                    ev.angleDelta(), ev.buttons(), ev.modifiers(), ev.phase(), ev.inverted()))
            ev.accept()
            return True
        return False

    def _focus(self, _old, new):
        if new is not None:
            self._plan(new.window())

    def _page(self, *_):
        stack = self.sender()
        if isinstance(stack, QWidget):
            self._plan(stack.window())

    def _plan(self, window):
        if window is not None and not any(w is window for w in self._windows):
            self._windows.append(window)
        self._timer.start()

    def _look(self):
        windows, self._windows = self._windows, []
        for w in windows:
            if safe.alive(w):
                self.guard(w)

    def guard(self, window):
        """Give every control of the window the rule. Returns how many are new."""
        n = 0
        for kind in (QComboBox, QAbstractSpinBox, QAbstractSlider):
            for w in window.findChildren(kind):
                if isinstance(w, QScrollBar) or w.property(DONE) or not _guarded(w):
                    continue
                w.setProperty(DONE, True)
                if w.focusPolicy() == Qt.FocusPolicy.WheelFocus:      # else the first turn itself gives the focus
                    w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                w.installEventFilter(self)
                n += 1
        for stack in window.findChildren(QStackedWidget):
            if not stack.property(DONE):
                stack.setProperty(DONE, True)
                stack.currentChanged.connect(self._page)
        return n


def install(_plugin=None):
    guard = WheelGuard(QApplication.instance())
    guard.install()
    return guard.uninstall
