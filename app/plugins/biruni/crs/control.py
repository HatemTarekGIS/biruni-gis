"""Control points known in two systems, against which operations are measured."""
from dataclasses import dataclass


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
    """-> [Score], the best first"""
    raise NotImplementedError


def load(project):
    """-> [ControlPoint]"""
    raise NotImplementedError


def save(project, points):
    raise NotImplementedError
