"""Where heights enter and leave (redesign R1, E3): receiver and phone labels, exports, "Convert heights", the EGM96
choice of the GNSS quality tool, the base height of post-processing, photos and the elevation download's label.
Stored numbers stay as they are.

Run:  PYTHONUTF8=1 QT_QPA_PLATFORM=offscreen engine/bin/python-qgis.bat tests/test_heights_io.py
"""
import datetime as dt
import os
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_NO_LIVE"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
CFG = tempfile.mkdtemp(prefix="biruni_cfg_hio_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CFG
TMP = tempfile.mkdtemp(prefix="biruni_hio_")

from osgeo import gdal  # noqa: E402
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPoint, QgsPointXY, QgsProcessingFeedback, QgsProject, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni import proj_grids  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import gnss_quality as gq  # noqa: E402
from biruni.crs import heights  # noqa: E402
from biruni.gnsspp import dialog as gd  # noqa: E402
from biruni.gps import export, recorder  # noqa: E402
from biruni.gps.browser import fix_from_json  # noqa: E402
from biruni.gps.nmea import NmeaParser, make_sentences  # noqa: E402
from biruni.tables_ui import aliases  # noqa: E402

PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.said = []

    def pushWarning(self, text):  # noqa: N802
        self.said.append(text)

    def pushInfo(self, text):  # noqa: N802
        self.said.append(text)


def gga(lat_text, lon_text, alt, sep, second=1):
    body = f"GPGGA,0900{second:02d}.00,{lat_text},N,{lon_text},E,4,12,0.8,{alt},M,{sep},M,,"
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return f"${body}*{cs:02X}\r\n"


def phone_fix(second, alt=55.5):
    return fix_from_json({"lat": 30.05 + second * 1e-4, "lon": 31.24, "alt": alt, "acc": 4,
                          "t": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=second)).timestamp() * 1000})


def layer_of(uri, rows):
    """rows: (geometry, attributes)"""
    lyr = QgsVectorLayer(uri, "in", "memory")
    for geom, attrs in rows:
        f = QgsFeature(lyr.fields())
        f.setGeometry(geom)
        f.setAttributes(attrs)
        lyr.dataProvider().addFeature(f)
    lyr.updateExtents()
    return lyr


