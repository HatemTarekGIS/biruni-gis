"""One answer to "are the units of this coordinate system true metres?" (review 12-24, TRUE-METRES).

"The units are metres" is not enough: Web Mercator says metres and is 10 to 30 percent off at Saudi and Egyptian
latitudes, a foot-based system is not metres at all, and degrees are not lengths.

* A tool that BUILDS geometry from a length (typed lengths, subdivide, offsets, traverse, corner tables)::

      frame = WorkFrame(layer.crs(), layer.extent(), context)            # purpose="area" when it cuts by area
      made = frame.back(build(frame.to_work(geom)))

  ``back`` returns every vertex that was not moved exactly as it was, so shared boundaries stay shared.
* A tool that only REPORTS a number uses ``length_m`` / ``area_m2`` (or ``measure`` for the QgsDistanceArea).
* A deliverable takes its decimals from ``decimals_for``.

Ground against grid distance (the combined factor with the height) stays the job of the ground distance service.
"""
import math

from qgis.core import (Qgis, QgsAbstractGeometryTransformer, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsDistanceArea, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsUnitTypes)

TOLERANCE = 0.001          # point scale within 0.1 %
# tools that give the numbers of the drawing itself (flat sizes, plots from lines, comparing versions) leave its
# grid only when it is plainly wrong: Web Mercator, not a zone used a few degrees past its edge
DRAWING = 0.005
LOCAL = 100000.0           # metres from the zero of a grid: numbers this small are a drawing's own (see is_local)
_CELL = 10000.0            # metres: one scale answer serves this square (the scale hardly changes inside it)
_CACHE = {}


def _wgs84():
    return QgsCoordinateReferenceSystem("EPSG:4326")


def _transform_context(context):
    if context is None:
        return QgsProject.instance().transformContext()
    return context.transformContext() if hasattr(context, "transformContext") else context


def _wrap(lon):
    return (lon + 180.0) % 360.0 - 180.0


def unit_metres(crs):
    """How many metres one map unit of a projected system is (1.0, 0.3048, ...). None for degrees, unknown units
    and no coordinate system: there is no such number."""
    if crs is None or not crs.isValid() or crs.isGeographic() or crs.mapUnits() == Qgis.DistanceUnit.Unknown:
        return None
    return QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), Qgis.DistanceUnit.Meters)


def _centre(extent):
    """The centre point of a rectangle or point, or None when there is nothing to take a centre of."""
    if extent is None:
        return None
    if isinstance(extent, QgsRectangle):
        if extent.isNull():          # not isEmpty: one point has no width but has a place
            return None
        extent = extent.center()
    x, y = extent.x(), extent.y()
    return (x, y) if math.isfinite(x) and math.isfinite(y) else None


def centre_lonlat(crs, extent=None, context=None):
    """(lon, lat) of the middle of ``extent`` (in ``crs``), or of the area of use of the system when there is no
    extent. None when it cannot be known."""
    if crs is None or not crs.isValid():
        return None
    c = _centre(extent)
    if c is None:
        b = crs.bounds()                                   # WGS 84
        if b.isNull():
            return None
        width = b.xMaximum() - b.xMinimum()
        lon = b.xMinimum() + (width if width >= 0 else width + 360.0) / 2
        return _wrap(lon), (b.yMinimum() + b.yMaximum()) / 2
    if crs.isGeographic():
        lon, lat = c
        # an extent wider than half the world is data on both sides of the antimeridian
        if isinstance(extent, QgsRectangle) and 180.0 < extent.width() < 360.0:
            lon += 180.0
        return _wrap(lon), max(-90.0, min(90.0, lat))
    try:
        p = QgsCoordinateTransform(crs, _wgs84(), _transform_context(context)).transform(QgsPointXY(*c))
    except Exception:  # noqa: BLE001 - outside what the projection can hold
        return None
    if not (math.isfinite(p.x()) and math.isfinite(p.y())) or abs(p.y()) > 90:
        return None
    return _wrap(p.x()), p.y()


