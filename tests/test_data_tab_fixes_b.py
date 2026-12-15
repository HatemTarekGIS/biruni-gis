"""Regression tests for the Data tab review B (CAD & imagery, point clouds, GPS): GNSS quality columns and re-runs,
several tracks in one GPX, date-time fields of the GPS tracks, WhatsApp system lines and swapped coordinates,
Save as DWG keeping the file that was there, temporary folders removed, DWG for indoor maps through LibreDWG,
volume totals, profile in metres, Place Image on Map (page choice, a second start), national files that are open.

Run:  engine\\bin\\python-qgis.bat tests\\test_data_tab_fixes_b.py
"""
import datetime as dt
import math
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPointCloudLayer, QgsPointXY, QgsProcessingContext, QgsProcessingFeedback, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QDateTime, QMetaType  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from osgeo import gdal, osr  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

gdal.UseExceptions()
Processing.initialize()
from biruni import external_tools as xt  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import gnss_quality as gq  # noqa: E402
from biruni.algorithms import point_cloud as pc  # noqa: E402
from biruni.algorithms import whatsapp_locations as wa  # noqa: E402

PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_fixes_b_")
tmp_root = tempfile.gettempdir()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def rb(path):
    with open(path, "rb") as fh:
        return fh.read()


def temp_dirs(prefix):
    return {d for d in os.listdir(tmp_root) if d.startswith(prefix)}


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.warnings = []

    def pushWarning(self, text):  # noqa: N802
        self.warnings.append(text)
        super().pushWarning(text)


# ---- GNSS quality (4, 11) ----------------------------------------------------------------------------
def points_layer(rows, fields):
    lyr = QgsVectorLayer("Point?crs=EPSG:32637&" + "&".join(fields), "p", "memory")
    for i, attrs in enumerate(rows):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000 + i, 2700000)))
        f.setAttributes(attrs)
        lyr.dataProvider().addFeature(f)
    return lyr


check(gq.looks_like_fix(["Fixed", "Float", "Single"]) and gq.looks_like_fix([4, 5, 1])
      and not gq.looks_like_fix(["approved", "rejected", "draft"]) and not gq.looks_like_fix([None, "", None]),
      "looks_like_fix: a solution column versus an approval column")
lyr = points_layer([["a", "approved", 0.01], ["b", "rejected", 0.01]], ["field=name:string", "field=status:string",
                                                                          "field=hrms:double"])
fb = Feedback()
out = processing.run("biruni:gnssquality", {"INPUT": lyr, "OUTPUT": "memory:"}, feedback=fb)["OUTPUT"]
rows = [(f["gnss_ok"], f["gnss_reasons"]) for f in out.getFeatures()]
check(rows == [(True, None), (True, None)] and any("status" in w for w in fb.warnings),
      f"a 'status' column of approvals is not taken as the solution (and the log says so): {rows}")
lyr = points_layer([["a", "Fixed", 0.01], ["b", "Float", 0.01]], ["field=name:string", "field=status:string",
                                                                  "field=hrms:double"])
out = processing.run("biruni:gnssquality", {"INPUT": lyr, "OUTPUT": "memory:"})["OUTPUT"]
check([f["gnss_ok"] for f in out.getFeatures()] == [True, False], "a 'status' column that holds fixed/float is still used")

lyr = points_layer([["a", 0.02, "Fixed"], ["b", 0.08, "Fixed"]], ["field=name:string", "field=hrms:double",
                                                                  "field=fix:string"])
r1 = processing.run("biruni:gnssquality", {"INPUT": lyr, "MAX_H": 0.05, "OUTPUT": "memory:"})["OUTPUT"]
r2 = processing.run("biruni:gnssquality", {"INPUT": r1, "MAX_H": 0.10, "OUTPUT": "memory:"})["OUTPUT"]
check([f["gnss_ok"] for f in r1.getFeatures()] == [True, False] and [f["gnss_ok"] for f in r2.getFeatures()] == [True, True],
      "a second run on the output with looser limits gives the new verdicts")
check(r2.fields().names().count("gnss_ok") == 1 and len(r2.fields()) == len(r1.fields()),
      f"…and the result has each column once ({r2.fields().names()})")

