r"""Operations between two systems (redesign R1, E2): the composed routes from Ain el Abd to WGS 84 against
independent references (pyproj two-step, and the Helmert formulas computed here from EPSG's parameters), and that the
engine converts with the stored string when drawing, exporting and processing.

Run:  engine\bin\python-qgis.bat tests\test_crs_operations.py
"""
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

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem as CRS, QgsCoordinateTransform,  # noqa: E402
                       QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
prj = QgsProject.instance()
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_crs_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(title, body):
    print("\n== " + title, flush=True)
    try:
        body()
    except Exception as e:  # noqa: BLE001 - count it and go on
        import traceback

        traceback.print_exc()
        check(False, f"{title}: {type(e).__name__}: {e}")


def convert(src, dst, x, y, context=None):
    p = QgsCoordinateTransform(src, dst, context or QgsCoordinateTransformContext()).transform(QgsPointXY(x, y))
    return p.x(), p.y()


def place_in(crs, lon, lat):
    return convert(CRS("EPSG:4326"), crs, lon, lat)


def point_layer(crs, places, name="layer", add=True):
    lyr = QgsVectorLayer("Point?field=n:string", name, "memory")
    lyr.setCrs(crs)
    feats = []
    for lon, lat in places:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*place_in(crs, lon, lat))))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    if add:
        prj.addMapLayer(lyr)
    return lyr


def saved_layer(crs, places, name="layer"):
    """A point layer in a GeoPackage, so that it comes back with its features when a project is opened."""
    memory = point_layer(crs, places, name, add=False)
    path = os.path.join(TMP, name + "%d.gpkg" % len(os.listdir(TMP)))
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.layerName = name
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsCoordinateTransformContext(), options)
    lyr = QgsVectorLayer(path, name, "ogr")
    if not lyr.crs().authid():
        lyr.setCrs(crs)
    prj.addMapLayer(lyr)
    return lyr


def finish():
    print("\n%d failure(s)" % len(failures))
    for f in failures:
        print("  -", f)
    sys.stdout.flush()
    os._exit(1 if failures else 0)


RIYADH, JEDDAH, DAMMAM, JAZAN = (46.6753, 24.7136), (39.19, 21.49), (50.10, 26.43), (42.55, 16.89)
TABUK, NEOM, KUWAIT = (36.57, 28.38), (35.20, 28.00), (47.98, 29.37)

import sqlite3  # noqa: E402

import processing  # noqa: E402
from osgeo import ogr  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from pyproj import CRS as PCRS, Geod, Transformer  # noqa: E402
from pyproj.transformer import TransformerGroup  # noqa: E402
from qgis.core import (QgsMapRendererSequentialJob, QgsMapSettings, QgsMarkerSymbol, QgsProcessingContext,  # noqa: E402
                       QgsProcessingFeedback, QgsRectangle, QgsSingleSymbolRenderer, QgsVectorFileWriter)
from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

Processing.initialize()
from biruni import proj_grids, regional_crs  # noqa: E402
from biruni.crs import control, operations as ops  # noqa: E402

geod = Geod(ellps="WGS84")
CITIES = (("Riyadh", RIYADH, 38, 11.4), ("Jeddah", JEDDAH, 37, 20.1), ("Dammam", DAMMAM, 39, 26.1),
          ("Jazan", JAZAN, 38, 27.5), ("Tabuk", TABUK, 37, 34.7), ("NEOM coast", NEOM, 36, 38.1))


def ground(dst, a, b):
    """Metres between two positions given in a system, by pyproj and GeographicLib."""
    t = Transformer.from_crs(PCRS(dst.toWkt()).geodetic_crs, "EPSG:4326", always_xy=True)
    if not dst.isGeographic():
        inv = Transformer.from_crs(dst.authid(), PCRS(dst.authid()).geodetic_crs, always_xy=True)
        a, b = inv.transform(*a), inv.transform(*b)
    a, b = t.transform(*a), t.transform(*b)
    return geod.inv(a[0], a[1], b[0], b[1])[2]


def pyproj_step(src, dst, accuracy, place):
    group = TransformerGroup(src, dst, always_xy=True)
    from pyproj.aoi import AreaOfInterest

    group = TransformerGroup(src, dst, always_xy=True, area_of_interest=AreaOfInterest(*place, *place))
    return next(t for t in group.transformers if abs(t.accuracy - accuracy) < 1e-9)


# ---- the formulas, from EPSG's parameters -----------------------------------------------------------------
INTL, GRS80, WGS = (6378388.0, 1 / 297.0), (6378137.0, 1 / 298.257222101), (6378137.0, 1 / 298.257223563)


