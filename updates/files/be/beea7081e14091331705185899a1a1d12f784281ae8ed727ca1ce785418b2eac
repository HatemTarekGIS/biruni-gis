"""Which styles the panel may replace without asking: it reads only the renderer type and the symbol structure.

A style is "detailed" when choosing a card would throw away work that cannot be rebuilt from a card: rules, displaced
or merged features, 2.5D, embedded symbols, geometry generators, several symbol layers, data defined settings, rule
based labels, or a categorized list that was edited by hand (merged values)."""
from dataclasses import dataclass

SIMPLE_VECTOR = ("singleSymbol", "categorizedSymbol", "graduatedSymbol", "nullSymbol", "heatmapRenderer", "pointCluster")
SIMPLE_RASTER = ("singlebandgray", "singlebandpseudocolor", "hillshade", "multibandcolor")
SIMPLE_LAYERS = ("SimpleFill", "SimpleLine", "SimpleMarker")


@dataclass
class Verdict:
    simple: bool = True
    why: str = ""        # a short English word for tests and logs, never shown


def _symbol_problem(symbol):
    """"" when a symbol is plain (one simple layer, nothing data defined), else a word that says why."""
    if symbol is None:
        return ""
    if symbol.symbolLayerCount() > 1:
        return "layers"
    for i in range(symbol.symbolLayerCount()):
        layer = symbol.symbolLayer(i)
        if layer.layerType() not in SIMPLE_LAYERS:
            return "generator" if layer.layerType() == "GeometryGenerator" else "layer-type"
        if layer.dataDefinedProperties().hasActiveProperties():
            return "data-defined"
        sub = layer.subSymbol()
        if sub is not None:
            return "sub-symbol"
    for getter in ("dataDefinedSize", "dataDefinedAngle", "dataDefinedWidth"):
        fn = getattr(symbol, getter, None)
        if fn is not None:
            try:
                if fn().isActive():
                    return "data-defined"
            except (TypeError, RuntimeError):
                pass
    return ""


def _renderer_symbols(renderer):
    """Copies of the symbols of a renderer (a category or a range hands out its own copy, which dies with the
    list it came in, so a pointer must never outlive it)."""
    kind = renderer.type()
    if kind == "singleSymbol":
        sym = renderer.symbol()
        return [sym.clone()] if sym is not None else []
    if kind == "categorizedSymbol":
        cats = renderer.categories()
        return [c.symbol().clone() for c in cats if c.symbol() is not None]
    if kind == "graduatedSymbol":
        rng = renderer.ranges()
        return [r.symbol().clone() for r in rng if r.symbol() is not None]
    if kind == "pointCluster":
        inner = renderer.embeddedRenderer()
        return _renderer_symbols(inner) if inner is not None else []
    return []


def inspect_vector(renderer, labeling=None):
    """A Verdict for a vector layer's renderer and labeling (either may be None)."""
    if renderer is None:
        return Verdict()
    kind = renderer.type()
    if kind not in SIMPLE_VECTOR:
        return Verdict(False, kind)
    if renderer.orderByEnabled():
        return Verdict(False, "order")
    if renderer.usingSymbolLevels():
        return Verdict(False, "symbol-levels")
    if kind == "categorizedSymbol":
        for c in renderer.categories():
            if isinstance(c.value(), (list, tuple)):
                return Verdict(False, "merged-values")
    if renderer.dataDefinedProperties().hasActiveProperties():
        return Verdict(False, "data-defined")
    for symbol in _renderer_symbols(renderer):
        why = _symbol_problem(symbol)
        if why:
            return Verdict(False, why)
    if labeling is not None and labeling.type() not in ("simple",):
        return Verdict(False, "labels-" + str(labeling.type()))
    return Verdict()


def inspect_raster(renderer):
    if renderer is None:
        return Verdict()
    kind = renderer.type()
    return Verdict(kind in SIMPLE_RASTER, "" if kind in SIMPLE_RASTER else kind)


def inspect_layer(layer):
    """The Verdict of a layer (vector or raster); other layer types are never edited here."""
    from qgis.core import QgsRasterLayer, QgsVectorLayer

    if isinstance(layer, QgsVectorLayer):
        return inspect_vector(layer.renderer(), layer.labeling())
    if isinstance(layer, QgsRasterLayer):
        return inspect_raster(layer.renderer())
    return Verdict(False, "layer-type")
