r"""Every contour of a multi-contour Rosreestr plot stays its own polygon.

Run:  engine\bin\python-qgis.bat tests\test_cadastral_contours.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))

from osgeo import ogr  # noqa: E402

from biruni.formats import cadastral_xml  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def ring(x, y, side):
    pts = [(x, y), (x + side, y), (x + side, y + side), (x, y + side), (x, y)]
    return ("<spatial_element><ordinates>"
            + "".join(f"<ordinate><x>{north}</x><y>{east}</y></ordinate>" for east, north in pts)
            + "</ordinates></spatial_element>")


# 4 plots of 60 contours, each 10 x 10 m with a 2 x 2 m hole: every polygon is 96 m2
records = ""
for plot in range(4):
    contours = "".join(
        f"<contour><entity_spatial_x>{ring(1000 + i * 20, 5000 + plot * 20, 10)}"
        f"{ring(1004 + i * 20, 5004 + plot * 20, 2)}</entity_spatial_x></contour>" for i in range(60))
    records += (f"<land_record><object><common_data><cad_number>77:01:{plot}</cad_number></common_data></object>"
                f"<contours>{contours}</contours></land_record>")
path = os.path.join(tempfile.mkdtemp(), "extract.xml")
with open(path, "w", encoding="utf-8") as f:
    f.write(f"<extract_about_property_land>{records}</extract_about_property_land>")

for attempt in range(3):
    layer = cadastral_xml.read(path).layers[("parcels", "polygon")]
    wrong = []
    for row in layer.features:
        wkt = row[0]
        g = ogr.CreateGeometryFromWkt(wkt)
        if g.GetGeometryCount() != 60 or not g.IsValid() or round(g.GetArea()) != 60 * 96:
            wrong.append((g.GetGeometryCount(), g.IsValid(), round(g.GetArea())))
    check(len(layer.features) == 4 and not wrong, f"read {attempt + 1}: 4 plots of 60 valid contours of 96 m2 ({wrong[:2]})")
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
