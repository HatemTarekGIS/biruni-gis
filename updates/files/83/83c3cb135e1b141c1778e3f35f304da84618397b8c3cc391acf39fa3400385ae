"""The window of the merge engine (plan section 5). It reads a ``plan.Plan`` and calls the writer it is given; it
never opens a file of the user's."""


def open_window(plugin, title, plans, apply, facts=None):
    """Show the window beside the map. ``plans``: [(name, layer id or None, plan.Plan)] or a callable
    ``build(feedback)`` that returns them (see window.MergeWindow). ``apply(plans, feedback)`` writes. -> window"""
    from ...ui_kit.dialogs import keep_one
    from .window import MergeWindow

    win = MergeWindow(plugin, title, plans, apply, facts)
    keep_one(plugin, "_merge_window", win)
    win.show()
    win.place_beside_map()
    return win


def show_refused(plugin, title, error):
    """The window with one sentence for a refused file."""
    win = open_window(plugin, title, [], None)
    win.show_refused(error)
    return win
