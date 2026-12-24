r"""Regression tests for the fixes of the Data tab review (Add, From ArcGIS, Open Data): Sentinel-2 NDVI offset,
GDAL exceptions switched on elsewhere, offline copies that hold unsynced edits, the ArcGIS sign-in (feedback, token in
the body, password only to a safe address), cadastre, geoBoundaries / OSM / Overture credit, damaged KML and .mxd,
the formula guard of the readiness report, number grouping and temporary layers of Excel to Points, the arcpy trust
check and the ribbon tooltips. No internet and no paid or real service: a stand-in ArcGIS server and a local web server.

Run:  engine\bin\python-qgis.bat tests\test_data_tab_fixes_a.py
"""
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
sys.stdout.reconfigure(line_buffering=True)

import numpy as np  # noqa: E402
from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.core import (QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsRasterLayer, QgsRectangle,  # noqa: E402
                       QgsSettings, QgsVectorLayer)

import processing  # noqa: E402,F401
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider, cadastre_lookup as cl, data_rights, open_data, overture as ov  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


class Fb(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.warnings, self.infos = [], []

    def pushWarning(self, warning):  # noqa: N802
        self.warnings.append(warning)

    def pushInfo(self, info):  # noqa: N802
        self.infos.append(info)


TMP = tempfile.mkdtemp(prefix="biruni_fix_a_")


def tif(path, array, gt=(31.0, 0.1, 0, 30.1, 0, -0.1), dtype=gdal.GDT_UInt16, nodata=None):
    ds = gdal.GetDriverByName("GTiff").Create(path, array.shape[1], array.shape[0], 1, dtype)
    ds.SetGeoTransform(gt)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    if nodata is not None:
        ds.GetRasterBand(1).SetNoDataValue(nodata)
    ds.GetRasterBand(1).WriteArray(array)
    ds = None
    return path


def read(path):
    ds = gdal.Open(path)
    a = ds.GetRasterBand(1).ReadAsArray()
    ds = None
    return a


# ============================================================== 1. Sentinel-2 NDVI uses reflectance, not raw numbers
print("--- NDVI")
nir_dn = round(0.40 / 0.0001 + 1000)      # reflectance 0.40 stored with baseline 05.xx: DN = 10000 * r + 1000
red_dn = round(0.044 / 0.0001 + 1000)
v = open_data.ndvi_array(np.array([[red_dn, 0, 500]]), np.array([[nir_dn, nir_dn, 5000]]))
check(abs(float(v[0, 0]) - 0.80) < 0.01, f"leaf NDVI 0.80 with the -0.1 offset ({float(v[0, 0]):.3f}, was 0.55)")
check(float(v[0, 1]) == open_data.NDVI_NODATA, "DN 0 stays no data")
check(float(v[0, 2]) > 0.99, f"DN below the offset is reflectance 0, not a negative number ({float(v[0, 2]):.3f})")
raw = (nir_dn - red_dn) / (nir_dn + red_dn)
check(abs(raw - 0.55) < 0.01, "the old raw-number formula would have said 0.55")
item_new = {"assets": {"red": {"raster:bands": [{"scale": 0.0001, "offset": -0.1}]},
                       "nir": {"raster:bands": [{"scale": 0.0001, "offset": -0.1}]}}, "properties": {}}
item_old = {"assets": {"red": {}, "nir": {}}, "properties": {"s2:processing_baseline": "03.00"}}
item_base5 = {"assets": {"red": {}, "nir": {}}, "properties": {"s2:processing_baseline": "05.12"}}
check(open_data.scene_calibration(item_new, "red") == (0.0001, -0.1), "calibration read from the scene's STAC metadata")
check(open_data.scene_calibration(item_old, "nir") == (0.0001, 0.0), "old baseline: no offset")
check(open_data.scene_calibration(item_base5, "nir") == (0.0001, -0.1), "no metadata: the baseline decides")
check(len(open_data.calibration_groups([item_new, item_base5])) == 1, "same calibration: one mosaic")
groups = open_data.calibration_groups([item_old, item_new])
check(len(groups) == 2 and groups[0][0][1] == 0.0 and groups[1][0][1] == -0.1,
      "different calibrations: one group per scene, same order")
red = tif(os.path.join(TMP, "red.tif"), np.array([[red_dn, red_dn], [0, red_dn]], dtype="uint16"))
nir = tif(os.path.join(TMP, "nir.tif"), np.array([[nir_dn, nir_dn], [nir_dn, 0]], dtype="uint16"))
out = os.path.join(TMP, "ndvi.tif")
open_data._ndvi(red, nir, out)
a = read(out)
check(abs(float(a[0, 0]) - 0.80) < 0.01 and float(a[1, 0]) == -9999 and float(a[1, 1]) == -9999,
      f"NDVI file written with reflectance, no data kept ({a.tolist()})")
# a scene with another calibration drawn on top where it has data
red2 = tif(os.path.join(TMP, "red2.tif"), np.array([[0, red_dn - 1000], [red_dn - 1000, red_dn - 1000]], dtype="uint16"))
nir2 = tif(os.path.join(TMP, "nir2.tif"), np.array([[0, nir_dn - 1000], [nir_dn - 1000, nir_dn - 1000]], dtype="uint16"))
out2 = os.path.join(TMP, "ndvi2.tif")
open_data._ndvi_groups([(red, nir, (0.0001, -0.1), (0.0001, -0.1)), (red2, nir2, (0.0001, 0.0), (0.0001, 0.0))], out2)
b = read(out2)
check(abs(float(b[0, 0]) - float(a[0, 0])) < 1e-6 and abs(float(b[1, 0]) - 0.80) < 0.01 and
      abs(float(b[0, 1]) - 0.80) < 0.01, f"mixed baselines: each scene on its own calibration ({b.tolist()})")
open_data._ndvi_style(out)
lyr = QgsRasterLayer(out)
items = lyr.renderer().shader().rasterShaderFunction().colorRampItemList() if lyr.isValid() else []
dense = [i for i in items if i.label == "Dense vegetation"]
check(dense and dense[0].value <= 0.8 and max(i.value for i in items) <= 0.8,
      "legend: dense vegetation starts where real NDVI reaches it")

# ============================================================== 2. GDAL exceptions on for the whole process
print("--- GDAL exceptions")


class Tiles(http.server.BaseHTTPRequestHandler):
    BODY = b""

    def log_message(self, *a):
        pass

    def _send(self, head_only=False):
        if self.path.startswith("/ok.tif"):
            self.send_response(200)
            self.send_header("Content-Type", "image/tiff")
            self.send_header("Content-Length", str(len(self.BODY)))
            self.end_headers()
            if not head_only:
                self.wfile.write(self.BODY)
        elif self.path.startswith("/cad.json"):
            data = b'{"ok": 1}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if not head_only:
                self.wfile.write(data)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_GET(self):  # noqa: N802
        self._send()

    def do_HEAD(self):  # noqa: N802
        self._send(True)


dem = tif(os.path.join(TMP, "tile.tif"), np.full((20, 20), 100, dtype="float32"),
          gt=(31.0, 0.005, 0, 30.1, 0, -0.005), dtype=gdal.GDT_Float32)
Tiles.BODY = open(dem, "rb").read()
web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tiles)
threading.Thread(target=web.serve_forever, daemon=True).start()
WEB = f"http://127.0.0.1:{web.server_address[1]}"

