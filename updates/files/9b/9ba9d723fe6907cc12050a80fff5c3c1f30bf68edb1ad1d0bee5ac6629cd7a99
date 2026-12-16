"""Projection advice at the view centre, in geographic degrees."""
import math
import re


def assess(auth, lon, lat, bounds=None, geographic=False, valid=True, description=""):
    """Return severity, translation key and optional rounded percentage."""
    if not valid:
        return "warning", "Invalid coordinate system", None
    if geographic:
        return "info", "Degrees: screen distances are not metres", None
    if auth in ("EPSG:3857", "EPSG:3395", "EPSG:900913", "ESRI:102100") and abs(lat) > 10:
        error = 100 * (1 / math.cos(math.radians(min(abs(lat), 89.9999))) - 1)
        return "warning", "Not suited to measuring here: lengths differ by about {p}%", round(error)
    outside = "warning", "This system was made for another region", None
    zone = re.fullmatch(r"EPSG:32[67](\d\d)", auth) or re.search(r"UTM zone (\d{1,2})", description, re.I)
    if zone and 1 <= int(zone[1]) <= 60:
        centre = 6 * int(zone[1]) - 183
        if abs((lon - centre + 180) % 360 - 180) > 4.5:
            return outside
    if bounds:
        west, south, east, north = bounds
        span = east - west if east >= west else east - west + 360
        in_longitude = (lon - west + 1) % 360 <= span + 2
        if not in_longitude or not south - 1 <= lat <= north + 1:
            return outside
    return "ok", "", None
