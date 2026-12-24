"""The two office-file windows (lane C)."""


def export_dialog(parent, plugin):
    """Shows the complete content of the file, then saves it."""
    raise NotImplementedError


def import_dialog(parent, plugin):
    """Shows what a file would change, row by row, and applies the ticked rows. -> True when something changed"""
    raise NotImplementedError
