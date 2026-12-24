"""Diwan copies: export with a ticket, plan the return, apply it. Lane B."""


def export(path, table, out_path, driver=None, leave_out=(), to=""):
    """Diwan.export, then the ticket. -> count"""
    raise NotImplementedError


def plan_return(path, table, copy_path, spool_dir, feedback=None):
    """-> plan.Plan. Writes nothing to ``path``."""
    raise NotImplementedError


def apply_return(path, table, plan, who, feedback=None):
    """-> apply.Applied"""
    raise NotImplementedError
