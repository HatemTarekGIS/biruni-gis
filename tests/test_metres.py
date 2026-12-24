r"""metres.py: is this system true metres, and building geometry when it is not (review 12-24, C5).

The reference for every ground length and area is geographiclib/pyproj (Geod on the WGS 84 ellipsoid), not the
engine's own measuring.

Run:  engine\bin\python-qgis.bat tests\test_metres.py
"""
import math
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-metres-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem as CRS, QgsCoordinateTransform,  # noqa: E402
                       QgsGeometry, QgsPointXY, QgsProcessingContext, QgsProject, QgsRectangle)

app = QgsApplication([], True)
app.initQgis()

from pyproj import Geod, Transformer  # noqa: E402

from biruni import metres as m  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


geod = Geod(ellps="WGS84")
context = QgsProcessingContext()
context.setProject(QgsProject.instance())
FOOT_US = 1200 / 3937                                                   # the US survey foot
FEET_TM = CRS.fromProj("+proj=tmerc +lat_0=0 +lon_0=45 +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=us-ft +no_defs")
RIYADH, CAIRO = (46.6753, 24.7136), (31.2357, 30.0444)


def at(crs, lonlat):
    p = QgsCoordinateTransform(CRS("EPSG:4326"), crs, QgsProject.instance()).transform(QgsPointXY(*lonlat))
    return QgsRectangle(p.x(), p.y(), p.x(), p.y())


# which systems are true metres
for name, crs, place, want in (
        ("UTM 38N, Riyadh", CRS("EPSG:32638"), RIYADH, True),
        ("UTM 37N, Jeddah", CRS("EPSG:32637"), (39.19, 21.49), True),
        ("UTM 36N, Cairo", CRS("EPSG:32636"), CAIRO, True),
        ("Egypt Red Belt, Cairo", CRS("EPSG:22992"), CAIRO, True),
        ("Egypt Red Belt, 6 degrees west of its meridian", CRS("EPSG:22992"), (25.0, 30.0), False),
        ("UTM 36N used for Riyadh", CRS("EPSG:32636"), RIYADH, False),
        ("Web Mercator, Riyadh", CRS("EPSG:3857"), RIYADH, False),
        ("Web Mercator, Cairo", CRS("EPSG:3857"), CAIRO, False),
        ("Web Mercator, equator (north-south 0.7% off)", CRS("EPSG:3857"), (45.0, 0.1), False),
        ("degrees", CRS("EPSG:4326"), RIYADH, False),
        ("US feet", FEET_TM, RIYADH, False)):
    check(m.is_true_metre(crs, at(crs, place)) is want, f"is_true_metre {name} = {want}")
check(not m.is_true_metre(CRS(), QgsRectangle(0, 0, 1, 1)) and not m.is_true_metre(None), "no coordinate system")
check(m.is_true_metre(CRS("EPSG:32638"), QgsRectangle()) and m.is_true_metre(CRS("EPSG:32638"), None),
      "empty extent: the area of use decides")
check(not m.is_true_metre(CRS("EPSG:3857"), QgsPointXY(5200000, 2840000)), "a point stands for the mouse")

# the scale against pyproj: a 100 m step of the grid, measured on the ellipsoid
to_ll = Transformer.from_crs(3857, 4326, always_xy=True)
x, y = at(CRS("EPSG:3857"), RIYADH).xMinimum(), at(CRS("EPSG:3857"), RIYADH).yMinimum()
ref = sum(100 / geod.inv(*to_ll.transform(x, y), *to_ll.transform(x + dx, y + dy))[2]
          for dx, dy in ((100, 0), (0, 100))) / 2
got = m.point_scale(CRS("EPSG:3857"), QgsPointXY(x, y))
check(abs(got - ref) < 3e-4, f"point scale of Web Mercator at Riyadh {got:.5f}, pyproj {ref:.5f}")

check(m.unit_metres(CRS("EPSG:32638")) == 1.0 and abs(m.unit_metres(FEET_TM) - FOOT_US) < 1e-9
      and m.unit_metres(CRS("EPSG:4326")) is None and m.unit_metres(CRS()) is None, "one map unit in metres")
