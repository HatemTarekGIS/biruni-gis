"""Pictures painted with QPainter that show a relation, a style or a raster rendering at a glance.

A relation picture always shows the same two parts: the layer you select from in teal, the layer you compare
with in ink, the measured thing (a shared edge, a distance) in brass. Style pictures show the same four-parcel
map or a row of points rendered the way the card says. Everything is drawn on a 48 x 32 sheet and scaled to the
size asked for, with strokes of a constant 1.5 px, so the result is crisp at every pixel ratio. Mirrored for
right to left, so the part that is read first stays at the reading start."""
import math

from qgis.PyQt.QtCore import QByteArray, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap

from . import tokens as tk
from .draw import smooth

NAMES = ("rel_intersect", "rel_inside", "rel_contain", "rel_touch", "rel_near", "rel_apart",
         "style_single", "style_type", "style_color", "style_size", "style_heat", "style_cluster",
         "raster_gray", "raster_color", "raster_shade", "raster_rgb")
SHEET_W, SHEET_H = 48.0, 32.0
_cache = {}


def _poly(points):
    path = QPainterPath(QPointF(*points[0]))
    for x, y in points[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    return path


class _Pen:
    """Colours and strokes of one picture."""

    def __init__(self, p, t, unit):
        self.p = p
        self.unit = unit            # sheet units that make one logical pixel
        self.ink = QColor(t["icon"])
        self.accent = QColor(t["accent"])
        self.brass = QColor(t["brass"])
        self.info = QColor(t["info"])
        self.ground = QColor(t["card"])
        self.t = t

    def stroke(self, color, w=1.5, dash=False):
        pen = QPen(color, w * self.unit, Qt.PenStyle.DashLine if dash else Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        if dash:
            pen.setDashPattern([2.5, 2.5])
        self.p.setPen(pen)

    def shape(self, path, color, fill=0.3, outline=True, w=1.5):
        p = self.p
        f = QColor(color)
        f.setAlphaF(fill)
        p.setBrush(f if fill else Qt.BrushStyle.NoBrush)
        if outline:
            self.stroke(color, w)
        else:
            p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(path)

    def line(self, a, b, color, w=1.5, dash=False):
        self.stroke(color, w, dash)
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        self.p.drawLine(QPointF(*a), QPointF(*b))

    def dot(self, c, r, color, fill=0.5, ring=True):
        f = QColor(color)
        f.setAlphaF(fill)
        self.p.setBrush(f)
        if ring:
            self.stroke(color, 1.5)
        else:
            self.p.setPen(Qt.PenStyle.NoPen)
        self.p.drawEllipse(QPointF(*c), r, r)


# ---- relations -------------------------------------------------------------------------------------------------
def rel_intersect(d):
    a = _poly([(4, 9), (24, 6), (29, 17), (22, 27), (6, 24)])
    b = _poly([(19, 5), (42, 8), (44, 22), (32, 28), (21, 20)])
    d.shape(b, d.ink, 0.07)
    d.shape(a, d.accent, 0.28)
    d.shape(a.intersected(b), d.accent, 0.7, outline=False)
    d.stroke(d.ink)
    d.p.setBrush(Qt.BrushStyle.NoBrush)
    d.p.drawPath(b)
    d.stroke(d.accent)
    d.p.drawPath(a)


def rel_inside(d):
    d.shape(_poly([(4, 5), (44, 4), (45, 27), (5, 28)]), d.ink, 0.07)
    d.shape(_poly([(15, 11), (30, 10), (34, 20), (18, 22)]), d.accent, 0.45)


def rel_contain(d):
    d.shape(_poly([(4, 5), (44, 4), (45, 27), (5, 28)]), d.accent, 0.26)
    d.shape(_poly([(15, 11), (30, 10), (34, 20), (18, 22)]), d.ink, 0.14)


def rel_touch(d):
    d.shape(_poly([(23, 5), (43, 9), (44, 24), (23, 27)]), d.ink, 0.07)
    d.shape(_poly([(4, 7), (23, 5), (23, 27), (6, 26)]), d.accent, 0.3)
    d.line((23, 4.2), (23, 27.8), d.brass, 2.4)


def _two(d, gap_a, gap_b):
    d.shape(_poly(gap_a), d.accent, 0.3)
    d.shape(_poly(gap_b), d.ink, 0.07)


def rel_near(d):
    _two(d, [(3, 9), (16, 7), (18, 24), (5, 26)], [(30, 8), (44, 6), (45, 25), (32, 27)])
    d.line((18.5, 16.5), (29.5, 16.5), d.brass, 1.5)
    for x in (18.5, 29.5):
        d.line((x, 12.5), (x, 20.5), d.brass, 1.5)
    for x in (21.25, 24, 26.75):
        d.line((x, 14.5), (x, 18.5), d.brass, 1.2)


def rel_apart(d):
    _two(d, [(3, 10), (13, 8), (15, 22), (5, 24)], [(34, 8), (44, 10), (45, 24), (35, 26)])
    d.line((19, 16), (29, 16), d.ink, 1.2, dash=True)


# ---- styles ----------------------------------------------------------------------------------------------------
PARCELS = ([(3, 4), (19, 3), (21, 16), (4, 18)], [(24, 4), (45, 5), (44, 17), (26, 16)],
           [(4, 21), (24, 20), (26, 29), (5, 29)], [(29, 20), (44, 21), (45, 29), (31, 29)])


def style_single(d):
    for pts in PARCELS:
        d.shape(_poly(pts), d.accent, 0.36)


def style_type(d):
    for pts, color in zip(PARCELS, (d.accent, d.brass, d.info, d.brass)):
        d.shape(_poly(pts), color, 0.5)


def style_color(d):
    for pts, a in zip(PARCELS, (0.16, 0.38, 0.62, 0.9)):
        d.shape(_poly(pts), d.accent, a)


def style_size(d):
    for c, r in (((9, 16), 3.2), ((22, 16), 5.6), ((38, 16), 9.0)):
        d.dot(c, r, d.accent, 0.4)


def style_heat(d):
    for (rx, ry), a in (((20, 13), 0.1), ((14.5, 9.5), 0.2), ((9, 6), 0.38), ((4, 2.8), 0.75)):
        path = QPainterPath()
        path.addEllipse(QPointF(24, 16), rx, ry)
        d.shape(path, d.accent, a, outline=False)
    for c in ((5, 6), (9, 26), (43, 7), (42, 25), (33, 4), (15, 29)):
        d.dot(c, 1.1, d.ink, 0.7, ring=False)


def style_cluster(d):
    d.dot((14, 14), 9.5, d.accent, 0.22)
    d.dot((14, 14), 4.2, d.accent, 0.8, ring=False)
    d.dot((36, 11), 6.5, d.accent, 0.22)
    d.dot((36, 11), 3.0, d.accent, 0.8, ring=False)
    for c in ((31, 25), (41, 24), (7, 27)):
        d.dot(c, 1.9, d.ink, 0.85, ring=False)


# ---- rasters ---------------------------------------------------------------------------------------------------
COLS, ROWS = 8, 5
X0, Y0, CW, CH = 4.0, 4.0, 5.0, 4.8


def _field(c, r):
    return min(1.0, max(0.0, (math.sin(c * 0.85 + 0.4) + math.cos(r * 1.25 + c * 0.45) + 2.0) / 4.0))


def _cells(d, color_of):
    d.p.setPen(Qt.PenStyle.NoPen)
    for r in range(ROWS):
        for c in range(COLS):
            d.p.setBrush(color_of(c, r))
            d.p.drawRect(QRectF(X0 + c * CW, Y0 + r * CH, CW + 0.15, CH + 0.15))
    d.stroke(d.accent, 1.2)         # the raster's own edge, teal like any layer being styled
    d.p.setBrush(Qt.BrushStyle.NoBrush)
    d.p.drawRect(QRectF(X0, Y0, CW * COLS, CH * ROWS))


def raster_gray(d):
    def grey(c, r):
        return tk.mix(d.ground, d.ink, 0.12 + 0.8 * _field(c, r))
    _cells(d, grey)


def raster_color(d):
    def pick(c, r):
        v = round(_field(c, r) * 4) / 4        # five classes, as a classified raster shows them
        return tk.mix(d.info, d.accent, v * 2) if v < 0.5 else tk.mix(d.accent, d.brass, (v - 0.5) * 2)
    _cells(d, pick)


def _hill(x, y):
    return math.exp(-(((x - 3.6) / 2.6) ** 2 + ((y - 2.0) / 1.8) ** 2))


def raster_shade(d):
    def lit(c, r):
        slope = (_hill(c - 0.5, r) - _hill(c + 0.5, r)) + (_hill(c, r - 0.5) - _hill(c, r + 0.5))   # light from the north west
        return tk.mix(d.ground, d.ink, min(0.95, max(0.1, 0.42 + slope * 1.6)))
    _cells(d, lit)


_NATURAL = ("#4F7FA8", "#9BB6CC", "#8FAE62", "#5E8C4A", "#C9B27C", "#7A6A52")


def raster_rgb(d):
    def natural(c, r):
        return QColor(_NATURAL[min(5, int(_field(c, r) * 5.99))])
    _cells(d, natural)


_DRAW = {n: globals()[n] for n in NAMES}


def _unit_size(size):
    return (float(size[0]), float(size[1])) if isinstance(size, (tuple, list)) else (float(size), float(size) * 2 / 3)


def picture(name, t, size, dpr=1.0, rtl=False):
    """The named picture as a QPixmap of ``size`` logical pixels (an int is the width, the height follows the
    3:2 sheet) at pixel ratio ``dpr``. Cached per name, theme, size, ratio and direction."""
    if name not in _DRAW:
        raise KeyError(f"no picture named {name}")
    w, h = _unit_size(size)
    key = (name, tk.mode_of(t), round(w), round(h), dpr, bool(rtl))
    if key in _cache:
        return _cache[key]
    if len(_cache) > 400:
        _cache.clear()
    pm = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    smooth(p)
    k = min(w / SHEET_W, h / SHEET_H)
    p.translate((w - SHEET_W * k) / 2, (h - SHEET_H * k) / 2)
    p.scale(k, k)
    if rtl:
        p.translate(SHEET_W, 0)
        p.scale(-1, 1)
    _DRAW[name](_Pen(p, t, 1 / k))
    p.end()
    _cache[key] = pm
    return pm


def forget():
    _cache.clear()


# ---- one geometry ----------------------------------------------------------------------------------------------
def _rings(geom):
    """([rings of polygons], [lines], [points]) as lists of (x, y), from any geometry."""
    from qgis.core import Qgis

    gt = geom.type()
    if gt == Qgis.GeometryType.Polygon:
        polys = geom.asMultiPolygon() if geom.isMultipart() else [geom.asPolygon()]
        return [[[(q.x(), q.y()) for q in ring] for ring in poly] for poly in polys if poly], [], []
    if gt == Qgis.GeometryType.Line:
        lines = geom.asMultiPolyline() if geom.isMultipart() else [geom.asPolyline()]
        return [], [[(q.x(), q.y()) for q in ln] for ln in lines if ln], []
    pts = geom.asMultiPoint() if geom.isMultipart() else [geom.asPoint()]
    return [], [], [(q.x(), q.y()) for q in pts]


def shape_thumb(wkb, t, size, dpr=1.0):
    """A small drawing of one geometry (WKB bytes) fitted into ``size`` (an int for a square)."""
    from qgis.core import QgsGeometry

    w, h = (float(size[0]), float(size[1])) if isinstance(size, (tuple, list)) else (float(size),) * 2
    pm = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(dpr)
    geom = QgsGeometry()
    geom.fromWkb(QByteArray(bytes(wkb)))
    if geom.isNull() or geom.isEmpty():
        return pm
    bb = geom.boundingBox()
    if geom.constGet().nCoordinates() > 3000:
        light = geom.simplify(max(bb.width(), bb.height()) / 150)
        geom = geom if light.isNull() else light
    polys, lines, pts = _rings(geom)
    pad = 5.0
    bw, bh = max(bb.width(), 1e-12), max(bb.height(), 1e-12)
    flat = bb.width() == 0 and bb.height() == 0
    k = min((w - 2 * pad) / bw, (h - 2 * pad) / bh) if not flat else 1.0
    cx, cy = bb.center().x(), bb.center().y()

    def pt(x, y):
        return QPointF(w / 2 + (x - cx) * k, h / 2 - (y - cy) * k)

    p = QPainter(pm)
    smooth(p)
    accent = QColor(t["accent"])
    fill = QColor(accent)
    fill.setAlphaF(0.28)
    for poly in polys:
        path = QPainterPath()
        for ring in poly:
            if len(ring) < 2:
                continue
            path.moveTo(pt(*ring[0]))
            for x, y in ring[1:]:
                path.lineTo(pt(x, y))
            path.closeSubpath()
        p.setPen(QPen(accent, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(fill)
        p.drawPath(path)
    for ln in lines:
        path = QPainterPath(pt(*ln[0]))
        for x, y in ln[1:]:
            path.lineTo(pt(x, y))
        p.setPen(QPen(accent, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
    for x, y in pts[:200]:
        p.setPen(QPen(accent, 1.5))
        p.setBrush(fill)
        p.drawEllipse(pt(x, y), 3.5, 3.5)
    p.end()
    return pm
