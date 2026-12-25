"""What the check may know: only metadata of layers and text of paths, read on the window thread within 20 ms.
No feature is read, no file opened, no network path touched here; anything dearer is in ``deep_job``.

What is dear and was measured: ``featureCount()`` of a filtered Shapefile with a million rows takes 0.7 s, and the
count of a filtered GeoPackage with 300,000 rows is simply wrong (it gives all the rows). So the count and the extent of
a filtered layer are never asked here: the count comes from the task, the extent stays unknown."""
import ctypes
import math
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext,
                       QgsFeatureRequest, QgsMapLayer, QgsMessageLog, QgsProcessingFeatureSourceDefinition,
                       QgsProcessingOutputLayerDefinition, QgsProcessingUtils, QgsProperty, QgsRectangle,
                       QgsVectorLayer, QgsVectorLayerFeatureSource)
from qgis.PyQt.QtCore import QObject

from .. import metres, safe_write, tool_paths
from ..algorithms import base
from . import tables

LOCAL_FILES = ("ogr", "spatialite", "delimitedtext", "gdal")
CHEAP_EXT = (".shp", ".dbf", ".gpkg", ".fgb", ".sqlite")
SMALL_FILE = 20 * 1024 * 1024           # other formats: counting may read the whole file
SAMPLE, SECONDS = 2000, 1.0             # the limits of the task: features of a shape sample, seconds of each step
PROBE_SECONDS = 2.0                     # a share that does not answer
NO_LAYER = ("source", "vector", "raster", "layer", "maplayer", "multilayer")
UNKNOWN = object()                      # a value given as an expression or data-defined


@dataclass
class LayerFact:
    param: str
    lid: str = ""
    name: str = ""
    kind: str = ""              # "vector", "raster", "table"
    provider: str = ""
    count: int = -1             # -1: not known without reading
    selected: int = 0
    selected_only: bool = False
    iterate: bool = False
    has_filter: bool = False
    modified: bool = False
    crs: object = None
    datum: str = ""
    geographic: bool = False
    unit_m: float = None        # metres in one unit of the system, None: not known
    true_metre: bool = None
    extent: object = None       # QgsRectangle in the layer's system, or None
    cell: float = None
    size: tuple = None          # (columns, rows) of a raster
    path: str = ""
    fields: list = field(default_factory=list)      # [(name, "text" | "number" | "date" | "other")]


@dataclass
class OutputFact:
    param: str
    kind: str = ""
    temporary: bool = True
    path: str = ""
    drive: str = ""             # "fixed", "removable", "network", "cd", "synced"
    exists: bool = None         # None: not looked at
    loaded: list = field(default_factory=list)      # names of the layers of the map that read this file


@dataclass
class Facts:
    alg_id: str = ""
    provider: str = ""
    values: dict = field(default_factory=dict)
    inputs: list = field(default_factory=list)      # [LayerFact]
    outputs: list = field(default_factory=list)     # [OutputFact]
    extra: dict = field(default_factory=dict)


def log(where, exc):
    QgsMessageLog.logMessage(f"tool check, {where}: {type(exc).__name__}: {exc}", "Biruni GIS")


# ---- values -----------------------------------------------------------------------------------------------------
def static(value):
    """The plain value, or UNKNOWN when it is an expression or comes from a field."""
    if isinstance(value, QgsProperty):
        if value.propertyType() == Qgis.PropertyType.Static:
            return value.staticValue()
        return UNKNOWN
    return value


def number(value):
    """A finite number, or None when the value is not a plain one."""
    value = static(value)
    if value is UNKNOWN or isinstance(value, bool) or value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def truth(value):
    value = static(value)
    if value is UNKNOWN:
        return None
    return value not in (None, "", 0, False, "false", "False", "0")


def definition_flag(value, name):
    return bool(value.flags & getattr(QgsProcessingFeatureSourceDefinition.Flag, name))


def _layer(value, context, project):
    """The layer a value names, when it is one of the map or of the context: nothing is ever loaded."""
    if isinstance(value, QgsMapLayer):
        return value
    if isinstance(value, str) and value:
        return project.mapLayer(value) or QgsProcessingUtils.mapLayerFromString(value, context, False)
    return None


