r"""Review 12-24, phase 4 (measuring and editing tools): a typed length is that length on the ground.

Run:  engine\bin\python-qgis.bat tests\test_ground_lengths.py

The same sketch is drawn in Web Mercator, degrees, UTM and a foot system (Saudi Arabia and California, the latter
for the US-foot system) and measured with geographiclib's geodesic through pyproj - not with the plugin's helpers.
"""
import math
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,  # noqa: E402
                       QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsSnappingConfig,
                       QgsTolerance, QgsVectorLayer)
from qgis.PyQt.QtCore import QEvent, QPoint, Qt  # noqa: E402
from qgis.PyQt.QtGui import QKeyEvent  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from pyproj import Geod  # noqa: E402
from qgis.gui import QgsAdvancedDigitizingDockWidget, QgsMapCanvas, QgsMapMouseEvent  # noqa: E402
from qgis.PyQt.QtWidgets import QFrame  # noqa: E402

from biruni.editing import construct, modify_tools as mt  # noqa: E402

GEOD = Geod(ellps="WGS84")
WGS = QgsCoordinateReferenceSystem("EPSG:4326")
RIYADH, CALIFORNIA = (46.7, 24.7), (-121.5, 38.5)
CASES = [("EPSG:3857", RIYADH), ("EPSG:4326", RIYADH), ("EPSG:32638", RIYADH), ("EPSG:2227", CALIFORNIA)]
TOL = 0.0012          # 0.12 %: the work system is true to 0.1 %

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


project = QgsProject.instance()
project.setEllipsoid("EPSG:7030")
project.setDistanceUnits(Qgis.DistanceUnit.Meters)
project.setAreaUnits(Qgis.AreaUnit.SquareMeters)
canvas = QgsMapCanvas()
canvas.setFrameShape(QFrame.Shape.NoFrame)
canvas.resize(800, 800)
canvas.show()
cad = QgsAdvancedDigitizingDockWidget(canvas)


def lonlat(crs, p):
    q = QgsCoordinateTransform(crs, WGS, project).transform(QgsPointXY(p[0], p[1]))
    return q.x(), q.y()


def ground(crs, a, b):
    """(azimuth from true north, metres) from a to b, map points."""
    az, _back, d = GEOD.inv(*lonlat(crs, a), *lonlat(crs, b))
    return az % 360, d


def is_len(crs, a, b, want):
    return abs(ground(crs, a, b)[1] - want) <= want * TOL


def vertices(g):
    return [(v.x(), v.y()) for v in g.vertices()]


def pix(p):
    q = canvas.getCoordinateTransform().transform(QgsPointXY(*p))
    return QPoint(round(q.x()), round(q.y()))


def mouse(tool, kind, p, button=Qt.MouseButton.LeftButton):
    t = {"move": QEvent.Type.MouseMove, "press": QEvent.Type.MouseButtonPress,
         "release": QEvent.Type.MouseButtonRelease}[kind]
    held = Qt.MouseButton.NoButton if kind == "move" else button
    e = QgsMapMouseEvent(canvas, t, pix(p), held, held, Qt.KeyboardModifier.NoModifier)
    {"move": tool.canvasMoveEvent, "press": tool.canvasPressEvent, "release": tool.canvasReleaseEvent}[kind](e)


def click(tool, p):
    mouse(tool, "move", p)
    mouse(tool, "press", p)
    mouse(tool, "release", p)


def key(tool, k, text=""):
    tool.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier, text))


def typed(tool, field, text):
    key(tool, field, chr(field).lower())
    for ch in text:
        key(tool, Qt.Key.Key_unknown, ch)


def enter(tool):
    key(tool, Qt.Key.Key_Return, "\r")


