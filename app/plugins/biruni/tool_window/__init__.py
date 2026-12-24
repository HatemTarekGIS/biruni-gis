"""Biruni's tool window: the engine's own window for running a tool, dressed as Biruni's, with a check before the run
and a result page after it. The form, the run, the history and the log stay the engine's, so results cannot differ."""

ENGINE_KEY = "biruni/tools/engine-window"
ENGINE_IDS_KEY = "biruni/tools/engine-ids"


def install(plugin):
    """-> undo"""
    return lambda: None


def open(alg_id, parameters=None):  # noqa: A001
    """Opens the window of a tool, filled in. -> the widget, or None when there is nothing to show"""
    return engine_window(alg_id, parameters)


def engine_window(alg_id, parameters=None):
    """The engine's plain window. -> the widget"""
    raise NotImplementedError


def enabled():
    return False


def set_enabled(on):
    raise NotImplementedError


def keeps_engine(alg_id):
    """Whether this tool always opens in the engine's plain window."""
    return True


def set_keeps_engine(alg_id, on):
    raise NotImplementedError
