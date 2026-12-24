r"""No tool erases its own input: the engine's tools and Biruni's, from a script, the tool window and the batch window,
with a path, a layer of the map and "selected features only"; and what is allowed still runs.

Run:  engine\bin\python-qgis.bat tests\test_tool_guard.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransformContext,  # noqa: E402
                       QgsFeature, QgsField, QgsFields, QgsGeometry, QgsProcessingContext, QgsProcessingException,
                       QgsProcessingFeatureSourceDefinition, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_guard_profile_")
app = QgsApplication([], True)
app.initQgis()
sys.path.insert(0, os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from qgis.PyQt.QtCore import QMetaType  # noqa: E402
from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402

Processing.initialize()
from biruni import tool_guard  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
tool_guard.install()
tool_guard.install()  # twice is once
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def make(name, driver="ESRI Shapefile"):
    path = os.path.join(tempfile.mkdtemp(prefix="guard_"), name)
    f = QgsFields()
    f.append(QgsField("n", QMetaType.Type.Int))
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.fileEncoding = driver, "UTF-8"
    w = QgsVectorFileWriter.create(path, f, Qgis.WkbType.Polygon, QgsCoordinateReferenceSystem("EPSG:32636"),
                                   QgsCoordinateTransformContext(), o)
    for i in range(20):
        ft = QgsFeature(f)
        ft.setAttributes([i])
        ft.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0,{i + 1} 0,{i + 1} 1,{i} 1,{i} 0))"))
        w.addFeature(ft)
    del w
    return path


def count(path):
    lyr = QgsVectorLayer(path, "x", "ogr")
    return lyr.featureCount() if lyr.isValid() else -1


def refused(alg, params):
    try:
        processing.run(alg, params)
        return False
    except QgsProcessingException as e:
        return "also an input" in str(e)


# ---- scripts ---------------------------------------------------------------------------------------------------
for ext, driver in ((".shp", "ESRI Shapefile"), (".gpkg", "GPKG")):
    for alg, extra in (("native:buffer", {"DISTANCE": 1}), ("native:dissolve", {}), ("biruni:numberfeatures", {})):
        p = make("a" + ext, driver)
        lyr = QgsVectorLayer(p, "a", "ogr")
        QgsProject.instance().addMapLayer(lyr)
        lyr.selectByIds([0, 1])
        for how, value in (("path", p), ("layer", lyr), ("layer id", lyr.id()),
                           ("selected only", QgsProcessingFeatureSourceDefinition(lyr.id(), True))):
            check(refused(alg, dict(INPUT=value, OUTPUT=p, **extra)), f"{alg} {ext} from a {how}: refused")
        QgsProject.instance().removeAllMapLayers()
        lyr = None
        check(count(p) == 20, f"{alg} {ext}: all 20 rows still there ({count(p)})")

p = make("list.shp")
check(refused("native:mergevectorlayers", {"LAYERS": [p, make("b.shp")], "OUTPUT": p}) and count(p) == 20,
      "a list of layers: refused")

# ---- what is allowed ---------------------------------------------------------------------------------------------
p = make("in.shp")
out = os.path.join(os.path.dirname(p), "out.shp")
processing.run("native:buffer", {"INPUT": p, "DISTANCE": 1, "OUTPUT": out})
processing.run("native:buffer", {"INPUT": p, "DISTANCE": 1, "OUTPUT": out})
check(count(out) == 20, "another name runs, twice")
r = processing.run("native:buffer", {"INPUT": p, "DISTANCE": 1, "OUTPUT": "TEMPORARY_OUTPUT"})
check(r["OUTPUT"].featureCount() == 20, "a temporary output runs")
g = make("g.gpkg", "GPKG")
layers = [QgsVectorLayer(g, "second", "ogr")]
processing.run("native:package", {"LAYERS": layers, "OVERWRITE": False, "SAVE_STYLES": False, "OUTPUT": g})
check(count(g + "|layername=second") == 20 and count(g + "|layername=g") == 20, "package adds beside the input")
check(refused("native:package", {"LAYERS": layers, "OVERWRITE": True, "OUTPUT": g}), "package that replaces: refused")
processing.run("native:savefeatures", {"INPUT": g + "|layername=g", "OUTPUT": g, "LAYER_NAME": "third",
                                       "ACTION_ON_EXISTING_FILE": 1})
check(count(g + "|layername=third") == 20 and count(g + "|layername=g") == 20, "save as a new table beside the input")
check(refused("native:savefeatures", {"INPUT": g + "|layername=g", "OUTPUT": g, "LAYER_NAME": "g",
                                      "ACTION_ON_EXISTING_FILE": 1}), "save over its own table: refused")
layers = None

# ---- the windows ---------------------------------------------------------------------------------------------------
from processing.gui.algorithm_widget import AlgorithmWidget  # noqa: E402
from processing.gui.BatchPanel import BatchPanel  # noqa: E402

said = []
QMessageBox.warning = staticmethod(lambda _p, _t, text, *a: said.append(text))
p = make("w.shp")
alg = QgsApplication.processingRegistry().createAlgorithmById("native:buffer")
w = AlgorithmWidget(alg)
w.mainWidget().setParameters({"INPUT": p, "DISTANCE": 1, "OUTPUT": p})
w.runAlgorithm()
check(len(said) == 1 and "also an input" in said[0] and count(p) == 20, f"the tool window refuses ({said})")


class Bar:
    said = []

    def pushWarning(self, _title, text):  # noqa: N802
        self.said.append(text)


class Panel:
    alg = alg

    class parent:  # noqa: N801
        @staticmethod
        def messageBar():  # noqa: N802
            return Bar()


row = tool_guard._batch(lambda self, *a, **k: ({"INPUT": p, "DISTANCE": 1, "OUTPUT": p}, True))
check(row(Panel(), 0, context=QgsProcessingContext()) == ({}, False) and len(Bar.said) == 1, "a batch row: refused")
row = tool_guard._batch(lambda self, *a, **k: ({"INPUT": p, "DISTANCE": 1, "OUTPUT": out}, True))
check(row(Panel(), 0, context=QgsProcessingContext())[1] is True, "a good batch row passes")
check(getattr(BatchPanel.parametersForRow, "_biruni_guarded", False), "the batch window is guarded")

print("ALL PASS" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