# ---- paths ------------------------------------------------------------------------------------------------------
_SYNCED = ("onedrive", "dropbox", "google drive", "googledrive", "my drive", "shared drives", "icloud drive",
           "iclouddrive")


def drive_kind(path):
    """"fixed", "removable", "network", "cd" or "synced", from the text of the path and the type of the drive."""
    p = str(path).replace("/", "\\")
    if p.startswith("\\\\"):
        return "network"
    drive = os.path.splitdrive(p)[0]
    kind = "fixed"
    if drive and os.name == "nt":
        kind = {2: "removable", 4: "network", 5: "cd"}.get(ctypes.windll.kernel32.GetDriveTypeW(drive + "\\"), "fixed")
    if kind in ("fixed", "removable"):
        parts = [s.lower() for s in p.split("\\")[1:-1]]
        if any(s in _SYNCED or s.startswith(("onedrive -", "dropbox (")) for s in parts):
            return "synced"
    return kind


def near(path):
    """Whether the file system may be asked about ``path`` on the window thread."""
    return bool(path) and drive_kind(path) in ("fixed", "synced")


def _plain(path):
    return os.path.normcase(os.path.abspath(str(path).split("|")[0]))


def same(output, source):
    """``safe_write.same_data``; on a share by the text alone, so that the share is not asked."""
    a, b = safe_write.data_path(output), safe_write.data_path(source)
    if not a or not b:
        return False
    if "network" in (drive_kind(a), drive_kind(b)):
        ta, tb = safe_write._table(output), safe_write._table(source)
        return _plain(a) == _plain(b) and not (ta and tb and ta != tb)
    return safe_write.same_data(output, source)


# ---- caches ----------------------------------------------------------------------------------------------------
_GEN = {}           # layer id -> a number that grows when its data change
_WATCHED = {}                       # layer id -> its _Watch
_COUNTS = {}        # (lid, gen) -> count
_SHAPES = {}        # (lid, gen) -> (invalid, checked, whole layer read)
_PAIRS = {}         # pair key -> what is known of the conversion
_PROBES = {}        # (what, path) -> (time, answer)
_CAN = {}           # alg id -> (time, reason or "")


def _changed(lid):
    _GEN[lid] = _GEN.get(lid, 0) + 1
    for store in (_COUNTS, _SHAPES):
        for key in [k for k in store if k[0] == lid]:
            store.pop(key, None)


class _Watch(QObject):
    """Hears that a layer changed or goes away. Named methods, no lambda: they end with this object."""

    def __init__(self, lid):
        super().__init__()
        self.lid = lid

    def touched(self, *_args):
        _changed(self.lid)

    def gone(self, *_args):
        _WATCHED.pop(self.lid, None)
        _changed(self.lid)


def _watch(layer):
    lid = layer.id()
    if lid in _WATCHED:
        return _GEN.get(lid, 0)
    watch = _WATCHED[lid] = _Watch(lid)
    for name in ("dataChanged", "subsetStringChanged", "geometryChanged", "featureAdded", "featuresDeleted",
                 "attributeValueChanged", "editingStopped"):
        signal = getattr(layer, name, None)
        if signal is not None:
            signal.connect(watch.touched)
    layer.willBeDeleted.connect(watch.gone)
    return _GEN.get(lid, 0)


def forget():
    """For tests and when a project is closed."""
    for store in (_COUNTS, _SHAPES, _PAIRS, _PROBES, _CAN):
        store.clear()


# ---- one layer -------------------------------------------------------------------------------------------------
def _kind_of_field(f):
    if f.isNumeric():
        return "number"
    if f.isDateOrTime():
        return "date"
    if f.typeName().lower() in ("string", "text", "varchar", "char") or int(f.type()) == 10:     # QString
        return "text"
    return "other"


def _cheap(layer, path):
    """Whether count and extent of this unfiltered layer are metadata, not a reading of the data."""
    provider = layer.providerType()
    if provider == "memory":
        return True
    if provider not in LOCAL_FILES or not near(path):
        return False
    if os.path.splitext(path)[1].lower() in CHEAP_EXT or os.path.isdir(path):
        return True
    try:
        return os.path.getsize(path) < SMALL_FILE
    except OSError:
        return False


def _datum_name(crs):
    import re

    m = re.search(r'(?:DATUM|ENSEMBLE|TRF)\["([^"]+)"', crs.toWkt(Qgis.CrsWktVariant.Wkt2_2019))
    return m.group(1).replace(" ensemble", "") if m else ""


