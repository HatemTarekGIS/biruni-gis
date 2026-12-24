r"""Every rule of the check before a run: one case that triggers it and near misses that must stay silent, on real
layers; each fix is followed by a real run.

Run:  engine\bin\python-qgis.bat tests\test_tool_check_rules.py
"""
import os
import sqlite3

from tool_check_lib import (FakeHost, QMetaType, alg, check, clear, context, deep, degrees_layer, done, facts,
                            findings, folder, found, gather, layer, processing, rules, square, temp)
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,
                       QgsProcessingFeatureSourceDefinition, QgsProject, QgsRasterLayer, QgsVectorLayer)

project = QgsProject.instance()
BOWTIE = "POLYGON((500000 3300000,500050 3300050,500050 3300000,500000 3300050,500000 3300000))"


def buffer(lyr, distance=10, **kw):
    return {"INPUT": lyr, "DISTANCE": distance, "OUTPUT": temp(), **kw}


def dissolve(lyr):
    return {"INPUT": lyr, "OUTPUT": temp()}


def selected(lid, flags=None):
    d = QgsProcessingFeatureSourceDefinition(lid, True)
    if flags is not None:
        d.flags = flags
    return d


# ---- good data says nothing but the green line -------------------------------------------------------------------
good = layer("good")
got = found("native:buffer", buffer(good.id()), run_deep=True)
check(set(got) == {"ok", "expected"}, f"good data: only the green line and what is made {sorted(got)}")
check("10" in got["ok"].text and "metres" in got["ok"].text and "valid" in got["ok"].text, got["ok"].text)
check("10" in got["expected"].text, "one to one: the number of features is given")
check("features:" not in found("native:dissolve", {"INPUT": good.id(), "OUTPUT": temp()})["expected"].text,
      "dissolve: no number is promised")

# ---- 1, 2, 3: empty and filtered ---------------------------------------------------------------------------------
empty = layer("empty", [])
got = found("native:buffer", buffer(empty.id()))
check(got["empty"].severity == "stop" and "ok" not in got, "1: an empty layer stops")
check("empty" not in found("native:savefeatures", {"INPUT": empty.id(), "OUTPUT": temp()}),
      "1: copying an empty layer is fine")
other = layer("clip_by")
check("empty" not in found("native:clip", {"INPUT": good.id(), "OVERLAY": empty.id(), "OUTPUT": temp()}),
      "1: only the main input")

rows10 = layer("rows", [square(500000 + i * 100, 3300000, 50) for i in range(10)])
rows10.setSubsetString("n < 3")
got = found("native:buffer", buffer(rows10.id()), run_deep=True)
check(got["filtered"].severity == "info" and "3" in got["filtered"].text and "filter-hides-all" not in got,
      "3: a filter is said, with the visible count")
rows10.setSubsetString("n < 0")
got = found("native:buffer", buffer(rows10.id()), run_deep=True)
check(got["filter-hides-all"].severity == "stop" and "filtered" not in got, "2: a filter that hides all stops")
overlay = found("native:difference", {"INPUT": good.id(), "OVERLAY": rows10.id(), "OUTPUT": temp()}, run_deep=True)
check(overlay["filter-hides-all"].severity == "warn", "2: on a second input it only warns")
host = FakeHost("native:buffer", buffer(rows10.id()))
host.fix(got["filter-hides-all"])
check(rows10.subsetString() == "" and host.rechecks, "2: the fix removes the filter")
run = processing.run("native:buffer", {**host.values, "OUTPUT": "TEMPORARY_OUTPUT"})
check(run["OUTPUT"].featureCount() == 10, "2: and the run then has all ten")
check(not {"filtered", "filter-hides-all"} & set(found("native:buffer", buffer(good.id()), run_deep=True)),
      "2, 3: silent without a filter")

# a large filtered GeoPackage: the engine's count is all the rows; the check must not believe it
big = os.path.join(folder, "big.gpkg")
from osgeo import ogr  # noqa: E402

source = ogr.GetDriverByName("GPKG").CreateDataSource(big)
table = source.CreateLayer("big", None, ogr.wkbPoint)
table.CreateField(ogr.FieldDefn("n", ogr.OFTInteger))
table.StartTransaction()
for i in range(300000):
    feature = ogr.Feature(table.GetLayerDefn())
    feature.SetField(0, i)
    feature.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({i} 0)"))
    table.CreateFeature(feature)
