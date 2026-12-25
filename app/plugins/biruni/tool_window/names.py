"""Names of temporary results: the tool and the layer, not "Buffered". Also the small questions about a run's
parameters that the result page and the recent runs ask: what was the main input, what is it called."""
import html
import os

from qgis.core import (Qgis, QgsMapLayer, QgsProcessingContext, QgsProcessingFeatureSourceDefinition,
                       QgsProcessingParameterDefinition, QgsProcessingUtils, QgsProject, QgsProperty)
from qgis.PyQt.QtWidgets import QApplication

from ..i18n import tr
from ..toolbox_catalog import LABELS

# parameter types whose value is a layer the tool reads
LAYER_TYPES = ("source", "vector", "layer", "raster", "multilayer", "pointcloud", "mesh", "maplayer")


def bar_text(text):
    """Text for the engine's message bar, which reads its text as HTML: a layer called "a < b" would be cut there and
    a name holding markup would be drawn as markup."""
    mark = "\u200f" if QApplication.isRightToLeft() else ""      # a line that begins with a Latin name reads from the right
    return f"<span>{mark}{html.escape(str(text))}</span>"


def tool_name(alg):
    """The name Biruni's menus give the tool; the engine's own name otherwise."""
    label = LABELS.get(alg.id())
    return tr(label) if label else alg.displayName()


def plain(value):
    """The value behind a parameter value: a "selected only" definition and a static property give their source."""
    if isinstance(value, QgsProcessingFeatureSourceDefinition):
        value = value.source
    if isinstance(value, QgsProperty):
        value = value.staticValue() if value.propertyType() == Qgis.PropertyType.Static else None
    return value


def input_definitions(alg):
    """The parameters that take layers, in the tool's order, outputs left out."""
    return [d for d in alg.parameterDefinitions()
            if d.type() in LAYER_TYPES and not (d.flags() & QgsProcessingParameterDefinition.Flag.FlagHidden)]


def resolve(value, context=None):
    """The layer of the project behind a parameter value, or None. Never loads a file."""
    value = plain(value)
    if isinstance(value, QgsMapLayer):
        return value
    if not isinstance(value, str) or not value:
        return None
    project = QgsProject.instance()
    layer = project.mapLayer(value)
    if layer is not None:
        return layer
    if context is None:
        context = QgsProcessingContext()
        context.setProject(project)
    source = value[9:] if value.startswith("memory://") else value
    for candidate in (value, source):
        try:
            layer = QgsProcessingUtils.mapLayerFromString(candidate, context, False)
        except Exception:  # noqa: BLE001 - a value the engine cannot read is no layer
            layer = None
        if layer is not None:
            return layer
    return None


def value_name(value, context=None):
    """What a layer value is called: the layer's name, or the file's."""
    layer = resolve(value, context)
    if layer is not None:
        return layer.name()
    value = plain(value)
    if not isinstance(value, str) or not value or value.startswith("memory:"):
        return ""
    path, _sep, rest = value.partition("|")
    if "layername=" in rest:
        return rest.split("layername=", 1)[1].split("|")[0]
    if "://" in path or "=" in path:            # a service or database address: no name to take from it
        return ""
    return os.path.splitext(os.path.basename(path))[0]


def main_input(alg, parameters):
    """-> (definition, value) of the first layer input that has a value, or (None, None)."""
    for definition in input_definitions(alg):
        value = (parameters or {}).get(definition.name())
        if value not in (None, "", []):
            return definition, value
    return None, None


def result_name(alg, parameters, context):
    """-> str, "" to keep the engine's name"""
    try:
        _definition, value = main_input(alg, parameters)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        layer = value_name(value, context) if value is not None else ""
        return "{tool} - {input}".format(tool=tool_name(alg), input=layer) if layer else ""
    except Exception:  # noqa: BLE001 - a name is never worth a broken run
        return ""


def free_layer_name(name, own=None):
    """``name``, or ``name 2``... when another layer of the map has it."""
    used = {layer.name() for layer in QgsProject.instance().mapLayers().values() if layer is not own}
    out, k = name, 2
    while out in used:
        out, k = f"{name} {k}", k + 1
    return out
