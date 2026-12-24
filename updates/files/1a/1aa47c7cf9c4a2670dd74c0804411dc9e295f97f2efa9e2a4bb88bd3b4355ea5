"""Which columns of a layer may leave this PC. Every publisher asks here (published_fields / allowed_names), and
labels and legend texts are values too, so they are checked against the same answer (limits).

The user's marks are kept with the layer: {column: true (personal, never leaves) / false (not personal)}. A column
without a mark is personal when it looks so (pubmap.build.fields_of): the column pickers leave it unticked, and it
leaves only when the user ticks it.
"""
import json

from qgis.core import (QgsExpression, QgsFeatureRequest, QgsProject, QgsRenderContext, QgsRuleBasedLabeling,
                       QgsVectorLayerSimpleLabeling)

from ..i18n import tr

# expression functions that can read a column, or another layer, without naming the column
_INDIRECT = {"env", "eval", "eval_template", "attribute", "attributes", "represent_attributes", "represent_value",
             "display_expression", "maptip", "get_feature", "get_feature_by_id", "$currentfeature", "aggregate",
             "relation_aggregate", "overlay_intersects", "overlay_contains", "overlay_crosses", "overlay_equals",
             "overlay_touches", "overlay_disjoint", "overlay_within", "overlay_nearest", "raster_value", "from_json",
             "json_to_map", "decode_uri", "layer_property", "lookup", "@feature"}


MARKS = "biruni/personal"      # layer custom property, saved in the project with the layer


def _own_marks(layer):
    try:
        d = json.loads(layer.customProperty(MARKS) or "{}")
        return {str(k): bool(v) for k, v in d.items()}
    except (TypeError, ValueError, AttributeError, RecursionError):
        return {}


def _data_of(layer):
    return layer.providerType(), layer.source().split("|subset=")[0]


def marks(layer):
    """{column: personal} as the user marked them, on this layer or on another one that shows the same data."""
    out = _own_marks(layer)
    for other in QgsProject.instance().mapLayers().values():
        if other.id() != layer.id() and other.customProperty(MARKS) and _data_of(other) == _data_of(layer):
            for name, personal in _own_marks(other).items():
                out[name] = personal or out.get(name, False)
    return out


def set_marks(layer, changes):
    """changes: {column: True (personal) / False (not personal) / None (no mark)}."""
    now = _own_marks(layer)
    for name, personal in changes.items():
        if personal is None:
            now.pop(name, None)
        else:
            now[name] = bool(personal)
    if now != _own_marks(layer):
        layer.setCustomProperty(MARKS, json.dumps(now, ensure_ascii=False, sort_keys=True))
        QgsProject.instance().setDirty(True)


def marked(layer):
    """The columns the user marked personal: they never leave, ticked or not."""
    return {name for name, personal in marks(layer).items() if personal}


def allowed_names(layer, chosen):
    """Every column whose values may show (popups, labels, titles, legend texts): chosen (None: all of them), never
    a marked one."""
    return set(layer.fields().names() if chosen is None else chosen) - marked(layer)


def published_fields(layer, chosen):
    """The columns a publisher writes, in the layer's order: chosen (None: all) less those kept back, those the
    attribute form hides and the file's own key."""
    from .webmap import popup_fields

    allowed = allowed_names(layer, chosen)
    return [layer.fields()[i].name() for i, _t in popup_fields(layer, allowed)]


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
    """What else must stay out when only `chosen` columns are published (None: all but the marked ones).
    -> (labels may be shown, legend texts may be shown, [what to tell the user])"""
    if chosen is None and not marked(layer):
        return True, True, []
    chosen, notes = allowed_names(layer, chosen), []
    labels, legend = labels_allowed(layer, chosen), legend_allowed(layer, chosen)
    if not labels:
        notes.append(tr("{name}: the labels show a column that is not published, so they were left out.")
                     .format(name=layer.name()))
    if not legend:
        notes.append(tr("{name}: the colours follow a column that is not published, so the legend was left out.")
                     .format(name=layer.name()))
    return labels, legend, notes
