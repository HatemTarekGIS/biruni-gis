"""Renderers built from plain choices, and small in-place edits of them. Nothing here keeps a layer between calls.

Everything takes the layer for the length of one call. Symbols of a category or a range are copies when read, so an
edit clones the symbol, changes it and hands it back with ``updateCategorySymbol`` / ``updateRangeSymbol``."""
from dataclasses import dataclass

from qgis.core import (Qgis, QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsGraduatedSymbolRenderer, QgsHeatmapRenderer,
                       QgsLineSymbol, QgsMarkerSymbol, QgsPalLayerSettings, QgsPointClusterRenderer, QgsRasterLayer,
                       QgsRendererCategory, QgsRendererRange, QgsSingleSymbolRenderer, QgsTextBufferSettings,
                       QgsTextFormat, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtGui import QColor

from ..i18n import tr
from ..ui_kit.safe import given
from . import classes, sets

MAX_SHOWN = 50
ENDLESS = 1e300     # the open end of a class when not every value was read (survives the style XML)
BASE_COLOUR = "#2a9d8f"
CARDS = ("single", "type", "color", "size", "heat", "cluster")


class ApplyError(Exception):
    """A choice the layer cannot take (a field that is gone, a layer that is not a vector layer...)."""


@dataclass
class Look:
    """What the quick controls hold; the same for every card of one layer."""
    color: str = BASE_COLOUR
    size: float = 2.6          # points, millimetres
    width: float = 0.6         # lines
    outline_w: float = 0.26    # polygons and points
    outline: str = ""          # empty: a darker shade of each fill
    set_key: str = sets.SAFE

    def copy(self):
        return Look(**vars(self))


def kind_of(layer):
    """"point", "line", "polygon", "raster" or "other" (mesh, vector tiles, point cloud, annotations...)."""
    if isinstance(layer, QgsVectorLayer):
        return {Qgis.GeometryType.Point: "point", Qgis.GeometryType.Line: "line",
                Qgis.GeometryType.Polygon: "polygon"}.get(layer.geometryType(), "other")
    if isinstance(layer, QgsRasterLayer):
        return "raster"
    return "other"


def edge(look, fill):
    return look.outline or sets.darken(fill, 0.4)


def _follows_fill(symbol_layer):
    """True when the outline is the automatic darker shade of its fill (not a colour somebody chose)."""
    if not hasattr(symbol_layer, "fillColor"):
        return False
    return symbol_layer.strokeColor().name() == sets.darken(symbol_layer.fillColor().name(), 0.4)


def chosen_outline(layer):
    """The outline colour of the first symbol when it does not simply follow the fill, else ""."""
    r = layer.renderer() if isinstance(layer, QgsVectorLayer) else None
    if r is None:
        return ""
    if r.type() == "pointCluster" and r.embeddedRenderer() is not None:
        r = r.embeddedRenderer()
    items = _each_symbol(r)
    if not items or isinstance(items[0][2], QgsLineSymbol) or not items[0][2].symbolLayerCount():
        return ""
    sl = items[0][2].symbolLayer(0)
    if not hasattr(sl, "strokeColor") or _follows_fill(sl):
        return ""
    return sl.strokeColor().name()


def make_symbol(kind, look, color=None):
    color = color or look.color
    if kind == "point":
        return QgsMarkerSymbol.createSimple({"name": "circle", "color": color, "size": f"{look.size:g}",
                                             "outline_color": edge(look, color), "outline_width": f"{look.outline_w:g}"})
    if kind == "line":
        return QgsLineSymbol.createSimple({"line_color": color, "line_width": f"{look.width:g}", "capstyle": "round",
                                           "joinstyle": "round"})
    return QgsFillSymbol.createSimple({"color": color, "outline_color": edge(look, color), "outline_style": "solid",
                                       "outline_width": f"{look.outline_w:g}", "joinstyle": "round"})


def _typed(text, field_kind):
    """The value of a category from the text the value list gave."""
    if field_kind == "int":
        try:
            return int(text)
        except ValueError:
            return text
    if field_kind == "float":
        try:
            return float(text)
        except ValueError:
            return text
    if field_kind == "bool":
        return text.strip().lower() in ("true", "1", "yes")
    return text


def _vector(layer):
    if not isinstance(layer, QgsVectorLayer):
        raise ApplyError("not a vector layer")
    return layer


def _check_field(layer, field):
    if layer.fields().lookupField(field) < 0:
        raise ApplyError(tr("The field {field} is no longer in the layer").format(field=field))


# ---- the cards ---------------------------------------------------------------------------------------------
def single(layer, look):
    _vector(layer)
    layer.setRenderer(QgsSingleSymbolRenderer(make_symbol(kind_of(layer), look)))


def categorized(layer, field, values, look, field_kind="text", nulls=0, partial=False, limit=MAX_SHOWN):
    """One class for each of the ``limit`` most common values (``values`` is [(text, count)] most common first)
    and, when something is left over, one grey class for all other values (so no feature disappears)."""
    _vector(layer)
    _check_field(layer, field)
    kind = kind_of(layer)
    shown = [(t, c) for t, c in values if t != ""][:limit]
    colours = sets.type_colours(look.set_key, len(shown))
    cats = []
    for (text, _count), colour in zip(shown, colours):
        cats.append(QgsRendererCategory(_typed(text, field_kind), make_symbol(kind, look, colour), text, True))
    if len(values) > len(shown) or nulls or partial or not shown:
        cats.append(QgsRendererCategory("", make_symbol(kind, look, sets.OTHER), tr("All other values"), True))
    renderer = QgsCategorizedSymbolRenderer(field, cats)
    renderer.setSourceSymbol(make_symbol(kind, look))
    layer.setRenderer(renderer)
    return len(shown)


def graduated(layer, field, summary, look, by="color", n=classes.DEFAULT_CLASSES, method=None):
    """Classes from the number summary of a job: colour along the number ramp, or size (width on lines)."""
    _vector(layer)
    _check_field(layer, field)
    if summary.get("min") is None:
        raise ApplyError(tr("The field {field} holds no numbers").format(field=field))
    kind = kind_of(layer)
    bounds, decimals, _m = classes.classify(summary, n, method)
    count = len(bounds) - 1
    ranges = []
    colours = sets.number_colours(look.set_key, count)
    for i in range(count):
        low, high = bounds[i], bounds[i + 1]
        # a scan that stopped early saw only some values: the end classes take everything beyond them
        low = -ENDLESS if i == 0 and summary.get("partial") else low
        high = ENDLESS if i == count - 1 and summary.get("partial") else high
        if by == "size":
            frac = i / (count - 1) if count > 1 else 1.0
            sym = make_symbol(kind, look)
            _set_size(sym, *_size_span(kind, look), frac)
        else:
            sym = make_symbol(kind, look, colours[i])
        ranges.append(QgsRendererRange(low, high, sym, classes.label(bounds[i], bounds[i + 1], decimals), True))
    renderer = QgsGraduatedSymbolRenderer(field, ranges)
    renderer.setGraduatedMethod(Qgis.GraduatedMethod.Size if by == "size" else Qgis.GraduatedMethod.Color)
    renderer.setSourceSymbol(make_symbol(kind, look))
    layer.setRenderer(renderer)
    return count


def _size_span(kind, look):
    base = look.width if kind == "line" else look.size
    return (base * 0.5, base * (4.0 if kind == "line" else 2.6))


def _set_size(symbol, lo, hi, frac):
    v = lo + (hi - lo) * frac
    if isinstance(symbol, QgsLineSymbol):
        symbol.setWidth(v)
    elif isinstance(symbol, QgsMarkerSymbol):
        symbol.setSize(v)


def heat(layer, look, radius=12.0):
    _vector(layer)
    r = QgsHeatmapRenderer()
    r.setColorRamp(sets.ramp("heat", look.set_key, transparent_start=True))
    r.setRadius(radius)
    layer.setRenderer(r)


def cluster(layer, look, tolerance=22.0):
    _vector(layer)
    r = QgsPointClusterRenderer()
    r.setEmbeddedRenderer(QgsSingleSymbolRenderer(make_symbol("point", look)))
    r.setTolerance(tolerance)
    r.setClusterSymbol(QgsMarkerSymbol.createSimple({"name": "circle", "color": sets.darken(look.color, 0.1),
                                                     "size": "6", "outline_color": "#ffffff", "outline_width": "0.6"}))
    layer.setRenderer(r)


def labels(layer, field):
    """Labels from one field; an empty field switches them off. Simple labelling that is already there keeps its
    look (size, colour, placement); a layer without any gets a white halo so the text reads on any colour."""
    _vector(layer)
    if not field:
        layer.setLabelsEnabled(False)
        return
    _check_field(layer, field)
    lab = layer.labeling()
    if lab is not None and lab.type() == "simple":
        settings = QgsPalLayerSettings(lab.settings())
    else:
        settings = QgsPalLayerSettings()
        fmt = QgsTextFormat()
        fmt.setSize(9)
        buf = QgsTextBufferSettings()
        buf.setEnabled(True)
        buf.setSize(1.0)
        buf.setColor(QColor("#ffffff"))
        fmt.setBuffer(buf)
        settings.setFormat(fmt)
    settings.fieldName = field
    settings.isExpression = False
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


def label_value(layer):
    """What the labels show: a field name, an expression, or "" when they are off."""
    if not isinstance(layer, QgsVectorLayer) or not layer.labelsEnabled():
        return ""
    lab = layer.labeling()
    if lab is None or lab.type() != "simple":
        return ""
    return lab.settings().fieldName


def label_field(layer):
    """The field of simple labels, or "" when labels are off or built some other way."""
    name = label_value(layer)
    if not name or layer.labeling().settings().isExpression:
        return ""
    return name


# ---- the quick controls, in place --------------------------------------------------------------------------
def _each_symbol(renderer):
    """[(kind of holder, index, symbol copy)] of single, categorized and graduated renderers (and the embedded one)."""
    t = renderer.type()
    if t == "singleSymbol":
        return [("single", 0, renderer.symbol().clone())]
    if t == "categorizedSymbol":
        return [("cat", i, c.symbol().clone()) for i, c in enumerate(renderer.categories()) if c.symbol() is not None]
    if t == "graduatedSymbol":
        return [("range", i, r.symbol().clone()) for i, r in enumerate(renderer.ranges())]
    return []


def _put(renderer, holder, i, symbol):
    if holder == "single":
        renderer.setSymbol(symbol)
    elif holder == "cat":
        renderer.updateCategorySymbol(i, symbol)
    else:
        renderer.updateRangeSymbol(i, symbol)
    given(symbol)


def restyle(layer, look, kind=None, parts=None):
    """Write the named parts of ``look`` ("size", "width", "outline_w", "outline") to every symbol of the current
    renderer; everything else stays as it is. A size by number renderer keeps its steps and scales them. Returns
    False when the renderer has no such symbols. By default the outline colour is written only when one is chosen."""
    kind = kind or kind_of(layer)
    if parts is None:
        parts = {"size", "width", "outline_w"} | ({"outline"} if look.outline else set())
    r = layer.renderer()
    if r is None:
        return False
    if r.type() == "pointCluster" and r.embeddedRenderer() is not None:
        return restyle_inner(r.embeddedRenderer(), look, parts)
    if r.type() not in ("singleSymbol", "categorizedSymbol", "graduatedSymbol"):
        return False
    by_size = r.type() == "graduatedSymbol" and r.graduatedMethod() == Qgis.GraduatedMethod.Size
    items = _each_symbol(r)
    for n, (holder, i, sym) in enumerate(items):
        if by_size and ("width" if kind == "line" else "size") in parts:
            frac = n / (len(items) - 1) if len(items) > 1 else 1.0
            _set_size(sym, *_size_span(kind, look), frac)
        _style_symbol(sym, look, parts - ({"size", "width"} if by_size else set()))
        _put(r, holder, i, sym)
    return True


def restyle_inner(renderer, look, parts):
    for holder, i, sym in _each_symbol(renderer):
        _style_symbol(sym, look, parts)
        _put(renderer, holder, i, sym)
    return True


def _style_symbol(sym, look, parts):
    if isinstance(sym, QgsLineSymbol):
        if "width" in parts:
            sym.setWidth(look.width)
        return
    if isinstance(sym, QgsMarkerSymbol) and "size" in parts:
        sym.setSize(look.size)
    for i in range(sym.symbolLayerCount()):
        sl = sym.symbolLayer(i)
        if hasattr(sl, "setStrokeWidth"):
            if "outline_w" in parts:
                sl.setStrokeWidth(look.outline_w)
            if "outline" in parts:
                sl.setStrokeColor(QColor(edge(look, sl.fillColor().name() if hasattr(sl, "fillColor") else look.color)))


def _fill_with(sym, colour, look):
    """A new fill colour: an outline that followed the fill follows it on, a chosen outline colour stays."""
    follow = [k for k in range(sym.symbolLayerCount())
              if not look.outline and not isinstance(sym, QgsLineSymbol) and _follows_fill(sym.symbolLayer(k))]
    sym.setColor(QColor(colour))
    for k in follow:
        sym.symbolLayer(k).setStrokeColor(QColor(sets.darken(colour, 0.4)))


def recolor(layer, look, key=None):
    """A different colour set on the current renderer: the labels, order and ticks of the classes stay."""
    key = key or look.set_key
    kind = kind_of(layer)
    r = layer.renderer()
    if r is None:
        return False
    t = r.type()
    if t == "categorizedSymbol":
        cats = r.categories()
        idx = [i for i, c in enumerate(cats) if not (isinstance(c.value(), str) and c.value() == "")]
        colours = sets.type_colours(key, len(idx))
        for colour, i in zip(colours, idx):
            _paint(r, "cat", i, cats[i].symbol().clone(), colour, look)
        return True
    if t == "graduatedSymbol":
        if r.graduatedMethod() == Qgis.GraduatedMethod.Size:
            return False
        rng = r.ranges()
        for i, colour in enumerate(sets.number_colours(key, len(rng))):
            _paint(r, "range", i, rng[i].symbol().clone(), colour, look)
        return True
    if t == "heatmapRenderer":
        r.setColorRamp(sets.ramp("heat", key, transparent_start=True))
        return True
    return False


def _paint(renderer, holder, i, sym, colour, look):
    _fill_with(sym, colour, look)
    _put(renderer, holder, i, sym)


def set_color(layer, look, color):
    """The colour of a one-symbol renderer (or the embedded one of clusters)."""
    r = layer.renderer()
    if r is None:
        return False
    if r.type() == "pointCluster":
        r = r.embeddedRenderer()
    if r is None or r.type() != "singleSymbol":
        return False
    sym = r.symbol().clone()
    look.color = color
    _fill_with(sym, color, look)
    r.setSymbol(sym)
    given(sym)
    return True


# ---- the class list ---------------------------------------------------------------------------------------
def rows(layer):
    """[(value text, label, colour, shown, is_rest)] of a categorized layer, in drawing order."""
    r = layer.renderer() if isinstance(layer, QgsVectorLayer) else None
    if r is None or r.type() != "categorizedSymbol":
        return []
    out = []
    for c in r.categories():
        value = c.value()
        rest = isinstance(value, str) and value == "" or value is None
        sym = c.symbol()
        out.append(("" if rest else str(value), c.label(), sym.color().name() if sym is not None else "#000000",
                    c.renderState(), rest))
    return out


def set_row_label(layer, i, text):
    layer.renderer().updateCategoryLabel(i, text)


def set_row_shown(layer, i, shown):
    layer.renderer().updateCategoryRenderState(i, bool(shown))


def set_row_color(layer, i, color, look):
    r = layer.renderer()
    cats = r.categories()       # copies: the symbol dies with this list, so the list is kept while it is used
    sym = cats[i].symbol().clone()
    _fill_with(sym, color, look)
    r.updateCategorySymbol(i, sym)
    given(sym)


def move_row(layer, src, dst):
    """Move class ``src`` so it ends at place ``dst`` (a place counted after the move)."""
    layer.renderer().moveCategory(src, dst)


def describe(layer):
    """What the layer shows now, for the panel: {"card", "field", "color", "n"}; "card" is "" when not one of ours."""
    r = layer.renderer() if isinstance(layer, QgsVectorLayer) else None
    out = {"card": "", "field": "", "color": "", "n": 0}
    if r is None:
        return out
    t = r.type()
    if t == "singleSymbol":
        out.update(card="single", color=r.symbol().color().name())
    elif t == "categorizedSymbol":
        out.update(card="type", field=r.classAttribute(), n=len(r.categories()))
    elif t == "graduatedSymbol":
        out.update(card="size" if r.graduatedMethod() == Qgis.GraduatedMethod.Size else "color",
                   field=r.classAttribute(), n=len(r.ranges()))
    elif t == "heatmapRenderer":
        out["card"] = "heat"
    elif t == "pointCluster":
        out["card"] = "cluster"
        inner = r.embeddedRenderer()
        if inner is not None and inner.type() == "singleSymbol":
            out["color"] = inner.symbol().color().name()
    return out


def read_look(layer, look):
    """Bring ``look`` in line with the symbols the layer has, so the sliders show what is drawn."""
    r = layer.renderer() if isinstance(layer, QgsVectorLayer) else None
    if r is None:
        return look
    if r.type() == "pointCluster" and r.embeddedRenderer() is not None:
        r = r.embeddedRenderer()
    items = _each_symbol(r)
    if not items:
        return look
    sym = items[0][2]
    base = 1.0
    if r.type() == "graduatedSymbol" and r.graduatedMethod() == Qgis.GraduatedMethod.Size:
        # the first class is the smallest step, not the base size the slider holds
        lo, hi = _size_span("line" if isinstance(sym, QgsLineSymbol) else "point", Look(size=1.0, width=1.0))
        base = lo if len(items) > 1 else hi
    if isinstance(sym, QgsMarkerSymbol):
        look.size = round(sym.size() / base, 2)
    elif isinstance(sym, QgsLineSymbol):
        look.width = round(sym.width() / base, 2)
    if sym.symbolLayerCount():
        sl = sym.symbolLayer(0)
        if hasattr(sl, "strokeWidth") and not isinstance(sym, QgsLineSymbol):
            look.outline_w = round(sl.strokeWidth(), 2)
    if r.type() == "singleSymbol":
        look.color = sym.color().name()
    return look
