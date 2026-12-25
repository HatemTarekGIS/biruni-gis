"""Biruni's Settings window (program and project): a window of its own, made from a list of rows.

Nothing here runs at start except ``install``. This file stays light: ``store``, ``model`` and ``registry`` are imported
through it. Lane A owns it.
"""
import os

from qgis.core import Qgis, QgsSettings

ENGINE_WINDOWS_KEY = "biruni/settings/engine-windows"
SKIP = "settings_window"            # BIRUNI_SKIP_EXTRAS: for support
MAX_FAILURES = 3

_state = {"failures": 0, "window": None}


def install(plugin):
    """The two stand-ins for the engine's actions and the strip in the engine's windows. -> undo"""
    if not _supported():
        return lambda: None
    from . import doors

    _state["doors"] = doors.Doors(plugin)
    return _remove_doors


def _supported():
    """Only on the engine the window was proven on; another one keeps its own windows."""
    return 40200 <= Qgis.versionInt() <= 40299


def _ours():
    if not _supported() or _state["failures"] >= MAX_FAILURES or not enabled():
        return False
    return SKIP not in os.environ.get("BIRUNI_SKIP_EXTRAS", "").split(",")


def _engine_page(page, project):
    """The engine page nearest to a page of ours, for the fallback."""
    if not page:
        return ""
    try:
        from . import registry

        wanted = "project" if project else "options"
        found = next((p for p in registry.pages() if p.id == page), None)
        if found is None:
            return ""
        return next((name for _label, window, name in found.engine if window == wanted), "")
    except Exception:  # noqa: BLE001 - the first page then
        return ""


def _fallback(page, project):
    if project or page == "project":
        engine_project(_engine_page(page, True))
    else:
        engine_options(None, _engine_page(page, False))
    return False


def open(plugin, page="", row="", project=False):  # noqa: A001
    """Shows the window at a page or a row (``project``: on «هذا المشروع»). -> True; False: the engine's window was
    opened instead."""
    if not _ours():
        return _fallback(page, project)
    try:
        from ..ui_kit import safe

        already = _state["window"]
        if already is not None and safe.alive(already) and already.isVisible():
            already.show_page("project" if project else page or already.current, row)
            already.raise_()
            return True
        window = create(plugin)
        window.show_page("project" if project else page, row)
    except Exception as exc:  # noqa: BLE001 - the engine's window is always there
        _state["failures"] += 1
        _log("settings: the window could not be opened", exc)
        return _fallback(page, project)
    _state["window"] = window
    try:
        from ..ui_kit.dialogs import run_dialog

        run_dialog(window)
    finally:
        _state["window"] = None
    return True


def create(plugin, parent=None):
    """The window, not shown (``open`` and the tests)."""
    from .window import Window

    return Window(plugin, parent)


def back_to_ours(plugin, dialog, project):
    """The line in an engine window: that window is cancelled and ours is shown."""
    from qgis.PyQt.QtCore import QTimer

    from ..ui_kit import safe

    set_enabled(True)
    ours = _state["window"]
    dialog.reject()
    if ours is not None and safe.alive(ours) and ours.isVisible():
        return                          # the engine's window stood above ours, which is there again
    _state["next"] = (plugin, project)
    QTimer.singleShot(0, _open_next)


def _open_next():
    plugin, project = _state.pop("next", (None, False))
    if plugin is not None:
        open(plugin, project=project)


def _log(what, exc):
    from . import store

    store.log(what, exc)


def _remove_doors():
    there = _state.pop("doors", None)
    if there is not None:
        there.remove()


def _strip_soon():
    """From inside our own window the main window is blocked already and tells nothing: look once the engine's is open."""
    from qgis.PyQt.QtCore import QTimer

    there = _state.get("doors")
    if there is not None:
        QTimer.singleShot(0, there.look_all)


def engine_options(parent=None, page=""):
    """The engine's Options window, at a page given by its object name."""
    from qgis.utils import iface

    _strip_soon()
    iface.showOptionsDialog(parent or iface.mainWindow(), page)


def engine_project(page=""):
    """The engine's Project Properties window, at a page given by its object name."""
    from qgis.utils import iface

    _strip_soon()
    iface.showProjectPropertiesDialog(page)


def enabled():
    """False: the user asked for the engine's windows always."""
    return not QgsSettings().value(ENGINE_WINDOWS_KEY, False, type=bool)


def set_enabled(on):
    QgsSettings().setValue(ENGINE_WINDOWS_KEY, not on)