def _layer_fact(facts, param, layer, context):
    from ..crs import operations

    fact = LayerFact(param, layer.id(), layer.name(), provider=layer.providerType())
    fact.path = safe_write.layer_path(layer)
    crs = layer.crs()
    if isinstance(layer, QgsVectorLayer):
        fact.kind = "vector" if layer.isSpatial() else "table"
        fact.has_filter = bool(layer.subsetString())
        fact.modified = bool(layer.isEditable() and layer.isModified())
        gen = _watch(layer)
        facts.extra["gen"][fact.lid] = gen
        cheap = _cheap(layer, fact.path)
        if fact.provider == "memory" or (cheap and not fact.has_filter):
            fact.count = int(layer.featureCount())
            extent = layer.extent()
            fact.extent = None if extent.isNull() or fact.kind == "table" else QgsRectangle(extent)
        fact.selected = int(layer.selectedFeatureCount())
        fact.fields = [(f.name(), _kind_of_field(f)) for f in layer.fields()]
        facts.extra["geometry"][fact.lid] = {Qgis.GeometryType.Point: "point", Qgis.GeometryType.Line: "line",
                                             Qgis.GeometryType.Polygon: "polygon"}.get(layer.geometryType(), "")
    elif layer.type() == Qgis.LayerType.Raster:
        fact.kind = "raster"
        fact.size = (layer.width(), layer.height())
        if fact.size[0] > 0:
            fact.cell = abs(layer.rasterUnitsPerPixelX())
        if fact.provider == "gdal" and near(fact.path):
            fact.extent = QgsRectangle(layer.extent())
    else:
        fact.kind = "other"
        return fact
    if fact.kind != "table":
        fact.crs = QgsCoordinateReferenceSystem(crs)
        if crs.isValid():
            fact.datum = operations.datum_id(crs)
            fact.geographic = crs.isGeographic()
            fact.unit_m = metres.unit_metres(crs)
            facts.extra["datums"][fact.lid] = _datum_name(crs)
            if not fact.geographic and fact.unit_m is not None:
                fact.true_metre = metres.is_true_metre(crs, fact.extent, context)
                facts.extra["scale"][fact.lid] = metres.point_scale(crs, fact.extent, context)
    return fact


def _add_input(facts, definition, value, context, project):
    override, check = False, None
    selected_only = iterate = condition = False
    limit = -1
    if isinstance(value, QgsProcessingFeatureSourceDefinition):
        selected_only = value.selectedFeaturesOnly
        iterate = definition_flag(value, "FlagCreateIndividualOutputPerInputFeature")
        override = definition_flag(value, "FlagOverrideDefaultGeometryCheck")
        check = value.geometryCheck if override else None
        limit = value.featureLimit
        condition = bool(value.filterExpression)
        value = value.source
    value = static(value)
    if value is UNKNOWN or value is None or value == "":
        return
    name = definition.name()
    items = list(value) if isinstance(value, (list, tuple)) else [value]
    for item in items:
        layer = _layer(static(item), context, project)
        if layer is None:
            if isinstance(item, str):
                facts.inputs.append(LayerFact(name, path=item))
            continue
        fact = _layer_fact(facts, name, layer, context)
        fact.selected_only, fact.iterate = selected_only, iterate
        if limit is not None and limit >= 0:
            facts.extra["limit"][fact.lid] = limit
        if condition:
            facts.extra["condition"].add(fact.param)
        if override:
            facts.extra["check"][fact.lid] = check
        facts.inputs.append(fact)


def _main_param(alg):
    """The input the tool is about: INPUT, else the first input that must be given."""
    main = None
    for d in alg.parameterDefinitions():
        if d.isDestination() or d.type() not in NO_LAYER:
            continue
        if d.flags() & Qgis.ProcessingParameterFlag.Optional:
            continue
        if d.name() == "INPUT":
            return d.name()
        main = main or d.name()
    return main or ""


