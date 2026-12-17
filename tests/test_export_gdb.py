"""Tests for Export Layers to File Geodatabase (.gdb) (export_gdb.py).

Covers: exporting several vector layers (polygons, points, table) into one .gdb,
preserving Arabic field aliases (OpenFileGDB AlternativeName), clear per-layer
report, invalid/empty input handling, cancel safety (no partial .gdb left), and
background export via ExportGdbDialog.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_export_gdb.py
"""
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_gdb_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProcessingContext,  # noqa: E402
                       QgsProcessingFeedback, QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from osgeo import gdal, ogr  # noqa: E402

from biruni import export_gdb as eg  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni_gdb_work_")
prj = QgsProject.instance()
prj.clear()

# Layer 1: Polygons with Arabic name and Arabic field aliases
parcels = QgsVectorLayer("Polygon?crs=EPSG:4326", "قطع الأراضي", "memory")
parcels.dataProvider().addAttributes([
    QgsField("parcel_no", QMetaType.Type.QString),
    QgsField("owner_name", QMetaType.Type.QString),
    QgsField("area_m2", QMetaType.Type.Double),
])
parcels.updateFields()
parcels.setFieldAlias(0, "رقم القطعة")
parcels.setFieldAlias(1, "اسم المالك")
parcels.setFieldAlias(2, "المساحة بالمتر")
for i in range(3):
    f = QgsFeature(parcels.fields())
    x = 31.2 + i * 0.01
    f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} 30.0,{x + 0.005} 30.0,{x + 0.005} 30.005,{x} 30.005,{x} 30.0))"))
    f.setAttributes([f"P-{i + 1}", f"مالك {i + 1}", 250.5 + i])
    parcels.dataProvider().addFeature(f)
prj.addMapLayer(parcels)

# Layer 2: Points with English name and Arabic alias
wells = QgsVectorLayer("Point?crs=EPSG:4326", "Wells", "memory")
wells.dataProvider().addAttributes([QgsField("well_id", QMetaType.Type.QString), QgsField("depth_m", QMetaType.Type.Double)])
wells.updateFields()
wells.setFieldAlias(0, "معرف البئر")
wells.setFieldAlias(1, "العمق")
for i in range(2):
    f = QgsFeature(wells.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.25 + i * 0.01, 30.05)))
    f.setAttributes([f"W{i + 1}", 85.0 + i * 10])
    wells.dataProvider().addFeature(f)
prj.addMapLayer(wells)

# Layer 3: Non-spatial attribute table
notes = QgsVectorLayer("None", "Notes", "memory")
notes.dataProvider().addAttributes([QgsField("code", QMetaType.Type.QString), QgsField("note", QMetaType.Type.QString)])
notes.updateFields()
notes.setFieldAlias(1, "ملاحظات")
nf = QgsFeature(notes.fields())
nf.setAttributes(["N1", "ملاحظة تجريبية"])
notes.dataProvider().addFeature(nf)
prj.addMapLayer(notes)

# Layer 4: Broken layer (should be skipped cleanly)
broken = QgsVectorLayer(os.path.join(work, "missing.shp"), "BrokenLayer", "ogr")

out_gdb = os.path.join(work, "delivery.gdb")
rep = eg.export_layers_to_gdb([parcels, wells, notes, broken], out_gdb)
check(os.path.isdir(out_gdb), "Output .gdb directory created")
check(len(rep.exported) == 3 and len(rep.skipped) == 1 and not rep.failed,
      f"Report: 3 exported, 1 broken skipped, 0 failed ({rep})")
check(rep.total_features() == 6, f"Total exported features == 6 (got {rep.total_features()})")
check(rep.total_aliases() == 6, f"Total field aliases kept == 6 (got {rep.total_aliases()})")

# Read back with GDAL OpenFileGDB and verify features and Arabic aliases
with gdal.ExceptionMgr(useExceptions=False):
    ds = ogr.Open(out_gdb)
    check(ds is not None and ds.GetLayerCount() == 3, f"GDAL opens .gdb with 3 layers ({ds.GetLayerCount() if ds else None})")
    by_src = {e["layer"]: e["table"] for e in rep.exported}
    ol_p = ds.GetLayerByName(by_src["قطع الأراضي"])
    check(ol_p is not None and ol_p.GetFeatureCount() == 3, "Parcels table has 3 features")
    alts_p = {ol_p.GetLayerDefn().GetFieldDefn(i).GetName(): ol_p.GetLayerDefn().GetFieldDefn(i).GetAlternativeName()
              for i in range(ol_p.GetLayerDefn().GetFieldCount())}
    check(alts_p.get("parcel_no") == "رقم القطعة" and alts_p.get("owner_name") == "اسم المالك"
          and alts_p.get("area_m2") == "المساحة بالمتر", f"Arabic field aliases preserved in OpenFileGDB: {alts_p}")
    ol_w = ds.GetLayerByName(by_src["Wells"])
    check(ol_w is not None and ol_w.GetFeatureCount() == 2, "Wells table has 2 features")
    alts_w = {ol_w.GetLayerDefn().GetFieldDefn(i).GetName(): ol_w.GetLayerDefn().GetFieldDefn(i).GetAlternativeName()
              for i in range(ol_w.GetLayerDefn().GetFieldCount())}
    check(alts_w.get("well_id") == "معرف البئر" and alts_w.get("depth_m") == "العمق",
          f"Wells Arabic aliases preserved: {alts_w}")
    ds = None

