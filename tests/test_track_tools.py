"""Tests for GPS track tools: GPX/KML export, NMEA/CSV/TCX import, climb/descent with noise
threshold, and simplify/smooth options.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_track_tools.py
"""
import datetime as dt
import math
import os
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

CFG = tempfile.mkdtemp(prefix="biruni_cfg_trk_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CFG

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingFeedback,  # noqa: E402
                       QgsProject, QgsVectorLayer)

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.gps import analysis as ga  # noqa: E402
from biruni.gps import export as gexp  # noqa: E402
from biruni.gps.nmea import Fix, make_sentences  # noqa: E402
from biruni.gps.recorder import TrackRecorder  # noqa: E402

PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_test_track_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.warnings = []

    def pushWarning(self, text):  # noqa: N802
        self.warnings.append(text)
        super().pushWarning(text)


try:
    # ---- climb / descent with noise threshold -------------------------------------------------
    jitter = [100.0, 101.2, 99.5, 101.8, 100.1, 101.0, 99.8]
    c, d, has_e = ga.elevation_gain_loss(jitter, threshold_m=3.0)
    check(has_e and c == 0.0 and d == 0.0, f"small elevation jitter below threshold ignored: climb={c}, descent={d}")

    profile = [100.0, 101.0, 105.0, 104.0, 120.0, 119.0, 110.0, 111.0, 105.0]
    c2, d2, _ = ga.elevation_gain_loss(profile, threshold_m=3.0)
    # 100 -> 105 (+5) -> 120 (+15) = +20; 120 -> 110 (-10) -> 105 (-5) = -15
    check(abs(c2 - 20.0) < 1e-6 and abs(d2 - 15.0) < 1e-6, f"real climb=20.0 m, descent=15.0 m (got {c2}, {d2})")

    # ---- simplify and smooth ------------------------------------------------------------------
    t0 = dt.datetime(2026, 6, 1, 8, 0, 0)
    # Straight line north with 10 points + 1 sharp corner east
    straight = [(t0 + dt.timedelta(seconds=10 * i), 30.0 + i * 0.001, 31.0, None, 100.0) for i in range(10)]
    straight.append((t0 + dt.timedelta(seconds=100), 30.009, 31.005, None, 100.0))
    simp = ga.simplify_points(straight, tolerance_m=5.0)
    check(len(simp) == 3 and simp[0][1] == 30.0 and simp[-1][2] == 31.005,
          f"Douglas-Peucker simplifies collinear points to 3 (got {len(simp)})")

    # Zig-zag jitter around longitude 31.0
    zig = [(t0 + dt.timedelta(seconds=10 * i), 30.0 + i * 0.001, 31.0 + (0.0002 if i % 2 else -0.0002), None, 100.0)
           for i in range(9)]
    sm = ga.smooth_points(zig, window=3)
    raw_dev = max(abs(p[2] - 31.0) for p in zig[1:-1])
    sm_dev = max(abs(p[2] - 31.0) for p in sm[1:-1])
    check(len(sm) == len(zig) and sm[0] == zig[0] and sm[-1] == zig[-1] and sm_dev < raw_dev * 0.5,
          f"smooth_points reduces lateral jitter ({raw_dev:.5f} -> {sm_dev:.5f}) while anchoring endpoints")

    # ---- NMEA import --------------------------------------------------------------------------
    nmea_path = os.path.join(TMP, "walk.nmea")
    with open(nmea_path, "w", encoding="ascii") as fh:
        for i in range(12):
            alt = 100.0 + (i * 5.0 if i <= 6 else (12 - i) * 5.0)  # +30 m climb, -25 m descent
            fh.write(make_sentences(
                dt.datetime(2026, 6, 1, 8, 0, 0, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=15 * i),
                30.0 + i * 0.0005, 31.0, speed_kmh=10.0, alt=alt))
    r_nmea = processing.run("biruni:analysetrack", {
        "INPUT": nmea_path, "ELE_THRESHOLD": 3.0, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
    trk = next(r_nmea["TRACK"].getFeatures())
    check(r_nmea["TRACK_COUNT"] == 1 and trk["points"] == 12 and 0.55 < r_nmea["DISTANCE_KM"] < 0.70,
          f"NMEA import: 12 points, {r_nmea['DISTANCE_KM']} km")
    check(abs(trk["climb_m"] - 30.0) < 0.2 and abs(trk["descent_m"] - 25.0) < 0.2,
          f"NMEA climb/descent: +{trk['climb_m']} m / -{trk['descent_m']} m")

    # ---- CSV import (multi-track + bad rows reported + simplify option) -----------------------
    csv_path = os.path.join(TMP, "tracks.csv")
    with open(csv_path, "w", encoding="utf-8") as fh:
        fh.write("track,time,lat,lon,alt\n")
        for i in range(6):
            fh.write(f"Morning,2026-06-01T07:0{i}:00Z,{24.700 + i * 0.001:.6f},46.600,{600 + i * 4}\n")
        fh.write("Morning,2026-06-01T07:09:00Z,bad_lat,46.600,620\n")
        for i in range(4):
            fh.write(f"Afternoon,2026-06-01T15:0{i}:00Z,{24.800 + i * 0.001:.6f},46.700,{650 - i * 5}\n")
    fb = Feedback()
    r_csv = processing.run("biruni:analysetrack", {
        "INPUT": csv_path, "ELE_THRESHOLD": 3.0, "SIMPLIFY_M": 5.0,
        "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"}, feedback=fb)
    trks = sorted(r_csv["TRACK"].getFeatures(), key=lambda f: f["track"])
    check(r_csv["TRACK_COUNT"] == 2 and [t["name"] for t in trks] == ["Morning", "Afternoon"],
          f"CSV multi-track import: {[t['name'] for t in trks]}")
    check(r_csv["SKIPPED"] == 1 and any("skipped" in w.lower() for w in fb.warnings),
          "CSV invalid row counted and warned")
    check(trks[0]["points"] == 2 and trks[1]["points"] == 2,
          "SIMPLIFY_M simplifies straight CSV tracks to their endpoints")
    check(abs(trks[0]["climb_m"] - 20.0) < 0.1 and abs(trks[1]["descent_m"] - 15.0) < 0.1,
          f"CSV climb/descent preserved: +{trks[0]['climb_m']} / -{trks[1]['descent_m']}")

    # ---- TCX import (multi-track, missing-position trackpoint skipped, XXE blocked) -----------
    tcx_path = os.path.join(TMP, "run.tcx")
    tcx = """<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities>
    <Activity Sport="Running">
      <Id>2026-06-02T06:00:00Z</Id>
      <Lap StartTime="2026-06-02T06:00:00Z">
        <Track>
          <Trackpoint><Time>2026-06-02T06:00:00Z</Time>
            <Position><LatitudeDegrees>30.0000</LatitudeDegrees><LongitudeDegrees>31.0000</LongitudeDegrees></Position>
            <AltitudeMeters>50.0</AltitudeMeters></Trackpoint>
          <Trackpoint><Time>2026-06-02T06:00:30Z</Time></Trackpoint>
          <Trackpoint><Time>2026-06-02T06:01:00Z</Time>
            <Position><LatitudeDegrees>30.0020</LatitudeDegrees><LongitudeDegrees>31.0000</LongitudeDegrees></Position>
            <AltitudeMeters>62.0</AltitudeMeters></Trackpoint>
          <Trackpoint><Time>2026-06-02T06:02:00Z</Time>
            <Position><LatitudeDegrees>30.0040</LatitudeDegrees><LongitudeDegrees>31.0000</LongitudeDegrees></Position>
            <AltitudeMeters>54.0</AltitudeMeters></Trackpoint>
        </Track>
      </Lap>
    </Activity>
  </Activities>
</TrainingCenterDatabase>"""
    with open(tcx_path, "w", encoding="utf-8") as fh:
        fh.write(tcx)
    fb = Feedback()
    r_tcx = processing.run("biruni:analysetrack", {
        "INPUT": tcx_path, "ELE_THRESHOLD": 3.0, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"},
        feedback=fb)
    t_tcx = next(r_tcx["TRACK"].getFeatures())
    check(r_tcx["TRACK_COUNT"] == 1 and t_tcx["points"] == 3 and r_tcx["SKIPPED"] == 1
          and abs(t_tcx["climb_m"] - 12.0) < 0.1 and abs(t_tcx["descent_m"] - 8.0) < 0.1,
          f"TCX import: 3 valid pts, 1 no-pos skipped, +{t_tcx['climb_m']}/-{t_tcx['descent_m']} m")

    xxe_tcx = os.path.join(TMP, "xxe.tcx")
    with open(xxe_tcx, "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY x "y">]><TrainingCenterDatabase/>')
    try:
        processing.run("biruni:analysetrack", {
            "INPUT": xxe_tcx, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
        check(False, "XXE TCX refused")
    except Exception as e:  # noqa: BLE001
        check("doctype" in str(e).lower() or "tcx" in str(e).lower(), f"XXE TCX refused safely: {e}")

    # ---- Export recorded track + arbitrary projected point/line layer to GPX & KML ------------
    QgsProject.instance().clear()
    rec = TrackRecorder()
    rec.start("مسار تجريبي", "test")
    t_now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    for k in range(5):
        rec.add(Fix(time=t_now + dt.timedelta(seconds=20 * k), lat=30.0 + k * 0.001, lon=31.0,
                    alt=100.0 + k * 4.0, hdop=1.0, quality=1, valid=True, sentences={"test"}))
    rec.stop()

    out_gpx = os.path.join(TMP, "recorded.gpx")
    res_g = processing.run("biruni:exporttrack", {"INPUT": rec.layers["tracks"], "OUTPUT": out_gpx})
    check(res_g["TRACK_COUNT"] == 1 and res_g["POINT_COUNT"] == 5 and os.path.isfile(out_gpx),
          "export recorded track to GPX uses companion gps_points timestamps and elevations")
    # Round-trip back through analysetrack
    rt = processing.run("biruni:analysetrack", {
        "INPUT": out_gpx, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
    rt_t = next(rt["TRACK"].getFeatures())
    check(rt_t["points"] == 5 and abs(rt_t["climb_m"] - 16.0) < 0.2 and 0.4 < rt["DISTANCE_KM"] < 0.5,
          f"GPX round-trip preserves 5 points, {rt['DISTANCE_KM']} km, climb {rt_t['climb_m']} m")

    out_kml = os.path.join(TMP, "recorded.kml")
    res_k = processing.run("biruni:exporttrack", {"INPUT": rec.layers["tracks"], "OUTPUT": out_kml})
    ET.parse(out_kml)
    with open(out_kml, encoding="utf-8") as fh:
        xml_text = fh.read()
    check(res_k["TRACK_COUNT"] == 1 and "مسار تجريبي" in xml_text and "<LineString>" in xml_text
          and "<TimeSpan>" in xml_text and "<TimeStamp>" in xml_text,
          "export recorded track to KML writes valid UTF-8 KML with Arabic name, LineString, TimeSpan and TimeStamps")

    # Arbitrary projected point layer (EPSG:32637) with two tracks
    pts_lyr = QgsVectorLayer("Point?crs=EPSG:32637&field=track:string&field=time:string&field=ele:double", "p", "memory")
    for tid, base_x in (("T1", 500000), ("T2", 501000)):
        for i in range(4):
            f = QgsFeature(pts_lyr.fields())
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(base_x, 2700000 + i * 100)))
            f.setAttributes([tid, f"2026-06-03T09:0{i}:00Z", 500.0 + i * 5.0])
            pts_lyr.dataProvider().addFeature(f)
    out_p_gpx = os.path.join(TMP, "proj_pts.gpx")
    res_p = processing.run("biruni:exporttrack", {"INPUT": pts_lyr, "OUTPUT": out_p_gpx})
    check(res_p["TRACK_COUNT"] == 2 and res_p["POINT_COUNT"] == 8,
          "export projected point layer groups into 2 tracks and reprojects to WGS 84")
    rt2 = processing.run("biruni:analysetrack", {
        "INPUT": out_p_gpx, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
    check(rt2["TRACK_COUNT"] == 2 and 0.58 < rt2["DISTANCE_KM"] < 0.62,
          f"projected points GPX round-trip distance ~0.60 km (got {rt2['DISTANCE_KM']})")

    # Empty layer and empty CSV -> honest errors
    empty_lyr = QgsVectorLayer("LineString?crs=EPSG:4326", "empty", "memory")
    try:
        processing.run("biruni:exporttrack", {"INPUT": empty_lyr, "OUTPUT": os.path.join(TMP, "empty.gpx")})
        check(False, "empty layer export raises error")
    except Exception:  # noqa: BLE001
        check(not os.path.exists(os.path.join(TMP, "empty.gpx")), "empty layer export fails honestly with no file")

    empty_csv = os.path.join(TMP, "empty.csv")
    with open(empty_csv, "w", encoding="utf-8") as fh:
        fh.write("lat,lon\n")
    try:
        processing.run("biruni:analysetrack", {
            "INPUT": empty_csv, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
        check(False, "empty CSV import raises error")
    except Exception:  # noqa: BLE001
        check(True, "empty CSV import fails honestly")

finally:
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(TMP, ignore_errors=True)
    shutil.rmtree(CFG, ignore_errors=True)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"))
sys.exit(1 if failures else 0)
