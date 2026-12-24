"""The shapes a map service answers with become valid geometries: parts, holes and curves (review 12-24, L25-07).

Run:  engine\\bin\\python-qgis.bat tests\\test_esri_shapes.py
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
from biruni.arcgis_services import offline  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def ring(x, y, s, clockwise=True):
    r = [[x, y], [x, y + s], [x + s, y + s], [x + s, y], [x, y]]
    return r if clockwise else r[::-1]


g = offline.esri_to_qgs({"rings": [ring(0, 0, 10), ring(20, 0, 10), ring(2, 2, 2, False)]})
check(g.isGeosValid() and g.area() == 196 and len(g.asMultiPolygon()) == 2, f"two parts and a hole: area {g.area()}")
g = offline.esri_to_qgs({"rings": [ring(0, 0, 10)]})
check(g.isGeosValid() and not g.isMultipart() and g.area() == 100, "one ring stays one polygon")
# a square whose top side is a half circle of radius 5: 100 + pi * 25 / 2 (hand calculation)
g = offline.esri_to_qgs({"curveRings": [[[0, 0], [0, 10], {"c": [[10, 10], [5, 15]]}, [10, 0], [0, 0]]]})
want = 100 + math.pi * 25 / 2
check(g.isGeosValid() and abs(g.area() - want) < 0.05, f"a true curve: area {g.area():.2f} of {want:.2f}")
g = offline.esri_to_qgs({"paths": [[[0, 0], [1, 0]], [[2, 0], [3, 0]]]})
check(g.isMultipart() and g.length() == 2, "two paths")
g = offline.esri_to_qgs({"x": 1.5, "y": 2.5, "z": 7})
check(g.asPoint().x() == 1.5 and not g.constGet().is3D(), "a point")
check(offline.esri_to_qgs(None).isNull() and offline.esri_to_qgs({"rings": []}).isNull(), "nothing is nothing")
try:
    offline.esri_to_qgs({"curveRings": [[[0, 0], {"a": [[1, 1], [0, 0], 0, 1]}, [0, 0]]]})
    check(False, "a curve that cannot be read is not dropped in silence")
except ValueError as ex:
    check(bool(str(ex)), "a curve that cannot be read is said: " + str(ex))
# 20,000 vertices in one answer
many = [ring(i * 3, 0, 2) for i in range(4000)]
check(offline.esri_to_qgs({"rings": many}).area() == 16000, "4,000 parts")

try:    # the cadastre lookup that answers with these shapes (regions/custom_cadastre.py)
    from biruni.regions.custom_cadastre import parse_arcgis_response

    (g, _a), = parse_arcgis_response({"features": [{"attributes": {}, "geometry": {"rings": [ring(0, 0, 10),
                                                                                             ring(20, 0, 10)]}}]})
    check(g.isGeosValid() and g.area() == 200, f"a signed-in service's multipart parcel is valid: area {g.area()}")
except Exception as ex:  # noqa: BLE001
    check(False, f"cadastre lookup: {ex!r}")

print()
print("FAILED: %d" % len(failures) if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