def helmert_row(code):
    con = sqlite3.connect("file:%s?mode=ro" % regional_crs.proj_db().replace("\\", "/"), uri=True)
    row = con.execute("SELECT tx, ty, tz, rx, ry, rz, scale_difference FROM helmert_transformation "
                      "WHERE auth_name='EPSG' AND code=?", (code,)).fetchone()
    con.close()
    return [v or 0.0 for v in row]


def to_xyz(lon, lat, h, ell):
    a, f = ell
    e2 = f * (2 - f)
    la, lo = math.radians(lat), math.radians(lon)
    n = a / math.sqrt(1 - e2 * math.sin(la) ** 2)
    return ((n + h) * math.cos(la) * math.cos(lo), (n + h) * math.cos(la) * math.sin(lo),
            (n * (1 - e2) + h) * math.sin(la))


def from_xyz(x, y, z, ell):
    a, f = ell
    e2 = f * (2 - f)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - e2))
    for _i in range(8):
        n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        h = p / math.cos(lat) - n
        lat = math.atan2(z, p * (1 - e2 * n / (n + h)))
    return math.degrees(math.atan2(y, x)), math.degrees(lat)


def formulas(lon, lat):
    """Ain el Abd longitude and latitude to WGS 84 by 9362 (translation) then 9383 (position vector, in
    milliarcseconds), heights of 0 in and dropped on the way out, as two 2D operations do."""
    tx, ty, tz = helmert_row("9362")[:3]
    x, y, z = to_xyz(lon, lat, 0, INTL)
    lon, lat = from_xyz(x + tx, y + ty, z + tz, GRS80)
    t1, t2, t3, rx, ry, rz, s = helmert_row("9383")
    rx, ry, rz = (math.radians(v / 1000 / 3600) for v in (rx, ry, rz))
    x, y, z = to_xyz(lon, lat, 0, GRS80)
    k = 1 + s * 1e-6
    return from_xyz(t1 + k * (x - rz * y + ry * z), t2 + k * (rz * x + y - rx * z), t3 + k * (-ry * x + rx * y + z), WGS)


def chain_of(found, key="EPSG:9362+9383"):
    return next((o for o in found if o.key == key), None)


def cities():
    for name, place, zone, expected in CITIES:
        for src_code in (f"EPSG:{20400 + zone}", "EPSG:4204"):
            for dst_code in ("EPSG:4326", f"EPSG:{32600 + zone}"):
                src, dst = CRS(src_code), CRS(dst_code)
                found = ops.candidates(src, dst, [place])
                chain, mtrf = chain_of(found), chain_of(found, "EPSG:8824+8822")
                direct = next((o for o in found if o.key == "EPSG:1111"), None)
                tag = f"{name} {src_code} -> {dst_code}"
                if not (chain and mtrf and direct):
                    check(False, f"{tag}: both routes and EPSG:1111 are listed ({[o.key for o in found]})")
                    continue
                x, y = place_in(src, *place)
                got = ops.transform(chain, src, dst, x, y)
                high = ops.transform(chain, src, dst, x, y, 123.456)
                a = pyproj_step(src_code, "EPSG:9333", 2, place).transform(x, y)
                two = pyproj_step("EPSG:9333", dst_code, 1, place).transform(*a)
                forward = ground(dst, got[:2], two)
                # and back again
                xf = QgsCoordinateTransform(src, dst, QgsCoordinateTransformContext())
                xf.setCoordinateOperation(chain.proj)
                from qgis.core import Qgis, QgsPoint

                p = QgsPoint(two[0], two[1], 0.0)
                q = QgsPoint(two[0], two[1], 123.456)
                q.transform(xf, Qgis.TransformDirection.Reverse, True)
                p.transform(xf, Qgis.TransformDirection.Reverse, True)
                mid = pyproj_step("EPSG:9333", dst_code, 1, place).transform(*two, direction="INVERSE")
                back = pyproj_step(src_code, "EPSG:9333", 2, place).transform(*mid, direction="INVERSE")
                reverse = ground(src, (p.x(), p.y()), back)
                off = math.hypot(*ops.shift(direct, chain, src, dst, place))
                order = [o.key for o in found[:3]]
                check(forward < 0.001 and reverse < 0.001 and abs(high[2] - 123.456) < 1e-6
                      and abs(q.z() - 123.456) < 1e-6 and abs(off - expected) <= 0.5 and chain.accuracy == 3
                      and mtrf.accuracy == 6 and chain.chain and chain.inside
                      and order[:2] == ["EPSG:9362+9383", "EPSG:8824+8822"],
                      f"{tag}: two-step {forward * 1000:.4f} mm / back {reverse * 1000:.4f} mm, Z {high[2]:.6f}, "
                      f"{off:.1f} m from EPSG:1111, order {order}")
                if src_code == "EPSG:4204" and dst_code == "EPSG:4326":
                    hand = formulas(x, y)
                    d = geod.inv(got[0], got[1], *hand)[2]
                    check(d < 0.001, f"{name}: the Helmert formulas with EPSG's numbers agree ({d * 1000:.4f} mm)")