def is_local(crs, extent, context=None):
    """The numbers are not places of ``crs``: a drawing typed in its own metres from 0,0 or 1000,1000 while the project
    names a zone. True when the middle of ``extent`` is within 100 km of the zero of the grid and that place lies
    outside the area the system is made for. Judged by place, such lines came out 0.27 % too long."""
    per_unit = unit_metres(crs)
    c = _centre(extent)
    if per_unit is None or c is None or max(abs(c[0]), abs(c[1])) * per_unit > LOCAL:
        return False
    b = crs.bounds()                                       # WGS 84
    if b.isNull():
        return False
    key = "local", crs.authid() or crs.toProj()
    if key not in _CACHE:                                  # one answer for the zero of a system
        from .proj_grids import covers

        zero = centre_lonlat(crs, QgsPointXY(0, 0), context)
        _CACHE[key] = zero is None or not covers(b, zero)
    return _CACHE[key]


def point_scale(crs, extent=None, context=None):
    """Grid distance / ground distance at the centre of ``extent`` for a projected system, in ground metres per
    metre of the grid's own unit (1.0 = true). None for degrees, no system, or when it cannot be computed."""
    per_unit = unit_metres(crs)
    if per_unit is None:
        return None
    if is_local(crs, extent, context):
        return 1.0
    c = _centre(extent)
    if c is None:
        lonlat = centre_lonlat(crs, None, context)
        if lonlat is None:
            return None
        try:
            p = QgsCoordinateTransform(_wgs84(), crs, _transform_context(context)).transform(QgsPointXY(*lonlat))
        except Exception:  # noqa: BLE001
            return None
        c = (p.x(), p.y())
    cell = _CELL / per_unit
    key = (crs.authid() or crs.toProj(), round(c[0] / cell), round(c[1] / cell))
    if key not in _CACHE:
        from .algorithms.ground_grid import point_scale_factor

        try:
            k = point_scale_factor(crs, c[0], c[1], _transform_context(context), step=50.0 / per_unit)[0]
            k *= per_unit
        except Exception:  # noqa: BLE001 - a point outside the projection
            k = None
        if len(_CACHE) > 4096:
            _CACHE.clear()
        _CACHE[key] = k if k is not None and math.isfinite(k) else None
    return _CACHE[key]


def is_true_metre(crs, extent=None, context=None):
    """The unit is the metre AND a metre of the grid is a metre of ground (within 0.1 %) at the centre of
    ``extent`` (a rectangle or a point in ``crs``). Cheap enough for every mouse move."""
    if crs is None or not crs.isValid() or crs.isGeographic() or crs.mapUnits() != Qgis.DistanceUnit.Meters:
        return False
    k = point_scale(crs, extent, context)
    return k is not None and abs(k - 1.0) <= TOLERANCE


def grid_unit(crs, extent=None, context=None, tolerance=TOLERANCE):
    """Metres in one map unit when a length read off the grid IS the ground length (within ``tolerance``) at the
    centre of ``extent``: 1.0 for a true metre system, 0.3048... for a true foot system. None otherwise: measure on the
    ellipsoid, or build in ``work_crs``."""
    per_unit = unit_metres(crs)
    if per_unit is None:
        return None
    k = point_scale(crs, extent, context)
    return per_unit if k is not None and abs(k - 1.0) <= tolerance else None