gdal.UseExceptions()
ogr.UseExceptions()
osr.UseExceptions()                                   # what Add Data, cadastre, point clouds ... used to do for ever
fb = Fb()
found = open_data._existing([WEB + "/ok.tif", WEB + "/missing.tif"], fb)
check(found == [WEB + "/ok.tif"], f"a missing elevation tile is skipped, not an error ({found})")
check(gdal.GetUseExceptions() and ogr.GetUseExceptions(), "the earlier GDAL state is restored")
res_tif = os.path.join(TMP, "warped.tif")
open_data._warp([WEB + "/ok.tif"], res_tif, QgsRectangle(31.02, 30.02, 31.08, 30.08), open_data.utm_for(
    QgsRectangle(31.02, 30.02, 31.08, 30.08)), 30, fb, nodata=-32767, out_type=gdal.GDT_Float32)
w = read(res_tif)
check(abs(float(w[w != -32767].mean()) - 100) < 0.01, "download and warp of an existing tile still works")
try:
    open_data._warp([WEB + "/missing.tif"], os.path.join(TMP, "none.tif"), QgsRectangle(31.02, 30.02, 31.08, 30.08),
                    open_data.utm_for(QgsRectangle(31.02, 30.02, 31.08, 30.08)), 30, fb)
    check(False, "a tile that cannot be read stops with a message")
except Exception as e:  # noqa: BLE001 - QgsProcessingException
    check("could not be read" in str(e), f"a tile that cannot be read stops with a message ({str(e)[:60]})")

# Overture: one file that cannot be opened must not stop the others (exceptions on)
srs = osr.SpatialReference()
srs.ImportFromEPSG(4326)
srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
gpq = os.path.join(TMP, "overture_like.gpkg")
ds = ogr.GetDriverByName("GPKG").CreateDataSource(gpq)
lyr_o = ds.CreateLayer("building", srs, ogr.wkbUnknown)
for name, typ in (("id", ogr.OFTString), ("names.primary", ogr.OFTString), ("subtype", ogr.OFTString),
                  ("class", ogr.OFTString), ("height", ogr.OFTReal), ("num_floors", ogr.OFTInteger),
                  ("sources", ogr.OFTString)):
    lyr_o.CreateField(ogr.FieldDefn(name, typ))
f = ogr.Feature(lyr_o.GetLayerDefn())
f.SetGeometry(ogr.CreateGeometryFromWkt("POLYGON((46.680 24.710,46.681 24.710,46.681 24.711,46.680 24.711,46.680 24.710))"))
f.SetField("id", "b1")
f.SetField("names.primary", "برج")
f.SetField("sources", json.dumps([{"property": "", "dataset": "OpenStreetMap", "license": "ODbL"},
                                  {"property": "", "dataset": "Microsoft ML Buildings"},
                                  {"property": "x", "dataset": "OpenStreetMap"}]))
lyr_o.CreateFeature(f)
ds = None
missing = os.path.join(TMP, "nofile.parquet")
bld = ov.DATASETS[0]
failed = []
fb2 = Fb()
rows = list(ov.read_features([missing, gpq], (46.67, 24.70, 46.69, 24.72), bld, 1000, fb2, failed))
check(len(rows) == 1 and failed == [missing] and any("Could not open" in w_ for w_ in fb2.warnings),
      f"a file that cannot be opened is reported and skipped, the next one is read ({len(rows)} rows, failed={len(failed)})")
