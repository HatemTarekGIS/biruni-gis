"""What happened: the page shown after a run.

``before_run`` notes, before the engine starts, what can only be known then (counts in, the layers of the map, the
undo stacks). ``after_run`` reads what the run really did. ``card`` and ``announce`` only show that record: a number
that is not known is left out, never guessed."""
import html
import os
import re
import time
from dataclasses import dataclass, field

from qgis.core import (Qgis, QgsMapLayer, QgsProcessingAlgorithm, QgsProcessingContext,
                       QgsProcessingFeatureSourceDefinition, QgsProcessingOutputMapLayer,
                       QgsProcessingOutputMultipleLayers, QgsProcessingOutputPointCloudLayer,
                       QgsProcessingOutputRasterLayer, QgsProcessingOutputVectorLayer,
                       QgsProcessingOutputVectorTileLayer, QgsProcessingParameterDefinition, QgsProcessingUtils,
                       QgsProject, QgsProperty, QgsVectorLayer)

from ..i18n import tr
from . import names, timing
from . import undo as undo_mod

LAYER_OUTPUTS = (QgsProcessingOutputVectorLayer, QgsProcessingOutputRasterLayer, QgsProcessingOutputMapLayer,
                 QgsProcessingOutputPointCloudLayer, QgsProcessingOutputVectorTileLayer,
                 QgsProcessingOutputMultipleLayers)
# tools that do their geometry in the plane of the main input's own system, so "computed in X" is true of them
PLANAR = frozenset("native:" + n for n in (
    "buffer", "multiringconstantbuffer", "singlesidedbuffer", "bufferbym", "wedgebuffers", "offsetline", "dissolve",
    "simplifygeometries", "smoothgeometry", "densifygeometries", "centroids", "convexhull", "clip", "intersection",
    "difference", "union", "symmetricaldifference", "voronoipolygons", "delaunaytriangulation", "pointsalonglines",
    "splitlinesbylength", "translategeometry", "rotatefeatures"))
_RED = re.compile(r'<span style="color:red[^"]*">(.*?)</span>', re.S)
_TAGS = re.compile(r"<[^>]+>")


@dataclass
class Ticket:
    alg_id: str = ""
    name: str = ""
    parameters: dict = field(default_factory=dict)
    started: float = 0.0
    undo: object = None
    before: set = field(default_factory=set)         # ids of the map's layers before the run
    main_param: str = ""
    main_name: str = ""
    count_in: object = None                          # features of the main input, None when not known
    selected_only: bool = False
    crs_in: object = None                            # QgsCoordinateReferenceSystem of the main input
    iterate: bool = False
    in_place: bool = False
    requested: dict = field(default_factory=dict)    # destination name -> the value asked for
    settings: list = field(default_factory=list)     # [(label, text)], "how it was made"


@dataclass
class RunRecord:
    ticket: Ticket = None
    ok: bool = False
    cancelled: bool = False
    seconds: float = 0.0
    results: dict = field(default_factory=dict)
    layers: list = field(default_factory=list)      # ids of the layers the run added to the map
    log: str = ""
    outputs: list = field(default_factory=list)     # dicts: label, name, lid, path, temporary, count, crs, is_new
    values: list = field(default_factory=list)      # [(label, text)], results that are not layers
    missing: list = field(default_factory=list)     # labels of outputs asked for and not made
    errors: list = field(default_factory=list)      # the run's own error lines
    changes: list = field(default_factory=list)     # undo.report at the end of the run


# ---- words ---------------------------------------------------------------------------------------------------------
def isolate(text):
    """A name or a number of the user inside a sentence: it keeps its own direction."""
    return f"\u2068{text}\u2069"


def latin(text):
    return f"\u2066{text}\u2069"


def number(value):
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.10g}"
    return str(value)


def crs_name(crs):
    """"UTM zone 36 north", or the system's own name with its code."""
    if crs is None or not crs.isValid():
        return ""
    found = re.fullmatch(r"EPSG:32([67])(\d\d)", crs.authid())
    if found and 1 <= int(found.group(2)) <= 60:
        text = tr("UTM zone {n} north") if found.group(1) == "6" else tr("UTM zone {n} south")
        return text.format(n=int(found.group(2)))
    name = crs.description() or ""
    code = crs.authid()
    if name and code:
        return latin(f"{name} ({code})")
    return latin(name or code or tr("custom system"))


def _cut(text, n=140):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