# ---- parameters ------------------------------------------------------------------------------------------------
def _distances(alg, parameters):
    """[{"param", "parent", "value", "default", "area"}] of the lengths given in the units of an input layer."""
    out = []
    plain = tables.PLAIN_DISTANCES.get(alg.id(), ())
    main = _main_param(alg)
    for d in alg.parameterDefinitions():
        name, kind = d.name(), d.type()
        parent = ""
        if kind == "distance":
            if d.defaultUnit() != Qgis.DistanceUnit.Unknown:
                continue        # the tool says which unit it takes
            parent = d.parentParameterName()
        elif name in plain:
            parent = main
        elif alg.id() == "gdal:rasterize" and name in ("WIDTH", "HEIGHT") and number(parameters.get("UNITS")) == 1:
            parent = "INPUT"
        else:
            continue
        other = alg.parameterDefinition(parent) if parent else None
        if other is None or other.type() not in NO_LAYER:
            continue
        value = number(parameters.get(name, d.defaultValue()))
        if value is None:
            continue
        out.append({"param": name, "parent": parent, "value": value, "default": number(d.defaultValue())})
    return out


def _field_choices(alg, parameters):
    """[(param, parent param, [names])] of the chosen fields."""
    out = []
    for d in alg.parameterDefinitions():
        if d.type() != "field" or d.isDestination():
            continue
        parent = d.parentLayerParameterName()
        value = static(parameters.get(d.name()))
        if not parent or value is UNKNOWN or value is None:
            continue
        names = [value] if isinstance(value, str) else [v for v in value if isinstance(v, str)] \
            if isinstance(value, (list, tuple)) else []
        names = [n for n in names if n]
        if names:
            out.append((d.name(), parent, names))
    return out


def _target_systems(alg, parameters, context):
    """[(param, crs)] of the systems the tool converts to."""
    out = []
    d = alg.parameterDefinition("TARGET_CRS")
    if d is None or d.type() != "crs" or alg.id() == "native:createpointslayerfromtable":
        return out
    value = static(parameters.get("TARGET_CRS", d.defaultValue()))
    if value is UNKNOWN or value in (None, ""):
        return out
    from qgis.core import QgsProcessingParameters

    crs = QgsProcessingParameters.parameterAsCrs(d, {"TARGET_CRS": value}, context)
    if crs.isValid():
        out.append(("TARGET_CRS", crs))
    return out


# ---- outputs ---------------------------------------------------------------------------------------------------
_OUTPUT_KINDS = {"sink": "layer", "vectorDestination": "layer", "rasterDestination": "raster",
                 "fileDestination": "file", "pointCloudDestination": "file", "vectorTileDestination": "file"}


def _beside(table, source, path):
    """A named table written into the GeoPackage of a layer whose address names no table: that layer's table has, as
    far as can be told without opening the file, the name of the file."""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return bool(table) and not safe_write._table(source) and path.lower().endswith(".gpkg") and table != stem


def _outputs(facts, alg, parameters, context, project):
    outputs = facts.extra["outputs"]
    for d in alg.parameterDefinitions():
        if not d.isDestination() or d.type() == "folderDestination":
            continue
        value = parameters.get(d.name())
        if isinstance(value, QgsProcessingOutputLayerDefinition) and static(value.sink) is UNKNOWN:
            continue
        if value is None or static(value) is UNKNOWN:
            continue            # not asked for, or not known
        address = base._output_address(value)
        fact = OutputFact(d.name(), _OUTPUT_KINDS.get(d.type(), "file"))
        fact.temporary = not address or address.upper().startswith(("TEMPORARY_OUTPUT", "MEMORY:"))
        info = outputs[d.name()] = {"address": address, "table": "", "label": d.description()}
        if not fact.temporary:
            fact.path = safe_write.data_path(address)
            if not fact.path and os.path.isabs(address):
                fact.path = address
        if fact.path:
            info["table"] = safe_write._table(address)
            fact.drive = drive_kind(fact.path)
            if near(fact.path):
                fact.exists = os.path.exists(fact.path)
            for layer in project.mapLayers().values():
                if same(address, layer.source()) and not _beside(info["table"], layer.source(), fact.path):
                    fact.loaded.append(layer.name())
        facts.outputs.append(fact)