check(rows and rows[0][1][-1] == "OpenStreetMap; Microsoft ML Buildings", "Overture source field lists the datasets")
check([x.name() for x in ov.output_fields(bld)][-1] == "source" and
      [x.name() for x in ov.output_fields(bld)][:4] == ["overture_id", "name", "name_ar", "name_en"],
      "Overture output has a source field after the old ones")
gdal.DontUseExceptions()
ogr.DontUseExceptions()
osr.DontUseExceptions()

# the whole Overture tool with one bad file: the layer is made, the failure is named, the credit is stored
ov.latest_release = lambda feedback=None: "2026-01-01.0"
ov.file_urls = lambda *a, **k: [missing, gpq]
ctx = QgsProcessingContext()
ctx.setProject(QgsProject.instance())
out_gpkg = os.path.join(TMP, "ov_out.gpkg")
fb3 = Fb()
res = processing.run("biruni:downloadoverture", {"EXTENT": "46.67,46.69,24.70,24.72 [EPSG:4326]", "DATA": 0,
                                                 "MAX_FEATURES": 100, "OUTPUT": out_gpkg}, context=ctx, feedback=fb3)
check(res["COUNT"] == 1 and any("1 of 2 Overture file(s) could not be read" in w_ and "nofile.parquet" in w_
                                for w_ in fb3.warnings), f"Overture tool names the file it skipped ({fb3.warnings})")
ov_layer = QgsVectorLayer(out_gpkg, "ov")
check(ov_layer.isValid() and next(ov_layer.getFeatures())["source"].startswith("OpenStreetMap"),
      "Overture layer carries the source of each feature")
att, lic = data_rights.rights_of(ov_layer)
check("Overture" in att and "ODbL" in lic, f"Overture credit stored in the layer metadata ({att!r}, {lic!r})")

# ============================================================== 3. credit on OSM and boundaries (licence from the API)
print("--- credit / licence")
OSM_XML = b"""<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6" generator="test">
 <node id="1" lat="30.0440" lon="31.2350"/><node id="2" lat="30.0440" lon="31.2360"/>
 <node id="3" lat="30.0450" lon="31.2360"/><node id="4" lat="30.0450" lon="31.2350"/>
 <way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/><nd ref="1"/><tag k="building" v="yes"/>
  <tag k="name" v="Test"/></way>
</osm>"""
real_http = open_data.http
open_data.http = lambda url, feedback=None, post=None, content_type=None: OSM_XML
osm_out = os.path.join(TMP, "osm.gpkg")
res = processing.run("biruni:downloadosm", {"EXTENT": "31.2340,31.2370,30.0430,30.0460 [EPSG:4326]", "DATA": 0,
                                            "OUTPUT": osm_out}, context=ctx, feedback=Fb())
osm_layer = QgsVectorLayer(osm_out, "osm")
check(res["COUNT"] == 1 and osm_layer.isValid() and osm_layer.featureCount() == 1, "OSM tool still reads an answer")
att, lic = data_rights.rights_of(osm_layer)
check("OpenStreetMap contributors" in att and "ODbL" in lic, f"OSM credit stored in the layer metadata ({att!r}, {lic!r})")
check(osm_layer.metadata().links() and "openstreetmap.org" in osm_layer.metadata().links()[0].url,
      "with a link to the licence")


def fake_boundaries(url, feedback=None, post=None, content_type=None):
    if "geoboundaries.org/api" in url:
        return json.dumps({"boundaryName": "Egypt", "boundaryType": "ADM1", "boundaryISO": "EGY",
                           "boundarySource": "OpenStreetMap, Wambacher",
                           "boundaryLicense": "Open Data Commons Open Database License 1.0",
                           "gjDownloadURL": "https://example.invalid/egy.geojson"}).encode()
    return json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"shapeName": "Giza"},
                                                                  "geometry": {"type": "Polygon", "coordinates": [
                                                                      [[31, 29], [32, 29], [32, 30], [31, 30],
                                                                       [31, 29]]]}}]}).encode()


open_data.http = fake_boundaries
gb_out = os.path.join(TMP, "gb.gpkg")
res = processing.run("biruni:downloadboundaries", {"COUNTRY": "EGY", "LEVEL": 1, "OUTPUT": gb_out}, context=ctx,
                     feedback=Fb())
gb = QgsVectorLayer(gb_out, "gb")
feat = next(gb.getFeatures())
check(feat["boundary_licence"].startswith("Open Data Commons Open Database") and "Wambacher" in feat["boundary_source"],
      "boundaries: the licence the API returned is a field of the layer")
att, lic = data_rights.rights_of(gb)
check("Wambacher" in att and "Open Database" in lic, f"boundaries: licence in the layer metadata ({lic!r})")
check(res["LICENCE"].startswith("Open Data Commons") and "CC BY 4.0" not in open_data.DownloadBoundaries.HELP,
      "boundaries: help text no longer promises CC BY 4.0 for everything")
open_data.http = real_http

