"""Biruni's icons inside the engine's windows.

The icon theme (``engine_icons.install_theme``) replaces what the engine asks for by name, but the engine's .ui files load
many icons straight from its resource path (``:/images/themes/default/...``), and some windows were built before the theme
was set. Those keep the engine's multicolour set. When a window is first opened (and for the engine's docks and tool bars
when they are shown) every icon that is exactly one of the engine's, seen by a 16 px fingerprint, is swapped for the file of
``resources/engine_theme`` that replaces it. Nothing else changes: symbol previews, colour ramps, layer legend icons, user
SVGs, icons of other plugins and every widget made by Biruni (class module starting with "biruni") are left as they are.

``resources/engine_theme/icon_map.json`` (made by ``scripts/make_engine_theme.py``) holds the fingerprints, so the table
costs one small file; if the engine's drawing ever differs from the one it was made with, it is rebuilt from the engine's
resources instead. The files are bimodal (they read on light and dark), so a change of theme needs nothing.

Memory: nothing here keeps an engine object; the one controller keeps only plain data and the QIcons of the replacement files.
"""
import hashlib
import json
import os
import time

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QAbstractProxyModel, QObject, QSize, QTimer
from qgis.PyQt.QtGui import QAction, QIcon, QImage, QStandardItemModel
from qgis.PyQt.QtWidgets import (QAbstractButton, QAbstractItemView, QComboBox, QDockWidget, QListWidget, QMenu,
                                 QStackedWidget, QTabBar, QTableWidget, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItemIterator, QWidget)

from . import engine_icons
from .ui_kit import safe

ENGINE_RES = ":/images/themes/default/"
MAP_PATH = os.path.join(engine_icons.ENGINE_THEME_DIR, "icon_map.json")
SIDE = 16
LIMIT = 600                 # rows of one list or tree looked at; a bigger one is data, not a menu of tools
_state = {"table": None, "icons": {}, "ours": set(), "seen": {}, "rebuilt": False}


def fingerprint(icon):
    """What ``icon`` looks like at 16 px, as a short hash; None for an empty one."""
    pm = icon.pixmap(QSize(SIDE, SIDE), 1.0)
    if pm.isNull():
        return None
    img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    bits = img.constBits()
    bits.setsize(img.sizeInBytes())
    raw = bytes(bits)
    if not any(raw[3::4]):
        return None
    return hashlib.md5(raw).hexdigest()[:12]