table.CommitTransaction()
source = table = None
big_layer = QgsVectorLayer(big, "big", "ogr")
project.addMapLayer(big_layer)
big_layer.setSubsetString("n < 0")
f = gather("native:buffer", buffer(big_layer.id()))
check(f.inputs[0].count == -1, "a filtered file is not counted on the window thread")
check(not {"filtered", "filter-hides-all", "empty"} & {x.id for x in rules.check(f)}, "unknown count: nothing said")
check("filter-hides-all" in {x.id for x in rules.check(f, deep(f))}, "2: the task finds 0 of 300,000")
big_layer.setSubsetString("n < 3")
got = found("native:buffer", buffer(big_layer.id()), run_deep=True)
check("3" in got["filtered"].text and "300" not in got["filtered"].text, f"3: 3, not 300,000: {got['filtered'].text}")

# ---- 4, 5, 6: selection ------------------------------------------------------------------------------------------
clear()
good = layer("good")
ids = [f.id() for f in good.getFeatures()]
got = found("native:buffer", buffer(selected(good.id())))
check(got["selected-none"].severity == "stop", "4: selected only and nothing selected stops")
host = FakeHost("native:buffer", buffer(selected(good.id())))
host.fix(got["selected-none"])
check(not host.values["INPUT"].selectedFeaturesOnly, "4: the fix takes all")
check(processing.run("native:buffer", {**host.values, "OUTPUT": "TEMPORARY_OUTPUT"})["OUTPUT"].featureCount() == 10,
      "4: the run then has all ten")
good.selectByIds(ids[:3])
got = found("native:buffer", buffer(selected(good.id())))
check("selected-none" not in got and got["selected-only"].severity == "info"
      and "selection-ignored" not in got, "5: selected only, three selected")
check("3" in got["selected-only"].text and "10" in got["selected-only"].text, got["selected-only"].text)
got = found("native:buffer", buffer(good.id()))
check(got["selection-ignored"].severity == "info" and "selected-only" not in got, "6: a selection that will not count")
host = FakeHost("native:buffer", buffer(good.id()))
host.fix(got["selection-ignored"])
run = processing.run("native:buffer", {**host.values, "OUTPUT": "TEMPORARY_OUTPUT"})
check(run["OUTPUT"].featureCount() == 3, "6: after the fix the run takes the three")

# a condition written in the form (Advanced options of the input): never dropped by a fix, never counted wrongly
conditioned = QgsProcessingFeatureSourceDefinition(good.id(), True, filterExpression="n < 2")
from biruni.tool_window.findings import _definition  # noqa: E402

for new in (_definition(conditioned, None, False), _definition(conditioned, "another", None)):
    check(new.filterExpression == "n < 2", "a fix keeps the condition of the input")
got = found("native:buffer", buffer(conditioned), run_deep=True)
check(not {"selected-only", "selection-ignored", "ok"} & set(got) and "features:" not in got["expected"].text,
      f"with a condition no number is promised {sorted(got)}")
check("selection-ignored" not in found("biruni:cleantable", {"INPUT": good.id(), "OUTPUT": temp()}),
      "6: no hint where the form has no box")
good.removeSelection()
check(not {"selected-only", "selection-ignored", "selected-none"} & set(found("native:buffer", buffer(good.id()))),
      "4 to 6: silent without a selection")

# ---- 7: unsaved edits ----------------------------------------------------------------------------------------------
edited = layer("edited", ext=".shp")
edited.startEditing()
feature = QgsFeature(edited.fields())
feature.setGeometry(QgsGeometry.fromWkt(square(501500, 3300000, 50)))
edited.addFeature(feature)
params = {"INPUT": edited.id(), "OUTPUT": os.path.join(folder, "conv.gpkg")}
got = found("gdal:convertformat", params)
check(got["unsaved"].severity == "warn", "7: unsaved edits and a tool that reads the file")
check("unsaved" not in found("native:buffer", buffer(edited.id())), "7: the engine's own tools see the edits")
before = processing.run("gdal:convertformat", params)["OUTPUT"]
check(QgsVectorLayer(before, "b", "ogr").featureCount() == 10, "7: proved: without saving, the tool reads ten")
host = FakeHost("gdal:convertformat", {**params, "OUTPUT": os.path.join(folder, "conv2.gpkg")})
host.fix(got["unsaved"])
check(edited.isEditable() and not edited.isModified(), "7: saved, and still in the edit session")
run = processing.run("gdal:convertformat", host.values)["OUTPUT"]
check(QgsVectorLayer(run, "a", "ogr").featureCount() == 11, "7: after the fix the tool reads eleven")
check("unsaved" not in found("gdal:convertformat", params), "7: silent when saved")
edited.rollBack()

# ---- 8: invalid shapes -------------------------------------------------------------------------------------------
clear()
bad = layer("bad", [BOWTIE] + [square(500100 + i * 100, 3300000, 50) for i in range(9)])
got = found("native:dissolve", dissolve(bad.id()), run_deep=True)
finding = got["invalid-shapes"]
check(finding.severity == "warn" and "1" in finding.text and "10" in finding.text and "sample" not in finding.text,
      f"8: one invalid of ten, the whole layer read: {finding.text}")
