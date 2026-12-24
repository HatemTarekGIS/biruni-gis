r"""A strip map book covers every part of the route, and says how many parts and metres.

Run:  engine\bin\python-qgis.bat tests\test_strip_parts.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer)  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni.mapbook import book as B  # noqa: E402
from biruni.mapbook import pages as P  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def line(a, b):
    return QgsGeometry.fromWkt(f"LineString({a[0]} {a[1]}, {b[0]} {b[1]})")


def make(wkts):
    lyr = QgsVectorLayer("LineString?crs=EPSG:32638", "road", "memory")
    feats = []
    for g in wkts:
        f = QgsFeature()
        f.setGeometry(g)
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(lyr)
    bk = B.new_book(name="s", title="s", source="strips", paper="A4", scale=2000, lang="en_US")
    bk["_objects"] = {"layer": lyr}
    pages = B.build(bk, QgsProject.instance())
    QgsProject.instance().removeMapLayer(lyr.id())
    return bk, pages


def covered(pages, x, y):
    pt = QgsGeometry.fromWkt(f"Point({x} {y})")
    return any(p.polygon().intersects(pt) for p in pages)


X, Y = 500000, 2700000
road = line((X, Y), (X + 3000, Y))
sides = [line((X + 1000, Y - 200), (X + 1000, Y + 200)), line((X + 2000, Y - 200), (X + 2000, Y + 200))]
bk, pages = make([road] + sides)
check(all(covered(pages, X + d, Y) for d in range(0, 3001, 50)), "crossed road: the whole 3000 m is on the pages")
check(all(covered(pages, X + d, Y + 190) for d in (1000, 2000)), "crossed road: the side streets have pages too")
check(bk.get("route", {}).get("parts") == 3 and round(bk["route"]["length"]) == 3800,
      f"the book knows its parts and metres ({bk.get('route')})")

bk, pages = make([line((X, Y), (X + 1000, Y)), line((X + 1500, Y), (X + 3000, Y))])
check(all(covered(pages, X + d, Y) for d in list(range(0, 1001, 50)) + list(range(1500, 3001, 50))),
      "a road with a gap: both parts have pages")
check(len({p.key for p in pages}) == len(pages), "page keys stay unique across parts")
check([p.chain[0] for p in pages] == sorted(p.chain[0] for p in pages) and pages[0].cx < pages[-1].cx,
      "pages run part after part, chainage rising")

# end-to-end pieces in any order make one route
bk, pages = make([line((X + 2000, Y), (X + 3000, Y)), line((X, Y), (X + 1000, Y)),
                  line((X + 1000, Y), (X + 2000, Y))])
check(bk.get("route", {}).get("parts") == 1 and covered(pages, X + 10, Y) and covered(pages, X + 2990, Y),
      f"joined pieces are one route ({bk.get('route')})")

# the same line twice is one route, not two sets of pages
bk, pages2 = make([road, road])
check(bk.get("route", {}).get("parts") == 1, f"a repeated line counts once ({bk.get('route')})")

# many separate short pieces: refused with words, not a hang
try:
    make([line((X + 20 * i, Y), (X + 20 * i + 5, Y + 3 * (i % 7))) for i in range(2000)])
    check(False, "2,000 separate pieces are refused")
except ValueError as e:
    check(str(e) == "too many pieces", f"2,000 separate pieces are refused ({e})")

direct = P.strip_pages(QgsGeometry.fromWkt(f"MultiLineString(({X} {Y}, {X + 500} {Y}), ({X + 900} {Y}, {X + 1500} {Y}))"),
                       "A4", True, 2000)
check(covered(direct, X + 100, Y) and covered(direct, X + 1400, Y), "strip_pages takes every part of a multi line")
app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