def table():
    """``{fingerprint: path of the engine_theme file}``, made once, on the first window."""
    if _state["table"] is not None:
        return _state["table"]
    files, live = {}, []
    try:
        with open(MAP_PATH, encoding="utf-8") as f:
            data = json.load(f)
        files, live = data.get("files", {}), data.get("live", [])
    except (OSError, ValueError):
        files = {}
    probe = list(files.items())[::max(len(files) // 3, 1)][:3]
    if files and any(fingerprint(QIcon(ENGINE_RES + rel)) != d for d, rel in probe):
        files = {fingerprint(QIcon(ENGINE_RES + rel)): rel for rel in set(files.values())}      # the engine draws differently
        _state["rebuilt"] = True
    for rel in live:                    # icons with letters in them: how they look depends on this machine's fonts
        files[fingerprint(QIcon(ENGINE_RES + rel))] = rel
    files.pop(None, None)
    _state["table"] = {d: os.path.join(engine_icons.ENGINE_THEME_DIR, *rel.split("/")) for d, rel in files.items()}
    return _state["table"]


def _ours(path):
    icon = _state["icons"].get(path)
    if icon is None:
        icon = _state["icons"][path] = QIcon(path)
        _state["ours"].add(icon.cacheKey())
    return icon


def _is_biruni(obj):
    while obj is not None:
        if type(obj).__module__.startswith("biruni"):
            return True
        obj = QObject.parent(obj)
    return False


def _ptr(obj):
    return sip.unwrapinstance(obj)


class _Swap:
    """One pass over one window: what is the engine's gets replaced; ``done`` counts them."""

    def __init__(self, skip, shut):
        self.table, self.skip, self.shut, self.done = table(), skip, shut, 0
        self.seen = _state["seen"]
        if len(self.seen) > 40000:
            self.seen.clear()

    def pick(self, icon):
        """The replacement for ``icon``, or None when it is not one of the engine's."""
        if icon.isNull():
            return None
        key = icon.cacheKey()
        if key in _state["ours"]:
            return None
        if key not in self.seen:
            d = fingerprint(icon)
            self.seen[key] = self.table.get(d) if d else None
        path = self.seen[key]
        return _ours(path) if path else None

    def action(self, a):
        if a.objectName() in self.skip:
            return
        new = self.pick(a.icon())
        if new is not None:
            a.setIcon(new)
            self.done += 1

    def button(self, b):
        new = self.pick(b.icon())
        if new is not None:
            b.setIcon(new)
            self.done += 1

    def tabs(self, bar):
        for i in range(bar.count()):
            new = self.pick(bar.tabIcon(i))
            if new is not None:
                bar.setTabIcon(i, new)
                self.done += 1

    def combo(self, box):
        n = min(box.count(), LIMIT)
        if n > 3 and all(self.pick(box.itemIcon(i)) is None for i in range(3)):       # a list of flags, of fonts...: not ours
            return
        for i in range(n):
            new = self.pick(box.itemIcon(i))
            if new is not None:
                box.setItemIcon(i, new)
                self.done += 1

    def view(self, view):
        ctl = _state.get("ctl")
        if ctl is not None and isinstance(view, (QTreeWidget, QListWidget)):
            ctl.grows(view.model())
        if isinstance(view, QTreeWidget):
            it, n = QTreeWidgetItemIterator(view), 0
            while it.value() is not None and n < LIMIT:
                item = it.value()
                for col in range(item.columnCount()):
                    new = self.pick(item.icon(col))
                    if new is not None:
                        item.setIcon(col, new)
                        self.done += 1
                n += 1
                it += 1
        elif isinstance(view, (QListWidget,)):
            for i in range(min(view.count(), LIMIT)):
                item = view.item(i)
                new = self.pick(item.icon())
                if new is not None:
                    item.setIcon(new)
                    self.done += 1
        elif not isinstance(view, QTableWidget):
            model = view.model()
            while isinstance(model, QAbstractProxyModel):
                model = model.sourceModel()
            if isinstance(model, QStandardItemModel):
                if ctl is not None:
                    ctl.grows(model)
                if model.rowCount() <= LIMIT:
                    self.standard(model)

    def standard(self, model):
        stack, n = [model.invisibleRootItem()], 0
        while stack and n < LIMIT:
            parent = stack.pop()
            for r in range(parent.rowCount()):
                for c in range(parent.columnCount()):
                    item = parent.child(r, c)
                    if item is None:
                        continue
                    n += 1
                    new = self.pick(item.icon())
                    if new is not None:
                        item.setIcon(new)
                        self.done += 1
                    if c == 0 and item.hasChildren():
                        stack.append(item)


def dress(window, theme=None, skip=(), hook=True):
    """Swap the engine's icons inside ``window`` (a dialog, a window, a dock or a tool bar); -> how many were swapped.
    ``theme`` is not needed (the files read on light and dark); ``skip``: object names of actions that are not for us.
    The main window is not dressed here as a whole: its docks and tool bars are (see ``Docks``)."""
    ctl = _state.get("ctl")
    if ctl is not None and window is ctl.main:
        return 0
    return _dress(window, skip, hook)


def _dress(window, skip=(), hook=True):
    if window is None or not safe.alive(window) or type(window).__module__.startswith("biruni"):
        return 0
    ctl = _state.get("ctl")
    try:
        if QObject.parent(window) is not None and _is_biruni(QObject.parent(window)):
            return 0
        objs = [window] + window.findChildren(QObject)      # one walk: a walk for each kind costs as much as all the rest
        mine = [o for o in objs if type(o).__module__.startswith("biruni")]
        shut = set()
        for o in mine:                                      # what Biruni made, and everything inside it, stays as it is
            shut.add(_ptr(o))
            shut.update(_ptr(c) for c in o.findChildren(QObject))
        swap, pages = _Swap(frozenset(skip), shut), []
        for o in objs:
            if shut and _ptr(o) in shut:
                continue
            if isinstance(o, QAction):
                swap.action(o)
            elif isinstance(o, QAbstractButton):
                swap.button(o)
            elif isinstance(o, QTabBar):
                swap.tabs(o)
            elif isinstance(o, QComboBox):
                swap.combo(o)
            elif isinstance(o, QAbstractItemView):
                swap.view(o)
            elif hook and isinstance(o, (QStackedWidget, QTabWidget)):
                pages.append(o)
        if hook and ctl is not None:
            ctl.hook(window, pages)
    except RuntimeError:                # something was deleted under our hands
        return 0
    return swap.done


def _forget(_obj=None):
    _state["ctl"] = None


def _scope(widget):
    """The window or dock a widget belongs to (not the main window itself: that is Biruni's)."""
    while widget is not None and not widget.isWindow() and not isinstance(widget, QDockWidget):
        widget = widget.parentWidget()
    return widget


class Docks(QObject):
    """Dresses the engine's docks the first time they are shown, the main window's tool bars once, and a window again
    a moment after it opened and whenever one of its pages is turned (pages are built when first shown)."""

    DELAYS = (400, 900, 1800, 3500)          # ms: pages that build themselves after the window is shown

    def __init__(self, owner, main):
        super().__init__(owner)
        self.main, self.last, self.waiting, self.second = main, {}, [], {}
        self.quick = QTimer(self, singleShot=True, interval=0)
        self.quick.timeout.connect(self.run)
        self.soon = QTimer(self, singleShot=True, interval=150)
        self.soon.timeout.connect(self.run)
        self.slow = QTimer(self, singleShot=True, interval=self.DELAYS[0])
        self.slow.timeout.connect(self.again)
        _state["ctl"] = self
        self.destroyed.connect(_forget)
        self.watch()

    def watch(self):
        """Connects every dock of the main window that is not connected yet, then dresses what is visible."""
        for dock in self.main.findChildren(QDockWidget):
            if dock.property("biruniIconsWatched") or _is_biruni(dock):
                continue
            dock.setProperty("biruniIconsWatched", True)
            dock.visibilityChanged.connect(self.shown)
            if dock.isVisible():
                dress(dock)
        skip = engine_icons.action_icon_map()
        for bar in self.main.findChildren(QToolBar) + self.main.findChildren(QMenu):       # the classic window, once each
            if not bar.property("biruniIconsWatched"):
                bar.setProperty("biruniIconsWatched", True)
                _dress(bar, skip)

    def shown(self, visible):
        dock = self.sender()
        if not visible or not isinstance(dock, QDockWidget) or not safe.alive(dock):
            return
        now = time.monotonic()
        if now - self.last.get(id(dock), -9.0) > 2.0:            # a page of the dock may have been rebuilt since
            self.last[id(dock)] = now
            dress(dock)

    def hook(self, window, pages):
        """Called by ``dress``: a turned page dresses its window again; a window that just opened is dressed once more."""
        for stack in pages:
            if not stack.property("biruniIconsHooked") and not _is_biruni(stack):
                stack.setProperty("biruniIconsHooked", True)
                stack.currentChanged.connect(self.turned)
        if isinstance(window, QWidget) and window.isWindow() and window.windowHandle() is not None and window is not self.main \
                and not window.property("biruniIconsLater"):
            window.setProperty("biruniIconsLater", True)
            self.second[int(window.winId())] = 0
            self.slow.start(self.DELAYS[0])

    def grows(self, model):
        """A list or tree that gets rows after the window is up (the engine fills some of them late): look again."""
        if model is not None and not model.property("biruniIconsGrows"):
            model.setProperty("biruniIconsGrows", True)
            model.rowsInserted.connect(self.grew)

    def grew(self, *_args):
        obj = self.sender()
        while obj is not None and not isinstance(obj, QWidget):
            obj = QObject.parent(obj)
        scope = _scope(obj) if obj is not None else None
        if scope is not None and scope is not self.main and scope.isVisible():
            self.waiting.append(scope)               # not its winId: asking for it would make a dock a native window
            self.soon.start()

    def turned(self, _index):
        scope = _scope(self.sender())
        if scope is not None and scope is not self.main and scope.isVisible():
            self.waiting.append(scope)
            self.quick.start()

    def run(self):
        waiting, self.waiting = self.waiting, []
        done = []
        for w in waiting:
            if not any(w is x for x in done) and safe.alive(w) and w.isVisible():
                done.append(w)
                dress(w)

    def again(self):
        step = {}
        for wid, n in self.second.items():
            w = QWidget.find(wid)
            if w is not None and safe.alive(w) and w.isVisible():
                dress(w)
            if n + 1 < len(self.DELAYS):
                step[wid] = n + 1
        self.second = step
        if step:
            self.slow.start(self.DELAYS[min(step.values())])


def refresh(owner, main, theme=None):
    """Called when the look is installed and when the theme changes: starts watching the docks (once) and dresses
    the ones already shown. ``owner`` is the QObject whose life the controller shares."""
    ctl = owner.findChild(Docks)
    if ctl is None:
        ctl = Docks(owner, main)
    else:
        ctl.watch()
    return ctl
