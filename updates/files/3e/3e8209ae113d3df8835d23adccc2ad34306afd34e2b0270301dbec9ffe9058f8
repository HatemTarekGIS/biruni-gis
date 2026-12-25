import functools
import time

from qgis.core import QgsProcessingAlgorithm, QgsProcessingException
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QThread

from ..i18n import tr


_LAST_PUMP = [0.0]


def keep_alive():
    """For a tool that has to run on the main thread (it may edit the layer): let the window repaint - progress bar,
    no "not responding" - about four times a second, without letting a click reach a half-done run."""
    app = QCoreApplication.instance()
    if app is None or QThread.currentThread() is not app.thread():
        return
    now = time.monotonic()
    if now - _LAST_PUMP[0] >= 0.25:
        _LAST_PUMP[0] = now
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)


def _closing(run):
    """``processAlgorithm`` that closes its output files when it ends, whatever still refers to them. A file is
    otherwise closed when Python lets go of the sink, and an error caught somewhere below (matplotlib keeps some from
    drawing a chart) holds the whole call, sink included: the result was then "not correctly generated"."""
    @functools.wraps(run)
    def processAlgorithm(self, *args, **kwargs):  # noqa: N802
        outer = getattr(self, "_open_sinks", None)
        self._open_sinks = []
        try:
            return run(self, *args, **kwargs)
        finally:
            sinks, self._open_sinks = self._open_sinks, outer
            for sink in sinks:
                if not sip.isdeleted(sink) and sip.ispyowned(sink):     # deleting it is what closes the file
                    sip.delete(sink)
    return processAlgorithm


class BiruniAlgorithm(QgsProcessingAlgorithm):
    """Common plumbing: translated texts, one class per tool."""

    ID = ""
    NAME = ""
    GROUP = ""
    GROUP_ID = ""
    HELP = ""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "processAlgorithm" in cls.__dict__:
            cls.processAlgorithm = _closing(cls.__dict__["processAlgorithm"])

    def parameterAsSink(self, *args, **kwargs):  # noqa: N802
        sink, address = super().parameterAsSink(*args, **kwargs)
        if sink is not None and getattr(self, "_open_sinks", None) is not None:
            self._open_sinks.append(sink)
        return sink, address

    def name(self):
        return self.ID

    def displayName(self):  # noqa: N802
        return tr(self.NAME)

    def group(self):
        return tr(self.GROUP)

    def groupId(self):  # noqa: N802
        return self.GROUP_ID

    def shortHelpString(self):  # noqa: N802
        return tr(self.HELP)

    def createInstance(self):  # noqa: N802
        return type(self)()

    # An output that is one of the inputs erases it before it is read (D-09, L17-01). Asked twice: the dialog and
    # processing.run call checkParameterValues, a model calls only prepareAlgorithm.
    def checkParameterValues(self, parameters, context):  # noqa: N802
        ok, msg = super().checkParameterValues(parameters, context)
        if ok:
            msg = same_file_message(self, parameters, context)
            ok = not msg
        return ok, msg

    def prepareAlgorithm(self, parameters, context, feedback):  # noqa: N802
        msg = same_file_message(self, parameters, context)
        if msg:
            raise QgsProcessingException(msg)
        return super().prepareAlgorithm(parameters, context, feedback)


def _static(value):
    from qgis.core import QgsProperty

    return value.staticValue() if isinstance(value, QgsProperty) else value


def _output_address(value):
    """The address a destination parameter was given ("" for a temporary one)."""
    from qgis.core import QgsProcessingOutputLayerDefinition

    if isinstance(value, QgsProcessingOutputLayerDefinition):
        value = value.sink
    value = _static(value)
    return value if isinstance(value, str) else ""


