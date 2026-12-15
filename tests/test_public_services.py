"""Tests for vetted free public map services (public_services.py).

No network: verifies https-only, commercial-use-allowed catalogue (NASA GIBS,
USGS, Copernicus), URI building for XYZ/WMS, licence and attribution
stamped into layer metadata, and PublicServicesDialog filtering/display.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_public_services.py
"""
import os
import sys
import tempfile
import urllib.parse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_pubsvc_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsProject  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import public_services as ps  # noqa: E402
from biruni.algorithms import data_rights  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# 1. Catalogue integrity
groups = {s.group for s in ps.CATALOGUE}
check({"NASA GIBS", "USGS", "Copernicus"} <= groups, f"Covers NASA GIBS, USGS and Copernicus ({groups})")
check(all(urllib.parse.urlparse(s.url).scheme == "https" for s in ps.CATALOGUE), "every service URL is https://")
check(all(s.commercial_ok for s in ps.CATALOGUE), "every service allows commercial use")
check(all(s.licence and s.attribution and s.terms_url for s in ps.CATALOGUE),
      "every service carries licence, attribution and terms URL")
check(all("non-commercial" not in s.licence.lower() for s in ps.CATALOGUE), "no non-commercial-only licence")

# 2. URI building (XYZ, WMS) and rejections
xyz = ps.BY_ID["nasa_gibs_bluemarble"]
uri_xyz = ps.build_layer_uri(xyz)
check(uri_xyz.startswith("type=xyz&url=https%3A%2F%2Fgibs.earthdata.nasa.gov"), f"XYZ URI built cleanly ({uri_xyz[:60]})")

wms = ps.PublicService("w1", "W", "X", "WMS", "https://example.test/wms", "G", "d", "p", "PD", "a", "https://t",
                       layer_name="LAYER_1")
uri_wms = ps.build_layer_uri(wms)
check("layers=LAYER_1" in uri_wms and "example.test/wms" in uri_wms, "WMS URI built cleanly")

cover = ps.BY_ID["copernicus_worldcover"]
check("mapproxy.terrascope.be" in ps.build_layer_uri(cover) and cover.zmax == 14, "WorldCover tiles use the live server")

# Reject http:// and non-commercial service
bad_http = ps.PublicService("b1", "Bad", "X", "XYZ", "http://example.test/{z}/{x}/{y}", "G", "d", "p", "PD", "a", "https://t")
try:
    ps.build_layer_uri(bad_http)
    check(False, "http:// public service rejected")
except ValueError:
    check(True, "http:// public service rejected")

bad_nc = ps.PublicService("b2", "BadNC", "X", "XYZ", "https://example.test/{z}/{x}/{y}", "G", "d", "p", "NC", "a", "https://t",
                          commercial_ok=False)
try:
    ps.build_layer_uri(bad_nc)
    check(False, "non-commercial service rejected")
except ValueError:
    check(True, "non-commercial service rejected")

# 3. Layer creation stamps attribution & licence into QGIS layer metadata (XYZ creates without live fetch)
lyr = ps.create_service_layer(xyz)
attr, lic = data_rights.rights_of(lyr)
check("NASA" in attr and "Public Domain" in lic, f"Metadata stamped into layer: attr={attr!r}, lic={lic!r}")
check(lyr.customProperty("biruni/public_service_id") == "nasa_gibs_bluemarble", "service id stored on layer")
del lyr

# 4. Dialog filtering & metadata display
dlg = ps.PublicServicesDialog(None)
check(dlg.tree.topLevelItemCount() == len(ps.CATALOGUE), f"Dialog lists all {len(ps.CATALOGUE)} vetted services")
check(bool(dlg.lic_lbl.text()) and bool(dlg.attr_lbl.text()), "Dialog displays licence and attribution for selection")
dlg.group_combo.setCurrentIndex(dlg.group_combo.findData("USGS"))
check(dlg.tree.topLevelItemCount() == 3, f"USGS filter shows 3 services ({dlg.tree.topLevelItemCount()})")
dlg.group_combo.setCurrentIndex(0)
dlg.filter_edit.setText("WorldCover")
check(dlg.tree.topLevelItemCount() == 1, f"Text filter 'WorldCover' shows 1 service ({dlg.tree.topLevelItemCount()})")
dlg.filter_edit.setText("no_such_service_xyz")
check(dlg.tree.topLevelItemCount() == 0 and not dlg.add_btn.isEnabled(), "Empty filter disables Add button")
dlg.close()

QgsProject.instance().clear()
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
