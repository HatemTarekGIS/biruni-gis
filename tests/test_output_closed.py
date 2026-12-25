r"""A tool of Biruni has closed its output files when it ends, even when something still refers to its whole call
(matplotlib keeps an error it caught while drawing a chart, and with it every frame below it). Before: the rates tool's
result was "not correctly generated" until Python happened to tidy up.

Run:  engine\bin\python-qgis.bat tests\test_output_closed.py
"""
import gc
import os
import random
import sys

import tool_window_testlib as lib

plugin, check, done = lib.boot("en", install=False)

from biruni.algorithms.base import BiruniAlgorithm  # noqa: E402
from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProcessingContext,  # noqa: E402
                       QgsProcessingException, QgsProcessingFeedback, QgsProcessingParameterFeatureSink,
                       QgsProcessingParameterFeatureSource, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

KEPT = []


class Holding(BiruniAlgorithm):
    ID = NAME = "holding"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFeatureSource("INPUT", "in"))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", "out"))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        source = self.parameterAsSource(parameters, "INPUT", context)
        sink, address = self.parameterAsSink(parameters, "OUTPUT", context, source.fields(), source.wkbType(),
                                             source.sourceCrs())
        for feature in source.getFeatures():
            sink.addFeature(feature)
        KEPT.append(sys._getframe())
        if parameters.get("FAIL"):
            raise QgsProcessingException("stopped")
        return {"OUTPUT": address}


random.seed(1)
memory = QgsVectorLayer("Polygon?crs=EPSG:32636&field=ev:integer&field=pop:integer&field=nm:string", "areas", "memory")
rows = []
for i in range(40):
    x, y = 500000 + (i % 8) * 1000, 3300000 + (i // 8) * 1000
    row = QgsFeature(memory.fields())
    row.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} {y},{x + 1000} {y},{x + 1000} {y + 1000},{x} {y + 1000},{x} {y}))"))
    row.setAttributes([random.randint(0, 30), random.randint(50, 9000), f"n{i}"])
    rows.append(row)
memory.dataProvider().addFeatures(rows)
folder = lib.folder()
path = os.path.join(folder, "in.gpkg")
QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(),
                                          QgsVectorFileWriter.SaveVectorOptions())
layer = QgsVectorLayer(path, "areas", "ogr")
QgsProject.instance().addMapLayer(layer)


def run(alg, parameters):
    context, feedback = QgsProcessingContext(), QgsProcessingFeedback()
    context.setProject(QgsProject.instance())
    return alg.run(parameters, context, feedback)


gc.collect()
gc.disable()
for ext in ("gpkg", "shp", "geojson"):
    out = os.path.join(folder, f"held.{ext}")
    _result, ok = run(Holding().create(), {"INPUT": layer.id(), "OUTPUT": out})
    made = QgsVectorLayer(out, "made", "ogr")
    check(ok and made.isValid() and made.featureCount() == 40, f"{ext}: complete while the call is still referred to")
    check(not os.path.exists(out + "-journal"), f"{ext}: no unfinished write beside it")
    del made
out = os.path.join(folder, "failed.gpkg")
_result, ok = run(Holding().create(), {"INPUT": layer.id(), "OUTPUT": out, "FAIL": True})
check(not ok, "a tool that stops says so")
if os.path.exists(out):
    os.remove(out)
check(not os.path.exists(out), "and does not hold its file")
context = QgsProcessingContext()
context.setProject(QgsProject.instance())
alg = Holding().create()
result, ok = alg.run({"INPUT": layer.id(), "OUTPUT": "TEMPORARY_OUTPUT"}, context, QgsProcessingFeedback())
kept = context.temporaryLayerStore().mapLayers() if ok else {}
check(ok and any(x.featureCount() == 40 for x in kept.values()), "a temporary result stays")
for k in range(3):
    out = os.path.join(folder, f"rates{k}.gpkg")
    tool = QgsApplication.processingRegistry().algorithmById("biruni:ssrates").create()
    _result, ok = run(tool, {"INPUT": layer.id(), "EVENTS": "ev", "POPULATION": "pop", "NAME": "nm", "OUTPUT": out})
    made = QgsVectorLayer(out, "made", "ogr")
    check(ok and made.isValid() and made.featureCount() == 40, f"rates, run {k + 1}: the result opens at once")
    del made
gc.enable()
KEPT.clear()
done()
