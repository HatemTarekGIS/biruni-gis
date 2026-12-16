"""Colour sets: three for each kind of card, the first one safe for colour blindness.

Types use a list of separate colours, numbers use a ramp, heat uses a ramp that starts transparent. The safe list for
types is ColorBrewer Dark2 after ``map_studio.palettes.make_accessible`` (its test checks that it still passes)."""
from qgis.core import QgsGradientColorRamp
from qgis.PyQt.QtGui import QColor

from ..i18n import tr

SAFE, PRINT, VIVID = "safe", "print", "vivid"
KEYS = (SAFE, PRINT, VIVID)

TYPE_COLOURS = {
    SAFE: ["#1b9e77", "#d95f02", "#7570b3", "#eb4e9e", "#66a61e", "#fdc114", "#835d17", "#666666"],
    PRINT: ["#a6cee3", "#1f78b4", "#b2df8a", "#33a02c", "#fb9a99", "#e31a1c", "#fdbf6f", "#5c2e00"],
    VIVID: ["#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#ff7f00", "#17becf", "#f781bf", "#a65628"],
}
NUMBER_STOPS = {      # light to dark, lightness always falls, so they stay apart in grey as well
    SAFE: ["#ffffcc", "#c7e9b4", "#7fcdbb", "#41b6c4", "#1d91c0", "#225ea8", "#0c2c84"],
    PRINT: ["#ffffd4", "#fee391", "#fec44f", "#fe9929", "#ec7014", "#cc4c02", "#8c2d04"],
    VIVID: ["#f0f921", "#fdca26", "#fb9f3a", "#ed7953", "#d8576b", "#bd3786", "#9c179e", "#7201a8", "#0d0887"],
}
HEAT_STOPS = {
    SAFE: ["#ffffcc", "#a1dab4", "#41b6c4", "#2c7fb8", "#253494"],
    PRINT: ["#fef0d9", "#fdcc8a", "#fc8d59", "#e34a33", "#b30000"],
    VIVID: ["#fcffa4", "#f98e09", "#bc3754", "#57106e", "#000004"],
}
OTHER = "#b3b3b3"      # the class of "All other values"


def label(key):
    return {SAFE: tr("Safe for colour blindness"), PRINT: tr("Good for print"), VIVID: tr("Vivid")}[key]


def stops_for(kind, key):
    """The list of colours of a set: separate ones for ``kind`` "type", the stops of a ramp for "number" and "heat"."""
    table = {"type": TYPE_COLOURS, "number": NUMBER_STOPS, "heat": HEAT_STOPS}[kind]
    return list(table.get(key) or table[SAFE])


def lighten(colour, k):
    c = QColor(colour)
    h, s, lightness, _a = c.getHslF()
    return QColor.fromHslF(max(h, 0.0), s, min(1.0, lightness + (1.0 - lightness) * k)).name()


def darken(colour, k):
    c = QColor(colour)
    h, s, lightness, _a = c.getHslF()
    return QColor.fromHslF(max(h, 0.0), s, max(0.0, lightness * (1.0 - k))).name()


def type_colours(key, n):
    """``n`` separate colours: the set, then the same colours lighter and darker in turn when there are more types."""
    base = stops_for("type", key)
    out = []
    for i in range(n):
        c = base[i % len(base)]
        lap = i // len(base)
        out.append(c if lap == 0 else (lighten(c, 0.35) if lap % 2 else darken(c, 0.3)))
    return out


def at(stops, x):
    """The colour at position x (0 to 1) along the stops."""
    x = min(1.0, max(0.0, x))
    pos = x * (len(stops) - 1)
    i = min(len(stops) - 2, int(pos))
    a, b = QColor(stops[i]), QColor(stops[i + 1])
    k = pos - i
    return QColor(round(a.red() + (b.red() - a.red()) * k), round(a.green() + (b.green() - a.green()) * k),
                  round(a.blue() + (b.blue() - a.blue()) * k)).name()


def number_colours(key, n):
    """``n`` colours along the number ramp, light for small values to dark for large ones."""
    stops = stops_for("number", key)
    return [at(stops, i / (n - 1) if n > 1 else 0.5) for i in range(n)]


def ramp(kind, key, transparent_start=False):
    """A QgsGradientColorRamp of the set (a new object each time; the caller hands it to the renderer)."""
    stops = stops_for(kind, key)
    first, last = QColor(stops[0]), QColor(stops[-1])
    if transparent_start:
        first.setAlpha(0)
    from qgis.core import QgsGradientStop

    inner = [QgsGradientStop(i / (len(stops) - 1), QColor(c)) for i, c in enumerate(stops[1:-1], start=1)]
    return QgsGradientColorRamp(first, last, False, inner)


def preview(kind, key, n=7):
    """Colours for the strip that shows the set: separate colours for types, a smooth run for numbers."""
    if kind == "type":
        return type_colours(key, min(n, len(TYPE_COLOURS[SAFE])))
    return [at(stops_for(kind, key), i / (n * 2 - 1)) for i in range(n * 2)]
