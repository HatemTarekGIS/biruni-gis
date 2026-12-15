"""Tests for Cut/Fill difference map with tolerance, legend, and exact raster-matched volumes.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_cut_fill_map.py
"""
import os
import shutil
import sys
import tempfile

import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsColorRampShader, QgsFeature, QgsGeometry, QgsProcessingContext,
                       QgsProcessingException, QgsProcessingFeedback, QgsProject, QgsRasterLayer,
                       QgsSingleBandPseudoColorRenderer, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import point_cloud as pc  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_cutfill_test_")
X0, Y0 = 500000.0, 2700000.0


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def write_tif(path, arr, x0=X0, y0=Y0, res=1.0, epsg=32637):
    h, w = arr.shape
    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((x0, res, 0.0, y0 + h * res, 0.0, -res))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(epsg)
        ds.SetProjection(srs.ExportToWkt())
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(pc.NODATA)
        band.WriteArray(arr.astype("float32"))
        ds = None
    return path


try:
    # 40 m x 40 m (1 m cells):
    #   cols 0..9   (10x40 = 400 m2): +3.0 m fill  -> +1200 m3
    #   cols 10..29 (20x40 = 800 m2): +0.05 m      -> unchanged under +-0.10 m tolerance (+40 m3 under 0 tolerance)
    #   cols 30..39 (10x40 = 400 m2): -2.0 m cut   ->  800 m3 cut
    before = np.full((40, 40), 100.0, dtype="float32")
    after = np.full((40, 40), 100.0, dtype="float32")
    after[:, 0:10] = 103.0
    after[:, 10:30] = 100.05
    after[:, 30:40] = 98.0

    before_tif = write_tif(os.path.join(TMP, "before.tif"), before)
    after_tif = write_tif(os.path.join(TMP, "after.tif"), after)

    poly = QgsVectorLayer("Polygon?crs=EPSG:32637&field=name:string", "site", "memory")
    f = QgsFeature(poly.fields())
    f.setGeometry(QgsGeometry.fromWkt(
        f"POLYGON(({X0} {Y0},{X0 + 40} {Y0},{X0 + 40} {Y0 + 40},{X0} {Y0 + 40},{X0} {Y0}))"))
    f.setAttributes(["Site A"])
    poly.dataProvider().addFeatures([f])

    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    fb = QgsProcessingFeedback()

    # 1. With polygon + tolerance 0.10 m + difference raster
    diff_tif = os.path.join(TMP, "cutfill_tol.tif")
    res = processing.run("biruni:lasvolume", {
        "INPUT": after_tif, "POLYGONS": poly, "BASE": 3, "BASE_SURFACE": before_tif,
        "TOLERANCE": 0.10, "DIFF_RASTER": diff_tif, "OUTPUT": "memory:"}, context=ctx, feedback=fb)

    check(abs(res["ABOVE_M3"] - 1200.0) < 1e-3, f"fill volume with 0.10 m tolerance = {res['ABOVE_M3']:.3f} (expected 1200)")
    check(abs(res["BELOW_M3"] - 800.0) < 1e-3, f"cut volume with 0.10 m tolerance = {res['BELOW_M3']:.3f} (expected 800)")
    check(abs(res["NET_M3"] - 400.0) < 1e-3, f"net volume = {res['NET_M3']:.3f} (expected +400)")
    check(abs(res["ABOVE_AREA_M2"] - 400.0) < 1e-3 and abs(res["BELOW_AREA_M2"] - 400.0) < 1e-3
          and abs(res["UNCHANGED_AREA_M2"] - 800.0) < 1e-3,
          f"class areas: fill={res['ABOVE_AREA_M2']}, unchanged={res['UNCHANGED_AREA_M2']}, cut={res['BELOW_AREA_M2']}")

    # Raster matches reported volumes identically
    rstats = pc.cut_fill_stats(diff_tif, tolerance=0.10)
    check(abs(rstats["above_m3"] - res["ABOVE_M3"]) < 1e-3 and abs(rstats["below_m3"] - res["BELOW_M3"]) < 1e-3
          and abs(rstats["unchanged_area_m2"] - res["UNCHANGED_AREA_M2"]) < 1e-3,
          f"volumes match difference raster exactly ({rstats})")

    # Default .qml legend loads with discrete cut / unchanged / fill classes
    qml = os.path.splitext(diff_tif)[0] + ".qml"
    check(os.path.isfile(qml), "legend .qml written beside difference raster")
    dlyr = QgsRasterLayer(diff_tif, "diff", "gdal")
    rend = dlyr.renderer()
    items = (rend.shader().rasterShaderFunction().colorRampItemList()
             if isinstance(rend, QgsSingleBandPseudoColorRenderer) else [])
    labels = [it.label for it in items]
    check(isinstance(rend, QgsSingleBandPseudoColorRenderer)
          and rend.shader().rasterShaderFunction().colorRampType() == QgsColorRampShader.Type.Discrete
          and len(items) >= 3 and any("Unchanged" in lb for lb in labels)
          and any("Cut" in lb for lb in labels) and any("Fill" in lb for lb in labels),
          f"difference raster carries discrete Cut / Unchanged / Fill legend ({labels})")

    # 2. Tolerance = 0.0 -> the +0.05 m strip adds 40 m3 to fill
    res0 = processing.run("biruni:lasvolume", {
        "INPUT": after_tif, "POLYGONS": poly, "BASE": 3, "BASE_SURFACE": before_tif,
        "TOLERANCE": 0.0, "OUTPUT": "memory:"}, context=ctx, feedback=fb)
    check(abs(res0["ABOVE_M3"] - 1240.0) < 1e-2, f"zero tolerance includes +0.05 m strip ({res0['ABOVE_M3']:.2f} vs 1240)")

    # 3. Direct two-surface comparison WITHOUT polygons (overlap mode)
    diff_ov = os.path.join(TMP, "cutfill_overlap.tif")
    res_ov = processing.run("biruni:lasvolume", {
        "INPUT": after_tif, "POLYGONS": None, "BASE": 3, "BASE_SURFACE": before_tif,
        "TOLERANCE": 0.10, "DIFF_RASTER": diff_ov, "OUTPUT": "memory:"}, context=ctx, feedback=fb)
    rstats_ov = pc.cut_fill_stats(diff_ov, tolerance=0.10)
    check(abs(res_ov["ABOVE_M3"] - 1200.0) < 1e-3 and abs(res_ov["BELOW_M3"] - 800.0) < 1e-3
          and abs(rstats_ov["net_m3"] - res_ov["NET_M3"]) < 1e-3,
          f"two-surface mode without polygons matches raster ({res_ov['NET_M3']:.1f} m3)")

    # 4. Empty / broken inputs -> honest errors (never green success)
    empty_poly = QgsVectorLayer("Polygon?crs=EPSG:32637&field=name:string", "empty", "memory")
    try:
        processing.run("biruni:lasvolume", {
            "INPUT": after_tif, "POLYGONS": empty_poly, "BASE": 2, "LEVEL": 100.0, "OUTPUT": "memory:"},
            context=ctx, feedback=fb)
        check(False, "empty polygons must fail")
    except QgsProcessingException as e:
        check("no features" in str(e).lower(), f"empty polygons -> honest error ({e})")

    far_tif = write_tif(os.path.join(TMP, "far.tif"), before, x0=X0 + 5000.0, y0=Y0 + 5000.0)
    try:
        processing.run("biruni:lasvolume", {
            "INPUT": after_tif, "POLYGONS": None, "BASE": 3, "BASE_SURFACE": far_tif, "OUTPUT": "memory:"},
            context=ctx, feedback=fb)
        check(False, "non-overlapping surfaces must fail")
    except QgsProcessingException as e:
        check("overlap" in str(e).lower(), f"non-overlapping surfaces -> honest error ({e})")

    geo_tif = write_tif(os.path.join(TMP, "geo.tif"), before, x0=31.0, y0=30.0, res=0.001, epsg=4326)
    try:
        processing.run("biruni:lasvolume", {
            "INPUT": geo_tif, "POLYGONS": poly, "BASE": 2, "LEVEL": 100.0, "OUTPUT": "memory:"},
            context=ctx, feedback=fb)
        check(False, "geographic surface must fail")
    except QgsProcessingException as e:
        check("degrees" in str(e).lower(), f"geographic surface -> honest error ({e})")

finally:
    shutil.rmtree(TMP, ignore_errors=True)
    app.exitQgis()

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
