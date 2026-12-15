"""Tests for Create tools (create_layers.py).

Covers:
1. Empty copy of a layer (fields, aliases, value lists, style, 0 rows, saved in project GPKG)
2. New table without geometry (attribute-only table with typed fields)
3. New layer from a Data Charter template (.charter.json + project lists/aliases/rules/kinds)
4. New project GeoPackage (valid GPKG, refuses overwrite)
5. Empty / invalid inputs rejected honestly.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_create_layers.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_create_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsFeature, QgsField,  # noqa: E402
                       QgsGeometry, QgsPointXY, QgsProject, QgsSingleSymbolRenderer, QgsSymbol, QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import create_layers as cl, project as bp  # noqa: E402
from biruni.charter import model as cm, travel as ct  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni_create_work_")
root, qgz, gpkg = bp.create_folder_structure(work, "CityPlan")
prj = QgsProject.instance()
prj.clear()
prj.setCrs(QgsCoordinateReferenceSystem("EPSG:32636"))
prj.write(qgz)

# 1. Empty copy of a layer (fields, aliases, value lists, style, 0 rows)
src = QgsVectorLayer("Point?crs=EPSG:4326", "Sites", "memory")
src.dataProvider().addAttributes([
    QgsField("code", QMetaType.Type.QString),
    QgsField("status", QMetaType.Type.QString),
    QgsField("area_m2", QMetaType.Type.Double),
])
src.updateFields()
src.setFieldAlias(0, "رمز الموقع")
src.setFieldAlias(1, "الحالة")
src.setEditorWidgetSetup(1, QgsEditorWidgetSetup("ValueMap", {"map": [{"Active": "A"}, {"Closed": "C"}]}))
sym = QgsSymbol.defaultSymbol(src.geometryType())
sym.setColor(QColor("#118844"))
src.setRenderer(QgsSingleSymbolRenderer(sym))
for i in range(3):
    f = QgsFeature(src.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.2 + i * 0.01, 30.0)))
    f.setAttributes([f"S{i}", "A", 120.5])
    src.dataProvider().addFeature(f)
prj.addMapLayer(src)

copy_lyr = cl.create_empty_copy(src, "Sites_Empty")
check(copy_lyr.isValid() and copy_lyr.featureCount() == 0, "empty copy is valid with 0 rows")
check(src.featureCount() == 3, "source layer rows untouched")
check(os.path.normcase(gpkg) in os.path.normcase(copy_lyr.source()), "empty copy saved into project GeoPackage")
st_idx = copy_lyr.fields().indexOf("status")
cd_idx = copy_lyr.fields().indexOf("code")
check(cd_idx >= 0 and copy_lyr.attributeAlias(cd_idx) == "رمز الموقع", "Arabic field alias kept")
check(st_idx >= 0 and copy_lyr.editorWidgetSetup(st_idx).type() == "ValueMap", "ValueMap value list kept")
check(copy_lyr.renderer().symbol().color().name().lower() == "#118844", "layer style colour kept")

# 2. New table without geometry
tbl = cl.create_table("Owners", [("owner_id", "integer", 0), ("full_name", "text", 120), ("share", "decimal", 0)])
check(tbl.isValid() and not tbl.isSpatial() and tbl.featureCount() == 0, "new table created without geometry")
check(all(tbl.fields().indexOf(n) >= 0 for n in ("owner_id", "full_name", "share")), "table has requested fields")
check(os.path.normcase(gpkg) in os.path.normcase(tbl.source()), "new table saved in project GeoPackage")

# 3. New layer from a Data Charter template (.charter.json)
charter_path = os.path.join(work, "parcels.charter.json")
landuse_list = cm.new_list("استعمال الأرض", "Land use", "codes", [
    {"code": "RES", "ar": "سكني", "en": "Residential", "color": "#f59e0b"},
    {"code": "COM", "ar": "تجاري", "en": "Commercial", "color": "#ef4444"},
], lid="landuse")
charter_def = cm.clean_charter({
    "fields": [
        cm.field_spec("parcel_no", alias_ar="رقم القطعة", alias_en="Parcel No", type="text", required=True),
        cm.field_spec("use_code", alias_ar="الاستعمال", alias_en="Use", type="text", list="landuse"),
        cm.field_spec("area_m2", alias_ar="المساحة", alias_en="Area", type="decimal", unit="m²"),
    ],
    "kind_field": "use_code",
    "kind_symbols": True,
    "kinds": [
        {"code": "RES", "ar": "سكني", "en": "Residential", "color": "#f59e0b"},
        {"code": "COM", "ar": "تجاري", "en": "Commercial", "color": "#ef4444"},
    ],
})
ct.export_charter(None, charter_path, charter=charter_def, lists={"landuse": landuse_list})

charter_lyr = cl.create_from_charter(charter_path, name="New_Parcels", geom_type="Polygon")
check(charter_lyr.isValid() and charter_lyr.isSpatial() and charter_lyr.featureCount() == 0,
      "layer created from Data Charter template")
check(charter_lyr.fields().indexOf("parcel_no") >= 0 and charter_lyr.fields().indexOf("use_code") >= 0,
      "charter fields present on new layer")
use_i = charter_lyr.fields().indexOf("use_code")
check(charter_lyr.editorWidgetSetup(use_i).type() == "ValueMap", "charter value list widget applied")
check(cm.has_charter(charter_lyr), "Data Charter metadata stored on new layer")
check("landuse" in cm.project_lists(prj), "charter value list merged into project")

# 4. New project GeoPackage
extra_gpkg = os.path.join(work, "extra_db.gpkg")
made = cl.create_project_gpkg(extra_gpkg)
check(os.path.isfile(made), "new project GeoPackage created on disk")
probe = QgsVectorLayer(f"{made}|layername=biruni_project", "info", "ogr")
check(probe.isValid() and probe.featureCount() >= 2, "new GeoPackage opens cleanly with project metadata table")
del probe

# 5. Error / broken input handling
try:
    cl.create_project_gpkg(extra_gpkg)
    check(False, "refuses to overwrite existing GeoPackage")
except FileExistsError:
    check(True, "refuses to overwrite existing GeoPackage")

try:
    cl.create_table("", [("a", "text", 10)])
    check(False, "empty table name rejected")
except ValueError:
    check(True, "empty table name rejected")

try:
    cl.create_table("bad", [("dup", "text", 10), ("DUP", "integer", 0)])
    check(False, "duplicate field names rejected")
except ValueError:
    check(True, "duplicate field names rejected")

bad_charter = os.path.join(work, "broken.charter.json")
with open(bad_charter, "w", encoding="utf-8") as fh:
    fh.write("{not valid json")
try:
    cl.create_from_charter(bad_charter, "X")
    check(False, "broken charter JSON rejected")
except ValueError:
    check(True, "broken charter JSON rejected")

try:
    cl.create_empty_copy(None, "X")
    check(False, "None source layer rejected")
except ValueError:
    check(True, "None source layer rejected")

# Smoke-test dialogs
for dlg_cls in (cl.EmptyCopyDialog, cl.NewTableDialog, cl.FromCharterDialog, cl.NewProjectGpkgDialog):
    d = dlg_cls(None)
    d.close()
check(True, "all four Create dialogs open and close cleanly")

prj.clear()
shutil.rmtree(work, ignore_errors=True)
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
