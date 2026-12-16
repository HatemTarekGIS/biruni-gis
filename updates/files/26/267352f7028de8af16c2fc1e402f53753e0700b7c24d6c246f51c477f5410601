"""Style: Biruni's own layer style panel, in the place of the engine's Layer Styling dock.

``install(plugin)`` makes the stock dock give way to ours (and returns the function that puts everything back);
``open(plugin, layer_id=None)`` shows the panel; ``close(plugin)`` ends it. Nothing heavy is imported until the panel is
first opened."""
from qgis.PyQt.QtCore import QObject

from ..ui_kit.safe import Connections, Deferred, alive

_ATTR = "_biruni_style_host"


class StyleHost(QObject):
    """Owns the dock, the swap with the stock dock and the link to the "Advanced options" button."""

    def __init__(self, plugin):
        mw = plugin.iface.mainWindow()
        super().__init__(mw)
        self.plugin = plugin
        self.mw = mw
        self.dock = None
        self.swap = None
        self._conns = Connections()
        self._later = Deferred(self)
        self._stock_linked = False
        self._closed = False

    # ---- the takeover -----------------------------------------------------------------------------------
    def take_over(self):
        if self.swap is None and not self._closed:
            from . import takeover

            self.swap = takeover.make_swap(self.mw, self.open_from_stock)

    def open_from_stock(self):
        """The stock dock was opened (F7, the toolbar button, the panels menu): ours takes its place, and the same
        key closes ours again."""
        dock = self.dock
        if dock is not None and alive(dock) and dock.isVisible():
            dock.hide()
        else:
            self.open()

    # ---- the dock ---------------------------------------------------------------------------------------
    def ensure_dock(self):
        if self.dock is None or not alive(self.dock):
            from .dock import StyleDock

            self.dock = StyleDock(self.plugin)
            self._conns.connect(self.dock.advanced, self.show_advanced)
        return self.dock

    def open(self, layer_id=None):
        dock = self.ensure_dock()
        if layer_id is None:
            active = getattr(self.plugin.iface, "activeLayer", None)
            layer = active() if active is not None else None
            layer_id = layer.id() if layer is not None else dock.layer_id()
        dock.set_layer(layer_id, force=True)
        from ..ui_kit.dock import open_beside

        open_beside(self.plugin, dock)
        return dock

    def show_advanced(self):
        from . import takeover

        stock = takeover.stock_dock(self.mw)
        if stock is not None and not self._stock_linked:
            self._conns.connect(stock.visibilityChanged, self._stock_visibility)
            self._stock_linked = True
        takeover.show_stock(self.mw, self.swap, self.dock)

    def _stock_visibility(self, visible):
        """Our tab and the stock tab hide each other (that is no closing); a closed stock dock hands the place back."""
        if not visible:
            self._later.call("_stock_check")

    def _stock_check(self):
        from . import takeover

        stock = takeover.stock_dock(self.mw)
        if self._closed or stock is None or not stock.isHidden():
            return
        takeover.detach_stock(self.mw, stock)
        if self.swap is not None:
            self.swap.resume()
        if self.dock is not None and alive(self.dock):
            self.dock.reload_soon()

    # ---- the end ----------------------------------------------------------------------------------------
    def teardown(self):
        if self._closed:
            return
        self._closed = True
        self._later.teardown()
        if self.swap is not None:
            self.swap.teardown()
            self.swap = None
        self._conns.close()
        if self.dock is not None and alive(self.dock):
            self.dock.shutdown()
        self.dock = None
        if getattr(self.plugin, _ATTR, None) is self:
            setattr(self.plugin, _ATTR, None)
        self.deleteLater()


def _host(plugin, create=True):
    host = getattr(plugin, _ATTR, None)
    if host is not None and alive(host) and not host._closed:
        return host
    if not create:
        return None
    host = StyleHost(plugin)
    setattr(plugin, _ATTR, host)
    return host


def install(plugin):
    """The stock Layer Styling dock gives way to ours. Returns ``undo()``, which puts the stock dock back as it was."""
    host = _host(plugin)
    host.take_over()
    return host.teardown


def open(plugin, layer_id=None):      # noqa: A001 - the entry point named in the plan
    """Show the Style panel as a tab beside the Toolbox, for ``layer_id`` or the active layer. Returns the dock."""
    return _host(plugin).open(layer_id)


def toggle(plugin):
    """The Styling button: show the panel, or hide it when it is already shown. Returns the dock."""
    host = _host(plugin, create=False)
    dock = host.dock if host is not None else None
    if dock is not None and alive(dock) and dock.isVisible():
        dock.hide()
        return dock
    return open(plugin)


def close(plugin):
    """End the panel and give everything back (the plugin's unload calls this)."""
    host = _host(plugin, create=False)
    if host is not None:
        host.teardown()