# ============================================================== 4. ArcGIS: stand-in server
print("--- ArcGIS services")
from biruni.arcgis_services import connections, layers, offline, ui  # noqa: E402
from biruni.arcgis_services.busy import Cancelled, run_in_thread  # noqa: E402
from biruni.arcgis_services.rest import (AUTH_OAUTH, AUTH_TOKEN, Client, Connection, NeedsConfirmation,  # noqa: E402
                                         RestError)

port_file = os.path.join(TMP, "port")
server = subprocess.Popen([sys.executable, os.path.join(HERE, "arcgis_mock_server.py"), port_file])
for _ in range(200):
    if os.path.exists(port_file) and open(port_file).read().strip():
        break
    time.sleep(0.05)
HOST = f"http://127.0.0.1:{int(open(port_file).read())}"
ROOT = HOST + "/arcgis/rest/services"
try:
    parcels = ROOT + "/Parcels/FeatureServer/0"
    secure_url = ROOT + "/Secure/Assets/FeatureServer/0"
    anon = Client(Connection("Local", HOST + "/arcgis"))

    # ---- take offline again never throws away edits
    gpkg = os.path.join(TMP, "field.gpkg")
    table = offline.take_offline(anon, parcels, gpkg)
    lyr = QgsVectorLayer(f"{gpkg}|layername={table}", "x", "ogr")
    lyr.startEditing()
    fid = next(lyr.getFeatures()).id()
    lyr.changeAttributeValue(fid, lyr.fields().indexOf("use"), "MY-UNSYNCED-EDIT")
    check(lyr.commitChanges(), "an edit is made on the offline copy")
    lyr = None
    check(offline.pending(gpkg, table).count == 1, "one edit is waiting to be sent")
    try:
        offline.take_offline(anon, parcels, gpkg)
        check(False, "taking the layer offline again is refused while edits are not sent")
    except offline.OfflineError as e:
        check("not sent" in str(e), f"taking it offline again is refused while edits are not sent ({e})")
    check(offline.pending(gpkg, table).count == 1, "the edit is still there")
    said = []
    check(ui.take_offline_to_map(anon, parcels, gpkg, QgsProject(), "Parcels", said.append) is None and
          said and "not sent" in said[0], "the window says why (and adds nothing)")
    sync_conn = Connection("Local", HOST + "/arcgis")
    connections.save(sync_conn)
    offline.sync(anon, gpkg, table)
    check(offline.pending(gpkg, table).count == 0, "after the sync nothing is pending")
    again = offline.take_offline(anon, parcels, gpkg)
    check(again == table and offline.pending(gpkg, table).count == 0, "with nothing pending the copy can be refreshed")
    # a table with that name that is not an offline copy is never replaced
    other = os.path.join(TMP, "mine.gpkg")
    dso = ogr.GetDriverByName("GPKG").CreateDataSource(other)
    mine = dso.CreateLayer("Parcels", srs, ogr.wkbPoint)
    mine.CreateField(ogr.FieldDefn("keep", ogr.OFTString))
    fm = ogr.Feature(mine.GetLayerDefn())
    fm.SetField("keep", "my own data")
    fm.SetGeometry(ogr.CreateGeometryFromWkt("POINT(1 1)"))
    mine.CreateFeature(fm)
    dso = None
    try:
        offline.take_offline(anon, parcels, other)
        check(False, "someone else's table of the same name is refused")
    except offline.OfflineError as e:
        check("not an offline copy" in str(e), "someone else's table of the same name is refused")
    check(QgsVectorLayer(f"{other}|layername=Parcels", "m", "ogr").featureCount() == 1, "and it is untouched")

    # ---- the token travels in the body, never in the address
    class Rec:
        def __init__(self):
            self.reqs = []
            self.op = urllib.request.build_opener()

        def open(self, req, timeout=None):
            self.reqs.append((req.get_method(), req.full_url))
            return self.op.open(req, timeout=timeout)

    rec = Rec()
    tok_conn = Connection("Company", HOST + "/arcgis", auth=AUTH_TOKEN, username="editor", password="s3cret!")
    check(Client(tok_conn, opener=rec).info(secure_url).get("name") == "Assets", "signed-in request still works")
    secured = [r for r in rec.reqs if "/Secure/Assets" in r[1]]
    check(secured and all(m == "POST" for m, _u in secured) and not any("token=" in u for _m, u in rec.reqs),
          f"the token is sent in a POST body, not in the address ({[m for m, _u in secured]})")

    # ---- the password only goes to a safe sign-in address
    c1 = Connection("X", "https://gis.example.com/arcgis", auth=AUTH_TOKEN, username="u", password="p")
    cl1 = Client(c1)

    def problems(client, url):
        try:
            client.check_token_url(url)
            return None
        except NeedsConfirmation as e:
            return e.problems

    check(problems(cl1, "https://gis.example.com/arcgis/tokens/generateToken") is None, "same host over https is fine")
    check(problems(cl1, "http://gis.example.com/arcgis/tokens/generateToken") == ["insecure"],
          "an http sign-in address needs a yes")
    check(problems(cl1, "https://login.other.org/tokens") == ["host"], "another server needs a yes")
    check(problems(cl1, "http://login.other.org/tokens") == ["insecure", "host"], "both reasons are reported")
    check(problems(Client(Connection("L", HOST + "/arcgis")), HOST + "/arcgis/tokens/generateToken") is None,
          "this computer itself is fine over http")
    check(problems(Client(Connection("N", "https://gis.example.com/arcgis", verify_ssl=False)),
                   "https://gis.example.com/t") == ["certificate"], "an unchecked certificate needs a yes")
    check(problems(Client(Connection("A", "https://www.arcgis.com")), "https://org.maps.arcgis.com/sharing/rest/"
                   "generateToken") is None, "ArcGIS Online sign-in hosts are one family")
    cl1.approve_token_url("http://login.other.org/tokens")
    check(problems(cl1, "http://login.other.org/tokens") is None, "after a yes the same address is accepted")

    class Never:
        calls = 0

        def open(self, req, timeout=None):
            Never.calls += 1
            return io.BytesIO(json.dumps({"token": "tok", "expires": int(time.time() * 1000) + 3600000}).encode())

    c2 = Connection("Y", "https://gis.example.com/arcgis", auth=AUTH_TOKEN, username="u", password="p")
    cl2 = Client(c2, opener=Never())
    cl2._token_url = "http://login.other.org/tokens"
    try:
        cl2.generate_token()
        check(False, "the password is not sent before the user agreed")
    except NeedsConfirmation:
        check(Never.calls == 0, "the password is not sent before the user agreed")
    asked = []
    ui._confirm_token_url = lambda parent, e: asked.append(e.problems) or True
    check(ui.with_approval(None, cl2, cl2.generate_token) == "tok" and asked == [["insecure", "host"]] and Never.calls == 1,
          "the window asks once, then signs in")
    c3 = Connection("Z", "https://gis.example.com/arcgis", auth=AUTH_TOKEN, username="u", password="p")
    cl3 = Client(c3, opener=Never())
    cl3._token_url = "http://login.other.org/tokens"
    ui._confirm_token_url = lambda parent, e: False
    calls_before = Never.calls
    try:
        ui.with_approval(None, cl3, cl3.generate_token)
        check(False, "a no stops the sign-in")
    except RestError as e:
        check("not sent" in str(e) and Never.calls == calls_before, "a no stops the sign-in and nothing is sent")

    # ---- OAuth wait can be cancelled
    portal = Connection("Portal", HOST + "/portal", auth=AUTH_OAUTH, client_id="biruni-test-app")
    t0 = time.time()
    try:
        Client(portal).oauth_login(lambda url: None, wait=30, cancelled=lambda: True)
        check(False, "cancelling the browser wait raises")
    except RestError as e:
        check("cancelled" in str(e) and time.time() - t0 < 5, "cancelling the browser wait returns at once")

    # ---- work off the window thread, with Cancel
    check(run_in_thread(None, "x", lambda ctl: 42) == 42, "a thread job returns its result")
    try:
        run_in_thread(None, "x", lambda ctl: (_ for _ in ()).throw(RestError("boom")))
        check(False, "errors of the job come back")
    except RestError as e:
        check(str(e) == "boom", "errors of the job come back to the caller")
    from qgis.PyQt.QtCore import QTimer  # noqa: E402
    from qgis.PyQt.QtWidgets import QApplication, QMessageBox, QProgressDialog, QPushButton  # noqa: E402

    def press_cancel():
        for w_ in QApplication.topLevelWidgets():
            if isinstance(w_, QProgressDialog) and w_.isVisible():
                w_.findChild(QPushButton).click()    # the Cancel button

    def slow(ctl):
        for _ in range(200):
            time.sleep(0.02)
            ctl.check()
        return "finished"

    QTimer.singleShot(900, press_cancel)
    t0 = time.time()
    try:
        run_in_thread(None, "slow", slow)
        check(False, "Cancel stops the wait")
    except Cancelled:
        check(time.time() - t0 < 3.5, f"Cancel stops the wait ({time.time() - t0:.1f} s of 4)")

    # ---- Sign In to Services Again says what happened
    connections.save(tok_conn)
    project = QgsProject()
    secured_layer = layers.make_layer(Client(tok_conn), secure_url)
    project.addMapLayer(secured_layer)
    msgs = []

    def wait_msgs(n):
        for _ in range(400):
            QgsApplication.processEvents()
            if len(msgs) >= n:
                break
            time.sleep(0.02)

    layers._SIGNED.clear()
    ui.refresh_service_tokens(project=project, say=lambda text, level: msgs.append((level, text)))
    wait_msgs(1)
    check(msgs and msgs[0][0] == 0 and "All 1 service layers are signed in" in msgs[0][1], f"sign-in again: result told ({msgs})")
    connections.save(Connection("Bad2", HOST + "/arcgis", auth=AUTH_TOKEN, username="editor", password="nope"))
    secured_layer.setCustomProperty(layers.PROP_CONN, "Bad2")
    layers._SIGNED.clear()
    msgs.clear()
    ui.refresh_service_tokens(project=project, say=lambda text, level: msgs.append((level, text)))
    wait_msgs(1)
    check(msgs and msgs[0][0] == 1 and "0 of 1" in msgs[0][1] and "user name and password" in msgs[0][1],
          f"sign-in again: a failure says what to check ({msgs})")
    msgs.clear()
    ui.refresh_service_tokens(project=QgsProject(), say=lambda text, level: msgs.append((level, text)))
    check(msgs and "no ArcGIS service layers" in msgs[0][1], "sign-in again: a project without service layers says so")
    # OAuth connection with no sign-in yet: the browser is opened (asked first), then the layer is signed in
    connections.save(Connection("OA", HOST + "/arcgis", auth=AUTH_OAUTH, client_id="biruni-test-app"))
    secured_layer.setCustomProperty(layers.PROP_CONN, "OA")
    layers._SIGNED.clear()
    msgs.clear()
    real_question = QMessageBox.question
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    opened = []
    ui.refresh_service_tokens(project=project, say=lambda text, level: msgs.append((level, text)),
                              open_browser=lambda url: opened.append(url) or urllib.request.urlopen(url).read())
    wait_msgs(1)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.No)
    check(opened and msgs and msgs[0][0] == 0, f"sign-in again: OAuth connections go through the browser ({msgs})")
    layers._SIGNED.clear()
    connections.delete("OA")
    connections.save(Connection("OA2", HOST + "/arcgis", auth=AUTH_OAUTH, client_id="biruni-test-app"))
    secured_layer.setCustomProperty(layers.PROP_CONN, "OA2")
    msgs.clear()
    ui.refresh_service_tokens(project=project, say=lambda text, level: msgs.append((level, text)))
    wait_msgs(1)
    QMessageBox.question = real_question
    check(msgs and msgs[0][0] == 1 and "browser" in msgs[0][1] and "OA2" in msgs[0][1],
          f"sign-in again: declining the browser is told clearly ({msgs})")
