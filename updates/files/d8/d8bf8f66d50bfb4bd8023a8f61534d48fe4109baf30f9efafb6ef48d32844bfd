"""Reading and writing the values of the open project for the project rows, and the lock of a read-only project
(lane B; lane C's project rows use it too).

A project row is made with ``project_rows.store(get, set_, default)`` instead of ``store.project``: the same store,
with two things every project value needs:

* a read-only project file is never changed (``lock_reason`` gives the sentence to show);
* the project is marked as changed, so «Save» keeps the value. Several setters of ``QgsProject`` (units, colours) do
  not do that themselves.

The project is looked up at every call. Nothing here writes unless a ``set_...`` function is called.
"""
import os

from qgis.core import Qgis, QgsProject, QgsSettingsTree
from qgis.PyQt.QtGui import QColor

from ..i18n import tr
from . import store as _store


class Locked(Exception):
    """A project value that may not be changed now."""


def lock_reason(project=None):
    """"" when the project may be changed, else the sentence to show on its rows. Reads only: the file is opened for
    writing and closed again, without writing a byte."""
    project = project or QgsProject.instance()
    path = project.fileName()
    if not path or not os.path.isfile(path):      # not saved yet, or stored in a database
        return ""
    writable = os.access(path, os.W_OK)           # the read-only mark of the file
    if writable:
        try:
            with open(path, "r+b"):               # the permissions of a shared folder
                pass
        except PermissionError:
            writable = False
        except OSError:
            pass
    return "" if writable else tr("This project file is read-only, so its settings cannot be changed here.")


def title(project=None):
    """The name of the open project, for the heading of its list. Text from outside: show it as plain text."""
    project = project or QgsProject.instance()
    return project.title().strip() or project.baseName() or tr("Untitled project")


def change(write):
    """Runs ``write(project)`` on the open project and marks it changed; ``Locked`` when it may not be changed."""
    project = QgsProject.instance()
    reason = lock_reason(project)
    if reason:
        raise Locked(reason)
    write(project)
    project.setDirty(True)


def store(get, set_, default=None):
    """``store.project`` for a row: ``get(project)`` -> the row's value, ``set_(project, value)``. ``default``: a
    value or a callable; None: the row has no default (no reset)."""
    return _store.project(lambda: get(QgsProject.instance()), lambda value: change(lambda p: set_(p, value)), default)


def twin_value(row_id):
    """The default of a project row: what a new project takes, the value of its program row."""
    def value():
        from . import registry

        row = registry.row(row_id)
        if row is None:
            return None
        current = row.store.read()
        return current.value if current.ok else row.store.default()
    return value


def _canvases():
    try:
        from qgis.utils import iface

        return list(iface.mapCanvases()) if iface is not None else []
    except ImportError:
        return []


# ---- values lane C's pages need ------------------------------------------------------------------------------------
def hex_colour(colour):
    return colour.name(QColor.NameFormat.HexArgb if colour.alpha() < 255 else QColor.NameFormat.HexRgb)


def background_colour(project):
    return hex_colour(project.backgroundColor())


def set_background_colour(project, value):
    colour = QColor(value)
    project.setBackgroundColor(colour)
    for canvas in _canvases():                    # as the engine does after its own Project Properties
        canvas.setCanvasColor(colour)
        canvas.refresh()


def selection_colour(project):
    return hex_colour(project.selectionColor())


def set_selection_colour(project, value):
    colour = QColor(value)
    project.setSelectionColor(colour)
    for canvas in _canvases():
        canvas.setSelectionColor(colour)
        canvas.refresh()


def _new_colour(name, fallback):
    entry = QgsSettingsTree.node("qgis").childSetting(name)
    colour = QColor(entry.valueAsVariant()) if entry is not None else QColor()
    return hex_colour(colour if colour.isValid() else QColor(fallback))


def new_background_colour():
    """The colour a new project takes (the program's setting, changed in the engine's window)."""
    return _new_colour("default-canvas-color", "#ffffff")


def new_selection_colour():
    return _new_colour("default-selection-color", "#ffff00")


def file_paths(project):
    return "relative" if project.filePathStorage() == Qgis.FilePathType.Relative else "full"


def set_file_paths(project, value):
    project.setFilePathStorage({"relative": Qgis.FilePathType.Relative, "full": Qgis.FilePathType.Absolute}[value])
