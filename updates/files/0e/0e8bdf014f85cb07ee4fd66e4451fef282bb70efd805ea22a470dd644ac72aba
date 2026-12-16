"""The Identify card: what a person sees after a click on the map, as a data card instead of a table of fields.

    install(plugin) -> undo        the engine's identify tool is replaced by ours, one turn after it is chosen
    open(plugin) -> dock           the card, beside the Toolbox
    close(plugin)                  card and tool removed, the engine's own identify back as it was
    show_feature(plugin, layer_id, fid)   the card of one feature, by ids (for other windows)

Nothing is imported until the first use of a part of it."""


def _state(plugin):
    state = plugin.__dict__.get("_identify_ui")
    if state is None:
        state = plugin.__dict__["_identify_ui"] = {"dock": None, "controller": None}
    return state


class _Undo:
    def __init__(self, plugin):
        self.plugin = plugin

    def __call__(self):
        close(self.plugin)


def install(plugin):
    from .controller import Controller

    state = _state(plugin)
    if state["controller"] is None:
        state["controller"] = Controller(plugin)
    return _Undo(plugin)


def _dock(plugin, show=True):
    from ..ui_kit.dock import open_beside
    from ..ui_kit.safe import alive
    from .dock import IdentifyDock

    state = _state(plugin)
    dock = state["dock"]
    if not alive(dock):
        dock = state["dock"] = IdentifyDock(plugin)
        if state["controller"] is not None:
            state["controller"].attach(dock)
    if show:
        open_beside(plugin, dock)
    return dock


def open(plugin):  # noqa: A001 - the name the commands use
    return _dock(plugin)


def show_feature(plugin, layer_id, fid):
    dock = _dock(plugin)
    return dock.show_feature(layer_id, fid)


def close(plugin):
    from ..ui_kit.safe import alive

    state = _state(plugin)
    dock, controller = state["dock"], state["controller"]
    state["dock"] = state["controller"] = None
    if controller is not None:
        controller.teardown()
    if alive(dock):
        dock.shutdown()
