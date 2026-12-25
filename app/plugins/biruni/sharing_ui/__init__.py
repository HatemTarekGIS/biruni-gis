"""Sharing made simple: three doors and one list of what is shared now (redesign R5).

This package adds no way of sending. Each door opens or presses what Biruni already has.
This module imports nothing heavy: everything else is imported when it is first used."""
import logging
import os
import sys

SKIP_NAMES = ("sharing_doors", "sharing doors")      # in BIRUNI_SKIP_EXTRAS (plugin.py's part name)
LIMIT = 3                                            # failures of the doors in a session before they switch off
MODES = ("doors", "classic")
_KEY_ON, _KEY_RIBBON = "biruni/sharing/doors", "biruni/sharing/ribbon"

# activity-log action of a file that left -> the kind of its line. Work coming back and uploads to Google Drive
# (their own stores list them) are not lines.
ACTIONS = {"web_map": "web_map", "site": "site", "kmz": "kmz", "field_sent": "qfield", "review_send": "review_page",
           "sales_map": "sales_page", "map_service": "map_service", "publish_map": "pubmap_file",
           "publish_dashboard": "pubdash_file"}

_log = logging.getLogger("biruni.sharing")
_failures = [0]


def _settings():
    from qgis.core import QgsSettings

    return QgsSettings()


# ---- the switches -------------------------------------------------------------------------------------------------
def enabled():
    skip = {s.strip() for s in os.environ.get("BIRUNI_SKIP_EXTRAS", "").split(",")}
    if skip.intersection(SKIP_NAMES) or _failures[0] >= LIMIT:
        return False
    return str(_settings().value(_KEY_ON, "true")).lower() != "false"


def set_enabled(on):
    """Keep the choice; switching on also forgets this session's failures."""
    _settings().setValue(_KEY_ON, "true" if on else "false")
    if on:
        _failures[0] = 0


def ribbon_mode():
    mode = str(_settings().value(_KEY_RIBBON, "doors"))
    return mode if mode in MODES else "doors"


def set_ribbon_mode(mode):
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    _settings().setValue(_KEY_RIBBON, mode)


def failed(what):
    """A part of the doors raised: log it and count it. Call it from an ``except`` block."""
    _failures[0] += 1
    _log.exception("sharing: %s failed (%d of %d)", what, _failures[0], LIMIT)


def run(new, old):
    """``new()``, and ``old()`` when the doors are off or ``new`` raised or returned False."""
    if enabled():
        try:
            if new() is not False:
                return
        except Exception:  # noqa: BLE001 - the user is never left without the tool
            failed("a door")
    old()


# ---- opening --------------------------------------------------------------------------------------------------------
def open(plugin, door="", purpose=""):   # noqa: A001
    """Open the panel on a page. False: the caller falls back to the old command."""
    if not enabled():
        return False
    try:
        from .ui import panel

        return bool(panel.open_dock(plugin, door, purpose))
    except Exception:  # noqa: BLE001
        failed("opening the panel")
        return False


def open_shared_now(plugin):
    return open(plugin, "shared")


def run_command(plugin, cid):
    """An old command, by its id (the way the ribbon runs it)."""
    from ..commands import CATALOG

    plugin.runner.execute(CATALOG[cid])


def old_menu(plugin, door, menu):
    """Fill the arrow menu of a door's button. When lane C's menu fails, the old commands are still there."""
    before = len(menu.actions())
    try:
        from . import menus

        menus.fill(plugin, door, menu)
    except Exception:  # noqa: BLE001
        failed("the door's menu")
        for action in menu.actions()[before:]:
            menu.removeAction(action)
        from ..commands import CATALOG
        from ..i18n import tr
        from . import registry

        for cid in registry.commands(door):
            if cid in CATALOG:
                menu.addAction(tr(CATALOG[cid].label).replace("\n", " "),
                               lambda _checked=False, c=cid: run_command(plugin, c))


