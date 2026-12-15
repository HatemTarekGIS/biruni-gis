"""Tests for clipboard paste in Excel/CSV to Points (smart_table.py, smart_table_dialog.py).

Covers: cells copied from Excel (TSV), WKT lines, 'lat, lon' lines, Google Maps
links (coordinates in the URL only, no network, including !3d!4d and short-link
rejection), saving into the project GeoPackage, and empty/broken input.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_smart_table_paste.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_paste_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import project as bp, smart_table as st, smart_table_dialog as std  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def close(a, b, tol=1e-5):
    return a is not None and abs(a - b) <= tol


WGS = QgsCoordinateReferenceSystem("EPSG:4326")

# 1. Excel TSV cells (with Arabic text and quoted multiline cell)
tsv = 'الاسم\tLatitude\tLongitude\tNotes\n"محطة 1\nفرعي"\t30.0444\t31.2357\tCairo\nمحطة 2\t24.7136\t46.6753\tRiyadh\n'
rows = st.read_text_rows(tsv)
h, d = st.split_header(rows)
det = st.detect(h, d)
lyr, loc = st.build_layer(h, d, det, WGS, "excel_paste")
check(det.mode == st.GEOGRAPHIC and lyr.featureCount() == 2 and not loc.failed, "Excel TSV paste -> 2 points")
f0 = next(lyr.getFeatures())
check(close(f0.geometry().asPoint().x(), 31.2357) and close(f0.geometry().asPoint().y(), 30.0444)
      and "محطة 1" in f0["الاسم"], "Excel TSV coordinates and Arabic multiline cell preserved")

# 2. WKT lines (commas inside WKT must not break parsing)
wkt_text = "POLYGON((31.0 30.0, 31.1 30.0, 31.1 30.1, 31.0 30.1, 31.0 30.0))\nPOLYGON((32.0 30.0, 32.1 30.0, 32.1 30.1, 32.0 30.1, 32.0 30.0))\n"
rows = st.read_text_rows(wkt_text)
h, d = st.split_header(rows)
det = st.detect(h, d)
lyr, loc = st.build_layer(h, d, det, WGS, "wkt_paste")
check(det.mode == st.WKT and lyr.featureCount() == 2 and not loc.failed, "WKT polygon lines parsed intact")

# 3. Plain "lat, lon" lines (must preserve lat=y, lon=x order!)
pair_text = "30.0444, 31.2357\n24.7136, 46.6753\n"
rows = st.read_text_rows(pair_text)
h, d = st.split_header(rows)
det = st.detect(h, d)
lyr, loc = st.build_layer(h, d, det, WGS, "pair_paste")
check(det.mode == st.PAIR and lyr.featureCount() == 2, "lat, lon lines detected as pair mode")
pts = [(f.geometry().asPoint().x(), f.geometry().asPoint().y()) for f in lyr.getFeatures()]
check(close(pts[0][0], 31.2357) and close(pts[0][1], 30.0444)
      and close(pts[1][0], 46.6753) and close(pts[1][1], 24.7136),
      f"lat, lon order preserved (got {pts})")

# 4. Google Maps links (including !3d!4d pin coords taking priority over viewport @, plus short link skipped)
gmaps_text = (
    "https://www.google.com/maps/place/Cairo/@29.9,31.0,12z/data=!3m1!4b1!4m6!3m5!1s0x0!8m2!3d30.0444!4d31.2357\n"
    "https://maps.google.com/?q=24.7136,46.6753\n"
    "https://maps.app.goo.gl/shortWithoutCoords\n"
)
rows = st.read_text_rows(gmaps_text)
h, d = st.split_header(rows)
det = st.detect(h, d)
lyr, loc = st.build_layer(h, d, det, WGS, "gmaps_paste")
check(det.mode == st.PAIR and lyr.featureCount() == 2 and len(loc.failed) == 1,
      f"Google Maps links: 2 located, 1 short link skipped (no network) ({lyr.featureCount()}, failed={loc.failed})")
pts = [(f.geometry().asPoint().x(), f.geometry().asPoint().y()) for f in lyr.getFeatures()]
check(close(pts[0][0], 31.2357) and close(pts[0][1], 30.0444),
      f"!3d!4d pin coordinates preferred over viewport @ (got {pts[0]})")

# 5. Dialog paste + save directly into the open project GeoPackage
work = tempfile.mkdtemp(prefix="biruni_paste_prj_")
root, qgz, gpkg = bp.create_folder_structure(work, "FieldSurvey")
prj = QgsProject.instance()
prj.clear()
prj.write(qgz)

dlg = std.SmartTableDialog(None)
check(dlg.into_project.isChecked(), "Save into project database checked by default")
ok = dlg.load_text("30.0444, 31.2357\n30.0555, 31.2456\n", name="ClipboardSites")
check(ok and dlg.ok.isEnabled(), "SmartTableDialog.load_text enables Add button")
dlg._add()
check(dlg.layer is not None and dlg.layer.isValid() and dlg.layer.featureCount() == 2, "pasted layer added to project")
check(dlg.layer.providerType() == "ogr" and os.path.normcase(gpkg) in os.path.normcase(dlg.layer.source()),
      f"pasted layer saved in project GeoPackage ({dlg.layer.source()})")
dlg.close()

# 6. Empty and broken/non-coordinate clipboard input
dlg2 = std.SmartTableDialog(None)
check(dlg2.load_text("   \n\n  ") is False and not dlg2.ok.isEnabled(), "empty clipboard text rejected honestly")
check(dlg2.load_text("Name\tPhone\nAli\t0100\nOmar\t0111\n") is True and not dlg2.ok.isEnabled(),
      "non-coordinate pasted table disables Add button")
dlg2.close()

prj.clear()
shutil.rmtree(work, ignore_errors=True)
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
