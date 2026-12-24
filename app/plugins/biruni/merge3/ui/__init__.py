"""The window of R4 (plan section 5). It calls only Plan, Row, Group and the apply callable it
is given, and never opens a file. Lane A."""


def open_window(plugin, title, plans, apply, facts):
    """``plans`` = [(name, layer id or None, plan.Plan)]. -> window"""
    raise NotImplementedError