# ---- several tracks in one GPX, date-time fields (5, 22) ----------------------------------------------------------
gpx = """<?xml version="1.0"?><gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1">
<trk><name>Morning</name><trkseg>
<trkpt lat="24.0" lon="46.0"><time>2026-01-01T06:00:00Z</time></trkpt>
<trkpt lat="24.001" lon="46.0"><time>2026-01-01T06:01:00Z</time></trkpt>
<trkpt lat="24.002" lon="46.0"><time>2026-01-01T06:02:00Z</time></trkpt>
</trkseg></trk>
<trk><name>Evening</name><trkseg>
<trkpt lat="25.0" lon="47.0"><time>2026-01-01T09:00:00Z</time></trkpt>
<trkpt lat="25.001" lon="47.0"><time>2026-01-01T09:01:00Z</time></trkpt>
</trkseg></trk></gpx>"""
gp = os.path.join(TMP, "two.gpx")
with open(gp, "w", encoding="utf-8") as fh:
    fh.write(gpx)
r = processing.run("biruni:analysetrack", {"INPUT": gp, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
tracks = sorted(r["TRACK"].getFeatures(), key=lambda f: f["track"])
check(len(tracks) == 2 and r["TRACK_COUNT"] == 2, f"two tracks in the file make two lines ({len(tracks)})")
check([t["name"] for t in tracks] == ["Morning", "Evening"] and [t["points"] for t in tracks] == [3, 2],
      "…each with its own name and point count")
check(all(0.2 < t["distance_km"] < 0.23 or 0.1 < t["distance_km"] < 0.12 for t in tracks)
      and r["DISTANCE_KM"] < 0.4, f"…and no false line between them (total {r['DISTANCE_KM']} km)")
check({f["track"] for f in r["POINTS"].getFeatures()} == {1, 2}, "…the points say which track they belong to")
check(r["TRACK"].fields().field("start").type() == QMetaType.Type.QDateTime
      and tracks[0]["start"].toUTC().toString("HH:mm") == "06:00",
      "track times are date-time fields in UTC")
single = os.path.join(TMP, "one.gpx")
with open(single, "w", encoding="utf-8") as fh:
    fh.write(gpx.split("<trk><name>Evening")[0].replace("</gpx>", "") + "</gpx>")
r = processing.run("biruni:analysetrack", {"INPUT": single, "TRACK": "memory:", "POINTS": "memory:", "STOPS": "memory:"})
check(r["TRACK"].featureCount() == 1 and next(r["TRACK"].getFeatures())["name"] == "one", "one track keeps the file name")

# the recorder writes the same kind of fields
from biruni.gps import recorder as rec  # noqa: E402
from biruni.gps.nmea import Fix  # noqa: E402

QgsProject.instance().clear()
tr_rec = rec.TrackRecorder()
tr_rec.start("t", "test")
t0 = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
for k, (la, lo) in enumerate(((30.0, 31.0), (30.001, 31.0), (30.002, 31.0))):
    tr_rec.add(Fix(time=t0 + dt.timedelta(seconds=20 * k), lat=la, lon=lo, alt=None, speed_kmh=None, course=None,
                   hdop=1.0, quality=1, valid=True, sentences={"test"}))
tr_rec.stop()
lp = tr_rec.layers["points"]
check(lp.fields().field("time").type() == QMetaType.Type.QDateTime
      and tr_rec.layers["tracks"].fields().field("start").type() == QMetaType.Type.QDateTime
      and tr_rec.layers["stops"].fields().field("start").type() == QMetaType.Type.QDateTime,
      "recorded GPS layers have date-time fields")
first = next(lp.getFeatures())["time"]
check(isinstance(first, QDateTime) and first.toSecsSinceEpoch() == int(t0.timestamp()),
      "…holding the fix time in UTC")
check(next(tr_rec.layers["tracks"].getFeatures())["end"].toSecsSinceEpoch() == int((t0 + dt.timedelta(seconds=40)).timestamp()),
      "…and the track's end")
old = QgsVectorLayer("Point?crs=EPSG:4326&field=track_id:string&field=time:string", "old", "memory")
f = rec._feature(old, QgsGeometry.fromPointXY(QgsPointXY(0, 1)), {"track_id": "x", "time": t0})
check(isinstance(f["time"], str) and f["time"], "a project database from an older version keeps its text fields")

# ---- WhatsApp (17) -------------------------------------------------------------------------------------------------
chat = """15/12/2026, 10:06 - Ahmed: https://maps.google.com/?q=24.7136,46.6753
15/12/2026, 10:09 - Sara: 46.6753, 24.7136
15/12/2026, 10:10 - You changed the subject to "Site: North"
15/12/2026, 10:11 - Omar: Location: 24.7200, 46.6800
"""
msgs = wa.parse_messages(chat)
check(msgs[2]["sender"] == "" and "Site: North" in msgs[2]["text"], "a system line with a colon has no sender")
check(msgs[0]["sender"] == "Ahmed" and msgs[3]["sender"] == "Omar", "ordinary senders are still read")
pts, info = wa.extract(chat)
check([p["sender"] for p in info["swap_suspects"]] == ["Sara"], "a pair typed longitude first is reported as a suspect")
check(len(pts) == 3 and not any(p["sender"] == "Omar" for p in info["swap_suspects"]), "a correct pair is not a suspect")
pts2, info2 = wa.extract(chat, lon_first=True)
sara = next(p for p in pts2 if p["sender"] == "Sara")
check(abs(sara["lat"] - 24.7136) < 1e-9 and abs(sara["lon"] - 46.6753) < 1e-9 and not info2["swap_suspects"],
      "the longitude-first option swaps the typed coordinates")
cp = os.path.join(TMP, "chat.txt")
with open(cp, "w", encoding="utf-8") as fh:
    fh.write(chat)
fb = Feedback()
processing.run("biruni:whatsapplocations", {"INPUT": cp, "OUTPUT": "memory:"}, feedback=fb)
check(any("swapped" in w for w in fb.warnings), "the tool warns about the suspect in its log")

# ---- DWG (7, 8, 6) -----------------------------------------------------------------------------------------------
from biruni.dwg import core as dwg  # noqa: E402
from biruni.dwg import ui as dwg_ui  # noqa: E402

if dwg.available():
    parcels = QgsVectorLayer("Polygon?crs=EPSG:32637&field=name:string", "parcels", "memory")
    f = QgsFeature(parcels.fields())
    f.setGeometry(QgsGeometry.fromWkt("POLYGON((500000 2700000,500010 2700000,500010 2700010,500000 2700010,500000 2700000))"))
    parcels.dataProvider().addFeatures([f])
    src = dwg_ui.export_layers_dxf([parcels], os.path.join(TMP, "p.dxf"))
    before = temp_dirs("biruni_dwg_")
    out = os.path.join(TMP, "p.dwg")
    res = dwg.to_dwg(src, out)
    check(dwg.version_of(out) == "AC1015" and temp_dirs("biruni_dwg_") == before
          and not os.path.exists(os.path.splitext(out)[0] + ".biruni-part.dwg"), "Save as DWG leaves no temporary folder or part file")
    good = rb(out)

    real_run = xt.run

    def fake(code, text="", timed_out=False):
        def run(args, **kw):
            o = xt.RunOutput(text)
            o.timed_out = timed_out
            return code, o
        return run

    for label, patch, why in (("fails", fake(1, "boom"), "failed"), ("is cancelled", fake(None), "cancelled"),
                              ("times out", fake(None, "", True), "timeout")):
        xt.run = patch
        try:
            dwg.to_dwg(src, out)
            check(False, f"the write that {label} raised")
        except dwg.DwgError as e:
            check(str(e).startswith(why) and rb(out) == good
                  and temp_dirs("biruni_dwg_") == before,
                  f"when the write {label} ({e}) the DWG that was there is kept and nothing is left behind")
        finally:
            xt.run = real_run
    # the real runner tells a timeout from a cancel
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    code, text = xt.run(sleeper, timeout=1)
    check(code is None and text.timed_out, "xt.run: a timeout is marked as one")

    class Cancel:
        def isCanceled(self):  # noqa: N802
            return True

    code, text = xt.run(sleeper, feedback=Cancel())
    check(code is None and not text.timed_out, "xt.run: a cancel is not a timeout")

    # Save as DWG with a progress window: result, errors and the temporary folder
    class Bar:
        def __init__(self):
            self.said = []

        def pushMessage(self, title, text, level=None, seconds=0):  # noqa: N802
            self.said.append(text)

    class Iface:
        bar = Bar()

        def messageBar(self):  # noqa: N802
            return self.bar

        def mainWindow(self):  # noqa: N802
            return None

        def layerTreeView(self):  # noqa: N802
            class T:
                def selectedLayers(self):  # noqa: N802
                    return [parcels]
            return T()

    class Plugin:
        iface = Iface()

    saved = dwg_ui.save_ui(Plugin(), out=os.path.join(TMP, "q.dwg"))
    check(saved and dwg.version_of(saved) == "AC1015" and temp_dirs("biruni_dwg_") == before,
          "save_ui through the cancellable runner writes the DWG and cleans up")
    check(dwg_ui.run_with_cancel(None, "x", lambda fb: 5) == 5, "run_with_cancel returns the result")
    try:
        dwg_ui.run_with_cancel(None, "x", lambda fb: (_ for _ in ()).throw(dwg.DwgError("timeout")))
        check(False, "run_with_cancel re-raises")
    except dwg.DwgError as e:
        check(str(e) == "timeout", "run_with_cancel re-raises what the work raised")
    xt.run = fake(None, "", True)
    keep = rb(saved)
    Plugin.iface.bar.said.clear()
    check(dwg_ui.save_ui(Plugin(), out=saved) is None and "unchanged" in Plugin.iface.bar.said[-1]
          and rb(saved) == keep, "a timeout is reported as a timeout, not as a cancel, and the old DWG stays")
    xt.run = real_run

    # CAD to GIS on a DWG: no folder left behind; the CRS in degrees with metre coordinates is flagged
    before = temp_dirs("biruni_dwg_")
    before_dxf = temp_dirs("biruni_dxf_")
    fb = Feedback()
    processing.run("biruni:cadtogis", {"INPUT": out, "CRS": "EPSG:32637", "OUTPUT": os.path.join(TMP, "c.gpkg")}, feedback=fb)
    check(temp_dirs("biruni_dwg_") == before, "CAD to GIS on a DWG leaves no temporary folder")
    fb = Feedback()
    processing.run("biruni:cadtogis", {"INPUT": src, "CRS": "EPSG:4326", "OUTPUT": os.path.join(TMP, "d.gpkg")}, feedback=fb)
    check(any("degrees" in w for w in fb.warnings), "CAD to GIS warns about a CRS in degrees with metre coordinates")
    fb = QgsProcessingFeedback()
    fb.cancel()
    res = processing.run("biruni:cadtogis", {"INPUT": src, "CRS": "EPSG:32637", "OUTPUT": os.path.join(TMP, "e.gpkg")},
                         feedback=fb)
    check(not os.path.exists(os.path.join(TMP, "e.gpkg")) or not res.get("LAYERS"), "CAD to GIS stops when cancelled")

    # Floor plan to Indoor Map: a DWG is read through LibreDWG, with no GDAL warning, and nothing is left behind
    from biruni.indoor import cad  # noqa: E402

    plan = cad.read_plan(out)
    check(len(plan.lines) >= 1 and not any("GDAL" in w for w in plan.warnings), "indoor: a DWG is read through LibreDWG")
    check(temp_dirs("biruni_dwg_") == before and temp_dirs("biruni_dxf_") == before_dxf,
          "indoor: no temporary folder left behind")
    try:
        cad.read_with_gdal(os.path.join(TMP, "p.dxf") + ".missing")
        check(False, "read_with_gdal on a missing file raised OSError")
    except OSError:
        check(True, "read_with_gdal reports a file GDAL cannot open as an error, not an AttributeError")
else:
    print("SKIP LibreDWG is not in engine\\tools\\libredwg")

# ---- point clouds (6, 12, 18, 20) ---------------------------------------------------------------------------------
X0, Y0 = 500000.0, 2700000.0
before_pdal, before_ground = temp_dirs("biruni_pdal_"), temp_dirs("biruni_ground_")
rng = np.random.default_rng(3)
n = 20000
x, y = rng.uniform(0, 60, n), rng.uniform(0, 60, n)
txt = os.path.join(TMP, "cloud.csv")
np.savetxt(txt, np.c_[X0 + x, Y0 + y, 100 + 0.05 * x + rng.normal(0, 0.02, n)], delimiter=",", header="X,Y,Z",
           comments="", fmt="%.3f")
las = os.path.join(TMP, "cloud.laz")
pc.run_pipeline([{"type": "readers.text", "filename": txt, "override_srs": "EPSG:32637"},
                 {"type": "writers.las", "filename": las, "compression": "laszip", "a_srs": "EPSG:32637"}])
check(temp_dirs("biruni_pdal_") == before_pdal, "run_pipeline removes its work folder")
meta = pc.run_pipeline([las, {"type": "filters.stats", "dimensions": "Z"}], metadata=True)
check(isinstance(meta, dict) and temp_dirs("biruni_pdal_") == before_pdal, "…also when the metadata is read")
cloud = QgsPointCloudLayer(las, "cloud", "pdal")
QgsProject.instance().addMapLayer(cloud)
res = processing.run("biruni:lasground", {"INPUT": cloud, "MODE": 0, "NOISE": False, "RESOLUTION": 1.0, "INTERVAL": 1.0,
                                          "DTM": os.path.join(TMP, "dtm.tif"), "HILLSHADE": os.path.join(TMP, "hs.tif"),
                                          "CONTOURS": os.path.join(TMP, "ct.gpkg")})
check(os.path.exists(res["DTM"]) and temp_dirs("biruni_ground_") == before_ground and temp_dirs("biruni_pdal_") == before_pdal,
      "Ground from Point Cloud leaves no work folder")
try:
    processing.run("biruni:lasground", {"INPUT": cloud, "MODE": 1, "NOISE": False, "RESOLUTION": 1.0,
                                        "DTM": os.path.join(TMP, "dtm2.tif"), "HILLSHADE": "TEMPORARY_OUTPUT",
                                        "CONTOURS": "TEMPORARY_OUTPUT"})
except Exception:  # noqa: BLE001 - a run that fails must clean up too
    pass
check(temp_dirs("biruni_ground_") == before_ground, "…and also after a run that goes wrong")

rows = [{"name": "a", "area": 100.0, "base": 1.0, "above": 10.0, "below": 0.0, "net": 10.0, "covered": 100.0},
        {"name": "b", "area": 100.0, "base": 1.0, "above": 10.0, "below": 0.0, "net": 10.0, "covered": 100.0}]
for r_ in rows:
    r_["sigma_v"], r_["sigma_e"] = pc.StockpileVolume.uncertainty_parts(100.0, 40.0, 1.0, 0.05, 0.5)
    r_["sigma"] = math.hypot(r_["sigma_v"], r_["sigma_e"])
    r_["sigma95"] = 1.96 * r_["sigma"]
v, e = rows[0]["sigma_v"], rows[0]["sigma_e"]
want = math.hypot(2 * v, math.sqrt(2) * e)
check(abs(pc.total_uncertainty(rows) - want) < 1e-9 and pc.total_uncertainty(rows) > math.sqrt(2) * rows[0]["sigma"],
      "the total of several areas adds the vertical errors linearly (not in quadrature)")
xl = os.path.join(TMP, "vol.xlsx")
pc.write_volume_xlsx(xl, rows, {"surface": "s", "crs": "EPSG:32637", "base": "b", "cell": 1.0, "sigma_z": 0.05})
import openpyxl  # noqa: E402

ws = openpyxl.load_workbook(xl).active
total_row = [c.value for c in ws[ws.max_row]]
check(any(isinstance(c, str) and "SUM(J" in c for c in total_row), "the Excel total uses the linear vertical part")
pc.write_volume_pdf(os.path.join(TMP, "vol.pdf"), rows, {"surface": "s", "crs": "x", "base": "b", "cell": 1.0, "sigma_z": 0.05})
check(os.path.getsize(os.path.join(TMP, "vol.pdf")) > 500, "the PDF report is still written")

# profile over a DEM in feet: the step and the distances are in metres
dem = os.path.join(TMP, "dem_ft.tif")
ds = gdal.GetDriverByName("GTiff").Create(dem, 400, 400, 1, gdal.GDT_Float32)
ds.SetGeoTransform([0, 10, 0, 4000, 0, -10])      # 10 ft cells, 4000 ft wide
srs = osr.SpatialReference()
srs.ImportFromEPSG(2263)                            # NAD83 / New York Long Island (ftUS)
ds.SetProjection(srs.ExportToWkt())
ds.GetRasterBand(1).Fill(5.0)
ds = None
line = QgsVectorLayer("LineString?crs=EPSG:2263", "line", "memory")
f = QgsFeature(line.fields())
f.setGeometry(QgsGeometry.fromWkt("LINESTRING(100 100, 100 1100)"))       # 1000 ft = 304.8 m
line.dataProvider().addFeatures([f])
prof = processing.run("biruni:lasprofile", {"INPUT": dem, "LINES": line, "STEP": 50.0, "OUTPUT": "memory:"})
dists = sorted(f["distance"] for f in prof["OUTPUT"].getFeatures())
check(abs(prof["LENGTH"] - 304.8) < 0.5 and abs(dists[-1] - 304.8) < 0.5 and abs(dists[1] - 50.0) < 0.01,
      f"profile on a DEM in feet: a step of 50 is 50 m, the length is in metres ({prof['LENGTH']:.1f} m, step {dists[1]})")
fbc = QgsProcessingFeedback()
fbc.cancel()
res = processing.run("biruni:lasprofile", {"INPUT": dem, "LINES": line, "STEP": 0.001, "OUTPUT": "memory:"}, feedback=fbc)
check(not res.get("POINT_COUNT"), "profile: a cancelled run with a tiny step stops at once")

# ---- Place Image on Map (9, 23, 6) -------------------------------------------------------------------------------
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPdfWriter  # noqa: E402
from qgis.PyQt.QtWidgets import QInputDialog  # noqa: E402

from biruni import quick_align as qa  # noqa: E402

png = os.path.join(TMP, "scan.png")
img = QImage(200, 100, QImage.Format.Format_RGB32)
img.fill(QColor("white"))
img.save(png)
pdf = os.path.join(TMP, "two.pdf")
w = QPdfWriter(pdf)
p = QPainter(w)
p.drawText(200, 400, "page one")
w.newPage()
p.drawText(200, 400, "page two")
p.end()
asked = []
QInputDialog.getInt = staticmethod(lambda *a, **k: (asked.append(a[2]) or (2, True)))
check(qa.ask_page(None, pdf) == 2 and asked, f"a PDF of several pages asks for the page ({asked})")
one = os.path.join(TMP, "one.pdf")
w = QPdfWriter(one)
p = QPainter(w)
p.drawText(200, 400, "only")
p.end()
asked.clear()
check(qa.ask_page(None, one) == 1 and not asked, "a one-page PDF is not asked about")

canvas = QgsMapCanvas()
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32637"))
canvas.setExtent(QgsRectangle(500000, 2700000, 500200, 2700100))
canvas.resize(300, 200)


class AlignIface:
    def mapCanvas(self):  # noqa: N802
        return canvas

    def mainWindow(self):  # noqa: N802
        return None

    def messageBar(self):  # noqa: N802
        return Plugin.iface.bar


class AlignPlugin:
    iface = AlignIface()


plug = AlignPlugin()
before_align = temp_dirs("biruni_align_")
a1 = qa.start(plug, png)
a2 = qa.start(plug, png)
check(a1 is not None and a2 is not None and a1 is not a2 and getattr(a1, "_closed", False) and not getattr(a2, "_closed", False),
      "a second start closes the first placement")
check(a1.layer is None and plug._quick_align is a2, "…its see-through layer is gone and only the new one is kept")
a2.close()
check(temp_dirs("biruni_align_") == before_align, "closing a placement removes its temporary folders")
a3 = qa.start(plug, pdf)       # the question is answered with page 2
check(a3 is not None and os.path.basename(a3.src) == "two_p2.tif", f"the chosen page is the one placed ({os.path.basename(a3.src)})")
a3.close()
check(temp_dirs("biruni_align_") == before_align, "…and its page picture folder is removed too")

# ---- a national file that is open (21) ---------------------------------------------------------------------------
from biruni.formats import common  # noqa: E402

ds_ = common.Dataset("x") if hasattr(common, "Dataset") else None
gp_open = os.path.join(TMP, "open.gpkg")
with open(gp_open, "wb") as fh:
    fh.write(b"x")
if os.name == "nt" and ds_ is not None:
    holder = open(gp_open, "rb")   # Windows refuses to delete a file that is open
    try:
        common.write_gpkg(ds_, gp_open)
        check(False, "writing over an open file raised")
    except common.FormatError as e:
        check("open" in str(e), f"an open output file gives a clear message: {e}")
    finally:
        holder.close()
else:
    print("SKIP the open-file check is for Windows")

print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILED"))
app.exitQgis()
sys.exit(1 if failures else 0)
