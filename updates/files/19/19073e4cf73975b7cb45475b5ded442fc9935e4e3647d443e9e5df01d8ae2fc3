"""Traverses as QGIS geometries with true arcs, laid out with ground distances."""
import dataclasses
import math

from qgis.core import (QgsCircularString, QgsCompoundCurve, QgsCurvePolygon, QgsGeometry, QgsLineString, QgsPoint,
                       QgsPointXY)

from .. import metres
from .cogo import Traverse, arc_midpoint


def grid_turn(frame, point):
    """Degrees to add to a bearing of the source grid to get the same direction in the work system."""
    if not frame.changed:
        return 0.0
    unit = metres.unit_metres(frame.source)
    step = 0.001 if unit is None else 100.0 / unit
    a = frame.point_to_work(point)
    b = frame.point_to_work(QgsPointXY(point.x(), point.y() + step))
    return math.degrees(math.atan2(b.x() - a.x(), b.y() - a.y()))


class Layout:
    """A traverse typed in metres, started at a point of ``crs``. ``trav`` lives in the work system, where a metre
    is a metre of ground; the bearings stay those of the grid of ``crs``. A true-metre ``crs`` is used as it is."""

    def __init__(self, crs, start, courses, context=None):
        point = QgsPointXY(*start)
        self.frame = metres.WorkFrame(crs, point, context)
        self.turn = grid_turn(self.frame, point)
        begin = self.frame.point_to_work(point)
        if self.turn:
            courses = [dataclasses.replace(c, bearing=(c.bearing + self.turn) % 360) for c in courses]
        self.trav = Traverse((begin.x(), begin.y()), courses)

    def geometry(self, polygon, adjusted=True):
        return self.frame.back(traverse_geometry(self.trav, polygon, adjusted))

    def point(self, p):
        return self.frame.point_back(QgsPointXY(*p))

    def delta(self, dx, dy):
        """A difference of the work system along the axes of the source grid (metres)."""
        t = math.radians(self.turn)
        return dx * math.cos(t) - dy * math.sin(t), dx * math.sin(t) + dy * math.cos(t)


def traverse_curve(trav, adjusted=True):
    """The traverse as a QgsCompoundCurve (straight runs + circular arcs)."""
    pts = trav.adjusted if adjusted else trav.points
    curve = QgsCompoundCurve()
    run = [pts[0]]

    def flush():
        if len(run) >= 2:
            curve.addCurve(QgsLineString([QgsPoint(x, y) for x, y in run]))

    for c, p1, p2 in zip(trav.courses, pts, pts[1:]):
        m = arc_midpoint(p1, p2, c.radius, c.side) if c.is_curve() else None
        if m is not None:
            flush()
            curve.addCurve(QgsCircularString(QgsPoint(*p1), QgsPoint(*m), QgsPoint(*p2)))
            run[:] = [p2]
        else:
            run.append(p2)
    flush()
    return curve


def traverse_geometry(trav, polygon, adjusted=True):
    curve = traverse_curve(trav, adjusted)
    if not polygon:
        return QgsGeometry(curve)
    if not curve.isClosed():
        curve.close()
    cp = QgsCurvePolygon()
    cp.setExteriorRing(curve)
    return QgsGeometry(cp)
