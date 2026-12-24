"""Control points known in two systems, against which operations are measured.

One point tests an operation; it does not prove it."""
import math
from dataclasses import dataclass

from . import operations as ops_module
from . import record

ENTRY = "crs/control"


@dataclass
class ControlPoint:
    name: str
    source: tuple       # (x, y) in the layer's system
    known: tuple        # (x, y) in the other system


@dataclass
class Score:
    operation: object
    misses: list        # [(metres east, metres north)], one for each point
    rms: float


def check(points, src, dst, operations):
    """Each miss is from the known position to where the operation puts the point. An operation that cannot run here
    (its grid is missing, or a point is outside what it can place) has no score. -> [Score], the best first"""
    out = []
    if not points:
        return out
    for op in operations:
        if not op.available:
            continue
        misses = []
        try:
            for point in points:
                x, y, _z = ops_module.transform(op, src, dst, *point.source)
                misses.append(ops_module.offset(ops_module.to_lonlat(dst, *point.known),
                                                ops_module.to_lonlat(dst, x, y)))
        except Exception:  # noqa: BLE001 - not an operation for these points
            continue
        rms = math.sqrt(sum(e * e + n * n for e, n in misses) / len(misses))
        out.append(Score(op, misses, rms))
    out.sort(key=lambda s: s.rms)
    return out


def load(project):
    """-> [ControlPoint]"""
    out = []
    for item in record.read(project, ENTRY, []):
        try:
            out.append(ControlPoint(str(item["name"]), (float(item["source"][0]), float(item["source"][1])),
                                    (float(item["known"][0]), float(item["known"][1]))))
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return out


def save(project, points):
    record.write(project, ENTRY, [{"name": p.name, "source": list(p.source), "known": list(p.known)} for p in points])
