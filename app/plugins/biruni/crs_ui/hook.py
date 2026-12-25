"""The engine's own places that ask for a system, led to Biruni's window.

Proved on the engine of 4.2.3: the selection widget inside the engine's windows has exactly one tool button of its
own ("Select CRS"), whose click calls ``selectCrs()``, which makes a ``QgsProjectionSelectionDialog``. That button is
led to Biruni's window instead. A widget whose filters Biruni's window does not offer, or with no such button, is left
alone. An engine dialog that opens anyway (from C++, or from a widget made after its window was looked at) gets a
strip with a button to choose with Biruni.

Windows are looked at when they get the focus, as no_engine_help does: a filter over all events would slow the whole
program down."""
from qgis.gui import QgsProjectionSelectionDialog, QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QApplication, QDockWidget, QFrame, QHBoxLayout, QPushButton, QToolButton, QWidget

from ..i18n import tr
from ..ui_kit import safe
from . import engine_only, supported
from . import facts

WIRED = "biruniCrs"
STRIP = "BiruniCrsStrip"
_strips = []
DIALOG_CLASS = "QgsProjectionSelectionDialog"
WIDGET_CLASS = "QgsProjectionSelectionWidget"
BUTTON_TIP = "Select CRS"


def select_button(widget):
    """The widget's own button that opens the engine's dialog, or None when it is not the one we know."""
    direct = Qt.FindChildOption.FindDirectChildrenOnly
    buttons = widget.findChildren(QToolButton, "", direct)
    if len(buttons) != 1:
        return None
    tips = {BUTTON_TIP, QCoreApplication.translate("QgsProjectionSelectionWidget", BUTTON_TIP)}
    button = buttons[0]
    return button if button.toolTip() in tips and button.menu() is None else None


def selection_widgets(root):
    """Every selection widget under ``root``. Found by the name of its class: one that the engine itself made comes to
    Python as a plain QWidget, so a search by type sees only those made in Python."""
    return [safe.cast(w, QgsProjectionSelectionWidget) for w in root.findChildren(QWidget)
            if w.metaObject().className() == WIDGET_CLASS]


def _inside_engine_dialog(widget):
    parent = widget.parentWidget()
    while parent is not None:
        if parent.metaObject().className() == DIALOG_CLASS:
            return True
        parent = parent.parentWidget()
    return False


