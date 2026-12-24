"""What the check may know: only metadata of layers and text of paths, read on the window thread within 20 ms.
No feature is read, no file opened, no network path touched here; anything dearer is in ``deep_job``."""
from dataclasses import dataclass, field


@dataclass
class LayerFact:
    param: str
    lid: str = ""
    name: str = ""
    kind: str = ""              # "vector", "raster", "table"
    provider: str = ""
    count: int = -1             # -1: not known without reading
    selected: int = 0
    selected_only: bool = False
    iterate: bool = False
    has_filter: bool = False
    modified: bool = False
    crs: object = None
    datum: str = ""
    geographic: bool = False
    unit_m: float = None        # metres in one unit of the system, None: not known
    true_metre: bool = None
    extent: object = None       # QgsRectangle in the layer's system, or None
    cell: float = None
    size: tuple = None          # (columns, rows) of a raster
    path: str = ""
    fields: list = field(default_factory=list)      # [(name, "text" | "number" | "date" | "other")]


@dataclass
class OutputFact:
    param: str
    kind: str = ""
    temporary: bool = True
    path: str = ""
    drive: str = ""             # "fixed", "removable", "network", "cd", "synced"
    exists: bool = None         # None: not looked at
    loaded: list = field(default_factory=list)      # names of the layers of the map that read this file


@dataclass
class Facts:
    alg_id: str = ""
    provider: str = ""
    values: dict = field(default_factory=dict)
    inputs: list = field(default_factory=list)      # [LayerFact]
    outputs: list = field(default_factory=list)     # [OutputFact]
    extra: dict = field(default_factory=dict)


def gather(alg, parameters, context, project):
    """-> Facts"""
    return Facts(alg.id(), alg.provider().id() if alg.provider() else "", dict(parameters or {}))


def deep_job(facts):
    """The dearer checks as a task. -> (work, args, layer_ids) for ``ui_kit.jobs.JobRunner``, or None when none is needed"""
    return None