finally:
    server.terminate()

# ============================================================== 5. cadastre
print("--- cadastre")
check(cl._get(WEB + "/cad.json") == b'{"ok": 1}', "cadastre requests go through the QGIS network stack")
try:
    cl.fetch(WEB + "/cad.json")
    check(False, "a cadastre service without https is refused")
except cl.CadastreError as e:
    check("https" in str(e), "a cadastre service without https is refused")
try:
    cl._get(WEB + "/nothing")
    check(False, "an error answer is a readable message")
except cl.CadastreError as e:
    check("did not answer" in str(e), "an error answer is a readable message")
import biruni.regions as regions  # noqa: E402

regions.set_country("PL")
check(cl._default_service() == [c.cc for c in cl.available_connectors()].index("PL"),
      "the user's own country is pre-selected when it is connected")
regions.set_country("EG")
check(cl._default_service() is None, "Egypt: nothing is pre-selected (no French default)")
alg = QgsApplication.processingRegistry().algorithmById("biruni:cadastrelookup")
check(alg.parameterDefinition("SERVICE").defaultValue() is None and "For other countries" in alg.shortHelpString(),
      "the tool says which countries are connected and what to do for the others")
res_ok = True
try:
    processing.run("biruni:cadastrelookup", {"REFERENCE": "75056 AB 0001", "OUTPUT": "memory:"}, context=ctx,
                   feedback=Fb())
    res_ok = False
