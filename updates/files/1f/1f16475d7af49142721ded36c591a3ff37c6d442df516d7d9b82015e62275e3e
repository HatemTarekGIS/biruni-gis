"""One three-way merge for work that comes back from somebody else (redesign R4).

``ours`` = the main file as it is now, ``theirs`` = what came back, ``base`` = the state when the copy was made.
Every road (Diwan copies, branches, QField, team rooms) gives these three states of a feature to one pure engine
(``model``, ``values``, ``wkb``, ``shape``, ``core``, ``spool``, ``plan``: no Qt, no GDAL, no Biruni import).

This file is the switch between the new engine and each road's previous way. It imports nothing heavy: Qt and
Biruni are imported inside the functions, and only when they are there."""
import logging
import os

ROADS = ("diwan", "branch", "qfield", "room", "room_record")
NEW, OLD = "new", "old"
SKIP_NAMES = ("merge engine", "merge_engine")     # in BIRUNI_SKIP_EXTRAS (plugin.py's part names)
LIMIT = 3                                        # planning errors in a session before a road goes back for good
_KEY = "biruni/merge/"

_log = logging.getLogger("biruni.merge3")
_plugin = None
_errors = {}                                     # road -> planning errors in this session


class Refused(Exception):
    """An untrusted file was refused. ``text`` and ``values`` let a window translate it. Never falls back: the
    previous way would open the same file."""

    def __init__(self, text, **values):
        try:
            shown = text.format(**values) if values else text
        except (KeyError, IndexError, ValueError):
            shown = text
        super().__init__(shown)
        self.text, self.values = text, values


class Cancelled(Exception):
    """The user cancelled a job. Nothing was written; the previous way is not run."""


def _road(road):
    if road not in ROADS:
        raise ValueError(f"unknown road: {road}")
    return road


def _settings():
    try:
        from qgis.core import QgsSettings
    except ImportError:
        return None
    return QgsSettings()


def enabled(road):
    """True when ``road`` uses the new engine: not switched off by the environment, the setting or three errors."""
    _road(road)
    skip = set(filter(None, (s.strip() for s in os.environ.get("BIRUNI_SKIP_EXTRAS", "").split(","))))
    if skip.intersection(SKIP_NAMES) or _errors.get(road, 0) >= LIMIT:
        return False
    s = _settings()
    return s is None or str(s.value(_KEY + road, NEW)) != OLD


def set_enabled(road, on):
    """Keep the choice for ``road``; switching it on also forgets this session's errors."""
    _road(road)
    s = _settings()
    if s is not None:
        s.setValue(_KEY + road, NEW if on else OLD)
    if on:
        _errors.pop(road, None)


def _say_previous_way():
    try:
        from ..i18n import tr

        _plugin.iface.messageBar().pushWarning("Biruni", tr("Biruni used the previous way"))
    except Exception:  # noqa: BLE001 - telling must never stop the previous way from running
        _log.warning("Biruni used the previous way")


def run(road, new, old, *args):
    """``new(*args)``, or ``old(*args)`` when the road is off or planning failed. For the PLAN stage only: nothing
    may have been written when ``new`` raises. A write error is handled by the writer and never comes here.
    ``Refused`` and ``Cancelled`` are passed on. Call it on the window thread (it may show a message)."""
    if not enabled(road):
        return old(*args)
    try:
        return new(*args)
    except (Refused, Cancelled):
        raise
    except Exception:  # noqa: BLE001 - anything else: the previous way still works
        _log.exception("merge3: planning failed on road %s", road)
        planning_failed(road)
        return old(*args)


def planning_failed(road):
    """For a comparison that ran in a job: count the error towards switching the road off for this session and tell
    the user. The caller then runs the previous way. Window thread."""
    _road(road)
    _errors[road] = _errors.get(road, 0) + 1
    _say_previous_way()


def install(plugin):
    """Remember the plugin for messages; returns the undo."""
    global _plugin
    _plugin = plugin
    _errors.clear()

    def undo():
        global _plugin
        _plugin = None
        _errors.clear()

    return undo