# ---- the list -------------------------------------------------------------------------------------------------------
def ticket_of(kind, path):
    """The number of the record kept in ".sent" for a copy that left (merge3), "" when it has none."""
    import io                       # ``open`` is this module's own function
    import json

    try:
        if kind == "copy":
            with io.open(path + ".diwan.json", encoding="utf-8") as fh:
                said = json.load(fh)
        elif kind == "qfield":
            name = "biruni_field.json"
            if os.path.isdir(path):
                with io.open(os.path.join(path, name), encoding="utf-8") as fh:
                    said = json.load(fh)
            else:
                import zipfile

                with zipfile.ZipFile(path) as z:
                    inside = next(n for n in z.namelist() if n.rsplit("/", 1)[-1] == name)
                    said = json.loads(z.read(inside).decode("utf-8"))
        else:
            return ""
        return str(said.get("ticket") or "")
    except Exception:  # noqa: BLE001 - without it the copy has a line of its own
        return ""


def note(kind, title, *, who="", path="", ref="", project="", who_can="file"):
    """Add a line to "What is shared now" -> its id, "" when it was not kept. Never raises."""
    try:
        from .ledger import Ledger

        if not project:
            from qgis.core import QgsProject

            project = QgsProject.instance().fileName()
        return Ledger().add({"kind": kind, "title": title, "who": who, "path": path, "ref": ref, "project": project,
                             "who_can": who_can, "ticket": ticket_of(kind, path)})
    except ValueError as e:
        _log.warning("sharing: a line was not kept: %s", e)      # the message never holds the value
    except Exception:  # noqa: BLE001 - the list is only a record
        _log.exception("sharing: a line was not kept")
    return ""


def on_activity(category, action, target="", target_id="", count=1, details=""):
    """The listener of activity.LISTENERS: a file left through one of the old dialogs."""
    kind = ACTIONS.get(action) if category == "share" else None
    path = str(details or "")
    if not kind or not path or not os.path.isabs(path):      # "Google Drive": the published stores list those
        return
    if not note(kind, str(target or ""), path=path):
        note(kind, "", path=path)


def _listeners():
    mod = sys.modules.get(f"{__package__.rsplit('.', 1)[0]}.activity")
    return getattr(mod, "LISTENERS", None)


# ---- the line on the old panels --------------------------------------------------------------------------------------
# panel object name -> the door it belongs to
STRIPS = {"BiruniFieldPhotos": "field", "BiruniPhoneHub": "field", "BiruniGps": "field", "BiruniFleet": "field",
          "BiruniTeam": "team", "BiruniLiveShare": "client", "BiruniDashboards": "client"}


def strip(plugin, dock):
    """"Part of: <door> - What is shared now" at the top of an old panel (panes.py calls this when one is shown)."""
    door = STRIPS.get(dock.objectName())
    if not door or not enabled():
        return False
    from .ui import strip as line

    return line.attach(plugin, dock, door)


# ---- the part of the program ------------------------------------------------------------------------------------------
_counter = [None]


def counted(items):
    """The panel has read the list: the status bar says the same at once."""
    if _counter[0] is not None:
        from . import status

        status.publish(items)


def install(plugin):
    """Hear the activity log and count what is shared for the status bar. -> the undo. Starts no connection; the count
    begins a few seconds after the start."""
    _failures[0] = 0
    listeners = _listeners()
    if listeners is not None and on_activity not in listeners:
        listeners.append(on_activity)
    if getattr(plugin, "mw", None) is not None:
        from . import status

        if _counter[0] is not None:
            _counter[0].close()
        _counter[0] = status.Counter(plugin)

    def undo():
        found = _listeners()
        if found is not None and on_activity in found:
            found.remove(on_activity)
        panel = sys.modules.get(f"{__name__}.ui.panel")
        if panel is not None:
            panel.close_dock(plugin)
        counter, _counter[0] = _counter[0], None
        if counter is not None:
            counter.close()

    return undo
