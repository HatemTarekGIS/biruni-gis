r"""Wrong numbers that come from the coordinate system (review 12-24, phase 4, lane 4D): datum transformations made
for another country, a basemap changing the map's system, ground/grid and site calibration, map sheets, volumes,
comparisons, and deliverables of layers that are not true metres.

The references are pyproj and geographiclib (Geod on the WGS 84 ellipsoid), not the engine's own measuring.

Run:  engine\bin\python-qgis.bat tests\test_numbers_crs.py
BIRUNI_PLUGINS=<folder> runs the same checks against another copy of the plugin.
"""
import json
import math
import os
import sys
import tempfile
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-crs-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("BIRUNI_PLUGINS") or os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(1, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem as CRS, QgsCoordinateTransform,  # noqa: E402
                       QgsDatumTransform, QgsFeature, QgsGeometry, QgsLayoutItemLabel, QgsLayoutItemMap,
                       QgsPointXY, QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsRasterLayer,
                       QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import numpy as np  # noqa: E402
import processing  # noqa: E402
from osgeo import gdal, osr  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from pyproj import Geod, Transformer  # noqa: E402
from pyproj.aoi import AreaOfInterest  # noqa: E402
from pyproj.transformer import TransformerGroup  # noqa: E402

Processing.initialize()
from biruni import crs_doctor, mapsheet, proj_grids  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
TMP = tempfile.mkdtemp(prefix="biruni_numbers_crs_")
geod = Geod(ellps="WGS84")
prj = QgsProject.instance()
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def section(title, body):
    print("\n== " + title)
    try:
        body()
    except Exception as e:  # noqa: BLE001 - the old code raises in places: count it and go on
        check(False, f"{title}: {type(e).__name__}: {e}")


class Log(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def pushInfo(self, t):  # noqa: N802
        self.lines.append(t)

    def pushWarning(self, t):  # noqa: N802
        self.lines.append("! " + t)

    def reportError(self, t, fatalError=False):  # noqa: N802
        self.lines.append("!! " + t)


def run(alg, params):
    ctx = QgsProcessingContext()
    ctx.setProject(prj)
    log = Log()
    res = processing.run(alg, params, context=ctx, feedback=log)
    res = {k: (ctx.takeResultLayer(v) if isinstance(v, str) and ctx.temporaryLayerStore().mapLayer(v) else v)
           for k, v in res.items()}
    return res, log


def refused(alg, params):
    try:
        run(alg, params)
    except Exception as e:  # noqa: BLE001
        return str(e)
    return ""


def layer(kind, authid, wkts, name="layer", fields="name:string", add=False, crs=None):
    lyr = QgsVectorLayer(f"{kind}?field=" + "&field=".join(fields.split(",")), name, "memory")
    lyr.setCrs(crs or (CRS(authid) if authid else CRS()))
    feats = []
    for w in wkts:
        attrs = []
        if isinstance(w, tuple):
            w, attrs = w
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(w))
        for k, v in enumerate(attrs):
            f.setAttribute(k, v)
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    if add:
        prj.addMapLayer(lyr)
    return lyr


def ring_wkt(pts):
    return "POLYGON((" + ", ".join(f"{x:.10f} {y:.10f}" for x, y in list(pts) + [pts[0]]) + "))"


# ---- the fixture parcel: a quadrilateral of about 120 x 80 m at Riyadh -----------------------------------------
RIYADH, JEDDAH, CAIRO, KUWAIT = (46.6753, 24.7136), (39.19, 21.49), (31.2357, 30.0444), (47.98, 29.37)
CORNERS = [RIYADH]
for az, dist in ((90, 120.0), (180, 80.0), (270, 100.0)):
    lon, lat, _ = geod.fwd(*CORNERS[-1], az, dist)
    CORNERS.append((lon, lat))
lons, lats = [c[0] for c in CORNERS], [c[1] for c in CORNERS]
area, perimeter = geod.polygon_area_perimeter(lons, lats)
TRUE_AREA, TRUE_PERIMETER = abs(area), perimeter
FOOT_US = 1200 / 3937
FEET_PROJ = "+proj=tmerc +lat_0=0 +lon_0=46.5 +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=us-ft +no_defs"
FEET = CRS.fromProj(FEET_PROJ)


def projected(to, pts=CORNERS):
    t = Transformer.from_crs("EPSG:4326", to, always_xy=True)
    return [t.transform(*p) for p in pts]


# ---- E1 / L11-04 ------------------------------------------------------------------------------------------------
def transformations():
    for name, src, place in (("Riyadh", "EPSG:4204", RIYADH), ("Jeddah", "EPSG:4204", JEDDAH),
                             ("Cairo", "EPSG:4229", CAIRO), ("Kuwait City", "EPSG:4204", KUWAIT)):
        ref = TransformerGroup(src, "EPSG:4326", always_xy=True,
                               area_of_interest=AreaOfInterest(*place, *place)).transformers
        want = sorted(t.accuracy for t in ref if t.accuracy >= 0)
        got = sorted(o["accuracy"] for o in proj_grids.operations(CRS(src), CRS("EPSG:4326"), place)
                     if o["accuracy"] >= 0)
        check(got == want, f"{name}: the operations offered are pyproj's for that place ({got} / {want})")
    prj.clear()
    prj.setCrs(CRS("EPSG:4326"))
    x, y = projected("EPSG:20438", [RIYADH])[0]
    lyr = layer("Point", "EPSG:20438", [f"POINT({x} {y})"], add=True)
    text = " ".join(f.title + f.detail + str(f.fixes) for f in crs_doctor.datum_findings(lyr, prj, RIYADH))
    check("Kuwait" not in text and "Bahrain" not in text, "Riyadh: no Kuwait or Bahrain transformation is offered")
    kuwait = next(o for o in QgsDatumTransform.operations(lyr.crs(), prj.crs()) if "Kuwait" in o.areaOfUse)
    tc = prj.transformContext()
    tc.addCoordinateOperation(lyr.crs(), prj.crs(), kuwait.proj)
    prj.setTransformContext(tc)
    found = crs_doctor.datum_findings(lyr, prj, RIYADH)
    check(len(found) == 1 and found[0].severity == "warning" and "Kuwait" in found[0].detail
          and found[0].fixes and all("Saudi Arabia" in f["label"] for f in found[0].fixes)
          and any("±18 m" in f["label"] for f in found[0].fixes),
          "a Kuwait transformation chosen earlier is named as wrong, with the Saudi one and its accuracy offered")
    prj.clear()
    prj.setCrs(CRS("EPSG:4326"))
    x, y = projected("EPSG:20438", [KUWAIT])[0]
    lyr = layer("Point", "EPSG:20438", [f"POINT({x} {y})"], add=True)
    found = crs_doctor.datum_findings(lyr, prj, KUWAIT)
    check(found and found[0].fixes and "Kuwait" in found[0].fixes[0]["label"], "Kuwait City still gets Kuwait's")
    lyr = layer("Point", "EPSG:4229", [f"POINT({CAIRO[0]} {CAIRO[1]})"], add=True)
    found = crs_doctor.datum_findings(lyr, prj, CAIRO)
    check(found and "Egypt" in found[0].detail and "±" in found[0].detail, "Cairo: accuracy and area are shown")


# ---- E4 ----------------------------------------------------------------------------------------------------------
def basemap():
    from biruni.plugin import BiruniPlugin

    said = []
    bar = types.SimpleNamespace(pushInfo=lambda *a: said.append(a[1]), pushWarning=lambda *a: said.append(a[1]))
    canvas = types.SimpleNamespace(setExtent=lambda *a: None, refresh=lambda: None)
    me = types.SimpleNamespace(iface=types.SimpleNamespace(messageBar=lambda: bar, mapCanvas=lambda: canvas))
    for before, after, told, what in (("", "EPSG:3857", 1, "an empty map without a system"),
                                      ("EPSG:32638", "EPSG:32638", 0, "a UTM system chosen for an empty map")):
        prj.clear()
        prj.setCrs(CRS(before) if before else CRS())
        said.clear()
        BiruniPlugin.add_basemap(me, "osm")
        check(prj.crs().authid() == after and len(said) == told, f"basemap on {what}: {prj.crs().authid()} {len(said)}")
    prj.clear()
    prj.setCrs(CRS("EPSG:4326"))
    layer("Point", "EPSG:4326", ["POINT(46 24)"], add=True)
    said.clear()
    BiruniPlugin.add_basemap(me, "osm")
    check(prj.crs().authid() == "EPSG:4326" and not said, "a map with data keeps its system")


# ---- map sheet: D-11, L26-03, L26-04 ------------------------------------------------------------------------------
def sheets():
    for name, pcrs, proj, map_crs, sheet, unit in (
            ("lat/lon parcel, UTM map", CRS("EPSG:4326"), "EPSG:4326", "EPSG:32638", "EPSG:32638", 1.0),
            ("Web Mercator parcel and map", CRS("EPSG:3857"), "EPSG:3857", "EPSG:3857", "EPSG:32638", 1.0),
            ("UTM parcel, Web Mercator map", CRS("EPSG:32638"), "EPSG:32638", "EPSG:3857", "EPSG:32638", 1.0),
            ("UTM parcel, lat/lon map", CRS("EPSG:32638"), "EPSG:32638", "EPSG:4326", "EPSG:32638", 1.0),
            ("foot parcel, Web Mercator map", FEET, FEET_PROJ, "EPSG:3857", FEET_PROJ, FOOT_US),
            ("lat/lon parcel, foot map", CRS("EPSG:4326"), "EPSG:4326", FEET, FEET_PROJ, FOOT_US)):
        prj.clear()
        prj.setCrs(map_crs if isinstance(map_crs, CRS) else CRS(map_crs))
        geom = QgsGeometry.fromWkt(ring_wkt(projected(proj)))
        layout = mapsheet.build_layout(prj, mapsheet.SheetOptions(title="P", parcel=(geom, pcrs), rtl=False))
        texts = [i.text() for i in layout.items() if isinstance(i, QgsLayoutItemLabel)]
        mp = next(i for i in layout.items() if isinstance(i, QgsLayoutItemMap))
        table = next(m for m in layout.multiFrames() if hasattr(m, "tableContents") and m.includeTableHeader())
        rows = [[c.content() for c in r] for r in table.tableContents()]
        want = projected(sheet)
        pts = [(float(r[1]), float(r[2])) for r in rows]
        check(len(pts) == 4 and all(min(math.dist(p, w) for w in want) < 0.01 for p in pts),
              f"{name}: corners are the parcel's in the sheet's system (pyproj)")
        shoelace = abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2 * unit * unit
        sides = [float(r[3]) for r in rows]
        check(all(abs(s - math.dist(a, b) * unit) < 0.01 for s, a, b in zip(sides, pts, pts[1:] + pts[:1])),
              f"{name}: sides agree with the corner coordinates")
        check(all(abs(s - geod.line_length(*zip(*[Transformer.from_crs(sheet, "EPSG:4326", always_xy=True)
                                                  .transform(*p) for p in (a, b)]))) < s * 0.0015
                  for s, a, b in zip(sides, pts, pts[1:] + pts[:1])), f"{name}: sides are ground lengths")
        for r, a, b in zip(rows, pts, pts[1:] + pts[:1]):
            deg, rest = r[4].split("°")
            bearing = int(deg) + int(rest[:2]) / 60 + int(rest[3:5]) / 3600
            grid = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
            if abs((bearing - grid + 180) % 360 - 180) > 0.01:
                check(False, f"{name}: bearing {r[4]} against {grid:.4f}")
                break
        else:
            check(True, f"{name}: bearings are those of the printed coordinates")
        totals = next(t for t in texts if t.startswith("Area:"))
        a, p = (float(v.replace(",", "")) for v in (totals.split()[1], totals.split("Perimeter: ")[1].split()[0]))
        check(abs(a - shoelace) < 0.05 and abs(a - TRUE_AREA) < TRUE_AREA * 0.002
              and abs(p - TRUE_PERIMETER) < TRUE_PERIMETER * 0.001,
              f"{name}: area {a} m² (true {TRUE_AREA:.2f}), perimeter {p} (true {TRUE_PERIMETER:.2f})")
        check(any(mp.crs().description() in t for t in texts if t.startswith("Coordinate system")),
              f"{name}: the sheet names the system its map and table are in")
    # a true metre system: exactly the numbers of before
    geom = QgsGeometry.fromWkt("POLYGON((330000.123 3324000.456, 330030.789 3324000.456, 330030.789 3324025.321, "
                               "330000.123 3324025.321, 330000.123 3324000.456))")
    _pts, rows, per, ar = mapsheet.corner_rows(geom, CRS("EPSG:32636"))
    side_x, side_y = 330030.789 - 330000.123, 3324025.321 - 3324000.456
    check(ar == geom.area() and abs(per - 2 * (side_x + side_y)) < 1e-9
          and sorted(r[3] for r in rows) == sorted([f"{side_x:.2f}", f"{side_y:.2f}"] * 2), "true metres: the planar numbers, unchanged")


# ---- ground/grid and site calibration: L17-08, 09, 10 --------------------------------------------------------------
def ground_grid_tools():
    from biruni.algorithms.ground_grid import parse_control

    unused = []
    text = ("BM 1, 5000, 5000, 500000, 2700000\nST 3 5100 5000 500100 2700000\n"
            "4;5000,50;5100,25;500000,50;2700100,25\nP5 5000 5000 abc 2700000\n")
    try:
        pairs = parse_control(text, unused)
    except TypeError:
        pairs = parse_control(text)
    check([p[0] for p in pairs] == ["BM 1", "ST 3", "4"] and pairs[2][1] == (5000.5, 5100.25, None),
          f"control lines with a name of two words or decimal commas are read ({[p[0] for p in pairs]})")
    check([n for n, _t in unused] == [4], "the line that cannot be used is reported with its number")
    lyr = layer("Point", "EPSG:32638", ["POINT(5000 5000)"])
    cal = os.path.join(TMP, "cal.json")
    res, log = run("biruni:localization", {"CONTROL_TEXT": text, "INPUT": lyr, "CRS": "EPSG:32638",
                                           "CALIBRATION_OUT": cal, "OUTPUT": "memory:"})
    check(any("P5" in ln for ln in log.lines), "the tool says which line it did not use")
    other = layer("Point", "EPSG:3857", ["POINT(5000 5000)"])
    res, _ = run("biruni:localization", {"CALIBRATION_IN": cal, "INPUT": other, "OUTPUT": "memory:"})
    check(res["OUTPUT"].crs().authid() == "EPSG:32638", "a saved calibration keeps its output system")
    feet = layer("Point", "EPSG:2227", ["POINT(6000000 2100000)"])
    check("metres" in refused("biruni:groundgrid", {"INPUT": feet, "OUTPUT": "memory:"}),
          "ground/grid refuses a foot grid instead of scaling it by 3.28")


# ---- L17-11, 20, 21 ------------------------------------------------------------------------------------------------
def moving_tools():
    x, y = projected("EPSG:32638", [RIYADH])[0]
    mm = layer("Point", "EPSG:32638", [f"POINT Z({x * 1000} {y * 1000} 612000)"])
    res, _ = run("biruni:wrongplace", {"INPUT": mm, "LOCATION": f"{RIYADH[0]},{RIYADH[1]} [EPSG:4326]",
                                       "OUTPUT": "memory:", "CORRECTED": "memory:"})
    z = next(next(res["CORRECTED"].getFeatures()).geometry().vertices()).z()
    check(abs(z - 612.0) < 1e-6, f"a millimetre drawing gets its heights in metres too ({z})")
    drawing = layer("Point", "EPSG:32638", ["POINT(0 0)"])
    real = [projected("EPSG:32638", [p])[0] for p in (CORNERS[0], CORNERS[1])]
    back = Transformer.from_crs("EPSG:32638", "EPSG:3857", always_xy=True)
    lines = []
    for local, target in zip(((0, 0), (100, 0)), real):
        a, b = back.transform(*local), back.transform(*target)
        lines.append(f"LINESTRING({a[0]} {a[1]}, {b[0]} {b[1]})")
    control = layer("LineString", "EPSG:3857", lines)
    res, _ = run("biruni:similaritytransform", {"INPUT": drawing, "CONTROL": control, "OUTPUT": "memory:"})
    p = next(res["OUTPUT"].getFeatures()).geometry().asPoint()
    check(math.dist((p.x(), p.y()), real[0]) < 0.01, "control lines in another system are converted first")
    degrees = layer("LineString", "EPSG:4326", ["LINESTRING(46 24, 46.001 24)"])
    check("degrees" in refused("biruni:linestoplots", {"INPUT": [degrees], "OUTPUT": "memory:",
                                                       "PROBLEMS": "memory:"}),
          "lines in degrees are refused instead of being joined within 50 km")
    ft = Transformer.from_crs("EPSG:4326", FEET_PROJ, always_xy=True).transform(*RIYADH)
    x0, y0 = ft
    square = layer("LineString", "", [f"LINESTRING({x0} {y0}, {x0 + 100} {y0}, {x0 + 100} {y0 + 100}, "
                                      f"{x0} {y0 + 100}, {x0} {y0})"], crs=FEET)
    res, _ = run("biruni:linestoplots", {"INPUT": [square], "OUTPUT": "memory:", "PROBLEMS": "memory:"})
    f = next(res["OUTPUT"].getFeatures())
    check(abs(f["area_m2"] - 10000 * FOOT_US ** 2) < 0.01 and abs(f["perimeter_m"] - 400 * FOOT_US) < 0.01,
          f"plots on a foot grid are given in metres ({f['area_m2']}, {f['perimeter_m']})")


# ---- L16-07, D-11: attributes, comparison, volumes ------------------------------------------------------------------
def measuring_tools():
    square = "POLYGON((0 0, 100 0, 100 100, 0 100, 0 0))"
    none = layer("Polygon", "", [square])
    res, _ = run("biruni:geometryattributes", {"INPUT": none, "METHOD": 1, "AREA_UNIT": 1, "LENGTH_UNIT": 1,
                                               "OUTPUT": "memory:"})
    f = next(res["OUTPUT"].getFeatures())
    check((f["area_ha"], f["perim_km"]) == (1.0, 0.4), f"no system: 1 ha and 0.4 km ({f['area_ha']}, {f['perim_km']})")
    merc = layer("Polygon", "EPSG:3857", [ring_wkt(projected("EPSG:3857"))])
    res, log = run("biruni:geometryattributes", {"INPUT": merc, "METHOD": 1, "OUTPUT": "memory:"})
    f = next(res["OUTPUT"].getFeatures())
    check(abs(f["area_m2"] - TRUE_AREA) < TRUE_AREA * 0.002 and any(ln.startswith("!") for ln in log.lines),
          f"«flat» in Web Mercator: ground size, and said so ({f['area_m2']} / {TRUE_AREA:.1f})")
    bigger = CORNERS[:1] + [geod.fwd(*CORNERS[1], 90, 20)[:2], geod.fwd(*CORNERS[2], 90, 20)[:2]] + CORNERS[3:]
    old = layer("Polygon", "EPSG:3857", [(ring_wkt(projected("EPSG:3857")), ["1"])])
    new = layer("Polygon", "EPSG:3857", [(ring_wkt(projected("EPSG:3857", bigger)), ["1"])])
    a2 = abs(geod.polygon_area_perimeter(*zip(*bigger))[0])
    res, _ = run("biruni:comparelayers", {"OLD": old, "NEW": new, "KEY": "name", "OUTPUT": "memory:",
                                          "REPORT": os.path.join(TMP, "cmp.xlsx")})
    d = next(res["OUTPUT"].getFeatures())["area_delta"]
    check(abs(d - (a2 - TRUE_AREA)) < (a2 - TRUE_AREA) * 0.005, f"Compare Layers: area change {d} m² of ground")
    # a 10 m high block over 40 x 40 cells of 1 ground metre, held in Web Mercator
    x0, y0 = projected("EPSG:3857", [RIYADH])[0]
    k = 1 / math.cos(math.radians(RIYADH[1]))
    path = os.path.join(TMP, "block.tif")
    ds = gdal.GetDriverByName("GTiff").Create(path, 40, 40, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((x0, k, 0, y0 + 40 * k, 0, -k))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3857)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(np.full((40, 40), 10.0, dtype="float32"))
    ds = None
    dem = QgsRasterLayer(path, "block")
    area_layer = layer("Polygon", "EPSG:3857", [ring_wkt([(x0, y0), (x0 + 40 * k, y0), (x0 + 40 * k, y0 + 40 * k),
                                                          (x0, y0 + 40 * k)])])
    res, _ = run("biruni:lasvolume", {"INPUT": dem, "POLYGONS": area_layer, "BASE": 2, "LEVEL": 0,
                                      "OUTPUT": "memory:"})
    f = next(res["OUTPUT"].getFeatures())
    g = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    ref = abs(geod.polygon_area_perimeter(*zip(*[g.transform(x0 + i * 40 * k, y0 + j * 40 * k)
                                                 for i, j in ((0, 0), (1, 0), (1, 1), (0, 1))]))[0])
    check(abs(f["area_m2"] - ref) < ref * 0.006 and abs(f["above_m3"] - 10 * ref) < ref * 0.06,
          f"volume on a Web Mercator DEM: {f['area_m2']:.0f} m², {f['above_m3']:.0f} m³ (ground {ref:.0f} m²)")
    # the profile along it, with heights the file says are in feet
    ds = gdal.Open(path, gdal.GA_Update)
    ds.GetRasterBand(1).SetUnitType("ft")
    ds = None
    dem = QgsRasterLayer(path, "block")
    line = layer("LineString", "EPSG:3857", [f"LINESTRING({x0 + k} {y0 + 5 * k}, {x0 + 31 * k} {y0 + 5 * k})"])
    res, _ = run("biruni:lasprofile", {"INPUT": dem, "LINES": line, "STEP": 10, "OUTPUT": "memory:"})
    elev = [f["elevation"] for f in res["OUTPUT"].getFeatures()]
    dist = max(f["distance"] for f in res["OUTPUT"].getFeatures())
    check(all(abs(e - 3.048) < 0.001 for e in elev) and abs(dist - 30) < 0.2,
          f"profile: feet heights in metres, Web Mercator distances on the ground ({elev[:1]}, {dist})")


# ---- L17-10: deliverables ----------------------------------------------------------------------------------------
def deliverables():
    from biruni.algorithms.parcel_bundle import target_crs
    from biruni.algorithms.parcel_description import working_crs

    merc = CRS("EPSG:3857")
    x, y = projected("EPSG:3857", [CAIRO])[0]
    from qgis.core import QgsRectangle

    check(working_crs(merc, CAIRO).authid() == "EPSG:32636" and working_crs(FEET, RIYADH).authid() == "EPSG:32638"
          and working_crs(CRS("EPSG:22992"), CAIRO).authid() == "EPSG:22992",
          "boundaries text: Web Mercator and feet are measured in UTM, a national metre grid stays")
    try:
        got = target_crs(None, merc, *CAIRO, QgsRectangle(x, y, x + 1, y + 1)).authid()
    except TypeError:
        got = target_crs(None, merc, *CAIRO).authid()
    check(got == "EPSG:32636", f"deliverable bundle of a Web Mercator layer outside Saudi Arabia: {got}")
    for name, crs, proj, height in (("Web Mercator", merc, "EPSG:3857", 1.0), ("feet", FEET, FEET_PROJ, FOOT_US)):
        ring = projected(proj)
        parcels = layer("Polygon", "", [ring_wkt(ring)], crs=crs)
        points = layer("Point", "", [f"POINT Z({ring[0][0]} {ring[0][1]} 2000)"], crs=crs)
        out = os.path.join(TMP, f"{name}.xml")
        run("biruni:landxmlexport", {"PARCELS": parcels, "POINTS": points, "OUTPUT": out})
        with open(out, encoding="utf-8") as fh:
            text = fh.read()
        a = float(text.split(' area="')[1].split('"')[0])
        z = float(text.split("<CgPoint ")[1].split(">")[1].split("<")[0].split()[2])
        check(abs(a - TRUE_AREA) < TRUE_AREA * 0.002 and 'epsgCode="32638"' in text and abs(z - 2000 * height) < 0.001,
              f"LandXML from {name}: metres it claims (area {a}, height {z})")
    for name, crs, proj in (("Web Mercator", merc, "EPSG:3857"), ("feet", FEET, FEET_PROJ)):
        parcels = layer("Polygon", "", [ring_wkt(projected(proj))], crs=crs)
        res, _ = run("biruni:parceldescription", {"INPUT": parcels, "OUTPUT": "memory:"})
        f = next(res["OUTPUT"].getFeatures())
        pts = projected("EPSG:32638")
        first = tuple(float(v) for v in f["corners"].split(";")[0].split(":")[1].split(","))
        check(abs(f["area_m2"] - TRUE_AREA) < TRUE_AREA * 0.002 and min(math.dist(first, p) for p in pts) < 0.01,
              f"boundaries text of a {name} layer: area {f['area_m2']}, corners in the system it measured in")


# ---- L24-03, L24-05 -----------------------------------------------------------------------------------------------
def book_and_plan():
    from biruni.map_studio import products
    from biruni.mapbook import render

    d = 0.0002                                                  # about 20 m
    x, y = RIYADH
    sq = layer("Polygon", "EPSG:4326", [ring_wkt([(x, y), (x + d, y), (x + d, y + d), (x, y + d)])])
    sides = [f["length"] for f in products._side_lines(sq).getFeatures()]
    want = sorted(geod.line_length([a[0], b[0]], [a[1], b[1]]) for a, b in (
        ((x, y), (x + d, y)), ((x + d, y), (x + d, y + d)), ((x + d, y + d), (x, y + d)), ((x, y + d), (x, y))))
    check(len(sides) == 4 and all(abs(a - b) < 0.02 for a, b in zip(sorted(sides), want)),
          f"subdivision plan: four sides in ground metres ({sides})")
    utm = layer("Polygon", "EPSG:32638", ["POLYGON((600000 2700000, 600030.456 2700000, 600030.456 2700020, "
                                          "600000 2700020, 600000 2700000))"])
    check(sorted(f["length"] for f in products._side_lines(utm).getFeatures()) == [20.0, 20.0, 30.46, 30.46],
          "subdivision plan in UTM: the planar lengths, unchanged")
    page = types.SimpleNamespace(polygon=lambda: QgsGeometry.fromWkt(ring_wkt(
        [(x, y), (x + 0.0009, y), (x + 0.0009, y + 0.0006), (x, y + 0.0006)])))
    text = render._filter_expression(sq, page, CRS("EPSG:4326"), prj)
    cut = QgsGeometry.fromWkt(text.split("'")[1])
    check(abs(cut.area() - 0.0009 * 0.0006) < 1e-9, "book table: the page's outline keeps its size in degrees")


for title, body in (("datum transformations", transformations), ("basemap", basemap), ("map sheets", sheets),
                    ("ground/grid and calibration", ground_grid_tools), ("moving and joining", moving_tools),
                    ("measuring", measuring_tools), ("deliverables", deliverables),
                    ("book and plan", book_and_plan)):
    section(title, body)

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