check([x.id for x in finding.fixes] == ["fix-shapes", "skip-invalid"] and "ok" not in got, "8: two fixes")
good = layer("good")
check("invalid-shapes" not in found("native:dissolve", dissolve(good.id()), run_deep=True), "8: valid shapes")
check("invalid-shapes" not in found("native:fixgeometries", {"INPUT": bad.id(), "OUTPUT": temp()}, run_deep=True),
      "8: not for the repair tool")
got = found("native:buffer", buffer(bad.id()), run_deep=True)
check("invalid-shapes" not in got and "ok" in got and "valid" not in got["ok"].text,
      "8: silent for a tool that runs through them, and no claim that they are valid")
check(processing.run("native:buffer", {**buffer(bad.id()), "OUTPUT": "TEMPORARY_OUTPUT"})["OUTPUT"].featureCount() == 10,
      "8: proved: buffer does not stop")
lenient = context()
lenient.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.SkipInvalid)
check("invalid-shapes" not in found("native:dissolve", dissolve(bad.id()), run_deep=True, ctx=lenient),
      "8: silent when invalid features are skipped anyway")
strict = context()
strict.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.AbortOnInvalid)
try:
    processing.run("native:centroids", {**dissolve(bad.id()), "OUTPUT": "TEMPORARY_OUTPUT"}, context=strict)
    stops = False
except Exception:  # noqa: BLE001
    stops = True
check(stops, "8: proved: the engine stops at the invalid shape")
host = FakeHost("native:dissolve", dissolve(bad.id()))
host.fix(finding, "fix-shapes")
copy = project.mapLayer(host.values["INPUT"])
check(copy is not None and copy.id() != bad.id() and copy.featureCount() == 10, "8: a temporary copy is the input")
run = processing.run("native:centroids", {**host.values, "OUTPUT": "TEMPORARY_OUTPUT"}, context=strict)
check(run["OUTPUT"].featureCount() == 10, "8: the run works on the copy")
check("invalid-shapes" not in found("native:dissolve", host.values, run_deep=True), "8: the copy is valid")
host = FakeHost("native:dissolve", dissolve(bad.id()))
host.fix(finding, "skip-invalid")
for fn in host.next_run:
    fn(strict)
run = processing.run("native:centroids", {**host.values, "OUTPUT": "TEMPORARY_OUTPUT"}, context=strict)
check(run["OUTPUT"].featureCount() == 9, "8: skipping the invalid gives nine")
many = layer("many", [square(500000 + i * 100, 3300000, 50) for i in range(2100)])
f = gather("native:dissolve", dissolve(many.id()))
answer = deep(f)
check(answer["shapes"][many.id()] == (0, 2000, False), f"8: a sample of 2,000 {answer['shapes']}")
check(facts.deep_job(gather("native:dissolve", dissolve(many.id()))) is None, "8: kept until the layer changes")
many.startEditing()
many.deleteFeature(next(iter(many.getFeatures())).id())
check(facts.deep_job(gather("native:dissolve", dissolve(many.id()))) is not None, "8: a change asks again")
many.rollBack()

# ---- 9, 10 -------------------------------------------------------------------------------------------------------
flag = QgsProcessingFeatureSourceDefinition.Flag.FlagCreateIndividualOutputPerInputFeature
each = QgsProcessingFeatureSourceDefinition(good.id(), False, -1, flag)
got = found("native:buffer", buffer(each))
check(got["iterate"].severity == "info" and "10" in got["iterate"].text, "9: one output a feature")
check(found("native:buffer", buffer(QgsProcessingFeatureSourceDefinition(many.id(), False, -1, flag)))["iterate"]
      .severity == "warn", "9: warns above 50")
check("iterate" not in found("native:buffer", buffer(good.id())), "9: silent")
got = found("biruni:cleantable", {"INPUT": good.id(), "IN_PLACE": True, "OUTPUT": temp()})
check(got["changes-input"].severity == "warn", "10: the tool changes its input")
check("changes-input" not in found("biruni:cleantable", {"INPUT": good.id(), "IN_PLACE": False, "OUTPUT": temp()}),
      "10: silent")

# ---- 11: no system ------------------------------------------------------------------------------------------------
clear()
nocrs = layer("nocrs", epsg="")
nocrs.setCrs(QgsCoordinateReferenceSystem())
got = found("native:buffer", buffer(nocrs.id()))
check(got["no-crs"].severity == "stop", "11: no system stops")
check("no-crs" not in found("native:fieldcalculator", {"INPUT": nocrs.id(), "FIELD_NAME": "a", "OUTPUT": temp()}),
      "11: silent for work on the table")
check("no-crs" not in found("native:assignprojection", {"INPUT": nocrs.id(), "CRS": "EPSG:32636",
                                                        "OUTPUT": temp()}), "11: silent for the tool that defines it")
