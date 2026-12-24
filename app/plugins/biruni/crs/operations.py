"""The operations between two coordinate systems: which exist here, how accurate they are said to be, which one is used."""
from dataclasses import dataclass, field


@dataclass
class Operation:
    key: str                                    # stays the same between starts: the EPSG codes, or a hash of ``proj``
    name: str
    proj: str                                   # what the engine's transform context stores
    accuracy: float = None                      # metres, as stated; None: not known
    steps: list = field(default_factory=list)   # [(authority code, name, accuracy or None)]
    area: str = ""                              # its area of use, in words
    bounds: object = None                       # QgsRectangle in longitude and latitude, or None
    grids: list = field(default_factory=list)   # [{"name", "url", "size", "open", "here"}]
    available: bool = True                      # every grid is on this computer
    chain: bool = False                         # composed by Biruni of two operations
    inside: bool = None                         # whether the points asked about are inside its area


@dataclass
class InUse:
    operation: Operation = None                 # None: none is needed
    source: str = "engine"                      # "engine", "project" (stored in it) or "rule" (a rule of Biruni in it)
    fallback: bool = False                      # an approximate operation is used because a grid is missing


def candidates(src, dst, lonlat=(), context=None):
    """Every operation, composed chains included: usable ones first, by stated accuracy. ``lonlat``: [(lon, lat)] of the
    data. -> [Operation]"""
    raise NotImplementedError


def in_use(src, dst, project, lonlat=()):
    """-> InUse"""
    raise NotImplementedError


def transform(op, src, dst, x, y, z=0.0):
    """One point by this operation and no other; x is the easting or longitude. -> (x, y, z)"""
    raise NotImplementedError


def shift(a, b, src, dst, lonlat):
    """How far ``b`` puts the place from where ``a`` puts it. -> (metres east, metres north)"""
    raise NotImplementedError


def affected(project, op, src, dst):
    """The pairs ``pin`` would write and the layers that would move. -> (pairs, layers)"""
    raise NotImplementedError


def pin(project, op, src, dst):
    """Use ``op`` for every pair of this datum in the project, keep the rule and a line of history. -> a token for undo"""
    raise NotImplementedError


def undo(project, token):
    raise NotImplementedError
