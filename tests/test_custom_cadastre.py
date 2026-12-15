"""Tests for own/custom cadastre & parcel services (regions/custom_cadastre.py, algorithms/cadastre_lookup.py).

No network: uses fake openers only. Covers:
* no address shipped by default
* https-only validation (rejects http://, embedded credentials, tokens in URL, unsafe field names)
* ArcGIS REST feature layer lookup by reference (GeoJSON & Esri JSON) and by point
* WFS lookup by reference (OGC Filter XML) and by point (BBOX + contains)
* response size cap and XXE/DOCTYPE refusal
* integration into cadastre_lookup.available_connectors() and CustomCadastreDialog

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_custom_cadastre.py
"""
import json
import os
import sys
import tempfile
import urllib.parse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_custom_cad_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsProject, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni.algorithms import cadastre_lookup as cl  # noqa: E402
from biruni.regions import custom_cadastre as cc  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# 1. Ships NO address
check(cc.load_services() == [], "ships no default cadastre address")

# 2. Validation rules: https only, no credentials/tokens in URL, safe field names
for bad_url, desc in (
    ("http://gis.example.test/FeatureServer/0", "http:// rejected"),
    ("file:///C:/parcels.shp", "file:// rejected"),
    ("https://user:secret@gis.example.test/FeatureServer/0", "embedded credentials rejected"),
    ("https://gis.example.test/FeatureServer/0?token=abc", "token in URL rejected"),
    ("", "empty URL rejected"),
):
    try:
        cc.validate_https_url(bad_url)
        check(False, desc)
    except ValueError:
        check(True, desc)

try:
    cc.validate_field_name("PARCEL; DROP TABLE")
    check(False, "SQL-like field name rejected")
except ValueError:
    check(True, "SQL-like field name rejected")

try:
    cc.validate_service(cc.CustomService("", "Bad WFS", cc.KIND_WFS, "https://wfs.example.test/ows", "ref", typename=""))
    check(False, "WFS without typename rejected")
except ValueError:
    check(True, "WFS without typename rejected")

# 3. Save ArcGIS REST custom service & verify no password stored anywhere
arc_svc = cc.upsert_service(cc.CustomService(
    id="", name="Office Parcels", kind=cc.KIND_ARCGIS,
    url="https://gis.example.test/arcgis/rest/services/Land/FeatureServer/0",
    ref_field="PARCEL_NO", label_field="OWNER_AR", area_field="OFFICIAL_AREA",
    arcgis_conn="OfficePortal",
))
loaded = cc.load_services()
check(len(loaded) == 1 and loaded[0].id == arc_svc.id, "ArcGIS custom service saved and reloaded")
raw_settings = QgsSettings().value(cc.SETTINGS_KEY, "")
check("password" not in raw_settings.lower() and "secret" not in raw_settings.lower(),
      "no password stored in custom service settings")

# 4. ArcGIS REST lookup by reference (GeoJSON) + SQL quote escaping
seen_urls = []
geo_resp = json.dumps({
    "type": "FeatureCollection",
    "features": [{
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [[[31.20, 30.00], [31.21, 30.00], [31.21, 30.01], [31.20, 30.01], [31.20, 30.00]]]},
        "properties": {"PARCEL_NO": "A'101", "OWNER_AR": "شركة النيل", "OFFICIAL_AREA": 1250.0},
    }]
}).encode("utf-8")


def fake_arc_geo(url):
    seen_urls.append(url)
    return geo_resp


con_arc = cc.make_connector(arc_svc)
parcels = con_arc.lookup_reference("A'101", get=fake_arc_geo)
check(len(parcels) == 1 and parcels[0].reference == "A'101" and parcels[0].label == "شركة النيل"
      and parcels[0].official_area == 1250.0, "ArcGIS GeoJSON lookup by reference returns exact parcel")
qs = urllib.parse.parse_qs(urllib.parse.urlparse(seen_urls[-1]).query)
check(qs["where"][0] == "PARCEL_NO = 'A''101'", f"single quote escaped safely in where clause ({qs['where']})")