def _describe(definition, value, context):
    """A parameter's value in words; "" when there is nothing worth a line."""
    if isinstance(value, QgsProperty) and value.propertyType() != Qgis.PropertyType.Static:
        return tr("an expression: {e}").format(e=latin(_cut(value.asExpression())))
    kind = definition.type()
    if kind in names.LAYER_TYPES:
        if isinstance(value, (list, tuple)):
            return ", ".join(isolate(names.value_name(v, context) or str(v)) for v in value)
        text = names.value_name(value, context)
        if not text:
            return ""
        text = isolate(text)
        if isinstance(value, QgsProcessingFeatureSourceDefinition) and value.selectedFeaturesOnly:
            text = tr("{layer} (selected features only)").format(layer=text)
        return text
    value = names.plain(value)
    if value is None or value == "" or value == []:
        return ""
    if kind == "boolean":
        return tr("Yes") if value in (True, 1, "1", "true", "True") else tr("No")
    if kind == "enum":
        options = definition.options()
        chosen = value if isinstance(value, (list, tuple)) else [value]
        out = [options[v] if isinstance(v, int) and 0 <= v < len(options) else str(v) for v in chosen]
        return ", ".join(out)
    if kind == "crs":
        crs = value if hasattr(value, "authid") else None
        return crs_name(crs) if crs is not None else latin(_cut(value))
    if isinstance(value, (int, float)):
        return latin(number(value))
    if isinstance(value, (list, tuple)):
        return ", ".join(isolate(_cut(v, 40)) for v in value)
    return isolate(_cut(value))


def _settings(alg, parameters, context):
    out = []
    hidden = QgsProcessingParameterDefinition.Flag.FlagHidden
    for definition in alg.parameterDefinitions():
        if definition.isDestination() or definition.flags() & hidden:
            continue
        value = parameters.get(definition.name())
        if value is None:
            continue
        optional = definition.flags() & QgsProcessingParameterDefinition.Flag.FlagOptional
        always = definition.type() in names.LAYER_TYPES or (definition.type() in ("distance", "number")
                                                            and not optional)
        try:
            if not always and names.plain(value) == definition.defaultValue():
                continue
            text = _describe(definition, value, context)
        except Exception:  # noqa: BLE001 - one value that cannot be worded is left out
            continue
        if text:
            out.append((definition.description(), text))
    return out


# ---- before --------------------------------------------------------------------------------------------------------
def _own_context():
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    return context


def _rows(layer, selected=False):
    """Rows of the layer, or None. On a database file the engine only estimates a layer of 100,000 rows or more, and
    its estimate does not know the layer's filter: such a number is not shown."""
    if selected:
        return layer.selectedFeatureCount()
    n = layer.featureCount()
    if n < 0 or (n >= 100000 and layer.subsetString() and layer.providerType() in ("ogr", "spatialite")):
        return None
    return n


def _count(value, context):
    """Features the tool will be given from this value; None when that is not known without reading."""
    if isinstance(value, (list, tuple)):
        counts = [_count(v, context) for v in value]
        return None if not counts or None in counts else sum(counts)
    layer = names.resolve(value, context)
    if not isinstance(layer, QgsVectorLayer):
        return None
    limit = 0
    if isinstance(value, QgsProcessingFeatureSourceDefinition):
        if value.filterExpression:
            return None
        limit = value.featureLimit
        n = _rows(layer, value.selectedFeaturesOnly)
    else:
        n = _rows(layer)
    if n is None:
        return None
    return min(n, limit) if limit and limit > 0 else n


def _iterates(parameters):
    flag = QgsProcessingFeatureSourceDefinition.Flag.FlagCreateIndividualOutputPerInputFeature
    return any(isinstance(v, QgsProcessingFeatureSourceDefinition) and v.flags & flag for v in parameters.values())


def _active_layer():
    from qgis import utils

    return utils.iface.activeLayer() if getattr(utils, "iface", None) is not None else None