check("no-crs" not in found("native:buffer", buffer(layer("has").id())), "11: silent")

# ---- 12: degrees, and the fix ------------------------------------------------------------------------------------
clear()
land = degrees_layer()
got = found("native:buffer", buffer(land.id()))
finding = got["degrees"]
check(finding.severity == "stop" and "1113" in finding.text.replace(",", ""), f"12: 10 degrees: {finding.text}")
check("36N" in finding.fixes[0].label, finding.fixes[0].label)
check("degrees" not in found("native:buffer", buffer(land.id(), 0)), "12: zero")
check("degrees" not in found("native:buffer", buffer(land.id(), 0.001)), "12: a small number is meant as degrees")
check("degrees" not in found("native:removeduplicatevertices", {"INPUT": land.id(), "TOLERANCE": 1e-6,
                                                                "OUTPUT": temp()}), "12: a default in degrees")
from qgis.core import QgsProperty  # noqa: E402

check("degrees" not in found("native:buffer", buffer(land.id(), QgsProperty.fromExpression('"n" + 1'))),
      "12: an expression is unknown")
check("degrees" not in found("native:buffer", buffer(layer("metric").id())), "12: a metre system")
check("degrees" not in found("native:creategrid", {"CRS": "EPSG:4326", "HSPACING": 1, "VSPACING": 1,
                                                   "OUTPUT": temp()}), "12: a grid drawn in degrees")
host = FakeHost("native:buffer", buffer(land.id(), SEGMENTS=30))
host.fix(finding)
moved = project.mapLayer(host.values["INPUT"])
check(moved is not None and moved.crs().authid() == "EPSG:32636", "12: the fix reprojects to UTM 36N")
check("degrees" not in found("native:buffer", host.values), "12: and the stop is gone")
made = processing.run("native:buffer", {**host.values, "OUTPUT": "TEMPORARY_OUTPUT"})["OUTPUT"]
from geographiclib.geodesic import Geodesic  # noqa: E402
from qgis.core import QgsCoordinateTransform  # noqa: E402

to_geo = QgsCoordinateTransform(made.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), project)
ground = []
for before, after in zip(moved.getFeatures(), made.getFeatures()):
    a, b = before.geometry(), after.geometry()
    a.transform(to_geo)
    b.transform(to_geo)
    west, box = a.boundingBox(), b.boundingBox()
    ground.append(Geodesic.WGS84.Inverse(west.center().y(), box.xMinimum(), west.center().y(),
                                         west.xMinimum())["s12"])
check(ground and all(abs(g - 10) < 0.01 for g in ground), f"12: the ground width is 10 m within 0.1 % {ground[:3]}")
# selected only stays in the fix
land.selectByIds([f.id() for f in land.getFeatures()][:2])
host = FakeHost("native:buffer", buffer(selected(land.id())))
host.fix(found("native:buffer", host.values)["degrees"])
check(project.mapLayer(host.values["INPUT"].source.staticValue()).featureCount() == 2
      and not host.values["INPUT"].selectedFeaturesOnly, "12: the selection goes into the copy")

# ---- 13, 14, 15 --------------------------------------------------------------------------------------------------
clear()
web = layer("web", [square(5000000 + i * 100, 2800000, 50) for i in range(5)], "EPSG:3857")
got = found("native:buffer", buffer(web.id(), 100))
check(got["not-true-metre"].severity == "warn", f"13: Web Mercator {got['not-true-metre'].text}")
utm = layer("utm")
check("not-true-metre" not in found("native:buffer", buffer(utm.id(), 100)), "13: UTM")
host = FakeHost("native:buffer", buffer(web.id(), 100))
host.fix(got["not-true-metre"])
check(project.mapLayer(host.values["INPUT"]).crs().authid().startswith("EPSG:326"), "13: the fix goes to UTM")
feet = layer("feet", [square(2000000 + i * 500, 500000, 200) for i in range(5)], "EPSG:2229")
got = found("native:buffer", buffer(feet.id(), 100))
check(got["other-unit"].severity == "info" and "30.48" in got["other-unit"].text, f"14: {got['other-unit'].text}")
check("other-unit" not in found("native:buffer", buffer(utm.id(), 100)), "14: metres")
check(found("native:buffer", buffer(utm.id(), 5000))["distance-extent"].severity == "warn", "15: far too large")
check("distance-extent" not in found("native:buffer", buffer(utm.id(), 500)), "15: a normal distance")
check("distance-extent" in found("native:buffer", buffer(utm.id(), 0.00001)), "15: far too small")
check("distance-extent" not in found("native:removeduplicatevertices",
                                     {"INPUT": utm.id(), "TOLERANCE": 1e-6, "OUTPUT": temp()}), "15: a default")

