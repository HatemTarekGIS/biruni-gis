r"""fleet/places.py, places_dialog.py and the place rules of alerts.py / rules_dialog.py: the places file (hostile content,
caps, atomic write), the lookup, import from polygon and point layers, arrival and departure with dwell and accuracy
hysteresis, drive-through, two places, cool-down per place, the sub-cap, the model hook, the dialogs in Arabic RTL, light
and dark.

Run:  engine\bin\python-qgis.bat tests\test_fleet_places.py [folder for pictures]
"""
import json
import math
import os
import shutil
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(1, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPointXY, QgsProject, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni import i18n  # noqa: E402

i18n.init("ar")
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
STRINGS = r"D:\Claude Code - Online\biruni\_scratch\fleet2\strings_B.json"
if os.path.exists(STRINGS):
    with open(STRINGS, encoding="utf-8") as f:
        for k, v in json.load(f)["ar"].items():
            i18n._strings.setdefault(k, v)

from biruni.fleet import alerts as A  # noqa: E402
from biruni.fleet import dock as D  # noqa: E402
from biruni.fleet import model as M  # noqa: E402
from biruni.fleet import places as P  # noqa: E402
from biruni.fleet import report as R  # noqa: E402
from biruni.theme import ThemeManager  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def settle(s=0.3):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


print("plugin from", P.__file__)
DEV = "dev-aaaa-1111"
T0 = 1_800_000_000_000
MIN = 60_000
LAT0, LON0 = 30.0, 31.0
K = A.M_DEG * math.cos(math.radians(LAT0))


def at_m(east=0.0, north=0.0, lon0=LON0):
    return lon0 + east / K, LAT0 + north / A.M_DEG


def fix(t, east=0.0, north=0.0, st="m", acc=5.0, dev=DEV, lon0=LON0, **kw):
    lon, lat = at_m(east, north, lon0)
    d = {"id": dev, "name": "Truck 4", "lat": lat, "lon": lon, "t": t, "st": st, "acc": acc, "speed": 10.0 if st == "m" else 0.0,
         "sh": "Shift123"}
    d.update(kw)
    return d


def rules(**kw):
    r = A.sanitize_rules(None)
    for k, v in kw.items():
        r[k].update(v)
    return r


def kinds(out):
    return [a["kind"] for a in out]


def yard(pid, name, east=0.0, r=100.0, north=0.0):
    lon, lat = at_m(east, north)
    return {"id": pid, "name": name, "r": int(r), "wkt": P.circle_wkt(lon, lat, r)}


def square_wkt(x0, y0, x1, y1):
    return f"POLYGON(({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0}))"


def many_vertices(n, cx=10.0, cy=10.0, r=0.01):
    pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    pts.append(pts[0])
    return "POLYGON((" + ", ".join(f"{x:.7f} {y:.7f}" for x, y in pts) + "))"


work = tempfile.mkdtemp(prefix="biruni_places_")
try:
    # ---- circles
    cw = P.circle_wkt(31.0, 30.0, 250)
    ca = A.Area.from_wkt(cw)
    check(ca is not None and ca.inside(31.0, 30.0) and abs(ca.edge_m(31.0, 30.0) - 250 * math.cos(math.pi / P.CIRCLE_N)) < 3,
          f"a circle of 250 m is a polygon whose edge is 249 m from the centre ({ca.edge_m(31.0, 30.0):.1f})")
    check(not ca.inside(*at_m(300)) and ca.inside(*at_m(200)), "...and 300 m away is outside, 200 m inside")
    check(A.parse_wkt(P.circle_wkt(179.9999, 89.99999, 5000)) is not None, "a circle at the edge of the world still parses (clamped)")

    # ---- the places file
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    check(P.load_places(folder) == [], "no file: no places")
    good = [yard("p1", "Main yard"), yard("p2", "Site B", 1000, 300)]
    saved = P.save_places(folder, good)
    check(P.load_places(folder) == saved and [p["name"] for p in saved] == ["Main yard", "Site B"] and saved[1]["r"] == 300, "saved and read back")
    check(not any(n.endswith(".tmp") for n in os.listdir(os.path.join(folder, "fleet"))), "no temporary file is left behind")
    pp = P.places_path(folder)

    def hostile_file(raw):
        with open(pp, "wb") as f:
            f.write(raw)
        return P.load_places(folder)

    for raw in (b"\xff\xfe\x00junk", b"[1,2,3]", b'{"places": "all"}', b'{"places": [1, null, "x", [], {}]}', b"{" * 5000, b"", b'"x"',
                json.dumps({"places": [{"name": "x", "wkt": "x" * 3_000_000}]}).encode()):
        check(hostile_file(raw) == [], f"hostile places file {raw[:24]!r} -> no places")
    got = hostile_file(json.dumps({"places": [
        {"id": "../../x", "name": "A\u202eB\n" + "n" * 200, "r": "wide", "wkt": square_wkt(0, 0, 1, 1)},
        {"id": "p1", "name": "", "wkt": square_wkt(2, 2, 3, 3)},
        {"id": "p1", "name": "dup id", "wkt": square_wkt(4, 4, 5, 5)},
        {"id": "p9", "name": "point", "wkt": "POINT(1 1)"},
        {"id": "p8", "name": "formula", "wkt": "=cmd|' /C calc'!A0"},
        {"id": "p7", "name": "far", "wkt": square_wkt(500, 0, 501, 1)},
        {"id": "p6", "name": "<script>alert(1)</script>", "r": 1e9, "wkt": square_wkt(6, 6, 7, 7)}]}).encode())
    check(len(got) == 4 and len({p["id"] for p in got}) == 4 and all(P.KEY_RE.match(p["id"]) for p in got), f"bad shapes are dropped, ids made safe and unique ({[p['id'] for p in got]})")
    check(all(len(p["name"]) <= 60 and "\u202e" not in p["name"] and "\n" not in p["name"] for p in got) and got[1]["name"] == got[1]["id"] and got[0]["r"] == 0,
          "names are plain and short, an empty name becomes the id, a bad radius becomes 0")
    check(got[3]["r"] == 0, "a radius outside 10..5000 is dropped")
    got = hostile_file(json.dumps({"places": [yard(f"p{i}", f"P{i}", i * 300) for i in range(700)]}).encode())
    check(len(got) == P.PLACES_MAX, f"at most {P.PLACES_MAX} places are read ({len(got)})")
    got = hostile_file(json.dumps({"places": [{"id": "big", "name": "x", "wkt": many_vertices(P.PLACE_VERTS_MAX + 50)},
                                              {"id": "ok", "name": "ok", "wkt": many_vertices(P.PLACE_VERTS_MAX - 50)}]}).encode())
    check([p["id"] for p in got] == ["ok"], "a place with too many corners is left out")
    got = hostile_file(json.dumps({"places": [{"id": f"v{i}", "name": f"v{i}", "wkt": many_vertices(2900, 10 + i * 0.1)} for i in range(45)]}).encode())
    check(0 < len(got) <= A.VERTS_MAX // 2900, f"the corners of all places together stay within {A.VERTS_MAX} ({len(got)} places)")
    with open(pp, "wb") as f:
        f.write(b" " * (P.PLACES_MAX_BYTES + 10))
    check(P.load_places(folder) == [], "a places file past 4 MB is not read")
    check(P.save_places(folder, [{"id": "x", "name": "n", "wkt": "DROP TABLE"}, "junk", None]) == [] and P.load_places(folder) == [], "saving junk saves nothing")
    check(P.sanitize_places(None) == [] and P.sanitize_places({"places": None}) == [], "no list: no places")

    # ---- merge
    base = [yard("p1", "Main yard"), yard("p2", "Site B", 1000)]
    new = [{"name": "Main yard", "r": 100, "wkt": base[0]["wkt"]}, {"name": "Depot", "r": 0, "wkt": square_wkt(5, 5, 6, 6)},
           {"name": "bad", "wkt": "POINT(1 1)"}, "junk", {"name": "Huge", "wkt": many_vertices(P.PLACE_VERTS_MAX + 10)}]
    merged, added, left = P.merge_places(base, new)
    check(added == 1 and left == 3 and [p["name"] for p in merged] == ["Main yard", "Site B", "Depot"], f"merge: a copy is not added twice, bad ones are counted ({added}, {left})")
    check(merged[2]["id"] not in ("p1", "p2") and len({p["id"] for p in merged}) == 3, "a new place gets a fresh id")
    full = [yard(f"p{i}", f"P{i}", i * 300) for i in range(P.PLACES_MAX)]
    merged, added, left = P.merge_places(full, [{"name": "one more", "wkt": square_wkt(5, 5, 6, 6)}])
    check(len(merged) == P.PLACES_MAX and added == 0 and left == 1, "the list is full: nothing more is added")

    # ---- the index
    idx = P.PlaceIndex([yard("p1", "Main yard", 0, 100), yard("p2", "Site B", 1000, 300),
                        {"id": "p3", "name": "District", "wkt": square_wkt(30.9, 29.9, 31.1, 30.1), "r": 0}])
    check(len(idx) == 3 and idx.get("p2").name == "Site B" and idx.get("zz") is None and bool(idx), "the index holds the places")
    check(idx.inside(*at_m(0)) == "Main yard", "inside(): a point in the yard, which lies within the bigger district, gives the yard (the smaller one)")
    check(idx.inside(*at_m(500)) == "District" and idx.inside(*at_m(1100)) == "Site B", "...the district alone, and the other site")
    check(idx.inside(32.0, 30.0) == "" and idx.inside(31.0, 31.0) == "", "...and outside everything it is empty")
    names0 = {p.name for p in idx.near(*at_m(100 + 30), 0)}
    names50 = {p.name for p in idx.near(*at_m(100 + 30), 50)}
    check("Main yard" not in names0 and "Main yard" in names50, "near(): a place whose box is 30 m away shows up only with a margin of 50 m")
    check(len(P.PlaceIndex()) == 0 and P.PlaceIndex().inside(1, 1) == "" and P.PlaceIndex().near(1, 1, 5) == [] and not P.PlaceIndex(), "an empty index answers nothing")
    check(len(P.PlaceIndex([None, 5, "x", {"wkt": 5}, {"wkt": "POINT(1 1)"}])) == 0, "an index built from junk is empty")
    huge = P.PlaceIndex([{"id": "w", "name": "World", "wkt": square_wkt(-170, -80, 170, 80)}])
    check(huge.inside(30, 30) == "World" and huge.inside(-175, 0) == "" and len(huge._big) == 1, "a place larger than the grid is found too")
    recs = idx.records()
    check([r["id"] for r in recs] == ["p1", "p2", "p3"] and P.PlaceIndex(recs).inside(*at_m(0)) == "Main yard", "records() give the list back")
    rnd = P.PlaceIndex([yard(f"p{i}", f"P{i}", (i % 25) * 400, 120, (i // 25) * 400) for i in range(500)])
    t = time.time()
    hits = 0
    for i in range(20_000):
        hits += bool(rnd.inside(*at_m((i * 37) % 10_000, (i * 53) % 8_000)))
    dt_ = time.time() - t
    check(len(rnd) == 500 and hits > 0 and dt_ < 2.5, f"20,000 lookups among 500 places in {dt_:.2f} s ({hits} hits)")

    # ---- from layers
    wgs, utm = QgsCoordinateReferenceSystem("EPSG:4326"), QgsCoordinateReferenceSystem("EPSG:32636")
    to_utm = QgsCoordinateTransform(wgs, utm, QgsProject.instance().transformContext())
    cx, cy = to_utm.transform(QgsPointXY(31.2, 30.04))

    def square_geom(x, y, half):
        return QgsGeometry.fromWkt(f"POLYGON(({x - half} {y - half}, {x + half} {y - half}, {x + half} {y + half}, {x - half} {y + half}, {x - half} {y - half}))")

    poly = QgsVectorLayer("Polygon?crs=EPSG:32636&field=name:string&field=code:string", "Depots", "memory")
    for i, nm in enumerate(("Depot A", None, "B\u202e\n" + "x" * 90)):
        f = QgsFeature(poly.fields())
        f.setAttributes([nm, f"c{i}"])
        f.setGeometry(square_geom(cx + i * 1000, cy, 100))
        poly.dataProvider().addFeature(f)
    f = QgsFeature(poly.fields())
    poly.dataProvider().addFeature(f)                 # a feature without a shape
    QgsProject.instance().addMapLayer(poly)
    got = P.import_layer(poly, "name", None, "Place {n}")
    check(got is not None and len(got[0]) == 3 and got[1] == 1, f"a polygon layer: three places, the one without a shape counted as left out ({got and (len(got[0]), got[1])})")
    names = [p["name"] for p in got[0]]
    check(names[0] == "Depot A" and names[1] == "Place 2" and len(names[2]) <= 60 and "\u202e" not in names[2] and "\n" not in names[2],
          f"names come from the field, an empty one is numbered, a hostile one is plain ({names})")
    pi = P.PlaceIndex(P.merge_places([], got[0])[0])
    check(pi.inside(31.2, 30.04) == "Depot A" and pi.inside(31.2 + 0.0005, 30.04) == "Depot A" and pi.inside(31.2 + 0.002, 30.04) == "",
          "the places are in degrees: a 200 m square around 31.2, 30.04 holds that point and not one 190 m beyond its edge")
    check(all(p["r"] == 0 for p in got[0]), "polygon places have no radius")
    got2 = P.import_layer(poly, "", None, "Place {n}")
    check([p["name"] for p in got2[0]] == ["Place 1", "Place 2", "Place 3"], "no name field: numbered")
    check(P.import_layer(poly, "nope", None, "Place {n}")[0][0]["name"] == "Place 1", "a name field the layer does not have: numbered")
    poly.selectByIds([next(poly.getFeatures()).id()])
    got3 = P.import_layer(poly, "name", None)
    check(len(got3[0]) == 1 and got3[0][0]["name"] == "Depot A", "what is selected is what is taken")
    poly.removeSelection()
    big = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string", "Round", "memory")
    f = QgsFeature(big.fields())
    f.setAttributes(["Round"])
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.0, 30.0)).buffer(0.01, 1500))
    big.dataProvider().addFeature(f)
    gotb = P.import_layer(big, "name")
    nv = P._verts(A.parse_wkt(gotb[0][0]["wkt"])) if gotb[0] else 0
    check(len(gotb[0]) == 1 and 0 < nv <= P.PLACE_VERTS_MAX, f"a polygon of 6,000 corners is simplified within {P.PLACE_VERTS_MAX} ({nv})")
    pts = QgsVectorLayer("Point?crs=EPSG:32636&field=title:string", "Sites", "memory")
    for i in range(3):
        f = QgsFeature(pts.fields())
        f.setAttributes([f"Site {i}"])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(cx + i * 2000, cy)))
        pts.dataProvider().addFeature(f)
    QgsProject.instance().addMapLayer(pts)
    QgsProject.instance().addMapLayer(big)
    gotp = P.import_layer(pts, "title", 250)
    check(gotp is not None and len(gotp[0]) == 3 and all(p["r"] == 250 for p in gotp[0]), "a point layer with a radius: a round place per point")
    ptidx = P.PlaceIndex(P.merge_places([], gotp[0])[0])
    check(ptidx.inside(31.2, 30.04) == "Site 0" and ptidx.inside(31.2 + 240 / (A.M_DEG * math.cos(math.radians(30.04))), 30.04) == "Site 0"
          and ptidx.inside(31.2 + 262 / (A.M_DEG * math.cos(math.radians(30.04))), 30.04) == "", "...of the radius asked for, around the point")
    check(P.import_layer(pts, "title", None) is None and P.import_layer(pts, "title", 5) is None and P.import_layer(pts, "title", 99999) is None,
          "a point layer without a usable radius gives nothing")
    line = QgsVectorLayer("LineString?crs=EPSG:4326", "Roads", "memory")
    QgsProject.instance().addMapLayer(line)
    hidden = QgsVectorLayer("Point?crs=EPSG:4326", "Hidden", "memory")
    hidden.setCustomProperty("biruni/volatile", True)
    QgsProject.instance().addMapLayer(hidden)
    check(P.import_layer(line, "x", 100) is None and P.import_layer(None, "x", 100) is None and P.import_layer("junk", "x", 100) is None, "a line layer or no layer gives nothing")
    many = QgsVectorLayer("Point?crs=EPSG:4326&field=n:string", "Many", "memory")
    feats = []
    for i in range(P.PLACES_MAX + 30):
        f = QgsFeature(many.fields())
        f.setAttributes([str(i)])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31 + i * 0.001, 30)))
        feats.append(f)
    many.dataProvider().addFeatures(feats)
    gotm = P.import_layer(many, "n", 50)
    check(len(gotm[0]) == P.PLACES_MAX and gotm[1] >= 1, f"a layer of {P.PLACES_MAX + 30} points gives at most {P.PLACES_MAX} places")
    empty = QgsVectorLayer("Point?crs=EPSG:4326", "None", "memory")
    check(P.import_layer(empty, "", 50) == ([], 0), "an empty layer gives an empty list")

    # ---- arrival and departure
    PI = P.PlaceIndex([yard("p1", "Main yard", 0, 100), yard("p2", "Site B", 600, 100)])

    def eng(places=PI, log=None, **kw):
        e = A.AlertEngine(log, rules(places=dict({"on": True, "dwell_s": 60}, **kw)))
        e.set_places(places)
        return e

    e = eng()
    out = e.feed(fix(T0, 400)) + e.feed(fix(T0 + 10_000, 40, st="m")) + e.feed(fix(T0 + 15_000, 40, st="m"))
    check(out == [], "driving into a yard and not yet stopped: no arrival yet")
    out = e.feed(fix(T0 + 20_000, 40, st="s"))
    a = out[0] if out else {}
    check(kinds(out) == ["place_in"] and a["place"] == "Main yard" and a["id"].endswith("-p1") and a["pop"] is True and a["lat"], f"stopping inside: one arrival with the place's name ({kinds(out)})")
    check(e.feed(fix(T0 + 30_000, 30, st="s")) == [], "still standing there: nothing more")
    out = e.feed(fix(T0 + 5 * MIN, 150, st="m")) + e.feed(fix(T0 + 5 * MIN + 5000, 220, st="m"))
    check(kinds(out) == ["place_out"] and out[0]["place"] == "Main yard", "driving out: one departure")
    # the dwell time
    e = eng()
    out = e.feed(fix(T0, 500)) + e.feed(fix(T0 + 5000, 20)) + e.feed(fix(T0 + 35_000, 20)) + e.feed(fix(T0 + 64_000, 20))
    check(out == [], "moving about inside for 59 seconds: not arrived")
    out = e.feed(fix(T0 + 66_000, 20))
    check(kinds(out) == ["place_in"], "after 60 seconds inside: arrived, even though it never stood still")
    e = eng(dwell_s=0)
    check(kinds(e.feed(fix(T0, 500)) + e.feed(fix(T0 + 1000, 20))) == ["place_in"], "a dwell of 0: arrived at the first sure fix")
    # drive through
    e = eng()
    out = []
    for i, x in enumerate((-300, -150, -60, 0, 60, 150, 300)):
        out += e.feed(fix(T0 + i * 8000, x))
    check(out == [], "driving straight through the yard in under a minute: no alert at all, in or out")
    # first seen inside: silent, but the departure counts
    e = eng()
    out = e.feed(fix(T0, 10, st="s")) + e.feed(fix(T0 + 5000, 10, st="s"))
    check(out == [], "first seen inside: nothing to say")
    out = e.feed(fix(T0 + MIN, 400))
    check(kinds(out) == ["place_out"], "...and leaving it is reported")
    # accuracy hysteresis
    e = eng()
    e.feed(fix(T0, 400))
    check(e.feed(fix(T0 + 5000, 96, st="s", acc=20)) == [] and e.feed(fix(T0 + 10_000, 96, st="s", acc=20)) == [], "standing 4 m inside the edge with an accuracy of 20 m: not sure, no arrival")
    check(kinds(e.feed(fix(T0 + 15_000, 96, st="s", acc=2))) == ["place_in"], "the same spot with an accuracy of 2 m is sure")
    check(e.feed(fix(T0 + 3 * MIN, 104, st="m", acc=20)) == [], "4 m outside with an accuracy of 20 m: still counted inside")
    check(kinds(e.feed(fix(T0 + 3 * MIN + 5000, 140, st="m", acc=5))) == ["place_out"], "40 m outside, sure: departure")
    check(e.feed(fix(T0 + 4 * MIN, 130, st="m", acc=80)) == [] and e.feed(fix(T0 + 4 * MIN + 1000, 10, st="s", acc=80)) == [], "a position with an accuracy over 50 m is not judged")
    # two places within two minutes
    e = eng()
    out = e.feed(fix(T0, 800)) + e.feed(fix(T0 + 5000, 0, st="s")) + e.feed(fix(T0 + 20_000, 0, st="s"))
    out += e.feed(fix(T0 + 40_000, 150, st="m")) + e.feed(fix(T0 + 45_000, 300, st="m")) + e.feed(fix(T0 + 60_000, 590, st="s"))
    check(kinds(out) == ["place_in", "place_out", "place_in"] and [a.get("place") for a in out] == ["Main yard", "Main yard", "Site B"], f"yard to site within 2 minutes: arrival, departure, arrival ({[(a['kind'], a.get('place')) for a in out]})")
    check(len({a["id"] for a in out}) == 3, "each alert has its own id")
    # the cool-down is kept per place and kind
    sup = e.suppressed
    out = e.feed(fix(T0 + 75_000, 150, st="m")) + e.feed(fix(T0 + 80_000, 10, st="s", acc=2)) + e.feed(fix(T0 + 90_000, 5, st="s", acc=2))
    check(not any(a["kind"] == "place_in" and a["place"] == "Main yard" for a in out) and e.suppressed > sup, "coming back to the yard within its 2-minute cool-down: not announced again")
    out = e.feed(fix(T0 + 5 * MIN, 150, st="m")) + e.feed(fix(T0 + 5 * MIN + 5000, 590, st="s", acc=2))
    check(kinds(out) == ["place_out", "place_in"] and out[1]["place"] == "Site B", "later the other place is announced again (the cool-down was per place)")
    # late and replayed items
    e = eng(log=A.AlertLog(os.path.join(work, "late")))
    e.feed(fix(T0 + 30 * MIN, 500))
    check(e.feed(fix(T0 + 5 * MIN, 10, st="s")) == [] and e.feed(fix(T0 + 5 * MIN + 1000, 10, st="s")) == [], "items far behind the newest do not arrive anywhere")
    lg = A.AlertLog(os.path.join(work, "replay"))
    e1 = eng(log=lg)
    seq = [fix(T0, 500), fix(T0 + 5000, 10, st="s"), fix(T0 + 10_000, 10, st="s"), fix(T0 + 2 * MIN, 400)]
    first = [a for it in seq for a in e1.feed(it)]
    check(kinds(first) == ["place_in", "place_out"] and all(a["pop"] for a in first), "(live)")
    e2 = eng(log=lg)
    second = [a for it in seq for a in e2.feed(it, replay=True)]
    check(second == [], "the same items replayed after a restart make no second alert")
    e3 = eng()
    third = [a for it in seq for a in e3.feed(it, replay=True)]
    check(kinds(third) == ["place_in", "place_out"] and not any(a["pop"] for a in third), "replayed without a log: raised but never popped up")
    rows = lg.read([A.utc_day(T0)])
    check([r["kind"] for r in rows] == ["place_out", "place_in"] and [r["place"] for r in rows] == ["Main yard", "Main yard"], "the log reads the place back")
    # the rule off, no places, a new set of places
    e = A.AlertEngine(None, rules(places={"on": False}))
    e.set_places(PI)
    check(e.feed(fix(T0, 500)) + e.feed(fix(T0 + 5000, 10, st="s")) == [], "the rule off: nothing")
    e = eng(places=None)
    check(e.feed(fix(T0, 500)) + e.feed(fix(T0 + 5000, 10, st="s")) == [], "no places: nothing")
    e = eng()
    e.feed(fix(T0, 10, st="s"))
    e.set_rules(rules(places={"on": True, "dwell_s": 60}))
    check(e.feed(fix(T0 + 5000, 10, st="s")) == [], "after new rules the vehicle's place is learned again, silently")
    e = eng()
    e.feed(fix(T0, 500))
    e.feed(fix(T0 + 5000, 10, st="s"))
    e.set_places(P.PlaceIndex([yard("p2", "Site B", 300, 100)]))
    check(e.feed(fix(T0 + MIN, 600)) == [], "the place it was in was removed: nothing to leave")
    e = eng()
    e.feed(fix(T0, 500))
    e.feed(fix(T0 + 5000, 10, st="s"))
    e.set_places(P.PlaceIndex([yard("p1", "Main yard", 0, 100)]))
    check(e.feed(fix(T0 + MIN, 10, st="s")) == [], "the same places set again: judged afresh and silently")

    # ---- the sub-cap keeps room for the other alerts
    lg = A.AlertLog(os.path.join(work, "subcap"))
    e = A.AlertEngine(lg, rules(places={"on": True, "dwell_s": 0}, speed={"on": True, "kmh": 60}))
    e.set_places(PI)
    start = (T0 // 86_400_000) * 86_400_000
    n = 0
    for i in range(90):
        t = start + i * 6 * MIN
        n += len(e.feed(fix(t, 400))) + len(e.feed(fix(t + 1000, 10, st="s", acc=2))) + len(e.feed(fix(t + 3 * MIN, 400)))
    check(n == A.MAX_PLACE_PER_DAY and e.dropped > 0, f"arrivals and departures are capped at {A.MAX_PLACE_PER_DAY} a day ({n}, dropped {e.dropped})")
    out = e.feed(fix(start + 20 * 3600_000, 400, vm=30.0))
    check(kinds(out) == ["speed"], "a speed alert still gets through after that")
    e2 = A.AlertEngine(A.AlertLog(os.path.join(work, "subcap")), rules(places={"on": True, "dwell_s": 0}))
    e2.set_places(PI)
    out = e2.feed(fix(start + 21 * 3600_000, 400)) + e2.feed(fix(start + 21 * 3600_000 + 1000, 10, st="s", acc=2))
    check(out == [] and e2.dropped > 0, "the cap holds after a restart too (the log is counted)")

    # ---- many vehicles against many places
    rnd_places = [yard(f"p{i}", f"P{i}", (i % 25) * 400, 120, (i // 25) * 400) for i in range(300)]
    big_idx = P.PlaceIndex(rnd_places)
    eb = A.AlertEngine(None, rules(places={"on": True, "dwell_s": 30}))
    eb.set_places(big_idx)
    t0 = time.time()
    n_alerts = 0
    for step in range(10):
        for v in range(1000):
            dev = f"veh-{v:05d}-xx"
            x, y = ((v * 97 + step * 150) % 10_000), ((v * 61) % 4_800)
            lon, lat = at_m(x, y)
            n_alerts += len(eb.feed({"id": dev, "lat": lat, "lon": lon, "t": T0 + step * 20_000, "st": "s" if v % 2 else "m", "acc": 5.0, "speed": 3.0}))
    dt_ = time.time() - t0
    check(dt_ < 8 and n_alerts > 0, f"1,000 vehicles x 10 fixes against 300 places in {dt_:.1f} s ({n_alerts} alerts)")

    # ---- the model hook
    mfolder = os.path.join(work, "model")
    os.makedirs(mfolder)
    P.save_places(mfolder, [yard("p1", "Main yard", 0, 100)])
    m = M.FleetModel(mfolder)
    check(len(m.places) == 1 and m.places.inside(*at_m(0)) == "Main yard" and m.engine.places is m.places, "FleetModel loads the places file and hands it to the engine")
    m.set_rules(rules(places={"on": True, "dwell_s": 60}))
    new = m.feed(fix(T0, 500, st="m")) + m.feed(fix(T0 + 5000, 10, st="s"))
    check(kinds(new) == ["place_in"] and m.alert_list and m.alert_list[0]["place"] == "Main yard", "...and its alerts reach the alert list")
    m2 = M.FleetModel(mfolder)
    m2.load_alerts(T0 + 10_000)
    check(m2.alert_list and m2.alert_list[0]["kind"] == "place_in" and m2.alert_list[0]["place"] == "Main yard", "after a restart the list is read from the log with the place")
    m.set_places([yard("p5", "Other", 2000, 100)])
    check(m.places.inside(*at_m(0)) == "" and m.places.inside(*at_m(2000)) == "Other" and m.engine.places is m.places, "set_places gives the model and its engine a new list")
    m.set_types({DEV: "truck"})
    check(m.engine.types == {DEV: "truck"}, "set_types reaches the engine")
    with open(P.places_path(mfolder), "wb") as f:
        f.write(b"\xff\xfe junk")
    check(len(M.FleetModel(mfolder).places) == 0 and len(M.FleetModel("").places) == 0, "a damaged places file or no folder: the model starts with no places")

    # ---- the texts
    who = {"name": "Truck 4", "dev": DEV, "val": None, "late": False}
    t_in = D.alert_text(dict(who, kind="place_in", place="Main yard"))
    t_out = D.alert_text(dict(who, kind="place_out", place="Main yard"))
    t_oh = D.alert_text(dict(who, kind="off_hours"))
    check("Main yard" in t_in and "Main yard" in t_out and "وصلت" in t_in and "غادرت" in t_out and "ساعات العمل" in t_oh, f"the alert texts of the new kinds ({t_in} / {t_out} / {t_oh})")
    check(D.alert_text(dict(who, kind="place_in", place=None)) and all(k in R.KIND_TEXT for k in A.KINDS), "a missing place name does not break the text; every kind has a report text")
    check(all(R.KIND_TEXT[k] and i18n.tr(R.KIND_TEXT[k]) != R.KIND_TEXT[k] for k in ("place_in", "place_out", "off_hours")), "...translated")
    fake = types.SimpleNamespace(folder=mfolder, model=m, said=[])
    fake._say = fake.said.append
    saved = D.FleetDock.set_places(fake, [yard("p1", "Saved yard", 0, 100)])
    check(saved and P.load_places(mfolder)[0]["name"] == "Saved yard" and m.places.inside(*at_m(0)) == "Saved yard", "the panel keeps new places next to the photos and hands them to the model")
    fake2 = types.SimpleNamespace(folder=os.path.join(work, "photos", "fleet", "places.json", "x"), model=m, said=[])
    fake2._say = fake2.said.append
    with open(os.path.join(work, "blocker"), "w") as f:
        f.write("x")
    fake2.folder = os.path.join(work, "blocker")
    check(D.FleetDock.set_places(fake2, [yard("p1", "n")]) is None and fake2.said, "a folder that cannot be written: a message, the model unchanged")

    # ---- the dialogs
    mw = QMainWindow()
    theme = ThemeManager(mw)
    theme.set_mode("light")
    mw.resize(900, 700)
    from biruni.fleet.places_dialog import PlacesDialog  # noqa: E402
    from biruni.fleet.rules_dialog import RulesDialog  # noqa: E402

    pd = PlacesDialog([], mw)
    names = [pd.layer.itemText(i) for i in range(pd.layer.count())]
    check("Depots" in names and "Sites" in names and "Round" in names and "Roads" not in names and "Hidden" not in names, f"the dialog offers polygon and point layers ({names})")
    pd.layer.setCurrentIndex(pd.layer.findText("Depots"))
    check(pd.field.currentData() == "name" and pd.radius.isHidden() and pd.radius_label.isHidden(), "a polygon layer: the name field is picked, no radius")
    pd.layer.setCurrentIndex(pd.layer.findText("Sites"))
    check(not pd.radius.isHidden() and pd.field.findData("title") >= 0, "a point layer: the radius shows")
    check(pd.empty.isHidden() is False and pd.table.isHidden() and not pd.clear.isEnabled() and not pd.remove.isEnabled(), "no places: an empty state, nothing to remove")
    pd.radius.setValue(300)
    pd.field.setCurrentIndex(pd.field.findData("title"))
    pd.add.click()
    check(len(pd.places()) == 3 and pd.table.rowCount() == 3 and pd.empty.isHidden() and "3" in pd.result.text(), f"adding the points: three round places ({pd.result.text()})")
    check(all(p["r"] == 300 for p in pd.places()) and pd.table.item(0, 1).text() and "300" in pd.table.item(0, 1).text(), "...the shape column says circle and radius")
    pd.layer.setCurrentIndex(pd.layer.findText("Depots"))
    pd.add.click()
    check(len(pd.places()) == 6, "then the polygons")
    pd.add.click()
    check(len(pd.places()) == 6, "adding the same layer again adds nothing")
    from qgis.PyQt.QtCore import QItemSelectionModel as QSM  # noqa: E402

    pd.table.selectionModel().select(pd.table.model().index(0, 0), QSM.SelectionFlag.ClearAndSelect | QSM.SelectionFlag.Rows)
    check(pd.remove.isEnabled(), "a selected row can be removed")
    pd.remove.click()
    check(len(pd.places()) == 5 and pd.table.rowCount() == 5, "removed")
    pd.clear.click()
    check(pd.places() == [] and pd.table.isHidden(), "remove all")
    check(PlacesDialog(good, mw).places() == P.sanitize_places({"places": good}) and len(PlacesDialog([None, "x", {"wkt": "no"}], mw).places()) == 0, "the dialog starts from a checked list")
    pd.layer.setCurrentIndex(pd.layer.findText("Round"))
    pd.add.click()
    check(len(pd.places()) == 1 and pd.places()[0]["name"] == "Round", "a polygon layer in degrees")

    rd = RulesDialog(A.sanitize_rules(None), mw, places=good)
    check(rd.layoutDirection() == Qt.LayoutDirection.RightToLeft or app.layoutDirection() == Qt.LayoutDirection.RightToLeft, "the dialogs follow the Arabic layout direction")
    check(rd.rules() == A.sanitize_rules(None), "the default rules come back unchanged")
    check(rd.t_from.layoutDirection() == Qt.LayoutDirection.LeftToRight and rd.speed.layoutDirection() == Qt.LayoutDirection.LeftToRight, "numbers and clock times read left to right")
    check(not rd.speed.isEnabled() and not rd.t_from.isEnabled() and not rd.dwell.isEnabled() and not rd.by_type.isEnabled(), "what depends on an unchecked rule is disabled")
    rd.speed_on.setChecked(True)
    check(rd.speed.isEnabled() and rd.by_type.isEnabled() and not rd.by_type.isChecked(), "the per-type limits wait behind their own box")
    rd.by_type.setChecked(True)
    rd.type_spin["truck"].setValue(60)
    rd.type_spin["bus"].setValue(rd.type_spin["bus"].minimum())
    rd.type_spin["motorcycle"].setValue(80)
    rd.speed.setValue(100)
    rd.hours_on.setChecked(True)
    for wd, cb in rd.day_box.items():
        cb.setChecked(wd in (5, 6, 0))
    from qgis.PyQt.QtCore import QTime  # noqa: E402

    rd.t_from.setTime(QTime(7, 30))
    rd.t_to.setTime(QTime(16, 0))
    rd.places_on.setChecked(True)
    rd.dwell.setValue(90)
    rd.stop_on.setChecked(True)
    rd.skip_places.setChecked(True)
    r = rd.rules()
    check(r["speed"] == {"on": True, "kmh": 100, "by_type": {"truck": 60, "motorcycle": 80}}, f"per-type limits: set ones are saved, 'same as general' is not ({r['speed']})")
    check(r["hours"] == {"on": True, "days": [0, 5, 6], "from": 450, "to": 960} and r["places"] == {"on": True, "dwell_s": 90} and r["stop"]["skip_places"] is True, "hours, places and skip-places are read from the controls")
    rd2 = RulesDialog(r, mw)
    check(rd2.rules() == r and rd2.by_type.isChecked() and rd2.type_spin["truck"].value() == 60 and rd2.type_spin["car"].value() == rd2.type_spin["car"].minimum()
          and rd2.t_from.time() == QTime(7, 30) and rd2.day_box[5].isChecked() and not rd2.day_box[3].isChecked(), "a dialog opened with those rules shows and returns them")
    rd.by_type.setChecked(False)
    check(rd.rules()["speed"]["by_type"] == {}, "the per-type box unchecked: no per-type limits")
    for cb in rd.day_box.values():
        cb.setChecked(False)
    rd._accept()
    check(rd.result() == 0 and rd.note.text(), f"working hours on with no day chosen: the dialog says so ({rd.note.text()})")
    rd.day_box[6].setChecked(True)
    rd.t_to.setTime(QTime(7, 30))
    rd.note.setText("")
    rd._accept()
    check(rd.result() == 0 and rd.note.text(), "...and the same start and end time is refused")
    rd.t_to.setTime(QTime(16, 0))
    rd._accept()
    check(rd.result() == 1, "with both right it is accepted")
    check("Places" in rd.places_btn.text() or "الأماكن" in rd.places_btn.text(), "the Places button")
    check(rd.places() == good and rd.places_changed is False and "2" in rd.places_now.text(), "the dialog carries the places it was given and says how many")
    import biruni.ui_kit.dialogs as UD  # noqa: E402

    real_run = UD.run_dialog

    def run_and_add(dlg):
        dlg._places.append({"id": "p9", "name": "Added", "r": 0, "wkt": square_wkt(1, 1, 2, 2)})
        return 1

    UD.run_dialog = run_and_add
    try:
        rd3 = RulesDialog(A.sanitize_rules(None), mw, places=good)
        rd3.places_btn.click()
    finally:
        UD.run_dialog = real_run
    check(len(rd3.places()) == 3 and rd3.places_changed and "3" in rd3.places_now.text(), "the Places button opens the places dialog and takes its result")
    UD.run_dialog = lambda dlg: 0
    try:
        rd4 = RulesDialog(A.sanitize_rules(None), mw, places=good)
        rd4.places_btn.click()
    finally:
        UD.run_dialog = real_run
    check(rd4.places() == good and not rd4.places_changed, "cancelling the places dialog changes nothing")
    note = " ".join(w.text() for w in rd.findChildren(type(rd.note)))
    check(("ساعات العمل فقط" in note) or ("only during working hours" in note), "the note about phones restricted to working hours is there")
    check(not hasattr(RulesDialog(A.sanitize_rules(None)), "bogus") and RulesDialog(None).rules() == A.sanitize_rules(None) and RulesDialog({"hours": "x"}).rules() == A.sanitize_rules(None),
          "a dialog made from junk rules shows the defaults")

    # ---- the pictures
    if shots:
        os.makedirs(shots, exist_ok=True)
        full_rules = rules(speed={"on": True, "kmh": 90, "by_type": {"truck": 60, "heavy": 40, "motorcycle": 80}},
                           stop={"on": True, "min": 30, "skip_places": True}, silent={"on": True},
                           hours={"on": True, "days": [0, 1, 2, 3, 6], "from": 480, "to": 1020}, places={"on": True, "dwell_s": 60},
                           area={"on": True, "name": "منطقة الموقع", "wkt": square_wkt(31.0, 30.0, 31.01, 30.01)})
        sample = [yard("p1", "ساحة المقر الرئيسي", 0, 150), yard("p2", "Cairo Depot", 2000, 300), yard("p3", "مصنع العاشر من رمضان", 5000, 0),
                  {"id": "p4", "name": "موقع المشروع A-12", "r": 0, "wkt": square_wkt(31.1, 30.1, 31.11, 30.11)}]

        def shot(name, dlg, w=None, h=None):
            if w:
                dlg.resize(w, h)
            dlg.show()
            settle(0.4)
            dlg.grab().save(os.path.join(shots, name))
            dlg.close()

        for mode in ("light", "dark"):
            theme.set_mode(mode)
            settle(0.2)
            i18n.init("ar")
            for k, v in json.load(open(STRINGS, encoding="utf-8"))["ar"].items():
                i18n._strings.setdefault(k, v)
            rdp = RulesDialog(full_rules, mw, places=sample)
            shot(f"rules_ar_{mode}.png", rdp, 600, 1150)
            rdp2 = RulesDialog(A.sanitize_rules(None), mw, places=[])
            shot(f"rules_ar_{mode}_default.png", rdp2, 600, 1000)
            pdp = PlacesDialog(sample, mw)
            pdp.layer.setCurrentIndex(pdp.layer.findText("Sites"))
            pdp.result.setText(i18n.tr("{n} places added.").format(n=3))
            shot(f"places_ar_{mode}.png", pdp)
            pde = PlacesDialog([], mw)
            shot(f"places_ar_{mode}_empty.png", pde)
        theme.set_mode("light")
        settle(0.2)
        i18n.init("en")
        app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        shot("rules_en_light.png", RulesDialog(full_rules, mw, places=sample), 600, 1150)
        shot("places_en_light.png", PlacesDialog(sample, mw))
        i18n.init("ar")
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        print("pictures in", shots)
finally:
    shutil.rmtree(work, ignore_errors=True)

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
