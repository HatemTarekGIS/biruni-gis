"""The arrow menu of a door button (lane C; plan section 11.1): running items with Stop, the purposes, then every
command of registry.commands(door) by its old label and icon.

Filling starts nothing: the running items come from the sources of "What is shared now", which only read."""
import html
import logging

from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtGui import QAction, QIcon

from .. import icons
from ..i18n import tr
from . import open as open_doors
from . import registry, run_command
from .sources import base

_log = logging.getLogger("biruni.sharing")

DOOR_OF_SOURCE = {"phones": "field", "live": "client", "dashboards": "client", "pubmaps": "client", "rooms": "team"}
RUNNING = ("open", "online")
MOST_RUNNING = 8


def _plain(text):
    """A menu reads "&" as a shortcut mark; names from outside are shown as they are."""
    return " ".join(str(text).split()).replace("&", "&&")


class _Press(QObject):
    """What one line of the menu does; it lives as long as its action."""

    def __init__(self, action, fn, *args):
        super().__init__(action)
        self.fn, self.args = fn, args
        action.triggered.connect(self.go)

    def go(self, _checked=False):
        try:
            self.fn(*self.args)
        except Exception:  # noqa: BLE001 - a slot called by Qt
            _log.exception("sharing: a line of the door's menu failed")


def _add(menu, text, fn, *args, icon=None):
    action = QAction(text, menu)
    if icon is not None:
        action.setIcon(icon)
    _Press(action, fn, *args)
    menu.addAction(action)
    return action


def _say(plugin, result):
    text = html.escape(result.message or (tr("Stopped.") if result.ok else tr("It could not be stopped.")))
    bar = plugin.iface.messageBar()
    (bar.pushSuccess if result.ok else bar.pushWarning)(tr("Share"), text)


def _stop(plugin, source, item):
    try:
        result = source.stop(plugin, item, parent=plugin.iface.mainWindow())
    except Exception:  # noqa: BLE001 - said to the user: it may still be open
        _log.exception("sharing: %s could not be stopped", item.source)
        from .model import StopResult

        result = StopResult(False, "unknown", "")
    if not result.cancelled:
        _say(plugin, result)


def running(plugin, door):
    """-> [(source, item)] of this door that are open now."""
    out = []
    try:
        from .ledger import Ledger

        ledger = Ledger()
        for source in registry.sources():
            if DOOR_OF_SOURCE.get(source.name) != door:
                continue
            out += [(source, i) for i in base.collect(plugin, ledger, (source,))
                    if i.here and i.reach in RUNNING and i.stop not in ("none", "forget")]
    except Exception:  # noqa: BLE001 - the menu still gives every command
        _log.exception("sharing: the running items could not be read")
    return out[:MOST_RUNNING]


def _purpose(plugin, door, purpose):
    if not open_doors(plugin, door, purpose.id):
        way = registry.way(registry.purpose(purpose.forward or purpose.id).ways[0])
        run_command(plugin, way.old_cid)


def _glyph(plugin, name):
    try:
        tokens = plugin.theme.tokens()
        return icons.icon(name, tokens["icon"], tokens.get("icon_disabled"))
    except Exception:  # noqa: BLE001 - a line without its picture is still a line
        return QIcon()


def fill(plugin, door, menu):
    from ..commands import CATALOG

    from .ui.door_page import clean, is_rtl
    from .ui.shared_now import stop_word

    live = running(plugin, door)
    for source, item in live:
        title = clean(item.title, 40) or tr("Without a name")
        # the line says what the press does: "Cancel the code: Ahmed" is not "Stop"
        text = tr("{action}: {name}").format(action=stop_word(item.stop), name="\u2068" + title + "\u2069" if is_rtl() else title)
        _add(menu, _plain(text), _stop, plugin, source, item)
    if live:
        menu.addSeparator()
    for purpose in registry.purposes(door):
        if not purpose.advanced:
            _add(menu, _plain(purpose.title), _purpose, plugin, door, purpose)
    menu.addSeparator()
    for cid in registry.commands(door):
        cmd = CATALOG.get(cid)
        if cmd is None:
            continue
        action = _add(menu, _plain(tr(cmd.label)), run_command, plugin, cid, icon=_glyph(plugin, cmd.icon))
        action.setData(cid)
