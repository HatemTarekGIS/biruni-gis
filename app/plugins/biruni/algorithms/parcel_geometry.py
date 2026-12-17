"""Pure-Python geometry helpers shared by parcel boundary tools."""


def polygon_area(pts):
    """Signed area of a polygon ring [(x, y)] (positive when counter-clockwise)."""
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i - 1]
        x2, y2 = pts[i]
        a += x1 * y2 - x2 * y1
    return a / 2


def _normal_dir(az):
    """Cardinal direction (N, E, S, W) that an outward normal azimuth (degrees clockwise from north) faces."""
    az %= 360
    if az >= 315 or az < 45:
        return "N"
    if az < 135:
        return "E"
    if az < 225:
        return "S"
    return "W"
