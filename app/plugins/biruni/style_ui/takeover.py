"""The stock Layer Styling dock gives way to ours, and "Advanced options" lets it through once."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDockWidget

from ..ui_kit.safe import alive
from ..ui_kit.takeover import DockSwap

STOCK = "LayerStyling"


def make_swap(mw, opener_method):
    """A DockSwap on the stock dock; ``opener_method`` is a bound method that shows our dock (or hides it)."""
    swap = DockSwap(mw, STOCK, opener_method)
    swap.swap_if_visible()
    return swap


def show_stock(mw, swap, ours=None):
    """Show the engine's full styling dock next to ours, with the swap paused (the host resumes it once the stock dock is closed)."""
    stock = mw.findChild(QDockWidget, STOCK) if alive(mw) else None
    if stock is None:
        return False
    stock.setFloating(False)
    if alive(ours) and ours.isVisible() and mw.dockWidgetArea(ours) != Qt.DockWidgetArea.NoDockWidgetArea:
        try:
            mw.tabifyDockWidget(ours, stock)
        except RuntimeError:
            pass
    if swap is not None:        # the host resumes it when the stock dock is really closed
        swap.pause()
    stock.show()
    stock.raise_()
    return True


def detach_stock(mw, stock):
    """A closed stock dock leaves our tab group, so showing it again is seen as a real opening (it is not a hidden tab)."""
    area = mw.dockWidgetArea(stock)
    if area == Qt.DockWidgetArea.NoDockWidgetArea or stock.isFloating() or not mw.tabifiedDockWidgets(stock):
        return
    mw.removeDockWidget(stock)
    mw.addDockWidget(area, stock)
    stock.hide()


def stock_dock(mw):
    return mw.findChild(QDockWidget, STOCK) if alive(mw) else None

