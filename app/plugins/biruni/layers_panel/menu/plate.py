"""Layer facts and compatibility exports for the shared Plate."""
from collections import Counter

from qgis.core import Qgis, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtWidgets import QLabel

from ... import row_count
from ...i18n import format_number, tr
from ...layer_info import REMOTE
from ...menus.plate import ElidedLabel, PlateFacts, header, heading, isolate, isolate_codes

__all__ = ["ElidedLabel", "QLabel", "header", "heading", "isolate_codes", "summary"]

KINDS = {Qgis.GeometryType.Point: ("Points", "layers/kind-point"), Qgis.GeometryType.Line: ("Lines", "layers/kind-line"),
         Qgis.GeometryType.Polygon: ("Polygons", "layers/kind-polygon"), Qgis.GeometryType.Null: ("Table", "layers/kind-table")}


def number(value):
    return isolate(format_number(value, 0) if value >= 0 else "-")


def kind(layer):
    if isinstance(layer, QgsVectorLayer):
        return KINDS.get(layer.geometryType(), ("Vector", "shape"))
    if isinstance(layer, QgsRasterLayer):
        return "Raster", "layers/kind-raster"
    return "Layer", "stack"


def summary(layers, group, selected):
    if group is not None:
        nodes = group.findLayers()
        shown = sum(node.isVisible() for node in nodes)
        detail = tr("{shown} of {total} shown").format(shown=number(shown), total=number(len(nodes)))
        return PlateFacts("folder", group.name(), (tr("Layer group"),), shown / len(nodes) if nodes else 0, detail)
    if len(layers) != 1:
        counts = Counter(kind(layer)[0] for layer in layers)
        detail = ", ".join(f"{number(count)} {tr(name).lower()}" for name, count in counts.items())
        return PlateFacts("stack", tr("{n} layers").format(n=number(len(layers))), (detail,), 1, tr("Selection"))
    layer = layers[0]
    name, glyph = kind(layer)
    parts = [tr(name)]
    provider = layer.providerType()
    fraction = 1
    caption = "" if provider == "gdal" else isolate(provider)
    if isinstance(layer, QgsVectorLayer):
        total = row_count.shown(layer) if layer.isValid() and provider.lower() not in REMOTE else None
        total = -1 if total is None else total
        parts.append(tr("{n} features").format(n=number(total)))
        caption = tr("{n} selected").format(n=number(selected))
        if selected and total > 0:
            caption = tr("{selected} of {total} selected").format(selected=number(selected), total=number(total))
            fraction = min(1, selected / total)
    code = layer.crs().authid()
    if code:
        parts.append(isolate(code))
    if provider == "ogr" and layer.isValid():
        provider = layer.storageType() or provider
    if provider == "memory":
        parts.append(tr("Temporary layer"))     # it is gone when the program closes
    elif provider and isinstance(layer, QgsVectorLayer):
        parts.append(isolate(provider))
    return PlateFacts(glyph, layer.name(), tuple(parts), fraction, caption)
