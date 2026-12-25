r"""The check costs little on the window thread: ten layers, one of them a filtered layer of 300,000 rows, one a
filtered Shapefile of a million. No feature is read and no filtered layer is counted there; the task does that, and
runs in the real task manager.

Run:  engine\bin\python-qgis.bat tests\test_tool_check_cost.py
"""
import os
import statistics
import time

from tool_check_lib import check, context, done, facts, folder, gather, layer, rules, square, temp
from osgeo import ogr, osr
from qgis.core import QgsProject, QgsVectorLayer, QgsVectorLayerFeatureSource
from qgis.PyQt.QtCore import QCoreApplication, QObject

from biruni.ui_kit.jobs import JobRunner

project = QgsProject.instance()


def big(name, driver, n):
    path = os.path.join(folder, name)
    source = ogr.GetDriverByName(driver).CreateDataSource(path)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32636)
    table = source.CreateLayer("t", srs, ogr.wkbPolygon)
    table.CreateField(ogr.FieldDefn("n", ogr.OFTInteger))
    table.StartTransaction()
    for i in range(n):
        f = ogr.Feature(table.GetLayerDefn())
        f.SetField(0, i)
        x, y = 500000 + i % 1000 * 10, 3300000 + i // 1000 * 10
        f.SetGeometry(ogr.CreateGeometryFromWkt(square(x, y, 5)))
        table.CreateFeature(f)
    table.CommitTransaction()
    source = None
    made = QgsVectorLayer(path, name, "ogr")
    assert made.isValid()
    project.addMapLayer(made)
    return made


layers = [layer(f"small{i}", [square(500000 + j * 100, 3300000, 50) for j in range(10)]) for i in range(8)]
filtered = big("filtered300k.gpkg", "GPKG", 300000)
filtered.setSubsetString("n % 3 = 0")
shapes = big("million.shp", "ESRI Shapefile", 1000000)
shapes.setSubsetString("n < 3")
layers += [filtered, shapes]
params = {"LAYERS": [x.id() for x in layers], "OUTPUT": temp()}

# nothing on this thread may read features or count a filtered layer
read = []
kept = [(c, n, c.__dict__.get(n)) for c, n in ((QgsVectorLayer, "getFeatures"), (QgsVectorLayer, "featureCount"),
                                               (QgsVectorLayerFeatureSource, "getFeatures"))]
originals = QgsVectorLayer.getFeatures, QgsVectorLayerFeatureSource.getFeatures, QgsVectorLayer.featureCount
QgsVectorLayer.getFeatures = lambda self, *a: read.append(("read", self.name())) or originals[0](self, *a)
QgsVectorLayerFeatureSource.getFeatures = lambda self, *a: read.append(("read", "source")) or originals[1](self, *a)


def counting(self, *a):
    if self.subsetString():
        read.append(("count of a filtered layer", self.name()))
    return originals[2](self, *a)


QgsVectorLayer.featureCount = counting
times = []
for _ in range(15):
    facts.forget()
    start = time.perf_counter()
    f = gather("native:mergevectorlayers", params)
    rules.check(f)
    facts.deep_job(f)
    times.append((time.perf_counter() - start) * 1000)
for cls, name, own in kept:
    if own is None:
        delattr(cls, name)
    else:
        setattr(cls, name, own)
check(not read, f"nothing read and no filtered layer counted on the window thread {read[:3]}")
median = statistics.median(times)
check(median < 20, f"ten layers: median {median:.1f} ms, first {times[0]:.1f} ms, worst {max(times):.1f} ms")
for alg_id, p in (("native:buffer", {"INPUT": shapes.id(), "DISTANCE": 10, "OUTPUT": temp()}),
                  ("native:clip", {"INPUT": filtered.id(), "OVERLAY": shapes.id(), "OUTPUT": temp()})):
    facts.forget()
    start = time.perf_counter()
    f = gather(alg_id, p)
    rules.check(f)
    facts.deep_job(f)
    spent = (time.perf_counter() - start) * 1000
    check(spent < 50, f"{alg_id} on the big filtered layers: {spent:.1f} ms")

# the task, in the task manager
facts.forget()
parent = QObject()
runner = JobRunner(parent, debounce_ms=0)
logged = []
facts.log = lambda where, exc: logged.append(f"{where}: {exc}")
answers, errors = [], []
runner.done.connect(lambda _g, r: answers.append(r))
runner.failed.connect(lambda _g, text: errors.append(text))
f = gather("native:buffer", {"INPUT": filtered.id(), "DISTANCE": 10, "OUTPUT": os.path.join(folder, "o.gpkg")},
           context())
job = facts.deep_job(f)
start = time.monotonic()
runner.submit(*job)
while not answers and not errors and time.monotonic() - start < 20:
    QCoreApplication.processEvents()
    time.sleep(0.01)
took = time.monotonic() - start
check(bool(answers) and not errors and not logged, f"the task answers ({took:.1f} s) {errors} {logged}")
if answers:
    check(answers[0]["counts"][filtered.id()] == 100000, f"the count of the filtered layer {answers[0]['counts']}")
    check(answers[0]["shapes"][filtered.id()][:2] == (0, 2000), f"2,000 shapes {answers[0]['shapes']}")
    found = {x.id: x for x in rules.check(f, answers[0])}
    check("100,000" in found["filtered"].text, found["filtered"].text)
check(took < 4, "within its limits")
runner.teardown()
done()
