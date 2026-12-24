"""What happened: the page shown after a run."""
from dataclasses import dataclass, field


@dataclass
class Ticket:
    alg_id: str = ""
    name: str = ""
    parameters: dict = field(default_factory=dict)
    started: float = 0.0
    undo: object = None


@dataclass
class RunRecord:
    ticket: Ticket = None
    ok: bool = False
    cancelled: bool = False
    seconds: float = 0.0
    results: dict = field(default_factory=dict)
    layers: list = field(default_factory=list)      # ids of the layers the run added to the map
    log: str = ""


def before_run(host, parameters, facts):
    """-> Ticket"""
    raise NotImplementedError


def after_run(ticket, ok, results, context, feedback):
    """-> RunRecord"""
    raise NotImplementedError


def card(record, host):
    """-> QWidget, the page of the result"""
    raise NotImplementedError


def announce(record, plugin):
    """The same in the message bar, when the window is gone."""
    raise NotImplementedError
