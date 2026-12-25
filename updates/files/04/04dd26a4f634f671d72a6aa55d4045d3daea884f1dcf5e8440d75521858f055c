"""Biruni's tool window: the engine's own window for running a tool, dressed as Biruni's, with a check before the run
and a result page after it. The form, the run, the history and the log stay the engine's, so results cannot differ.

The dressing hangs on three methods of the engine's ``AlgorithmWidget``, wrapped at class level (so its GDAL subclass
and every door of the engine get it). A wrapper that is switched off, or that fails, only calls the engine's method."""
import functools
import os

ENGINE_KEY = "biruni/tools/engine-window"
ENGINE_IDS_KEY = "biruni/tools/engine-ids"
DOCKED_KEY = "biruni/tools/docked"
MAX_FAILURES = 3
_MARK = "_biruni_tool_window"

_state = {"on": False, "failures": 0, "plain": 0, "plugin": None, "originals": []}


def supported_engine():
    """The three methods were read and proven on the 4.2 engines only; on another one the window stays the engine's."""
    from qgis.core import Qgis

    return 40200 <= Qgis.versionInt() <= 40299


def log(text):
    try:
        from qgis.core import QgsMessageLog

        QgsMessageLog.logMessage(f"tool window: {text}", "Biruni GIS")
    except Exception:  # noqa: BLE001 - logging never fails a tool
        pass


def failed(what, error):
    """A part of the dressing failed: three of them in one session switch it off, with one line in the crash log."""
    log(f"{what}: {type(error).__name__}: {error}")
    _state["failures"] += 1
    if _state["failures"] == MAX_FAILURES:
        try:
            from .. import crashlog

            crashlog.note(f"tool window switched off for this session: {what}: {type(error).__name__}: {error}")
        except Exception:  # noqa: BLE001
            pass


def install(plugin):
    """-> undo"""
    _state["plugin"] = plugin
    if not supported_engine():
        log("this engine is not 4.2: its own window is used")
        return uninstall
    from processing.gui.algorithm_widget import AlgorithmWidget

    _state["on"] = True
    _state["failures"] = 0
    for name, make in (("__init__", _init), ("runAlgorithm", _run), ("finish", _finish)):
        current = AlgorithmWidget.__dict__.get(name)
        if current is None or getattr(current, _MARK, False):
            continue
        new = functools.wraps(current)(make(current))
        setattr(new, _MARK, True)
        setattr(AlgorithmWidget, name, new)
        _state["originals"].append((AlgorithmWidget, name, current, new))
    return uninstall


def uninstall():
    """The engine's methods come back. One that another part wrapped over ours stays in the chain: ours only passes the
    call on once the dressing is off."""
    _state["on"] = False
    keep = []
    for owner, name, old, new in _state["originals"]:
        if owner.__dict__.get(name) is new:
            setattr(owner, name, old)
        else:
            keep.append((owner, name, old, new))
    _state["originals"] = keep
    _state["plugin"] = None


def plugin():
    return _state["plugin"]


def available():
    """Installed, on an engine it was proven on, not switched off by failures or for support."""
    skip = os.environ.get("BIRUNI_SKIP_EXTRAS", "").split(",")
    return _state["on"] and _state["failures"] < MAX_FAILURES and "tool_window" not in skip


def enabled():
    """Whether tools open in Biruni's window."""
    if not available():
        return False
    from qgis.core import QgsSettings

    return not QgsSettings().value(ENGINE_KEY, False, type=bool)


def set_enabled(on):
    from qgis.core import QgsSettings

    QgsSettings().setValue(ENGINE_KEY, not on)


def _engine_ids():
    from qgis.core import QgsSettings

    return [s for s in str(QgsSettings().value(ENGINE_IDS_KEY, "") or "").split(";") if s]


def keeps_engine(alg_id):
    """Whether this tool always opens in the engine's plain window."""
    from . import keep_engine

    return bool(keep_engine.reason(alg_id)) or alg_id in _engine_ids()


