"""What the windows about coordinate systems ask of the engine, and of the parts of Biruni that may be missing."""
import math

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsMessageLog, QgsPointXY, QgsProject,
                       QgsRectangle)
from qgis.PyQt.QtCore import QPointF

from .. import i18n, units
from ..i18n import tr
from ..ui_kit import fmt

_MISSING = object()


def wgs84():
    return QgsCoordinateReferenceSystem("EPSG:4326")


def log(where, exc):
    QgsMessageLog.logMessage(f"{where}: {type(exc).__name__}: {exc}", "Biruni")


def attempt(where, function, *args, default=None):
    """``function(*args)``, or ``default`` when that part is not there yet or fails: a window leaves it out."""
    try:
        return function(*args)
    except NotImplementedError:
        return default
    except Exception as exc:  # noqa: BLE001 - the window works without this part
        log(where, exc)
        return default


def transform_point(src, dst, x, y, context=None):
    """(x, y) in ``dst``, or None when the point cannot be carried there."""
    try:
        t = QgsCoordinateTransform(src, dst, context or QgsProject.instance().transformContext())
        p = t.transform(QgsPointXY(x, y))
    except Exception:  # noqa: BLE001 - outside what a projection can hold
        return None
    if not (math.isfinite(p.x()) and math.isfinite(p.y())):
        return None
    return (p.x(), p.y())


def to_lonlat(crs, x, y, context=None):
    p = transform_point(crs, wgs84(), x, y, context)
    if p is None or not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90):
        return None
    return p


def corners(rect):
    """The four corners and the centre of a rectangle."""
    return [(rect.xMinimum(), rect.yMinimum()), (rect.xMaximum(), rect.yMinimum()),
            (rect.xMaximum(), rect.yMaximum()), (rect.xMinimum(), rect.yMaximum()),
            (rect.center().x(), rect.center().y())]


def lonlat_box(crs, rect, context=None):
    """The rectangle ``rect`` of ``crs`` in longitude and latitude, or None."""
    if rect is None or rect.isNull() or not rect.isFinite() or crs is None or not crs.isValid():
        return None
    points = [p for x, y in corners(rect) if (p := to_lonlat(crs, x, y, context)) is not None]
    if not points:
        return None
    return QgsRectangle(min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points),
                        max(p[1] for p in points))


class Operation:
    """What the engine does between two systems at a place."""

    def __init__(self, name="", accuracy=None, ballpark=False, fallback=False, known=True, stored=False):
        self.name, self.accuracy, self.ballpark, self.fallback = name, accuracy, ballpark, fallback
        self.known, self.stored = known, stored


def engine_operation(src, dst, lonlat=None, project=None):
    """The operation the engine uses from ``src`` to ``dst`` for this project, or None."""
    project = project or QgsProject.instance()
    if lonlat is None:
        area = src.bounds()
        lonlat = (area.center().x(), area.center().y()) if not area.isEmpty() else (0.0, 0.0)
    context = project.transformContext()
    point = transform_point(wgs84(), src, lonlat[0], lonlat[1], context)
    if point is None:
        return None
    try:
        t = QgsCoordinateTransform(src, dst, context)
        t.transform(QgsPointXY(*point))
        details = t.instantiatedCoordinateOperationDetails()
        fallback = t.fallbackOperationOccurred()
        stored = context.hasTransform(src, dst)
    except Exception:  # noqa: BLE001
        return None
    name = details.name or ""
    accuracy = details.accuracy if details.accuracy is not None and details.accuracy >= 0 else None
    return Operation(name, accuracy, "ballpark" in name.lower(), fallback, stored=stored)


def metres(value):
    """A distance with its unit, as one piece that reads in the direction of the interface."""
    if value is None:
        return tr("not known")
    if abs(value) < 1 and units.length_for_country(fmt._country()) == "m":     # centimetres matter here
        text = fmt._with_unit(fmt.number(round(value, 2), 2), "m")
    else:
        text = fmt.length(round(value, 1))
    return ("\u2067" if i18n.is_rtl() else "\u2066") + text + "\u2069"


def accuracy_line(entry, crs, lonlat, project=None):
    """One line about the way from a system to WGS 84 at a place."""
    op = engine_operation(crs, wgs84(), lonlat, project)
    if op is None:
        return tr("No transformation to WGS 84 is known here")
    if op.ballpark or op.fallback:
        return tr("Only an approximate transformation to WGS 84")
    if op.accuracy is not None and op.accuracy > 0:
        return tr("To WGS 84 with an accuracy of {m}").format(m=metres(op.accuracy))
    if (entry is not None and entry.wgs84) or op.accuracy == 0:
        return tr("No datum change")
    if " + " not in op.name and op.accuracy is None:
        return tr("No datum change")
    return tr("Transformation accuracy not known")


def _number(v, decimals):
    return f"{v:.{decimals}f}"


def coordinates(crs, x, y):
    """A point in the words of its system, as one left-to-right piece."""
    if crs is not None and crs.isValid() and crs.isGeographic():
        return fmt.isolate(f"{_number(y, 6)}, {_number(x, 6)}")
    return fmt.isolate(f"E {_number(x, 2)}, N {_number(y, 2)}")


def place_text(lonlat):
    if lonlat is None:
        return tr("outside the world")
    return fmt.isolate(f"{lonlat[1]:.5f}, {lonlat[0]:.5f}")


def direction(east, north):
    """Which way a shift goes, in words."""
    names = (tr("north"), tr("north-east"), tr("east"), tr("south-east"), tr("south"), tr("south-west"),
             tr("west"), tr("north-west"))
    angle = math.degrees(math.atan2(east, north)) % 360
    return names[int((angle + 22.5) // 45) % 8]


def offset_point(centre, east, north, scale):
    return QPointF(centre.x() + east * scale, centre.y() - north * scale)