# ---- 16 to 21: two inputs ------------------------------------------------------------------------------------------
clear()
ksa = layer("parcels", [square(600000 + i * 100, 2700000, 50) for i in range(5)], "EPSG:32638")
ain = layer("old", [square(600000 + i * 100, 2700000, 50) for i in range(5)], "EPSG:20438")
params = {"INPUT": ksa.id(), "OVERLAY": ain.id(), "OUTPUT": temp()}
f = gather("native:clip", params)
got = {x.id: x for x in rules.check(f)}
check(got["datum"].severity == "warn" and "Ain el Abd" in got["datum"].text, f"16: {got['datum'].text}")
got = {x.id: x for x in rules.check(f, deep(f))}
check("18 m" in got["datum"].text and "grid-missing" not in got, f"16: with the accuracy: {got['datum'].text}")
check(got["datum"].fixes[0].kind == "open", "16: the truth panel")
check(got["crs-reprojected"].severity == "info", "19: a native tool converts")
check("datum" not in found("native:clip", {"INPUT": ksa.id(), "OVERLAY": ksa.id(), "OUTPUT": temp()}, True),
      "16: one datum")
check("datum" not in found("native:assignprojection", {"INPUT": ain.id(), "CRS": "EPSG:4326", "OUTPUT": temp()}),
      "16: assigning a system converts nothing")
check("datum" in found("native:reprojectlayer", {"INPUT": ain.id(), "TARGET_CRS": "EPSG:4326", "OUTPUT": temp()}),
      "16: the target system counts")
key = facts.pairs(gather("native:clip", params))[0][0]
grid = {"pairs": {key: {"accuracy": 18.0, "grid": "us_test.tif", "fallback": True}}}
got = {x.id: x for x in rules.check(gather("native:clip", params), grid)}
check("us_test.tif" in got["grid-missing"].text and "datum" not in got, f"17: {got['grid-missing'].text}")
utm37 = layer("west", [square(1200000 + i * 100, 2700000, 50) for i in range(5)], "EPSG:32637")
merged = {"INPUT": ksa.id(), "OVERLAY": utm37.id(), "OUTPUT": temp()}
got = found("native:clip", merged)
check("crs-reprojected" in got and "crs-no-reproject" not in got, "19: same datum, native")
check("crs-no-reproject" not in found("native:clip", {**merged, "OVERLAY": ksa.id()}), "18: one system")
dem_utm = os.path.join(folder, "dem38.tif")
dem_geo = os.path.join(folder, "dem_geo.tif")
from osgeo import gdal, osr  # noqa: E402


def raster(path, epsg, x, y, cell, size=10):
    d = gdal.GetDriverByName("GTiff").Create(path, size, size, 1, gdal.GDT_Float32)
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    d.SetProjection(s.ExportToWkt())
    d.SetGeoTransform((x, cell, 0, y, 0, -cell))
    d.GetRasterBand(1).Fill(5)
    d = None
    r = QgsRasterLayer(path, os.path.splitext(os.path.basename(path))[0], "gdal")
    project.addMapLayer(r)
    return r


mask = {"INPUT": [], "OUTPUT": temp()}
a = raster(dem_utm, 32638, 600000, 2700100, 10)
b = raster(os.path.join(folder, "dem38b.tif"), 32638, 600000, 2700100, 5, 20)
c = raster(os.path.join(folder, "dem38c.tif"), 32638, 600000, 2700100, 10)
got = found("gdal:merge", {"INPUT": [a.id(), b.id()], "OUTPUT": temp()})
check(got["raster-cells"].severity == "warn" and "10" in got["raster-cells"].text, f"21: {got['raster-cells'].text}")
check("raster-cells" not in found("gdal:merge", {"INPUT": [a.id(), c.id()], "OUTPUT": temp()}), "21: same cells")
# a tool that reads files and converts nothing
line37 = layer("outlets", ["POINT(1200000 2700050)"], "EPSG:32637")
got = found("gdal:rasterize_over", {"INPUT": line37.id(), "INPUT_RASTER": a.id()})
check(got["crs-no-reproject"].severity == "warn", f"18: {got['crs-no-reproject'].text}")
host = FakeHost("gdal:rasterize_over", {"INPUT": line37.id(), "INPUT_RASTER": a.id()})
host.fix(found("gdal:rasterize_over", {"INPUT": a.id() and line37.id(), "INPUT_RASTER": a.id()})["crs-no-reproject"])
changed = [v for v in host.values.values() if v not in (line37.id(), a.id())]
moved = project.mapLayer(changed[0]) if changed else None
check(moved is not None and moved.crs() in (a.crs(), line37.crs()), "18: the fix makes the converted copy")
check("crs-no-reproject" not in found("gdal:cliprasterbymasklayer",
                                      {"INPUT": a.id(), "MASK": line37.id(), "OUTPUT": temp()}),
      "18: a tool known to convert the mask")

