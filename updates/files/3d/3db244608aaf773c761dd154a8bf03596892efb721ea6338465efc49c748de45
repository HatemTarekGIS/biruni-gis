"""Receiving goes on after Biruni or the project was closed: the projects where the user left it running.

Only the user's own Start and Stop change the list; closing the program, an update or a crash does not. The module is
small on purpose: it is asked at every opening of a project, before the Field Photos panel is loaded at all."""
import json
import os

from qgis.core import QgsProject, QgsSettings

KEY = "field-photos/receiving"
MODES = ("bridge", "own")   # where the same QR code keeps working; the other ways need a new scan anyway
DELAY_MS = 3000
MOST = 50


def project_key():
    path = QgsProject.instance().absoluteFilePath()
    return os.path.normcase(os.path.normpath(path)) if path else ""


def _load():
    try:
        v = json.loads(QgsSettings().value(KEY, "[]") or "[]")
    except (TypeError, ValueError):
        return []
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def remember(on, mode="bridge"):
    """The user started (on) or stopped receiving for the open project."""
    key = project_key()
    if not key:
        return
    rows = [x for x in _load() if x != key]
    if on and mode in MODES:
        rows.append(key)
    QgsSettings().setValue(KEY, json.dumps(rows[-MOST:]))


def wanted():
    key = project_key()
    return bool(key) and key in _load()


def after_open(plugin):
    """A project was opened: start receiving again when it was left running there."""
    if not wanted():
        return False
    from qgis.PyQt.QtCore import QTimer

    key = project_key()
    QTimer.singleShot(DELAY_MS, lambda: _start(plugin, key))
    return True


def _start(plugin, key):
    if project_key() != key or not wanted():   # another project by now, or stopped meanwhile
        return
    from .dock import resume_receiving

    resume_receiving(plugin)