def _outputs_that_are_inputs(facts, alg, parameters, context):
    """Parameter names of the outputs that would erase an input; the rule of ``base.same_file_message``."""
    destructive = base._outputs(alg, parameters, context)
    sources = [f.path for f in facts.inputs if not f.lid and f.path]
    for f in facts.inputs:
        if f.lid:
            layer = context.project().mapLayer(f.lid) if context.project() else None
            sources.append(layer.source() if layer is not None else f.path)
    for d in alg.parameterDefinitions():
        if d.type() == "file" and not d.isDestination():
            value = static(parameters.get(d.name()))
            if isinstance(value, str) and value:
                sources.append(value)
    found = []
    for name, info in facts.extra["outputs"].items():
        address = info["address"]
        mine = [a for a in destructive if address and (a == address or a.startswith(address + "|"))]
        if any(same(a, s) for a in mine for s in sources):
            found.append(name)
    return found


# ---- the rest --------------------------------------------------------------------------------------------------
def _cannot_run(alg):
    hit = _CAN.get(alg.id())
    if hit is not None and time.monotonic() - hit[0] < 60:
        return hit[1]
    reason = ""
    can, why = alg.canExecute()
    if not can:
        reason = why or "?"
    elif alg.provider() is not None and alg.provider().id() in ("sagang", "saga"):
        try:
            from processing_saga_nextgen.processing.utils import sagaPath

            if not sagaPath():
                reason = "SAGA"
        except ImportError:
            pass
    elif alg.id().startswith("biruni:wbt"):
        from .. import whitebox

        if not whitebox.available():
            reason = "WhiteboxTools"
    _CAN[alg.id()] = (time.monotonic(), reason)
    return reason


def _expected(facts, alg, parameters, context):
    """What the run will make: {"name", "kind", "one_to_one"}."""
    if not facts.outputs:
        return None
    first = facts.outputs[0]
    name = ""
    if not first.temporary and first.path:
        name = os.path.splitext(os.path.basename(first.path))[0]
        name = facts.extra["outputs"][first.param]["table"] or name
    else:
        from . import names

        try:
            name = names.result_name(alg, parameters, context)
        except Exception as e:  # noqa: BLE001 - the engine's name will do
            log("result name", e)
        name = name or facts.extra["outputs"][first.param]["label"]
    one = alg.id() in tables.ONE_TO_ONE and not truth(parameters.get(tables.ONE_TO_ONE_UNLESS.get(alg.id(), "")))
    return {"name": name, "kind": first.kind, "one_to_one": one and len(facts.outputs) == 1}


def project_outputs(project):
    """The "outputs" folder of a saved project, else the engine's output folder; "" when neither can be used."""
    filename = project.fileName()
    if filename and os.path.isabs(filename) and drive_kind(filename) == "fixed":
        return os.path.normpath(os.path.join(os.path.dirname(filename), "outputs"))
    try:
        from processing.core.ProcessingConfig import ProcessingConfig

        folder = ProcessingConfig.getSetting(ProcessingConfig.OUTPUT_FOLDER) or ""
    except ImportError:
        return ""
    return os.path.normpath(folder) if folder and drive_kind(folder) == "fixed" and os.path.isdir(folder) else ""


def _disk(facts, parameters):
    """(bytes the raster result may take, bytes free) when the first is larger."""
    out = next((o for o in facts.outputs if o.kind == "raster"), None)
    if out is None:
        return None
    rasters = [f for f in facts.inputs if f.kind == "raster" and f.size]
    cells = 0
    if facts.alg_id in tables.SAME_SIZE_RASTER and rasters:
        each = [f.size[0] * f.size[1] for f in rasters]
        cells = sum(each) if facts.alg_id == "gdal:merge" else each[0]
        width = tables.SAME_SIZE_RASTER[facts.alg_id]
    elif facts.alg_id == "gdal:rasterize" and number(parameters.get("UNITS")) == 1:
        w, h = number(parameters.get("WIDTH")), number(parameters.get("HEIGHT"))
        source = next((f for f in facts.inputs if f.param == "INPUT" and f.extent is not None), None)
        if not (w and h and source and w > 0 and h > 0):
            return None
        cells, width = source.extent.width() / w * source.extent.height() / h, 4
    else:
        return None
    if out.path and out.drive not in ("fixed", "synced"):
        return None
    folder = os.path.dirname(out.path) if out.path else tempfile.gettempdir()
    while folder and not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    need, free = cells * width, shutil.disk_usage(folder).free
    return (need, free) if need > free else None