far = layer("far", [square(900000, 2900000, 50)], "EPSG:32638")
got = found("native:clip", {"INPUT": ksa.id(), "OVERLAY": far.id(), "OUTPUT": temp()})
check(got["apart"].severity == "warn" and "empty" in got["apart"].text, "20: clip of layers that do not meet")
check(processing.run("native:clip", {"INPUT": ksa, "OVERLAY": far, "OUTPUT": "TEMPORARY_OUTPUT"})["OUTPUT"]
      .featureCount() == 0, "20: proved empty")
got = found("native:zonalstatisticsfb", {"INPUT": far.id(), "INPUT_RASTER": a.id(), "OUTPUT": temp()})
check(got["apart"].severity == "info" and "empty" not in got["apart"].text, "20: only said for other tools")
check("apart" not in found("native:clip", {"INPUT": ksa.id(), "OVERLAY": ksa.id(), "OUTPUT": temp()}), "20: meet")
check("apart" not in found("native:union", {"INPUT": ksa.id(), "OVERLAY": far.id(), "OUTPUT": temp()}),
      "20: apart is normal for a union")
check("apart" not in found("native:extractbylocation", {"INPUT": ksa.id(), "INTERSECT": far.id(), "PREDICATE": [2],
                                                        "OUTPUT": temp()}), "20: disjoint keeps them")
# a buffer that reaches the other one
near = layer("near", [square(600480, 2700000, 50)], "EPSG:32638")
check("apart" not in found("native:joinbylocationsummary", {"INPUT": ksa.id(), "JOIN": ksa.id()}), "20: meet")

# ---- 22 to 24: fields ----------------------------------------------------------------------------------------------
clear()
text = QMetaType.Type.QString
a = layer("plots", fields=(("code", text), ("num", QMetaType.Type.Int), ("a_very_long_name", text)),
          rows=[(str(i), i, "x") for i in range(10)])
b = layer("owners", fields=(("code", QMetaType.Type.Int), ("name", text)), rows=[(i, "n") for i in range(10)])
join = {"INPUT": a.id(), "FIELD": "code", "INPUT_2": b.id(), "FIELD_2": "code", "OUTPUT": temp(), "METHOD": 1}
got = found("native:joinattributestable", join)
check(got["join-kinds"].severity == "warn", f"22: {got['join-kinds'].text}")
run = processing.run("native:joinattributestable", {**join, "OUTPUT": "TEMPORARY_OUTPUT"})
check(run["JOINED_COUNT"] == 0, "22: proved: nothing matches")
check("join-kinds" not in found("native:joinattributestable", {**join, "FIELD": "num"}), "22: number with number")
got = found("native:dissolve", {"INPUT": a.id(), "FIELD": ["gone"], "OUTPUT": temp()})
check(got["field-missing"].severity == "stop" and got["field-missing"].param == "FIELD", "23: a field that is not")
check("field-missing" not in found("native:dissolve", {"INPUT": a.id(), "FIELD": ["CODE"], "OUTPUT": temp()}),
      "23: there, whatever the case")
check("field-missing" not in found("native:dissolve", {"INPUT": a.id(), "FIELD": [], "OUTPUT": temp()}), "23: none")
shp = os.path.join(folder, "out24.shp")
got = found("native:buffer", {"INPUT": a.id(), "DISTANCE": 5, "OUTPUT": shp})
check(got["shp-names"].severity == "info" and "1" in got["shp-names"].text, "24: long names and a Shapefile")
check("shp-names" not in found("native:buffer", {"INPUT": a.id(), "DISTANCE": 5, "OUTPUT": shp[:-3] + "gpkg"}),
      "24: GeoPackage")
host = FakeHost("native:buffer", {"INPUT": a.id(), "DISTANCE": 5, "OUTPUT": shp})
host.fix(got["shp-names"])
check(host.values["OUTPUT"].endswith("out24.gpkg"), "24: the fix")
run = processing.run("native:buffer", host.values)["OUTPUT"]
check("a_very_long_name" in [x.name() for x in QgsVectorLayer(run, "r", "ogr").fields()], "24: the name is whole")

# ---- 25 to 31: outputs ----------------------------------------------------------------------------------------------
clear()
src = layer("source", ext=".shp")
path = src.source()
size = {e: open(path[:-4] + e, "rb").read() for e in (".shp", ".dbf", ".shx")}
params = {"INPUT": src.id(), "DISTANCE": 10, "OUTPUT": path}
got = found("native:buffer", params, run_deep=True)
finding = got["out-is-input"]
check(finding.severity == "stop" and finding.hard and "out-loaded" not in got and "out-exists" not in got,
      "25: the output is the input: a hard stop")
