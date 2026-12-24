r"""A tool given its own input as the output stops before any work and leaves the file byte for byte
(review 12-24: D-12, L16-05, L17-01, L17-12),
also when the tool makes the file names itself inside a chosen folder.

Run:  engine\bin\python-qgis.bat tests\test_tool_output_is_input.py
"""
import glob
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-toolio-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsProcessingContext,  # noqa: E402
                       QgsProcessingFeatureSourceDefinition, QgsProcessingFeedback, QgsProject, QgsRasterLayer,
                       QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")

import numpy as np  # noqa: E402
from osgeo import gdal, ogr, osr  # noqa: E402
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

from biruni.algorithms import BiruniProvider, georef_pdf  # noqa: E402

Processing.initialize()
PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


UTM = osr.SpatialReference()
UTM.ImportFromEPSG(32638)
ROOT = tempfile.mkdtemp(prefix="tool io ")
COUNTER = [0]


def folder():
    COUNTER[0] += 1
    d = os.path.join(ROOT, str(COUNTER[0]))
    os.makedirs(d)
    return d


def dem(path, base=100.0):
    ds = gdal.GetDriverByName("GTiff").Create(path, 30, 30, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((500000, 10, 0, 2700300, 0, -10))
    ds.SetProjection(UTM.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(np.tile(np.arange(30, dtype=np.float32) + base, (30, 1)))
    ds = None
    return path


def square(path):
    drv = ogr.GetDriverByName("ESRI Shapefile" if path.endswith(".shp") else "GPKG")
    ds = drv.CreateDataSource(path)
    lyr = ds.CreateLayer(os.path.splitext(os.path.basename(path))[0], UTM, ogr.wkbPolygon)
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(ogr.CreateGeometryFromWkt(
        "POLYGON((500050 2700050,500050 2700250,500250 2700250,500250 2700050,500050 2700050))"))
    lyr.CreateFeature(f)
    ds = None
    return path


def snapshot(d):
    out = {}
    for p in sorted(glob.glob(os.path.join(d, "*"))):
        if p.endswith(".aux.xml"):  # statistics the engine notes when it opens a raster
            continue
        with open(p, "rb") as fh:
            out[os.path.basename(p)] = fh.read()
    return out


def refused(label, alg, params, d, direct=False):
    """The run stops with the same-file message and every file of ``d`` is as before."""
    before = snapshot(d)
    text = ""
    try:
        if direct:
            a = QgsApplication.processingRegistry().createAlgorithmById(alg)
            context = QgsProcessingContext()
            context.setProject(QgsProject.instance())
            said = QgsProcessingFeedback()
            _res, ok = a.run(params, context, said, catchExceptions=False)
            text = "" if ok else said.textLog()
        else:
            processing.run(alg, params)
    except Exception as e:  # noqa: BLE001
        text = str(e)
    after = snapshot(d)
    changed = sorted(n for n in set(before) | set(after) if before.get(n) != after.get(n))
    check("also an input" in text and not changed, f"{label} ({text[:90]!r}, changed {changed})")


def demtool():
    d = folder()
    p = dem(os.path.join(d, "dem.tif"))
    for key in ("SLOPE", "HILLSHADE", "CLIPPED_DEM"):
        params = {"INPUT": p, "MAKE_CONTOURS": False, "MAKE_SLOPE": key == "SLOPE",
                  "MAKE_HILLSHADE": key == "HILLSHADE", key: p}
        if key == "CLIPPED_DEM":
            params.update(MAKE_SLOPE=True, BOUNDARY=square(os.path.join(folder(), "b.shp")), SLOPE="TEMPORARY_OUTPUT")
        refused(f"DEM tool: {key} = the DEM", "biruni:demcontoursslope", params, d)
        refused(f"DEM tool in a model: {key} = the DEM", "biruni:demcontoursslope", params, d, direct=True)
    b = folder()
    shp = square(os.path.join(b, "b.shp"))
    refused("DEM tool: contours = the boundary shapefile", "biruni:demcontoursslope",
            {"INPUT": p, "BOUNDARY": shp, "CONTOURS": shp, "MAKE_SLOPE": False}, b)


def stockpile():
    d = folder()
    top, bottom = dem(os.path.join(d, "top.tif"), 105), dem(os.path.join(d, "bottom.tif"), 100)
    area = square(os.path.join(folder(), "a.shp"))
    refused("Stockpile: difference map = surface (two surfaces)", "biruni:lasvolume",
            {"INPUT": top, "BASE": 3, "BASE_SURFACE": bottom, "OUTPUT": "TEMPORARY_OUTPUT", "DIFF_RASTER": top}, d)
    refused("Stockpile: difference map = base surface", "biruni:lasvolume",
            {"INPUT": top, "BASE": 3, "BASE_SURFACE": bottom, "OUTPUT": "TEMPORARY_OUTPUT", "DIFF_RASTER": bottom}, d)
    refused("Stockpile: difference map = surface (areas)", "biruni:lasvolume",
            {"INPUT": top, "BASE": 0, "POLYGONS": area, "OUTPUT": "TEMPORARY_OUTPUT", "DIFF_RASTER": top}, d)
    refused("Stockpile: report = surface", "biruni:lasvolume",
            {"INPUT": top, "BASE": 0, "POLYGONS": area, "OUTPUT": "TEMPORARY_OUTPUT", "REPORT": top}, d)


def georeference():
    d = folder()
    scan = dem(os.path.join(d, "scan.tif"))
    points = "0 0 500000 2700300\n30 0 500300 2700300\n0 30 500000 2700000"
    params = {"INPUT": scan, "GCP_TEXT": points, "CRS": "EPSG:32638", "OUTPUT": scan}
    refused("Georeference: output = the scan", "biruni:georefpdf", params, d)
    refused("Georeference in a model: output = the scan", "biruni:georefpdf", params, d, direct=True)
    before = snapshot(d)
    try:
        georef_pdf.georef_file(scan, 1, 72, [((0, 0), (500000, 2700300)), ((30, 0), (500300, 2700300)),
                                             ((0, 30), (500000, 2700000))], "auto",
                               QgsCoordinateReferenceSystem("EPSG:32638"), scan)
        text = ""
    except ValueError as e:
        text = str(e)
    check("also an input" in text and snapshot(d) == before, f"Georeference window: output = the scan ({text[:60]!r})")


def selected_only():
    """"Selected features only" hands the tool a source definition, which the shared guard does not read yet (see
    GUARD MISSES below); the DEM tool's contour writer still must not damage that boundary."""
    d = folder()
    shp = square(os.path.join(d, "plots.shp"))
    layer = QgsVectorLayer(shp, "plots", "ogr")
    QgsProject.instance().addMapLayer(layer)
    layer.selectAll()
    before = snapshot(d)
    try:
        processing.run("biruni:demcontoursslope", {
            "INPUT": dem(os.path.join(folder(), "dem.tif")), "CONTOURS": shp, "MAKE_SLOPE": False,
            "BOUNDARY": QgsProcessingFeatureSourceDefinition(layer.id(), True)})
        stopped = False
    except Exception:  # noqa: BLE001
        stopped = True
    check(stopped and snapshot(d) == before, "DEM tool: selected boundary features, contours = that file")
    QgsProject.instance().removeMapLayer(layer.id())


def bundle_on_its_own_files():
    """The parcel bundle chooses its own names inside the folder: they may be the input's."""
    out = folder()
    os.makedirs(os.path.join(out, "12"))
    shp = os.path.join(out, "12", "12.shp")
    ds = ogr.GetDriverByName("ESRI Shapefile").CreateDataSource(shp)
    lyr = ds.CreateLayer("12", UTM, ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("PARCEL_NO", ogr.OFTString))
    lyr.CreateField(ogr.FieldDefn("KEEP_ME", ogr.OFTString))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("PARCEL_NO", "12")
    f.SetField("KEEP_ME", "x")
    f.SetGeometry(ogr.CreateGeometryFromWkt(
        "POLYGON((500050 2700050,500050 2700090,500090 2700090,500090 2700050,500050 2700050))"))
    lyr.CreateFeature(f)
    ds = None
    refused("Parcel bundle: it would write the input shapefile", "biruni:parcelbundle",
            {"INPUT": shp, "NUMBER": "PARCEL_NO", "OUTPUT": out}, os.path.join(out, "12"))


def vector_tools():
    d = folder()
    shp = square(os.path.join(d, "plots.shp"))
    refused("Number features: output = the input shapefile", "biruni:numberfeatures",
            {"INPUT": shp, "OUTPUT": shp}, d)


for case in (demtool, stockpile, georeference, vector_tools, selected_only,
             bundle_on_its_own_files):
    try:
        case()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{case.__name__}: {type(e).__name__}: {e}")

# what the shared guard of algorithms/base.py does not see (printed, not failed: base.py is shared)
from biruni.algorithms.base import same_file_message  # noqa: E402

d = folder()
shp = square(os.path.join(d, "plots.shp"))
tif = dem(os.path.join(d, "dem.tif"))
context = QgsProcessingContext()
context.setProject(QgsProject.instance())
layer = QgsVectorLayer(shp, "plots", "ogr")
raster = QgsRasterLayer(tif, "dem")
QgsProject.instance().addMapLayers([layer, raster])
for label, alg_id, params in (
    ("selected-features source", "biruni:numberfeatures",
     {"INPUT": QgsProcessingFeatureSourceDefinition(layer.id(), True), "OUTPUT": shp}),
):
    a = QgsApplication.processingRegistry().createAlgorithmById(alg_id)
    print(("GUARD SEES " if same_file_message(a, params, context) else "GUARD MISSES ") + label)

print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
