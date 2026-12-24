"""What the check found, and what one click does about it."""
from dataclasses import dataclass

STOP, WARN, INFO, OK = "stop", "warn", "info", "ok"
SET, SIDE_RUN, CONTEXT, LAYER, OPEN = "set", "side_run", "context", "layer", "open"      # kinds of a fix


@dataclass(frozen=True)
class Fix:
    id: str
    label: str                  # already translated
    kind: str
    data: object = None


@dataclass(frozen=True)
class Finding:
    id: str
    severity: str
    text: str                   # already translated
    param: str = ""             # the parameter it is about
    fixes: tuple = ()
    hard: bool = False          # a stop the user may not run past


def apply(fix, host):
    """Does what the button says, through the Host. The window checks again by itself."""
    raise NotImplementedError
