r"""Parcel deliverables and exports keep what the source holds, or say what they left out: holes, degrees,
the CRS of a LandXML surface, a feature's own photos. Each file is written and read back.

Run:  engine\bin\python-qgis.bat tests\test_deliverable_keeps.py
"""
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsRasterLayer,
                       QgsVectorFileWriter, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from osgeo import gdal, ogr, osr  # noqa: E402
from pyproj import Transformer  # noqa: E402

from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import landxml as lx  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_keeps_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def run(alg, params):
    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    fb = QgsProcessingFeedback()
    try:
        res = processing.run(alg, params, context=ctx, feedback=fb)
    except Exception as e:  # noqa: BLE001
        return None, fb.textLog() + str(e)
    return res, fb.textLog()


def layer(crs, fields, rows, kind="Polygon", name="t"):
    lyr = QgsVectorLayer(f"{kind}?crs={crs}&{fields}", name, "memory")
    feats = []
    for wkt, attrs in rows:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes(attrs)
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    return lyr


def ring(x, y, w, h):
    return f"({x} {y},{x + w} {y},{x + w} {y + h},{x} {y + h},{x} {y})"


X0, Y0 = 500000.0, 2380000.0
# a 100 x 100 parcel with a 20 x 20 courtyard: 9600 m²
holed = layer("EPSG:32637", "field=num:string", [
    (f"POLYGON({ring(X0, Y0, 100, 100)},{ring(X0 + 40, Y0 + 40, 20, 20)})", ["7"])])
HOLE = (f"{X0 + 40:.3f}", f"{Y0 + 60:.3f}")

# ---- boundaries text and Excel ----------------------------------------------------------------------------------
txt, xlsx = os.path.join(TMP, "b.txt"), os.path.join(TMP, "b.xlsx")
res, log = run("biruni:parceldescription", {"INPUT": holed, "NUMBER": "num", "OUTPUT": "memory:", "TEXT": txt,
                                             "XLSX": xlsx})
body = open(txt, encoding="utf-8-sig").read()
check(f"{HOLE[0]}\t{HOLE[1]}" in body, "text: the corners of the hole are written")
from openpyxl import load_workbook  # noqa: E402

cells = [r for ws in load_workbook(xlsx).worksheets for r in ws.iter_rows(values_only=True)]
check(any(float(HOLE[0]) in r and float(HOLE[1]) in r for r in cells), "Excel: the corners of the hole are written")
check("7" in log and "hole" in log.lower(), f"boundaries: the log names the parcel with a hole")

d = 0.0003
deg = layer("EPSG:4326", "field=num:string", [(f"POLYGON({ring(31.2000123, 30.0000456, d, d)})", ["8"])])
txt, xlsx = os.path.join(TMP, "deg.txt"), os.path.join(TMP, "deg.xlsx")
run("biruni:parceldescription", {"INPUT": deg, "NUMBER": "num", "OUTPUT": "memory:", "TEXT": txt, "XLSX": xlsx})
body = open(txt, encoding="utf-8-sig").read()
check("31.20001230\t30.00034560" in body and "EPSG:4326" in body, "text: degrees keep 8 decimals and name the CRS")
cells = [r for ws in load_workbook(xlsx).worksheets for r in ws.iter_rows(values_only=True)]
check(any(31.2000123 in r and 30.0003456 in r for r in cells), "Excel: degrees are not rounded to 3 decimals")
check(any(any("EPSG:4326" in str(c) for c in r) for r in cells), "Excel: the CRS is named")

# ---- the deliverable bundle -------------------------------------------------------------------------------------
out = os.path.join(TMP, "bundle")
res, log = run("biruni:parcelbundle", {"INPUT": holed, "NUMBER": "num", "OUTPUT": out,
                                        "CRS": QgsCoordinateReferenceSystem("EPSG:32637")})