class _Strip(QFrame):
    """"Choose with Biruni" at the top of an engine dialog."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.setObjectName(STRIP)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch(1)
        self.button = QPushButton(tr("Choose with Biruni"))
        self.button.setAutoDefault(False)
        self.button.setToolTip(tr("Search by name, place or code, and see how accurate each system is here"))
        self.button.clicked.connect(self.choose)
        lay.addWidget(self.button)

    def choose(self, _checked=False):
        from . import own

        dialog = self.window()
        try:
            dialog = safe.cast(dialog, QgsProjectionSelectionDialog)
            crs = own(dialog, dialog.crs(), "pick", filters=dialog.filters())
            if crs is None or not crs.isValid() or not safe.alive(dialog):
                return
            dialog.setCrs(crs)
            dialog.accept()
        except Exception as exc:  # noqa: BLE001 - the engine's dialog stays as it is
            facts.log("coordinate strip", exc)


def add_way_back(dialog):
    """Puts the strip into an engine dialog, once. -> True when it has one."""
    if dialog.findChild(QFrame, STRIP) is not None:
        return True
    layout = dialog.layout()
    if layout is None or not hasattr(layout, "insertWidget"):
        return False
    # Held here: Python keeps no hold on the dialog, and a strip that nobody holds loses its Python half while the
    # button stays on the screen, doing nothing (0.8.0).
    _strips[:] = [strip for strip in _strips if safe.alive(strip)]
    _strips.append(_Strip(dialog))
    layout.insertWidget(0, _strips[-1])
    return True


class Guard(QObject):
    def __init__(self, main_window, plugin=None):
        super().__init__(main_window)
        self.main = main_window
        self.plugin = plugin
        self.buttons = []                      # buttons led to Biruni
        self.stand_in = None
        for dock in main_window.findChildren(QDockWidget):
            if not type(dock).__module__.startswith("biruni"):
                self.sweep(dock)
        QApplication.instance().focusWindowChanged.connect(self.on_window)

    # ---- the selection widgets -----------------------------------------------------------------------------------
    def sweep(self, root):
        """Wires every selection widget under ``root`` that can be. -> how many were newly wired."""
        n = 0
        for widget in selection_widgets(root):
            try:
                n += bool(self.wire(widget))
            except Exception as exc:  # noqa: BLE001 - that widget keeps the engine's dialog
                facts.log("coordinate widget", exc)
        return n

    def wire(self, widget):
        if widget.property(WIRED) or not supported(widget.filters()) or _inside_engine_dialog(widget):
            return False
        button = select_button(widget)
        if button is None:
            return False
        try:
            button.clicked.disconnect()        # the engine's one connection, to selectCrs()
        except TypeError:                      # nothing was connected: not the button we know
            return False
        button.clicked.connect(self.clicked)
        widget.setProperty(WIRED, True)
        self.buttons.append(button)
        return True

    def clicked(self, _checked=False):
        from . import choose

        button = self.sender()
        widget = button.parentWidget() if button is not None else None
        if widget is None:
            return
        try:
            widget = safe.cast(widget, QgsProjectionSelectionWidget)
            if engine_only() or not supported(widget.filters()):
                widget.selectCrs()
                return
            current = widget.crs()
        except Exception as exc:  # noqa: BLE001
            facts.log("coordinate widget", exc)
            return
        try:
            crs = choose(widget.window(), current, "pick", filters=widget.filters())
            if crs is not None and crs.isValid() and safe.alive(widget):
                widget.setCrs(crs)             # emits crsChanged, as the engine's own choosing does
        except Exception as exc:  # noqa: BLE001 - the engine's dialog is the way out
            facts.log("coordinate widget", exc)
            if safe.alive(widget):
                widget.selectCrs()

    # ---- the engine's dialogs ------------------------------------------------------------------------------------
    def on_window(self, win):
        """`win`: the QWindow that got the focus."""
        if win is None:
            return
        try:
            widget = QWidget.find(int(win.winId()))
            if widget is None:
                return
            if widget.metaObject().className() == DIALOG_CLASS:
                self.strip(widget)
            elif not type(widget).__module__.startswith("biruni"):
                self.sweep(widget)
        except Exception as exc:  # noqa: BLE001 - a slot must not raise into Qt
            facts.log("coordinate windows", exc)

    def strip(self, widget):
        if widget.property("biruniEngineList") or engine_only():
            return False
        dialog = safe.cast(widget, QgsProjectionSelectionDialog)
        if not supported(dialog.filters()):
            return False
        return add_way_back(dialog)

    # ---- the layer menu ------------------------------------------------------------------------------------------
    def take_menu(self):
        engine = self.main.findChild(QAction, "mActionSetLayerCRS")
        if engine is None or self.plugin is None:
            return
        from ..ui_kit.takeover import ActionStandIn

        self.stand_in = ActionStandIn(self.plugin, "mActionSetLayerCRS", engine.text(), engine.icon(),
                                      self.set_layer_crs)

    def set_layer_crs(self):
        """The layer menu's "set coordinate system": ours, in define mode, for every selected layer."""
        from . import choose

        try:
            iface = self.plugin.iface
            layers = list(iface.layerTreeView().selectedLayers())
            if not layers and iface.activeLayer() is not None:
                layers = [iface.activeLayer()]
            if not layers:
                iface.messageBar().pushWarning(tr("Coordinate system"), tr("Select a layer first."))
                return
            ids = [layer.id() for layer in layers]
            first = layers[0]
            crs = choose(self.main, first.crs(), "define", layer=first)
            if crs is None or not crs.isValid():
                return
            for lid in ids:
                layer = safe.layer(lid)
                if layer is not None and layer.crs() != crs:
                    layer.setCrs(crs)
                    layer.triggerRepaint()
        except Exception as exc:  # noqa: BLE001
            facts.log("layer coordinate system", exc)

    def remove(self):
        """Gives every button back to the engine."""
        try:
            QApplication.instance().focusWindowChanged.disconnect(self.on_window)
        except (TypeError, RuntimeError):
            pass
        buttons, self.buttons = self.buttons, []
        for button in buttons:
            if not safe.alive(button):
                continue
            try:
                widget = safe.cast(button.parentWidget(), QgsProjectionSelectionWidget)
                button.clicked.disconnect(self.clicked)
                button.clicked.connect(widget.selectCrs)
                widget.setProperty(WIRED, None)
            except (TypeError, RuntimeError) as exc:
                facts.log("coordinate widget", exc)
        if self.stand_in is not None:
            self.stand_in.teardown()
            self.stand_in = None
        for top in QApplication.topLevelWidgets():
            strip = top.findChild(QFrame, STRIP)
            if strip is not None:
                strip.hide()
                strip.deleteLater()
        self.setParent(None)
        self.deleteLater()


def install(plugin):
    """-> undo"""
    guard = Guard(plugin.iface.mainWindow(), plugin)
    guard.take_menu()
    return guard.remove