# Esri JSON response format (rings + attributes) + point lookup
esri_resp = json.dumps({
    "features": [{
        "geometry": {"rings": [[[31.20, 30.00], [31.21, 30.00], [31.21, 30.01], [31.20, 30.01], [31.20, 30.00]]]},
        "attributes": {"PARCEL_NO": "B-202", "OWNER_AR": "مكتب الرياض", "OFFICIAL_AREA": 900.0},
    }]
}).encode("utf-8")
parcels_pt = con_arc.lookup_point(31.205, 30.005, get=lambda u: esri_resp)
check(len(parcels_pt) == 1 and parcels_pt[0].reference == "B-202" and parcels_pt[0].official_area == 900.0,
      "ArcGIS Esri JSON point lookup parses rings and attributes")

# 5. WFS custom service: lookup by reference & point + size cap + XXE refusal
wfs_svc = cc.upsert_service(cc.CustomService(
    id="", name="City WFS", kind=cc.KIND_WFS,
    url="https://wfs.example.test/geoserver/wfs",
    typename="city:parcels", ref_field="parcel_id", label_field="district", area_field="area_sqm",
    authcfg="auth001",
))
con_wfs = cc.make_connector(wfs_svc)
wfs_urls = []
wfs_geo = json.dumps({
    "type": "FeatureCollection",
    "features": [{
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [[[46.60, 24.70], [46.61, 24.70], [46.61, 24.71], [46.60, 24.71], [46.60, 24.70]]]},
        "properties": {"parcel_id": "R-55", "district": "العليا", "area_sqm": 600.0},
    }]
}).encode("utf-8")


def fake_wfs(url):
    wfs_urls.append(url)
    return wfs_geo


wp = con_wfs.lookup_reference("R-55", get=fake_wfs)
check(len(wp) == 1 and wp[0].reference == "R-55" and wp[0].label == "العليا" and wp[0].official_area == 600.0,
      "WFS lookup by reference returns exact parcel")
wqs = urllib.parse.parse_qs(urllib.parse.urlparse(wfs_urls[-1]).query)
check("PropertyIsEqualTo" in wqs["filter"][0] and "R-55" in wqs["filter"][0] and wqs["typeNames"][0] == "city:parcels",
      "WFS query carries OGC Filter and typeNames")

wp_pt = con_wfs.lookup_point(46.605, 24.705, get=fake_wfs)
check(len(wp_pt) == 1 and wp_pt[0].reference == "R-55", "WFS point lookup filters containing parcel")

# Oversized response rejected
try:
    con_wfs.lookup_reference("R-55", get=lambda u: b"x" * (cc.MAX_RESPONSE_BYTES + 10))
    check(False, "response over 10 MB rejected")
except cl.CadastreError:
    check(True, "response over 10 MB rejected")

# XXE / DOCTYPE in WFS XML refused
xxe = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><wfs:FeatureCollection/>'
try:
    con_wfs.lookup_reference("R-55", get=lambda u: xxe)
    check(False, "XXE/DOCTYPE WFS response refused")
except cl.CadastreError:
    check(True, "XXE/DOCTYPE WFS response refused")

# Field discovery (offline fake opener)
fields_arc = cc.inspect_fields(
    arc_svc.url, cc.KIND_ARCGIS,
    get=lambda u: json.dumps({"fields": [{"name": "OBJECTID"}, {"name": "PARCEL_NO"}, {"name": "OWNER_AR"}]}).encode())
check(fields_arc == ["OBJECTID", "PARCEL_NO", "OWNER_AR"], f"ArcGIS field discovery works ({fields_arc})")

# 6. Integration into cadastre_lookup.available_connectors()
avail_ids = [c.id for c in cl.available_connectors()]
check(arc_svc.id in avail_ids and wfs_svc.id in avail_ids,
      f"saved custom services appear in cadastre_lookup.available_connectors() ({avail_ids})")

# 7. Dialog smoke test
dlg = cc.CustomCadastreDialog(None)
check(dlg.list.count() == 2, f"CustomCadastreDialog lists both saved services ({dlg.list.count()})")
dlg.close()

# Clean up settings so profile stays clean
cc.save_services([])
check(cc.load_services() == [], "services cleaned up")

QgsProject.instance().clear()
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
