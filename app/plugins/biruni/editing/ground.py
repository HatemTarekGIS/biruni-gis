"""Where the drawing and modify tools do their maths: a system whose units are true metres on the ground.

The points of a sketch stay in the map's coordinate system (snapped vertices stay exactly the ones they were
snapped to). Lengths, right angles, circles and the live numbers are worked out in the work system of
``metres.WorkFrame``: the map's own system when its units are already true metres, else the UTM zone of the place
(degrees, Web Mercator, feet). Directions are still measured from the map's north.
"""
import math

from qgis.core import Qgis, QgsPointXY, QgsProject, QgsUnitTypes

from .. import metres


def typed_metres(project=None):
    """Metres in one unit of a length typed without a unit: the project's distance unit, the one the tools show
    (metres when the project measures in degrees or says nothing)."""
    unit = (project or QgsProject.instance()).distanceUnits()
    if unit in (Qgis.DistanceUnit.Degrees, Qgis.DistanceUnit.Unknown):
        return 1.0
    return QgsUnitTypes.fromUnitToUnitFactor(unit, Qgis.DistanceUnit.Meters)


class Ground:
    """One frame for one sketch or one run, chosen at ``anchor`` (x, y in the map's system)."""

    def __init__(self, crs, anchor=None):
        self.crs = crs
        self.anchor = tuple(anchor) if anchor is not None else None
        self.frame = metres.WorkFrame(crs, QgsPointXY(*self.anchor) if self.anchor else None)
        self.changed = self.frame.changed
        # a ground circle is not a circle in degrees: curves go back to such a map as short straight pieces
        self.keeps_curves = not (self.changed and crs.isGeographic())

    def w(self, p):
        """Map point → work point, both (x, y)."""
        if not self.changed:
            return p[0], p[1]
        q = self.frame.point_to_work(QgsPointXY(p[0], p[1]))
        return q.x(), q.y()

    def m(self, p):
        """Work point → map point, both (x, y)."""
        if not self.changed:
            return p[0], p[1]
        q = self.frame.point_back(QgsPointXY(p[0], p[1]))
        return q.x(), q.y()

    def _step(self):
        """About one metre in map units."""
        return 1.0 / (metres.unit_metres(self.crs) or 111320.0)

    def unit(self, at=None):
        """Ground metres in one map unit around ``at`` (the anchor when not given)."""
        at = at or self.anchor
        if not self.changed or at is None:
            return metres.unit_metres(self.crs) or 1.0
        d = self._step()
        a, b, c = self.w(at), self.w((at[0] + d, at[1])), self.w((at[0], at[1] + d))
        return (math.dist(a, b) + math.dist(a, c)) / (2 * d)

    def north(self, at):
        """Azimuth, in the work system, of the map's north at map point ``at``."""
        if not self.changed:
            return 0.0
        a, b = self.w(at), self.w((at[0], at[1] + self._step()))
        return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))
