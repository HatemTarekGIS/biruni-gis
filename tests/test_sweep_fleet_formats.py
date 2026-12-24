r"""Fleet days and roads, national formats, GPS recording and export, GNSS files, the local certificate.

Run:  engine\bin\python-qgis.bat tests\test_sweep_fleet_formats.py
"""
import datetime as dt
import gzip
import http.client
import io
import json
import math
import os
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("BIRUNI_PLUGINS") or os.path.join(HERE, "..", "app", "plugins"))
sys.path.append(os.path.join(HERE, "..", "app", "python"))

from osgeo import ogr  # noqa: E402
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsProject, QgsVectorLayer, QgsFeature  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni.fleet import report, roadgraph, roadmatch, roads_part, rules_dialog, trips  # noqa: E402
from biruni.formats import cadastral_xml, catastro_gml, common, ncz  # noqa: E402
from biruni.gps import browser, export, recorder  # noqa: E402
from biruni.gps.nmea import Fix  # noqa: E402
from biruni.gnsspp import products, rawlog  # noqa: E402

FAILS = []
TMP = tempfile.mkdtemp(prefix="biruni_sweep_")


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def part(fn):
    try:
        fn()
    except Exception:  # noqa: BLE001 - one area must not hide the others
        traceback.print_exc()
        check(False, fn.__name__ + " raised")


def summer_time():
    # the reference is the C library's own local time, date by date
    for day in ((2026, 1, 15), (2026, 7, 10)):
        want = int(time.mktime(day + (0, 0, 0, 0, 0, -1)) * 1000)
        lo = trips.day_bounds("%04d-%02d-%02d" % day)[0]
        check(lo == want, f"D4: the day {day} starts at local midnight of its own date ({(lo - want) / 3600000} h off)")
        noon = want + 12 * 3600 * 1000
        text = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(noon / 1000))
        check(report.clock(noon) == text, f"D4: report clock of {day}: {report.clock(noon)} == {text}")


def grown_trip():
    def trip(n):
        return {"t0": 1000, "segments": [{"kind": "rec", "coords": [(31.0 + i * 0.001, 30.0) for i in range(n)],
                                           "ts": [1000 + i for i in range(n)], "acc": [5] * n, "cnt": [1] * n}]}

    class Dock:
        folder = ""

    p = roads_part.Part(Dock())
    short, long_ = trip(3), trip(20)
    entry = {"t0": 1000, "summary": {"road_m": 1000.0, "straight_m": 900.0, "share": 1.0, "grade": "road"}, "parts": []}
    p._remember("d", 1000, dict(entry, key=roadmatch.trip_key(short)))
    check(p._entry("d", short) is not None, "D5: the match of an unchanged trip is used")
    check(p._entry("d", long_) is None and ("d", 1000) not in p.matches, "D5: a trip that grew is not shown with the old match")


def long_road():
    def way(i, pts):
        return {"type": "way", "id": i, "tags": {"highway": "primary"}, "nodes": list(range(i * 10, i * 10 + len(pts))),
                "geometry": [{"lat": a, "lon": b} for a, b in pts]}

    els = [way(1, [(30.0, 31.0), (30.001, 31.001)]), way(2, [(29.0, 30.0), (31.0, 32.0)])]
    fn = next(getattr(roadgraph, n) for n in ("parse_overpass",) if hasattr(roadgraph, n))
    ways = fn(json.dumps({"elements": els}).encode(), (29.99, 30.99, 30.01, 31.01))
    check([w[0] for w in ways] == [1], "D10: a long road with no vertex in the box does not reject the other roads")