check([m.decimals_for(CRS(c)) for c in ("EPSG:4326", "EPSG:3857", "EPSG:32638")] == [8, 3, 3]
      and m.decimals_for(FEET_TM) == 3, "decimals")

# the work system
r = at(CRS("EPSG:3857"), RIYADH)
check(m.work_crs(CRS("EPSG:32638"), at(CRS("EPSG:32638"), RIYADH)) == CRS("EPSG:32638"), "true metres: itself")
check(m.work_crs(CRS("EPSG:3857"), r).authid() == "EPSG:32638", "Web Mercator -> UTM 38N")
check(m.work_crs(CRS("EPSG:4326"), at(CRS("EPSG:4326"), CAIRO)).authid() == "EPSG:32636", "degrees -> UTM 36N")
check("+proj=laea" in m.work_crs(CRS("EPSG:4326"), at(CRS("EPSG:4326"), CAIRO), "area").toProj(), "area: equal area")
check(m.work_crs(CRS("EPSG:4326"), QgsRectangle(10, -33, 11, -32)).authid() == "EPSG:32732", "southern zone")
check(m.work_crs(CRS("EPSG:4326"), QgsRectangle(-179.5, 10, 179.5, 11)).authid() in ("EPSG:32601", "EPSG:32660"),
      "antimeridian: not zone 31")
polar = m.work_crs(CRS("EPSG:4326"), QgsRectangle(20, 86, 21, 87))
check("+proj=tmerc" in polar.toProj() and polar.isValid(), "polar: a local system")
check(m.work_crs(CRS("EPSG:4326"), QgsRectangle()).isValid(), "empty extent still gives a system")
check(not m.work_crs(CRS(), r).isValid(), "no coordinate system stays none")


def ground(geom_ll):
    """(perimeter, area) of a lon/lat ring by geographiclib."""
    pts = geom_ll
    a, p = geod.polygon_area_perimeter([q[0] for q in pts], [q[1] for q in pts])
    return p, abs(a)


def square(lon, lat, side):
    """A square of `side` metres on the ground, corners by geographiclib."""
    e = geod.fwd(lon, lat, 90, side)[:2]
    n = geod.fwd(lon, lat, 0, side)[:2]
    ne = geod.fwd(e[0], e[1], 0, side)[:2]
    return [(lon, lat), tuple(e), tuple(ne), tuple(n)]


def poly(crs, ring):
    xf = QgsCoordinateTransform(CRS("EPSG:4326"), crs, QgsProject.instance())
    pts = [xf.transform(QgsPointXY(*q)) for q in ring]
    return QgsGeometry.fromPolygonXY([pts + pts[:1]])


# one parcel of known ground size in four systems
for place, utm in ((RIYADH, "EPSG:32638"), (CAIRO, "EPSG:32636")):
    ring = square(*place, 100.0)
    p_ref, a_ref = ground(ring)
    for name, crs in (("3857", CRS("EPSG:3857")), ("4326", CRS("EPSG:4326")), ("UTM", CRS(utm)), ("feet", FEET_TM)):
        if name == "feet" and place == CAIRO:
            continue
        g = poly(crs, ring)
        a, p = m.area_m2(g, crs, context), m.length_m(g, crs, context)
        check(abs(a - a_ref) < a_ref * 2e-4 and abs(p - p_ref) < p_ref * 1e-4,
              f"{name} {place}: area {a:.1f} of {a_ref:.1f}, perimeter {p:.2f} of {p_ref:.2f}")
        check(abs(m.area_m2(g, crs) - a) < 1e-6, f"{name}: the same without a context")
        # typed length: 100 m east of a corner, built in the work system
        frame = m.WorkFrame(crs, g.boundingBox(), context)
        start = QgsPointXY(g.vertexAt(0))
        w = frame.point_to_work(start)
        end = frame.point_back(QgsPointXY(w.x() + 100, w.y()))
        back = QgsCoordinateTransform(crs, CRS("EPSG:4326"), QgsProject.instance())
        a0, a1 = back.transform(start), back.transform(end)
        d = geod.inv(a0.x(), a0.y(), a1.x(), a1.y())[2]
        check(abs(d - 100) < 0.12, f"{name}: a typed 100 m is {d:.3f} m on the ground")

