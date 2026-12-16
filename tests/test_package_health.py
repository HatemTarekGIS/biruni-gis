"""Tests for Project Health before Package (project_doctor.py, project_doctor_dialog.py, project_package.py).

Covers: listing web services, files outside the project folder, broken sources,
non-standard fonts (layer labels + print layouts), and external SVG files
(marker symbols + layout pictures) before a ZIP is written, plus clean project
and UI dialog verification.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_package_health.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_pkgh_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsLayoutItemLabel,  # noqa: E402
                       QgsLayoutItemPicture, QgsMarkerSymbol, QgsPalLayerSettings, QgsPointXY, QgsPrintLayout,
                       QgsProject, QgsRasterLayer, QgsSingleSymbolRenderer, QgsSvgMarkerSymbolLayer, QgsTextFormat,
                       QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtCore import QMetaType  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import project as bp, project_doctor as doc, project_doctor_dialog as pdd, project_package as pkg  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni_pkgh_work_")
root, qgz, gpkg = bp.create_folder_structure(work, "HealthTest")
outside_dir = os.path.join(work, "outside")
os.makedirs(outside_dir)

# External shapefile
ext_shp = os.path.join(outside_dir, "external_pts.shp")
mem = QgsVectorLayer("Point?crs=EPSG:4326", "ext", "memory")
mem.dataProvider().addAttributes([QgsField("name", QMetaType.Type.QString)])
mem.updateFields()
f = QgsFeature(mem.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.2, 30.0)))
f.setAttributes(["A"])
mem.dataProvider().addFeature(f)
opts = QgsVectorFileWriter.SaveVectorOptions()
opts.driverName = "ESRI Shapefile"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, ext_shp, QgsProject.instance().transformContext(), opts)

# External SVG vs inside-project SVG
ext_svg = os.path.join(outside_dir, "custom_pin.svg")
in_svg = os.path.join(root, "data", "project_logo.svg")
svg_xml = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><circle cx="8" cy="8" r="6"/></svg>'
with open(ext_svg, "w", encoding="utf-8") as fh:
    fh.write(svg_xml)
with open(in_svg, "w", encoding="utf-8") as fh:
    fh.write(svg_xml)

prj = QgsProject.instance()
prj.clear()
prj.write(qgz)

# 1. Clean project first
inside_tbl = pkg.write_layer_to_gpkg(mem, gpkg)
lyr_in = QgsVectorLayer(f"{gpkg}|layername={inside_tbl}", "InsidePts", "ogr")
pal_std = QgsPalLayerSettings()
pal_std.fieldName = "name"
tf_std = QgsTextFormat()
tf_std.setFont(QFont("Arial", 10))
pal_std.setFormat(tf_std)
lyr_in.setLabeling(QgsVectorLayerSimpleLabeling(pal_std))
lyr_in.setLabelsEnabled(True)
prj.addMapLayer(lyr_in)

h_clean = pkg.preflight_health(folder=root, project=prj)
check(not h_clean["has_issues"], f"Clean project reports no travel issues: {h_clean}")

# 2. Add items that will NOT travel:
# - External shapefile with custom font label AND external SVG marker
lyr_ext = QgsVectorLayer(ext_shp, "OutsideLayer", "ogr")
pal_custom = QgsPalLayerSettings()
pal_custom.fieldName = "name"
tf_custom = QgsTextFormat()
tf_custom.setFont(QFont("BiruniCustomDisplayFont", 12))
pal_custom.setFormat(tf_custom)
lyr_ext.setLabeling(QgsVectorLayerSimpleLabeling(pal_custom))
lyr_ext.setLabelsEnabled(True)
msym = QgsMarkerSymbol()
msym.changeSymbolLayer(0, QgsSvgMarkerSymbolLayer(ext_svg, 6.0))
lyr_ext.setRenderer(QgsSingleSymbolRenderer(msym))
prj.addMapLayer(lyr_ext)

# - Web service layer (XYZ tiles, never fetched in offscreen test)
lyr_web = QgsRasterLayer("type=xyz&url=https://tile.example.test/{z}/{x}/{y}.png", "WebBasemap", "wms")
prj.addMapLayer(lyr_web)

# - Broken layer
lyr_bad = QgsVectorLayer(os.path.join(work, "does_not_exist.shp"), "MissingLayer", "ogr")
prj.addMapLayer(lyr_bad)

# - Print layout with custom font + external SVG picture + inside-project SVG picture
layout = QgsPrintLayout(prj)
layout.initializeDefaults()
layout.setName("MapSheet")
lbl = QgsLayoutItemLabel(layout)
lbl.setText("Title")
tf_lay = QgsTextFormat()
tf_lay.setFont(QFont("AmiriSpecialTitle", 16))
lbl.setTextFormat(tf_lay)
layout.addLayoutItem(lbl)
pic_ext = QgsLayoutItemPicture(layout)
pic_ext.setPicturePath(ext_svg)
layout.addLayoutItem(pic_ext)
pic_in = QgsLayoutItemPicture(layout)
pic_in.setPicturePath(in_svg)
layout.addLayoutItem(pic_in)
prj.layoutManager().addLayout(layout)

h = pkg.preflight_health(folder=root, project=prj)
check(h["has_issues"], "Project with external items reports travel issues")
check([w["name"] for w in h["web_services"]] == ["WebBasemap"], f"Web service detected: {h['web_services']}")
check([f["name"] for f in h["files_outside"]] == ["OutsideLayer"], f"Outside file detected: {h['files_outside']}")
check([b["name"] for b in h["broken"]] == ["MissingLayer"], f"Broken layer detected: {h['broken']}")
font_names = {f["font"] for f in h["fonts"]}
check("BiruniCustomDisplayFont" in font_names and "AmiriSpecialTitle" in font_names and "Arial" not in font_names,
      f"Non-standard layer & layout fonts detected, standard Arial ignored: {font_names}")
svg_paths = {os.path.basename(s["path"]) for s in h["svgs"]}
check("custom_pin.svg" in svg_paths and "project_logo.svg" not in svg_paths,
      f"External SVG detected while inside-project SVG ignored: {h['svgs']}")

lines = pkg.preflight_lines(h)
check(len(lines) >= 5, f"Preflight summary produces lines for all 5 categories ({len(lines)})")

# 3. Dialogs populate cleanly
hdlg = pdd.PackageHealthDialog(None, folder=root, health=h)
check(hdlg.tree.topLevelItemCount() == 5, f"PackageHealthDialog shows 5 issue groups ({hdlg.tree.topLevelItemCount()})")
hdlg.close()

ddlg = pdd.ProjectDoctorDialog(None, tab="overview")
check(ddlg.tabs.count() == 4 and "WebBasemap" in ddlg.overview_text() and "custom_pin.svg" in ddlg.overview_text(),
      "ProjectDoctorDialog overview lists web services and external SVGs")
ddlg.close()

prj.clear()
shutil.rmtree(work, ignore_errors=True)
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
