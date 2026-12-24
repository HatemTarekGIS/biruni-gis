"""Who changed what, per run (plan 3.11). Lane B."""


class Run:
    def __init__(self, by, source, ticket, road, target):
        self.by, self.source, self.ticket, self.road, self.target = by, source, ticket, road, target


def write(target, run, plan, applied):
    """-> run_id"""
    raise NotImplementedError


def runs(target):
    """-> [RunInfo]"""
    raise NotImplementedError


def questions(target, run_id=None):
    """-> [plan.Row] still open."""
    raise NotImplementedError


def undo_plan(target, run_id, spool_dir):
    """-> Plan (core.undo)."""
    raise NotImplementedError