except Exception as e:  # noqa: BLE001
    res_ok = "Choose the cadastre service" in str(e)
check(res_ok, "no service chosen: a clear message, nothing asked of any country")
regions.set_country(None)

# ============================================================== 6. KML, .mxd, Excel report
print("--- files")
from biruni.share import kml_tour  # noqa: E402

empty = os.path.join(TMP, "empty.kml")
open(empty, "w").write('<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>x</name>'
                       '</Document></kml>')
broken = os.path.join(TMP, "broken.kml")
open(broken, "w").write("not xml at all")
good = os.path.join(TMP, "ok.kml")
open(good, "w", encoding="utf-8").write(
    '<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><Folder><name>pts'
    '</name><Placemark><name>a</name><Point><coordinates>31.2,30.0,0</coordinates></Point></Placemark></Folder>'
    '</Document></kml>')
gdal.UseExceptions()
ogr.UseExceptions()
check(kml_tour.import_kml(empty, QgsProject(), add=False) == [] and kml_tour.import_kml(broken, QgsProject(),
                                                                                         add=False) == [],
      "empty and broken KML give no layers (also with GDAL exceptions on)")
check(len(kml_tour.import_kml(good, QgsProject(), add=False)) == 1, "a good KML still opens")
gdal.DontUseExceptions()
ogr.DontUseExceptions()


class Bar:
    def __init__(self):
        self.msgs = []

    def pushWarning(self, title, text):  # noqa: N802
        self.msgs.append(("warning", text))

    def pushSuccess(self, title, text):  # noqa: N802
        self.msgs.append(("success", text))


class FakeIface:
    def __init__(self):
        from qgis.gui import QgsMapCanvas
        self.bar, self.canvas = Bar(), QgsMapCanvas()

    def messageBar(self):  # noqa: N802
        return self.bar

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def mainWindow(self):  # noqa: N802
        return None


class FakePlugin:
    def __init__(self):
        self.iface = FakeIface()
        self.mw = None


from biruni import trends_ui  # noqa: E402
from qgis.PyQt.QtWidgets import QFileDialog  # noqa: E402

pl = FakePlugin()
real_open = QFileDialog.getOpenFileName
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (empty, ""))
trends_ui.import_kml(pl)
check(pl.iface.bar.msgs and pl.iface.bar.msgs[-1][0] == "warning" and "No layer could be opened" in pl.iface.bar.msgs[-1][1],
      f"an empty KML is a warning, not a success ({pl.iface.bar.msgs})")
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (good, ""))
trends_ui.import_kml(pl)
check(pl.iface.bar.msgs[-1][0] == "success" and not pl.iface.canvas.extent().isNull(),
      "a good KML is a success and the map shows it")
