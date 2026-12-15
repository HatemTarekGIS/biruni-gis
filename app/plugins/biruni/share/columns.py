"""Labels and legend texts are values too: do they show a column that is not to be shown? Used by everything that
publishes a layer with some of its columns left out (map service, Publish My Map, See My Map).
"""
from qgis.core import QgsExpression, QgsFeatureRequest, QgsRenderContext

# expression functions that can read a column, or another layer, without naming the column
_INDIRECT = {"eval", "eval_template", "attribute", "attributes", "represent_attributes", "represent_value",
             "display_expression", "maptip", "get_feature", "get_feature_by_id", "$currentfeature", "aggregate",
             "relation_aggregate", "overlay_intersects", "overlay_contains", "overlay_crosses", "overlay_equals",
             "overlay_touches", "overlay_disjoint", "overlay_within", "overlay_nearest", "raster_value", "from_json",
             "json_to_map", "decode_uri", "layer_property", "lookup", "@feature"}


def _columns(expression, layer):
    """The columns an expression reads, or None when that cannot be told (then nothing of it is published)."""
    e = QgsExpression(expression)
    if e.hasParserError():
        return None
    cols = set(e.referencedColumns())
    if QgsFeatureRequest.ALL_ATTRIBUTES in cols or _INDIRECT & set(e.referencedFunctions()) or \
            {"feature", "current_feature", "current_parent_feature"} & set(e.referencedVariables()):
        return None
    names = {f.name().lower(): f.name() for f in layer.fields()}
    return {names.get(c.lower(), c) for c in cols}


def labels_allowed(layer, chosen):
    from ..share.styles import label_expression

    return expression_allowed(label_expression(layer), layer, chosen)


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