host = FakeHost("native:buffer", params)
host.fix(finding)
check(host.values["OUTPUT"] != path and host.values["OUTPUT"].endswith("_2.shp"), "25: a new name")
processing.run("native:buffer", host.values)
check(all(open(path[:-4] + e, "rb").read() == v for e, v in size.items()), "25: the input is byte for byte the same")
check("out-is-input" not in found("native:buffer", {**params, "OUTPUT": os.path.join(folder, "else.shp")}),
      "25: another file")
got = found("native:buffer", {"INPUT": layer("in26").id(), "DISTANCE": 10, "OUTPUT": path})
check(got["out-loaded"].severity == "stop" and got["out-loaded"].hard and "source" in got["out-loaded"].text,
      "26: a Shapefile open in the map: hard")
opened = layer("opened")
got = found("native:buffer", {"INPUT": src.id(), "DISTANCE": 10, "OUTPUT": opened.source()})
check(got["out-loaded"].severity == "stop" and not got["out-loaded"].hard, "26: a GeoPackage open in the map")
beside = f"ogr:dbname='{opened.source().replace(os.sep, '/')}' table=\"beside\" (geom)"
check("out-loaded" not in found("native:buffer", {"INPUT": src.id(), "DISTANCE": 10, "OUTPUT": beside}),
      "26: a new table beside it")
gpkg = layer("closed", add=False).source()
params = {"INPUT": src.id(), "DISTANCE": 10, "OUTPUT": gpkg}
got = found("native:buffer", params, run_deep=True)
check(got["out-exists"].severity == "warn" and "tables" not in got["out-exists"].text, "27: exists")
con = sqlite3.connect(gpkg)
con.execute("insert into gpkg_contents (table_name, data_type, identifier) values ('two', 'attributes', 'two')")
con.commit()
con.close()
facts.forget()
got = found("native:buffer", params, run_deep=True)
check("2" in got["out-exists"].text and "tables" in got["out-exists"].text, f"27: {got['out-exists'].text}")
check("out-exists" not in found("native:buffer", {**params, "OUTPUT": os.path.join(folder, "new.gpkg")}), "27: new")
# 28: another program holds the file
import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

held = os.path.join(folder, "held.csv")
open(held, "w").write("a\n1\n")
python = os.path.join(sys.base_prefix, "python.exe")
holder = subprocess.Popen([python, "-c", "import sys,time; f=open(sys.argv[1],'a'); print('up',flush=True); "
                                          "time.sleep(60)", held], stdout=subprocess.PIPE)
holder.stdout.readline()
try:
    facts.forget()
    got = found("native:buffer", {**params, "OUTPUT": held}, run_deep=True)
    check(got.get("out-held") is not None and got["out-held"].severity == "stop" and "out-exists" not in got,
          "28: held by another program")
finally:
    holder.kill()
    holder.wait()
time.sleep(0.3)
facts.forget()
check("out-held" not in found("native:buffer", {**params, "OUTPUT": held}, run_deep=True), "28: released")
# 29: a folder that cannot be written
locked = os.path.join(folder, "locked")
os.makedirs(locked)
user = os.environ.get("USERNAME", "")
subprocess.run(["icacls", locked, "/deny", f"{user}:(WD,AD)"], capture_output=True)
try:
    facts.forget()
    got = found("native:buffer", {**params, "OUTPUT": os.path.join(locked, "o.gpkg")}, run_deep=True)
    check("out-unwritable" in got and got["out-unwritable"].severity == "stop", "29: no right to write")
finally:
    subprocess.run(["icacls", locked, "/remove:d", user], capture_output=True)
facts.forget()
check("out-unwritable" not in found("native:buffer", {**params, "OUTPUT": os.path.join(locked, "o.gpkg")}, True),
      "29: silent when it can")
# a project saved: its outputs folder is the offer
project.setFileName(os.path.join(folder, "proj", "p.qgz"))
synced = os.path.join(folder, "OneDrive", "work")
os.makedirs(synced)
got = found("native:buffer", {**params, "OUTPUT": os.path.join(synced, "o.gpkg")})
check(got["out-network"].severity == "warn", "30: GeoPackage in a synced folder")
check(found("native:buffer", {**params, "OUTPUT": os.path.join(synced, "o.shp")})["out-network"].severity == "info",
      "30: inform otherwise")
check(found("native:buffer", {**params, "OUTPUT": r"\\nowhere\share\o.gpkg"})["out-network"].severity == "warn",
      "30: a share")
check("out-network" not in found("native:buffer", {**params, "OUTPUT": os.path.join(folder, "o.gpkg")}), "30: local")
check(facts.drive_kind(r"C:\Users\x\My Drive\a.gpkg") == "synced" and facts.drive_kind(r"C:\work\drive\a.gpkg")
      == "fixed", "30: what a synced folder is")
