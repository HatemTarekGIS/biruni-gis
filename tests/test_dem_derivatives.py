"""Tests for DEM contours, slope, hillshade, and boundary-polygon area clipping.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_dem_derivatives.py
"""
import math
import os
import shutil
import sys
import tempfile

import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProcessingContext, QgsProcessingException,
                       QgsProcessingFeedback, QgsProcessingProvider, QgsProject, QgsRasterLayer, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import dem_derivatives as drv  # noqa: E402


class _TestProvider(QgsProcessingProvider):
    def id(self):
        return "biruni_test_dem"

    def name(self):
        return "Biruni Test DEM"

    def loadAlgorithms(self):  # noqa: N802
        self.addAlgorithm(drv.DemContoursSlope())


prov = _TestProvider()
QgsApplication.processingRegistry().addProvider(prov)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_demdrv_test_")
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
        band.SetNoDataValue(-9999.0)
        band.WriteArray(arr.astype("float32"))
        ds = None
    return path


try:
    # 100 m x 100 m planar ramp: z = 100 + 0.1 * x  -> exact slope = atan(0.1) = 5.710593 deg = 10.0%
    xs = np.arange(100, dtype="float64")
    xx, _yy = np.meshgrid(xs, np.arange(100, dtype="float64"))
    ramp = (100.0 + 0.1 * xx).astype("float32")
    dem_path = write_tif(os.path.join(TMP, "ramp.tif"), ramp)

    # Boundary polygon covering only [20..80, 20..80] (z from 102 to 108 m)
    bnd = QgsVectorLayer("Polygon?crs=EPSG:32637&field=name:string", "governorate", "memory")
    bf = QgsFeature(bnd.fields())
    bf.setGeometry(QgsGeometry.fromWkt(
        f"POLYGON(({X0 + 20} {Y0 + 20},{X0 + 80} {Y0 + 20},{X0 + 80} {Y0 + 80},{X0 + 20} {Y0 + 80},{X0 + 20} {Y0 + 20}))"))
    bf.setAttributes(["District 1"])
    bnd.dataProvider().addFeatures([bf])

    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    fb = QgsProcessingFeedback()

    # 1. WGS84 extent helper for DEM download area from boundary polygon
    wgs_rect = drv.boundary_extent_wgs84(bnd, ctx.transformContext())
    check(not wgs_rect.isEmpty() and 35 < wgs_rect.xMinimum() < 45 and 20 < wgs_rect.yMinimum() < 30,
          f"boundary_extent_wgs84 returns accurate WGS84 box ({wgs_rect.toString(4)})")

    # 2. Full algorithm: clip to boundary + contours (1 m, index every 5) + slope (degrees) + hillshade
    c_out = os.path.join(TMP, "contours.gpkg")
    s_out = os.path.join(TMP, "slope_deg.tif")
    h_out = os.path.join(TMP, "hillshade.tif")
    clip_out = os.path.join(TMP, "clipped.tif")
    res = processing.run("biruni_test_dem:demcontoursslope", {
        "INPUT": dem_path, "BOUNDARY": bnd,
        "MAKE_CONTOURS": True, "INTERVAL": 1.0, "INDEX_EVERY": 5,
        "MAKE_SLOPE": True, "SLOPE_UNITS": 0,
        "MAKE_HILLSHADE": True,
        "CLIPPED_DEM": clip_out, "CONTOURS": c_out, "SLOPE": s_out, "HILLSHADE": h_out,
    }, context=ctx, feedback=fb)

    expected_deg = math.degrees(math.atan(0.1))
    check(abs(res["SLOPE_MEAN"] - expected_deg) < 0.05,
          f"slope in degrees matches exact plane ({res['SLOPE_MEAN']:.3f} vs {expected_deg:.3f} deg)")
    check(os.path.isfile(os.path.splitext(s_out)[0] + ".qml"), "slope .qml legend written")

    clyr = QgsVectorLayer(c_out, "c", "ogr")
    elevs = sorted({round(ft["elev"], 4) for ft in clyr.getFeatures()})
    idx_elevs = sorted({round(ft["elev"], 4) for ft in clyr.getFeatures() if ft["is_index"] == 1})
    check(elevs == [103.0, 104.0, 105.0, 106.0, 107.0],
          f"clipped contours cover only boundary elevation range ({elevs})")
    check(idx_elevs == [105.0], f"index contour flagged at multiple of 5 m ({idx_elevs})")
    check(os.path.isfile(os.path.splitext(c_out)[0] + ".qml"), "contours .qml style written")
    check(QgsRasterLayer(h_out, "hs", "gdal").isValid(), "hillshade written and valid")
    check(QgsRasterLayer(clip_out, "cl", "gdal").isValid(), "clipped DEM written and valid")

    # 3. Slope in percent
    sp_out = os.path.join(TMP, "slope_pct.tif")
    sinfo = drv.make_slope(dem_path, sp_out, units="percent")
    check(abs(sinfo["mean"] - 10.0) < 0.1, f"slope in percent matches 10.0% ({sinfo['mean']:.2f}%)")

    # 4. Geographic CRS (EPSG:4326) DEM slope accounts for degrees-to-metres scale
    # At lat 30N, 1 deg ~ 96406 m -> 0.001 deg ~ 96.4 m -> +9.64 m per pixel gives ~10% (~5.7 deg) slope
    geo_ramp = (100.0 + 9.64 * xx).astype("float32")
    geo_dem = write_tif(os.path.join(TMP, "geo_ramp.tif"), geo_ramp, x0=31.0, y0=30.0, res=0.001, epsg=4326)
    ginfo = drv.make_slope(geo_dem, os.path.join(TMP, "geo_slope.tif"), units="degree")
    check(4.5 < ginfo["mean"] < 7.0, f"geographic DEM slope uses metres-per-degree scale ({ginfo['mean']:.2f} deg)")

    # 5. Empty / broken inputs -> honest errors
    flat_dem = write_tif(os.path.join(TMP, "flat.tif"), np.full((20, 20), 50.0, dtype="float32"))
    try:
        drv.make_contours(flat_dem, os.path.join(TMP, "flat_c.gpkg"))
        check(False, "flat DEM contours must fail")
    except QgsProcessingException as e:
        check("flat" in str(e).lower(), f"flat DEM -> honest error ({e})")

    far_bnd = QgsVectorLayer("Polygon?crs=EPSG:32637&field=name:string", "far", "memory")
    ff = QgsFeature(far_bnd.fields())
    ff.setGeometry(QgsGeometry.fromWkt(
        f"POLYGON(({X0 + 5000} {Y0},{X0 + 5050} {Y0},{X0 + 5050} {Y0 + 50},{X0 + 5000} {Y0 + 50},{X0 + 5000} {Y0}))"))
    far_bnd.dataProvider().addFeatures([ff])
    try:
        drv.clip_dem_to_boundary(dem_path, far_bnd, os.path.join(TMP, "far_clip.tif"))
        check(False, "non-overlapping boundary must fail")
    except QgsProcessingException as e:
        check("overlap" in str(e).lower(), f"non-overlapping boundary -> honest error ({e})")

    try:
        processing.run("biruni_test_dem:demcontoursslope", {
            "INPUT": dem_path, "MAKE_CONTOURS": False, "MAKE_SLOPE": False, "MAKE_HILLSHADE": False},
            context=ctx, feedback=fb)
        check(False, "no outputs chosen must fail")
    except QgsProcessingException as e:
        check("at least one" in str(e).lower(), f"no outputs enabled -> honest error ({e})")

finally:
    shutil.rmtree(TMP, ignore_errors=True)
    app.exitQgis()

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
