"""The last runs, read from the engine's own history. Nothing is written to it.

The history's plain map loses what made a run what it was ("selected features only", a feature limit, a filter,
data-defined values), so these are read from the run's Python command - parsed, never executed. A run of a tool this
program no longer has is left out; a layer or file that is gone is left empty and named."""
import ast
import os

from qgis.core import (Qgis, QgsApplication, QgsProcessingFeatureSourceDefinition, QgsProject, QgsProperty)
from qgis.PyQt.QtCore import QDateTime

from ..i18n import tr
from . import names

DAYS = 90             # looked at first; older runs are read only when these are too few


def _algorithm(alg_id):
    return QgsApplication.processingRegistry().algorithmById(alg_id)


def _entries(since):
    from qgis.gui import QgsGui

    start = QDateTime.currentDateTime().addDays(-since) if since else QDateTime()
    found = QgsGui.historyProviderRegistry().queryEntries(start, QDateTime(), "processing")
    return sorted(found, key=lambda e: (e.timestamp.toMSecsSinceEpoch(), e.id), reverse=True)


def recent(n=10):
    """-> [{"alg_id", "name", "when", "parameters", "entry"}], newest first. "input" is the name of the main input
    ("" when unknown)."""
    out = []
    try:
        for since in (DAYS, 0):
            out = _read(_entries(since), n)
            if len(out) >= n:
                break
    except Exception as e:  # noqa: BLE001 - a history that cannot be read gives an empty list
        _log(f"history: {e!r}")
    return out


def _read(entries, n):
    out = []
    for item in entries:
        if len(out) >= n:
            break
        try:
            data = dict(item.entry)
            alg = _algorithm(data.get("algorithm_id") or "")
            if alg is None:
                continue
            stored = data.get("parameters")
            stored = stored.get("inputs", stored) if isinstance(stored, dict) else {}
            params = dict(stored) if isinstance(stored, dict) else {}
            _definition, value = names.main_input(alg, params)
            if isinstance(value, (list, tuple)):
                value = value[0] if value else None
            out.append({"alg_id": alg.id(), "name": names.tool_name(alg), "when": item.timestamp.toPyDateTime(),
                        "parameters": params, "input": names.value_name(value) if value is not None else "",
                        "entry": data})
        except Exception as e:  # noqa: BLE001 - one bad entry does not hide the rest
            _log(f"history entry: {e!r}")
    return out


