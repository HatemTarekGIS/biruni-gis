"""Biruni's Settings window (program and project): a window of its own, made from a list of rows.

Nothing here runs at start except ``install``. This file stays light: ``store``, ``model`` and ``registry`` are imported
through it. Lane A owns it.
"""
from qgis.core import QgsSettings

ENGINE_WINDOWS_KEY = "biruni/settings/engine-windows"


def install(plugin):
    """The two stand-ins for the engine's actions and the strip in the engine's windows. -> undo"""
    return lambda: None


def open(plugin, page="", row="", project=False):  # noqa: A001
    """Shows the window at a page or a row (``project``: on «هذا المشروع»). -> True; False: the engine's window was
    opened instead."""
    if project:
        engine_project(page)
    else:
        engine_options(None, page)
    return False


def engine_options(parent=None, page=""):
    """The engine's Options window, at a page given by its object name."""
    from qgis.utils import iface

    iface.showOptionsDialog(parent or iface.mainWindow(), page)


def engine_project(page=""):
    """The engine's Project Properties window, at a page given by its object name."""
    from qgis.utils import iface

    iface.showProjectPropertiesDialog(page)


def enabled():
    """False: the user asked for the engine's windows always."""
    return not QgsSettings().value(ENGINE_WINDOWS_KEY, False, type=bool)


def set_enabled(on):
    QgsSettings().setValue(ENGINE_WINDOWS_KEY, not on)