try:
    check(heights.ensure_bundled(), "the bundled grid is installed in the test profile")
    n_cairo = heights.undulation(30.0444, 31.2357)

    # ---- NMEA: the separation is read, the altitude is not touched ----
    parser = NmeaParser()
    fixes = parser.feed(gga("3002.6640", "03114.1420", "23.4", "15.4")
                        + gga("3002.6640", "03114.1420", "23.4", "", 2))
    fixes += parser.flush()
    check([(f.alt, f.geoid_sep) for f in fixes] == [(23.4, 15.4), (23.4, None)],
          f"GGA separation read, alt unchanged {[(f.alt, f.geoid_sep) for f in fixes]}")
    made = NmeaParser()
    made_fix = (made.feed(make_sentences(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), 30, 31, alt=10))
                + made.flush())[0]
    check(recorder.height_ref(made_fix) == heights.AS_GIVEN, "a separation of 0.0 names no geoid")
    check(recorder.height_ref(fixes[0]) == heights.RECEIVER and recorder.height_ref(phone_fix(0)) == heights.PHONE,
          "receiver and phone heights are told apart")

    # ---- the recorder stores the numbers as they came and labels them ----
    prj = QgsProject.instance()
    prj.clear()
    rec = recorder.TrackRecorder()
    rec.start("phone", "browser")
    check(rec.add(phone_fix(1)) and rec.add(phone_fix(20, 57.0)), "two phone fixes recorded")
    points = rec.layers["points"]
    rows = [(f["alt"], f["alt_ref"]) for f in points.getFeatures()]
    check(rows == [(55.5, "phone"), (57.0, "phone")], f"phone numbers as sent {rows}")
    alias = points.attributeAlias(points.fields().indexOf("alt"))
    check("uncertain" in alias and heights.kind_of(points)[0] == heights.PHONE, f"labelled: {alias}")
    live = fix_from_json({"lat": 30.06, "lon": 31.25, "alt": 58.0, "acc": 4,
                          "t": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=40)).timestamp() * 1000})
    check(rec.add(live), "third fix")
    rec.stop()

    # exports: the same numbers, and the file says what they are
    tracks, _skipped = export.extract_layer_tracks(rec.layers["tracks"], prj=prj)
    gpx = os.path.join(TMP, "a.gpx")
    export.write_gpx(tracks, gpx)
    root = ET.parse(gpx).getroot()
    ns = "{http://www.topografix.com/GPX/1/1}"
    desc = root.findtext(f"{ns}metadata/{ns}desc") or ""
    check([e.text for e in root.iter(ns + "ele")] == ["55.50", "57.00", "58.00"] and "Phone height" in desc
          and root[0].tag == ns + "metadata", f"GPX: numbers unchanged, reference stated: {desc}")
    kml = os.path.join(TMP, "a.kml")
    export.write_kml(tracks, kml)
    said = ET.parse(kml).getroot().findtext(".//{http://www.opengis.net/kml/2.2}description") or ""
    check("Phone height" in said, f"KML states it: {said}")
    plain = layer_of("PointZ?crs=EPSG:9707&field=ele:double", [(QgsGeometry(QgsPoint(31, 30, 100)), [42.0])])
    note = export.extract_layer_tracks(plain)[0][0]["heights"]
    check("does not say" in note, f"a number in a column is not taken for the system's Z: {note}")

    # a mixed layer says so; a layer made before the new columns keeps its schema and takes the fix
    rec.start("receiver", "serial")
    receiver = fixes[0]
    receiver.time = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=1)
    check(rec.add(receiver), "a receiver fix")
    got = [(f["alt"], f["geoid_sep"]) for f in rec.layers["points"].getFeatures() if f["alt_ref"] == "receiver"]
    check(got == [(23.4, 15.4)] and heights.kind_of(points)[1].startswith("Height reference differs"),
          f"stored {got}; the layer says it is mixed")
    rec.stop()
    old = QgsVectorLayer("Point?crs=EPSG:4326&field=track_id:string&field=alt:double", "old", "memory")
    rec.start("old", "serial")
    rec.layers = {"points": old, "tracks": rec.layers["tracks"]}
    late = phone_fix(5, 12.0)
    check(rec.add(late) and [f["alt"] for f in old.getFeatures()] == [12.0] and old.fields().count() == 2,
          "an older points layer keeps its columns")
    rec.track_id = None

    # aliases of the field photos and the GPS layer
    photos = QgsVectorLayer("Point?crs=EPSG:4326&field=photo_id:integer&field=altitude:double", "field_photos",
                            "memory")
    aliases.apply(photos)
    check("uncertain" in photos.attributeAlias(1) and heights.kind_of(photos)[0] == heights.PHONE,
          f"phone photo column: {photos.attributeAlias(1)}")

    # the live panel names what the shown number is
    from types import SimpleNamespace

    from biruni.tracking import TrackingDock
    from qgis.PyQt.QtWidgets import QLabel

    panel = SimpleNamespace(keys={"alt": QLabel()}, values={"alt": QLabel()})
    seen_labels = []
    for fix in (phone_fix(0), receiver, made_fix):
        TrackingDock._label_altitude(panel, fix)
        seen_labels.append(panel.keys["alt"].text())
    check(seen_labels == ["Phone height", "Height above sea level", "Altitude"], f"panel labels {seen_labels}")
    TrackingDock._label_altitude(panel, receiver)
    check("+15.4" in panel.values["alt"].toolTip(), "the panel shows the separation")

    # ---- Convert heights ----
    pts = layer_of("PointZ?crs=EPSG:4326&field=name:string&field=h:double", [
        (QgsGeometry(QgsPoint(31.2357, 30.0444, 100.0)), ["Cairo", 200.0]),
        (QgsGeometry(QgsPoint(50.0888, 26.4207, 100.0)), ["Dammam", None])])
    prj.addMapLayer(pts)
    before = [(f.geometry().asWkt(8), f["h"]) for f in pts.getFeatures()]
    n_dam = heights.undulation(26.4207, 50.0888)
    fb = Feedback()
    res = processing.run("biruni:convertheights", {"INPUT": pts, "FIELD": "h", "FROM": 0, "TO": 1,
                                                   "OUTPUT": "memory:"}, feedback=fb)
    out = {f["name"]: (f["h"], f["h_egm96"], f["height_ref"]) for f in res["OUTPUT"].getFeatures()}
    check(abs(out["Cairo"][1] - (200.0 - n_cairo)) < 1e-6 and out["Cairo"][0] == 200.0
          and out["Cairo"][2] == "egm96", f"field: H = h - N = {out['Cairo']}")
    check(out["Dammam"][1] in (None,) or str(out["Dammam"][1]) == "NULL", "no number in, none out")
    res = processing.run("biruni:convertheights", {"INPUT": pts, "FROM": 1, "TO": 0, "OUTPUT_AS": 1,
                                                   "OUTPUT": "memory:"})
    z = {f["name"]: f.geometry().constGet().z() for f in res["OUTPUT"].getFeatures()}
    check(abs(z["Cairo"] - (100 + n_cairo)) < 1e-6 and abs(z["Dammam"] - (100 + n_dam)) < 1e-6,
          f"Z of a new layer: h = H + N {z}")
    check([(f.geometry().asWkt(8), f["h"]) for f in pts.getFeatures()] == before and pts.fields().names() ==
          ["name", "h"], "the input is unchanged")
    res = processing.run("biruni:convertheights", {"INPUT": pts, "FIELD": "h", "FROM": 0, "TO": 1, "OUTPUT_AS": 1,
                                                   "OUTPUT": "memory:"})
    z = [f.geometry().constGet().z() for f in res["OUTPUT"].getFeatures()]
    check(abs(z[0] - (200 - n_cairo)) < 1e-6 and z[1] != z[1], f"a field written into Z; no number gives no Z {z}")

    line = layer_of("LineStringZ?crs=EPSG:32636", [
        (QgsGeometry.fromWkt("LineStringZ (329899 3325016 10, 339899 3325016 20)"), [])])
    res = processing.run("biruni:convertheights", {"INPUT": line, "FROM": 0, "TO": 1, "OUTPUT_AS": 1,
                                                   "OUTPUT": "memory:"})
    verts = list(next(res["OUTPUT"].getFeatures()).geometry().vertices())
    steps = [10 - verts[0].z(), 20 - verts[1].z()]
    check(all(15 < s < 16 for s in steps) and abs(steps[0] - steps[1]) > 0.001 and verts[0].x() == 329899,
          f"each vertex of a projected line by its own place {steps}")

    sea = layer_of("PointZ?crs=EPSG:9707", [(QgsGeometry(QgsPoint(31.2357, 30.0444, 100.0)), [])])
    res = processing.run("biruni:convertheights", {"INPUT": sea, "FROM": 1, "TO": 0, "OUTPUT_AS": 1,
                                                   "OUTPUT": "memory:"})
    check(res["OUTPUT"].crs().authid() == "EPSG:4326", f"the new Z is not labelled EGM96 ({res['OUTPUT'].crs().authid()})")
    for params, why in (({"FROM": 1, "TO": 1}, "same reference"), ({"FROM": 0, "TO": 2}, "no EGM2008 offline")):
        try:
            processing.run("biruni:convertheights", dict(params, INPUT=pts, OUTPUT="memory:"))
            ran = True
        except Exception:  # noqa: BLE001
            ran = False
        check(not ran or (why == "no EGM2008 offline" and proj_grids.installed_grids().get(gq.EGM2008_GRID)), why)

    # ---- GNSS quality: EGM96 is a new last choice; the old ones keep their numbers ----
    check((gq.GEOID_EGM2008, gq.GEOID_CUSTOM, gq.GEOID_NONE, gq.GEOID_EGM96) == (0, 1, 2, 3), "enum values kept")
    survey = layer_of("Point?crs=EPSG:4326&field=hrms:double&field=height:double",
                      [(QgsGeometry.fromPointXY(QgsPointXY(31.2357, 30.0444)), [0.01, 114.5])])
    fb = Feedback()
    res = processing.run("biruni:gnssquality", {"INPUT": survey, "GEOID_MODE": gq.GEOID_EGM96, "MIN_FIX": 0,
                                                "OUTPUT": "memory:"}, feedback=fb)
    row = next(res["OUTPUT"].getFeatures())
    check("EGM96" in res["GEOID_USED"] and abs(row["ortho_h"] - (114.5 - n_cairo)) < 1e-6
          and any("1 m" in s for s in fb.said), f"offline with EGM96: H = {row['ortho_h']:.3f} ({res['GEOID_USED']})")
    if not proj_grids.installed_grids().get(gq.EGM2008_GRID):
        fb = Feedback()
        res = processing.run("biruni:gnssquality", {"INPUT": survey, "OUTPUT": "memory:"}, feedback=fb)
        check(res["GEOID_USED"] is None and any("EGM96" in s for s in fb.said),
              "the default stays EGM2008: no silent swap, EGM96 is only suggested")

    # ---- post-processing: a base above sea level works offline, and says how good ----
    n = gd.geoid_separation(30.0444, 31.2357, offline=True)
    if not proj_grids.installed_grids().get(gq.EGM2008_GRID):
        check(abs(n - n_cairo) < 1e-9 and n.model == heights.EGM96, f"offline base height from EGM96 ({n})")
        check("1 m" in gd.base_height_note(float(n), n.model), "the result says 'about 1 m'")
        result = {"ok": True, "lat": 30.0444, "lon": 31.2357, "alt": 90.0, "r68": 0.1, "r95": 0.2,
                  "base_geoid_n": float(n), "base_geoid_model": n.model}
        prj.clear()
        stored, _ = gd.add_result_point(result, name="p")
        row = next(stored.getFeatures())
        check(row["ellipsoidal_height"] == 90.0 and "EGM96" in str(row["warnings"]),
              "the stored point carries the warning")

    # ---- photos: the number as the camera wrote it, labelled ----
    from PIL import Image

    folder = os.path.join(TMP, "photos")
    os.makedirs(folder)
    img = Image.new("RGB", (8, 8))
    exif = img.getexif()
    exif[0x8825] = {1: "N", 2: (30.0, 2.0, 40.0), 3: "E", 4: (31.0, 14.0, 8.0), 5: 0, 6: 77.0}
    img.save(os.path.join(folder, "a.jpg"), exif=exif)
    from qgis.core import QgsProcessingContext

    context = QgsProcessingContext()
    context.setProject(prj)
    alg = QgsApplication.processingRegistry().createAlgorithmById("biruni:photostopoints")
    res, ok = alg.run({"FOLDER": folder, "OUTPUT": "memory:"}, context, QgsProcessingFeedback())
    lyr = context.getMapLayer(res["OUTPUT"])
    i = lyr.fields().indexOf("altitude_m")
    check(ok and next(lyr.getFeatures())["altitude_m"] == 77.0 and "uncertain" in lyr.attributeAlias(i),
          f"photo height unchanged and labelled: {lyr.attributeAlias(i)}")

    # ---- elevation rasters carry their reference ----
    dem = os.path.join(TMP, "dem.tif")
    ds = gdal.GetDriverByName("GTiff").Create(dem, 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform([31.0, 0.01, 0, 30.1, 0, -0.01])
    ds.GetRasterBand(1).Fill(12.0)
    ds = None
    from qgis.core import QgsRasterLayer

    check(heights.kind_of(QgsRasterLayer(dem, "d"))[0] == heights.AS_GIVEN, "an unknown raster: as given")
    heights.mark_raster(dem, heights.EGM2008)
    check(heights.kind_of(QgsRasterLayer(dem, "d"))[0] == heights.EGM2008, "the mark is read back from the file")
    ds = gdal.Open(dem)
    check(float(ds.GetRasterBand(1).ReadAsArray()[0][0]) == 12.0, "values unchanged")
    ds = None
    with open(os.path.join(HERE, "..", "app", "plugins", "biruni", "algorithms", "open_data.py"),
              encoding="utf-8") as f:
        source = f.read()
    check("heights.mark_raster(out, heights.EGM2008)" in source, "the elevation download marks its output")
finally:
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(TMP, ignore_errors=True)
    shutil.rmtree(CFG, ignore_errors=True)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"))
sys.exit(1 if failures else 0)