def before_run(host, parameters, facts):
    """-> Ticket. Reads metadata only; never raises (what fails is simply not known later)."""
    alg = host.alg
    parameters = dict(parameters or {})
    ticket = Ticket(alg_id=alg.id(), name=names.tool_name(alg), parameters=parameters, started=time.time(),
                    in_place=bool(getattr(host, "in_place", False)))
    ticket.before = set(QgsProject.instance().mapLayers())
    context = _own_context()
    watched = []
    try:
        definition, value = names.main_input(alg, parameters)
        layer = None
        if ticket.in_place:
            name = alg.inputParameterName() if hasattr(alg, "inputParameterName") else "INPUT"
            layer = names.resolve(parameters.get(name), context) or _active_layer()
            definition, value = alg.parameterDefinition(name), layer
            if isinstance(layer, QgsVectorLayer):
                ticket.count_in = layer.selectedFeatureCount() or _rows(layer) or None
                ticket.selected_only = layer.selectedFeatureCount() > 0
        elif definition is not None:
            layer = names.resolve(value, context)
            ticket.count_in = _count(value, context)
            ticket.selected_only = isinstance(value, QgsProcessingFeatureSourceDefinition) \
                and value.selectedFeaturesOnly
        if definition is not None:
            ticket.main_param = definition.name()
            ticket.main_name = layer.name() if layer is not None else names.value_name(value, context)
        if layer is not None:
            ticket.crs_in = layer.crs()
            watched.append(layer)
        ticket.iterate = _iterates(parameters)
        ticket.requested = {d.name(): parameters[d.name()] for d in alg.destinationParameterDefinitions()
                            if parameters.get(d.name()) is not None}
        ticket.settings = _settings(alg, parameters, context)
        # only a tool that runs on the window's own thread can change a layer of the map: while one runs in the
        # background the user may edit, and that edit must never be offered for taking back
        on_this_thread = bool(alg.flags() & QgsProcessingAlgorithm.Flag.FlagNoThreading)
        if ticket.in_place or (on_this_thread and not ticket.iterate):
            for d in names.input_definitions(alg):
                value = parameters.get(d.name())
                for one in value if isinstance(value, (list, tuple)) else [value]:
                    other = names.resolve(one, context)
                    if other is not None:
                        watched.append(other)
            ticket.undo = undo_mod.mark([w.id() for w in watched if isinstance(w, QgsVectorLayer)])
    except Exception as e:  # noqa: BLE001 - the run goes on whatever this page cannot find out
        _log(f"before the run: {e!r}")
    return ticket


def _log(text):
    from qgis.core import QgsMessageLog

    QgsMessageLog.logMessage(f"tool result: {text}", "Biruni GIS", Qgis.MessageLevel.Info)


# ---- after ---------------------------------------------------------------------------------------------------------
def _path_key(source):
    path, _sep, rest = str(source).partition("|")
    table = rest.split("layername=", 1)[1].split("|")[0] if "layername=" in rest else ""
    return os.path.normcase(os.path.normpath(path)), table.lower()


def _same_data(a, b):
    (pa, ta), (pb, tb) = _path_key(a), _path_key(b)
    return pa == pb and (ta == tb or not ta or not tb)


def _is_temporary(value):
    sink = getattr(value, "sink", None)
    if sink is not None:
        value = names.plain(sink)
    return isinstance(value, str) and (value == "TEMPORARY_OUTPUT" or value.startswith("memory:"))


def _find_layer(value, ticket, context):
    """The layer behind a result value: of the map, or still waiting in the run's context."""
    if isinstance(value, QgsMapLayer):
        return value
    if not isinstance(value, str) or not value:
        return None
    project = QgsProject.instance()
    layer = project.mapLayer(value)
    if layer is not None:
        return layer
    if os.path.isabs(value.partition("|")[0]):
        matches = [m for m in project.mapLayers().values() if _same_data(m.source(), value)]
        new = [m for m in matches if m.id() not in ticket.before]
        if new:
            return new[0]
        if len(matches) == 1:       # several old tables of one file and no table named: which one is not known
            return matches[0]
    return context.temporaryLayerStore().mapLayer(value) if context is not None else None


def _output(label, value, ticket, context, temporary):
    """One layer result as a dict, or None when there is no such layer and no such file."""
    layer = _find_layer(value, ticket, context)
    path = value.partition("|")[0] if isinstance(value, str) and os.path.isabs(value.partition("|")[0]) else ""
    if layer is None and not (path and os.path.exists(path)):
        return None
    out = {"label": label, "name": "", "lid": "", "path": path, "temporary": temporary, "count": None, "crs": None,
           "is_new": True, "in_map": False}
    if layer is not None:
        out["name"] = layer.name()
        out["lid"] = layer.id()
        out["crs"] = layer.crs()
        out["is_new"] = layer.id() not in ticket.before
        out["in_map"] = QgsProject.instance().mapLayer(layer.id()) is not None
        if layer.providerType() == "memory":
            out["path"], out["temporary"] = "", True
        elif not path:
            candidate = layer.source().partition("|")[0]
            out["path"] = candidate if os.path.isabs(candidate) else ""
        if isinstance(layer, QgsVectorLayer):
            counted = layer
            if not out["is_new"] and path:          # an old layer over a file written again: ask the file
                counted = QgsVectorLayer(value, "count", "ogr")
            out["count"] = _rows(counted) if counted.isValid() else None
    else:
        out["name"] = os.path.basename(path)
    if out["path"]:
        folder = os.path.normcase(os.path.abspath(QgsProcessingUtils.tempFolder()))
        if os.path.normcase(os.path.abspath(out["path"])).startswith(folder + os.sep):
            out["temporary"] = True
    return out