def other_direction():
    src, dst = CRS("EPSG:32638"), CRS("EPSG:20438")
    found = ops.candidates(src, dst, [RIYADH])
    chain = chain_of(found, "EPSG:9383+9362")
    x, y = place_in(src, *RIYADH)
    a = pyproj_step("EPSG:32638", "EPSG:9333", 1, RIYADH).transform(x, y)
    two = pyproj_step("EPSG:9333", "EPSG:20438", 2, RIYADH).transform(*a)
    got = ops.transform(chain, src, dst, x, y)
    check(math.hypot(got[0] - two[0], got[1] - two[1]) < 0.001 and chain.accuracy == 3,
          "a WGS 84 system to Ain el Abd: the same route the other way, to 1 mm")
    check(not [o for o in ops.candidates(CRS("EPSG:4229"), CRS("EPSG:4326"), [(31.2, 30.0)]) if o.chain],
          "Egypt 1907 gets no composed route")
    found = ops.candidates(CRS("EPSG:4204"), CRS("EPSG:4326"), [KUWAIT])
    check(found[0].accuracy == 1 and found[0].inside and not found[0].chain,
          f"Kuwait City: the national 1 m sets stay ahead of the routes ({found[0].key})")
    outside = [o for o in found if o.inside is False]
    check(outside and found[-len(outside):] == outside, "operations made for other places come last")
    grid = next(o for o in ops.candidates(CRS("EPSG:4204"), CRS("EPSG:9333"), [RIYADH]) if o.key == "EPSG:9363")
    check(not grid.available and grid.grids[0]["name"] == "ARAMCO_AAA-KSAGRF_6.tac" and not grid.grids[0]["here"],
          "the grid operation is listed as needing a file that is not here")


def custom():
    """A system with no authority code, as a site's own .prj gives."""
    from qgis.core import Qgis

    wkt = CRS("EPSG:20438").toWkt(Qgis.CrsWktVariant.Wkt2_2019)
    import re

    wkt = re.sub(r",\s*ID\[\"EPSG\",20438\]\]$", "]", wkt.replace('origin",45', 'origin",46.5'))
    wkt = wkt.replace("UTM zone 38N", "site grid")
    site = CRS.fromWkt(wkt)
    check(site.isValid() and not site.authid() and ops.datum_id(site) == ops.AIN_EL_ABD, "a custom Ain el Abd system")
    prj.clear()
    prj.setCrs(CRS("EPSG:32638"))
    lyr = point_layer(site, [RIYADH], "site")
    chain = chain_of(ops.candidates(lyr.crs(), prj.crs(), [RIYADH]))
    ops.pin(prj, chain, lyr.crs(), prj.crs())
    x, y = next(lyr.getFeatures()).geometry().asPoint()
    path = os.path.join(TMP, "custom.qgs")
    prj.write(path)
    prj.clear()
    prj.read(path)
    lyr = next(iter(prj.mapLayers().values()))     # a memory layer comes back empty: the numbers are kept above
    got = convert(lyr.crs(), prj.crs(), x, y, prj.transformContext())
    a = convert(lyr.crs(), CRS("EPSG:9333"), x, y, QgsCoordinateTransformContext())
    two = convert(CRS("EPSG:9333"), prj.crs(), *a)
    check(math.dist(got, two) < 0.001, f"its pinned route survives saving and opening ({math.dist(got, two):.4f} m)")