def set_keeps_engine(alg_id, on):
    from qgis.core import QgsSettings

    ids = [i for i in _engine_ids() if i != alg_id] + ([alg_id] if on else [])
    QgsSettings().setValue(ENGINE_IDS_KEY, ";".join(ids))


def docked():
    """True or False once the user chose with the dock button, else None (the engine decides)."""
    from qgis.core import QgsSettings

    value = str(QgsSettings().value(DOCKED_KEY, "") or "")
    return {"yes": True, "no": False}.get(value)


def set_docked(on):
    from qgis.core import QgsSettings

    QgsSettings().setValue(DOCKED_KEY, "yes" if on else "no")


def open(alg_id, parameters=None):  # noqa: A001
    """Opens the window of a tool, filled in: Biruni's, or the engine's when ours is off for it.
    -> the widget, or None when there is no such tool"""
    import processing

    widget = processing.createAlgorithmDialog(alg_id, dict(parameters or {}))
    if widget is not None:
        show(widget)
    return widget


def engine_window(alg_id, parameters=None):
    """The engine's plain window, shown. -> the widget, or None when there is no such tool"""
    _state["plain"] += 1
    try:
        return open(alg_id, parameters)
    finally:
        _state["plain"] -= 1


def show(widget):
    """Shows a tool window as a window or a docked pane, and gives it a usable size."""
    getattr(widget, "showWidget", widget.show)()
    widget.raise_()
    try:
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QDockWidget, QMainWindow

        dock = widget.parentWidget()
        if isinstance(dock, QDockWidget) and isinstance(dock.parentWidget(), QMainWindow):
            if not dock.isFloating():
                dock.parentWidget().resizeDocks([dock], [380], Qt.Orientation.Horizontal)
        elif _state["plugin"] is not None:
            from ..commands import grow_tool_window

            grow_tool_window(widget, _state["plugin"].iface.mainWindow())
    except Exception as e:  # noqa: BLE001 - the size is a comfort
        log(f"size: {e}")


def dressing(widget):
    """The dressing of a tool window, or None for a plain one."""
    from . import dress

    d = getattr(widget, dress.ATTRIBUTE, None)
    return d if d is not None and d.dressed else None


def _should_dress(widget, alg, in_place):
    if in_place or _state["plain"] or not enabled() or alg is None or alg.provider() is None:
        return False
    if not type(widget).__module__.startswith("processing."):      # another plugin's own subclass is left alone
        return False
    from qgis.core import QgsProcessingModelAlgorithm

    return not isinstance(alg, QgsProcessingModelAlgorithm) and not keeps_engine(alg.id())


def _init(old):
    def init(self, alg, in_place=False, parent=None, *args, **kwargs):
        mine = False
        try:
            mine = _should_dress(self, alg, in_place)
            if mine and len(args) < 2 and "initialState" not in kwargs and docked() is not None:
                from qgis.core import Qgis

                state = Qgis.DockableWidgetInitialState
                kwargs["initialState"] = state.ForceDocked if docked() else state.ForceDialog
        except Exception as e:  # noqa: BLE001
            failed("choosing the window", e)
        old(self, alg, in_place, parent, *args, **kwargs)
        try:
            if mine:
                from . import dress

                dress.dress(self)
            elif in_place and enabled():
                from . import dress

                dress.watch_in_place(self)
        except Exception as e:  # noqa: BLE001 - the engine's window is built and stays
            failed("dressing", e)
    return init


def _run(old):
    def run(self):
        from . import dress

        d = getattr(self, dress.ATTRIBUTE, None)
        if d is None or not _state["on"]:
            return old(self)
        return d.run(old)
    return run


def _finish(old):
    def finish(self, successful, result, context, feedback, in_place=False):
        from . import dress

        d = getattr(self, dress.ATTRIBUTE, None) if _state["on"] else None
        if d is not None:
            d.before_finish(successful, context)
        old(self, successful, result, context, feedback, in_place)
        if d is not None:
            d.after_finish(successful, result, context, feedback)
    return finish
