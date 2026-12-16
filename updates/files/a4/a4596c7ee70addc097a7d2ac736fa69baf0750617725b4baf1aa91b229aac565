"""Panel-owned actions share the application renderer and deferred menu receiver."""
from dataclasses import replace
from types import SimpleNamespace
from weakref import finalize, proxy

from qgis.PyQt.QtWidgets import QMenu

from ..theme import TOKENS
from .built import populate
from .host import host_for


class LocalTheme:
    """Standalone editors can also be launched without a plugin."""
    def __init__(self, widget):
        self.widget = proxy(widget)

    def tokens(self):
        return TOKENS["dark" if self.widget.palette().window().color().lightness() < 128 else "light"]


def panel_host(owner):
    plugin = getattr(owner, "plugin", None)
    if not hasattr(plugin, "theme"):
        if not hasattr(owner, "_panel_context"):
            owner._panel_context = SimpleNamespace(mw=owner, theme=LocalTheme(owner))
        plugin = owner._panel_context
    host = host_for(plugin)
    name = f"panel{id(owner)}"
    if name not in host.owners:
        host.owners[name] = proxy(owner)
        finalize(owner, host.owners.pop, name, None)
    return host, name


def bind(rows, name):
    return tuple(replace(row, run=f"{name}.{row.run}" if row.run else "",
                         children=bind(row.children, name)) for row in rows)


def fill(menu, owner, spec, *, exact=False):
    if menu.isVisible() or any(child.isVisible() for child in menu.findChildren(QMenu)):
        return
    host, name = panel_host(owner)
    for action in menu.actions():
        child = action.menu()
        if child is not None and child.parent() is menu:
            menu.removeAction(action)
            child.deleteLater()
    menu.clear()
    sections = tuple(replace(s, rows=bind(s.rows, name)) for s in spec.sections)
    populate(menu, host, name, replace(spec, sections=sections))
    if exact:  # Public catalogue API exposes literal labels, without mnemonic markers.
        for action in menu.actions():
            if hasattr(action, "menu_row") and not action.menu_row.reason:
                action.setText(action.menu_row.text)


class Popup(QMenu):
    """One-shot context menu. Qt finishes hiding before deferred deletion."""
    def __init__(self, owner, spec, parent=None, *, exact=False):
        super().__init__(parent or owner)
        self.aboutToHide.connect(self.deleteLater)
        fill(self, owner, spec, exact=exact)
