"""Extents of data that may be a single point or a straight line.

QGIS says ``isEmpty()`` for a rectangle with no width or no height, so one point and points on one line look
"empty" although they are a real place. ``isNull()`` is true only when there is nothing at all. These two helpers
keep the difference in one place:

- ``has_place(rect)``: there is a place (a point, a line or an area) with finite numbers.
- ``with_room(rect)``: the same place with a positive width and height, ready to zoom to or to put in a map.
"""

from qgis.core import QgsRectangle

ROOM_METRES = 100.0        # half-side of the window around a single point, in metres
ROOM_DEGREES = 0.001       # the same in degrees (about 110 m)
LINE_SHARE = 0.25          # a straight line gets a width of this share of its length on both sides


def has_place(rect):
    """True when ``rect`` holds a place: one point, a straight line or an area. False for None and for no extent."""
    if rect is None:
        return False
    try:
        return (not rect.isNull()) and rect.isFinite()
    except Exception:  # noqa: BLE001
        return False


def has_area(rect):
    """True when ``rect`` has a positive width and a positive height."""
    return has_place(rect) and rect.width() > 0 and rect.height() > 0


def with_room(rect, geographic=False, room=None):
    """A copy of ``rect`` whose width and height are both positive.

    An area is returned unchanged. A point gets ``room`` on every side (default 100 m, or 0.001 degrees). A straight
    line gets a quarter of its length (at least ``room``) on both sides. Returns None when ``rect`` has no place.
    """
    if not has_place(rect):
        return None
    out = QgsRectangle(rect)
    if out.width() > 0 and out.height() > 0:
        return out
    room = room or (ROOM_DEGREES if geographic else ROOM_METRES)
    pad = max(room, LINE_SHARE * max(out.width(), out.height()))
    if out.width() <= 0:
        out.setXMinimum(out.xMinimum() - pad)
        out.setXMaximum(out.xMaximum() + pad)
    if out.height() <= 0:
        out.setYMinimum(out.yMinimum() - pad)
        out.setYMaximum(out.yMaximum() + pad)
    return out


def union(rects):
    """The combined rectangle of every rect that has a place (a point or a line counts); None when none has."""
    box = None
    for r in rects:
        if not has_place(r):
            continue
        if box is None:
            box = QgsRectangle(r)
        else:
            box.combineExtentWith(r)
    return box
