"""Labels and legend texts are values too: do they show a column that is not to be shown? Used by everything that
publishes a layer with some of its columns left out (map service, Publish My Map, See My Map).
"""
from qgis.core import (QgsExpression, QgsFeatureRequest, QgsRenderContext, QgsRuleBasedLabeling,
                       QgsVectorLayerSimpleLabeling)

from ..i18n import tr

# expression functions that can read a column, or another layer, without naming the column
_INDIRECT = {"env", "eval", "eval_template", "attribute", "attributes", "represent_attributes", "represent_value",
             "display_expression", "maptip", "get_feature", "get_feature_by_id", "$currentfeature", "aggregate",
             "relation_aggregate", "overlay_intersects", "overlay_contains", "overlay_crosses", "overlay_equals",
             "overlay_touches", "overlay_disjoint", "overlay_within", "overlay_nearest", "raster_value", "from_json",
             "json_to_map", "decode_uri", "layer_property", "lookup", "@feature"}


def _columns(expression, layer):
    """The columns an expression reads, or None when that cannot be told (then nothing of it is published)."""
    e = QgsExpression(expression)
    if e.hasParserError():
        return None
    if any(v.lower().startswith(("user_", "project_")) or v == "" for v in e.referencedVariables()):
        return None
    cols = set(e.referencedColumns())
    if QgsFeatureRequest.ALL_ATTRIBUTES in cols or _INDIRECT & set(e.referencedFunctions()) or \
            {"feature", "current_feature", "current_parent_feature"} & set(e.referencedVariables()):
        return None
    names = {f.name().lower(): f.name() for f in layer.fields()}
    return {names.get(c.lower(), c) for c in cols}


def labels_allowed(layer, chosen):
    def safe(st):
        if not st or not st.fieldName:
            return False
        text = st.fieldName if st.isExpression else QgsExpression.quotedColumnRef(st.fieldName)
        return expression_allowed(text, layer, chosen)

    def rule_ok(rule):
        if not expression_allowed(rule.filterExpression(), layer, chosen):
            return False
        st = rule.settings()
        return (st is None or safe(st)) and all(rule_ok(child) for child in rule.children())

    try:
        if not layer.labelsEnabled():
            return True
        labeling = layer.labeling()
        if isinstance(labeling, QgsVectorLayerSimpleLabeling):
            return safe(labeling.settings())
        if isinstance(labeling, QgsRuleBasedLabeling):
            return rule_ok(labeling.rootRule())
    except Exception:  # noqa: BLE001 - an unreadable label cannot be shared
        return False
    return False


def expression_allowed(text, layer, chosen):
    if not text:
        return True
    cols = _columns(text, layer)
    return cols is not None and cols <= chosen


def legend_allowed(layer, chosen):
    r = layer.renderer()
    if r is None:
        return True
    cols = set()
    for a in r.usedAttributes(QgsRenderContext()):
        c = {a} if layer.fields().lookupField(a) >= 0 else _columns(a, layer)
        if c is None:
            return False
        cols |= c
    return cols <= chosen


def limits(layer, chosen):
    """What else must stay out when only `chosen` columns are published. chosen None: every column is.
    -> (labels may be shown, legend texts may be shown, [what to tell the user])"""
    if chosen is None:
        return True, True, []
    chosen, notes = set(chosen), []
    labels, legend = labels_allowed(layer, chosen), legend_allowed(layer, chosen)
    if not labels:
        notes.append(tr("{name}: the labels show a column that is not published, so they were left out.")
                     .format(name=layer.name()))
    if not legend:
        notes.append(tr("{name}: the colours follow a column that is not published, so the legend was left out.")
                     .format(name=layer.name()))
    return labels, legend, notes
