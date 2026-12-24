"""Writing a plan.Patch (plan 3.11): all or nothing, and no other way once writing began. Lane B."""


class Applied:
    """counts, backup (path), born {key: fid}, run_id"""


def apply_ogr(path, table, patch, run, feedback=None, keep=3):
    """One OGR transaction after a file copy (the newest ``keep`` are kept). -> Applied"""
    raise NotImplementedError


def apply_layer(layer, patch, run, feedback=None):
    """One edit command on the window thread, in slices of 2,000; the layer stays in edit mode. -> Applied"""
    raise NotImplementedError