def _input_addresses(definition, parameters, context):
    """The files an input parameter names: layers, "selected only" layers, lists of layers, plain files."""
    from qgis.core import QgsMapLayer, QgsProcessingFeatureSourceDefinition, QgsProcessingParameters, QgsProcessingUtils

    kind, name = definition.type(), definition.name()
    value = parameters.get(name)
    if value is None or value == "":
        return []
    if kind == "file":
        return [QgsProcessingParameters.parameterAsFile(definition, parameters, context)]
    if kind == "multilayer":
        layers = QgsProcessingParameters.parameterAsLayerList(definition, parameters, context) or ()
        return [lyr.source() for lyr in layers if lyr is not None]
    if kind not in ("source", "vector", "raster", "layer", "mesh", "pointcloud", "maplayer"):
        return []
    if isinstance(value, QgsProcessingFeatureSourceDefinition):
        value = value.source
    value = _static(value)
    if isinstance(value, str):
        lyr = QgsProcessingUtils.mapLayerFromString(value, context, False)     # a layer of the map, never a file read
        value = lyr if lyr is not None else value
    if isinstance(value, QgsMapLayer):
        return [value.source()]
    return [value] if isinstance(value, str) else []


def _outputs(alg, parameters, context):
    """The addresses this run replaces. Two engine tools can add to a file instead: a table they add beside the
    input in the same GeoPackage is no harm."""
    from qgis.core import QgsProcessingParameters

    out = [_output_address(parameters.get(d.name())) for d in alg.parameterDefinitions()
           if d.isDestination() and d.type() != "folderDestination"]
    if alg.id() == "native:package":
        d = alg.parameterDefinition("OVERWRITE")
        return out if d is None or QgsProcessingParameters.parameterAsBool(d, parameters, context) else []
    if alg.id() == "native:savefeatures" and parameters.get("ACTION_ON_EXISTING_FILE") not in (None, 0):
        table = str(_static(parameters.get("LAYER_NAME")) or "")
        return [f"{o}|layername={table}" if o and table else o for o in out]
    return out


def same_file_message(alg, parameters, context):
    """The reason this run would erase its own input, or "". Works for the tools of the engine too (tool_guard)."""
    from .. import safe_write

    outputs = [o for o in _outputs(alg, parameters, context) if o]
    if not outputs:
        return ""
    inputs = []
    for d in alg.parameterDefinitions():
        if not d.isDestination():
            inputs += _input_addresses(d, parameters, context)
    try:
        safe_write.refuse_same(outputs, [i for i in inputs if i])
    except safe_write.SameData as e:
        return str(e)
    return ""


def ellipsoid_of(context, crs=None):
    """The ellipsoid to measure on: the project's, else the layer's own, else WGS 84 (a project may say NONE)."""
    e = (context.ellipsoid() or "").strip() if context is not None else ""
    if e and e.upper() != "NONE":
        return e
    if crs is not None and crs.isValid() and crs.ellipsoidAcronym():
        return crs.ellipsoidAcronym()
    return "EPSG:7030"


def ground_measure(crs, context):
    """A QgsDistanceArea that measures lengths and areas on the ground (ellipsoid) for a layer in degrees."""
    from qgis.core import QgsDistanceArea

    da = QgsDistanceArea()
    da.setSourceCrs(crs, context.transformContext())
    da.setEllipsoid(ellipsoid_of(context, crs))
    return da


def equal_area_crs(lon, lat, crs):
    """A metric equal-area system centred on (lon, lat), on the ellipsoid of the geographic `crs`: areas measured in
    it are the ground (ellipsoid) areas, anywhere on Earth."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsEllipsoidUtils

    ell = QgsEllipsoidUtils.ellipsoidParameters(crs.ellipsoidAcronym() or "EPSG:7030")
    axes = f"+a={ell.semiMajor} +b={ell.semiMinor}" if ell.valid else "+ellps=WGS84"
    return QgsCoordinateReferenceSystem.fromProj(
        f"+proj=laea +lat_0={lat:.9f} +lon_0={lon:.9f} +x_0=0 +y_0=0 {axes} +units=m +no_defs")


def polygonal(geom):
    """The polygon part of a geometry (GEOS overlays may return collections
    with stray points/lines), as a multipolygon; None when there is none."""
    from qgis.core import Qgis, QgsGeometry

    if geom is None or geom.isEmpty():
        return None
    if geom.type() == Qgis.GeometryType.Polygon:
        g = QgsGeometry(geom)
    else:
        parts = [p for p in geom.asGeometryCollection() if p.type() == Qgis.GeometryType.Polygon]
        if not parts:
            return None
        g = QgsGeometry.collectGeometry(parts)
    g.convertToMultiType()
    return g