# shared vertices stay exactly as they were
for crs in (CRS("EPSG:3857"), CRS("EPSG:4326"), FEET_TM):
    g = poly(crs, square(*RIYADH, 100.0))
    g2 = poly(crs, square(*RIYADH, 50.0))
    frame = m.WorkFrame(crs, g.boundingBox(), context)
    w, w2 = frame.to_work(g), frame.to_work(g2)
    check(frame.back(w).asWkt(15) == g.asWkt(15) and frame.back(w2).asWkt(15) == g2.asWkt(15),
          f"{crs.authid() or 'feet'}: there and back unchanged, to the last digit")
    moved = QgsGeometry(w)
    q = moved.vertexAt(2)
    moved.moveVertex(q.x() + 5, q.y(), 2)
    got = frame.back(moved)
    check(all(got.vertexAt(i).x() == g.vertexAt(i).x() and got.vertexAt(i).y() == g.vertexAt(i).y()
              for i in (0, 1, 3, 4)) and got.vertexAt(2).x() != g.vertexAt(2).x(), "only the moved vertex changes")
    # a cut: the new vertex on the shared edge comes out the same from both pieces
    box = w.boundingBox()
    half = QgsGeometry.fromRect(QgsRectangle(box.xMinimum() - 1, box.yMinimum() - 1, box.center().x(),
                                             box.yMaximum() + 1))
    one, two = frame.back(w.intersection(half)), frame.back(w.difference(half))
    a = {(v.x(), v.y()) for v in one.vertices()}
    b = {(v.x(), v.y()) for v in two.vertices()}
    check(len(a & b) == 2, "the two pieces share their cut vertices exactly")

curve = QgsGeometry.fromWkt("CircularString Z (5196000 2840000 7, 5196100 2840100 8, 5196200 2840000 9)")
frame = m.WorkFrame(CRS("EPSG:3857"), curve.boundingBox(), context)
got = frame.back(frame.to_work(curve))
check(got.asWkt(6) == curve.asWkt(6), "curves and Z are kept")
same = m.WorkFrame(CRS("EPSG:32638"), None, context)
check(not same.changed and same.to_work(curve).asWkt() == curve.asWkt(), "true metres: nothing converted")
none = m.WorkFrame(CRS(), QgsRectangle(0, 0, 1, 1), context)
sq = QgsGeometry.fromWkt("Polygon ((0 0, 100 0, 100 100, 0 100, 0 0))")
check(none.assumed_metres and not none.changed and m.area_m2(sq, CRS(), context) == 10000
      and m.length_m(sq, CRS(), context) == 400, "no system: metres, and said so")

# a drawing typed in its own metres while the project names a zone (12-24): 100 is 100, not 100.27
for crs, name in (("EPSG:32638", "UTM 38"), ("EPSG:32736", "UTM 36 south"), ("EPSG:22992", "Egypt Red Belt")):
    for x, y in ((0, 0), (1000, 1000), (50000, 20000)):
        c, at = CRS(crs), QgsPointXY(x, y)
        g = QgsGeometry.fromWkt(f"Polygon (({x} {y}, {x + 100} {y}, {x + 100} {y + 100}, {x} {y + 100}, {x} {y}))")
        check(m.is_true_metre(c, at) and not m.WorkFrame(c, g.boundingBox()).changed and m.area_m2(g, c) == 10000
              and m.length_m(g, c) == 400, f"{name}: local numbers from {x},{y} are metres as typed")
check(not m.is_local(CRS("EPSG:32636"), QgsPointXY(20000, 2900000)),
      "the Egyptian western desert in zone 36 (easting 20 km) is a place, not local numbers")
check(not m.is_local(CRS("EPSG:3857"), QgsPointXY(0, 0)) and not m.is_local(CRS("EPSG:4326"), QgsPointXY(0, 0)),
      "zero of Web Mercator and of degrees is a place")

start = time.perf_counter()
for i in range(20000):
    m.is_true_metre(CRS("EPSG:32638"), QgsPointXY(668000 + i % 500, 2734000 + i % 300))
each = (time.perf_counter() - start) / 20000
check(each < 2e-4, f"cheap on every mouse move: {each * 1e6:.1f} us")

print(f"{len(failures)} failures")
app.exitQgis()
sys.exit(1 if failures else 0)
