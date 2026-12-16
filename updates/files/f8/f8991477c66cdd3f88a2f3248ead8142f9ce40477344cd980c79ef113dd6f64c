"""The astrolabe: a disc of three rings over the map - on what, what to do, how much or with what. Turning
them writes a command as a sentence and draws its result on the map before it happens; the hub carries it out.

It opens from the ribbon, from the map's right-click menu ("Astrolabe here") and with F9 at the cursor.
"""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QAction, QKeySequence


KEY = "F9"


def get(plugin):
    a = getattr(plugin, "_astrolabe", None)
    if a is None:
        from .controller import Astrolabe

        a = plugin._astrolabe = Astrolabe(plugin)
    return a


def toggle(plugin):
    get(plugin).toggle()


def repeat(plugin):
    get(plugin).repeat()


def install(plugin):
    """The map's right-click menu and the key; returns what undoes it."""
    from ..menus import canvas as canvas_menu

    mw = plugin.iface.mainWindow()
    teardown = canvas_menu.install(plugin)
    key = None
    seq = QKeySequence(KEY)
    if not any(a.shortcut() == seq for a in mw.findChildren(QAction)):   # the key is free
        key = QAction(mw)
        key.setShortcut(seq)
        key.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        key.triggered.connect(plugin.menu_host.owners["canvas"].toggle)
        mw.addAction(key)

    def undo():
        teardown()
        if key is not None:
            mw.removeAction(key)
            key.deleteLater()
        a = getattr(plugin, "_astrolabe", None)
        if a is not None:
            a.unload()
            plugin._astrolabe = None
    return undo