def gather(alg, parameters, context, project):
    """-> Facts. Never raises: a part that fails is logged and left unknown."""
    parameters = dict(parameters or {})
    provider = alg.provider().id() if alg.provider() else ""
    facts = Facts(alg.id(), provider, parameters)
    facts.extra.update({"geometry": {}, "datums": {}, "scale": {}, "gen": {}, "limit": {}, "check": {},
                        "outputs": {}, "distances": [], "fields": [], "targets": [], "main": "", "same": [],
                        "cannot": "", "expected": None, "disk": None, "estimate": None, "match": False,
                        "invalid_check": None, "in_project": set(), "project_file": "", "outputs_folder": "",
                        "transform": None, "places": {}, "boxed": set(), "condition": set()})

    def attempt(where, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - a fact that cannot be had is unknown
            log(where, e)
            return None

    def inputs():
        facts.extra["main"] = _main_param(alg)
        # these have the "selected features only" box in the form
        facts.extra["boxed"] = {d.name() for d in alg.parameterDefinitions() if d.type() == "source"}
        for d in alg.parameterDefinitions():
            if not d.isDestination() and d.type() in NO_LAYER:
                attempt("input " + d.name(), lambda: _add_input(facts, d, parameters.get(d.name()), context, project))
        facts.extra["in_project"] = {f.lid for f in facts.inputs if f.lid and project.mapLayer(f.lid) is not None}
        facts.extra["match"] = bool(alg.flags() & Qgis.ProcessingAlgorithmFlag.RequiresMatchingCrs)
        facts.extra["invalid_check"] = context.invalidGeometryCheck()
        facts.extra["transform"] = QgsCoordinateTransformContext(project.transformContext())
        facts.extra["places"] = {f.lid: p for f in facts.inputs for p in [_place(f, context)] if p}

    attempt("inputs", inputs)
    facts.extra["distances"] = attempt("distances", lambda: _distances(alg, parameters)) or []
    facts.extra["fields"] = attempt("fields", lambda: _field_choices(alg, parameters)) or []
    facts.extra["targets"] = attempt("target system", lambda: _target_systems(alg, parameters, context)) or []
    attempt("outputs", lambda: _outputs(facts, alg, parameters, context, project))
    facts.extra["same"] = attempt("output is input",
                                  lambda: _outputs_that_are_inputs(facts, alg, parameters, context)) or []
    facts.extra["outputs_folder"] = attempt("outputs folder", lambda: project_outputs(project)) or ""
    facts.extra["cannot"] = attempt("can run", lambda: _cannot_run(alg)) or ""
    facts.extra["expected"] = attempt("result", lambda: _expected(facts, alg, parameters, context))
    facts.extra["disk"] = attempt("disk", lambda: _disk(facts, parameters))

    def estimate():
        from . import timing

        main = next((f for f in facts.inputs if f.param == facts.extra["main"]), None)
        n = -1 if main is None else main.selected if main.selected_only else main.count
        if main is not None and main.param in facts.extra["condition"]:
            n = -1
        return timing.estimate(alg.id(), n) if n > 0 else None

    facts.extra["estimate"] = attempt("time", estimate)
    facts.extra["cache"] = attempt("cache", lambda: _cached(facts)) or {}
    return facts


def ask_engine(facts, alg, context):
    """Rule 34, only after the first press of Run (it may open what the values name): the engine's own sentence."""
    try:
        ok, msg = alg.checkParameterValues(facts.values, context)
        facts.extra["engine"] = "" if ok else msg
    except Exception as e:  # noqa: BLE001
        log("engine check", e)


def _place(fact, context):
    """(lon, lat) of the middle of a layer, from its cached extent."""
    if fact.extent is None or fact.crs is None or not fact.crs.isValid():
        return None
    return metres.centre_lonlat(fact.crs, fact.extent, context)


# ---- what is already known from an earlier task -----------------------------------------------------------------
def pairs(facts):
    """[(key, a, b)] of the systems, of different datums, that this run converts between."""
    from ..crs import operations

    systems = [(f.crs, f.lid) for f in facts.inputs if f.crs is not None and f.crs.isValid()]
    systems += [(crs, "") for _p, crs in facts.extra.get("targets", [])]
    out, seen = [], set()
    transform = facts.extra.get("transform")
    for i, (a, lid) in enumerate(systems):
        for b, other in systems[i + 1:]:
            if operations.datum_id(a) == operations.datum_id(b):
                continue
            stored = transform.calculateCoordinateOperation(a, b) if transform is not None else ""
            key = (operations.crs_id(a), operations.crs_id(b), stored)
            if key not in seen:
                seen.add(key)
                out.append((key, a, b, lid or other))
    return out


def _probe(what, path, ttl):
    hit = _PROBES.get((what, path))
    return None if hit is None or time.monotonic() - hit[0] > ttl else hit[1]


def _cached(facts):
    out = {"counts": {}, "shapes": {}, "pairs": {}, "outputs": {}}
    for f in facts.inputs:
        key = (f.lid, facts.extra["gen"].get(f.lid))
        if key in _COUNTS:
            out["counts"][f.lid] = _COUNTS[key]
        if key in _SHAPES:
            out["shapes"][f.lid] = _SHAPES[key]
    for key, *_rest in pairs(facts):
        if key in _PAIRS:
            out["pairs"][key] = _PAIRS[key]
    for o in facts.outputs:
        known = {}
        for what, ttl in (("writable", 60), ("held", 5), ("tables", 5)):
            value = _probe(what, o.path, ttl) if o.path else None
            if value is not None:
                known[what] = value
        if known:
            out["outputs"][o.param] = known
    return out


# ---- the task --------------------------------------------------------------------------------------------------
def deep_job(facts):
    """The dearer checks as a task. -> (work, args, layer_ids) for ``ui_kit.jobs.JobRunner``, or None when none is needed.

    Limits: a count stops after 1 s (then it stays unknown); shapes are checked on the first 2,000 features or for 1 s;
    a probe of a folder or of a file in use is given 2 s. What is already known is not asked again."""
    from qgis.core import QgsProject

    project = QgsProject.instance()
    cache = facts.extra.get("cache", {})
    jobs = {"counts": [], "shapes": [], "pairs": [], "outputs": []}
    ids = []
    try:
        check_shapes = facts.provider in ("native", "qgis", "biruni") and facts.alg_id not in tables.VALIDITY_TOOLS
        for f in facts.inputs:
            if f.kind not in ("vector", "table") or not f.lid:
                continue
            need_count = f.count < 0 and f.lid not in cache.get("counts", {})
            need_shapes = (check_shapes and facts.extra["geometry"].get(f.lid) in ("line", "polygon")
                           and f.lid not in cache.get("shapes", {}))
            if not need_count and not need_shapes:
                continue
            layer = project.mapLayer(f.lid)
            if layer is None:
                continue
            source = QgsVectorLayerFeatureSource(layer)     # not sources.snapshot: it asks for the count
            key = (f.lid, facts.extra["gen"].get(f.lid))
            if need_count:
                jobs["counts"].append((key, source))
            if need_shapes:
                jobs["shapes"].append((key, source))
            ids.append(f.lid)
        for key, a, b, lid in pairs(facts):
            if key not in cache.get("pairs", {}):
                place = facts.extra["places"].get(lid)
                jobs["pairs"].append((key, QgsCoordinateReferenceSystem(a), QgsCoordinateReferenceSystem(b),
                                      QgsCoordinateTransformContext(facts.extra["transform"]), place))
        for o in facts.outputs:
            if o.path and o.param not in cache.get("outputs", {}):
                jobs["outputs"].append((o.param, o.path, o.drive))
    except Exception as e:  # noqa: BLE001 - without the task the check still works
        log("deep job", e)
    if not any(jobs.values()):
        return None
    return _work, (jobs,), tuple(dict.fromkeys(ids))


def _request(feedback):
    # one call a line: a chain on a new request returns a reference to an object Python then drops
    request = QgsFeatureRequest()
    request.setNoAttributes()
    if feedback is not None:
        request.setFeedback(feedback)
    return request


def _count(source, feedback):
    request = _request(feedback)
    request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    start, n = time.monotonic(), 0
    for _f in source.getFeatures(request):
        n += 1
        if not n & 511 and (time.monotonic() - start > SECONDS or (feedback and feedback.isCanceled())):
            return -1
    return n


def _shapes(source, feedback):
    """(invalid, checked, whole layer read)"""
    request = _request(feedback)
    request.setLimit(SAMPLE + 1)
    start, bad, n = time.monotonic(), 0, 0
    for f in source.getFeatures(request):
        if n >= SAMPLE or time.monotonic() - start > SECONDS or (feedback and feedback.isCanceled()):
            return bad, n, False
        n += 1
        g = f.geometry()
        if not g.isNull() and not g.isGeosValid():
            bad += 1
    return bad, n, True


class _Stored:
    """What ``operations.in_use`` asks of a project, from a copy made on the window thread."""

    def __init__(self, context):
        self._context = context

    def transformContext(self):  # noqa: N802
        return self._context

    def readEntry(self, _scope, _key, default=""):  # noqa: N802
        return default, False


def _pair(a, b, context, place):
    from .. import proj_grids
    from ..crs import operations

    use = operations.in_use(a, b, _Stored(context), [place] if place else ())
    accuracy = use.operation.accuracy if use.operation is not None else None
    known = {"accuracy": accuracy, "grid": "", "fallback": use.fallback}
    for g in proj_grids.missing_grids(a, b, place):
        better = g["accuracy"] is not None and g["accuracy"] >= 0
        if better and (use.fallback or accuracy is None or g["accuracy"] < accuracy):
            known["grid"] = g["name"]
            break
    return known


def _capped(fn, seconds):
    """The answer of ``fn``, or None when it takes longer (a share that does not answer)."""
    box = []

    def run():
        try:
            box.append(fn())
        except Exception as e:  # noqa: BLE001
            log("probe", e)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    return box[0] if box else None


def _writable(path, drive):
    """Whether a file can be made where ``path`` goes. None: cannot be told."""
    folder = os.path.dirname(path)
    while folder and not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    if not os.path.isdir(folder):
        return None
    probe = os.path.join(folder, f".biruni-probe-{uuid.uuid4().hex}")
    try:
        # not tempfile.mkstemp: on Windows it retries a refused folder without end
        handle = os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except PermissionError:
        return False
    except OSError as e:
        return False if drive == "cd" or e.errno == 30 else None     # 30: a read-only medium
    os.close(handle)
    os.remove(probe)
    return True


def _held(path):
    """The program that holds the file or a part of it, "" for none."""
    from .. import file_locks

    files = safe_write.companions(path)
    if not files:
        return ""
    others = [p for p in file_locks.processes_using(files) or () if not p["is_self"]]
    return (others[0]["app"] or others[0]["name"]) if others else ""


def _tables(path):
    """How many tables a GeoPackage has, 0 when it is none or cannot be read."""
    if os.path.splitext(path)[1].lower() != ".gpkg" or not os.path.isfile(path):
        return 0
    from ..safe_files import sqlite_uri

    try:
        con = sqlite3.connect(sqlite_uri(path), uri=True, timeout=0.5)
        try:
            return con.execute("select count(*) from gpkg_contents").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return 0


def _work(args, feedback):
    jobs = args[0]
    out = {"counts": {}, "shapes": {}, "pairs": {}, "outputs": {}}

    def step(where, fn):
        if feedback is not None and feedback.isCanceled():
            return None
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - one failed step keeps the others
            log(where, e)
            return None

    for key, source in jobs["counts"]:
        n = step("count", lambda s=source: _count(s, feedback))
        if n is not None:
            out["counts"][key[0]] = _COUNTS[key] = n
    for key, source in jobs["shapes"]:
        found = step("shapes", lambda s=source: _shapes(s, feedback))
        if found is not None:
            out["shapes"][key[0]] = _SHAPES[key] = found
    for key, a, b, context, place in jobs["pairs"]:
        known = step("systems", lambda a=a, b=b, c=context, p=place: _pair(a, b, c, p))
        if known is not None:
            out["pairs"][key] = _PAIRS[key] = known
    for param, path, drive in jobs["outputs"]:
        known = {}
        for what, fn in (("writable", lambda p=path, d=drive: _writable(p, d)), ("held", lambda p=path: _held(p)),
                         ("tables", lambda p=path: _tables(p))):
            value = step(what, lambda fn=fn: _capped(fn, PROBE_SECONDS))
            if value is not None:
                known[what] = value
                _PROBES[(what, path)] = (time.monotonic(), value)
        out["outputs"][param] = known
    return out


def too_long(path):
    return len(os.path.abspath(path)) > tool_paths.LONG
