"""Measures of one geometry as plain numbers: area and perimeter in square metres and metres, length in metres,
and a position as longitude and latitude. The project's ellipsoid is used (WGS 84 when the project has none), so a
layer in degrees gives real metres. Text is made later, by ``ui_kit.fmt``."""
from qgis.PyQt.QtCore import QByteArray
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsGeometry,
                       QgsPointXY, QgsProject)

WGS84 = "EPSG:4326"
MAX_VERTICES = 400_000


def _crs(key):
    crs = QgsCoordinateReferenceSystem(key) if isinstance(key, str) else key
    return crs if crs is not None and crs.isValid() else QgsCoordinateReferenceSystem(WGS84)


def distance_area(crs):
    da = QgsDistanceArea()
    da.setSourceCrs(crs, QgsProject.instance().transformContext())
    ellipsoid = QgsProject.instance().ellipsoid()
    if not ellipsoid or ellipsoid == "NONE":
        ellipsoid = crs.ellipsoidAcronym() or "EPSG:7030"
    da.setEllipsoid(ellipsoid)
    return da


def lonlat(point_xy, crs_key):
    """(lon, lat) in WGS 84 of a point given in ``crs_key``, or None."""
    try:
        crs = _crs(crs_key)
        pt = QgsPointXY(point_xy[0], point_xy[1])
        if crs.authid() != WGS84:
            pt = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem(WGS84), QgsProject.instance()).transform(pt)
        if pt.x() != pt.x() or pt.y() != pt.y():
            return None
        return (pt.x(), pt.y())
    except Exception:  # noqa: BLE001 - a bad transform is "no coordinates", never an error in the card
        return None


def of_geometry(geom, crs_key):
    """{"area": m2, "perimeter": m, "length": m, "lonlat": (lon, lat)}; only what the shape has. Never raises."""
    out = {}
    if geom is None or geom.isNull() or geom.isEmpty():
        return out
    try:
        crs = _crs(crs_key)
        gt = geom.type()
        if geom.constGet().nCoordinates() <= MAX_VERTICES:
            da = distance_area(crs)
            if gt == Qgis.GeometryType.Polygon:
                out["area"] = da.convertAreaMeasurement(da.measureArea(geom), Qgis.AreaUnit.SquareMeters)
                out["perimeter"] = da.convertLengthMeasurement(da.measurePerimeter(geom), Qgis.DistanceUnit.Meters)
            elif gt == Qgis.GeometryType.Line:
                out["length"] = da.convertLengthMeasurement(da.measureLength(geom), Qgis.DistanceUnit.Meters)
        if gt == Qgis.GeometryType.Point:
            centre = geom
        elif gt == Qgis.GeometryType.Line:
            centre = geom.interpolate(geom.length() / 2)
        else:
            centre = geom.centroid()
            if not geom.contains(centre):
                centre = geom.pointOnSurface()
        pt = centre.asPoint() if not centre.isNull() else geom.boundingBox().center()
        ll = lonlat((pt.x(), pt.y()), crs)
        if ll is not None:
            out["lonlat"] = ll
    except Exception:  # noqa: BLE001
        pass
    return out


def of_wkb(wkb, crs_key):
    geom = QgsGeometry()
    geom.fromWkb(QByteArray(bytes(wkb)))
    return of_geometry(geom, crs_key)
