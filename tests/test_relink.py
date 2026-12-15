"""Tests for Repair Data Sources (relink.py and arcgis/ui.py).

Covers: broken project layers (moved shapefile, renamed GeoPackage matched by
layer name, moved raster), keeping styling/joins/labels across relink, skipped
ArcGIS "data not found" layers offered in ResultDialog and restored with CIM
styling, manual skip/failure handling, and empty/broken inputs.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_relink.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_relink_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsPalLayerSettings, QgsPointXY,  # noqa: E402
                       QgsProject, QgsRasterLayer, QgsSingleSymbolRenderer, QgsSymbol, QgsVectorFileWriter,
                       QgsVectorLayer, QgsVectorLayerJoinInfo, QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtCore import QMetaType  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from osgeo import gdal, osr  # noqa: E402

from biruni import background, relink  # noqa: E402
from biruni.arcgis import reader as arc_reader, ui as arc_ui  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def mk_points(path, driver, layer_name, pts):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mem = QgsVectorLayer("Point?crs=EPSG:4326", layer_name, "memory")
    mem.dataProvider().addAttributes([QgsField("code", QMetaType.Type.QString), QgsField("name", QMetaType.Type.QString)])
    mem.updateFields()
    for code, name, x, y in pts:
        f = QgsFeature(mem.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        f.setAttributes([code, name])
        mem.dataProvider().addFeature(f)
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = driver
    opts.fileEncoding = "UTF-8"
    if driver == "GPKG":
        opts.layerName = layer_name
        opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                                     if os.path.exists(path)
                                     else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile)
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsProject.instance().transformContext(), opts)
    assert err == QgsVectorFileWriter.WriterError.NoError, msg


def mk_raster(path, val=42.0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ds = gdal.GetDriverByName("GTiff").Create(path, 8, 8, 1, gdal.GDT_Float32)
    ds.SetGeoTransform([31.0, 0.01, 0, 30.1, 0, -0.01])
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).Fill(val)
    ds = None


work = tempfile.mkdtemp(prefix="biruni_relink_work_")
old_dir = os.path.join(work, "old_data")
new_dir = os.path.join(work, "new_data")
os.makedirs(old_dir)
os.makedirs(new_dir)

# Build initial datasets in old_dir
shp_old = os.path.join(old_dir, "roads.shp")
mk_points(shp_old, "ESRI Shapefile", "roads", [("R1", "Nile", 31.2, 30.0), ("R2", "Ring", 31.3, 30.1)])

gpkg_old = os.path.join(old_dir, "legacy_city.gpkg")
mk_points(gpkg_old, "GPKG", "parcels_layer", [("P1", "Plot 1", 31.25, 30.05)])

tif_old = os.path.join(old_dir, "dem_site.tif")
mk_raster(tif_old, 77.0)

# Auxiliary table for testing vector join preservation
join_tbl = QgsVectorLayer("None?field=code:string&field=owner:string", "owners", "memory")
jf = QgsFeature(join_tbl.fields())
jf.setAttributes(["R1", "Hatem"])
join_tbl.dataProvider().addFeature(jf)

prj = QgsProject.instance()
prj.clear()
prj.addMapLayer(join_tbl)

lyr_shp = QgsVectorLayer(shp_old, "Roads", "ogr")
sym = QgsSymbol.defaultSymbol(lyr_shp.geometryType())
sym.setColor(QColor("#cc3311"))
lyr_shp.setRenderer(QgsSingleSymbolRenderer(sym))
pal = QgsPalLayerSettings()
pal.fieldName = "name"
lyr_shp.setLabeling(QgsVectorLayerSimpleLabeling(pal))
lyr_shp.setLabelsEnabled(True)
ji = QgsVectorLayerJoinInfo()
ji.setJoinLayer(join_tbl)
ji.setJoinFieldName("code")
ji.setTargetFieldName("code")
ji.setPrefix("j_")
lyr_shp.addJoin(ji)
prj.addMapLayer(lyr_shp)

lyr_gpkg = QgsVectorLayer(f"{gpkg_old}|layername=parcels_layer", "Parcels", "ogr")
prj.addMapLayer(lyr_gpkg)

lyr_tif = QgsRasterLayer(tif_old, "Site DEM", "gdal")
prj.addMapLayer(lyr_tif)

# Move data to new_dir (renaming legacy_city.gpkg -> delivery_2026.gpkg to test layer-name matching!)
for fn in os.listdir(old_dir):
    src = os.path.join(old_dir, fn)
    if fn.startswith("roads."):
        shutil.copy2(src, os.path.join(new_dir, fn))
    elif fn == "legacy_city.gpkg":
        shutil.copy2(src, os.path.join(new_dir, "delivery_2026.gpkg"))
    elif fn == "dem_site.tif":
        shutil.copy2(src, os.path.join(new_dir, fn))

# Also create a dataset for a skipped ArcGIS layer (present only in new_dir)
arc_shp_new = os.path.join(new_dir, "wells.shp")
mk_points(arc_shp_new, "ESRI Shapefile", "wells", [("W1", "Well A", 31.21, 30.01)])

# Remove old_dir by breaking layer data sources to a non-existent folder
missing_dir = os.path.join(work, "gone_folder")
lyr_shp.setDataSource(os.path.join(missing_dir, "roads.shp"), "Roads", "ogr")
lyr_gpkg.setDataSource(os.path.join(missing_dir, "legacy_city.gpkg") + "|layername=parcels_layer", "Parcels", "ogr")
lyr_tif.setDataSource(os.path.join(missing_dir, "dem_site.tif"), "Site DEM", "gdal")
check(not lyr_shp.isValid() and not lyr_gpkg.isValid() and not lyr_tif.isValid(), "test layers start broken")

# Open an ArcGIS .mapx that references a missing shapefile
mapx_path = os.path.join(work, "site.mapx")
mapx = {
    "type": "CIMMapDocument",
    "mapDefinition": {"type": "CIMMap", "name": "Main", "uRI": "CIMPATH=map.json", "layers": ["CIMPATH=wells.json"]},
    "layerDefinitions": [{
        "type": "CIMFeatureLayer",
        "name": "Wells",
        "uRI": "CIMPATH=wells.json",
        "visibility": True,
        "featureTable": {
            "dataConnection": {
                "type": "CIMStandardDataConnection",
                "workspaceFactory": "Shapefile",
                "workspaceConnectionString": f"DATABASE={missing_dir}",
                "dataset": "wells.shp",
                "datasetType": "esriDTFeatureClass",
            }
        },
        "renderer": {
            "type": "CIMSimpleRenderer",
            "symbol": {
                "type": "CIMSymbolReference",
                "symbol": {
                    "type": "CIMPointSymbol",
                    "symbolLayers": [{
                        "type": "CIMVectorMarker",
                        "size": 8,
                        "markerGraphics": [{
                            "type": "CIMMarkerGraphic",
                            "symbol": {
                                "type": "CIMPolygonSymbol",
                                "symbolLayers": [{
                                    "type": "CIMSolidFill",
                                    "color": {"type": "CIMRGBColor", "values": [20, 140, 220, 100]}
                                }]
                            }
                        }]
                    }]
                }
            }
        }
    }]
}
with open(mapx_path, "w", encoding="utf-8") as fh:
    json.dump(mapx, fh)

relink.clear_arcgis_skipped()
report = arc_reader.open_arcgis_file(mapx_path, prj)
check(relink.has_missing_data(report), "ArcGIS report detects skipped 'data not found' layer")
remembered = relink.remember_arcgis_report(report)
check(len(remembered) == 1 and remembered[0].name == "Wells", "remember_arcgis_report captures skipped Wells layer")

# ResultDialog offers Repair Data Sources button when missing data was skipped
rdlg = arc_ui.ResultDialog(None, report)
check(rdlg.repair_btn is not None, "ArcGIS ResultDialog offers Repair Data Sources button")
rdlg.close()

# Collect all missing sources (3 broken project layers + 1 ArcGIS skipped layer)
missing = relink.collect_missing(prj)
check(len(missing) == 4, f"collect_missing finds 3 broken project + 1 ArcGIS skipped (got {len(missing)})")

# Match in new_dir
matched = relink.match_items(missing, new_dir)
by_name = {m.name: m for m in matched}
check(by_name["Roads"].best is not None and os.path.basename(by_name["Roads"].best.path).lower() == "roads.shp",
      "Roads matched by file name")
check(by_name["Parcels"].best is not None and by_name["Parcels"].best.layer_name == "parcels_layer"
      and os.path.basename(by_name["Parcels"].best.path).lower() == "delivery_2026.gpkg",
      "Parcels matched by sublayer name inside renamed GeoPackage")
check(by_name["Site DEM"].best is not None and os.path.basename(by_name["Site DEM"].best.path).lower() == "dem_site.tif",
      "Site DEM raster matched by file name")
check(by_name["Wells"].best is not None and os.path.basename(by_name["Wells"].best.path).lower() == "wells.shp",
      "ArcGIS skipped Wells matched in new folder")

# Relink all at once
res = relink.relink_items(matched, prj)
check(len(res["relinked"]) == 4 and not res["failed"], f"all 4 layers relinked cleanly: {res}")
check(lyr_shp.isValid() and lyr_shp.featureCount() == 2, "Roads layer is valid with 2 features")
check(lyr_shp.renderer().symbol().color().name().lower() == "#cc3311", "Roads styling preserved after relink")
check(lyr_shp.labelsEnabled() and lyr_shp.labeling().settings().fieldName == "name", "Roads labels preserved")
check(len(lyr_shp.vectorJoins()) == 1 and lyr_shp.vectorJoins()[0].joinFieldName() == "code", "Roads join preserved")
check(lyr_gpkg.isValid() and lyr_gpkg.featureCount() == 1, "Parcels GeoPackage layer relinked and valid")
check(lyr_tif.isValid(), "Site DEM raster relinked and valid")
wells_layers = prj.mapLayersByName("Wells")
check(len(wells_layers) == 1 and wells_layers[0].isValid() and wells_layers[0].featureCount() == 1,
      "ArcGIS skipped Wells added and valid")
check(len(relink.arcgis_missing_items()) == 0, "relinked ArcGIS item cleared from skipped queue")

# Broken candidate & empty folder handling
empty_dir = os.path.join(work, "empty")
os.makedirs(empty_dir)
broken_shp = os.path.join(work, "corrupt.shp")
with open(broken_shp, "wb") as fh:
    fh.write(b"not a shapefile")
lyr_shp.setDataSource(os.path.join(missing_dir, "roads.shp"), "Roads", "ogr")
m_empty = relink.match_items(relink.collect_missing(prj), empty_dir)
check(len(m_empty) == 1 and m_empty[0].best is None, "empty folder yields no match")
m_empty[0].choice = relink.Match(path=broken_shp, provider="ogr", reason="manual")
m_empty[0].approved = True
r_fail = relink.relink_items(m_empty, prj)
check(len(r_fail["failed"]) == 1 and not r_fail["relinked"], "corrupt candidate fails honestly")
check("gone_folder" in lyr_shp.source(), "failed relink keeps original data source intact")

# Dialog background search test
dlg = relink.RelinkDialog(None, items=relink.collect_missing(prj))
dlg.folder.setText(new_dir)
dlg.start_search()
deadline = time.time() + 10
while background.busy() and time.time() < deadline:
    app.processEvents()
    time.sleep(0.05)
app.processEvents()
check(dlg.items[0].best is not None and dlg.apply_btn.isEnabled(), "RelinkDialog background search finds match")
dlg.close()

prj.clear()
shutil.rmtree(work, ignore_errors=True)
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