def lengths_and_angles(code, place):
    crs = QgsCoordinateReferenceSystem(code)
    project.removeAllMapLayers()
    project.setCrs(crs)
    canvas.setDestinationCrs(crs)
    centre = QgsCoordinateTransform(WGS, crs, project).transform(QgsPointXY(*place))
    half = {"EPSG:4326": 0.0006, "EPSG:2227": 200.0}.get(code, 60.0)
    canvas.setExtent(QgsRectangle(centre.x() - half, centre.y() - half, centre.x() + half, centre.y() + half))

    def mem(kind, wkt=None):
        lyr = QgsVectorLayer(f"{kind}?crs={code}&field=n:integer", kind, "memory")
        project.addMapLayer(lyr)
        if wkt:
            f = QgsFeature(lyr.fields())
            f.setGeometry(QgsGeometry.fromWkt(wkt))
            lyr.dataProvider().addFeatures([f])
            lyr.updateExtents()
        return lyr

    start = (centre.x() + half * 0.0137, centre.y() - half * 0.0291)
    marker = mem("Point", f"POINT({start[0]!r} {start[1]!r})")
    roads, lots = mem("CompoundCurve"), mem("CurvePolygon")
    canvas.setLayers([marker, roads, lots])
    cfg = QgsSnappingConfig()
    cfg.setEnabled(True)
    cfg.setMode(Qgis.SnappingMode.AllLayers)
    cfg.setTypeFlag(Qgis.SnappingType.Vertex)
    cfg.setTolerance(12)
    cfg.setUnits(QgsTolerance.UnitType.Pixels)
    project.setSnappingConfig(cfg)
    canvas.snappingUtils().setConfig(cfg)

    def tool(lyr, mode, **opt):
        t = construct.ConstructTool(canvas, cad, lyr, None, mode, dict({"autoshape": False}, **opt))
        lyr.startEditing()
        canvas.setMapTool(t)
        return t

    def made(lyr):
        return lyr.getFeature(t.last_fids[-1]).geometry()

    near = (start[0] + half / 200, start[1])          # a few pixels off: snaps back to the marker

    # a line: 25 m on a bearing of 90, the live length, the snapped start
    t = tool(roads, "polyline")
    click(t, near)
    check(t.verts == [start], f"{code}: the click snapped to the vertex exactly")
    typed(t, Qt.Key.Key_L, "25")
    key(t, Qt.Key.Key_Tab, "\t")
    for ch in "90":
        key(t, Qt.Key.Key_unknown, ch)
    enter(t)
    az, d = ground(crs, t.verts[0], t.verts[1])
    check(abs(d - 25) <= 25 * TOL, f"{code}: typed 25 m is {d:.3f} m on the ground")
    check(abs(az - 90) <= 1.5, f"{code}: typed bearing 90 runs at {az:.2f} from true north")
    t.cursor = None
    shown = t.hud_lines()
    check(any("25.00 m" in s for s in shown), f"{code}: the live length says 25.00 m: {shown}")
    check(any("90.00" in s for s in shown), f"{code}: the live bearing says 90: {shown}")
    key(t, Qt.Key.Key_F2)
    v = vertices(made(roads))
    check(v[0] == start, f"{code}: the shared vertex stays identical: {v[0]} {start}")
    check(is_len(crs, v[0], v[1], 25), f"{code}: the line built is 25 m")

    # right angle from a typed traverse: the second side is square on the ground
    t = tool(roads, "right_angle_line")
    click(t, near)
    typed(t, Qt.Key.Key_L, "25")
    enter(t)
    click(t, (t.verts[1][0], t.verts[1][1] + half / 4))
    click(t, (t.verts[2][0] - half / 4, t.verts[2][1] + half / 40))
    turn = (ground(crs, t.verts[2], t.verts[3])[0] - ground(crs, t.verts[2], t.verts[1])[0]) % 180
    check(abs(turn - 90) < 0.05, f"{code}: right-angle corner is {turn:.3f} degrees")
    t.reset()

    # rectangle 25 x 10
    t = tool(lots, "rectangle")
    click(t, near)
    typed(t, Qt.Key.Key_L, "25")
    key(t, Qt.Key.Key_Tab, "\t")
    for ch in "90":
        key(t, Qt.Key.Key_unknown, ch)
    enter(t)
    mouse(t, "move", (start[0] + half / 5, start[1] + half / 5))
    typed(t, Qt.Key.Key_L, "10")
    enter(t)
    r = vertices(made(lots))
    sides = [ground(crs, r[i], r[i + 1])[1] for i in range(4)]
    check(all(abs(s - w) <= w * TOL for s, w in zip(sides, (25, 10, 25, 10))), f"{code}: rectangle sides {sides}")
    turn = (ground(crs, r[1], r[2])[0] - ground(crs, r[1], r[0])[0]) % 180
    check(abs(turn - 90) < 0.05, f"{code}: rectangle corner {turn:.3f}")

    # circle of radius 25
    t = tool(lots, "circle")
    click(t, near)
    typed(t, Qt.Key.Key_L, "25")
    enter(t)
    g = made(lots)
    ring = QgsGeometry(g.constGet().segmentize()) if g.wkbType() != Qgis.WkbType.Polygon else g
    radii = [ground(crs, start, p)[1] for p in vertices(ring)]
    check(max(abs(x - 25) for x in radii) <= 25 * TOL, f"{code}: circle radius {min(radii):.3f}..{max(radii):.3f}")

    # arc of radius 25 to an end point 30 m away
    t = tool(roads, "polyline", segment="arc_radius")
    click(t, near)
    t.opt["segment"] = "line"
    typed(t, Qt.Key.Key_L, "30")
    enter(t)
    end = t.verts[1]
    t.reset()
    t.opt["segment"] = "arc_radius"
    click(t, near)
    typed(t, Qt.Key.Key_L, "25")
    enter(t)
    t.click(end)
    t.click(((start[0] + end[0]) / 2, start[1] + half / 5))
    key(t, Qt.Key.Key_F2)
    arc = made(roads)
    line = QgsGeometry(arc.constGet().segmentize())
    length = sum(ground(crs, a, b)[1] for a, b in zip(vertices(line), vertices(line)[1:]))
    want = 2 * 25 * math.asin(30 / 50)
    check(abs(length - want) <= want * 0.003, f"{code}: arc of radius 25 is {length:.3f} m long, want {want:.3f}")

    # points every 10 m along a typed line
    base = made(roads)
    pts = mem("Point")
    line_layer = mem("LineString")
    t = tool(line_layer, "polyline")
    click(t, near)
    typed(t, Qt.Key.Key_L, "30")
    enter(t)
    key(t, Qt.Key.Key_F2)
    canvas.setLayers([line_layer, pts])
    t = tool(pts, "points_along", spacing=10.0)
    click(t, ((start[0] + vertices(line_layer.getFeature(line_layer.allFeatureIds()[0]).geometry())[1][0]) / 2,
              start[1]))
    p = [vertices(f.geometry())[0] for f in pts.getFeatures()]
    p.sort()
    steps = [ground(crs, a, b)[1] for a, b in zip(p, p[1:])]
    check(len(p) == 4 and all(abs(s - 10) <= 10 * TOL for s in steps), f"{code}: points every 10 m: {steps}")
    del base

    # Modify: copy parallel 25 m, move 25 m east, buffer 25 m
    src = mem("LineString", f"LINESTRING({start[0]!r} {start[1]!r}, {end[0]!r} {end[1]!r})")
    src.startEditing()
    ctx = mt.Context(canvas, {src: src.allFeatureIds()})
    out = mt.run("copy_parallel", ctx, {"distance": 25.0, "side": "left"})
    mt.write(out, "parallel", ctx)
    copies = [vertices(f.geometry()) for f in src.getFeatures() if f.id() < 0]
    d = ground(crs, start, copies[0][0])[1]
    check(len(copies) == 1 and abs(d - 25) <= 25 * TOL, f"{code}: parallel line at {d:.3f} m")

    pt = mem("Point", f"POINT({start[0]!r} {start[1]!r})")
    pt.startEditing()
    ctx = mt.Context(canvas, {pt: pt.allFeatureIds()})
    mt.write(mt.run("transform", ctx, {"dx": 25.0}), "move", ctx)
    az, d = ground(crs, start, vertices(next(pt.getFeatures()).geometry())[0])
    check(abs(d - 25) <= 25 * TOL and abs(az - 90) <= 1.5, f"{code}: moved {d:.3f} m at bearing {az:.2f}")

    sq = [start, end, (end[0], end[1] + half / 3), (start[0], start[1] + half / 3), start]
    area = mem("Polygon", "POLYGON((" + ",".join(f"{x!r} {y!r}" for x, y in sq) + "))")
    area.startEditing()
    ctx = mt.Context(canvas, {area: area.allFeatureIds()})
    mt.write(mt.run("buffer_edit", ctx, {"distance": 25.0}), "buffer", ctx)
    west = min(vertices(next(area.getFeatures()).geometry()))
    d = ground(crs, west, (start[0], west[1]))[1]
    check(abs(d - 25) <= 25 * 0.02, f"{code}: buffer of 25 m reaches {d:.3f} m")

    # an edit that moves nothing else leaves the other vertices bit for bit
    two = mem("LineString", f"LINESTRING({start[0]!r} {start[1]!r}, {end[0]!r} {end[1]!r}, "
                            f"{end[0]!r} {end[1] + half / 3!r})")
    two.startEditing()
    before = vertices(next(two.getFeatures()).geometry())
    ctx = mt.Context(canvas, {two: two.allFeatureIds()})
    mt.write(mt.run("split_parts", ctx, {"parts": 2}), "split", ctx)
    after = [p for f in two.getFeatures() for p in vertices(f.geometry())]
    check(all(p in after for p in before), f"{code}: untouched vertices are identical after a split")
    canvas.unsetMapTool(canvas.mapTool())
    for lyr in project.mapLayers().values():
        if isinstance(lyr, QgsVectorLayer) and lyr.isEditable():
            lyr.rollBack()


for case in CASES:
    lengths_and_angles(*case)

print()
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
