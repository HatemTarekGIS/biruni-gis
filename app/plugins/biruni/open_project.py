"""Open another project without losing the one on screen.

``iface.addProject`` replaces the open project at once: unsaved changes and the features of temporary layers are gone
without a question. Every command that opens a project for the user goes through ``open_project``."""
import os

from qgis.core import QgsProject

from .i18n import tr


def temporary_with_features(prj=None):
    """Names of the temporary layers that hold features (they are in memory only, never in the project file)."""
    from .autosave import _memory_layers
    from .stored_layer import stored_count     # a filter hides features, it does not empty the layer

    return [lyr.name() for lyr in _memory_layers(prj or QgsProject.instance()) if stored_count(lyr)]


def leave_current(iface):
    """Ask what the open project needs (save edits, save the project, drop temporary layers). False: stay."""
    return bool(iface.newProject(True))


def open_project(iface, path, plugin=None):
    """Open ``path`` after asking about the project that is open now. False when the user stays or it is missing."""
    local = "://" not in path and ":/" not in path[2:]   # not a protected project or one kept in a database
    if local and not os.path.exists(path):
        from .project_ui import ask

        ask.notify(iface.mainWindow(), "warning", tr("The project was not found: {path}").format(path=path),
                   plugin=plugin)
        return False
    if not leave_current(iface):
        return False
    return bool(iface.addProject(path))
