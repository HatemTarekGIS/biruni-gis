"""Tests for Elevation Profile QPainter chart (PNG, PDF, Arabic labels, gaps, and empty/broken inputs).

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_profile_chart.py
"""
import os
import shutil
import sys
import tempfile

import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingContext,
                       QgsProcessingException, QgsProcessingFeedback, QgsProject, QgsVectorLayer)
from qgis.PyQt.QtGui import QImage

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni import i18n, profile_chart as pc  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_profchart_test_")
X0, Y0 = 500000.0, 2700000.0


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def make_hill_dem(path):
    w, h = 200, 100
    xs = np.arange(w, dtype="float64")
    ys = np.arange(h, dtype="float64")
    xx, _yy = np.meshgrid(xs, ys)
    # Ramp up from 100 m to 140 m at x=100, then down to 110 m at x=200
    z = np.where(xx <= 100, 100.0 + 0.4 * xx, 140.0 - 0.3 * (xx - 100.0)).astype("float32")
    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((X0, 1.0, 0.0, Y0 + h, 0.0, -1.0))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(32637)
        ds.SetProjection(srs.ExportToWkt())
        ds.GetRasterBand(1).SetNoDataValue(-9999.0)
        ds.GetRasterBand(1).WriteArray(z)
        ds = None
    return path


try:
    dem = make_hill_dem(os.path.join(TMP, "hill.tif"))

    lines = QgsVectorLayer("LineString?crs=EPSG:32637&field=name:string", "sections", "memory")
    f = QgsFeature(lines.fields())
    f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(X0 + 0.5, Y0 + 50), QgsPointXY(X0 + 199.5, Y0 + 50)]))
    f.setAttributes(["قطاع الطريق"])
    lines.dataProvider().addFeatures([f])

    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    fb = QgsProcessingFeedback()

    # 1. Stats computation on known profile (100 -> 140 -> 110: gain 40 m, loss 30 m)
    rows = [(1, 0.0, 100.0), (1, 100.0, 140.0), (1, 150.0, None), (1, 200.0, 110.0)]
    st = pc.compute_stats(pc.series_from_rows(rows))
    check(abs(st["min_z"] - 100.0) < 1e-6 and abs(st["max_z"] - 140.0) < 1e-6
          and abs(st["gain"] - 40.0) < 1e-6 and abs(st["loss"] - 0.0) < 1e-6,
          f"stats handle NoData gap cleanly (min={st['min_z']}, max={st['max_z']}, gain={st['gain']})")

    # 2. PNG and PDF via biruni:lasprofile in Arabic RTL
    i18n.init("ar")
    png_out = os.path.join(TMP, "profile_ar.png")
    pdf_out = os.path.join(TMP, "profile_ar.pdf")
    r_png = processing.run("biruni:lasprofile", {
        "INPUT": dem, "LINES": lines, "STEP": 5.0, "TITLE": "قطاع ارتفاعات الطريق",
        "OUTPUT": "memory:", "CHART": png_out}, context=ctx, feedback=fb)
    check(r_png.get("CHART") == png_out and os.path.isfile(png_out) and os.path.getsize(png_out) > 5000,
          f"PNG chart written ({os.path.getsize(png_out)} bytes)")
    img = QImage(png_out)
    check(not img.isNull() and img.width() == 1400 and img.height() == 780, f"PNG dimensions {img.width()}x{img.height()}")
    # Confirm non-blank content (multiple distinct colours drawn)
    cols = {img.pixelColor(x, y).rgb() for x in range(100, 1300, 37) for y in range(60, 720, 29)}
    check(len(cols) >= 4, f"PNG has drawn chart content ({len(cols)} distinct colours sampled)")

    r_pdf = processing.run("biruni:lasprofile", {
        "INPUT": dem, "LINES": lines, "STEP": 5.0, "TITLE": "قطاع ارتفاعات الطريق",
        "OUTPUT": "memory:", "CHART": pdf_out}, context=ctx, feedback=fb)
    with open(pdf_out, "rb") as fh:
        head = fh.read(8)
    check(r_pdf.get("CHART") == pdf_out and head.startswith(b"%PDF-") and os.path.getsize(pdf_out) > 2000,
          f"PDF chart written ({os.path.getsize(pdf_out)} bytes, header {head!r})")

    # 3. Multi-series chart
    multi_png = os.path.join(TMP, "multi.png")
    multi_rows = [(1, 0, 10), (1, 50, 25), (1, 100, 15), (2, 0, 12), (2, 50, 18), (2, 100, 30)]
    pc.save_profile_png(multi_png, multi_rows, title="مقارنة قطاعين", rtl=True, names={1: "القطاع أ", 2: "القطاع ب"})
    check(os.path.isfile(multi_png) and os.path.getsize(multi_png) > 5000, "multi-series Arabic PNG chart saved")

    # 4. Empty / broken inputs -> honest errors
    i18n.init("en_US")
    try:
        pc.save_profile_png(os.path.join(TMP, "empty.png"), [(1, 0, None), (1, 10, None)])
        check(False, "all-NoData rows must fail")
    except ValueError as e:
        check("no elevation" in str(e).lower(), f"all-NoData chart -> honest error ({e})")

    empty_lines = QgsVectorLayer("LineString?crs=EPSG:32637&field=name:string", "empty", "memory")
    try:
        processing.run("biruni:lasprofile", {
            "INPUT": dem, "LINES": empty_lines, "STEP": 5.0, "OUTPUT": "memory:",
            "CHART": os.path.join(TMP, "no.png")}, context=ctx, feedback=fb)
        check(False, "empty lines must fail")
    except QgsProcessingException as e:
        check("no features" in str(e).lower(), f"empty lines -> honest error ({e})")

    outside = QgsVectorLayer("LineString?crs=EPSG:32637&field=name:string", "outside", "memory")
    of = QgsFeature(outside.fields())
    of.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(X0 + 5000, Y0 + 5000), QgsPointXY(X0 + 5100, Y0 + 5000)]))
    outside.dataProvider().addFeatures([of])
    try:
        processing.run("biruni:lasprofile", {
            "INPUT": dem, "LINES": outside, "STEP": 10.0, "OUTPUT": "memory:",
            "CHART": os.path.join(TMP, "outside.png")}, context=ctx, feedback=fb)
        check(False, "line outside DEM requesting chart must fail")
    except QgsProcessingException as e:
        check("no valid elevation" in str(e).lower(), f"line outside DEM -> honest error ({e})")

finally:
    shutil.rmtree(TMP, ignore_errors=True)
    app.exitQgis()

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