base = os.path.join(out, "7", "7")
ds = ogr.Open(base + ".shp")
feat = ds.GetLayer(0).GetNextFeature()
geom = feat.GetGeometryRef()
check(abs(geom.GetArea() - 9600) < 0.01 and geom.GetGeometryCount() == 2,
      f"Shapefile: the polygon keeps its hole ({geom.GetArea():.0f} m², AREA_M2 {feat.GetField('AREA_M2')})")
points_ds = ogr.Open(base + "_points.shp")
pts = points_ds.GetLayer(0)
check(pts.GetFeatureCount() == 8, f"Shapefile points: the hole corners too ({pts.GetFeatureCount()})")
ns = {"k": "http://www.opengis.net/kml/2.2"}
kml = ET.parse(base + ".kml")
check(len(kml.findall(".//k:innerBoundaryIs", ns)) == 1 and len(kml.findall(".//k:Point", ns)) == 8,
      "KML: the hole is an inner boundary")
dxf = open(base + ".dxf", encoding="cp1256").read().split("\n")
dxf = [s.strip() for s in dxf]
polylines = sum(1 for a, b in zip(dxf, dxf[1:]) if a == "0" and b == "POLYLINE")
check(polylines == 2 and HOLE[0] in dxf, f"DXF: the hole is drawn and listed ({polylines} polylines)")
check(f"{HOLE[0]}\t{HOLE[1]}" in open(base + ".txt", encoding="utf-8-sig").read(), "bundle text: hole corners")
check("PDF" in log and "hole" in log.lower() and "7" in log, "bundle: says the PDF leaves the hole out")
with zipfile.ZipFile(res["ZIP"]) as z:
    check("7/7.shp" in z.namelist(), "bundle: the ZIP holds the files")

# ---- SIMA and SIGEF -------------------------------------------------------------------------------------------
sim = os.path.join(TMP, "a.sim")
res, log = run("biruni:exportnationalformat", {"INPUT": deg, "FORMAT": 0, "ID_FIELD": "num", "OUTPUT": sim})
check(res is None and not os.path.exists(sim) and "degrees" in log, "SIMA: a layer in degrees is refused")
feet = layer("EPSG:2263", "field=num:string", [(f"POLYGON({ring(984000, 210000, 100, 100)})", ["9"])])
res, log = run("biruni:exportnationalformat", {"INPUT": feet, "FORMAT": 0, "ID_FIELD": "num", "OUTPUT": sim})
check(res is None and not os.path.exists(sim), "SIMA: a layer in feet is refused")
res, log = run("biruni:exportnationalformat", {"INPUT": holed, "FORMAT": 0, "ID_FIELD": "num", "OUTPUT": sim})
check(res is not None and "hole" in log.lower() and "7" in log, "SIMA: warns that the hole is left out, by number")
brazil = layer("EPSG:31983", "field=num:string", [
    (f"POLYGON({ring(330000, 7394000, 100, 100)},{ring(330040, 7394040, 20, 20)})", ["7"])])
res, log = run("biruni:exportnationalformat", {"INPUT": brazil, "FORMAT": 1, "ID_FIELD": "num",
                                               "OUTPUT": os.path.join(TMP, "a.ods")})
check(res is not None and "hole" in log.lower() and "7" in log, f"SIGEF: warns that the hole is left out, by number {'' if res else log[-500:]}")

# ---- LandXML parcels -------------------------------------------------------------------------------------------
xml = os.path.join(TMP, "p.xml")
res, log = run("biruni:landxmlexport", {"PARCELS": holed, "PARCEL_NAME": "num", "OUTPUT": xml})
data = lx.read_landxml(xml)
p = data["parcels"][0]
check(len(data["parcels"]) == 1 and abs(p["area"] - 9600) < 0.01, f"LandXML: the area is net ({p['area']})")
check(len(p.get("holes", [])) == 1 and len(p["holes"][0]) == 5, "LandXML: the inner ring is in the file")
check("7" in log and "hole" in log.lower(), "LandXML: says some programs show the outer boundary only")
res, log = run("biruni:landxmlimport", {"INPUT": xml, "PARCELS": "memory:", "POINTS": "memory:",
                                        "TRIANGLES": "memory:"})
