import time

from qgis.core import QgsProcessingAlgorithm
from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QThread

from ..i18n import tr


_LAST_PUMP = [0.0]


def keep_alive():
    """For a tool that has to run on the main thread (it may edit the layer): let the window repaint - progress bar,
    no "not responding" - about four times a second, without letting a click reach a half-done run."""
    app = QCoreApplication.instance()
    if app is None or QThread.currentThread() is not app.thread():
        return
    now = time.monotonic()
    if now - _LAST_PUMP[0] >= 0.25:
        _LAST_PUMP[0] = now
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)


class BiruniAlgorithm(QgsProcessingAlgorithm):
    """Common plumbing: translated texts, one class per tool."""

    ID = ""
    NAME = ""
    GROUP = ""
    GROUP_ID = ""
    HELP = ""

    def name(self):
        return self.ID

    def displayName(self):  # noqa: N802
        return tr(self.NAME)

    def group(self):
        return tr(self.GROUP)

    def groupId(self):  # noqa: N802
        return self.GROUP_ID

    def shortHelpString(self):  # noqa: N802
        return tr(self.HELP)

    def createInstance(self):  # noqa: N802
        return type(self)()


def ellipsoid_of(context, crs=None):
    """The ellipsoid to measure on: the project's, else the layer's own, else WGS 84 (a project may say NONE)."""
    e = (context.ellipsoid() or "").strip() if context is not None else ""
    if e and e.upper() != "NONE":
        return e
    if crs is not None and crs.isValid() and crs.ellipsoidAcronym():
        return crs.ellipsoidAcronym()
    return "EPSG:7030"


def ground_measure(crs, context):
    """A QgsDistanceArea that measures lengths and areas on the ground (ellipsoid) for a layer in degrees."""
    from qgis.core import QgsDistanceArea

    da = QgsDistanceArea()
    da.setSourceCrs(crs, context.transformContext())
    da.setEllipsoid(ellipsoid_of(context, crs))
    return da


def equal_area_crs(lon, lat, crs):
    """A metric equal-area system centred on (lon, lat), on the ellipsoid of the geographic `crs`: areas measured in
    it are the ground (ellipsoid) areas, anywhere on Earth."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsEllipsoidUtils

    ell = QgsEllipsoidUtils.ellipsoidParameters(crs.ellipsoidAcronym() or "EPSG:7030")
    axes = f"+a={ell.semiMajor} +b={ell.semiMinor}" if ell.valid else "+ellps=WGS84"
    return QgsCoordinateReferenceSystem.fromProj(
        f"+proj=laea +lat_0={lat:.9f} +lon_0={lon:.9f} +x_0=0 +y_0=0 {axes} +units=m +no_defs")


def polygonal(geom):
    """The polygon part of a geometry (GEOS overlays may return collections
    with stray points/lines), as a multipolygon; None when there is none."""
    from qgis.core import Qgis, QgsGeometry

    if geom is None or geom.isEmpty():
        return None
    if geom.type() == Qgis.GeometryType.Polygon:
        g = QgsGeometry(geom)
    else:
        parts = [p for p in geom.asGeometryCollection() if p.type() == Qgis.GeometryType.Polygon]
        if not parts:
            return None
        g = QgsGeometry.collectGeometry(parts)
    g.convertToMultiType()
    return g
