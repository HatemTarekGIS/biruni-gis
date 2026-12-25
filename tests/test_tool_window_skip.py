r"""The tool window with all its parts real (window, check, result): an invalid shape is found before the run, the button
"Skip the invalid ones in this run" acts, says so, and ends with that run.

Run:  engine\bin\python-qgis.bat tests\test_tool_window_skip.py
"""
import tool_window_testlib as lib

plugin, check, done = lib.boot("en")

from biruni import tool_window  # noqa: E402
from biruni.tool_window import findings  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402
from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer  # noqa: E402

project = QgsProject.instance()
layer = QgsVectorLayer("Polygon?crs=EPSG:32636&field=id:integer", "bad < parcels", "memory")
shapes = ["POLYGON((500000 3300000,500050 3300050,500050 3300000,500000 3300050,500000 3300000))"]
shapes += [f"POLYGON(({x} 3300000,{x + 50} 3300000,{x + 50} 3300050,{x} 3300050,{x} 3300000))"
           for x in range(500100, 501000, 100)]
rows = []
for i, wkt in enumerate(shapes):
    row = QgsFeature(layer.fields())
    row.setGeometry(QgsGeometry.fromWkt(wkt))
    row.setAttribute("id", i)
    rows.append(row)
layer.dataProvider().addFeatures(rows)
project.addMapLayer(layer)
lib.set_active(layer)

w = tool_window.open("native:centroids", {"INPUT": layer.id(), "OUTPUT": "TEMPORARY_OUTPUT"})
dress = tool_window.dressing(w)


def ids():
    return [f.id for f in dress.findings]


def run():
    before = set(project.mapLayers())
    ended = []
    w.algorithmFinished.connect(lambda ok, _r: ended.append(ok))
    w.runAlgorithm()
    lib.wait(lambda: ended and not w.isRunning(), 30)
    testing.pump(100)
    return ended[0] if ended else None, [project.mapLayer(x) for x in set(project.mapLayers()) - before]


from biruni.tool_window import tables  # noqa: E402

if "native:centroids" not in tables.STOPS_ON_INVALID:
    w.close()
    w = tool_window.open("native:dissolve", {"INPUT": layer.id(), "FIELD": ["id"], "OUTPUT": "TEMPORARY_OUTPUT"})
    dress = tool_window.dressing(w)
check(lib.wait(lambda: "invalid-shapes" in ids(), 15), f"the invalid shape is found ({ids()})")
warning = next(f for f in dress.findings if f.id == "invalid-shapes")
findings.apply(next(x for x in warning.fixes if x.id == "skip-invalid"), dress.host)
check(lib.wait(lambda: "invalid-skipped" in ids(), 15) and "invalid-shapes" not in ids(),
      f"the window says that they will be left out ({ids()})")
ok, made = run()
check(ok and len(made) == 1 and made[0].featureCount() == 9, f"nine of ten came out ({ok}, {[x.featureCount() for x in made]})")
check(made and made[0].name().endswith("- bad < parcels"), f"named after the tool and the layer ({[x.name() for x in made]})")
check(dress.record is not None and dress.record.ok and w.tabWidget().count() == 3, "the result page is there")
w.showParameters()
dress.schedule()
check(lib.wait(lambda: "invalid-shapes" in ids(), 15) and "invalid-skipped" not in ids(), "the next run is checked anew")
ok, made = run()
check(ok is False or any(x.featureCount() == 10 for x in made), f"the second run did not skip ({ok})")
w.close()
done()