def engine_uses_it():
    prj.clear()
    prj.setCrs(CRS("EPSG:32638"))
    src, dst = CRS("EPSG:20438"), prj.crs()
    lyr = point_layer(src, [RIYADH], "old plan")
    x, y = next(lyr.getFeatures()).geometry().asPoint()
    before = convert(src, dst, x, y, prj.transformContext())
    chain = chain_of(ops.candidates(src, dst, [RIYADH]))
    want = ops.transform(chain, src, dst, x, y)[:2]
    moved = math.dist(before, want)
    ops.pin(prj, chain, src, dst)
    xf = QgsCoordinateTransform(src, dst, prj.transformContext())
    got = xf.transform(QgsPointXY(x, y))
    check(math.dist((got.x(), got.y()), want) < 1e-6 and xf.coordinateOperation() == chain.proj
          and not xf.fallbackOperationOccurred() and abs(moved - 11.4) < 0.5,
          f"the project's context runs exactly the stored string ({moved:.1f} m from the old one)")

    # drawing: a marker on a 100 m wide map of 1000 pixels
    lyr.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
        {"color": "0,0,0", "outline_style": "no", "size": "3", "name": "square"})))

    def drawn(context):
        settings = QgsMapSettings()
        settings.setLayers([lyr])
        settings.setDestinationCrs(dst)
        settings.setTransformContext(context)
        settings.setOutputSize(QSize(1000, 1000))
        settings.setBackgroundColor(QColor("white"))
        settings.setExtent(QgsRectangle(want[0] - 50, want[1] - 50, want[0] + 50, want[1] + 50))
        job = QgsMapRendererSequentialJob(settings)
        job.start()
        job.waitForFinished()
        image = job.renderedImage()
        dark = [(i, j) for i in range(0, 1000, 2) for j in range(0, 1000, 2) if QColor(image.pixel(i, j)).red() < 80]
        cx, cy = sum(p[0] for p in dark) / len(dark), sum(p[1] for p in dark) / len(dark)
        e = settings.visibleExtent()
        scale = e.width() / 1000
        return e.xMinimum() + cx * scale, e.yMaximum() - cy * scale

    new, old = drawn(prj.transformContext()), drawn(QgsCoordinateTransformContext())
    check(math.dist(new, want) < 0.5 and math.dist(old, before) < 0.5,
          f"the map draws the point where the stored route puts it ({math.dist(new, want):.2f} m)")

    # export: what Save As does
    path = os.path.join(TMP, "out.gpkg")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.ct = QgsCoordinateTransform(src, dst, prj.transformContext())
    QgsVectorFileWriter.writeAsVectorFormatV3(lyr, path, prj.transformContext(), options)
    ds = ogr.Open(path)
    feature = next(iter(ds.GetLayer(0)))
    g = feature.GetGeometryRef()
    check(math.dist((g.GetX(), g.GetY()), want) < 0.001, "an export holds the stored route's numbers")
    feature = g = ds = None

    # Processing, with the project's context
    context = QgsProcessingContext()
    context.setProject(prj)
    res = processing.run("native:reprojectlayer", {"INPUT": lyr, "TARGET_CRS": dst, "OUTPUT": "memory:"},
                         context=context, feedback=QgsProcessingFeedback())
    p = next(res["OUTPUT"].getFeatures()).geometry().asPoint()
    check(math.dist((p.x(), p.y()), want) < 0.001, "a Processing reprojection uses the stored route")
    check(abs(x - next(lyr.getFeatures()).geometry().asPoint().x()) == 0, "the layer's own numbers never changed")


def small():
    check(ops.accuracy_text(chain_of(ops.candidates(CRS("EPSG:4204"), CRS("EPSG:4326"), [RIYADH])))
          .startswith("about 3 m (2 m + 1 m"), "the route's accuracy says it is a sum of EPSG's")
    check(ops.compose("+proj=pipeline +ellps=WGS84 +step +proj=noop", "+proj=noop") == "",
          "a pipeline with settings of its own is not joined")
    text = " ".join(t for e in regional_crs.CATALOG for t in e["transforms"] if e["id"] == "sa-ain-el-abd")
    check("11-38 m" in text, "the catalogue says 11-38 m for the Ain el Abd sets")
    with open(os.path.join(os.path.dirname(proj_grids.__file__), "algorithms", "guess_crs.py"),
              encoding="utf-8") as f:
        source = f.read()
    check("Download shift" not in source, "the guess tool names no tool that does not exist")
    src, dst = CRS("EPSG:4204"), CRS("EPSG:4326")
    found = ops.candidates(src, dst, [RIYADH])
    known = ops.transform(chain_of(found), src, dst, *RIYADH)[:2]
    scores = control.check([control.ControlPoint("a", RIYADH, known)], src, dst, found)
    direct = next(s for s in scores if s.operation.key == "EPSG:1111")
    check(scores[0].operation.key == "EPSG:9362+9383" and scores[0].rms < 0.01 and abs(direct.rms - 11.4) < 0.5,
          f"a control point made by the route scores {scores[0].rms:.4f} m for it and {direct.rms:.1f} m for 1111")


section("six cities against pyproj and the formulas", cities)
section("other directions and places", other_direction)
section("a custom system", custom)
section("the engine converts with the stored string", engine_uses_it)
section("details", small)
finish()
