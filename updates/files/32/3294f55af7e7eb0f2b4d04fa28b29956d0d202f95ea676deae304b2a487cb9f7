"""The data the engine works on. Pure Python."""
from dataclasses import dataclass, field

# statuses of a Merged
SAME, THEIRS, OURS, BOTH_SAME, JOINED, ASK = "same", "theirs", "ours", "both_same", "joined", "ask"
# choices (OURS and THEIRS are the same words as the statuses)
JOIN, LATER = "join", "later"
NEW = "new"                      # a TWIN: the copy's row is a feature of its own
# change kinds
FIELD_CHANGE, SHAPE_CHANGE, ADD, DELETE = "field", "shape", "add", "delete"
# question kinds
FIELD, SHAPE, CORNERS = "FIELD", "SHAPE", "CORNERS"
GONE_THERE, GONE_HERE, NO_BASE = "GONE_THERE", "GONE_HERE", "NO_BASE"
UNREADABLE, NOT_ALLOWED, ARCS = "UNREADABLE", "NOT_ALLOWED", "ARCS"
HEIGHTS, PARTS, NO_SHAPE = "HEIGHTS", "PARTS", "NO_SHAPE"
NEW_COLUMN, NOT_IN_COPY, FOUND_BY_LOOK = "NEW_COLUMN", "NOT_IN_COPY", "FOUND_BY_LOOK"
UNSURE, OTHER_SYSTEM, CHILD_OF_NEW = "UNSURE", "OTHER_SYSTEM", "CHILD_OF_NEW"
TWIN = "TWIN"                    # it may be the feature, or a copy of it that was pasted

# column kinds
INT, REAL, TEXT, BOOL, DATE, TIME, DATETIME, BLOB = "INT", "REAL", "TEXT", "BOOL", "DATE", "TIME", "DATETIME", "BLOB"
# geometry kinds of a layer
NONE, POINT, LINE, POLYGON = "none", "point", "line", "polygon"


@dataclass(frozen=True)
class Stamp:
    """A date ("date"), a time ("time") or both ("datetime"), as ISO text."""

    kind: str
    text: str


@dataclass
class State:
    """One feature: ``g`` = ISO WKB in the main layer's system (None: no shape), ``a`` = {column: value} with
    values None, bool, int, float, str, bytes or Stamp. A column that is not in ``a`` was not carried."""

    g: object = None
    a: dict = field(default_factory=dict)

    def copy(self):
        return State(self.g, dict(self.a))


@dataclass(frozen=True)
class Field:
    name: str
    kind: str = TEXT
    length: int = 0               # 0: no limit (characters)
    not_null: bool = False
    allowed: object = None        # a tuple or set of the allowed values, or None


@dataclass
class Schema:
    fields: list = field(default_factory=list)
    geom: str = NONE
    z: bool = False
    m: bool = False
    crs: str = ""
    multi: bool = True            # False: the layer takes single-part shapes only

    def field(self, name):
        if getattr(self, "_by", None) is None or len(self._by) != len(self.fields):
            self._by = {f.name: f for f in self.fields}
        return self._by.get(name)


@dataclass(frozen=True)
class Tol:
    """Tolerances. ``rel`` applies to non-integral reals only, relative to the larger of the two numbers
    (integers and integral reals are compared exactly)."""

    xy: float
    z: float = 1e-6
    m: float = 1e-6
    rel: float = 1e-12


@dataclass
class Change:
    what: str                     # FIELD_CHANGE | SHAPE_CHANGE | ADD | DELETE
    field: str = ""
    old: object = None
    new: object = None


@dataclass
class Question:
    """Something only the user can decide. ``ours`` and ``theirs`` are what each choice puts in place (a value, a
    WKB, or a State for questions about a whole feature)."""

    id: str
    kind: str
    field: str = ""
    base: object = None
    ours: object = None
    theirs: object = None
    choices: tuple = ()
    like: str = ""
    tie: str = ""
    note: str = ""
    corners: tuple = ()           # for shapes: ({"base": p, "ours": p, "theirs": p}, ...)


@dataclass
class Merged:
    """``state`` = ours with everything that needs no decision already in it (None: the feature is not there)."""

    status: str
    state: object
    taken: list = field(default_factory=list)          # [Change] taken from theirs
    questions: list = field(default_factory=list)      # [Question]
    held: object = None           # a new feature that waits for every question to be answered THEIRS
