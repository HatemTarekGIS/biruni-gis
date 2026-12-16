"""Takes the identify click over from the engine, whatever started it (the ribbon, the shortcut, the classic menu, another
plugin): one slot on the canvas signal ``mapToolSet`` sees the engine's identify tool arrive and, one turn later, sets
ours in its place. "Detailed results" lets the engine's tool serve until the tool changes; three errors in our tool hand
the whole session back to the engine. Nothing engine-made is kept: only the main window, the canvas and our own tool."""
from qgis.core import Qgis, QgsMessageLog
from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtWidgets import QDockWidget

from ..ui_kit import safe

ENGINE_TOOL = "QgsMapToolIdentifyAction"      # class name of the engine's tool (not exposed to Python)
OUR_TOOL = "BiruniIdentifyTool"
STOCK_DOCK = "IdentifyResultsDock"
MAX_FAILURES = 3


class Controller(QObject):
    def __init__(self, plugin):
        mw = plugin.iface.mainWindow()
        super().__init__(mw)
        self.plugin = plugin
        self._mw = mw
        self._canvas = plugin.iface.mapCanvas()
        self._tool = None
        self._through = False           # the engine's tool is let through until the tool changes
        self._off = False               # three failures: the engine serves the whole session
        self._failures = 0
        self._closed = False
        self._swaps = 0
        self._stock_visible = self._stock_is_visible()      # was the engine's results dock open before the engine's tool?
        self._watched = None
        self._later = safe.Deferred(self)
        self._conns = safe.Connections()
        self._conns.connect(self._canvas.mapToolSet, self._tool_set)
        self._watch_stock()
        self._later.call("_check_current")

    # ---- the engine's tool arrives -------------------------------------------------------------------------
    @staticmethod
    def _class_of(tool):
        try:
            return tool.metaObject().className() if tool is not None else ""
        except (AttributeError, RuntimeError):
            return ""

    def _stock_is_visible(self):
        dock = self._mw.findChild(QDockWidget, STOCK_DOCK)
        return bool(dock is not None and dock.isVisible())

    def _watch_stock(self):
        """The engine makes its results dock when it first needs it; once it exists its visibility is followed, but only
        while the engine's tool is not current (its tool shows the dock itself, and that is not the user's choice)."""
        dock = self._mw.findChild(QDockWidget, STOCK_DOCK)
        if dock is not None and dock is not self._watched:
            self._watched = dock
            self._conns.connect(dock.visibilityChanged, self._stock_changed)

    def _stock_changed(self, visible):
        if not self._closed and self._class_of(self._canvas.mapTool()) != ENGINE_TOOL:
            self._stock_visible = bool(visible)

    def _tool_set(self, new, old):
        if self._closed:
            return
        self._watch_stock()
        cls = self._class_of(new)
        if cls == ENGINE_TOOL:
            if not (self._through or self._off):
                self._later.call("_swap")
            return
        if cls != OUR_TOOL:
            self._through = False

    def _check_current(self):
        if not self._closed and self._class_of(self._canvas.mapTool()) == ENGINE_TOOL and not (self._through or self._off):
            self._swap()

    def _swap(self):
        if self._closed or self._off or self._through:
            return
        if self._class_of(self._canvas.mapTool()) != ENGINE_TOOL:
            return
        tool = self.tool()
        self._canvas.setMapTool(tool)
        self._swaps += 1
        self._later.call("_hide_stock")

    def _hide_stock(self):
        if self._closed or self._stock_visible:
            return
        dock = self._mw.findChild(QDockWidget, STOCK_DOCK)
        if dock is not None and dock.isVisible():
            dock.hide()

    def swaps(self):
        return self._swaps

    def tool(self):
        """Our tool, made on first use (one instance, its parent the canvas)."""
        if not safe.alive(self._tool):
            from .tool import BiruniIdentifyTool

            action = getattr(self.plugin.iface, "actionIdentify", None)
            tool = BiruniIdentifyTool(self._canvas, self.plugin.iface, action() if callable(action) else None)
            self._conns.connect(tool.identified, self._on_identified)
            self._conns.connect(tool.asking, self._on_asking)
            self._conns.connect(tool.failed, self._on_failed)
            self._tool = tool
        return self._tool

    # ---- what the tool says --------------------------------------------------------------------------------
    def _dock(self):
        from . import _dock

        return _dock(self.plugin)

    def attach(self, dock):
        """Called when the dock is made: its "Detailed results" button reaches the engine."""
        self._conns.connect(dock.detailed, self.let_engine_through)

    def _on_asking(self):
        if not self._closed:
            self._dock().show_asking()

    def _on_identified(self, payload):
        if self._closed:
            return
        if payload.get("records") or payload.get("refs"):
            self._dock().show_results(payload)
        else:
            self._dock().show_nothing()

    def _on_failed(self, text):
        if self._closed:
            return
        self._failures += 1
        self._dock().show_error()
        if self._failures >= MAX_FAILURES and not self._off:
            self._off = True
            QgsMessageLog.logMessage(f"Identify card turned off for this session after {MAX_FAILURES} errors "
                                     f"(the last: {text[:200]}). The engine's own tool serves the clicks.",
                                     "Biruni", Qgis.MessageLevel.Warning)
            self.let_engine_through()

    def failures(self):
        return self._failures

    def disabled(self):
        return self._off

    # ---- giving the click back -----------------------------------------------------------------------------
    def let_engine_through(self):
        """The engine's tool and its results window serve until the tool changes. Our tool is current now, so the
        identify action is triggered once: that is what brings the engine's tool back."""
        if self._closed:
            return
        self._through = True
        if self._tool is not None and self._canvas.mapTool() is self._tool:
            action = getattr(self.plugin.iface, "actionIdentify", None)
            act = action() if callable(action) else None
            if act is not None:
                act.trigger()

    def is_through(self):
        return self._through

    # ---- teardown ------------------------------------------------------------------------------------------
    def teardown(self):
        if self._closed:
            return
        self._closed = True
        self._later.teardown()
        self._conns.close()
        tool, self._tool = self._tool, None
        if safe.alive(tool):
            if safe.alive(self._canvas) and self._canvas.mapTool() is tool:
                self._canvas.unsetMapTool(tool)
                pan = getattr(self.plugin.iface, "actionPan", None)
                act = pan() if callable(pan) else None
                if act is not None:
                    act.trigger()
            tool.deleteLater()
