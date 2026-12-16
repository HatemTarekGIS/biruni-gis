"""Text for numbers, dates, measures and coordinates, always in the user's format. Digits stay Latin; a coordinate
or a code is isolated so Arabic text around it cannot reorder it."""
import datetime

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QDate, QLocale

from .. import i18n, units

COORD_KEY = "biruni/statusbar/coord-format"
REGION_KEY = "biruni/region"
STYLES = ("dd", "dms", "utm")


def isolate(text):
    """A left-to-right isolate: same marks as menus.plate.isolate."""
    return f"⁦{text}⁩"


def count(n):
    return i18n.format_number(int(n), 0)


def number(v, decimals=None):
    """1,250.5; a whole number has no decimals; ``decimals`` fixes them."""
    if v is None:
        return ""
    if decimals is None:
        decimals = 0 if float(v) == int(v) else 2
        text = i18n.format_number(v, decimals)
        if decimals:
            point = i18n.format_number(0.5, 1)[1]
            text = text.rstrip("0").rstrip(point)
        return text
    return i18n.format_number(v, decimals)


_LATIN = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def date(v):
    """A date as 12 March 2026 in the interface language (Latin digits); text that is not a date comes back as it is."""
    if v is None or v == "":
        return ""
    try:
        if isinstance(v, str):
            v = datetime.date.fromisoformat(v[:10])
        elif hasattr(v, "date") and callable(v.date):    # QDateTime, datetime
            v = v.date()
        if isinstance(v, QDate):
            q = v
        else:
            q = QDate(v.year, v.month, v.day)
        if not q.isValid():
            return str(v)
        locale = QLocale(i18n.language_info().qgis_locale)
        return locale.toString(q, "d MMMM yyyy").translate(_LATIN)
    except (ValueError, TypeError, AttributeError):
        return str(v)


def _country():
    return str(QgsSettings().value(REGION_KEY, "") or "").upper()


def _with_unit(value_text, unit_id):
    return f"{value_text} {units.get(unit_id).name(i18n.lang())}"


def length(m):
    """Metres as 141.2 m or 1.24 km; feet where the chosen country measures in feet."""
    if m is None:
        return ""
    unit = units.length_for_country(_country())
    if unit != "m":
        return units.length_text(m, unit, i18n.lang(), 1)
    if abs(m) >= 1000:
        return _with_unit(number(round(m / 1000, 2)), "km")
    return _with_unit(number(m, 1), "m")


def area(m2):
    """Square metres as 1,204.6 m2 or 3.4 km2, or in the units of the chosen country (feddan, kanal, acre...)."""
    if m2 is None:
        return ""
    chosen = units.for_country(_country())
    if chosen != ["m2"]:
        return units.area_text(m2, chosen, i18n.lang(), 2)
    if abs(m2) >= 1_000_000:
        return _with_unit(number(round(m2 / 1_000_000, 2)), "km2")
    return _with_unit(number(m2, 1), "m2")


def coord(lon, lat, style=None):
    """A position as ``lat, lon`` in decimal degrees ("dd"), degrees minutes seconds ("dms") or UTM ("utm").
    ``style`` None reads the status bar's choice. Always one left-to-right run."""
    from .. import coords

    style = style or str(QgsSettings().value(COORD_KEY, "dd") or "dd")
    if style == "dms":
        text = f"{coords.dms(lat, 'N', 'S')} {coords.dms(lon, 'E', 'W')}"
    elif style == "utm":
        zone, north, e, n = coords.to_utm(lon, lat)
        text = f"{zone}{'N' if north else 'S'} {e:.2f} {n:.2f}"
    else:
        text = f"{lat:.6f}, {lon:.6f}"
    return isolate(text)
