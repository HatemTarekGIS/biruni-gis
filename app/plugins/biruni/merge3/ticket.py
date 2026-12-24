"""The office's own record of one copy that is out (plan 3.2): <folder>/.sent/<id>.gpkg. Lane B."""


class Ticket:
    """One ticket, open. Its tables are those of plan section 3.2."""


def box_for(main_path):
    """The .sent folder of the main file or project."""
    raise NotImplementedError


def make(main_path, road, tables, copy, to="", pipeline=""):
    """Read the copy back and write <id>.gpkg. -> Ticket"""
    raise NotImplementedError


def find(main_path, ticket_id):
    """-> Ticket or None. ``ticket_id`` must be 32 hex characters."""
    raise NotImplementedError


def list_out(main_path):
    """-> [Info] of the copies that are out."""
    raise NotImplementedError


def close(ticket, run_id, seen):
    """The copy came back: keep what it held (plan 3.11)."""
    raise NotImplementedError


def reopen(ticket, run_id):
    """A run was undone: forget its ``seen`` rows."""
    raise NotImplementedError


def prune(main_path, now=None):
    """-> Report. Back: removed after 30 days; out: never removed silently."""
    raise NotImplementedError
