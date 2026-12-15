"""Tests for 'people inside polygons' (algorithms/open_data.py).

No network: a synthetic GeoTIFF with known people-per-pixel counts verifies exact
sums, nodata handling, name clashes in the output, and empty inputs.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_people_in_polygons.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_people_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

import numpy as np  # noqa: E402
from qgis.core import (QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsProcessingContext,  # noqa: E402
                       QgsProcessingException, QgsProcessingFeedback, QgsProject, QgsRasterLayer,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from osgeo import gdal, osr  # noqa: E402

from biruni.algorithms import open_data as od  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni_wp_work_")

# 2. Synthetic 10x10 population raster (100 m ~ 0.001 deg pixels at origin (31.0, 30.01))
# Columns 0..4 = 10 people/pixel, Columns 5..9 = 25 people/pixel, pixel (col=6, row=1) = nodata (-9999)
raster_full = os.path.join(work, "pop_full.tif")
arr = np.zeros((10, 10), dtype="float32")
arr[:, :5] = 10.0
arr[:, 5:] = 25.0
arr[1, 6] = -9999.0
ds = gdal.GetDriverByName("GTiff").Create(raster_full, 10, 10, 1, gdal.GDT_Float32)
ds.SetGeoTransform([31.0, 0.001, 0.0, 30.01, 0.0, -0.001])
srs = osr.SpatialReference()
srs.ImportFromEPSG(4326)
ds.SetProjection(srs.ExportToWkt())
band = ds.GetRasterBand(1)
band.SetNoDataValue(-9999.0)
band.WriteArray(arr)
ds = None

# 3. People inside polygons: exact known answers
polys = QgsVectorLayer("Polygon?crs=EPSG:4326", "Districts", "memory")
polys.dataProvider().addAttributes([QgsField("name", QMetaType.Type.QString)])
polys.updateFields()

# Poly A: cols 0..3, rows 0..3 (4x4 = 16 pixels @ 10 people = 160 people)
# Poly B: cols 5..6, rows 0..3 (2x4 = 8 pixels @ 25 people, minus 1 nodata at (6,1) = 7 * 25 = 175 people)
# Poly C: completely outside raster -> 0 people
for name, wkt in (
    ("West", "POLYGON((31.000 30.010, 31.004 30.010, 31.004 30.006, 31.000 30.006, 31.000 30.010))"),
    ("East", "POLYGON((31.005 30.010, 31.007 30.010, 31.007 30.006, 31.005 30.006, 31.005 30.010))"),
    ("Outside", "POLYGON((35.000 30.010, 35.002 30.010, 35.002 30.008, 35.000 30.008, 35.000 30.010))"),
):
    f = QgsFeature(polys.fields())
    f.setGeometry(QgsGeometry.fromWkt(wkt))
    f.setAttributes([name])
    polys.dataProvider().addFeature(f)

rows, total = od.people_in_polygons(raster_full, polys)
by_name = {r["feature"]["name"]: r for r in rows}
check(by_name["West"]["people_est"] == 160 and by_name["West"]["pixels"] == 16,
      f"West polygon exact sum == 160 (got {by_name['West']})")
check(by_name["East"]["people_est"] == 175 and by_name["East"]["pixels"] == 7,
      f"East polygon exact sum == 175 ignoring nodata (got {by_name['East']})")
check(by_name["Outside"]["people_est"] == 0 and by_name["Outside"]["pixels"] == 0,
      f"Outside polygon == 0 (got {by_name['Outside']})")
check(abs(total - 335.0) < 1e-3, f"Total people == 335.0 (got {total})")
check(by_name["West"]["area_km2"] > 0 and by_name["West"]["density_km2"] > 0, "Area and population density computed")

# 4. PeopleInPolygons Processing algorithm end-to-end
prj = QgsProject.instance()
prj.clear()
r_lyr = QgsRasterLayer(raster_full, "pop", "gdal")
prj.addMapLayer(r_lyr)
prj.addMapLayer(polys)

alg = od.PeopleInPolygons()
alg.initAlgorithm()
ctx = QgsProcessingContext()
ctx.setProject(prj)
fb = QgsProcessingFeedback()
out_gpkg = os.path.join(work, "people_out.gpkg")
res = alg.processAlgorithm({"RASTER": r_lyr, "POLYGONS": polys, "OUTPUT": out_gpkg}, ctx, fb)
check(abs(res["TOTAL_PEOPLE"] - 335.0) < 1e-3 and res["COUNT"] == 3, f"PeopleInPolygons algorithm result: {res}")
out_lyr = QgsVectorLayer(res["OUTPUT"], "out", "ogr")
check(out_lyr.isValid() and out_lyr.featureCount() == 3, "Output GeoPackage has 3 polygon features")
vals = {f["name"]: f["people_est"] for f in out_lyr.getFeatures()}
check(vals == {"West": 160, "East": 175, "Outside": 0}, f"Output attributes match known answers ({vals})")
del out_lyr

# a layer that already has a field called "population" keeps it, and ours goes beside it
own = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string&field=population:integer", "Own", "memory")
f = QgsFeature(own.fields())
f.setGeometry(QgsGeometry.fromWkt("POLYGON((31.000 30.010, 31.004 30.010, 31.004 30.006, 31.000 30.006, 31.000 30.010))"))
f.setAttributes(["West", 7])
own.dataProvider().addFeature(f)
res = alg.processAlgorithm({"RASTER": r_lyr, "POLYGONS": own, "OUTPUT": os.path.join(work, "own_out.gpkg")}, ctx, fb)
out_lyr = QgsVectorLayer(res["OUTPUT"], "out", "ogr")
got = next(out_lyr.getFeatures())
check(got["population"] == 7 and abs(got["population_2"] - 160) < 1e-6 and got["people_est"] == 160,
      "an existing 'population' field is kept and the result has its own column")
del out_lyr, own

# 5. Empty polygon layer rejected honestly
empty_polys = QgsVectorLayer("Polygon?crs=EPSG:4326", "Empty", "memory")
try:
    alg.processAlgorithm({"RASTER": r_lyr, "POLYGONS": empty_polys, "OUTPUT": "memory:"}, ctx, fb)
    check(False, "Empty polygon layer rejected")
except QgsProcessingException:
    check(True, "Empty polygon layer rejected")

prj.clear()
del r_lyr, polys, empty_polys
shutil.rmtree(work, ignore_errors=True)
app.exitQgis()

if failures:
    print(f"\nFAILED ({len(failures)}): {failures}")
    sys.exit(1)
print("\nALL PASSED")
