r"""The result page says only what is true: counts, names, paths, systems, failed and cancelled runs.

Run:  engine\bin\python-qgis.bat tests\test_tool_result.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tool_run_lib as lib  # noqa: E402
from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsProcessingFeatureSourceDefinition, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

from biruni import explain, session_script  # noqa: E402
from biruni.tool_window import names, result, timing  # noqa: E402

testing = lib.testing
check, done = testing.checker()
iface = lib.use_iface()
tmp = tempfile.mkdtemp(prefix="res_")


def card(record):
    c = result.card(record, record.host)
    c.resize(460, 700)
    c.show()
    testing.pump(30)
    return c


# ---- a plain success -------------------------------------------------------------------------------------------
parcels = lib.layer("parcels", 412)
r = lib.run("native:buffer", {"INPUT": parcels, "DISTANCE": 10})
o = r.outputs[0]
made = QgsProject.instance().mapLayer(o["lid"])
check(r.ok and not r.cancelled and not r.missing, "buffer: success")
check(r.ticket.count_in == 412 and o["count"] == 412, f"412 in, 412 out ({r.ticket.count_in}, {o['count']})")
expected = names.tool_name(r.host.alg) + " - parcels"
check(made.name() == expected and o["name"] == expected, f"the temporary result is named {expected!r} ({made.name()!r})")
check(o["temporary"] and o["path"] == "", "a memory result has no path and is temporary")
check(r.layers == [o["lid"]] and r.results["OUTPUT"] == o["lid"], "the layer the run added; its id is the result")
c = card(r)
testing.pump(600)
t = lib.texts(c)
for part in ("Done", "Features in: 412", "Features out: 412", "Computed in UTM zone 36 north", expected,
             "Temporary layer, not saved to a file", "Sum of areas:", "How it was made", "Distance", "10"):
    check(part in t, f"the card says {part!r}")
check("partial" not in t, "412 features are summed whole")
check(lib.button(c, "Zoom to result") is not None and lib.button(c, "Run it on another layer") is not None,
      "zoom and another layer are offered")
before = iface.canvas.extent()
lib.button(c, "Zoom to result").click()
check(iface.canvas.extent() != before, "zoom moves the map")
lib.button(c, "Style").click()
check(iface.shown == [expected], "style opens the layer's properties")
check(not c.log_box.isVisible(), "the log is folded")
lib.button(c, "Details and log").click()
check(c.log_box.isVisible() and "Execution completed" in c.log_box.toPlainText(), "the log opens with the run's log")
r2 = lib.run("native:buffer", {"INPUT": parcels, "DISTANCE": 10})
check(r2.outputs[0]["name"] == expected + " 2", f"a second one does not take the same name ({r2.outputs[0]['name']})")

# the renamed layer is still found the way the history, the script writer and the next tool find it
r3 = lib.run("native:dissolve", {"INPUT": made})
check(r3.ok and r3.ticket.main_name == expected, "the next tool takes the renamed layer")
steps = session_script.history_entries()
script = session_script.make_script(steps)
check("native:buffer" in script and "native:dissolve" in script, "the session script is still written")

# ---- files ----------------------------------------------------------------------------------------------------
lib.clear()
parcels = lib.layer("parcels", 25)
for ext in ("gpkg", "shp"):
    path = os.path.join(tmp, f"out.{ext}")
    r = lib.run("native:buffer", {"INPUT": parcels, "DISTANCE": 1, "OUTPUT": path})
    o = r.outputs[0]
    check(os.path.normcase(o["path"]) == os.path.normcase(os.path.normpath(path)) or
          os.path.normcase(os.path.normpath(o["path"])) == os.path.normcase(path), f"{ext}: the path ({o['path']})")
    check(o["count"] == 25 and not o["temporary"], f"{ext}: 25 features, a file that stays")
    check(o["name"] == QgsProject.instance().mapLayer(o["lid"]).name() and " - " not in o["name"],
          f"{ext}: a file keeps the engine's name ({o['name']})")
c = card(r)
check("Copy path" in lib.texts(c), "a file result offers its path")
lib.button(c, "Copy path").click()
check(QgsApplication.clipboard().text().endswith("out.shp"), "copy path copies it")
# the same file written again with fewer rows while its layer is in the map: the count is the file's
parcels.selectByIds([1, 2, 3])
r = lib.run("native:buffer", {"INPUT": QgsProcessingFeatureSourceDefinition(parcels.id(), True), "DISTANCE": 1,
                              "OUTPUT": os.path.join(tmp, "again.gpkg")})
check(r.ticket.count_in == 3 and r.ticket.selected_only and r.outputs[0]["count"] == 3, "selected only: 3 in, 3 out")
check("(selected only)" in lib.texts(card(r)), "and said")

# ---- several inputs, iterate, values that are not layers ------------------------------------------------------
lib.clear()
a, b = lib.layer("a", 20), lib.layer("b", 15)
r = lib.run("native:mergevectorlayers", {"LAYERS": [a, b]})
check(r.ticket.count_in == 35 and r.outputs[0]["count"] == 35, "merge: 35 in and out")
a.selectByIds([1, 2, 3])
flag = QgsProcessingFeatureSourceDefinition.Flag.FlagCreateIndividualOutputPerInputFeature
r = lib.run("native:buffer", {"INPUT": QgsProcessingFeatureSourceDefinition(a.id(), True, flags=flag), "DISTANCE": 5})
check(r.ticket.iterate and len(r.outputs) == 3 and r.results == {}, f"iterate: three outputs ({len(r.outputs)})")
t = lib.texts(card(r))
check("Features out" not in t and t.count("Features: 1") == 3, "iterate: each output says its own count, no total")

r = lib.run("native:basicstatisticsforfields", {"INPUT_LAYER": a, "FIELD_NAME": "area"})
check(r.ok and any(label and "20" in text for label, text in r.values), "statistics: the numbers are listed")
check(not any(o["lid"] == a.id() for o in r.outputs), "the input is not listed as made")

r = lib.run("native:createspatialindex", {"INPUT": a})
check(r.ok and all(not o["is_new"] for o in r.outputs) and a.name() == "a",
      "a tool that hands its input back does not rename it")

# ---- failed ---------------------------------------------------------------------------------------------------
lib.clear()
parcels = lib.layer("parcels", 20)
bow = QgsVectorLayer("Polygon?crs=EPSG:32636", "bow", "memory")
f = QgsFeature()
f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0, 10 10, 10 0, 0 10, 0 0))"))
bow.dataProvider().addFeatures([f])
QgsProject.instance().addMapLayer(bow)
r = lib.run("native:dissolve", {"INPUT": bow})
r_bad = lib.run("native:extractbyexpression", {"INPUT": parcels, "EXPRESSION": "nofield > ("})
check(not r_bad.ok and not r_bad.cancelled and r_bad.errors and "xpression" in r_bad.errors[-1],
      f"failed: the run's own error line ({r_bad.errors})")
c = card(r_bad)
t = lib.texts(c)
check("The tool did not finish" in t and "Done" not in t and r_bad.errors[-1].strip() in t, "the card says it failed")
check("Features out" not in t and "Computed" not in t and "Sum of" not in t, "and claims no result")
check(lib.button(c, "Zoom to result") is None and lib.button(c, "Run it on another layer") is None,
      "no result buttons after a failure")
lib.button(c, "Copy details").click()
check("Incomplete expression" in QgsApplication.clipboard().text(), "copy details copies the log")

# a failure an explanation rule knows
from biruni import explain_rules  # noqa: E402

explain._instance = explain.Explainer(testing.FakePlugin())
r_bad.errors = ["ERROR 1: PROJ: proj_create_from_database: Cannot find proj.db"]
found = explain.explain_text(r_bad.errors[0])
check(found is not None, "the sample message has a rule")
if found:
    t = lib.texts(card(r_bad))
    check(found["title"] in t and found["cause"] in t and found["fix"] in t, "title, cause and what to do are shown")

# ---- cancelled ------------------------------------------------------------------------------------------------
r = lib.run("native:buffer", {"INPUT": parcels, "DISTANCE": 1}, cancel=True)
check(r is not None and r.cancelled, "cancelled is recorded")
t = lib.texts(card(r))
check("Cancelled" in t and "did not finish" not in t and "Done" not in t and "Features out" not in t,
      "a cancelled run is not an error, and claims no result")

# ---- raster ---------------------------------------------------------------------------------------------------
lib.clear()
tif = os.path.join(tmp, "dem.tif")
from osgeo import gdal, osr  # noqa: E402

ds = gdal.GetDriverByName("GTiff").Create(tif, 20, 20, 1, gdal.GDT_Float32)
ds.SetGeoTransform((500000, 10, 0, 3300000, 0, -10))
srs = osr.SpatialReference()
srs.ImportFromEPSG(32636)
ds.SetProjection(srs.ExportToWkt())
ds.GetRasterBand(1).Fill(5)
ds = None
from qgis.core import QgsRasterLayer  # noqa: E402

dem = QgsRasterLayer(tif, "dem")
QgsProject.instance().addMapLayer(dem)
r = lib.run("gdal:translate", {"INPUT": dem})
check(r.ok and r.outputs and r.outputs[0]["temporary"] and os.path.exists(r.outputs[0]["path"]),
      "a temporary raster: a temporary file")
check(r.outputs[0]["count"] is None and r.ticket.count_in is None, "a raster has no feature counts")
check(r.outputs[0]["name"].endswith(" - dem"), f"and is named after its input ({r.outputs[0]['name']})")
t = lib.texts(card(r))
check("Temporary file, not kept for later" in t and "Features" not in t, "the card says so")

# ---- message bar ------------------------------------------------------------------------------------------------
item = result.announce(r, None)
check(item is not None and "Done" in item.text() and "dem" in item.text(), f"the bar says it ({item.text()!r})")

from qgis.PyQt.QtWidgets import QTextBrowser  # noqa: E402

named = QgsRasterLayer(tif, 'a & b < c <img src="x.png">')
QgsProject.instance().addMapLayer(named)
r = lib.run("gdal:translate", {"INPUT": named})
item = result.announce(r, None)
shown = " ".join(b.toPlainText() for b in item.findChildren(QTextBrowser))
check('a & b < c <img src="x.png">' in shown, f"a layer's name is shown as it is, never read as markup ({shown!r})")

# ---- a filtered table too large for the engine to count ---------------------------------------------------------
from osgeo import ogr  # noqa: E402

big = os.path.join(os.path.dirname(tif), "big.gpkg")
store = ogr.GetDriverByName("GPKG").CreateDataSource(big)
rows = store.CreateLayer("big", geom_type=ogr.wkbNone)
rows.CreateField(ogr.FieldDefn("n", ogr.OFTInteger))
store.ExecuteSQL("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<150000) "
                 "INSERT INTO big(n) SELECT x FROM c")
rows = store = None
table = QgsVectorLayer(big + "|layername=big", "big", "ogr")
QgsProject.instance().addMapLayer(table)
check(result._count(table, None) == 150000, "a whole table is counted")
table.setSubsetString("n <= 7")
check(result._count(table, None) in (None, 7), f"the engine's guess ({table.featureCount()}) is not shown as a count")

# ---- words -----------------------------------------------------------------------------------------------------
from qgis.core import QgsCoordinateReferenceSystem as Crs  # noqa: E402

check(result.crs_name(Crs("EPSG:32736")) == "UTM zone 36 south", "UTM south")
check("EPSG:3857" in result.crs_name(Crs("EPSG:3857")), "another system keeps its name and code")

# ---- time ------------------------------------------------------------------------------------------------------
check(timing.estimate("t:x", 1000) is None, "nothing known: no estimate")
timing.note("t:x", 10, 0.1)
check(timing.estimate("t:x", 1000) is None, "a tiny run says nothing about speed")
for s in (2.0, 4.0, 3.0):
    timing.note("t:x", 2000, s)
check(abs(timing.estimate("t:x", 4000) - 6.0) < 1e-6, "the median rate")
for _ in range(40):
    timing.note("t:x", 1000, 1.0)
check(abs(timing.estimate("t:x", 1000) - 1.0) < 1e-6, "only the last 20 runs")

testing.assert_no_closures(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins",
                                        "biruni", "tool_window", "result_view.py"))
check(True, "no closures on signals")
rc = done()
sys.stdout.flush()
os._exit(rc)
