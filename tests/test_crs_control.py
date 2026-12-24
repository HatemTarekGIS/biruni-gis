r"""Control points known in two systems (redesign R1): each operation's miss against references made by pyproj, the
root mean square of several points, and keeping the points in the project.

Run:  engine\bin\python-qgis.bat tests\test_crs_control.py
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
TABUK, NEOM, KUWAIT = (36.57, 28.38), (34.80, 28.10), (47.98, 29.37)

from pyproj.aoi import AreaOfInterest  # noqa: E402
from pyproj.transformer import TransformerGroup  # noqa: E402

from biruni.crs import control, operations as ops  # noqa: E402

SRC, DST = CRS("EPSG:20438"), CRS("EPSG:32638")
PLACES = (RIYADH, (46.80, 24.60), (46.50, 24.90))


def step(a, b, accuracy, place):
    group = TransformerGroup(a, b, always_xy=True, area_of_interest=AreaOfInterest(*place, *place))
    return next(t for t in group.transformers if abs(t.accuracy - accuracy) < 1e-9)


def surveyed():
    """Points whose known position is the two published steps through KSA-GRF17, computed by pyproj."""
    out = []
    for i, place in enumerate(PLACES):
        x, y = place_in(SRC, *place)
        a = step("EPSG:20438", "EPSG:9333", 2, place).transform(x, y)
        out.append(control.ControlPoint(f"BM{i + 1}", (x, y), tuple(step("EPSG:9333", "EPSG:32638", 1, place)
                                                                      .transform(*a))))
    return out


def scores():
    points = surveyed()
    found = ops.candidates(SRC, DST, [RIYADH])
    result = control.check(points, SRC, DST, found)
    best, direct = result[0], next(s for s in result if s.operation.key == "EPSG:1111")
    check(best.operation.key == "EPSG:9362+9383" and best.rms < 0.01 and len(best.misses) == 3,
          f"the route the points were made with is first, rms {best.rms:.4f} m")
    check(abs(direct.rms - 11.4) < 0.5 and all(math.hypot(*m) > 10 for m in direct.misses),
          f"EPSG:1111 misses by {direct.rms:.1f} m")
    check([s.rms for s in result] == sorted(s.rms for s in result), "best first")
    check("EPSG:9363" not in [s.operation.key for s in result], "an operation without its grid has no score")
    east, north = direct.misses[0]
    moved = ops.shift(best.operation, direct.operation, SRC, DST, RIYADH)
    check(math.dist((east, north), moved) < 0.01, "a miss points from the known position to where the operation puts it")
    check(control.check([], SRC, DST, found) == [], "no points, no scores")


def kept():
    prj.clear()
    check(control.load(prj) == [], "an empty project has none")
    prj.setDirty(False)
    control.save(prj, [])
    check(not prj.isDirty(), "saving none into a project without any changes nothing")
    control.save(prj, [control.ControlPoint("نقطة ١", (1.5, 2), (3, 4))])
    path = os.path.join(TMP, "control.qgs")
    prj.write(path)
    prj.clear()
    prj.read(path)
    loaded = control.load(prj)
    check(len(loaded) == 1 and loaded[0].name == "نقطة ١" and loaded[0].source == (1.5, 2.0)
          and loaded[0].known == (3.0, 4.0), "kept in the project, with an Arabic name")
    prj.writeEntry("Biruni", "crs/control", '[{"name": "x"}, 5, {"name": "y", "source": [1, 2], "known": [3, 4]}]')
    check([p.name for p in control.load(prj)] == ["y"], "a damaged entry loses only what is damaged")


section("scores", scores)
section("kept in the project", kept)
finish()