def utm_crs(lon, lat):
    """The WGS 84 UTM zone of a place."""
    zone = min(60, max(1, int((_wrap(lon) + 180) // 6) + 1))
    return QgsCoordinateReferenceSystem(f"EPSG:{(32600 if lat >= 0 else 32700) + zone}")


def work_crs(crs, extent=None, purpose="length", context=None):
    """The system to build in: ``crs`` itself when it is true metres; else the UTM zone of the centre
    (purpose "length") or a local equal-area system ("area"). Near the poles, a local transverse Mercator.

    A layer without a coordinate system comes back as it is (invalid): its numbers can only be taken as metres,
    and the caller has to say so."""
    if purpose not in ("length", "area"):
        raise ValueError(f"unknown purpose: {purpose}")
    if crs is None or not crs.isValid() or is_true_metre(crs, extent, context):
        return crs
    lonlat = centre_lonlat(crs, extent, context) or centre_lonlat(crs, None, context)
    if lonlat is None:
        return crs
    lon, lat = lonlat
    geo = crs if crs.isGeographic() else crs.toGeographicCrs()     # a custom system has no id to look up
    if not geo.isValid():
        geo = _wgs84()
    if purpose == "area":
        from .algorithms.base import equal_area_crs

        return equal_area_crs(lon, lat, geo)
    if -80 <= lat <= 84:
        return utm_crs(lon, lat)
    return QgsCoordinateReferenceSystem.fromProj(
        f"+proj=tmerc +lat_0={lat:.6f} +lon_0={lon:.6f} +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")


class _Points(QgsAbstractGeometryTransformer):
    def __init__(self, move):
        super().__init__()
        self.move = move

    def transformPoint(self, x, y, z, m):  # noqa: N802
        x, y = self.move(x, y)
        return True, x, y, z, m


def _moved(geom, move):
    g = QgsGeometry(geom)
    if g.isNull():
        return g
    if not g.get().transform(_Points(move)):
        raise ValueError("the geometry cannot be converted")
    return g


class WorkFrame:
    """To the work system and back. ``work`` is the system to build in, ``changed`` whether it differs from the
    source, ``assumed_metres`` when there is no source system (numbers are then taken as metres: say so)."""

    def __init__(self, crs, extent=None, context=None, purpose="length"):
        self.source = crs
        self.work = work_crs(crs, extent, purpose, context)
        self.assumed_metres = crs is None or not crs.isValid()
        self.changed = not self.assumed_metres and self.work != crs
        self._seen = {}             # work (x, y) -> the source (x, y) it came from, exactly
        if self.changed:
            tc = _transform_context(context)
            self._to = QgsCoordinateTransform(crs, self.work, tc)
            self._back = QgsCoordinateTransform(self.work, crs, tc)

    def _forward_xy(self, x, y):
        p = self._to.transform(QgsPointXY(x, y))
        a, b = p.x(), p.y()
        self._seen[(a, b)] = self._seen[(round(a, 6), round(b, 6))] = (x, y)
        return a, b

    def _back_xy(self, x, y):
        was = self._seen.get((x, y)) or self._seen.get((round(x, 6), round(y, 6)))
        if was:
            return was
        p = self._back.transform(QgsPointXY(x, y))
        return p.x(), p.y()

    def to_work(self, geom):
        """A copy of a source geometry in the work system (curves, Z and M kept)."""
        return _moved(geom, self._forward_xy) if self.changed else QgsGeometry(geom)

    def back(self, geom):
        """A copy of a work geometry in the source system; vertices that came through ``to_work`` and were not
        moved are exactly the ones they were."""
        return _moved(geom, self._back_xy) if self.changed else QgsGeometry(geom)

    def point_to_work(self, point):
        return QgsPointXY(*self._forward_xy(point.x(), point.y())) if self.changed else QgsPointXY(point)

    def point_back(self, point):
        return QgsPointXY(*self._back_xy(point.x(), point.y())) if self.changed else QgsPointXY(point)


def measure(crs, context=None):
    """A QgsDistanceArea that measures geometry of ``crs`` on the ground (ellipsoid)."""
    if context is not None:
        from .algorithms.base import ground_measure

        return ground_measure(crs, context)
    project = QgsProject.instance()
    da = QgsDistanceArea()
    da.setSourceCrs(crs, project.transformContext())
    e = project.ellipsoid()
    da.setEllipsoid(e if e and e.upper() != "NONE" else crs.ellipsoidAcronym() or "EPSG:7030")
    return da


def length_m(geom, crs, context=None):
    """Ground length (or perimeter) in metres. Without a coordinate system the numbers are taken as metres."""
    if crs is None or not crs.isValid() or is_local(crs, geom.boundingBox(), context):
        plain = _perimeter(geom) if geom.type() == Qgis.GeometryType.Polygon else geom.length()
        return plain * (unit_metres(crs) or 1.0)
    da = measure(crs, context)
    v = da.measurePerimeter(geom) if geom.type() == Qgis.GeometryType.Polygon else da.measureLength(geom)
    return da.convertLengthMeasurement(v, Qgis.DistanceUnit.Meters)


def _perimeter(geom):
    return geom.constGet().perimeter() if not geom.isMultipart() else sum(
        p.perimeter() for p in geom.constGet().parts())


def area_m2(geom, crs, context=None):
    """Ground area in square metres. Without a coordinate system the numbers are taken as metres."""
    if crs is None or not crs.isValid() or is_local(crs, geom.boundingBox(), context):
        return geom.area() * (unit_metres(crs) or 1.0) ** 2
    da = measure(crs, context)
    return da.convertAreaMeasurement(da.measureArea(geom), Qgis.AreaUnit.SquareMeters)


def decimals_for(crs):
    """Decimals that keep a millimetre: 8 for degrees, 3 for metres and feet."""
    return 8 if crs is not None and crs.isValid() and crs.isGeographic() else 3