# Cancel safety: cancelled feedback leaves no partial .gdb
cancel_gdb = os.path.join(work, "cancelled.gdb")
fb = QgsProcessingFeedback()
fb.cancel()
rep_c = eg.export_layers_to_gdb([parcels, wells], cancel_gdb, feedback=fb)
check(rep_c.cancelled and not os.path.exists(cancel_gdb), "Cancelled export leaves no partial .gdb")

# Empty layer list -> honest empty report, no .gdb created
empty_gdb = os.path.join(work, "empty.gdb")
rep_e = eg.export_layers_to_gdb([], empty_gdb)
check(not rep_e.exported and not os.path.exists(empty_gdb), "Empty layer list creates no .gdb")

# Dialog + background QgsProcessingAlgRunnerTask test
dlg_gdb = os.path.join(work, "from_dialog.gdb")
dlg = eg.ExportGdbDialog(None)
dlg.out_edit.setText(dlg_gdb)
dlg.start_export()
deadline = time.time() + 15
while dlg._task is not None and time.time() < deadline:
    app.processEvents()
    time.sleep(0.05)
app.processEvents()
check(os.path.isdir(dlg_gdb) and dlg.report is not None and len(dlg.report.exported) == 3,
      "ExportGdbDialog exports all 3 project layers off UI thread")
check(hasattr(dlg, "pro_32") and not dlg.pro_32.isChecked(),
      "ExportGdbDialog has ArcGIS Pro 3.2+ checkbox off by default")
dlg.close()

# CAP-05: Unicode/Arabic layer names round-trip through OGR; symbols-only falls back to 'layer'; reserved prefixes & length
used_names = set()
check(eg.gdb_table_name("***---!!!", used_names) == "layer", "symbols-only name falls back to 'layer'")
check(eg.gdb_table_name("123_abc", used_names) == "L_123_abc", "leading digit prefixed with L_")
check(eg.gdb_table_name("gdb_items", used_names) == "L_gdb_items", "reserved gdb_ prefix escaped")
check(eg.gdb_table_name("SDE_table", used_names) == "L_SDE_table", "reserved sde_ prefix escaped")
check(eg.gdb_table_name("delta_foo", used_names) == "L_delta_foo", "reserved delta_ prefix escaped")
check(len(eg.gdb_table_name("أ" * 200, used_names)) == 160, "long name capped at 160 chars")

ar1 = QgsVectorLayer("Point?crs=EPSG:4326&field=n:string", "محطات الرصد", "memory")
ar2 = QgsVectorLayer("Point?crs=EPSG:4326&field=n:string", "الآبار الجوفية", "memory")
sym_lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=n:string", "!!!", "memory")
for idx_l, ly in enumerate((ar1, ar2, sym_lyr)):
    ft = QgsFeature(ly.fields())
    ft.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.2 + idx_l * 0.01, 30.0)))
    ft.setAttributes([f"v{idx_l}"])
    ly.dataProvider().addFeature(ft)
ar_gdb = os.path.join(work, "arabic_names.gdb")
rep_ar = eg.export_layers_to_gdb([ar1, ar2, sym_lyr], ar_gdb, arcgis_pro_32=True)
by_ar = {e["layer"]: e["table"] for e in rep_ar.exported}
check(by_ar.get("محطات الرصد") == "محطات_الرصد" and by_ar.get("الآبار الجوفية") == "الآبار_الجوفية",
      f"two Arabic layer names kept as Unicode GDB tables: {by_ar}")
check(by_ar.get("!!!") == "layer", f"symbols-only layer exported as 'layer': {by_ar}")
with gdal.ExceptionMgr(useExceptions=False):
    ds = ogr.Open(ar_gdb)
    names_in_gdb = [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())] if ds else []
    check("محطات_الرصد" in names_in_gdb and "الآبار_الجوفية" in names_in_gdb and "layer" in names_in_gdb,
          f"OGR reads back both Arabic table names and fallback 'layer': {names_in_gdb}")
    ds = None

prj.clear()
shutil.rmtree(work, ignore_errors=True)
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
