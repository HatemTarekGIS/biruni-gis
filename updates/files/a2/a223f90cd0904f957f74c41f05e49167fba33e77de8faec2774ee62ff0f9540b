"""Taking a stock engine piece over and giving it back exactly as it was: hidden widgets, a stock dock,
an engine action, action icons. Nothing here deletes an engine-made object."""
from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QDockWidget, QMenu, QToolBar

from .safe import Connections, Deferred, alive


class Hidden:
    """hide(widget) hides it and remembers whether it was shown; restore() puts every one back. A widget the
    engine shows again by itself can be hidden again with rehide()."""

    def __init__(self):
        self._items = []   # (widget, was_hidden)

    def hide(self, widget):
        if not alive(widget) or any(w is widget for w, _ in self._items):
            return
        self._items.append((widget, widget.isHidden()))
        widget.setVisible(False)

    def rehide(self):
        for w, _was in self._items:
            if alive(w) and not w.isHidden():
                w.setVisible(False)

    def restore(self):
        items, self._items = self._items, []
        for w, was_hidden in reversed(items):
            if alive(w) and not was_hidden:
                w.setVisible(True)

    def count(self):
        return len(self._items)


class DockSwap(QObject):
    """Shows our dock whenever the stock dock named ``stock_name`` is opened, and closes the stock one.
    ``opener_method`` is a bound method of ours that opens our dock. The swap runs one turn later, never inside
    the stock dock's own visibility signal. pause() lets the stock dock be seen (resume it by hand or with
    ``until_hidden=True``, which resumes when the stock dock hides)."""

    def __init__(self, mw, stock_name, opener_method):
        super().__init__(mw)
        self._mw = mw
        self._name = stock_name
        self._opener = opener_method
        self._paused = False
        self._resume_on_hide = False
        self._closed = False
        self._conns = Connections()
        self._later = Deferred(self)
        self.rebind()

    def _stock(self):
        return self._mw.findChild(QDockWidget, self._name) if alive(self._mw) else None

    def rebind(self):
        """Connect to the stock dock (again): it may be created after us."""
        self._conns.close()
        stock = self._stock()
        if stock is not None and not self._closed:
            self._conns.connect(stock.visibilityChanged, self._on_visibility)
        return stock is not None

    def pause(self, until_hidden=False):
        self._paused = True
        self._resume_on_hide = until_hidden

    def resume(self):
        self._paused = False
        self._resume_on_hide = False

    def paused(self):
        return self._paused

    def swap_if_visible(self):
        """For the start: when the saved layout shows the stock dock, show ours instead (once)."""
        stock = self._stock()
        if stock is not None and not self._closed and not self._paused and not stock.isHidden():
            self._later.call("_swap")

    def _on_visibility(self, visible):
        if self._closed:
            return
        if visible and not self._paused:
            self._later.call("_swap")
        elif not visible and self._resume_on_hide:
            self.resume()

    def _swap(self):
        if self._closed or self._paused:
            return
        stock = self._stock()
        if stock is None:
            return
        if not stock.isHidden():
            stock.hide()
        self._opener()

    def teardown(self):
        self._closed = True
        self._later.teardown()
        self._conns.close()


class ActionStandIn(QObject):
    """Our own QAction takes the place of an engine action: hidden engine action, ours inserted before it in every
    menu and toolbar the engine one sits in, the shortcut moved. teardown() puts everything back. A stand-in fires
    ``bound_slot()`` once per trigger; the engine action does not fire."""

    def __init__(self, plugin, engine_name, text, icon, bound_slot):
        mw = plugin.iface.mainWindow()
        super().__init__(mw)
        self._mw = mw
        self._name = engine_name
        self._slot = bound_slot
        self._closed = False
        self._saved = None   # (visible, shortcuts, context)
        self.action = QAction(icon, text, self)
        self.action.setObjectName(f"biruni_{engine_name}")
        self.action.triggered.connect(self._fire)
        self.installed = False
        self.install()

    def _engine(self):
        return self._mw.findChild(QAction, self._name) if alive(self._mw) else None

    def install(self):
        """Also called again to cover widgets that got the engine action later."""
        engine = self._engine()
        if engine is None or self._closed:
            return False
        if self._saved is None:
            self._saved = (engine.isVisible(), engine.shortcuts(), engine.shortcutContext())
            self.action.setShortcuts(engine.shortcuts())
            self.action.setShortcutContext(engine.shortcutContext())
            engine.setShortcuts([])
            engine.setVisible(False)
            if not self.action.toolTip() or self.action.toolTip() == self.action.text():
                self.action.setToolTip(engine.toolTip() or self.action.text())
        have = {id(w) for w in self.action.associatedObjects()}
        for w in engine.associatedObjects():
            if isinstance(w, (QMenu, QToolBar)) and id(w) not in have and alive(w):
                w.insertAction(engine, self.action)
        self.installed = True
        return True

    def _fire(self, _checked=False):
        if not self._closed:
            self._slot()

    def teardown(self):
        if self._closed:
            return
        self._closed = True
        for w in list(self.action.associatedObjects()):
            if alive(w) and hasattr(w, "removeAction"):
                w.removeAction(self.action)
        engine = self._engine()
        if engine is not None and self._saved is not None:
            visible, shortcuts, context = self._saved
            self.action.setShortcuts([])
            engine.setShortcuts(shortcuts)
            engine.setShortcutContext(context)
            engine.setVisible(visible)
        self._saved = None
        self.installed = False
        self.deleteLater()


class ActionIcons:
    """Replaces the icons of engine actions with Biruni's and puts the stock ones back (the ToolbarLook
    pattern). ``apply`` may be called again after a theme change: the stock icon is saved only the first time."""

    def __init__(self):
        self._backup = []   # (action, original QIcon)
        self._seen = set()

    def apply(self, actions_by_name, icon_map, color, disabled=None, active=None):
        from .. import icons

        done = 0
        for name, icon_name in icon_map.items():
            act = actions_by_name.get(name)
            if not alive(act):
                continue
            if id(act) not in self._seen:
                self._seen.add(id(act))
                self._backup.append((act, act.icon()))
            try:
                act.setIcon(icons.icon(icon_name, color, disabled, active))
                done += 1
            except RuntimeError:
                pass
        return done

    def apply_theme(self, actions_by_name, icon_map, t):
        return self.apply(actions_by_name, icon_map, t["icon"], t["icon_disabled"], t["accent"])

    def restore(self):
        backup, self._backup = self._backup, []
        self._seen.clear()
        for act, ic in backup:
            if alive(act):
                try:
                    act.setIcon(ic)
                except RuntimeError:
                    pass
        return len(backup)

