"""Read embedded positions only. No URL is opened, even for redirects."""
import re
from urllib.parse import unquote

LIMIT = 2048
SHORT = "Open the short link in the browser and copy its full address"
INVALID = "This text is not a coordinate"
_NUM = r"([+-]?\d{1,3}(?:\.\d{1,16})?)"
_PAIR = _NUM + r" *, *" + _NUM
_PATTERNS = (
    r"!3d" + _NUM + "!4d" + _NUM,
    r"(?:[?&](?:q|query|ll|destination|daddr)=(?:loc:)?|^geo:|/place/)" + _PAIR,
    "@" + _PAIR + r"(?:," + _NUM + "z)?",
    r"[?&]cp=" + _NUM + "~" + _NUM,
)


def short_link(text):
    return bool(re.match(r"^(?:https?://)?(?:maps\.app\.goo\.gl|goo\.gl|g\.co|binged\.it|"
                         r"apple\.co|(?:www\.)?(?:osm\.org|openstreetmap\.org)/go)/", text.strip(), re.I))


def _position(lat, lon, zoom=None):
    lat, lon = float(lat), float(lon)
    z = float(zoom) if zoom else None
    if abs(lat) <= 90 and abs(lon) <= 180 and (z is None or 0 <= z <= 25):
        return lon, lat, z


def parse_map_link(text):
    """Return (longitude, latitude, optional zoom) or None."""
    if not isinstance(text, str) or len(text) > LIMIT or short_link(text):
        return None
    s = unquote(text.strip()).lower()
    view = re.search("#map=" + _NUM + "/" + _NUM + "/" + _NUM + r"(?![\d.])", s)
    lat = re.search("[?&]mlat=" + _NUM + r"(?![\d.])", s)
    lon = re.search("[?&]mlon=" + _NUM + r"(?![\d.])", s)
    if lat and lon:
        return _position(lat[1], lon[1], view[1] if view else None)
    if view:
        return _position(view[2], view[3], view[1])
    for pattern in _PATTERNS:
        match = re.search(pattern + r"(?![\d.])", s)
        if match:
            return _position(*match.groups())


def destination(text, crs):
    """Keep the general coordinate parser away from URL metadata and long input."""
    if not isinstance(text, str) or len(text) > LIMIT:
        return None, INVALID
    if short_link(text):
        return None, SHORT
    s = " ".join(text.strip("\u2066\u2069").split())
    if len(s) <= 128 and re.fullmatch(r"""[\d\s+.,;°′″'"/()\-،٫a-zشجغق]+""", s, re.I):
        from ..coords import parse_any

        try:
            point = parse_any(s, plain_crs=crs)
            if point and abs(point[0]) <= 180 and abs(point[1]) <= 90:
                return (*point, None), ""
        except (ValueError, OverflowError, RuntimeError, IndexError):
            pass
    point = parse_map_link(s)
    return point, "" if point else INVALID
