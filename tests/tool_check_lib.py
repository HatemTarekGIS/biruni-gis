"""What the tests of the check before a run share: the engine with its tool providers, real layers on disk, and a
host that does what the window's does, with real runs."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransformContext,  # noqa: E402
                       QgsFeature, QgsField, QgsFields, QgsGeometry, QgsProcessingContext,
                       QgsProcessingOutputLayerDefinition, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_check_profile_")
app = QgsApplication([], True)
app.initQgis()
sys.path.insert(0, os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from qgis.PyQt.QtCore import QMetaType  # noqa: E402

Processing.initialize()
_KEEP = []


def _provider(module, name):
    try:
        made = getattr(__import__(module, fromlist=[name]), name)()
    except ImportError:
        return
    _KEEP.append(made)
    QgsApplication.processingRegistry().addProvider(made)


_provider("grassprovider.grass_provider", "GrassProvider")
_provider("processing_saga_nextgen.processing.provider", "SagaNextGenAlgorithmProvider")
_provider("biruni.algorithms", "BiruniProvider")

from biruni.tool_window import facts, findings, rules  # noqa: E402
from biruni.tool_window.host import Host  # noqa: E402

failures = []
folder = tempfile.mkdtemp(prefix="check_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def done():
    print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
    os._exit(1 if failures else 0)


def alg(alg_id):
    return QgsApplication.processingRegistry().algorithmById(alg_id)


_N = [0]


def square(x, y, side):
    return f"POLYGON(({x} {y},{x + side} {y},{x + side} {y + side},{x} {y + side},{x} {y}))"


def write(path, wkts, epsg="EPSG:32636", fields=(("n", QMetaType.Type.Int),), rows=None):
    """A file of one geometry type from WKT."""
    qfields = QgsFields()
    for name, kind in fields:
        qfields.append(QgsField(name, kind))
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = {".shp": "ESRI Shapefile", ".gpkg": "GPKG", ".geojson": "GeoJSON"}[os.path.splitext(path)[1]]
    options.fileEncoding = "UTF-8"
    kind = QgsGeometry.fromWkt(wkts[0]).wkbType() if wkts else Qgis.WkbType.Polygon
    crs = QgsCoordinateReferenceSystem(epsg) if epsg else QgsCoordinateReferenceSystem()
    writer = QgsVectorFileWriter.create(path, qfields, kind, crs, QgsCoordinateTransformContext(), options)
    for i, wkt in enumerate(wkts):
        f = QgsFeature(qfields)
        f.setAttributes(list(rows[i]) if rows else [i] + [None] * (len(fields) - 1))
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        writer.addFeature(f)
    del writer
    return path


def layer(name, wkts=None, epsg="EPSG:32636", ext=".gpkg", add=True, **kw):
    _N[0] += 1
    if wkts is None:
        wkts = [square(500000 + i * 100, 3300000, 50) for i in range(10)]
    made = QgsVectorLayer(write(os.path.join(folder, f"{name}_{_N[0]}{ext}"), wkts, epsg, **kw), name, "ogr")
    assert made.isValid(), name
    if add:
        QgsProject.instance().addMapLayer(made)
    return made


def degrees_layer(name="land", **kw):
    return layer(name, [square(31.20 + i * 0.01, 30.00, 0.002) for i in range(10)], "EPSG:4326", **kw)


def temp():
    return QgsProcessingOutputLayerDefinition("TEMPORARY_OUTPUT")


def context():
    made = QgsProcessingContext()
    made.setProject(QgsProject.instance())
    return made


def gather(alg_id, parameters, ctx=None):
    return facts.gather(alg(alg_id), parameters, ctx or context(), QgsProject.instance())


def deep(f):
    """The task, run here."""
    job = facts.deep_job(f)
    return None if job is None else job[0](job[1], None)


def found(alg_id, parameters, run_deep=False, ctx=None):
    """-> {id: Finding}"""
    f = gather(alg_id, parameters, ctx)
    return {x.id: x for x in rules.check(f, deep(f) if run_deep else None)}


class FakeHost(Host):
    """Holds the parameters as the window does; side runs are real runs."""

    def __init__(self, alg_id, parameters):
        self.alg_id = alg_id
        self.alg = alg(alg_id)
        self.values = dict(parameters)
        self.ctx = context()
        self.next_run = []
        self.rechecks = 0

    def parameters(self):
        return dict(self.values)

    def context(self):
        return self.ctx

    def set_value(self, name, value):
        self.values[name] = value

    def mark(self, name, severity):
        pass

    def side_run(self, alg_id, params, done):
        try:
            done(True, processing.run(alg_id, params))
        except Exception as e:  # noqa: BLE001
            print("side run failed:", e)
            done(False, {})

    def for_next_run(self, fn):
        self.next_run.append(fn)

    def recheck(self):
        self.rechecks += 1

    def window(self):
        return None

    def fix(self, finding, fix_id=None):
        findings.apply(next(x for x in finding.fixes if fix_id in (None, x.id)), self)


def clear():
    QgsProject.instance().removeAllMapLayers()
    facts.forget()