got = [f.geometry().area() for f in res["PARCELS"].getFeatures()] if res else []
check(len(got) == 1 and abs(got[0] - 9600) < 0.01, f"LandXML: reading it back gives the hole ({got})")

# ---- LandXML surface from a raster in another system ------------------------------------------------------------
for src, dst, x, y in ((4326, 32638, 45.0, 24.42), (32637, 32638, 990000.0, 2700000.0)):
    path = os.path.join(TMP, f"dem{src}.tif")
    dr = gdal.GetDriverByName("GTiff").Create(path, 5, 5, 1, gdal.GDT_Float32)
    cell = 0.0001 if src == 4326 else 10.0
    dr.SetGeoTransform((x, cell, 0, y, 0, -cell))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(src)
    dr.SetProjection(srs.ExportToWkt())
    dr.GetRasterBand(1).Fill(100.0)
    dr = None
    xml = os.path.join(TMP, f"s{src}.xml")
    res, log = run("biruni:landxmlexport", {"SURFACE_RASTER": QgsRasterLayer(path), "OUTPUT": xml,
                                            "CRS": QgsCoordinateReferenceSystem(f"EPSG:{dst}")})
    s = lx.read_landxml(xml)["surfaces"][0]["points"]
    n, e, _z = next(iter(s.values()))
    ref_e, ref_n = Transformer.from_crs(src, dst, always_xy=True).transform(x + cell / 2, y - cell / 2)
    check(abs(e - ref_e) < 0.01 and abs(n - ref_n) < 0.01, f"LandXML surface EPSG:{src} -> {dst}: {e:.1f}, {n:.1f}")

# ---- photos of a feature ----------------------------------------------------------------------------------------
gpkg = os.path.join(TMP, "p.gpkg")
drv = ogr.GetDriverByName("GPKG")
ds = drv.CreateDataSource(gpkg)
srs = osr.SpatialReference()
srs.ImportFromEPSG(32637)
lyr = ds.CreateLayer("poles", srs, ogr.wkbPoint)
lyr.CreateField(ogr.FieldDefn("OBJECTID", ogr.OFTInteger))
for oid in (2, 3):
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("OBJECTID", oid)
    f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({X0 + oid} {Y0})"))
    lyr.CreateFeature(f)
att = ds.CreateLayer("poles__ATTACH", None, ogr.wkbNone)
for name, t in (("REL_OBJECTID", ogr.OFTInteger), ("ATT_NAME", ogr.OFTString), ("CONTENT_TYPE", ogr.OFTString),
                ("DATA", ogr.OFTBinary)):
    att.CreateField(ogr.FieldDefn(name, t))
f = ogr.Feature(att.GetLayerDefn())
f.SetField("REL_OBJECTID", 2)
f.SetField("ATT_NAME", "obj2.jpg")
f.SetField("CONTENT_TYPE", "image/jpeg")
f.SetFieldBinaryFromHexString("DATA", (b"\xff\xd8\xff\xe0" + b"0" * 64).hex())
att.CreateFeature(f)
ds = None
poles = QgsVectorLayer(gpkg + "|layername=poles", "poles", "ogr")
photos = os.path.join(TMP, "photos")
res, log = run("biruni:exportphotos", {"INPUT": poles, "TEMPLATE": "obj{OBJECTID}", "OUTPUT": photos})
names = sorted(os.listdir(photos)) if os.path.isdir(photos) else []
check(names == ["obj2.jpg"], f"photos: only the feature that has one ({names}) {'' if res else log[-300:]}")

print("FAILED:" if failures else "all passed", failures if failures else "")
sys.exit(1 if failures else 0)
