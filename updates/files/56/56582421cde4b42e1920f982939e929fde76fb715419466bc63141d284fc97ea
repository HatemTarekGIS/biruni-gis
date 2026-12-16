"""The Select window: select by location and select by attributes in one dock with two tabs.

    install(plugin) -> undo        the engine's select-by-expression actions are replaced by ours
    open(plugin, tab="location", layer_id=None) -> dock
    close(plugin)                  dock and stand-ins removed, the engine's own actions back

Nothing is imported until the first use of a part of it."""


def _state(plugin):
    state = plugin.__dict__.get("_select_ui")
    if state is None:
        state = plugin.__dict__["_select_ui"] = {"dock": None, "standins": None}
    return state


class _Undo:
    def __init__(self, plugin):
        self.plugin = plugin

    def __call__(self):
        close(self.plugin)


def install(plugin):
    from .standins import Standins

    state = _state(plugin)
    if state["standins"] is None:
        state["standins"] = Standins(plugin)
    return _Undo(plugin)


def open(plugin, tab="location", layer_id=None):  # noqa: A001 - the name the commands use
    from ..ui_kit.dock import open_beside
    from ..ui_kit.safe import alive
    from .dock import SelectDock

    state = _state(plugin)
    dock = state["dock"]
    if not alive(dock):
        dock = state["dock"] = SelectDock(plugin)
    if state["standins"] is not None:
        state["standins"].reinstall()
    open_beside(plugin, dock)
    dock.open_tab(tab, layer_id)
    return dock


def close(plugin):
    from ..ui_kit.safe import alive

    state = _state(plugin)
    dock, standins = state["dock"], state["standins"]
    state["dock"] = state["standins"] = None
    if alive(dock):
        dock.shutdown()
    if standins is not None:
        standins.teardown()
