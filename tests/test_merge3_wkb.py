r"""merge3/wkb.py against OGR's ISO WKB and QgsGeometry.asWkb(), byte for byte (plan R4, proof 2).

Run:  engine\bin\python-qgis.bat tests\test_merge3_wkb.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from osgeo import gdal, ogr  # noqa: E402
from qgis.core import QgsGeometry  # noqa: E402

from biruni.merge3 import wkb  # noqa: E402

gdal.UseExceptions()
failures = []
count = 0


def check(cond, msg):
    global count
    count += 1
    if not cond:
        print("FAIL " + msg)
        failures.append(msg)


def vertex(i, dims):
    return " ".join(str(v) for v in [31.5 + i * 0.125, 30.25 + (i * i) * 0.0625, 7.5 + i, 100.1 + i][:2]
                    + ([7.5 + i] if "Z" in dims else []) + ([100.1 + i] if "M" in dims else []))


def wkts(dims):
    d = dims and " " + dims
    p = lambda *i: "(" + ", ".join(vertex(k, dims) for k in i) + ")"
    ring, hole = p(0, 1, 2, 3, 0), p(4, 5, 6, 4)
    arc = f"CIRCULARSTRING{d} {p(0, 1, 2)}"
    compound = f"COMPOUNDCURVE{d} (CIRCULARSTRING{d} {p(0, 1, 2)}, {p(2, 3)})"
    return [f"POINT{d} {p(1)}", f"LINESTRING{d} {p(0, 1, 2)}", f"POLYGON{d} ({ring}, {hole})",
            f"MULTIPOINT{d} ({p(1)}, {p(2)})", f"MULTILINESTRING{d} ({p(0, 1)}, {p(2, 3, 4)})",
            f"MULTIPOLYGON{d} (({ring}), ({hole}, {ring}))",
            f"GEOMETRYCOLLECTION{d} (POINT{d} {p(1)}, LINESTRING{d} {p(0, 1)})", arc, compound,
            f"CURVEPOLYGON{d} (COMPOUNDCURVE{d} (CIRCULARSTRING{d} {p(0, 1, 2)}, {p(2, 0)}), {hole})",
            f"CURVEPOLYGON{d} (CIRCULARSTRING{d} {p(0, 1, 2, 3, 0)})",
            f"MULTICURVE{d} ({p(0, 1)}, {arc}, {compound})",
            f"MULTISURFACE{d} (({ring}), CURVEPOLYGON{d} (CIRCULARSTRING{d} {p(0, 1, 2, 3, 0)}))"]


def both_ways(data, what):
    try:
        back = wkb.write(wkb.read(data))
    except ValueError as e:
        check(False, f"{what}: {e}")
        return
    check(back == data, f"{what}: {data.hex()[:60]} -> {back.hex()[:60]}")


empties = ["POINT", "LINESTRING", "POLYGON", "MULTIPOINT", "MULTILINESTRING", "MULTIPOLYGON",
           "GEOMETRYCOLLECTION", "CIRCULARSTRING", "COMPOUNDCURVE", "CURVEPOLYGON", "MULTICURVE", "MULTISURFACE"]
for dims in ("", "Z", "M", "ZM"):
    for text in wkts(dims) + [f"{n}{dims and ' ' + dims} EMPTY" for n in empties]:
        what = text[:40]
        o = ogr.CreateGeometryFromWkt(text)
        iso = bytes(o.ExportToIsoWkb(ogr.wkbNDR))
        both_ways(iso, "ogr " + what)
        big = bytes(o.ExportToIsoWkb(ogr.wkbXDR))
        check(wkb.write(wkb.read(big)) == iso, "big-endian " + what)
        q = QgsGeometry.fromWkt(text)
        if not q.isNull():
            both_ways(bytes(q.asWkb()), "qgis " + what)
        if dims == "Z" and "CURVE" not in text and "CIRC" not in text and "SURFACE" not in text \
                and text != "POINT Z EMPTY":   # OGR's old code writes that one as the point 0 0 0
            old = bytes(o.ExportToWkb(ogr.wkbNDR))          # the old 2.5D codes
            g = wkb.read(old)
            check(wkb.write(g) == iso, "2.5D to ISO " + what)
            check(wkb.write(g, legacy=True) == old, "2.5D kept " + what)

for bad in (b"", b"\x01", b"\x01\x01\x00\x00\x00", b"\x01\x63\x00\x00\x00", b"\x01\x02\x00\x00\x00\xff\xff\xff\xff",
            b"\x01\x04\x00\x00\x00\xff\xff\xff\x0f", bytes(ogr.CreateGeometryFromWkt("POINT (1 2)").ExportToIsoWkb()) + b"x",
            b"\x07" * 40, b"\x01\x07\x00\x00\x00\x01\x00\x00\x00" * 50):
    try:
        wkb.read(bad)
        check(False, "accepted " + bad.hex()[:40])
    except ValueError:
        check(True, "")

print(f"{count} checks, {len(failures)} failures")
print("FAILED" if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