# ---- reading the command ---------------------------------------------------------------------------------------
def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _flags(node):
    """``A.FlagX | A.FlagY`` -> the flags, only by the names the class itself has."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _flags(node.left) | _flags(node.right)
    return getattr(QgsProcessingFeatureSourceDefinition.Flag, _dotted(node).rsplit(".", 1)[-1])


def _value(node):
    """One argument of the command; raises for anything this does not know how to rebuild."""
    if isinstance(node, ast.Call):
        name = _dotted(node.func)
        args = [_value(a) for a in node.args]
        if name == "QgsProperty.fromExpression":
            return QgsProperty.fromExpression(*args)
        if name == "QgsProperty.fromField":
            return QgsProperty.fromField(*args)
        if name == "QgsProcessingFeatureSourceDefinition":
            options = {}
            for k in node.keywords:
                if k.arg == "selectedFeaturesOnly":
                    options[k.arg] = bool(_value(k.value))
                elif k.arg in ("featureLimit", "filterExpression"):
                    options[k.arg] = _value(k.value)
                elif k.arg == "flags":
                    options[k.arg] = _flags(k.value)
                elif k.arg == "geometryCheck":
                    check = _dotted(k.value).rsplit(".", 1)[-1].replace("Geometry", "", 1)
                    options[k.arg] = getattr(Qgis.InvalidGeometryCheck, check)
                else:
                    raise ValueError(k.arg)
            return QgsProcessingFeatureSourceDefinition(args[0], **options)
        raise ValueError(name)
    return ast.literal_eval(node)


def _from_command(command):
    """Parameter values rebuilt from ``processing.run("id", {...})``; only those that could be rebuilt."""
    out = {}
    try:
        call = ast.parse(command.strip(), mode="eval").body
        table = call.args[1]
        for key, node in zip(table.keys, table.values):
            if isinstance(node, ast.Call):
                try:
                    out[ast.literal_eval(key)] = _value(node)
                except Exception:  # noqa: BLE001 - the plain value of the map is used
                    pass
    except Exception:  # noqa: BLE001 - an old or unusual command
        pass
    return out


def _find(value):
    """-> the value to give the window for a layer parameter, or None when what it named is gone."""
    if not isinstance(value, str) or not value:
        return value
    layer = names.resolve(value)
    if layer is not None:
        return layer.id()
    if value.startswith("memory:") or "uid={" in value:       # a temporary layer: its address would make an empty one
        return None
    path = value.partition("|")[0]
    if os.path.isabs(path):
        if path.startswith(("\\\\", "//")):
            return value                 # a share is not asked here: an unreachable one would freeze the window
        return value if os.path.exists(path) else None
    if "://" in value or "=" in value:
        return value                     # a service or a database: the run itself will say
    return None


def values(entry):
    """-> (parameters to open the tool with, names of the parameters whose layer or file is gone)"""
    data = entry["entry"]
    alg = _algorithm(data.get("algorithm_id") or "")
    if alg is None:
        return {}, []
    params = dict(entry.get("parameters") or {})
    params.update(_from_command(data.get("python_command") or ""))
    out, gone = {}, []
    for name, value in params.items():
        definition = alg.parameterDefinition(name)
        if definition is None or value is None:
            continue
        if isinstance(value, dict) and value.get("type") == "data_defined":
            value = QgsProperty.fromExpression(value["expression"]) if "expression" in value \
                else QgsProperty.fromField(value.get("field", ""))
        if definition.type() in names.LAYER_TYPES:
            if isinstance(value, QgsProcessingFeatureSourceDefinition):
                source = _find(value.source.staticValue())
                if source is None:
                    value = None
                else:
                    value = QgsProcessingFeatureSourceDefinition(
                        source, selectedFeaturesOnly=value.selectedFeaturesOnly, featureLimit=value.featureLimit,
                        flags=value.flags, geometryCheck=value.geometryCheck,
                        filterExpression=value.filterExpression)
            elif isinstance(value, (list, tuple)):
                found = [_find(v) for v in value]
                if None in found:
                    gone.append(definition.description())
                value = [v for v in found if v is not None] or None
                if value is None:
                    continue
            elif not isinstance(value, QgsProperty):
                value = _find(value)
            if value is None:
                gone.append(definition.description())
                continue
        out[name] = value
    return out, gone


def open_filled(alg_id, parameters, gone=()):
    """Opens the tool with these values and does not start it. -> the widget, or None."""
    from . import open as open_window

    alg = _algorithm(alg_id)
    if alg is None:
        _say(None, tr("This tool is no longer available."))
        return None
    params, gone = dict(parameters), list(gone)
    for name, value in list(params.items()):          # a layer removed since: leave the field to be chosen
        definition = alg.parameterDefinition(name)
        if definition is None or definition.type() not in names.LAYER_TYPES:
            continue
        one = names.plain(value)
        if isinstance(one, str) and _find(one) is None:
            del params[name]
            gone.append(definition.description())
    try:
        widget = open_window(alg_id, params)
    except Exception as e:  # noqa: BLE001 - a value of an older version the form cannot take
        _log(f"open {alg_id}: {e!r}")
        widget = open_window(alg_id, {})
        _say(widget, tr("The earlier settings could not be filled in."))
        return widget
    if gone:
        _say(widget, tr("No longer there, choose again: {list}").format(list=tr(", ").join(gone)))
    return widget


def rerun(entry):
    """Opens the tool filled in as it was run; does not start it."""
    params, gone = values(entry)
    return open_filled(entry["alg_id"], params, gone)


def _say(widget, text):
    bar = widget.messageBar() if widget is not None and hasattr(widget, "messageBar") else None
    if bar is None:
        from qgis import utils

        iface = getattr(utils, "iface", None)
        bar = iface.messageBar() if iface is not None else None
    if bar is not None:
        bar.pushMessage("", names.bar_text(text), Qgis.MessageLevel.Warning, 12)


def _log(text):
    from qgis.core import QgsMessageLog

    QgsMessageLog.logMessage(f"recent runs: {text}", "Biruni GIS", Qgis.MessageLevel.Info)