def _collect(record, alg, context):
    ticket, results = record.ticket, record.results
    for definition in alg.outputDefinitions():
        name = definition.name()
        label = definition.description()
        if name not in results or results[name] is None or results[name] == "":
            if name in ticket.requested:
                record.missing.append(label)
            continue
        value = results[name]
        temporary = _is_temporary(ticket.requested.get(name))
        if isinstance(definition, LAYER_OUTPUTS):
            values = value if isinstance(value, (list, tuple)) else [value]
            for one in values:
                out = _output(label, one, ticket, context, temporary)
                if out is None:
                    record.missing.append(label)
                else:
                    out["param"] = name
                    record.outputs.append(out)
        elif definition.type() in ("outputFile", "outputFolder", "outputHtml"):
            if isinstance(value, str) and os.path.exists(value):
                record.values.append((label, latin(value)))
            elif name in ticket.requested:
                record.missing.append(label)
        elif isinstance(value, (int, float, str)) and not name.startswith("CHILD_"):
            record.values.append((label, latin(number(value)) if not isinstance(value, str)
                                  else isolate(_cut(value, 300))))


def _new_layers(ticket, context):
    """Layers of the map that this run asked the engine to add."""
    if context is None:
        return []
    keys = list(context.layersToLoadOnCompletion())
    out = []
    for lid, layer in QgsProject.instance().mapLayers().items():
        if lid not in ticket.before and any(k == lid or (os.path.isabs(k.partition("|")[0])
                                                         and _same_data(layer.source(), k)) for k in keys):
            out.append(lid)
    return out


def _rename(record, alg, context):
    """Temporary results get "{tool} - {layer}", unless the tool gave them a name of its own."""
    ticket = record.ticket
    base = names.result_name(alg, ticket.parameters, context)
    if not base:
        return
    todo = [o for o in record.outputs if o["is_new"] and o["temporary"] and o["lid"]]
    for out in todo:
        layer = QgsProject.instance().mapLayer(out["lid"]) or context.temporaryLayerStore().mapLayer(out["lid"])
        if layer is None:
            continue
        definition = alg.parameterDefinition(out.get("param", ""))
        asked = ticket.requested.get(out.get("param", ""))
        defaults = {definition.description() if definition is not None else "", out["label"],
                    str(getattr(asked, "destinationName", "") or ""), "OUTPUT"}
        if layer.name() not in defaults:
            continue
        name = f"{base} ({out['label']})" if len(todo) > 1 else base
        layer.setName(names.free_layer_name(name, layer))
        out["name"] = layer.name()


def after_run(ticket, ok, results, context, feedback):
    """-> RunRecord. Call it after the engine's ``finish`` (the result layers are in the map then). Never raises."""
    record = RunRecord(ticket=ticket, ok=bool(ok), seconds=max(0.0, time.time() - ticket.started),
                       results=dict(results or {}))
    try:
        record.cancelled = bool(feedback is not None and feedback.isCanceled())
        if ticket.undo is not None:
            undo_mod.seal(ticket.undo)
            record.changes = undo_mod.report(ticket.undo)
        if feedback is not None:
            record.log = feedback.textLog()
            if not record.ok and not record.cancelled:
                lines = [html.unescape(_TAGS.sub(" ", s)).strip() for s in _RED.findall(feedback.htmlLog())]
                record.errors = [s for s in lines[:-1] if s]      # the last one only says "failed after ..."
        alg = _algorithm(ticket.alg_id)
        if alg is None:
            return record
        if ticket.iterate:
            record.results = {}                  # the engine hands back the parameters, not results
            record.layers = _new_layers(ticket, context)
            for lid in record.layers:
                out = _output("", lid, ticket, context, True)
                if out is not None:
                    record.outputs.append(out)
        elif not ticket.in_place:
            if record.ok and not record.cancelled:
                _collect(record, alg, context)
                _rename(record, alg, context)
                record.layers = [o["lid"] for o in record.outputs if o["in_map"] and o["is_new"]]
            else:
                record.layers = _new_layers(ticket, context)    # what a stopped run left in the map
                for lid in record.layers:
                    out = _output("", lid, ticket, context, False)
                    if out is not None:
                        record.outputs.append(out)
        if record.ok and not record.cancelled and not ticket.iterate and ticket.count_in:
            timing.note(ticket.alg_id, ticket.count_in, record.seconds)
    except Exception as e:  # noqa: BLE001 - the run is done; the page shows what it has
        _log(f"after the run: {e!r}")
    return record


def _algorithm(alg_id):
    from qgis.core import QgsApplication

    return QgsApplication.processingRegistry().algorithmById(alg_id)


# ---- showing -------------------------------------------------------------------------------------------------------
def card(record, host):
    """-> QWidget, the page of the result"""
    from .result_view import ResultCard

    return ResultCard(record, host)


def announce(record, plugin):
    """The same in the message bar, when the window is gone."""
    from .result_view import announce as show

    return show(record, plugin)