QFileDialog.getOpenFileName = real_open
for lyr_ in list(QgsProject.instance().mapLayers().values()):
    QgsProject.instance().removeMapLayer(lyr_)

from biruni.arcgis import mxd, reader  # noqa: E402
import struct  # noqa: E402

END = 0xFFFFFFFE
hdr = bytearray(512)
hdr[:8] = bytes.fromhex("D0CF11E0A1B11AE1")
struct.pack_into("<H", hdr, 30, 9)
struct.pack_into("<H", hdr, 32, 6)
struct.pack_into("<8I", hdr, 44, 1, 0, 0, 4096, END, 5, END, 0)     # 5 mini-FAT sectors that are not there
struct.pack_into("<109I", hdr, 76, *([1] + [0xFFFFFFFF] * 108))
dirsec = bytearray(512)
nm = "Root Entry".encode("utf-16-le") + b"\0\0"
dirsec[:len(nm)] = nm
struct.pack_into("<H", dirsec, 64, len(nm))
dirsec[66] = 5
struct.pack_into("<3I", dirsec, 68, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF)
struct.pack_into("<IQ", dirsec, 116, END, 0)
fat = bytearray(512)
struct.pack_into("<128I", fat, 0, END, END, *([0xFFFFFFFF] * 126))
crafted = os.path.join(TMP, "crafted.mxd")
open(crafted, "wb").write(bytes(hdr) + bytes(dirsec) + bytes(fat))
try:
    mxd.read_mxd(crafted)
    check(False, "a damaged .mxd is an MxdError")
except mxd.MxdError as e:
    check("damaged" in str(e), "a damaged .mxd is an MxdError, never a raw struct error")
try:
    reader.list_maps(crafted)
    check(False, "the reader reports a damaged .mxd")
except reader.ArcGISError as e:
    check("could not be read" in str(e), "the reader reports a damaged .mxd with a message the user can read")

from biruni.migrate import report, scanner  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

it = scanner.Item(path=r"C:\data\=1+1.mxd", kind="project", status="ok", score=100, note="=HYPERLINK(\"http://x\")")
xl = os.path.join(TMP, "report.xlsx")
report.write_excel(scanner.ScanResult(folders=["C:\\data"], items=[it], seconds=1.0), xl)
ws = load_workbook(xl)["Items"]
cells = [c for row in ws.iter_rows(min_row=2, max_row=2) for c in row]
check(all(c.data_type != "f" for c in cells) and any(c.value == "=1+1.mxd" and c.data_type == "s" for c in cells),
      "the readiness report keeps =1+1.mxd as text, not a formula")
check(any(c.value.startswith("=HYPERLINK") and c.data_type == "s" for c in cells if isinstance(c.value, str)),
      "and the note too")

# ============================================================== 7. Excel / CSV to Points
print("--- Excel to Points")
from biruni import smart_table as st  # noqa: E402

check(st.parse_number("1,234,567") == 1234567.0 and st.parse_number("1,234,567.5") == 1234567.5,
      "thousands separators are read")
check(st.parse_number("1.234,56") == 1234.56 and st.parse_number("1.234.567") == 1234567.0,
      "the European way too (it was 1.23456)")
check(st.parse_number("0,123") == 0.123 and st.parse_number("12,5") == 12.5, "decimal commas still work")
check(st.parse_number("1,234") is None, "a lone '1,234' stays undecided (thousands or decimals)")
rows = [["id", "E", "N", "Lon"], ["a", "500,123", "3,321,456", "31,234"], ["b", "612,456", "3,300,100.5", "31,500"],
        ["c", "499,999", "3,100,000", "32,1"]]
h, d = st.split_header(rows)
check([r[2] for r in d] == ["3,321,456", "3,300,100.5", "3,100,000"] and st.parse_number(d[0][2]) == 3321456.0,
      "a column of grouped northings is read")
check(d[0][3] == "31.234" and d[1][3] == "31.500", "decimal-comma column decides the ambiguous '31,234'")
rows2 = [["id", "E", "N"], ["a", "500,123", "3,321,456"], ["b", "1,234,567", "3,300,100"]]
h2, d2 = st.split_header(rows2)
check(st.parse_number(d2[0][1]) == 500123.0, "grouped column: the ambiguous '500,123' is thousands")
det = st.detect(h2, d2)
loc = st.locate(d2, det)
check(len(loc.rows) == 2, f"the grouped easting/northing rows are located ({det.mode}, {len(loc.rows)} rows)")

from biruni import smart_table_dialog as std  # noqa: E402
from qgis.core import QgsCoordinateReferenceSystem  # noqa: E402

csv_path = os.path.join(TMP, "pts.csv")
open(csv_path, "w", encoding="utf-8").write("name,lat,lon\nA,30.04,31.23\nB,30.05,31.24\n")
dlg = std.SmartTableDialog(FakePlugin(), csv_path)
dlg.crs.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
check("GeoPackage" in dlg.into_project.text() and dlg.into_project.isChecked(),
      "without a project folder the dialog offers to save a GeoPackage, on by default")
before = len(QgsProject.instance().mapLayers())
real_save = QFileDialog.getSaveFileName
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
dlg._add()
check(len(QgsProject.instance().mapLayers()) == before, "no file chosen: nothing is added")
target = os.path.join(TMP, "points.gpkg")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (target, ""))
dlg._add()
added = list(QgsProject.instance().mapLayers().values())
check(os.path.exists(target) and added and "points.gpkg" in added[-1].source() and added[-1].featureCount() == 2,
      "the points are saved in the chosen GeoPackage")