def outlines():
    ring = ("<entity_spatial><spatials_elements><spatial_element><ordinates>"
            + "".join(f"<ordinate><x>{x}</x><y>{y}</y></ordinate>" for x, y in ((0, 0), (0, 10), (10, 10), (0, 0)))
            + "</ordinates></spatial_element></spatials_elements></entity_spatial>")
    xml = ("<extract_cadastral_plan_territory><cadastral_blocks><cadastral_block><cadastral_number>77:01</cadastral_number>"
           "<record_data><base_data><land_records><land_record><object><common_data><cad_number>77:01:5</cad_number>"
           f"</common_data></object><contours_location><contours><contour>{ring}</contour></contours></contours_location>"
           f"</land_record></land_records></base_data></record_data><spatial_data>{ring}</spatial_data>"
           f"<zones_and_territories_boundaries><zones_and_territories_record>{ring}</zones_and_territories_record>"
           "</zones_and_territories_boundaries></cadastral_block></cadastral_blocks></extract_cadastral_plan_territory>")
    path = os.path.join(TMP, "kpt.xml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    d = cadastral_xml.read(path)
    got = [a["cad_number"] for _w, a in d.layers[("parcels", "polygon")].features]
    check(got == ["77:01:5"], f"D6: only the plot is a parcel ({got})")
    other = d.layers.get(("other_outlines", "polygon"))
    check(other is not None and len(other) == 2, "D6: the quarter's own and the zone's outlines are kept apart")


def curved():
    lyr = QgsVectorLayer("CurvePolygon?crs=EPSG:4326", "curved", "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt("CurvePolygon(CompoundCurve(CircularString(31 30, 31.01 30.01, 31.02 30), (31.02 30, 31 30)))"))
    lyr.dataProvider().addFeatures([f])
    wkt = rules_dialog.area_wkt(lyr)
    check(bool(wkt) and QgsGeometry.fromWkt(wkt).area() > 0.0001, "D9: a curved parcel layer gives an alert area")


def gnss_files():
    packed = gzip.compress(b"# header\n" + b"Raw,1,2,3\n" * 500)
    try:
        rawlog.parse_bytes(packed[:len(packed) // 2])
        check(False, "D11: a cut-off .gz log is refused")
    except rawlog.RawLogError:
        check(True, "D11: a cut-off .gz log is refused as a damaged log")

    class Answer(io.BytesIO):
        length = 0

        def read(self, n=-1):
            raise http.client.IncompleteRead(b"x")

    class Short(io.BytesIO):
        length = 5000

    for opener, what in ((lambda *a, **k: Answer(), "raised"), (lambda *a, **k: Short(b"y" * 100), "silent")):
        try:
            products._download("https://example.invalid/a", os.path.join(TMP, "dl_" + what), opener)
            check(False, f"D11: an interrupted download ({what}) is refused")
        except products.ProductError as e:
            check("interrupted" in str(e) and not os.path.exists(os.path.join(TMP, "dl_" + what)),
                  f"D11: an interrupted download ({what}) is refused and leaves no file")


def field_types():
    ds = common.Dataset("t")
    lyr = ds.layer("a", "line")
    lyr.add("LINESTRING (0 0, 1 1)", n=None, m=1, s="x")
    lyr.add("MULTILINESTRING ((0 0, 1 1), (2 2, 3 3))", n=5, m=2.5, s=None)
    path = os.path.join(TMP, "t.gpkg")
    common.write_gpkg(ds, path, "EPSG:32637")
    src = ogr.Open(path)
    out = src.GetLayer(0)
    defn = out.GetLayerDefn()
    types = {defn.GetFieldDefn(i).GetName(): defn.GetFieldDefn(i).GetTypeName() for i in range(defn.GetFieldCount())}
    check(types.get("n", "").startswith("Integer") and types.get("m") == "Real" and types.get("s") == "String",
          f"D12: a first empty value does not decide the type ({types})")
    check(ogr.GT_Flatten(out.GetGeomType()) == ogr.wkbMultiLineString, "D12: multi-part lines go into a multi-line layer")


def arcs():
    pts = ncz._arc_points(0, 0, 10, 0.0, 1e4)
    check(len(pts) <= 75, f"D13: a damaged angle draws at most one turn ({len(pts)} points)")
    half = ncz._arc_points(0, 0, 10, 0.0, math.pi)
    check(abs(half[-1][0] + 10) < 1e-6 and len(half) >= 37, "D13: a half circle is unchanged")


def gml_ids():
    ring = [(440000, 4470000), (440100, 4470000), (440100, 4470100)]
    path = os.path.join(TMP, "p.gml")
    catastro_gml.write(path, [{"id": v, "polygons": [[ring]]} for v in ("قطعة 1", "قطعة 2", "NULL", "NULL", "a b")], 25830)
    check(catastro_gml.validate(path) == [], f"D14: valid ids from Arabic, spaces and repeats ({catastro_gml.validate(path)})")
    from lxml import etree

    ids = [e.get("{%s}id" % catastro_gml.NS["gml"]) for e in etree.parse(path).iter()]
    ids = [v for v in ids if v]
    check(len(ids) == len(set(ids)) and all(" " not in v and v.isascii() for v in ids), "D14: gml:id is plain and unique")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    check("<localId>قطعة 1</localId>" in text, "D14: localId keeps the parcel's own identifier")
    bad = text.replace('gml:id="ES.LOCAL.CP.a_b"', 'gml:id="ES.LOCAL.CP.a b"')
    with open(path, "w", encoding="utf-8") as f:
        f.write(bad)
    check(any("gml:id" in p for p in catastro_gml.validate(path)), "D14: validate() reports an id with a space")


def line_times():
    lyr = QgsVectorLayer("LineString?crs=EPSG:4326&field=time:string", "l", "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt("LINESTRING (31 30, 31.01 30, 31.02 30)"))
    f.setAttribute("time", "2026-07-10T08:00:00Z")
    lyr.dataProvider().addFeatures([f])
    fn = next(getattr(export, n) for n in ("extract_layer_tracks",)
              if hasattr(export, n))
    tracks, _skipped = fn(lyr)
    times = [p[0] for p in tracks[0]["points"]]
    check(times[0] is not None and times[1:] == [None, None], f"D15: one time field is the start, not every vertex ({times})")


def certificate():
    folder = os.path.join(TMP, "cert")
    cert, key = browser.ensure_certificate(folder, ["127.0.0.1"])
    first = open(cert, "rb").read()
    browser.ensure_certificate(folder, ["127.0.0.1"])
    check(open(cert, "rb").read() == first, "D16: a valid certificate is kept")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization

    old = x509.load_pem_x509_certificate(first)
    pk = serialization.load_pem_private_key(open(key, "rb").read(), None)
    now = dt.datetime.now(dt.timezone.utc)
    past = (x509.CertificateBuilder().subject_name(old.subject).issuer_name(old.issuer).public_key(pk.public_key())
            .serial_number(1).not_valid_before(now - dt.timedelta(days=900))
            .not_valid_after(now - dt.timedelta(days=2)).sign(pk, hashes.SHA256()))
    with open(cert, "wb") as f:
        f.write(past.public_bytes(serialization.Encoding.PEM))
    browser.ensure_certificate(folder, ["127.0.0.1"])
    new = x509.load_pem_x509_certificate(open(cert, "rb").read())
    end = getattr(new, "not_valid_after_utc", None) or new.not_valid_after.replace(tzinfo=dt.timezone.utc)
    check(end > now, "D16: an expired certificate is made again")


def fix(t, k):
    return Fix(time=t, lat=30.0 + k * 0.001, lon=31.0, hdop=1.0, quality=1, sentences={"browser"})


def clock_ahead():
    QgsProject.instance().clear()
    phone = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)        # the PC clock is one hour ahead
    rec = recorder.TrackRecorder()
    heard = getattr(rec, "heard", lambda f: None)
    stale = fix(phone - dt.timedelta(minutes=10), 0)
    rec.start("t", "bridge")
    for k in range(5):
        live = fix(phone + dt.timedelta(seconds=k * 5), k + 1)
        heard(live)
        rec.add(live)
    check(len(rec.points) == 5, f"D7: a fast PC clock does not drop every position ({len(rec.points)} of 5)")
    check(rec.add(stale) is False, "D7: a position queued from before Start is still refused")


def saved_project():
    QgsProject.instance().clear()
    folder = os.path.join(TMP, "plain project")
    os.makedirs(folder)
    QgsProject.instance().setFileName(os.path.join(folder, "my.qgz"))
    QgsProject.instance().write()
    rec = recorder.TrackRecorder()
    rec.start("t", "bridge")
    t = dt.datetime.now(dt.timezone.utc)
    for k in range(4):
        rec.add(fix(t + dt.timedelta(seconds=20 * k), k))
    rec.stop()
    gpkg = os.path.join(folder, "my - GPS.gpkg")
    src = ogr.Open(gpkg) if os.path.exists(gpkg) else None
    check(src is not None and src.GetLayerByName("gps_points").GetFeatureCount() == 4
          and src.GetLayerByName("gps_tracks").GetFeatureCount() == 1, "D8: a saved plain project records to a file")
    check(getattr(rec, "temporary", True) is False, "D8: and does not call it temporary")
    QgsProject.instance().clear()
    rec = recorder.TrackRecorder()
    rec.start("t", "bridge")
    check(getattr(rec, "temporary", False) is True, "D8: an unsaved map says its tracks are temporary")
    rec.stop()
    QgsProject.instance().clear()


for p_ in (summer_time, grown_trip, long_road, outlines, curved, gnss_files, field_types, arcs, gml_ids, line_times,
           certificate, clock_ahead, saved_project):
    part(p_)
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