host = FakeHost("native:buffer", {**params, "OUTPUT": os.path.join(synced, "o.gpkg")})
host.fix(got["out-network"])
check(host.values["OUTPUT"] == os.path.join(folder, "proj", "outputs", "o.gpkg"), "30: the project's outputs")
processing.run("native:buffer", host.values)
check(os.path.isfile(host.values["OUTPUT"]), "30: the run writes there")
longish = os.path.join(folder, "a" * 120, "b" * 120 + ".gpkg")
check(found("native:buffer", {**params, "OUTPUT": longish})["path-long"].severity == "warn", "31: a long path")
check("path-long" not in found("native:buffer", {**params, "OUTPUT": os.path.join(folder, "s.gpkg")}), "31: short")
project.setFileName("")

# ---- 33 to 36 ------------------------------------------------------------------------------------------------------
clear()
good = layer("good")


from qgis.core import QgsProcessingAlgorithm  # noqa: E402
import processing as _p  # noqa: E402

f = gather("native:buffer", buffer(good.id()))
f.extra["cannot"] = "GRASS is not installed"
got = {x.id: x for x in rules.check(f)}
check(got["cannot-run"].hard and got["cannot-run"].severity == "stop", "33: cannot run here: hard")
check("cannot-run" not in found("native:buffer", buffer(good.id())), "33: silent")
wrong = buffer(good.id(), DISTANCE="abc")
f = gather("native:buffer", wrong)
check("engine" not in {x.id for x in rules.check(f)}, "34: nothing before Run")
facts.ask_engine(f, alg("native:buffer"), context())
check("engine" in {x.id for x in rules.check(f)}, "34: the engine's sentence after Run")

f = gather("native:buffer", buffer(good.id()))
f.inputs[0].count = 600000
got = {x.id: x for x in rules.check(f)}
check(got["large"].severity == "info" and "may take minutes" in got["large"].text, f"35: {got['large'].text}")
f.extra["estimate"] = 240
check("about" in {x.id: x for x in rules.check(f)}["large"].text, "35: from an earlier run")
f = gather("native:clip", {"INPUT": good.id(), "OVERLAY": good.id(), "OUTPUT": temp()})
f.inputs[0].count = f.inputs[1].count = 50000
got = {x.id: x for x in rules.check(f)}
check(got["large"].severity == "warn", "35: pairwise")
f.inputs[0].count = f.inputs[1].count = 40000
check("large" not in {x.id for x in rules.check(f)}, "35: silent below")
good.selectByIds([next(iter(good.getFeatures())).id()])
f = gather("native:buffer", buffer(good.id()))
f.inputs[0].count = 600000
got = {x.id: x for x in rules.check(f)}
host = FakeHost("native:buffer", buffer(good.id()))
host.fix(got["large"])
check(host.values["INPUT"].selectedFeaturesOnly, "35: try on the selected first")
import collections  # noqa: E402
import shutil  # noqa: E402

dem = raster(os.path.join(folder, "slope_in.tif"), 32638, 600000, 2700100, 10)
usage = shutil.disk_usage
shutil.disk_usage = lambda _p: collections.namedtuple("u", "total used free")(1, 1, 100)
try:
    got = found("native:slope", {"INPUT": dem.id(), "OUTPUT": temp()})
finally:
    shutil.disk_usage = usage
check(got["disk"].severity == "warn", f"36: {got['disk'].text}")
check("disk" not in found("native:slope", {"INPUT": dem.id(), "OUTPUT": temp()}), "36: room enough")

# ---- a rule or a fact that fails stops nothing ---------------------------------------------------------------------
broken = rules._Check.inputs
rules._Check.inputs = lambda self: 1 / 0
got = found("native:buffer", buffer(good.id()))
rules._Check.inputs = broken
check("expected" in got, "a rule that raises is left out, the others stay")
check(facts.gather(alg("native:buffer"), {"INPUT": object(), "OUTPUT": 5}, context(), project) is not None,
      "nonsense values never raise")
check(rules.check(gather("native:buffer", {})) == [], "an empty form says nothing")
findings.apply(findings.Fix("x", "x", "nonsense"), FakeHost("native:buffer", {}))
check(True, "an unknown fix does not raise")

# the engine's question about systems, off for one call only
from processing.core.ProcessingConfig import ProcessingConfig  # noqa: E402
from qgis.core import QgsSettings  # noqa: E402

name = ProcessingConfig.WARN_UNMATCHING_CRS
was = ProcessingConfig.getSetting(name)
stored = QgsSettings().value("Processing/Configuration/" + name)
with findings.without_crs_question():
    inside = ProcessingConfig.getSetting(name)
check(inside is False and ProcessingConfig.getSetting(name) == was
      and QgsSettings().value("Processing/Configuration/" + name) == stored,
      f"the question is off in memory only ({was} {inside})")
done()