check(dlg.iface.bar.msgs[-1][0] == "success", "saved: a plain success message")
dlg2 = std.SmartTableDialog(FakePlugin(), csv_path)
dlg2.crs.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
dlg2.into_project.setChecked(False)
dlg2._add()
check(dlg2.iface.bar.msgs[-1][0] == "warning" and "temporary" in dlg2.iface.bar.msgs[-1][1],
      "a temporary layer says so")
QFileDialog.getSaveFileName = real_save

# ============================================================== 8. run arcpy: trust prompt
print("--- arcpy trust")
from biruni.algorithms import run_arcpy_script as ras  # noqa: E402

script = os.path.join(TMP, "hello.py")
open(script, "w").write("import arcpy\narcpy.AddMessage('hello')\n")
alg = QgsApplication.processingRegistry().algorithmById("biruni:runarcpyscript")
fb4 = Fb()
results, ok = alg.run({"SCRIPT": script}, QgsProcessingContext(), fb4)
check(not ok and not ras.is_trusted(ras.script_fingerprint(script)), "an unconfirmed script does not run")
results, ok = alg.run({"SCRIPT": script, "TRUSTED": True}, QgsProcessingContext(), fb4)
check(not ok and not ras.is_trusted(ras.script_fingerprint(script)), "a parameter cannot confirm a script")
from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402

seen = []
real_exec, QMessageBox.exec = QMessageBox.exec, lambda box: seen.append((box.informativeText(), box.defaultButton().text()))
check(ras.confirm_script(script, None) is False and script in seen[0][0] and seen[0][1] == "Do not run",
      'the question shows the full path and "Do not run" is the default')
QMessageBox.exec = real_exec
ras._window, ras.confirm_script = (lambda: True), (lambda path, window: True)      # the user says yes
results, ok = alg.run({"SCRIPT": script}, QgsProcessingContext(), fb4)
check(ok and ras.is_trusted(ras.script_fingerprint(script)), "confirming runs it and remembers the file")
results, ok = alg.run({"SCRIPT": script}, QgsProcessingContext(), fb4)
check(ok, "the same file runs without asking again")
open(script, "a").write("# changed\n")
ras.confirm_script = lambda path, window: False                    # asked again, and the user says no
results, ok = alg.run({"SCRIPT": script}, QgsProcessingContext(), fb4)
check(not ok, "a changed file asks again")
# a model: the file carries the parameters, so its step never confirms, window or not
from qgis.core import QgsProcessingModelAlgorithm, QgsProcessingModelChildAlgorithm, QgsProcessingModelChildParameterSource  # noqa: E402,E501

model = QgsProcessingModelAlgorithm("tidy", "g")
step = QgsProcessingModelChildAlgorithm("biruni:runarcpyscript")
step.setChildId("run")
step.addParameterSources("SCRIPT", [QgsProcessingModelChildParameterSource.fromStaticValue(script)])
step.addParameterSources("TRUSTED", [QgsProcessingModelChildParameterSource.fromStaticValue(True)])
model.addChildAlgorithm(step)
asked = []
ras.confirm_script = lambda path, window: asked.append(path) or True
fb5 = Fb()
results, ok = model.run({}, QgsProcessingContext(), fb5)
check(not ok and not asked and not ras.is_trusted(ras.script_fingerprint(script)),
      "a model's step is refused for an unconfirmed script, without a question")
ras.remember_trusted(ras.script_fingerprint(script), script)
results, ok = model.run({}, QgsProcessingContext(), Fb())
check(ok, "a model runs a script that was confirmed before")
open(script, "a").write("# changed again\n")
ras.confirm_script = lambda path, window: False
results, ok = alg.run({"SCRIPT": script}, QgsProcessingContext(), fb4)
check(not ok and not ras.is_trusted(ras.script_fingerprint(script)), '"Do not run" runs nothing')

# ============================================================== 9. ribbon tooltips
print("--- ribbon tooltips")
from biruni import command_tips, ribbon  # noqa: E402
from biruni.commands import CATALOG  # noqa: E402

check(all(cid in CATALOG for cid in command_tips.TIPS), "every tooltip belongs to a real command")
check(command_tips.tip_for(CATALOG["cadastre_lookup"]).startswith("Official cadastre services of France"),
      "Data tab commands get their sentence")
check(command_tips.tip_for(CATALOG["dashboard"]) == CATALOG["dashboard"].tip and CATALOG["dashboard"].tip,
      "a command's own tip= comes first")
tip = ribbon.button_tooltip("Readiness Scan", "Checks your ArcGIS folders.")
check("Readiness Scan" in tip and "Checks your ArcGIS folders." in tip and tip.startswith("<"), "tooltip has name and sentence")
check(ribbon.button_tooltip("Save", "") == "Save", "a command without a sentence keeps the plain tooltip")

print()
shutil_ok = True
try:
    web.shutdown()
except Exception:  # noqa: BLE001
    shutil_ok = False
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
for f_ in failures:
    print("  -", f_)
QgsApplication.processingRegistry().removeProvider(provider)
sys.exit(1 if failures else 0)
